import com.sun.source.tree.CaseTree;
import com.sun.source.tree.LambdaExpressionTree;
import com.sun.source.tree.MemberReferenceTree;
import com.sun.tools.javac.api.JavacTaskImpl;
import com.sun.tools.javac.api.JavacTool;
import com.sun.tools.javac.code.*;
import com.sun.tools.javac.code.Symbol.*;
import com.sun.tools.javac.comp.AttrContext;
import com.sun.tools.javac.comp.Enter;
import com.sun.tools.javac.comp.Env;
import com.sun.tools.javac.main.JavaCompiler;
import com.sun.tools.javac.tree.JCTree;
import com.sun.tools.javac.tree.JCTree.*;
import com.sun.tools.javac.tree.TreeInfo;
import com.sun.tools.javac.tree.TreeScanner;
import com.sun.tools.javac.util.Context;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import javax.tools.*;

/**
 * Compiler-backed Java 17 -> Python 3.12+ translator driven by javac's attributed AST.
 * Config file (args[0]): one "key value" per line (out, main, classpath, source, library).
 */
public final class JavaPythonTranslator {
    static final Set<String> PY_KEYWORDS = Set.of(
        "False", "None", "True", "and", "as", "assert", "async", "await", "break", "class",
        "continue", "def", "del", "elif", "else", "except", "finally", "for", "from", "global",
        "if", "import", "in", "is", "lambda", "nonlocal", "not", "or", "pass", "raise",
        "return", "try", "while", "with", "yield", "match", "case", "type", "self"
    );

    static final Set<String> PY_BUILTINS = Set.of(
        "len", "str", "int", "float", "bool", "bytes", "bytearray", "list", "dict", "set",
        "tuple", "object", "range", "min", "max", "abs", "sum", "pow", "round", "ord",
        "chr", "hex", "bin", "oct", "id", "hash", "next", "iter", "zip", "map", "filter",
        "sorted", "reversed", "enumerate", "isinstance", "issubclass", "getattr", "setattr",
        "hasattr", "super", "print", "input", "open", "format", "repr", "all", "any"
    );

    /** The library exceptions that the runtime has, each as {@code J} and its simple name. */
    static final Set<String> STD_EXCEPTIONS = exceptions();

    static Set<String> exceptions() {
        Set<String> out = new HashSet<>();
        for (String line : new String[] {
            "java.lang Throwable Exception RuntimeException Error IllegalArgumentException IllegalStateException NumberFormatException "
                + "NullPointerException ArithmeticException IndexOutOfBoundsException ArrayIndexOutOfBoundsException "
                + "StringIndexOutOfBoundsException UnsupportedOperationException ClassCastException AssertionError OutOfMemoryError "
                + "StackOverflowError VirtualMachineError NegativeArraySizeException CloneNotSupportedException InterruptedException "
                + "SecurityException ExceptionInInitializerError",
            "java.util NoSuchElementException ConcurrentModificationException EmptyStackException InputMismatchException IllegalFormatException "
                + "UnknownFormatConversionException MissingFormatArgumentException MissingFormatWidthException "
                + "IllegalFormatConversionException IllegalFormatPrecisionException",
            "java.util.concurrent TimeoutException ExecutionException",
            "java.util.regex PatternSyntaxException",
            "java.security GeneralSecurityException NoSuchAlgorithmException",
            "java.io IOException FileNotFoundException EOFException UnsupportedEncodingException UncheckedIOException"
        }) {
            String[] w = line.split(" ");
            for (int i = 1; i < w.length; i++) out.add(w[0] + "." + w[i]);
        }
        return Set.copyOf(out);
    }

    static final Set<String> RUNTIME_SUPERCLASSES = Set.of(
        "java.io.InputStream", "java.io.FilterInputStream",
        "java.io.OutputStream", "java.io.FilterOutputStream"
    );

    static final Map<String, String> RUNTIME_CLASSES = runtimeClasses();

    /** Library classes that a class of the program can extend. */
    static final Set<String> EXTENSIBLE = Set.of("java.util.ArrayList", "java.util.LinkedList", "java.util.HashMap",
        "java.util.LinkedHashMap", "java.util.HashSet", "java.util.LinkedHashSet", "java.util.Stack", "java.util.ArrayDeque");

    static final Set<String> BOX_TESTS = Set.of("java.lang.Integer", "java.lang.Long", "java.lang.Short", "java.lang.Byte", "java.lang.Character",
        "java.lang.Double", "java.lang.Float", "java.lang.Boolean", "java.lang.Number", "java.lang.Object", "java.lang.Comparable", "java.lang.CharSequence");

    static final Set<String> COLLECTIONS = Set.of("java.util.Collection", "java.util.List", "java.util.ArrayList", "java.util.LinkedList",
        "java.util.AbstractCollection", "java.util.AbstractList", "java.util.ArrayDeque", "java.util.Queue", "java.util.Deque", "java.util.Stack",
        "java.util.Vector", "java.util.PriorityQueue", "java.util.AbstractQueue", "java.util.Set", "java.util.HashSet", "java.util.LinkedHashSet",
        "java.util.AbstractSet", "java.util.SortedSet", "java.util.NavigableSet", "java.util.TreeSet", "java.util.EnumSet");

    static final Set<String> MAPS = Set.of("java.util.Map", "java.util.AbstractMap", "java.util.HashMap", "java.util.LinkedHashMap",
        "java.util.SortedMap", "java.util.NavigableMap", "java.util.TreeMap", "java.util.EnumMap");

    static final Set<String> COLLECTION_METHODS = words("addAll get set size isEmpty contains containsAll indexOf lastIndexOf toArray sort subList "
        + "equals hashCode toString push pop peek offer poll element getFirst getLast removeFirst removeLast addFirst addLast offerFirst offerLast "
        + "peekFirst peekLast pollFirst pollLast firstElement lastElement clear removeIf removeAll retainAll replaceAll forEach stream iterator "
        + "listIterator descendingIterator empty search trimToSize ensureCapacity clone first last floor lower ceiling higher headSet tailSet "
        + "subSet descendingSet comparator");

    static final Set<String> MAP_METHODS = words("put putIfAbsent putAll get getOrDefault containsKey containsValue remove replace clear size isEmpty "
        + "keySet navigableKeySet descendingKeySet values entrySet computeIfAbsent computeIfPresent compute merge forEach replaceAll equals hashCode "
        + "toString clone firstKey lastKey firstEntry lastEntry floorKey lowerKey ceilingKey higherKey floorEntry lowerEntry ceilingEntry higherEntry "
        + "pollFirstEntry pollLastEntry headMap tailMap subMap descendingMap comparator");

    /** What a generated module may import from the runtime. */
    static final Set<String> RUNTIME_NAMES = runtimeNames();

    static Set<String> runtimeNames() {
        Set<String> out = new TreeSet<>(words("_Break _Continue _NATIVE _trap _i8 _i16 _i32 _i64 _u16 _f32 _f2i _f2l _idiv _irem _ldiv _lrem _ishl _ishr _iushr "
            + "_lshl _lshr _lushr _jdiv_f _jrem_f _chr _jstr _jeq _jhash _jcmp _same _new_array _sam _invoke _for_each _native _close_all _cast _is_box "
            + "_cast_box _get_class _number _list_of _set_of _map_of _jstr_len _jstr_char_at _jstr_substring _jstr_index_of _jstr_last_index_of "
            + "_jstr_trim _jstr_strip _jstr_strip_leading _jstr_strip_trailing _jstr_is_blank _jstr_code_point_count _jstr_code_point_at _jcs_len "
            + "_jcs_char_at _jstr_region_matches _jstr_replace _jstr_split _jstr_cmp _jstr_cmp_ic _jstr_eq_ic _jstr_chars _jstr_lines _jstr_repeat "
            + "_jstr_starts _jstr_join _jstr_format _jstr_get_bytes _jstr_from_bytes _jstr_from_chars _nvl_check _jset_attr _jset_idx _JClass _jclass "
            + "_java_name _lazy _Lazy _run_main _Overloads _Collection _AnySet JArray JChar JLongBox JByteBox JShortBox JFloat JMath JCharacter JInteger JLong JDouble JArrays "
            + "JCollections JObjects JFunctions JComparator JPattern JMatcher JSystem JStream JIntStream JLongStream JDoubleStream JCollectors JStatistics "
            + "JOptionalInt JOptionalLong JOptionalDouble JImmutableSet JImmutableMap JFixedEntry JByteOrder JByteBuffer JCharset JMessageDigest JBase64 "
            + "JCRC32 JAdler32 JLocalDate JInstant JDuration JRoundingMode JDataOutputStream JDataInputStream JAtomicReference"));
        out.addAll(RUNTIME_CLASSES.values());
        return out;
    }

    record AdapterRule(String id, String symbol, String template, List<String> params, boolean positional, List<String> imports, int arity) {}

    final Types types;
    final Symtab syms;
    final Enter enter;
    final JavaCompiler compiler;
    final Map<ClassSymbol, JCClassDecl> decls = new LinkedHashMap<>();
    final Map<ClassSymbol, JCCompilationUnit> units = new HashMap<>();
    final Set<ClassSymbol> userClasses = new LinkedHashSet<>();
    final Map<String, String> traps = new TreeMap<>();
    final Set<String> errors = new LinkedHashSet<>();
    final Map<ClassSymbol, Set<String>> overloadedNames = new HashMap<>();
    final Map<VarSymbol, String> localNames = new HashMap<>();
    final Map<MethodSymbol, MethodSymbol> roots = new HashMap<>();
    final Map<ClassSymbol, Set<VarSymbol>> captured = new HashMap<>();
    final Set<String> methodNames = new HashSet<>();
    /** Functions that the statement being emitted needs in front of it. */
    List<String> prelude = new ArrayList<>();
    String pendingHead = "";
    int nested = 0;
    final Map<String, List<AdapterRule>> adapterRules = new LinkedHashMap<>();
    final Set<String> appliedAdapters = new TreeSet<>();
    final Set<String> extraImports = new LinkedHashSet<>();
    int tmpCounter = 0;
    int loopDepth = 0;

    JavaPythonTranslator(Context ctx) {
        types = Types.instance(ctx);
        syms = Symtab.instance(ctx);
        enter = Enter.instance(ctx);
        compiler = JavaCompiler.instance(ctx);
    }

    static String json(String s) {
        StringBuilder b = new StringBuilder("\"");
        for (char c : s.toCharArray()) {
            if (c == '"' || c == '\\') b.append('\\').append(c);
            else if (c == '\n') b.append("\\n");
            else if (c == '\r') b.append("\\r");
            else if (c == '\t') b.append("\\t");
            else if (c < 32) b.append(String.format("\\u%04x", (int) c));
            else b.append(c);
        }
        return b.append('"').toString();
    }

    static String jsonList(Collection<String> xs) {
        StringJoiner j = new StringJoiner(", ", "[", "]");
        for (String x : xs) j.add(json(x));
        return j.toString();
    }

    public static void main(String[] args) throws Exception {
        if (args.length > 0 && "--server".equals(args[0])) {
            runServer();
            return;
        }
        int rc = run(Files.readAllLines(Path.of(args[0]), StandardCharsets.UTF_8));
        System.exit(rc);
    }

    static String jsonStringField(String obj, String field) {
        int n = obj.length();
        int i = 0;
        while (i < n && Character.isWhitespace(obj.charAt(i))) i++;
        if (i >= n || obj.charAt(i) != '{') return null;
        i++;
        while (i < n) {
            while (i < n && (Character.isWhitespace(obj.charAt(i)) || obj.charAt(i) == ',')) i++;
            if (i >= n || obj.charAt(i) == '}') return null;
            if (obj.charAt(i) != '"') return null;
            int[] pos = {i};
            String key = readJsonString(obj, pos);
            if (key == null) return null;
            i = pos[0];
            while (i < n && Character.isWhitespace(obj.charAt(i))) i++;
            if (i >= n || obj.charAt(i) != ':') return null;
            i++;
            while (i < n && Character.isWhitespace(obj.charAt(i))) i++;
            if (i >= n) return null;
            if (obj.charAt(i) == '"') {
                pos[0] = i;
                String val = readJsonString(obj, pos);
                if (field.equals(key)) return val;
                i = pos[0];
            } else {
                // Skip non-string primitive values safely.
                while (i < n && obj.charAt(i) != ',' && obj.charAt(i) != '}') i++;
            }
        }
        return null;
    }

    static String readJsonString(String s, int[] pos) {
        int i = pos[0];
        if (i >= s.length() || s.charAt(i) != '"') return null;
        i++;
        StringBuilder sb = new StringBuilder();
        while (i < s.length()) {
            char c = s.charAt(i++);
            if (c == '"') {
                pos[0] = i;
                return sb.toString();
            }
            if (c != '\\') {
                sb.append(c);
                continue;
            }
            if (i >= s.length()) return null;
            char esc = s.charAt(i++);
            switch (esc) {
                case '"' -> sb.append('"');
                case '\\' -> sb.append('\\');
                case '/' -> sb.append('/');
                case 'b' -> sb.append('\b');
                case 'f' -> sb.append('\f');
                case 'n' -> sb.append('\n');
                case 'r' -> sb.append('\r');
                case 't' -> sb.append('\t');
                case 'u' -> {
                    if (i + 4 > s.length()) return null;
                    sb.append((char) Integer.parseInt(s.substring(i, i + 4), 16));
                    i += 4;
                }
                default -> sb.append(esc);
            }
        }
        return null;
    }

    static void runServer() throws IOException {
        BufferedReader reader = new BufferedReader(new InputStreamReader(System.in, StandardCharsets.UTF_8));
        PrintStream out = new PrintStream(System.out, true, StandardCharsets.UTF_8);
        String line;
        while ((line = reader.readLine()) != null) {
            String trimmed = line.trim();
            if (trimmed.isEmpty()) continue;
            String resp;
            try {
                String op = jsonStringField(trimmed, "op");
                if ("ping".equals(op)) {
                    resp = "{\"ok\":true,\"pid\":" + ProcessHandle.current().pid() + "}";
                } else if ("shutdown".equals(op)) {
                    out.print("{\"ok\":true}\n");
                    out.flush();
                    break;
                } else {
                    String cfgPath = jsonStringField(trimmed, "config");
                    if (cfgPath == null || cfgPath.isBlank()) {
                        resp = "{\"ok\":false,\"rc\":1,\"error\":\"missing config field\"}";
                    } else {
                        int rc = run(Files.readAllLines(Path.of(cfgPath), StandardCharsets.UTF_8));
                        resp = "{\"ok\":true,\"rc\":" + rc + "}";
                    }
                }
            } catch (Throwable t) {
                String msg = t.getClass().getName() + ": " + (t.getMessage() == null ? "" : t.getMessage());
                resp = "{\"ok\":false,\"rc\":1,\"error\":" + json(msg) + "}";
            }
            out.print(resp + "\n");
            out.flush();
        }
    }

    static List<String> jsonStringArrayField(String obj, String field) {
        List<String> out = new ArrayList<>();
        int n = obj.length();
        int i = 0;
        while (i < n && Character.isWhitespace(obj.charAt(i))) i++;
        if (i >= n || obj.charAt(i) != '{') return out;
        i++;
        while (i < n) {
            while (i < n && (Character.isWhitespace(obj.charAt(i)) || obj.charAt(i) == ',')) i++;
            if (i >= n || obj.charAt(i) == '}') return out;
            if (obj.charAt(i) != '"') return out;
            int[] pos = {i};
            String key = readJsonString(obj, pos);
            if (key == null) return out;
            i = pos[0];
            while (i < n && Character.isWhitespace(obj.charAt(i))) i++;
            if (i >= n || obj.charAt(i) != ':') return out;
            i++;
            while (i < n && Character.isWhitespace(obj.charAt(i))) i++;
            if (i >= n) return out;
            if (obj.charAt(i) == '[') {
                i++;
                while (i < n) {
                    while (i < n && (Character.isWhitespace(obj.charAt(i)) || obj.charAt(i) == ',')) i++;
                    if (i >= n || obj.charAt(i) == ']') { i++; break; }
                    if (obj.charAt(i) == '"') {
                        pos[0] = i;
                        String item = readJsonString(obj, pos);
                        if (item == null) return out;
                        if (field.equals(key)) out.add(item);
                        i = pos[0];
                    } else {
                        while (i < n && obj.charAt(i) != ',' && obj.charAt(i) != ']') i++;
                    }
                }
                if (field.equals(key)) return out;
            } else if (obj.charAt(i) == '"') {
                pos[0] = i;
                if (readJsonString(obj, pos) == null) return out;
                i = pos[0];
            } else {
                while (i < n && obj.charAt(i) != ',' && obj.charAt(i) != '}') i++;
            }
        }
        return out;
    }

    static boolean jsonBoolField(String obj, String field) {
        int idx = obj.indexOf("\"" + field + "\"");
        if (idx < 0) return false;
        int colon = obj.indexOf(':', idx);
        if (colon < 0) return false;
        int i = colon + 1;
        while (i < obj.length() && Character.isWhitespace(obj.charAt(i))) i++;
        return obj.startsWith("true", i);
    }

    static int jsonIntField(String obj, String field, int defaultVal) {
        int idx = obj.indexOf("\"" + field + "\"");
        if (idx < 0) return defaultVal;
        int colon = obj.indexOf(':', idx);
        if (colon < 0) return defaultVal;
        int i = colon + 1;
        while (i < obj.length() && Character.isWhitespace(obj.charAt(i))) i++;
        if (i >= obj.length() || obj.startsWith("null", i)) return defaultVal;
        int start = i;
        if (obj.charAt(i) == '-') i++;
        while (i < obj.length() && Character.isDigit(obj.charAt(i))) i++;
        if (i == start) return defaultVal;
        try {
            return Integer.parseInt(obj.substring(start, i));
        } catch (NumberFormatException ignored) {
            return defaultVal;
        }
    }

    void loadAdapters(Path file) throws IOException {
        if (!Files.isRegularFile(file)) return;
        for (String line : Files.readAllLines(file, StandardCharsets.UTF_8)) {
            if (line.isBlank()) continue;
            String id = jsonStringField(line, "id");
            String symbol = jsonStringField(line, "symbol");
            String template = jsonStringField(line, "template");
            if (id == null || symbol == null || template == null) continue;
            List<String> params = jsonStringArrayField(line, "params");
            boolean positional = jsonBoolField(line, "positional");
            List<String> imports = jsonStringArrayField(line, "imports");
            int arity = jsonIntField(line, "arity", params.size());
            adapterRules.computeIfAbsent(symbol, k -> new ArrayList<>())
                .add(new AdapterRule(id, symbol, template, params, positional, imports, arity));
        }
    }

    String matchAdapter(List<String> candidates, List<String> args) {
        if (adapterRules.isEmpty()) return null;
        for (String key : candidates) {
            List<AdapterRule> list = adapterRules.get(key);
            if (list == null) continue;
            for (AdapterRule rule : list) {
                if (rule.arity() >= 0 && rule.arity() != args.size()) continue;
                String rendered = renderAdapter(rule, args);
                if (rendered != null) {
                    appliedAdapters.add(rule.id());
                    extraImports.addAll(rule.imports());
                    return rendered;
                }
            }
        }
        return null;
    }

    static String renderAdapter(AdapterRule rule, List<String> args) {
        // One pass: text that came from an argument is never searched for placeholders again.
        Map<String, String> byName = new HashMap<>();
        for (int i = 0; i < args.size(); i++) {
            if (rule.positional()) byName.put(Integer.toString(i), args.get(i));
            else if (i < rule.params().size()) byName.put(rule.params().get(i), args.get(i));
        }
        String t = rule.template();
        StringBuilder out = new StringBuilder();
        for (int i = 0; i < t.length(); ) {
            int close = t.charAt(i) == '{' ? t.indexOf('}', i) : -1;
            String arg = close < 0 ? null : byName.get(t.substring(i + 1, close));
            if (arg == null) out.append(t.charAt(i++));
            else { out.append(arg); i = close + 1; }
        }
        return out.toString();
    }

    static int run(List<String> lines) throws Exception {
        String out = null, main = null, cp = "", emitClasses = null, adaptersFile = null;
        List<String> sources = new ArrayList<>(), libraries = new ArrayList<>();
        for (String l : lines) {
            int k = l.indexOf(' ');
            if (k < 0) continue;
            String key = l.substring(0, k), val = l.substring(k + 1);
            switch (key) {
                case "out" -> out = val;
                case "main" -> main = val;
                case "classpath" -> cp = val;
                case "emitClasses" -> emitClasses = val;
                case "adapters" -> adaptersFile = val;
                case "source" -> sources.add(val);
                case "library" -> libraries.add(val);
                default -> throw new IllegalArgumentException("unknown directive: " + key);
            }
        }
        Path outDir = Path.of(out);
        Files.createDirectories(outDir);

        JavacTool tool = JavacTool.create();
        try (StandardJavaFileManager fm = tool.getStandardFileManager(null, Locale.ROOT, StandardCharsets.UTF_8)) {
        List<String> diagnostics = new ArrayList<>();
        boolean[] hasErrors = {false};
        DiagnosticListener<JavaFileObject> listener = d -> {
            if (d.getKind() != Diagnostic.Kind.ERROR) return;
            hasErrors[0] = true;
            String name = d.getSource() == null ? "<input>" : d.getSource().getName().replace('\\', '/');
            diagnostics.add(name + ":" + d.getLineNumber() + ": " + d.getMessage(Locale.ROOT));
        };
        List<String> options = new ArrayList<>(List.of("-proc:none", "-implicit:none", "-Xmaxerrs", "100", "-Xlint:none"));
        if (!cp.isBlank()) {
            options.add("-classpath");
            options.add(cp);
        }
        List<String> all = new ArrayList<>(sources);
        all.addAll(libraries);
        JavacTaskImpl task = (JavacTaskImpl) tool.getTask(null, fm, listener, options, null, fm.getJavaFileObjectsFromStrings(all));
        Context context = task.getContext();
        List<JCCompilationUnit> parsed = new ArrayList<>();
        for (var u : task.parse()) parsed.add((JCCompilationUnit) u);
        task.enter();
        if (hasErrors[0]) {
            writeReport(outDir, "source_error", diagnostics, Map.of(), List.of(), 0, 0);
            return 2;
        }
        task.analyze();
        if (hasErrors[0]) {
            writeReport(outDir, "source_error", diagnostics, Map.of(), List.of(), 0, 0);
            return 2;
        }

        JavaPythonTranslator tr = new JavaPythonTranslator(context);
        if (adaptersFile != null && !adaptersFile.isBlank()) {
            tr.loadAdapters(Path.of(adaptersFile));
        }
        for (JCCompilationUnit u : parsed) {
            new TreeScanner() {
                @Override public void visitClassDef(JCClassDecl c) {
                    if (c.sym != null) {
                        tr.decls.put(c.sym, c);
                        tr.units.put(c.sym, u);
                        tr.userClasses.add(c.sym);
                    }
                    super.visitClassDef(c);
                }
            }.scan(u);
        }
        tr.computeOverloads();

        StringBuilder bodyPy = new StringBuilder();
        List<ClassSymbol> ordered = tr.topologicalOrder();
        List<String> initialized = new ArrayList<>();
        int methodCount = 0;
        for (ClassSymbol cls : ordered) {
            JCClassDecl decl = tr.decls.get(cls);
            if (decl == null) continue;
            try {
                String code = tr.emitClass(cls, decl, initialized);
                bodyPy.append(code).append("\n");
                for (JCTree def : decl.defs) if (def instanceof JCMethodDecl) methodCount++;
            } catch (Unsupported u) {
                tr.errors.add(tr.loc(cls, u.at) + ": " + u.getMessage());
            }
        }
        // Java initializes a class when it is first used, after its superclass.
        Set<String> lazy = new HashSet<>(initialized);
        for (ClassSymbol cls : ordered) {
            String name = tr.clsName(cls), full = cls.flatname.toString(), simple = cls.name.toString();
            if (!full.equals(name) || simple.contains("_")) {
                bodyPy.append("_java_name(").append(name).append(", ").append(json(full)).append(", ").append(json(simple)).append(")\n");
            }
            for (Type t = cls.getSuperclass(); t != null && t.tsym instanceof ClassSymbol sup; t = sup.getSuperclass()) {
                if (lazy.contains(tr.clsName(sup))) lazy.add(name);
            }
            boolean inherits = false;
            for (Type t : tr.types.closure(cls.type)) inherits |= t.tsym != cls && t.tsym instanceof ClassSymbol sup && lazy.contains(tr.clsName(sup));
            if (lazy.contains(name)) bodyPy.append("_lazy(").append(name).append(")\n");
            else if (inherits) bodyPy.append("_lazy(").append(name).append(", False)\n");
        }
        if (main != null && !main.isBlank()) {
            String mainCls = null;
            for (ClassSymbol cls : ordered) {
                if (cls.getQualifiedName().toString().equals(main) || cls.flatname.toString().equals(main)) {
                    mainCls = tr.clsName(cls);
                    break;
                }
            }
            if (mainCls == null) {
                tr.errors.add("main class not found: " + main);
            } else {
                bodyPy.append("\nif __name__ == '__main__':\n");
                bodyPy.append("    _run_main(lambda _args: ").append(mainCls).append(".main(_args))\n");
            }
        }
        StringBuilder py = new StringBuilder();
        py.append("# Generated by umig java-python (javac 17 attributed AST)\n");
        py.append("from __future__ import annotations\n");
        Set<String> used = new HashSet<>();
        var ids = java.util.regex.Pattern.compile("\\w+").matcher(bodyPy);
        while (ids.find()) used.add(ids.group());
        used.retainAll(RUNTIME_NAMES);
        if (!used.isEmpty()) {
            py.append("from java_rt import (\n");
            StringBuilder line = new StringBuilder("   ");
            for (String n : new TreeSet<>(used)) {
                if (line.length() + n.length() > 96) {
                    py.append(line).append("\n");
                    line = new StringBuilder("   ");
                }
                line.append(" ").append(n).append(",");
            }
            py.append(line).append("\n)\n");
        }
        for (String imp : tr.extraImports) {
            py.append(imp.startsWith("import ") || imp.startsWith("from ") ? "" : "import ").append(imp).append("\n");
        }
        py.append("\n").append(bodyPy);

        if (!tr.errors.isEmpty()) {
            writeReport(outDir, "rejected", new ArrayList<>(tr.errors), tr.traps, List.of(), ordered.size(), methodCount);
            return 1;
        }
        Files.writeString(outDir.resolve("migrated.py"), py.toString(), StandardCharsets.UTF_8);
        boolean classesEmitted = false;
        if (emitClasses != null && !emitClasses.isBlank()) {
            Path classesDir = Path.of(emitClasses);
            Files.createDirectories(classesDir);
            javax.tools.JavaCompiler sysCompiler = ToolProvider.getSystemJavaCompiler();
            if (sysCompiler != null) {
                try (StandardJavaFileManager emitFm = sysCompiler.getStandardFileManager(null, Locale.ROOT, StandardCharsets.UTF_8)) {
                    List<String> emitOpts = new ArrayList<>(List.of("-encoding", "UTF-8", "-proc:none", "-d", classesDir.toString()));
                    if (!cp.isBlank()) {
                        emitOpts.add("-cp");
                        emitOpts.add(cp);
                    }
                    StringWriter errBuf = new StringWriter();
                    Boolean ok = sysCompiler.getTask(
                        errBuf,
                        emitFm,
                        null,
                        emitOpts,
                        null,
                        emitFm.getJavaFileObjectsFromStrings(all)
                    ).call();
                    if (Boolean.TRUE.equals(ok)) {
                        classesEmitted = true;
                    }
                }
            }
        }
        writeReport(outDir, "translated", List.of(), tr.traps, List.of("migrated.py"), ordered.size(), methodCount, classesEmitted, new ArrayList<>(tr.appliedAdapters));
        return 0;
        }
    }

    static void writeReport(Path outDir, String status, List<String> errors, Map<String, String> traps,
                            List<String> files, int classes, int methods) throws IOException {
        writeReport(outDir, status, errors, traps, files, classes, methods, false, List.of());
    }

    static void writeReport(Path outDir, String status, List<String> errors, Map<String, String> traps,
                            List<String> files, int classes, int methods, boolean classesEmitted,
                            List<String> appliedAdapters) throws IOException {
        StringBuilder sb = new StringBuilder("{\n");
        sb.append("  \"status\": ").append(json(status)).append(",\n");
        sb.append("  \"errors\": ").append(jsonList(errors)).append(",\n");
        sb.append("  \"traps\": {");
        boolean first = true;
        for (var e : traps.entrySet()) {
            sb.append(first ? "\n" : ",\n").append("    ").append(json(e.getKey())).append(": ").append(json(e.getValue()));
            first = false;
        }
        sb.append(first ? "},\n" : "\n  },\n");
        sb.append("  \"files\": ").append(jsonList(files)).append(",\n");
        sb.append("  \"counts\": {\"classes\": ").append(classes).append(", \"methods\": ").append(methods).append("},\n");
        if (!appliedAdapters.isEmpty()) {
            sb.append("  \"applied_adapters\": ").append(jsonList(appliedAdapters)).append(",\n");
        }
        sb.append("  \"classes_emitted\": ").append(classesEmitted).append("\n");
        sb.append("}\n");
        Files.writeString(outDir.resolve("report.json"), sb.toString(), StandardCharsets.UTF_8);
    }

    static final class Unsupported extends RuntimeException {
        final JCTree at;
        Unsupported(JCTree at, String msg) { super(msg); this.at = at; }
    }

    String loc(ClassSymbol cls, JCTree at) {
        JCCompilationUnit u = units.get(cls);
        if (u == null) return cls.flatname.toString();
        String file = u.sourcefile.getName().replace('\\', '/');
        if (at == null) return file;
        long line = u.getLineMap().getLineNumber(at.getStartPosition());
        return file + ":" + line;
    }

    // ---- name & overload resolution -------------------------------------------------------

    static String safeId(String name) {
        String clean = name.replace('$', '_');
        return PY_KEYWORDS.contains(clean) ? clean + "_" : clean;
    }

    String clsName(ClassSymbol c) {
        String qn = c.flatname.toString();
        if (!userClasses.contains(c)) {
            if (qn.equals("java.lang.String")) return "str";
            String mapped = RUNTIME_CLASSES.get(qn);
            if (mapped != null) return mapped;
        }
        String s = qn.replace('.', '_').replace('$', '_');
        return PY_KEYWORDS.contains(s) || PY_BUILTINS.contains(s) || RUNTIME_NAMES.contains(s) ? s + "_" : s;
    }

    void computeOverloads() {
        // Compute method names that have >1 overload within any user class hierarchy.
        Map<ClassSymbol, Map<String, Set<String>>> sigs = new HashMap<>();
        for (ClassSymbol c : userClasses) {
            Map<String, Set<String>> byName = sigs.computeIfAbsent(c, k -> new HashMap<>());
            JCClassDecl decl = decls.get(c);
            if (decl == null) continue;
            for (JCTree d : decl.defs) {
                if (d instanceof JCMethodDecl m && m.sym != null) {
                    String mn = m.sym.isConstructor() ? "<init>" : m.sym.name.toString();
                    byName.computeIfAbsent(mn, k -> new HashSet<>()).add(paramSig(m.sym));
                }
            }
        }
        // Propagate overload names down/up hierarchies so overriding methods share the exact same Python name.
        Set<String> globalOverloaded = new HashSet<>();
        for (ClassSymbol c : userClasses) {
            Map<String, Set<String>> combined = new HashMap<>();
            collectHierarchySigs(c, sigs, combined, new HashSet<>());
            Set<String> ov = overloadedNames.computeIfAbsent(c, k -> new HashSet<>());
            for (var e : combined.entrySet()) {
                if (e.getValue().size() > 1 && !e.getKey().equals("main")) {
                    ov.add(e.getKey());
                    if (!e.getKey().equals("<init>")) globalOverloaded.add(e.getKey());
                }
            }
        }
        for (ClassSymbol c : userClasses) {
            overloadedNames.get(c).addAll(globalOverloaded);
        }
    }

    void collectHierarchySigs(ClassSymbol c, Map<ClassSymbol, Map<String, Set<String>>> sigs,
                              Map<String, Set<String>> out, Set<ClassSymbol> seen) {
        if (c == null || !seen.add(c)) return;
        Map<String, Set<String>> here = sigs.get(c);
        if (here != null) {
            for (var e : here.entrySet()) out.computeIfAbsent(e.getKey(), k -> new HashSet<>()).addAll(e.getValue());
        }
        if (c.getSuperclass() != null && c.getSuperclass().tsym instanceof ClassSymbol sup) {
            collectHierarchySigs(sup, sigs, out, seen);
        }
        for (Type itf : c.getInterfaces()) {
            if (itf.tsym instanceof ClassSymbol is) collectHierarchySigs(is, sigs, out, seen);
        }
    }

    String paramSig(MethodSymbol method) {
        MethodSymbol m = overriddenRoot(method);
        StringBuilder sb = new StringBuilder();
        for (VarSymbol p : m.getParameters()) {
            sb.append(typeTag(p.type)).append('_');
        }
        return sb.toString();
    }

    String typeTag(Type t) {
        Type e = types.erasure(t);
        if (e.isPrimitive()) {
            return switch (e.getTag()) {
                case BOOLEAN -> "Z";
                case BYTE -> "B";
                case SHORT -> "S";
                case CHAR -> "C";
                case INT -> "I";
                case LONG -> "J";
                case FLOAT -> "F";
                case DOUBLE -> "D";
                default -> e.toString().toUpperCase(Locale.ROOT);
            };
        }
        if (e.getTag() == TypeTag.ARRAY) return "A" + typeTag(((Type.ArrayType) e).elemtype);
        return e.tsym.flatName().toString().replace('.', '_').replace('$', '_');
    }

    String methodName(MethodSymbol m) {
        if (m.isConstructor()) {
            ClassSymbol owner = m.enclClass();
            boolean ov = overloadedNames.getOrDefault(owner, Set.of()).contains("<init>");
            return ov ? "_ctor_" + paramSig(m) : "_ctor";
        }
        String raw = m.name.toString();
        ClassSymbol owner = m.enclClass();
        String name = safeId(raw);
        if (owner == null) return name;
        MethodSymbol root = overriddenRoot(m);
        // the runtime calls what overrides a library method by its plain name
        boolean library = !userClasses.contains(root.enclClass()) && !inheritsRuntimeStream(owner);
        if (!library && overloadedNames.getOrDefault(owner, Set.of()).contains(raw)) name += "__" + paramSig(m);
        if ((m.flags() & Flags.PRIVATE) != 0 && !m.isStatic() && sharesMethodName(owner, m)) name += "_of_" + clsName(owner);
        return name;
    }

    List<ClassSymbol> topologicalOrder() {
        List<ClassSymbol> out = new ArrayList<>();
        Set<ClassSymbol> visited = new HashSet<>();
        for (ClassSymbol c : userClasses) topoVisit(c, visited, out);
        return out;
    }

    void topoVisit(ClassSymbol c, Set<ClassSymbol> visited, List<ClassSymbol> out) {
        if (!userClasses.contains(c) || !visited.add(c)) return;
        Type sup = c.getSuperclass();
        if (sup != null && sup.tsym instanceof ClassSymbol sc) topoVisit(sc, visited, out);
        for (Type itf : c.getInterfaces()) {
            if (itf.tsym instanceof ClassSymbol ic) topoVisit(ic, visited, out);
        }
        out.add(c);
    }

    // ---- emission context -----------------------------------------------------------------

    ClassSymbol curClass;
    boolean curStatic;
    String curSelf = "self";
    Type curRet;

    boolean inheritsRuntimeStream(ClassSymbol cls) {
        for (Type t = cls.getSuperclass(); t != null && t.tsym instanceof ClassSymbol c; t = c.getSuperclass()) {
            if (RUNTIME_SUPERCLASSES.contains(c.flatName().toString())) return true;
        }
        return false;
    }

    String emitClass(ClassSymbol cls, JCClassDecl decl, List<String> clinitCalls) {
        ClassSymbol prevCls = curClass;
        curClass = cls;
        localNames.clear();
        loopDepth = 0;
        StringBuilder sb = new StringBuilder();
        String name = clsName(cls);

        List<ClassSymbol> supers = new ArrayList<>();
        boolean isEnum = (cls.flags() & Flags.ENUM) != 0 && !cls.name.isEmpty();
        boolean isInterface = (cls.flags() & Flags.INTERFACE) != 0;
        boolean isRecord = (cls.flags() & Flags.RECORD) != 0;
        ClassSymbol superCls = !isInterface && cls.getSuperclass() != null && cls.getSuperclass().tsym instanceof ClassSymbol sc ? sc : null;
        boolean hasUserSuper = superCls != null && userClasses.contains(superCls);
        String superName = superCls == null ? "" : superCls.flatName().toString();
        boolean hasSuper = hasUserSuper || RUNTIME_SUPERCLASSES.contains(superName);
        boolean isStdExcSuper = !hasSuper && !superName.isEmpty() && !superName.equals("java.lang.Object") && !isEnum && !isRecord;
        if (isStdExcSuper && !EXTENSIBLE.contains(superName) && !STD_EXCEPTIONS.contains(superName)) {
            throw new Unsupported(decl, "class extends " + superName + ", which has no counterpart to extend");
        }
        for (Type t : cls.getInterfaces()) if (t.tsym instanceof ClassSymbol ic && userClasses.contains(ic)) supers.add(ic);
        if (superCls != null && hasUserSuper) supers.add(0, superCls);
        List<String> bases = new ArrayList<>();
        if (!hasUserSuper && !isInterface) bases.add(isEnum ? "JEnum" : superCls == null || isRecord ? "JObject" : clsName(superCls));
        for (ClassSymbol s : supers) {
            // Python wants a class before its own supertypes, and those are bases of it already
            boolean implied = false;
            for (ClassSymbol o : supers) implied |= o != s && o.isSubClass(s, types);
            if (!implied && !bases.contains(clsName(s))) bases.add(clsName(s));
        }
        List<JCVariableDecl> staticFields = new ArrayList<>(), instanceFields = new ArrayList<>(), enumConsts = new ArrayList<>();
        List<JCTree> staticInits = new ArrayList<>(), instanceInits = new ArrayList<>();
        List<JCMethodDecl> ctors = new ArrayList<>(), methods = new ArrayList<>();
        for (JCTree def : decl.defs) {
            if (def instanceof JCVariableDecl v) {
                if ((v.mods.flags & Flags.ENUM) != 0) enumConsts.add(v);
                else if (v.sym.isStatic() || isInterface) {
                    staticFields.add(v);
                    if (v.init != null && v.sym.getConstValue() == null) staticInits.add(v);
                } else {
                    instanceFields.add(v);
                    if (v.init != null) instanceInits.add(v);
                }
            } else if (def instanceof JCBlock b) {
                ((b.flags & Flags.STATIC) != 0 ? staticInits : instanceInits).add(b);
            } else if (def instanceof JCMethodDecl m) {
                (m.sym.isConstructor() ? ctors : methods).add(m);
            }
        }

        boolean initializes = !staticInits.isEmpty() || isEnum;
        if (initializes) bases.add("metaclass=_Lazy");
        sb.append("class ").append(name).append(bases.isEmpty() ? "" : "(" + String.join(", ", bases) + ")").append(":\n");
        // What a class has before it is initialized: constants have their values, everything else its default.
        for (JCVariableDecl f : staticFields) {
            boolean constant = f.sym.getConstValue() != null;
            sb.append("    ").append(fieldName(f.sym)).append(" = ").append(constant ? coerceExpr(f.init, f.type) : defaultVal(f.type)).append("\n");
        }
        if (initializes) {
            StringJoiner constants = new StringJoiner(", ", "    _constants = {", "}\n");
            for (JCVariableDecl f : staticFields) if (f.sym.getConstValue() != null) constants.add(json(fieldName(f.sym)));
            if (constants.length() > 20) sb.append(constants);
            sb.append("    @classmethod\n    def _clinit(cls):\n");
            curStatic = true;
            curSelf = "cls";
            curRet = syms.voidType;
            int ord = 0;
            for (JCVariableDecl ec : enumConsts) {
                JCNewClass nc = (JCNewClass) ec.init;
                MethodSymbol ctor = (MethodSymbol) nc.constructor;
                int ordinal = ord++;
                sb.append(flush("        ", () -> {
                    String target = "_e_" + safeId(ec.name.toString());
                    String kind = nc.def == null ? "cls" : clsName(nc.def.sym);
                    return "        " + target + " = object.__new__(" + kind + ")\n"
                        + "        " + target + "._name = " + json(ec.name.toString()) + "\n"
                        + "        " + target + "._ordinal = " + ordinal + "\n"
                        + "        " + target + "._init_fields()\n"
                        + "        " + target + "." + methodName(ctor) + emitArgs(nc.args, ctor, nc.varargsElement) + "\n"
                        + "        cls." + safeId(ec.name.toString()) + " = " + target + "\n";
                }));
            }
            if (isEnum) {
                StringJoiner j = new StringJoiner(", ");
                for (JCVariableDecl ec : enumConsts) j.add("cls." + safeId(ec.name.toString()));
                sb.append("        cls._values_list = [").append(j).append("]\n");
            }
            sb.append(emitInits(staticInits, "cls"));
            clinitCalls.add(name);
        }
        if (isEnum) {
            sb.append("    @classmethod\n    def values(cls):\n        return JArray(cls._values_list)\n");
            sb.append("    @classmethod\n    def valueOf(cls, name):\n");
            sb.append("        for _v in cls._values_list:\n            if _v._name == name: return _v\n");
            sb.append("        if name is None: raise JNullPointerException('Name is null')\n");
            sb.append("        raise JIllegalArgumentException(").append(json("No enum constant " + cls.fullname + ".")).append(" + name)\n");
        }

        curStatic = false;
        curSelf = "self";
        curRet = syms.voidType;
        // The constructor of a superclass runs before the initializers, so with one they are a method of their own.
        boolean separate = hasSuper || isStdExcSuper;
        if (!isInterface) {
            sb.append("    def _init_fields(self):\n");
            StringBuilder body = new StringBuilder();
            if (hasSuper) body.append("        super()._init_fields()\n");
            Set<JCTree> simple = new HashSet<>();
            for (JCVariableDecl f : instanceFields) {
                boolean now = f.init != null && !separate && instanceInits.indexOf(f) == simple.size();
                if (now) simple.add(f);
                String value = f.init == null || !now ? defaultVal(f.type) : null;
                body.append(flush("        ", () -> "        self." + fieldName(f.sym) + " = " + (value != null ? value : coerceExpr(f.init, f.type)) + "\n"));
            }
            List<JCTree> rest = new ArrayList<>(instanceInits);
            rest.removeAll(simple);
            if (!separate) body.append(emitInits(rest, "self"));
            sb.append(body.length() == 0 ? "        pass\n" : body);
            if (separate && !rest.isEmpty()) {
                sb.append("    def _init_").append(name).append("(self):\n").append(emitInits(rest, "self"));
            }
            separate &= !rest.isEmpty();
        }

        if (ctors.isEmpty() && !isInterface) throw new Unsupported(decl, "class without a constructor");
        for (JCMethodDecl m : ctors) {
            sb.append(emitCtor(cls, m, instanceFields, isRecord, hasSuper, isStdExcSuper, separate && !isInterface));
        }
        Set<String> declared = new HashSet<>();
        for (JCMethodDecl m : methods) {
            if (isEnum && (m.mods.flags & Flags.SYNTHETIC) != 0) continue;
            if (isEnum && m.sym.name.contentEquals("values") && m.params.isEmpty()) continue;
            if (isEnum && m.sym.name.contentEquals("valueOf") && m.params.size() == 1 && isString(m.params.get(0).type)) continue;
            if (isRecord && (m.mods.flags & Flags.GENERATED_MEMBER) != 0) continue;
            if (m.body == null && (m.mods.flags & Flags.NATIVE) != 0) throw new Unsupported(m, "native method");
            if (m.body == null) continue;
            if ((m.mods.flags & Flags.SYNCHRONIZED) != 0 && false) continue;
            declared.add(m.name + "/" + m.params.size());
            sb.append(emitMethod(cls, m));
            sb.append(emitAliases(cls, m.sym));
        }
        // The library calls read() and write(int) of a user's stream by their plain names, whatever overload it wants.
        if (inheritsRuntimeStream(cls)) {
            for (String overloaded : List.of("read", "write")) {
                StringJoiner own = new StringJoiner(", ", "{", "}");
                for (JCMethodDecl m : methods) {
                    if (!m.name.contentEquals(overloaded) || (m.mods.flags & (Flags.STATIC | Flags.ABSTRACT)) != 0) continue;
                    boolean one = m.params.size() == 1 && m.params.get(0).type.isPrimitive();
                    own.add((one ? "'int'" : String.valueOf(m.params.size())) + ": " + methodName(m.sym));
                }
                if (own.length() > 2) sb.append("    ").append(overloaded).append(" = _Overloads(").append(own).append(")\n");
            }
        }
        if (isRecord) sb.append(emitRecordMembers(cls, instanceFields, declared));
        if (!isInterface && !isEnum && !(cls.name.isEmpty() && (cls.flags() & Flags.ENUM) != 0)) {
            for (JCMethodDecl m : ctors) sb.append(emitFactory(cls, m));
        }
        if (sb.toString().endsWith(":\n")) sb.append("    pass\n");
        curClass = prevCls;
        return sb.toString();
    }

    String emitCtor(ClassSymbol cls, JCMethodDecl m, List<JCVariableDecl> instanceFields, boolean isRecord, boolean hasSuper, boolean isStdExcSuper, boolean separate) {
        localNames.clear();
        curStatic = false;
        curSelf = "self";
        curRet = syms.voidType;
        StringBuilder sb = new StringBuilder();
        List<String> ps = new ArrayList<>(List.of("self"));
        for (JCVariableDecl p : m.params) ps.add(allocLocal(p.sym));
        sb.append("    def ").append(methodName(m.sym)).append("(").append(String.join(", ", ps)).append("):\n");
        StringBuilder body = new StringBuilder();
        List<JCStatement> stats = m.body.stats;
        JCMethodInvocation first = !stats.isEmpty() && stats.get(0) instanceof JCExpressionStatement es && es.expr instanceof JCMethodInvocation inv
            && (TreeInfo.name(inv.meth).contentEquals("this") || TreeInfo.name(inv.meth).contentEquals("super")) ? inv : null;
        boolean delegates = false;
        String call = null;
        if (first != null) {
            stats = stats.subList(1, stats.size());
            MethodSymbol target = (MethodSymbol) TreeInfo.symbol(first.meth);
            delegates = TreeInfo.name(first.meth).contentEquals("this");
            if (delegates) call = "self." + methodName(target);
            else if (hasSuper) call = "super()." + (userClasses.contains(target.enclClass()) ? methodName(target) : "_ctor");
            else if (isStdExcSuper) call = "super().__init__";
            if (call != null) {
                String c = call;
                body.append(flush("        ", () -> "        " + c + emitArgs(first.args, target, first.varargsElement) + "\n"));
            }
        } else if (hasSuper) {
            body.append("        super()._ctor()\n");
        } else if (isStdExcSuper) {
            body.append("        super().__init__()\n");
        }
        if (separate && !delegates) body.append("        self._init_").append(clsName(cls)).append("()\n");
        for (JCStatement st : stats) body.append(emitStmt(st, "        ", ""));
        if (isRecord && (m.mods.flags & (Flags.GENERATEDCONSTR | Flags.COMPACT_RECORD_CONSTRUCTOR)) != 0) {
            // javac assigns the components itself in these two kinds of constructors, but only when it generates code
            boolean assigned = body.toString().contains("self._rec_");
            for (int i = 0; !assigned && i < instanceFields.size(); i++) {
                body.append("        self.").append(fieldName(instanceFields.get(i).sym)).append(" = ").append(ps.get(i + 1)).append("\n");
            }
        }
        return sb.append(body.length() == 0 ? "        pass\n" : body).toString();
    }

    String emitMethod(ClassSymbol cls, JCMethodDecl m) {
        localNames.clear();
        boolean isStatic = m.sym.isStatic();
        curStatic = isStatic;
        curSelf = isStatic ? clsName(cls) : "self";
        curRet = m.sym.getReturnType();
        List<String> ps = new ArrayList<>();
        if (!isStatic) ps.add("self");
        for (JCVariableDecl p : m.params) {
            String pn = allocLocal(p.sym);
            ps.add(isIntegral(p.type) ? pn + ": int" : pn);
        }
        return (isStatic ? "    @staticmethod\n" : "") + "    def " + methodName(m.sym) + "(" + String.join(", ", ps) + "):\n"
            + emitBlockBody(m.body.stats, "        ");
    }

    // ---- statements -----------------------------------------------------------------------

    String emitBlockBody(List<JCStatement> stats, String ind) {
        StringBuilder sb = new StringBuilder();
        for (JCStatement st : stats) sb.append(emitStmt(st, ind, ""));
        return sb.length() == 0 ? ind + "pass\n" : sb.toString();
    }

    String emitStmt(JCStatement st, String ind, String label) {
        return flush(ind, () -> emitStmt0(st, ind, label));
    }

    static final class VCReturnMarker extends JCStatement {
        @Override public void accept(Visitor v) {}
        @Override public <R, D> R accept(com.sun.source.tree.TreeVisitor<R, D> v, D d) { return null; }
        @Override public Kind getKind() { return Kind.EMPTY_STATEMENT; }
        @Override public Tag getTag() { return Tag.SKIP; }
    }

    // ---- jumps ----------------------------------------------------------------------------

    /** Jumps that Python's own {@code break} or {@code continue} cannot make; they are raised as exceptions. */
    final Set<JCTree> farJumps = Collections.newSetFromMap(new IdentityHashMap<>());
    final Map<JCTree, String> jumpLabels = new IdentityHashMap<>();
    /** What a loop runs between its body and its next test, which a direct {@code continue} has to run first. */
    final Map<JCTree, String> loopSteps = new IdentityHashMap<>();

    record Jumps(JCTree target, String label, boolean farBreak, boolean farContinue) {}

    static JCTree jumpTarget(JCTree t) {
        while (t instanceof JCLabeledStatement ls) t = ls.body;
        return t;
    }

    static boolean isLoop(JCTree t) {
        return t instanceof JCWhileLoop || t instanceof JCDoWhileLoop || t instanceof JCForLoop || t instanceof JCEnhancedForLoop;
    }

    static boolean ruleStyle(JCSwitch sw) {
        return !sw.cases.isEmpty() && sw.cases.get(0).caseKind == CaseTree.CaseKind.RULE;
    }

    /** Finds the jumps in {@code body} that end or continue {@code target}, and which of them have to be raised. */
    Jumps jumps(JCTree target, JCTree body, String label, boolean hasStep) {
        // a colon-style switch is a Python loop of its own, and a rule-style switch or a block is none
        boolean loop = target instanceof JCSwitch sw ? !ruleStyle(sw) : isLoop(target);
        boolean[] far = new boolean[2];
        new TreeScanner() {
            int loops = 0, tries = 0;
            void inLoop(Runnable r) { loops++; r.run(); loops--; }
            @Override public void visitDoLoop(JCDoWhileLoop t) { inLoop(() -> super.visitDoLoop(t)); }
            @Override public void visitWhileLoop(JCWhileLoop t) { inLoop(() -> super.visitWhileLoop(t)); }
            @Override public void visitForLoop(JCForLoop t) { inLoop(() -> super.visitForLoop(t)); }
            @Override public void visitForeachLoop(JCEnhancedForLoop t) { inLoop(() -> super.visitForeachLoop(t)); }
            @Override public void visitSwitch(JCSwitch t) { if (t == target || ruleStyle(t)) super.visitSwitch(t); else inLoop(() -> super.visitSwitch(t)); }
            @Override public void visitTry(JCTry t) { tries++; super.visitTry(t); tries--; }
            @Override public void visitLambda(JCLambda t) { }
            @Override public void visitClassDef(JCClassDecl t) { }
            @Override public void visitBreak(JCBreak t) {
                if (jumpTarget(t.target) == target && (!loop || loops > 0)) { farJumps.add(t); far[0] = true; }
            }
            @Override public void visitContinue(JCContinue t) {
                // inside a try, the step would run before the finally block and under the catch clauses
                if (jumpTarget(t.target) == target && (loops > 0 || hasStep && tries > 0)) { farJumps.add(t); far[1] = true; }
            }
        }.scan(body);
        if (far[0] || far[1]) jumpLabels.put(target, label.isEmpty() ? "_L" + (++tmpCounter) : label);
        return new Jumps(target, jumpLabels.get(target), far[0], far[1]);
    }

    static String indent(String lines, String ind) {
        return lines.isEmpty() ? "" : lines.lines().map(x -> ind + x + "\n").reduce("", String::concat);
    }

    /** Emits what {@code body} makes, inside a {@code try} when a jump out of it is raised. */
    String catchBreak(Jumps j, String ind, java.util.function.Function<String, String> body) {
        if (!j.farBreak) return body.apply(ind);
        return ind + "try:\n" + body.apply(ind + "    ") + ind + "except _Break as _b:\n"
            + ind + "    if _b.label != " + json(j.label) + ": raise\n";
    }

    String emitLoop(Jumps j, String head, JCStatement body, String step, String ind) {
        loopSteps.put(j.target, step);
        loopDepth++;
        String first = pendingHead;
        pendingHead = "";
        String loop = catchBreak(j, ind, bi -> {
            StringBuilder sb = new StringBuilder(bi).append(head);
            String in = bi + "    ";
            sb.append(indent(first, in));
            if (j.farContinue) {
                sb.append(in).append("try:\n").append(emitStmtAsBlock(body, in + "    "));
                sb.append(in).append("except _Continue as _c:\n");
                sb.append(in).append("    if _c.label != ").append(json(j.label)).append(": raise\n");
            } else {
                sb.append(emitStmtAsBlock(body, in));
            }
            return sb.append(indent(step, in)).toString();
        });
        loopDepth--;
        return loop;
    }

    String emitStmtAsBlock(JCStatement st, String ind) {
        if (st instanceof JCBlock b) return emitBlockBody(b.stats, ind);
        return emitStmt(st, ind, "");
    }

    String caseLabelCond(String sel, JCCase c, Type selType) {
        List<String> parts = new ArrayList<>();
        for (JCCaseLabel lbl : c.labels) {
            if (!(lbl instanceof JCExpression cl)) throw new Unsupported(c, "case label " + lbl);
            if (selType != null && (selType.tsym.flags() & Flags.ENUM) != 0 && cl instanceof JCIdent id) {
                String type = clsName((ClassSymbol) types.erasure(selType).tsym);
                if (!userClasses.contains(types.erasure(selType).tsym)) throw new Unsupported(c, "switch on " + selType);
                parts.add(sel + " is " + type + "." + safeId(id.name.toString()));
            } else {
                parts.add(sel + " == " + emitExpr(cl));
            }
        }
        return parts.isEmpty() ? "True" : String.join(" or ", parts);
    }

    String emitExprStmt(JCExpression e, String ind) {
        JCExpression expr = TreeInfo.skipParens(e);
        if (expr instanceof JCAssign a) {
            Place p = place(a.lhs, a.rhs);
            String value = coerceExpr(a.rhs, a.lhs.type);
            StringBuilder sb = new StringBuilder();
            for (String s : p.setup) sb.append(ind).append(asStatement(s)).append("\n");
            return sb.append(ind).append(p.read).append(" = ").append(value).append("\n").toString();
        }
        boolean step = expr instanceof JCUnary u && u.getTag().isIncOrDecUnaryOp();
        if (step || expr instanceof JCAssignOp) {
            JCExpression target = step ? ((JCUnary) expr).arg : ((JCAssignOp) expr).lhs;
            Place p = place(target, step ? null : ((JCAssignOp) expr).rhs);
            StringBuilder sb = new StringBuilder();
            for (String s : p.setup) sb.append(ind).append(asStatement(s)).append("\n");
            return sb.append(ind).append(p.read).append(" = ").append(updated(expr, p.read)).append("\n").toString();
        }
        return ind + emitExpr(expr) + "\n";
    }

    // ---- expressions ----------------------------------------------------------------------

    String allocLocal(VarSymbol sym) {
        String base = safeId(sym.name.toString());
        if (PY_BUILTINS.contains(base)) {
            base = base + "_";
        }
        if (localNames.containsValue(base) && !base.equals(localNames.get(sym))) {
            base = base + "_" + (++tmpCounter);
        }
        localNames.put(sym, base);
        return base;
    }

    String defaultVal(Type t) {
        if (t == null) return "None";
        return switch (t.getTag()) {
            case BYTE, SHORT, INT, LONG, CHAR -> "0";
            case FLOAT, DOUBLE -> "0.0";
            case BOOLEAN -> "False";
            default -> "None";
        };
    }

    boolean isInt(Type t) { return t != null && t.getTag() == TypeTag.INT; }
    boolean isLong(Type t) { return t != null && t.getTag() == TypeTag.LONG; }
    boolean isByte(Type t) { return t != null && t.getTag() == TypeTag.BYTE; }
    boolean isShort(Type t) { return t != null && t.getTag() == TypeTag.SHORT; }
    boolean isChar(Type t) { return t != null && t.getTag() == TypeTag.CHAR; }
    boolean isBoxedChar(Type t) { return t != null && types.erasure(t).tsym instanceof ClassSymbol cs && cs.flatname.toString().equals("java.lang.Character"); }
    boolean isCharLike(Type t) { return isChar(t) || isBoxedChar(t); }
    boolean isFloat(Type t) { return t != null && t.getTag() == TypeTag.FLOAT; }
    boolean isDouble(Type t) { return t != null && t.getTag() == TypeTag.DOUBLE; }
    boolean isString(Type t) { return t != null && types.erasure(t).tsym == syms.stringType.tsym; }
    boolean isIntegral(Type t) { return t != null && (isByte(t) || isShort(t) || isInt(t) || isLong(t) || isChar(t)); }

    String narrow(String expr, Type t) {
        return switch (t.getTag()) {
            case BYTE -> "_i8(" + expr + ")";
            case SHORT -> "_i16(" + expr + ")";
            case INT -> "_i32(" + expr + ")";
            case LONG -> "_i64(" + expr + ")";
            case CHAR -> "_u16(" + expr + ")";
            case FLOAT -> "_f32(" + expr + ")";
            default -> expr;
        };
    }

    String coerceExpr(JCExpression expr, Type target) {
        if (target != null && target.isPrimitive() && expr.type != null && expr.type.constValue() instanceof Number k && !(TreeInfo.skipParens(expr) instanceof JCLiteral)
                && (isDouble(target) || isFloat(target)) && isIntegral(expr.type)) return emitConstant(k, target);
        if (target != null && isDouble(target) && expr instanceof JCLiteral lit && isIntegral(lit.type)) return emitConstant((Number) lit.value, target);
        return coerceCode(emitExpr(expr), expr.type, target);
    }

    String emitLValue(JCExpression e) {
        return place(e, null).read;
    }

    String emitExpr(JCExpression e) {
        if (e == null) return "None";
        if (e instanceof RawExpr raw) return raw.code;
        if (e instanceof JCParens p) return p.expr instanceof JCIdent || p.expr instanceof JCLiteral ? emitExpr(p.expr) : "(" + emitExpr(p.expr) + ")";
        if (e instanceof JCLiteral lit) return emitLiteral(lit);
        if (e instanceof JCIdent id) return emitIdent(id);
        if (e instanceof JCFieldAccess fa) return emitFieldAccess(fa);
        if (e instanceof JCArrayAccess aa) return emitExpr(aa.indexed) + "[" + coerceExpr(aa.index, syms.intType) + "]";
        if (e instanceof JCAssign a) {
            Place p = place(a.lhs, a.rhs);
            return inSetup(p, p.store(coerceExpr(a.rhs, a.lhs.type)));
        }
        if (e instanceof JCAssignOp ao) {
            Place p = place(ao.lhs, ao.rhs);
            return inSetup(p, p.store(updated(ao, p.read)));
        }
        if (e instanceof JCUnary u) return emitUnary(u);
        if (e instanceof JCBinary b) return emitBinary(b);
        if (e instanceof JCConditional c) {
            String test = emitCond(c.cond);   // first, as it may bind a name that the rest uses
            return "(" + coerceExpr(c.truepart, c.type) + " if " + test + " else " + coerceExpr(c.falsepart, c.type) + ")";
        }
        if (e instanceof JCTypeCast tc) return emitCast(tc);
        if (e instanceof JCInstanceOf io) {
            String v = emitExpr(io.expr);
            if (io.pattern instanceof JCBindingPattern bp) {
                String vn = allocLocal(bp.var.sym);
                return typeTest(e, "(" + vn + " := " + v + ")", bp.var.type);
            }
            return typeTest(e, v, io.pattern.type);
        }
        if (e instanceof JCMethodInvocation inv) return emitCall(inv);
        if (e instanceof JCNewClass nc) return emitNewClass(nc);
        if (e instanceof JCNewArray na) return emitNewArray(na);
        if (e instanceof JCLambda lam) return emitLambda(lam);
        if (e instanceof JCMemberReference mr) return emitMemberRef(mr);
        if (e instanceof JCSwitchExpression se) return emitSwitchExpr(se);
        throw new Unsupported(e, "unsupported expression: " + e.getClass().getSimpleName());
    }

    String emitLiteral(JCLiteral lit) {
        return switch (lit.typetag) {
            case BOT -> "None";
            case BOOLEAN -> ((Integer) lit.value) != 0 ? "True" : "False";
            case CHAR, BYTE, SHORT, INT -> String.valueOf(_toInt(lit.value));
            case LONG -> String.valueOf(((Number) lit.value).longValue());
            case FLOAT, DOUBLE -> emitConstant((Number) lit.value, lit.typetag == TypeTag.FLOAT ? syms.floatType : syms.doubleType);
            case CLASS -> json(lit.value.toString());
            default -> String.valueOf(lit.value);
        };
    }

    static int _toInt(Object v) {
        if (v instanceof Number n) return n.intValue();
        return 0;
    }

    /** The object an unqualified member of {@code owner} belongs to: this one, or one that this one was made in. */
    String selfFor(ClassSymbol owner) {
        String self = curSelf;
        ClassSymbol c = curClass;
        while (c != null && c != owner && !c.isSubClass(owner, types)) {
            if (!hasOuter(c)) return self;
            self += "._outer_" + clsName(c);
            c = c.owner.enclClass();
        }
        return self;
    }

    String emitIdent(JCIdent id) {
        String n = id.name.toString();
        if (n.equals("this")) return curSelf;
        if (n.equals("super")) return "super()";
        if (!(id.sym instanceof VarSymbol vs)) return id.sym instanceof ClassSymbol c ? clsName(c) : safeId(n);
        if (vs.owner instanceof ClassSymbol owner) {
            if (!vs.isStatic()) return selfFor(owner) + "." + fieldName(vs);
            return userClasses.contains(owner) ? clsName(owner) + "." + fieldName(vs) : libraryField(owner.flatname.toString(), n);
        }
        if (localNames.containsKey(vs)) return localNames.get(vs);
        if (vs.getConstValue() != null) return constantText(vs.getConstValue(), vs.type);
        // a variable of the method around this local class, which its object keeps
        String self = curSelf;
        for (ClassSymbol c = curClass; c != null; c = c.owner.enclClass()) {
            if (captures(c).contains(vs)) return self + "._cap_" + n;
            if (!hasOuter(c)) break;
            self += "._outer_" + clsName(c);
        }
        return safeId(n);
    }

    String emitFieldAccess(JCFieldAccess fa) {
        String n = fa.name.toString();
        if (n.equals("class")) {
            if (fa.selected.type.tsym instanceof ClassSymbol cs && userClasses.contains(cs)) return "_JClass(" + clsName(cs) + ")";
            return "_jclass(" + json(fa.selected.type.tsym.flatName().toString()) + ")";
        }
        if (n.equals("this")) return selfFor((ClassSymbol) fa.selected.type.tsym);
        if (n.equals("length") && fa.selected.type != null && fa.selected.type.getTag() == TypeTag.ARRAY) return "len(" + emitExpr(fa.selected) + ")";
        if (!(fa.sym instanceof VarSymbol vs)) return fa.sym instanceof ClassSymbol c ? clsName(c) : emitExpr(fa.selected) + "." + safeId(n);
        if (!vs.isStatic()) return emitOwner(fa) + "." + fieldName(vs);
        ClassSymbol owner = vs.enclClass();
        return userClasses.contains(owner) ? clsName(owner) + "." + fieldName(vs) : libraryField(owner.flatname.toString(), n);
    }

    String mapStaticField(String owner, String n) {
        return switch (owner + "#" + n) {
            case "java.lang.System#in" -> "JSystem.in_";
            case "java.lang.System#out" -> "JSystem.out";
            case "java.lang.System#err" -> "JSystem.err";
            case "java.lang.Math#PI" -> "JMath.PI";
            case "java.lang.Math#E" -> "JMath.E";
            case "java.lang.Integer#MAX_VALUE" -> "JInteger.MAX_VALUE";
            case "java.lang.Integer#MIN_VALUE" -> "JInteger.MIN_VALUE";
            case "java.lang.Integer#SIZE", "java.lang.Float#SIZE" -> "32";
            case "java.lang.Long#SIZE", "java.lang.Double#SIZE" -> "64";
            case "java.lang.Byte#SIZE" -> "8";
            case "java.lang.Short#SIZE", "java.lang.Character#SIZE" -> "16";
            case "java.lang.Boolean#TRUE" -> "True";
            case "java.lang.Boolean#FALSE" -> "False";
            case "java.lang.Float#MAX_VALUE" -> "3.4028234663852886E38";
            case "java.lang.Float#MIN_VALUE" -> "1.401298464324817E-45";
            case "java.lang.Float#NaN" -> "JDouble.NaN";
            case "java.lang.Float#POSITIVE_INFINITY" -> "JDouble.POSITIVE_INFINITY";
            case "java.lang.Float#NEGATIVE_INFINITY" -> "JDouble.NEGATIVE_INFINITY";
            case "java.lang.Double#MIN_NORMAL" -> "2.2250738585072014E-308";
            case "java.lang.String#CASE_INSENSITIVE_ORDER" -> "JComparator(_jstr_cmp_ic)";
            case "java.util.Locale#ROOT", "java.util.Locale#US", "java.util.Locale#ENGLISH" -> "None";
            case "java.util.regex.Pattern#CASE_INSENSITIVE" -> "2";
            case "java.util.regex.Pattern#MULTILINE" -> "8";
            case "java.util.regex.Pattern#DOTALL" -> "32";
            case "java.math.BigDecimal#ZERO" -> "JBigDecimal.ZERO";
            case "java.math.BigDecimal#ONE" -> "JBigDecimal.ONE";
            case "java.math.BigDecimal#TEN" -> "JBigDecimal.TEN";
            case "java.math.RoundingMode#UNNECESSARY" -> "JRoundingMode.UNNECESSARY";
            case "java.math.BigInteger#TWO" -> "JBigInteger.TWO";
            case "java.lang.Integer#BYTES" -> "4";
            case "java.lang.Long#MAX_VALUE" -> "JLong.MAX_VALUE";
            case "java.lang.Long#MIN_VALUE" -> "JLong.MIN_VALUE";
            case "java.lang.Long#BYTES" -> "8";
            case "java.lang.Byte#MAX_VALUE" -> "127";
            case "java.lang.Byte#MIN_VALUE" -> "-128";
            case "java.lang.Byte#BYTES" -> "1";
            case "java.lang.Short#MAX_VALUE" -> "32767";
            case "java.lang.Short#MIN_VALUE" -> "-32768";
            case "java.lang.Short#BYTES" -> "2";
            case "java.lang.Character#MAX_VALUE" -> "65535";
            case "java.lang.Character#MIN_VALUE" -> "0";
            case "java.lang.Character#BYTES" -> "2";
            case "java.lang.Float#BYTES" -> "4";
            case "java.lang.Double#MAX_VALUE" -> "JDouble.MAX_VALUE";
            case "java.lang.Double#MIN_VALUE" -> "JDouble.MIN_VALUE";
            case "java.lang.Double#BYTES" -> "8";
            case "java.lang.Double#NaN" -> "JDouble.NaN";
            case "java.lang.Double#POSITIVE_INFINITY" -> "JDouble.POSITIVE_INFINITY";
            case "java.lang.Double#NEGATIVE_INFINITY" -> "JDouble.NEGATIVE_INFINITY";
            case "java.nio.charset.StandardCharsets#UTF_8" -> "'UTF-8'";
            case "java.nio.charset.StandardCharsets#US_ASCII" -> "'US-ASCII'";
            case "java.nio.charset.StandardCharsets#ISO_8859_1" -> "'ISO-8859-1'";
            case "java.nio.charset.StandardCharsets#UTF_16" -> "'UTF-16'";
            case "java.nio.charset.StandardCharsets#UTF_16BE" -> "'UTF-16BE'";
            case "java.nio.charset.StandardCharsets#UTF_16LE" -> "'UTF-16LE'";
            case "java.math.BigInteger#ZERO" -> "JBigInteger.ZERO";
            case "java.math.BigInteger#ONE" -> "JBigInteger.ONE";
            case "java.math.BigInteger#TEN" -> "JBigInteger.TEN";
            case "java.nio.ByteOrder#BIG_ENDIAN" -> "JByteOrder.BIG_ENDIAN";
            case "java.nio.ByteOrder#LITTLE_ENDIAN" -> "JByteOrder.LITTLE_ENDIAN";
            case "java.math.RoundingMode#HALF_UP" -> "JRoundingMode.HALF_UP";
            case "java.math.RoundingMode#HALF_EVEN" -> "JRoundingMode.HALF_EVEN";
            case "java.math.RoundingMode#HALF_DOWN" -> "JRoundingMode.HALF_DOWN";
            case "java.math.RoundingMode#FLOOR" -> "JRoundingMode.FLOOR";
            case "java.math.RoundingMode#CEILING" -> "JRoundingMode.CEILING";
            case "java.math.RoundingMode#UP" -> "JRoundingMode.UP";
            case "java.math.RoundingMode#DOWN" -> "JRoundingMode.DOWN";
            default -> null;
        };
    }

    String emitUnary(JCUnary u) {
        Type prim = types.unboxedTypeOrType(u.arg.type);
        return switch (u.getTag()) {
            case POS -> "(" + coerceExpr(u.arg, u.type) + ")";
            case NEG -> {
                String a = "-(" + coerceExpr(u.arg, u.type) + ")";
                if (TreeInfo.skipParens(u.arg) instanceof JCLiteral k && ((Number) k.value).doubleValue() != 0x80000000L) yield "(-" + emitExpr(k) + ")";
                yield isIntegral(u.type) ? narrow(a, u.type) : "(" + a + ")";
            }
            case COMPL -> "(~" + coerceExpr(u.arg, u.type) + ")";
            case NOT -> "(not " + emitCond(u.arg) + ")";
            case PREINC, PREDEC, POSTINC, POSTDEC -> {
                Place p = place(u.arg, null);
                if (u.getTag() == Tag.PREINC || u.getTag() == Tag.PREDEC) yield inSetup(p, p.store(updated(u, p.read)));
                String old = "_o" + (++tmpCounter);
                yield inSetup(p, "[" + old + " := " + p.read + ", " + p.store(updated(u, old)) + "][0]");
            }
            default -> throw new Unsupported(u, "unsupported unary: " + u.getTag());
        };
    }

    String emitBinary(JCBinary b) {
        Tag tag = b.getTag();
        if (tag == Tag.PLUS && isString(b.type)) return "(" + emitText(b.lhs) + " + " + emitText(b.rhs) + ")";
        if (tag == Tag.AND || tag == Tag.OR) return "(" + emitCond(b.lhs) + (tag == Tag.AND ? " and " : " or ") + emitCond(b.rhs) + ")";
        Type lt = b.lhs.type, rt = b.rhs.type;
        if (tag == Tag.EQ || tag == Tag.NE) {
            if (!lt.isPrimitive() && !rt.isPrimitive()) {
                String l = emitExpr(b.lhs), r = emitExpr(b.rhs);
                if (lt.getTag() == TypeTag.BOT || rt.getTag() == TypeTag.BOT || hasIdentity(lt) || hasIdentity(rt)) {
                    return "(" + l + (tag == Tag.EQ ? " is " : " is not ") + r + ")";
                }
                return (tag == Tag.EQ ? "" : "(not ") + "_same(" + l + ", " + r + ")" + (tag == Tag.EQ ? "" : ")");
            }
        }
        Type lp = types.unboxedTypeOrType(lt), rp = types.unboxedTypeOrType(rt);
        if (!lp.isPrimitive()) lp = rp;   // Object compared with a primitive
        if (!rp.isPrimitive()) rp = lp;
        String l = coerceExpr(b.lhs, lp), r = coerceExpr(b.rhs, rp);
        String cmp = switch (tag) {
            case EQ -> "=="; case NE -> "!="; case LT -> "<"; case LE -> "<="; case GT -> ">"; case GE -> ">=";
            default -> null;
        };
        if (cmp != null) {
            boolean floating = isFloat(lp) || isDouble(lp) || isFloat(rp) || isDouble(rp);
            if (floating && isLong(lp)) l = "float(" + l + ")";
            if (floating && isLong(rp)) r = "float(" + r + ")";
            return "(" + l + " " + cmp + " " + r + ")";
        }
        return arith(tag, l, lp, r, rp, b.type);
    }

    // ---- calls & JDK mappings -------------------------------------------------------------

    String emitArgs(List<JCExpression> args, MethodSymbol m, Type varargs) {
        return "(" + String.join(", ", argList(args, m, varargs)) + ")";
    }

    String emitCall(JCMethodInvocation inv) {
        Symbol sym = TreeInfo.symbol(inv.meth);
        if (!(sym instanceof MethodSymbol ms)) {
            throw new Unsupported(inv, "unresolved call: " + inv.meth);
        }
        JCExpression recv = inv.meth instanceof JCFieldAccess fa ? fa.selected : null;
        return emitCall(inv, ms, recv, inv.args, inv.varargsElement);
    }

    String emitCall(JCTree at, MethodSymbol ms, JCExpression recv, List<JCExpression> args, Type varargs) {
        ClassSymbol owner = ms.enclClass();
        String ownerName = owner == null ? "" : owner.flatname.toString();
        String mn = ms.name.toString();
        boolean viaSuper = recv != null && TreeInfo.name(recv) != null && TreeInfo.name(recv).contentEquals("super");
        if (owner != null && userClasses.contains(owner)) {
            String a = emitArgs(args, ms, varargs), target = methodName(ms);
            if (ms.isStatic()) return clsName(owner) + "." + target + a;
            if (recv == null) return selfFor(owner) + "." + target + a;
            if (viaSuper && recv instanceof JCIdent) return superRef() + "." + target + a;
            if (viaSuper) return clsName(owner) + "." + target + "(" + curSelf + (args.isEmpty() ? "" : ", " + a.substring(1, a.length() - 1)) + ")";
            return emitExpr(recv) + "." + target + a;
        }

        // An inherited library method, called without a receiver or on super.
        if ((recv == null || viaSuper) && !ms.isStatic()) {
            String self = viaSuper ? superRef() : selfFor(owner);
            String raw = safeId(mn), a = "(" + String.join(", ", argList(args, ms, varargs)) + ")";
            if (viaSuper && (mn.equals("clone") || mn.equals("finalize"))) throw new Unsupported(at, "super." + mn + "()");
            if (inheritsRuntimeStream(curClass) || viaSuper) {
                if ((mn.equals("add") || mn.equals("remove")) && args.size() == 1 && ownerName.startsWith("java.util.") && COLLECTIONS.contains(ownerName)) {
                    raw = mn.equals("add") ? "add_val" : isInt(ms.getParameters().get(0).type) ? "remove_at" : "remove_val";
                }
                return self + "." + raw + a;
            }
            recv = new RawExpr(self, curClass.type);
        }

        String mapped = mapJdkCall(ownerName, mn, ms, recv, args, varargs);
        if (mapped != null) return mapped;

        List<String> ea = new ArrayList<>();
        for (JCExpression a : args) ea.add(emitExpr(a));
        String trapKey = ownerName + "#" + mn + "(" + args.size() + ")";
        if (!ms.isStatic() && recv != null) {
            List<String> recvArgs = new ArrayList<>(List.of(emitExpr(recv)));
            recvArgs.addAll(ea);
            String adaptedWithRecv = matchAdapter(List.of(trapKey, ownerName + "#" + mn, ownerName + "." + mn), recvArgs);
            if (adaptedWithRecv != null) return adaptedWithRecv;
        }
        String adapted = matchAdapter(List.of(trapKey, ownerName + "#" + mn, ownerName + "." + mn, mn), ea);
        if (adapted != null) return adapted;
        traps.put(trapKey, "unmapped JDK method");
        return "_trap(" + json(trapKey) + ")";
    }

    String mapJdkCall(String owner, String mn, MethodSymbol ms, JCExpression recv, List<JCExpression> args, Type varargs) {
        boolean isStatic = ms.isStatic(), spread = (ms.flags() & Flags.VARARGS) != 0;
        List<VarSymbol> params = ms.getParameters();
        List<String> ea = new ArrayList<>();
        for (int i = 0; i < args.size(); i++) {
            boolean variable = spread && i >= params.size() - 1;
            if (variable && varargs != null) ea.add(coerceExpr(args.get(i), varargs));
            else ea.add((variable ? "*" : "") + coerceExpr(args.get(i), params.get(i).type));
        }
        // A locale changes nothing that the runtime supports: it formats as Locale.ROOT does.
        if (!args.isEmpty() && args.get(0).type.tsym != null && args.get(0).type.tsym.flatName().contentEquals("java.util.Locale")
            && (owner.equals("java.lang.String") || owner.equals("java.io.PrintStream"))) {
            ea.remove(0);
        }
        Type a0 = args.isEmpty() ? null : args.get(0).type;
        String r = recv == null || isStatic ? null : emitExpr(recv);

        if (owner.equals("java.io.PrintStream")) {
            if (mn.equals("println") && args.isEmpty()) return r + ".println()";
            if (mn.equals("println") || mn.equals("print")) {
                boolean chars = params.get(0).type.getTag() == TypeTag.ARRAY;
                return r + "." + mn + "(" + (chars ? "_jstr_from_chars(" + ea.get(0) + ")" : emitText(args.get(0))) + ")";
            }
            if (mn.equals("printf") || mn.equals("format")) return call(r + ".printf", ea);
            return Set.of("flush", "write").contains(mn) ? call(r + "." + mn, ea) : null;
        }
        if (owner.equals("java.lang.System")) {
            if (mn.equals("lineSeparator")) return "'\\n'";
            return words("arraycopy identityHashCode currentTimeMillis nanoTime exit").contains(mn) ? call("JSystem." + mn, ea) : null;
        }
        if (owner.equals("java.lang.Thread") && mn.equals("sleep")) return call("JSystem.sleep", ea);
        if (owner.equals("java.lang.String") || owner.equals("java.lang.CharSequence") && r != null && !words("length charAt").contains(mn)) {
            String s = mapStringCall(mn, recv, r, ea, args, params, owner);
            if (s != null) return s;
        }
        if (Set.of("java.lang.StringBuilder", "java.lang.StringBuffer", "java.lang.AbstractStringBuilder").contains(owner)) {
            if (mn.equals("append") || mn.equals("insert")) {
                int k = args.size() == 1 ? 0 : mn.equals("insert") ? 1 : 0;
                if (params.get(k).type.getTag() == TypeTag.ARRAY) ea.set(k, "_jstr_from_chars(" + ea.get(k) + ")");
                else ea.set(k, emitText(args.get(k)));
                return call(r + "." + mn, ea);
            }
            if (words("appendCodePoint deleteCharAt delete replace reverse setLength setCharAt charAt length substring indexOf lastIndexOf toString isEmpty compareTo capacity chars").contains(mn)) {
                return call(r + "." + mn, ea);
            }
        }
        if (owner.equals("java.lang.Math") || owner.equals("java.lang.StrictMath")) {
            Type p = params.isEmpty() ? null : params.get(0).type, ret = ms.getReturnType();
            String x = isLong(ret) ? "l" : "i";
            switch (mn) {
                case "abs": return isIntegral(ret) ? "JMath.abs_" + x + "(" + ea.get(0) + ")" : "abs(" + ea.get(0) + ")";
                case "round": return isFloat(p) ? "JMath.round_f(" + ea.get(0) + ")" : "JMath.round(" + ea.get(0) + ")";
                case "min": case "max": return isIntegral(ret) ? call(mn, ea) : call("JMath." + mn, ea);
                case "floorMod": return call("JMath.floorMod", ea);
                case "floorDiv": return narrow(call("JMath.floorDiv", ea), ret);
                case "addExact": return "JMath.exact_" + x + "(" + ea.get(0) + " + " + ea.get(1) + ")";
                case "subtractExact": return "JMath.exact_" + x + "(" + ea.get(0) + " - " + ea.get(1) + ")";
                case "multiplyExact": return "JMath.exact_" + x + "(" + ea.get(0) + " * " + ea.get(1) + ")";
                case "incrementExact": return "JMath.exact_" + x + "(" + ea.get(0) + " + 1)";
                case "decrementExact": return "JMath.exact_" + x + "(" + ea.get(0) + " - 1)";
                case "negateExact": return "JMath.exact_" + x + "(-" + ea.get(0) + ")";
                case "toIntExact": return "JMath.exact_i(" + ea.get(0) + ")";
                case "signum": return call("JMath.signum", ea);
                default:
                    return words("floor ceil rint sqrt cbrt hypot pow sin cos tan asin acos atan atan2 sinh cosh tanh exp log log10 toRadians toDegrees random").contains(mn)
                        ? call("JMath." + mn, ea) : null;
            }
        }
        if (owner.equals("java.lang.CharSequence")) return (mn.equals("length") ? "_jcs_len(" : "_jcs_char_at(") + r + (ea.isEmpty() ? "" : ", " + ea.get(0)) + ")";
        String boxed = mapBoxCall(owner, mn, ms, recv, r, ea, args);
        if (boxed != null) return boxed;
        if (owner.equals("java.lang.Comparable") && r != null) return "_jcmp(" + r + ", " + ea.get(0) + ")";
        if (owner.equals("java.lang.Class") && words("getSimpleName getName getClassLoader hashCode").contains(mn) && r != null) return r + "." + mn + "()";
        if (owner.equals("java.lang.ClassLoader") && mn.equals("getResourceAsStream") && r != null) return call(r + "." + mn, ea);

        if (owner.equals("java.util.Arrays")) {
            if (mn.equals("asList")) return varargs != null || args.isEmpty() ? call("JArrays.asList", ea) : "JArrays.asList(" + ea.get(0).substring(1) + ")";
            if (mn.equals("fill") && ea.size() == 4 || mn.equals("sort") || words("fill copyOf copyOfRange equals deepHashCode deepEquals toString deepToString hashCode binarySearch stream setAll").contains(mn)) {
                return call("JArrays." + mn, ea);
            }
            return null;
        }
        if (owner.equals("java.util.Collections") && words("sort reverse shuffle rotate fill min max frequency nCopies addAll disjoint binarySearch reverseOrder emptyList emptyMap emptySet singletonList singleton singletonMap unmodifiableList unmodifiableCollection unmodifiableMap unmodifiableSet swap").contains(mn)) {
            return call("JCollections." + mn, ea);
        }
        if (owner.equals("java.util.EnumSet") && isStatic) return call("JEnumSet." + mn, ea);
        if (owner.equals("java.util.Objects") && words("equals hashCode hash requireNonNull requireNonNullElse toString isNull nonNull compare checkIndex").contains(mn)) {
            if (mn.equals("requireNonNull") && args.size() == 2 && !isString(params.get(1).type)) return "JObjects.requireNonNullBy(" + ea.get(0) + ", " + ea.get(1) + ")";
            return call("JObjects." + mn, ea);
        }
        // The one abstract method of a library functional interface: the object may be a plain function.
        boolean functional = owner.startsWith("java.util.function.") || Set.of("java.lang.Runnable", "java.util.concurrent.Callable", "java.util.Comparator").contains(owner);
        if (r != null && functional && (ms.flags() & Flags.ABSTRACT) != 0 && (ms.flags() & Flags.DEFAULT) == 0 && !mn.equals("equals")) {
            ea.add(0, json(mn));
            ea.add(0, r);
            return call("_invoke", ea);
        }
        if (owner.equals("java.util.Comparator")) {
            if (isStatic) return words("comparingInt comparingLong comparingDouble comparing naturalOrder reverseOrder nullsFirst nullsLast").contains(mn) ? call("JComparator." + mn, ea) : null;
            if (words("thenComparingInt thenComparingLong thenComparingDouble thenComparing reversed").contains(mn)) return call("JComparator(" + r + ")." + mn, ea);
        }
        if (functional) {
            if (isStatic) return words("identity not isEqual minBy maxBy").contains(mn) ? call("JFunctions." + mn, ea) : null;
            if (mn.equals("andThen") && ms.getReturnType().tsym.name.toString().endsWith("Consumer")) mn = "both";
            ea.add(0, r);
            return words("andThen both compose and or negate").contains(mn) ? call("JFunctions." + safeId(mn), ea) : null;
        }
        if (owner.equals("java.lang.Iterable")) {
            if (mn.equals("forEach")) return "_for_each(" + r + ", " + ea.get(0) + ")";
            if (mn.equals("iterator")) return r + ".iterator()";
        }
        if (Set.of("java.util.Iterator", "java.util.ListIterator").contains(owner)) {
            return words("hasNext next remove hasPrevious previous nextIndex previousIndex set add").contains(mn) ? call(r + "." + mn, ea) : null;
        }
        if (COLLECTIONS.contains(owner)) {
            if (isStatic) {
                if (mn.equals("copyOf")) ea.set(0, "*" + ea.get(0));
                if (mn.equals("of") || mn.equals("copyOf")) {
                    String items = "[" + String.join(", ", ea) + "]";
                    return owner.equals("java.util.List") ? "_list_of(" + items + ")" : owner.equals("java.util.Set") ? (mn.equals("of") ? "_set_of(" : "JImmutableSet(") + items + ")" : null;
                }
                return null;
            }
            if (mn.equals("add") && args.size() == 1) return r + ".add_val(" + ea.get(0) + ")";
            if (mn.equals("add")) return call(r + ".add_at", ea);
            if (mn.equals("addElement")) return call(r + ".add_val", ea);
            if (mn.equals("elementAt")) return call(r + ".get", ea);
            if (mn.equals("remove") && args.isEmpty()) return r + ".removeFirst()";
            if (mn.equals("remove")) return r + (isInt(params.get(0).type) ? ".remove_at(" : ".remove_val(") + ea.get(0) + ")";
            if (mn.equals("removeFirstOccurrence")) return call(r + ".remove_val", ea);
            if (mn.equals("parallelStream")) return r + ".stream()";
            if (COLLECTION_METHODS.contains(mn)) return call(r + "." + mn, ea);
        }
        if (MAPS.contains(owner)) {
            if (isStatic) {
                if (mn.equals("of")) return call("_map_of", ea);
                if (mn.equals("copyOf")) return "JImmutableMap({_k: " + "_m.get(_k) for _m in [" + ea.get(0) + "] for _k in _m._keys()})";
                if (mn.equals("entry")) return call("JFixedEntry", ea);
                if (mn.equals("ofEntries")) return "JImmutableMap({_e.getKey(): _e.getValue() for _e in [" + String.join(", ", ea) + "]})";
                return null;
            }
            if (MAP_METHODS.contains(mn)) return call(r + "." + mn, ea);
        }
        if (Set.of("java.util.Map$Entry", "java.util.AbstractMap$SimpleEntry").contains(owner)) {
            if (isStatic) return call("JMapEntry." + mn, ea);
            if (words("getKey getValue setValue").contains(mn)) return call(r + "." + mn, ea);
        }
        if (owner.matches("java\\.util\\.Optional(Int|Long|Double)?")) {
            String cls = "J" + owner.substring("java.util.".length());
            if (isStatic) return call(cls + (mn.equals("empty") || cls.equals("JOptional") ? (mn.equals("empty") ? "" : "." + mn) : ""), ea);
            if (words("isPresent isEmpty get getAsInt getAsLong getAsDouble orElse orElseGet orElseThrow map flatMap filter ifPresent ifPresentOrElse or stream").contains(mn)) return call(r + "." + safeId(mn), ea);
        }
        if (owner.equals("java.util.regex.Pattern") && words("compile matcher split quote matches pattern").contains(mn)) return call((isStatic ? "JPattern." : r + ".") + mn, ea);
        if ((owner.equals("java.util.regex.Matcher") || owner.equals("java.util.regex.MatchResult"))
            && words("matches find lookingAt group groupCount start end replaceAll replaceFirst reset appendReplacement appendTail quoteReplacement").contains(mn)) {
            return call((isStatic ? "JMatcher." : r + ".") + mn, ea);
        }
        if (owner.matches("java\\.util\\.stream\\.(Base|Int|Long|Double)?Stream")) {
            String cls = "J" + owner.substring(owner.lastIndexOf('.') + 1);
            if (isStatic) {
                if (cls.equals("JStream") && mn.equals("of") && !spread) return "JStream((" + ea.get(0) + ",))";
                if (mn.equals("of") && varargs == null && spread) ea.set(0, ea.get(0).substring(1));
                return words("of range rangeClosed iterate generate concat empty").contains(mn) ? call(cls + "." + mn, ea) : null;
            }
            if (mn.equals("parallel") || mn.equals("unordered")) return r;
            if (words("filter map mapToObj mapToInt mapToLong mapToDouble flatMap peek distinct sorted limit skip takeWhile dropWhile boxed iterator forEach forEachOrdered count anyMatch allMatch noneMatch findFirst findAny reduce min max toArray toList collect sum average asDoubleStream asLongStream summaryStatistics sequential").contains(mn)) {
                return call(r + "." + mn, ea);
            }
        }
        if (owner.endsWith("SummaryStatistics") && words("getCount getSum getMin getMax getAverage").contains(mn)) return r + "." + mn + "()";
        if (owner.equals("java.util.stream.Collectors") && words("toList toUnmodifiableList toSet toCollection toMap joining counting summingInt summingLong summingDouble averagingInt averagingLong averagingDouble minBy maxBy mapping filtering reducing collectingAndThen groupingBy partitioningBy").contains(mn)) {
            return call("JCollectors." + mn, ea);
        }
        if ((owner.equals("java.util.Random") || owner.equals("java.util.random.RandomGenerator")) && words("nextInt nextLong nextDouble nextFloat nextBoolean nextGaussian setSeed").contains(mn)) return call(r + "." + mn, ea);
        if (owner.equals("java.util.BitSet") && words("set clear flip get cardinality length isEmpty nextSetBit nextClearBit previousSetBit and or xor andNot intersects stream clone").contains(mn)) {
            return call(r + "." + (mn.equals("and") || mn.equals("or") ? mn + "_" : mn), ea);
        }
        if (owner.equals("java.util.StringJoiner") && words("add length setEmptyValue").contains(mn)) return call(r + "." + mn, ea);
        if (owner.startsWith("java.util.concurrent.atomic.Atomic") && words("get set incrementAndGet getAndIncrement decrementAndGet getAndDecrement addAndGet getAndAdd getAndSet compareAndSet updateAndGet getAndUpdate accumulateAndGet intValue longValue").contains(mn)) {
            return call(r + "." + mn, ea);
        }
        String io = mapIoCall(owner, mn, ms, r, ea, args);
        if (io != null) return io;

        if (r == null) return null;
        if (mn.equals("name") && args.isEmpty() && owner.equals("java.lang.Enum")) return r + ".name()";
        if (mn.equals("ordinal") && args.isEmpty() && owner.equals("java.lang.Enum")) return r + ".ordinal()";
        if (mn.equals("getDeclaringClass") && owner.equals("java.lang.Enum")) return r + ".getDeclaringClass()";
        if (mn.equals("compareTo") && args.size() == 1) return "_jcmp(" + r + ", " + ea.get(0) + ")";
        if (STD_EXCEPTIONS.contains(owner) && words("getMessage getLocalizedMessage getCause printStackTrace initCause addSuppressed getSuppressed getStackTrace fillInStackTrace").contains(mn)) return call(r + "." + mn, ea);
        if (mn.equals("toString") && args.isEmpty()) return "_jstr(" + sure(recv, r) + ")";
        if (mn.equals("equals") && args.size() == 1) return "_jeq(" + sure(recv, r) + ", " + ea.get(0) + ")";
        if (mn.equals("hashCode") && args.isEmpty()) return "_jhash(" + sure(recv, r) + ")";
        if (mn.equals("clone") && args.isEmpty() && (recv.type.getTag() == TypeTag.ARRAY || COLLECTIONS.contains(owner) || MAPS.contains(owner))) return r + ".clone()";
        if (owner.equals("java.lang.Object") && mn.equals("getClass")) return "_get_class(" + r + ")";
        if (owner.matches("java\\.(lang\\.AutoCloseable|io\\.Closeable)") && mn.equals("close")) return r + ".close()";
        if (owner.equals("java.io.Flushable") && mn.equals("flush")) return r + ".flush()";
        return null;
    }

    String emitNewClass(JCNewClass nc) {
        if (nc.type == null || !(nc.type.tsym instanceof ClassSymbol declared)) throw new Unsupported(nc, "unresolved constructor");
        ClassSymbol cs = nc.def != null ? nc.def.sym : declared;
        MethodSymbol ctor = nc.constructor instanceof MethodSymbol ms ? ms : null;
        List<String> args = argList(nc.args, ctor, nc.varargsElement);
        if (!userClasses.contains(cs)) return newLibraryObject(cs, args, nc.args);
        List<String> all = new ArrayList<>();
        if (hasOuter(cs)) all.add(nc.encl != null && nc.def == null ? "_nvl_check(" + emitExpr(nc.encl) + ")" : selfFor(cs.owner.enclClass()));
        all.addAll(args);
        Set<VarSymbol> kept = new LinkedHashSet<>(captures(cs));
        for (Type t = cs.getSuperclass(); t != null && t.tsym instanceof ClassSymbol sup; t = sup.getSuperclass()) kept.addAll(captures(sup));
        for (VarSymbol v : kept) all.add("_cap_" + v.name + "=" + localRead(v));
        return clsName(cs) + "._new" + methodName(ctor).substring("_ctor".length()) + "(" + String.join(", ", all) + ")";
    }

    String emitNewArray(JCNewArray na) {
        Type elem = na.type instanceof Type.ArrayType at ? at.elemtype : null;
        if (na.elems != null) {
            StringJoiner j = new StringJoiner(", ", "JArray([", "], " + json(kindOf(elem)) + ")");
            for (JCExpression el : na.elems) j.add(coerceExpr(el, elem));
            return j.toString();
        }
        StringJoiner dims = new StringJoiner(", ", "[", "]");
        Type inner = na.type;
        for (JCExpression d : na.dims) {
            dims.add(coerceExpr(d, syms.intType));
            inner = ((Type.ArrayType) inner).elemtype;
        }
        return "_new_array(" + dims + ", " + defaultVal(inner) + ", " + json(kindOf(inner)) + ")";
    }

    String emitLambda(JCLambda lam) {
        Type desc = types.findDescriptorType(lam.type), ret = curRet;
        List<String> ps = new ArrayList<>();
        for (JCVariableDecl p : lam.params) ps.add(allocLocal(p.sym));
        // Java copies a captured variable into the lambda; Python would read its latest value.
        Set<String> captured = new TreeSet<>();
        if (loopDepth > 0) {
            for (var c : capturedLocals(lam).entrySet()) if (!(c.getKey() instanceof BindingSymbol)) captured.add(c.getValue());
        }
        if (!captured.isEmpty()) ps.add("*");
        for (String c : captured) ps.add(c + "=" + c);
        List<String> outer = prelude;
        int depth = loopDepth;
        prelude = new ArrayList<>();
        loopDepth = 0;
        curRet = desc.getReturnType();
        nested++;
        try {
            StringBuilder body = new StringBuilder();
            if (lam.body instanceof JCExpression expr) {
                boolean isVoid = curRet.getTag() == TypeTag.VOID;
                String code = coerceExpr(expr, isVoid ? null : curRet);
                if (prelude.isEmpty()) return asInterface(lam.type, "(lambda" + (ps.isEmpty() ? "" : " ") + String.join(", ", ps) + ": " + code + ")");
                for (String def : prelude) body.append(indent(def, "    "));
                body.append("    return ").append(code).append("\n");
            } else {
                body.append(emitBlockBody(((JCBlock) lam.body).stats, "    "));
            }
            String fn = "_lam_" + (++tmpCounter);
            outer.add("def " + fn + "(" + String.join(", ", ps) + "):\n" + body);
            return asInterface(lam.type, fn);
        } finally {
            nested--;
            prelude = outer;
            loopDepth = depth;
            curRet = ret;
        }
    }

    Map<VarSymbol, String> capturedLocals(JCTree body) {
        Set<VarSymbol> own = new HashSet<>();
        Map<VarSymbol, String> names = new LinkedHashMap<>();
        new TreeScanner() {
            @Override public void visitVarDef(JCVariableDecl v) {
                own.add(v.sym);
                super.visitVarDef(v);
            }
        }.scan(body);
        new TreeScanner() {
            @Override public void visitIdent(JCIdent id) {
                if (id.sym instanceof VarSymbol v && !own.contains(v) && localNames.containsKey(v)) names.put(v, localNames.get(v));
            }
        }.scan(body);
        return names;
    }

    /** Makes a function an object of the user's own functional interface, so its methods can be called on it. */
    String asInterface(Type target, String fn) {
        if (target == null || !(target.tsym instanceof ClassSymbol iface) || !userClasses.contains(iface)) return fn;
        MethodSymbol m = (MethodSymbol) types.findDescriptorSymbol(iface);
        return "_sam(" + clsName(iface) + ", " + json(methodName(m)) + ", " + fn + ")";
    }

    String emitMemberRef(JCMemberReference mr) {
        return asInterface(mr.type, emitMemberFunction(mr));
    }

    String emitMemberFunction(JCMemberReference mr) {
        if (mr.kind == JCMemberReference.ReferenceKind.ARRAY_CTOR) {
            Type elem = ((Type.ArrayType) mr.expr.type).elemtype;
            return "(lambda _n: _new_array([_n], " + defaultVal(elem) + ", " + json(kindOf(elem)) + "))";
        }
        if (!(mr.sym instanceof MethodSymbol ms)) throw new Unsupported(mr, "unresolved member reference");
        Type desc = types.findDescriptorType(mr.type);
        List<JCExpression> args = new ArrayList<>();
        List<String> ps = new ArrayList<>();
        for (Type p : desc.getParameterTypes()) {
            String n = "_a" + (++tmpCounter);
            ps.add(n);
            args.add(new RawExpr(n, types.wildUpperBound(p)));
        }
        String head = "(lambda" + (ps.isEmpty() ? "" : " ") + String.join(", ", ps) + ": ";
        Type ret = desc.getReturnType();
        if (ms.isConstructor()) {
            ClassSymbol cs = ms.enclClass();
            List<String> codes = argList(args, ms, mr.varargsElement);
            if (!userClasses.contains(cs)) return head + newLibraryObject(cs, codes, args) + ")";
            if (!captures(cs).isEmpty()) throw new Unsupported(mr, "reference to the constructor of a local class that uses local variables");
            if (hasOuter(cs)) codes.add(0, selfFor(cs.owner.enclClass()));
            return head + clsName(cs) + "._new" + methodName(ms).substring("_ctor".length()) + "(" + String.join(", ", codes) + "))";
        }
        JCExpression recv = null;
        String bound = null;
        switch (mr.kind) {
            case UNBOUND -> recv = args.remove(0);
            case BOUND -> {
                recv = mr.expr;
                if (!(mr.expr instanceof JCIdent) && !mr.expr.toString().equals("System.out")) {
                    bound = emitExpr(mr.expr);
                    recv = new RawExpr("_r", mr.expr.type);
                }
            }
            case SUPER -> recv = mr.expr;
            default -> { }
        }
        String call = emitCall(mr, ms, recv, args, mr.varargsElement);
        if (ret.getTag() != TypeTag.VOID) call = coerceCode(call, types.erasure(mr.referentType == null ? ms.getReturnType() : mr.referentType.getReturnType()), ret);
        String fn = head + call + ")";
        return bound == null ? fn : "(lambda _r: " + fn + ")(_nvl_check(" + bound + "))";
    }

    /** An expression that is already Python, for calls that the translator itself makes up. */
    static final class RawExpr extends JCExpression {
        final String code;
        RawExpr(String code, Type type) { this.code = code; this.type = type; }
        @Override public void accept(Visitor v) { }
        @Override public <R, D> R accept(com.sun.source.tree.TreeVisitor<R, D> v, D d) { return null; }
        @Override public Kind getKind() { return Kind.OTHER; }
        @Override public Tag getTag() { return Tag.NO_TAG; }
        @Override public String toString() { return code; }
    }

    static Map<String, String> runtimeClasses() {
        Map<String, String> m = new HashMap<>();
        for (String qn : STD_EXCEPTIONS) m.put(qn, "J" + qn.substring(qn.lastIndexOf('.') + 1));
        for (String s : ("java.lang.Object=JObject java.lang.Enum=JEnum java.lang.ClassLoader=JClassLoader java.io.InputStream=JInputStream "
            + "java.io.FilterInputStream=JFilterInputStream java.io.OutputStream=JOutputStream java.io.FilterOutputStream=JFilterOutputStream "
            + "java.lang.StringBuilder=JStringBuilder java.lang.StringBuffer=JStringBuilder java.util.List=JList java.util.ArrayList=JList "
            + "java.util.AbstractList=JList java.util.LinkedList=JLinkedList java.util.Stack=JStack java.util.Vector=JStack java.util.ArrayDeque=JDeque "
            + "java.util.PriorityQueue=JPriorityQueue java.util.Collection=_Collection java.util.Set=_AnySet java.util.HashSet=JSet "
            + "java.util.LinkedHashSet=JLinkedSet java.util.TreeSet=JTreeSet java.util.EnumSet=JEnumSet java.util.BitSet=JBitSet java.util.Map=JMap java.util.HashMap=JMap "
            + "java.util.LinkedHashMap=JLinkedMap java.util.TreeMap=JTreeMap java.util.Map$Entry=JMapEntry java.util.Optional=JOptional "
            + "java.math.BigInteger=JBigInteger java.math.BigDecimal=JBigDecimal java.util.Random=JRandom java.nio.ByteBuffer=JByteBuffer java.util.Scanner=JScanner java.io.Reader=JReader java.io.StringReader=JStringReader java.io.InputStreamReader=JInputStreamReader java.io.BufferedReader=JBufferedReader java.util.StringJoiner=JStringJoiner "
            + "java.io.ByteArrayOutputStream=JByteArrayOutputStream java.io.ByteArrayInputStream=JByteArrayInputStream "
            + "java.util.concurrent.atomic.AtomicInteger=JAtomicInteger java.util.concurrent.atomic.AtomicLong=JAtomicLong").split(" ")) {
            m.put(s.substring(0, s.indexOf('=')), s.substring(s.indexOf('=') + 1));
        }
        return m;
    }

    /** The method highest up that {@code m} overrides, or {@code m} itself: all of them must have one Python name. */
    MethodSymbol overriddenRoot(MethodSymbol m) {
        MethodSymbol known = roots.get(m);
        if (known != null) return known;
        MethodSymbol root = m;
        if (!m.isStatic() && !m.isConstructor() && (m.flags() & Flags.PRIVATE) == 0 && m.owner instanceof ClassSymbol owner) {
            for (Type t : types.closure(owner.type)) {
                if (t.tsym == owner || !(t.tsym instanceof ClassSymbol sup)) continue;
                for (Symbol s : sup.members().getSymbolsByName(m.name)) {
                    if (s instanceof MethodSymbol o && !o.isStatic() && (o.flags() & (Flags.PRIVATE | Flags.SYNTHETIC)) == 0
                            && m.overrides(o, owner, types, false)) root = o;
                }
            }
        }
        roots.put(m, root);
        return root;
    }

    /** Whether a related class has a method that Python would take for this private one. */
    boolean sharesMethodName(ClassSymbol owner, MethodSymbol m) {
        for (ClassSymbol c : userClasses) {
            if (c == owner || !(c.isSubClass(owner, types) || owner.isSubClass(c, types))) continue;
            for (Symbol s : c.members().getSymbolsByName(m.name)) if (s instanceof MethodSymbol) return true;
        }
        return false;
    }

    /** A field may not share its Python name with a method, nor with a field of a superclass that it hides. */
    String fieldName(VarSymbol v) {
        String n = v.name.toString();
        if (!(v.owner instanceof ClassSymbol owner) || !userClasses.contains(owner)) return safeId(n);
        if ((v.flags() & Flags.STATIC) == 0 && (owner.flags() & Flags.RECORD) != 0) return "_rec_" + safeId(n);
        if (methodNames.isEmpty()) {
            methodNames.addAll(List.of("name", "ordinal", "values", "valueOf", "toString", "equals", "hashCode", "getClass", "size", "clone"));
            for (ClassSymbol c : userClasses) {
                for (Symbol s : c.members().getSymbols()) if (s instanceof MethodSymbol) methodNames.add(s.name.toString());
            }
        }
        boolean hides = false, library = false;
        for (Type t = owner.getSuperclass(); t != null && t.tsym instanceof ClassSymbol c; t = c.getSuperclass()) {
            if (userClasses.contains(c)) for (Symbol s : c.members().getSymbolsByName(v.name)) hides |= s instanceof VarSymbol;
            else library |= !c.flatname.toString().matches("java\\.lang\\.(Object|Enum|Record)");
        }
        String name = safeId(n);
        if ((v.flags() & Flags.ENUM) != 0) return name;
        if (methodNames.contains(n) || n.startsWith("_") || library) name = "_f_" + name;
        return hides ? name + "_of_" + clsName(owner) : name;
    }

    /** The local variables around a local or anonymous class that its objects have to keep. */
    Set<VarSymbol> captures(ClassSymbol cls) {
        Set<VarSymbol> known = captured.get(cls);
        if (known != null) return known;
        Set<VarSymbol> out = new LinkedHashSet<>(), own = new HashSet<>();
        captured.put(cls, out);
        JCClassDecl decl = decls.get(cls);
        if (decl == null || !(cls.owner instanceof MethodSymbol || cls.owner instanceof VarSymbol || cls.name.isEmpty() || cls.owner.kind != Kinds.Kind.TYP && cls.owner.kind != Kinds.Kind.PCK)) return out;
        new TreeScanner() {
            @Override public void visitVarDef(JCVariableDecl v) { own.add(v.sym); super.visitVarDef(v); }
        }.scan(decl);
        new TreeScanner() {
            @Override public void visitIdent(JCIdent id) {
                if (id.sym instanceof VarSymbol v && !(v.owner instanceof ClassSymbol) && !own.contains(v) && v.getConstValue() == null
                    && !v.name.contentEquals("this") && !v.name.contentEquals("super")) out.add(v);
            }
            @Override public void visitNewClass(JCNewClass nc) {
                if (nc.type != null && nc.type.tsym instanceof ClassSymbol c && c != cls && userClasses.contains(c)) {
                    for (VarSymbol v : captures(c)) if (!own.contains(v)) out.add(v);
                }
                super.visitNewClass(nc);
            }
        }.scan(decl);
        return out;
    }

    boolean hasOuter(ClassSymbol c) {
        return userClasses.contains(c) && c.hasOuterInstance();
    }

    /** Puts the functions that the emitted code needs in front of it. */
    String flush(String ind, java.util.function.Supplier<String> body) {
        List<String> outer = prelude;
        prelude = new ArrayList<>();
        try {
            String code = body.get();
            StringBuilder sb = new StringBuilder();
            for (String def : prelude) sb.append(indent(def, ind));
            return sb.append(code).toString();
        } finally {
            prelude = outer;
        }
    }

    /** Field initializers and initializer blocks in the order they are written. */
    String emitInits(List<JCTree> inits, String self) {
        StringBuilder sb = new StringBuilder();
        for (JCTree t : inits) {
            if (t instanceof JCVariableDecl f) {
                sb.append(flush("        ", () -> "        " + self + "." + fieldName(f.sym) + " = " + coerceExpr(f.init, f.type) + "\n"));
            } else {
                sb.append(emitBlockBody(((JCBlock) t).stats, "        "));
            }
        }
        return sb.toString();
    }

    /** Other names under which supertypes of the program know this method, when its signature there is a different one. */
    String emitAliases(ClassSymbol cls, MethodSymbol m) {
        if (m.isStatic() || (m.flags() & Flags.PRIVATE) != 0) return "";
        String own = methodName(m);
        Set<String> names = new LinkedHashSet<>();
        for (Type t : types.closure(cls.type)) {
            if (t.tsym == cls || !(t.tsym instanceof ClassSymbol sup)) continue;
            for (Symbol s : sup.members().getSymbolsByName(m.name)) {
                if (s instanceof MethodSymbol o && !o.isStatic() && (o.flags() & Flags.PRIVATE) == 0 && m.overrides(o, cls, types, false)) names.add(methodName(o));
            }
        }
        names.remove(own);
        StringBuilder sb = new StringBuilder();
        for (String n : names) sb.append("    ").append(n).append(" = ").append(own).append("\n");
        return sb.toString();
    }

    String emitRecordMembers(ClassSymbol cls, List<JCVariableDecl> fields, Set<String> declared) {
        StringBuilder sb = new StringBuilder();
        StringJoiner text = new StringJoiner(" + ', ' + "), same = new StringJoiner(" and ");
        String hash = "0";
        for (JCVariableDecl f : fields) {
            String store = "self." + fieldName(f.sym), n = f.name.toString();
            String boxed = box(store, f.type, syms.objectType);
            if (!declared.contains(n + "/0")) {
                sb.append("    def ").append(accessorName(cls, f)).append("(self):\n        return ").append(store).append("\n");
            }
            text.add(json(n + "=") + " + " + textOf(store, f.type));
            same.add(f.type.isPrimitive() && !isFloat(f.type) && !isDouble(f.type)
                ? store + " == other." + fieldName(f.sym) : "_jeq(" + store + ", other." + fieldName(f.sym) + ")");
            hash = hash.equals("0") ? "_jhash(" + boxed + ")" : "31 * (" + hash + ") + _jhash(" + boxed + ")";
        }
        if (!declared.contains("toString/0")) {
            sb.append("    def toString(self):\n        return ").append(json(cls.name + "[")).append(fields.isEmpty() ? "" : " + " + text).append(" + ']'\n");
        }
        if (!declared.contains("equals/1")) {
            sb.append("    def equals(self, other):\n        return isinstance(other, ").append(clsName(cls)).append(")")
              .append(fields.isEmpty() ? "" : " and " + same).append("\n");
        }
        if (!declared.contains("hashCode/0")) sb.append("    def hashCode(self):\n        return _i32(").append(hash).append(")\n");
        return sb.toString();
    }

    String accessorName(ClassSymbol cls, JCVariableDecl f) {
        for (Symbol s : cls.members().getSymbolsByName(f.name)) {
            if (s instanceof MethodSymbol m && m.getParameters().isEmpty()) return methodName(m);
        }
        return safeId(f.name.toString());
    }

    /** What {@code new} calls: makes the object, gives it what it was made in, and runs a constructor. */
    String emitFactory(ClassSymbol cls, JCMethodDecl m) {
        String cn = methodName(m.sym);
        List<String> ps = new ArrayList<>();
        for (JCVariableDecl p : m.params) ps.add(safeId(p.name.toString()));
        List<String> all = new ArrayList<>(List.of("cls"));
        StringBuilder made = new StringBuilder();
        String outer = "_outer";
        if (hasOuter(cls)) {
            all.add("_outer");
            made.append("        _obj._outer_").append(clsName(cls)).append(" = _outer\n");
        }
        ClassSymbol from = hasOuter(cls) ? cls.owner.enclClass() : null;
        for (Type t = cls.getSuperclass(); t != null && t.tsym instanceof ClassSymbol sup; t = sup.getSuperclass()) {
            if (!hasOuter(sup)) continue;
            ClassSymbol c = from, wanted = sup.owner.enclClass();
            String path = outer;
            while (c != null && !c.isSubClass(wanted, types)) {
                path += "._outer_" + clsName(c);
                c = hasOuter(c) ? c.owner.enclClass() : null;
            }
            if (c != null) made.append("        _obj._outer_").append(clsName(sup)).append(" = ").append(path).append("\n");
        }
        all.addAll(ps);
        boolean caps = !captures(cls).isEmpty();
        for (Type t = cls.getSuperclass(); t != null && t.tsym instanceof ClassSymbol sup; t = sup.getSuperclass()) caps |= !captures(sup).isEmpty();
        if (caps) {
            all.add("**_kept");
            made.append("        _obj.__dict__.update(_kept)\n");
        }
        return "    @classmethod\n    def _new" + cn.substring("_ctor".length()) + "(" + String.join(", ", all) + "):\n"
            + "        _obj = cls.__new__(cls)\n" + made
            + "        _obj._init_fields()\n"
            + "        _obj." + cn + "(" + String.join(", ", ps) + ")\n"
            + "        return _obj\n";
    }

    /** The {@code range} of a counting loop whose variable and bound its body leaves alone, or null. */
    String rangeHead(JCForLoop f) {
        if (f.init.size() != 1 || f.step.size() != 1 || !(f.init.get(0) instanceof JCVariableDecl v) || !isInt(v.type) || v.init == null
            || !(f.cond instanceof JCBinary c) || !(TreeInfo.skipParens(c.lhs) instanceof JCIdent id) || id.sym != v.sym || !isInt(c.rhs.type)) return null;
        JCExpression step = f.step.get(0).expr;
        int by;
        if (step instanceof JCUnary u && TreeInfo.skipParens(u.arg) instanceof JCIdent s && s.sym == v.sym) {
            by = u.getTag() == Tag.PREINC || u.getTag() == Tag.POSTINC ? 1 : -1;
        } else if (step instanceof JCAssignOp ao && TreeInfo.skipParens(ao.lhs) instanceof JCIdent s && s.sym == v.sym && ao.rhs instanceof JCLiteral k
                && isInt(k.type) && (ao.getTag() == Tag.PLUS_ASG || ao.getTag() == Tag.MINUS_ASG)) {
            by = ao.getTag() == Tag.PLUS_ASG ? _toInt(k.value) : -_toInt(k.value);
        } else {
            return null;
        }
        if (by == 0 || !(by > 0 ? Set.of(Tag.LT, Tag.LE) : Set.of(Tag.GT, Tag.GE)).contains(c.getTag())) return null;
        Set<VarSymbol> changed = assignedLocals(f.body);
        JCExpression bound = TreeInfo.skipParens(c.rhs);
        boolean small = bound.type.constValue() != null && Math.abs((long) _toInt(bound.type.constValue())) < Integer.MAX_VALUE - Math.abs((long) by);
        if (changed.contains(v.sym)) return null;
        if (bound instanceof JCFieldAccess fa && fa.name.contentEquals("length") && fa.selected.type.getTag() == TypeTag.ARRAY
                && fa.selected instanceof JCIdent arr && arr.sym instanceof VarSymbol a && !(a.owner instanceof ClassSymbol)) {
            if (changed.contains(a)) return null;
            small = true;
        } else if (bound.type.constValue() == null) {
            boolean[] fixed = {true};
            new TreeScanner() {
                @Override public void scan(JCTree t) {
                    if (t == null) return;
                    if (t instanceof JCIdent i && i.sym instanceof VarSymbol b && !(b.owner instanceof ClassSymbol) && isIntegral(b.type) && !changed.contains(b) && b != v.sym
                        || t instanceof JCLiteral || t instanceof JCParens || t instanceof JCBinary) super.scan(t);
                    else fixed[0] = false;
                }
            }.scan(bound);
            if (!fixed[0] || Math.abs(by) != 1) return null;
        }
        boolean closed = c.getTag() == Tag.LE || c.getTag() == Tag.GE;
        if (closed && !small) return null;
        String lo = coerceExpr(v.init, v.type), hi = emitExpr(bound), name = allocLocal(v.sym);
        if (closed) hi = bound.type.constValue() != null ? String.valueOf(_toInt(bound.type.constValue()) + (by > 0 ? 1 : -1)) : hi + (by > 0 ? " + 1" : " - 1");
        return "for " + name + " in range(" + (lo.equals("0") && by == 1 ? hi : lo + ", " + hi + (by == 1 ? "" : ", " + by)) + "):\n";
    }

    Set<VarSymbol> assignedLocals(JCTree... trees) {
        Set<VarSymbol> out = new LinkedHashSet<>();
        for (JCTree tree : trees) {
            new TreeScanner() {
                void set(JCExpression e) {
                    if (TreeInfo.skipParens(e) instanceof JCIdent id && id.sym instanceof VarSymbol v && !(v.owner instanceof ClassSymbol)) out.add(v);
                }
                @Override public void visitAssign(JCAssign a) { set(a.lhs); super.visitAssign(a); }
                @Override public void visitAssignop(JCAssignOp a) { set(a.lhs); super.visitAssignop(a); }
                @Override public void visitUnary(JCUnary u) {
                    if (u.getTag().isIncOrDecUnaryOp()) set(u.arg);
                    super.visitUnary(u);
                }
            }.scan(tree);
        }
        return out;
    }

    String emitStmt0(JCStatement st, String ind, String label) {
        if (st == null || st instanceof JCSkip) return ind + "pass\n";
        if (st instanceof JCClassDecl) return "";   // emitted at the top level
        if (st instanceof JCBlock b) return emitBlockBody(b.stats, ind);
        if (st instanceof JCSynchronized s) {
            return ind + "_nvl_check(" + emitExpr(s.lock) + ")\n" + emitBlockBody(s.body.stats, ind);
        }
        if (st instanceof JCVariableDecl v) {
            String init = v.init == null ? defaultVal(v.type) : coerceExpr(v.init, v.type);
            return ind + allocLocal(v.sym) + " = " + init + "\n";
        }
        if (st instanceof JCExpressionStatement es) return emitExprStmt(es.expr, ind);
        if (st instanceof JCYield y) return ind + "return " + coerceExpr(y.value, curRet) + "\n";
        if (st instanceof JCReturn r) {
            return r.expr == null ? ind + "return\n" : ind + "return " + coerceExpr(r.expr, curRet) + "\n";
        }
        if (st instanceof JCIf i) {
            StringBuilder sb = new StringBuilder();
            sb.append(ind).append("if ").append(emitCond(i.cond)).append(":\n");
            sb.append(emitStmtAsBlock(i.thenpart, ind + "    "));
            if (i.elsepart instanceof JCIf) {
                sb.append(ind).append("el").append(emitStmt0(i.elsepart, ind, "").substring(ind.length()));
            } else if (i.elsepart != null) {
                sb.append(ind).append("else:\n").append(emitStmtAsBlock(i.elsepart, ind + "    "));
            }
            return sb.toString();
        }
        if (st instanceof JCWhileLoop w) {
            Jumps j = jumps(w, w.body, label, false);
            loopDepth++;
            String cond = emitCond(w.cond);
            loopDepth--;
            return emitLoop(j, "while " + cond + ":\n", w.body, "", ind);
        }
        if (st instanceof JCDoWhileLoop d) {
            Jumps j = jumps(d, d.body, label, true);
            return emitLoop(j, "while True:\n", d.body, "if not (" + emitCond(d.cond) + "): break\n", ind);
        }
        if (st instanceof JCForLoop f) {
            String range = rangeHead(f);
            if (range != null) return emitLoop(jumps(f, f.body, label, false), range, f.body, "", ind);
            StringBuilder sb = new StringBuilder();
            for (JCStatement init : f.init) sb.append(emitStmt(init, ind, ""));
            Jumps j = jumps(f, f.body, label, !f.step.isEmpty());
            String cond = f.cond == null ? "True" : emitCond(f.cond);
            StringBuilder step = new StringBuilder();
            for (JCExpressionStatement x : f.step) step.append(emitExprStmt(x.expr, ""));
            return sb.append(emitLoop(j, "while " + cond + ":\n", f.body, step.toString(), ind)).toString();
        }
        if (st instanceof JCEnhancedForLoop ef) {
            String over = emitExpr(ef.expr);
            String vn = allocLocal(ef.var.sym);
            Type elem = types.elemtype(ef.expr.type);
            if (elem == null) {
                Type it = types.asSuper(ef.expr.type, syms.iterableType.tsym);
                elem = it == null || it.getTypeArguments().isEmpty() ? syms.objectType : types.wildUpperBound(it.getTypeArguments().head);
            }
            String converted = coerceCode(vn, elem, ef.var.type);
            pendingHead = converted.equals(vn) ? "" : vn + " = " + converted + "\n";
            return emitLoop(jumps(ef, ef.body, label, false), "for " + vn + " in " + over + ":\n", ef.body, "", ind);
        }
        if (st instanceof JCSwitch sw) {
            Jumps j = jumps(sw, sw, label, false);
            return catchBreak(j, ind, bi -> emitCases(sw.selector, sw.cases, ruleStyle(sw), false, bi));
        }
        if (st instanceof JCLabeledStatement ls) {
            String name = ls.label.toString();
            if (ls.body instanceof JCSwitch || isLoop(ls.body)) return emitStmt0(ls.body, ind, name);
            return catchBreak(jumps(ls.body, ls.body, name, false), ind, bi -> emitStmt(ls.body, bi, ""));
        }
        if (st instanceof JCBreak br) {
            if (!farJumps.contains(br)) return ind + "break\n";
            return ind + "raise _Break(" + json(jumpLabels.get(jumpTarget(br.target))) + ")\n";
        }
        if (st instanceof JCContinue co) {
            JCTree target = jumpTarget(co.target);
            if (!farJumps.contains(co)) return indent(loopSteps.getOrDefault(target, ""), ind) + ind + "continue\n";
            return ind + "raise _Continue(" + json(jumpLabels.get(target)) + ")\n";
        }
        if (st instanceof JCThrow th) return ind + "raise " + (th.expr instanceof JCNewClass ? emitExpr(th.expr) : "_nvl_check(" + emitExpr(th.expr) + ")") + "\n";
        if (st instanceof JCAssert) return ind + "pass\n";   // Java runs without -ea unless it is asked to check them
        if (st instanceof JCTry t) return emitTry(t, ind);
        throw new Unsupported(st, "unsupported statement: " + st.getClass().getSimpleName());
    }

    String emitTry(JCTry t, String ind) {
        if (!t.resources.isEmpty()) {
            boolean outer = !t.catchers.isEmpty() || t.finalizer != null;
            String in = outer ? ind + "    " : ind, list = "_res_" + (++tmpCounter), err = "_exc_" + tmpCounter;
            StringBuilder body = new StringBuilder();
            body.append(in).append(list).append(" = []\n").append(in).append(err).append(" = None\n").append(in).append("try:\n");
            for (JCTree res : t.resources) {
                body.append(flush(in + "    ", () -> {
                    if (!(res instanceof JCVariableDecl rv)) return in + "    " + list + ".append(" + emitExpr((JCExpression) res) + ")\n";
                    String init = emitExpr(rv.init), rn = allocLocal(rv.sym);
                    return in + "    " + rn + " = " + init + "\n" + in + "    " + list + ".append(" + rn + ")\n";
                }));
            }
            body.append(emitBlockBody(t.body.stats, in + "    "));
            body.append(in).append("except (JThrowable, *_NATIVE) as _e:\n").append(in).append("    ").append(err).append(" = _native(_e)\n");
            body.append(in).append("finally:\n").append(in).append("    _close_all(").append(list).append(", ").append(err).append(")\n");
            return outer ? emitCatches(t, body.toString(), ind) : body.toString();
        }
        return emitCatches(t, emitBlockBody(t.body.stats, ind + "    "), ind);
    }

    String emitCatches(JCTry t, String body, String ind) {
        StringBuilder sb = new StringBuilder(ind).append("try:\n").append(body);
        for (JCCatch c : t.catchers) {
            String cn = allocLocal(c.param.sym);
            List<String> kinds = new ArrayList<>();
            Set<String> natives = new LinkedHashSet<>();
            List<Type> alts = c.param.type instanceof Type.UnionClassType ut ? new ArrayList<>(alternatives(ut)) : List.of(c.param.type);
            for (Type alt : alts) {
                ClassSymbol k = (ClassSymbol) types.erasure(alt).tsym;
                if (!userClasses.contains(k) && !STD_EXCEPTIONS.contains(k.flatname.toString())) {
                    throw new Unsupported(c, "catch of " + k.flatname + ", which nothing in the runtime throws");
                }
                kinds.add(clsName(k));
                String qn = k.flatname.toString();
                if (Set.of("java.lang.NullPointerException", "java.lang.RuntimeException", "java.lang.Exception", "java.lang.Throwable").contains(qn)) {
                    natives.addAll(List.of("AttributeError", "TypeError"));
                }
                if (Set.of("java.lang.StackOverflowError", "java.lang.VirtualMachineError", "java.lang.Error", "java.lang.Throwable").contains(qn)) natives.add("RecursionError");
            }
            kinds.addAll(natives);
            // Python deletes the name after the clause, but another clause or a lambda may still use it
            sb.append(ind).append("except ").append(kinds.size() == 1 ? kinds.get(0) : "(" + String.join(", ", kinds) + ")").append(" as _e:\n");
            sb.append(ind).append("    ").append(cn).append(" = ").append(natives.isEmpty() ? "_e" : "_native(_e)").append("\n");
            for (JCStatement s : c.body.stats) sb.append(emitStmt(s, ind + "    ", ""));
        }
        if (t.finalizer != null) sb.append(ind).append("finally:\n").append(emitBlockBody(t.finalizer.stats, ind + "    "));
        return sb.toString();
    }

    /** The cases of a switch statement, or of a switch expression whose result the emitted code returns. */
    String emitCases(JCExpression selector, List<JCCase> cases, boolean rules, boolean yields, String ind) {
        int id = ++tmpCounter;
        String sel = "_sw_" + id, st = "_sws_" + id;
        StringBuilder sb = new StringBuilder();
        if (!(selector instanceof RawExpr)) {
            sb.append(ind).append(sel).append(" = ").append(emitSelector(selector)).append("\n");
        } else {
            sel = ((RawExpr) selector).code;
        }
        if (rules) {
            boolean first = true;
            JCCase def = null;
            for (JCCase c : cases) {
                if (isDefault(c)) { def = c; continue; }
                sb.append(ind).append(first ? "if " : "elif ").append(caseLabelCond(sel, c, selector.type)).append(":\n");
                sb.append(emitArm(c, yields, ind + "    "));
                first = false;
            }
            if (def != null) sb.append(first ? "" : ind + "else:\n").append(emitArm(def, yields, first ? ind : ind + "    "));
            return sb.toString();
        }
        // a state machine, because one case can run on into the next
        sb.append(ind).append(st).append(" = -1\n");
        int defIdx = -1;
        boolean first = true;
        for (int i = 0; i < cases.size(); i++) {
            if (isDefault(cases.get(i))) { defIdx = i; continue; }
            sb.append(ind).append(first ? "if " : "elif ").append(caseLabelCond(sel, cases.get(i), selector.type)).append(": ").append(st).append(" = ").append(i).append("\n");
            first = false;
        }
        if (defIdx >= 0) sb.append(ind).append("if ").append(st).append(" == -1: ").append(st).append(" = ").append(defIdx).append("\n");
        sb.append(ind).append("while ").append(st).append(" != -1:\n");
        loopDepth++;
        for (int i = 0; i < cases.size(); i++) {
            sb.append(ind).append("    if ").append(st).append(" == ").append(i).append(":\n");
            for (JCStatement s : cases.get(i).stats) sb.append(emitStmt(s, ind + "        ", ""));
            sb.append(ind).append("        ").append(st).append(" = ").append(i + 1 < cases.size() ? i + 1 : -1).append("\n");
            sb.append(ind).append("        continue\n");
        }
        loopDepth--;
        return sb.append(ind).append("    break\n").toString();
    }

    String emitSelector(JCExpression e) {
        Type prim = types.unboxedType(e.type);
        return prim.getTag() != TypeTag.NONE ? coerceExpr(e, prim) : e.type.isPrimitive() ? emitExpr(e) : "_nvl_check(" + emitExpr(e) + ")";
    }

    static boolean isDefault(JCCase c) {
        return c.labels.isEmpty() || c.labels.stream().anyMatch(l -> l instanceof JCDefaultCaseLabel);
    }

    String emitArm(JCCase c, boolean yields, String ind) {
        if (yields && c.body instanceof JCExpression be) return flush(ind, () -> ind + "return " + coerceExpr(be, curRet) + "\n");
        if (c.body instanceof JCStatement bs) return emitStmtAsBlock(bs, ind);
        if (c.body instanceof JCExpression be) return flush(ind, () -> emitExprStmt(be, ind));
        return emitBlockBody(c.stats, ind);
    }

    String emitSwitchExpr(JCSwitchExpression se) {
        boolean simple = true, rules = se.cases.head.caseKind == CaseTree.CaseKind.RULE;
        for (JCCase c : se.cases) simple &= rules && c.body instanceof JCExpression;
        String s = emitSelector(se.selector);
        if (simple) {
            String sel = "_sw_" + (++tmpCounter), expr = "None";
            for (JCCase c : se.cases) if (isDefault(c)) expr = coerceExpr((JCExpression) c.body, se.type);
            for (int i = se.cases.size() - 1; i >= 0; i--) {
                JCCase c = se.cases.get(i);
                if (!isDefault(c)) expr = "(" + coerceExpr((JCExpression) c.body, se.type) + " if " + caseLabelCond(sel, c, se.selector.type) + " else " + expr + ")";
            }
            return "((" + sel + " := " + s + "), " + expr + ")[1]";
        }
        // Arms with statements become a function that is called where the expression stands.
        String fn = "_switch_" + (++tmpCounter), arg = "_v_" + tmpCounter;
        Set<VarSymbol> outer = new LinkedHashSet<>(assignedLocals(se.cases.toArray(new JCTree[0])));
        new TreeScanner() {
            @Override public void visitVarDef(JCVariableDecl v) { outer.remove(v.sym); super.visitVarDef(v); }
        }.scan(se.cases);
        StringBuilder def = new StringBuilder("def " + fn + "(" + arg + "):\n");
        StringJoiner names = new StringJoiner(", ");
        for (VarSymbol v : outer) names.add(localNames.getOrDefault(v, safeId(v.name.toString())));
        if (!outer.isEmpty()) def.append("    nonlocal ").append(names).append("\n");
        Type ret = curRet;
        curRet = se.type;
        nested++;
        def.append(emitCases(new RawExpr(arg, se.selector.type), se.cases, rules, true, "    "));
        nested--;
        curRet = ret;
        prelude.add(def.toString());
        return fn + "(" + s + ")";
    }

    String emitCond(JCExpression e) {
        String s = emitExpr(e);
        return e.type != null && !e.type.isPrimitive() ? "_nvl_check(" + s + ")" : s;
    }

    /** Whether evaluating {@code later} cannot change what this expression gives, so that Python may do it first. */
    boolean steady(JCExpression e, JCTree later) {
        if (e == null) return true;
        Set<VarSymbol> changed = later == null ? Set.of() : assignedLocals(later);
        boolean[] ok = {true}, reads = {false};
        new TreeScanner() {
            @Override public void scan(JCTree t) {
                if (t == null) return;
                if (t instanceof JCIdent id) {
                    if (id.sym instanceof VarSymbol v && !id.name.contentEquals("this")) {
                        if (v.owner instanceof ClassSymbol) reads[0] |= (v.flags() & Flags.FINAL) == 0;
                        else if (changed.contains(v)) ok[0] = false;
                    }
                } else if (t instanceof JCFieldAccess fa) {
                    if (fa.sym instanceof VarSymbol v && (v.flags() & Flags.FINAL) == 0 && !fa.name.contentEquals("length") && !fa.name.contentEquals("this")) reads[0] = true;
                    super.scan(t);
                } else if (t instanceof JCArrayAccess) {
                    reads[0] = true;
                    super.scan(t);
                } else if (t instanceof JCLiteral || t instanceof JCParens || t instanceof JCBinary || t instanceof JCTypeCast
                        || t instanceof JCUnary u && !u.getTag().isIncOrDecUnaryOp()) {
                    super.scan(t);
                } else if (!(t instanceof JCPrimitiveTypeTree)) {
                    ok[0] = false;
                }
            }
        }.scan(e);
        return ok[0] && (!reads[0] || later == null || isPure(later));
    }

    static boolean isPure(JCTree t) {
        boolean[] pure = {true};
        new TreeScanner() {
            @Override public void visitAssign(JCAssign a) { pure[0] = false; }
            @Override public void visitAssignop(JCAssignOp a) { pure[0] = false; }
            @Override public void visitUnary(JCUnary u) { if (u.getTag().isIncOrDecUnaryOp()) pure[0] = false; else super.visitUnary(u); }
            @Override public void visitNewClass(JCNewClass n) { pure[0] = false; }
            @Override public void visitSwitchExpression(JCSwitchExpression s) { pure[0] = false; }
            @Override public void visitApply(JCMethodInvocation i) {
                Symbol s = TreeInfo.symbol(i.meth);
                String owner = s == null || s.enclClass() == null ? "" : s.enclClass().flatname.toString();
                if (!owner.matches("java\\.lang\\.(String|Math|Integer|Long|Character|Double|Boolean)")) pure[0] = false;
                super.visitApply(i);
            }
        }.scan(t);
        return pure[0];
    }

    /** A variable to read and write: its Python text, and what has to be evaluated once before both. */
    record Place(String read, List<String> setup, String owner, String field, String index) {
        String store(String value) {
            if (field != null) return "_jset_attr(" + owner + ", " + field + ", " + value + ")";
            if (index != null) return "_jset_idx(" + owner + ", " + index + ", " + value + ")";
            return "(" + read + " := " + value + ")";
        }
    }

    Place place(JCExpression target, JCTree later) {
        JCExpression e = TreeInfo.skipParens(target);
        List<String> setup = new ArrayList<>();
        if (e instanceof JCArrayAccess aa) {
            String a = emitExpr(aa.indexed), i = coerceExpr(aa.index, syms.intType);
            if (!steady(aa.indexed, later) || !steady(aa.index, later)) {
                String ta = "_t" + (++tmpCounter), ti = "_t" + (++tmpCounter);
                setup.add(ta + " := " + a);
                setup.add(ti + " := " + i);
                a = ta;
                i = ti;
            }
            return new Place(a + "[" + i + "]", setup, a, null, i);
        }
        if (e instanceof JCFieldAccess fa && fa.sym instanceof VarSymbol v && !v.isStatic()) {
            String o = emitOwner(fa);
            if (!steady(fa.selected, later)) {
                String to = "_t" + (++tmpCounter);
                setup.add(to + " := " + o);
                o = to;
            }
            return new Place(o + "." + fieldName(v), setup, o, json(fieldName(v)), null);
        }
        Symbol sym = TreeInfo.symbol(e);
        if (sym instanceof VarSymbol v && v.owner instanceof ClassSymbol owner) {
            String o = v.isStatic() ? clsName(owner) : selfFor(owner);
            return new Place(o + "." + fieldName(v), setup, o, json(fieldName(v)), null);
        }
        return new Place(emitExpr(e), setup, null, null, null);
    }

    static String inSetup(Place p, String result) {
        if (p.setup.isEmpty()) return result;
        return "[" + String.join(", ", p.setup) + ", " + result + "][" + p.setup.size() + "]";
    }

    static String asStatement(String walrus) {
        int at = walrus.indexOf(" := ");
        return walrus.substring(0, at) + " = " + walrus.substring(at + 4);
    }

    /** The new value of {@code cur} after a compound assignment or a step by one. */
    String updated(JCExpression e, String cur) {
        JCExpression rhs = e instanceof JCAssignOp ao ? ao.rhs : null;
        Type lhs = e instanceof JCAssignOp ao ? ao.lhs.type : ((JCUnary) e).arg.type;
        Tag tag = e instanceof JCAssignOp ao ? ao.getTag().noAssignOp() : e.getTag() == Tag.PREINC || e.getTag() == Tag.POSTINC ? Tag.PLUS : Tag.MINUS;
        if (tag == Tag.PLUS && !types.unboxedTypeOrType(lhs).isPrimitive()) return textOf(cur, lhs) + " + " + emitText(rhs);
        Type rt = rhs == null ? syms.intType : types.unboxedTypeOrType(rhs.type), lt = types.unboxedTypeOrType(lhs);
        String l = lhs.isPrimitive() ? cur : coerceCode(cur, lhs, lt), r = rhs == null ? "1" : coerceExpr(rhs, rt);
        boolean shift = tag == Tag.SL || tag == Tag.SR || tag == Tag.USR;
        Type res = lt.getTag() == TypeTag.BOOLEAN ? lt : promoted(lt, shift ? syms.intType : rt);
        return box(convert(arith(tag, l, lt, r, rt, res), res, lt), lt, lhs);
    }

    Type promoted(Type a, Type b) {
        if (isDouble(a) || isDouble(b)) return syms.doubleType;
        if (isFloat(a) || isFloat(b)) return syms.floatType;
        return isLong(a) || isLong(b) ? syms.longType : syms.intType;
    }

    /** A conversion between two primitive types. */
    String convert(String s, Type from, Type to) {
        if (from.getTag() == to.getTag() || to.getTag() == TypeTag.BOOLEAN) return s;
        if (isDouble(to)) return isFloat(from) ? s : "float(" + s + ")";
        if (isFloat(to)) return "_f32(" + s + ")";
        if (isFloat(from) || isDouble(from)) {
            if (isLong(to)) return "_f2l(" + s + ")";
            return isInt(to) ? "_f2i(" + s + ")" : narrow("_f2i(" + s + ")", to);
        }
        if (isLong(to) || isInt(to) && !isLong(from) || isShort(to) && isByte(from)) return s;
        return narrow(s, to);
    }

    /** The object for a primitive value, when its Python value alone does not tell its Java class. */
    String box(String s, Type from, Type to) {
        if (from == null || !from.isPrimitive() || to == null || to.isPrimitive()) return s;
        if (isChar(from)) return "JChar(" + s + ")";
        if (isLong(from)) return "JLongBox(" + s + ")";
        if (isByte(from)) return "JByteBox(" + s + ")";
        if (isShort(from)) return "JShortBox(" + s + ")";
        return isFloat(from) ? "JFloat(" + s + ")" : s;
    }

    String coerceCode(String s, Type from, Type to) {
        if (from == null || to == null || to.getTag() == TypeTag.VOID || from.getTag() == TypeTag.BOT) return s;
        if (to.isPrimitive()) {
            if (from.isPrimitive()) return convert(s, from, to);
            Type prim = types.unboxedType(from);
            if (prim.getTag() == TypeTag.NONE) prim = types.unboxedType(types.erasure(from));
            if (prim.getTag() == TypeTag.NONE) prim = to;   // a cast from Object
            if (prim.getTag() == TypeTag.BOOLEAN) return "_nvl_check(" + s + ")";
            return convert((isFloat(prim) || isDouble(prim) ? "float(" : "int(") + s + ")", prim, to);
        }
        if (!from.isPrimitive()) return s;
        Type prim = types.unboxedType(to);
        if (prim.getTag() == TypeTag.NONE || prim.getTag() == from.getTag()) return box(s, from, to);
        return box(convert(s, from, prim), prim, to);   // Character c = 65
    }

    String emitConstant(Number k, Type t) {
        double d = isFloat(t) ? (double) k.floatValue() : k.doubleValue();
        return Double.isNaN(d) ? "JDouble.NaN" : Double.isInfinite(d) ? (d < 0 ? "JDouble.NEGATIVE_INFINITY" : "JDouble.POSITIVE_INFINITY") : String.valueOf(d);
    }

    /** The text of a value of a static type, as string concatenation and {@code println} make it. */
    String textOf(String s, Type t) {
        if (isChar(t)) return "chr(" + s + ")";
        if (isFloat(t)) return "_jstr(JFloat(" + s + "))";
        if (isIntegral(t)) return "str(" + s + ")";
        return "_jstr(" + s + ")";
    }

    String emitText(JCExpression e) {
        JCExpression x = TreeInfo.skipParens(e);
        if (x instanceof JCLiteral lit && isString(lit.type) || x instanceof JCBinary b && isString(b.type)) return emitExpr(x);
        return textOf(emitExpr(e), e.type);
    }

    /** {@code v instanceof t} for a non-primitive type. */
    String typeTest(JCTree at, String v, Type type) {
        Type t = types.erasure(type);
        if (t.getTag() == TypeTag.ARRAY) {
            Type elem = ((Type.ArrayType) t).elemtype;
            return "(isinstance(" + v + ", JArray) and _v.elem_kind == ".replace("_v", v.contains(":=") ? v.substring(1, v.indexOf(" ")) : v) + json(elem.isPrimitive() ? elem.toString() : "ref") + ")";
        }
        ClassSymbol c = (ClassSymbol) t.tsym;
        String qn = c.flatname.toString();
        if (userClasses.contains(c) || STD_EXCEPTIONS.contains(qn)) return "isinstance(" + v + ", " + clsName(c) + ")";
        if (qn.equals("java.lang.String")) return "isinstance(" + v + ", str)";
        if (BOX_TESTS.contains(qn)) return "_is_box(" + v + ", " + json(qn) + ")";
        String mapped = RUNTIME_CLASSES.get(qn);
        if (mapped == null) throw new Unsupported(at, "instanceof " + qn);
        if (qn.equals("java.util.ArrayList") || qn.equals("java.util.HashMap") || qn.equals("java.util.HashSet")) return "(type(" + v + ") is " + mapped + ")";
        return "isinstance(" + v + ", " + mapped + ")";
    }

    String emitCast(JCTypeCast tc) {
        Type from = tc.expr.type, to = tc.type;
        String s = emitExpr(tc.expr);
        if (to.isPrimitive()) {
            if (!from.isPrimitive() && types.unboxedType(from).getTag() == TypeTag.NONE) {
                s = "_cast_box(" + s + ", " + json(types.boxedClass(to).flatname.toString()) + ")";
            }
            return coerceCode(s, from, to);
        }
        if (from.isPrimitive()) return coerceCode(s, from, to);
        Type e = types.erasure(to);
        if (from.getTag() == TypeTag.BOT || types.isSubtype(types.erasure(from), e) || !(e.tsym instanceof ClassSymbol c) || e.getTag() == TypeTag.ARRAY) return s;
        String qn = c.flatname.toString();
        if (BOX_TESTS.contains(qn) || qn.equals("java.lang.String")) return "_cast_box(" + s + ", " + json(qn) + ")";
        if (userClasses.contains(c) || STD_EXCEPTIONS.contains(qn) || RUNTIME_CLASSES.containsKey(qn)) return "_cast(" + s + ", " + clsName(c) + ", " + json(qn) + ")";
        return s;
    }

    String constantText(Object k, Type t) {
        if (k instanceof String s) return json(s);
        if (t.getTag() == TypeTag.BOOLEAN) return ((Number) k).intValue() != 0 ? "True" : "False";
        return isFloat(t) || isDouble(t) ? emitConstant((Number) k, t) : String.valueOf(((Number) k).longValue());
    }

    /** The object of a field access; a field of {@code super} is one of the same object. */
    String emitOwner(JCFieldAccess fa) {
        return fa.selected instanceof JCIdent id && id.name.contentEquals("super") ? curSelf : emitExpr(fa.selected);
    }

    String libraryField(String owner, String n) {
        String mapped = mapStaticField(owner, n);
        if (mapped != null) return mapped;
        String adapted = matchAdapter(List.of(owner + "#" + n, owner + "." + n), List.of());
        if (adapted != null) return adapted;
        traps.put(owner + "#" + n, "unmapped static field");
        return "_trap(" + json(owner + "#" + n) + ")";
    }

    /** A binary operation on two primitive values, as Java promotes them. */
    String arith(Tag tag, String l, Type lt, String r, Type rt, Type res) {
        boolean floating = isFloat(res) || isDouble(res);
        String w = isLong(res) ? "l" : "i";
        if (floating) {
            // an int beside a float is exact in Python too, but a long has to be rounded first
            if (isLong(lt)) l = "float(" + l + ")";
            if (isLong(rt)) r = "float(" + r + ")";
        }
        switch (tag) {
            case DIV: return floating ? narrow("_jdiv_f(" + l + ", " + r + ")", res) : "_" + w + "div(" + l + ", " + r + ")";
            case MOD: return floating ? narrow("_jrem_f(" + l + ", " + r + ")", res) : "_" + w + "rem(" + l + ", " + r + ")";
            case SL: return "_" + w + "shl(" + l + ", " + r + ")";
            case SR: return "_" + w + "shr(" + l + ", " + r + ")";
            case USR: return "_" + w + "ushr(" + l + ", " + r + ")";
            case BITAND: return "(" + l + " & " + r + ")";
            case BITOR: return "(" + l + " | " + r + ")";
            case BITXOR: return "(" + l + " ^ " + r + ")";
            case PLUS: case MINUS: case MUL:
                String s = l + (tag == Tag.PLUS ? " + " : tag == Tag.MINUS ? " - " : " * ") + r;
                return isDouble(res) ? "(" + s + ")" : narrow(s, res);
            default: throw new Unsupported(null, "unsupported binary op: " + tag);
        }
    }

    /** Whether values of a type are objects in Python too, so that {@code is} compares them as Java does. */
    boolean hasIdentity(Type t) {
        if (t.getTag() == TypeTag.ARRAY) return true;
        return t.getTag() == TypeTag.CLASS && t.tsym instanceof ClassSymbol c && userClasses.contains(c) && !c.isInterface();
    }

    List<String> argList(List<JCExpression> args, MethodSymbol m, Type varargs) {
        List<String> out = new ArrayList<>();
        List<VarSymbol> ps = m == null ? List.of() : m.getParameters();
        int fixed = varargs == null ? args.size() : ps.size() - 1;
        for (int i = 0; i < fixed; i++) out.add(coerceExpr(args.get(i), i < ps.size() ? ps.get(i).type : null));
        if (varargs != null) {
            StringJoiner j = new StringJoiner(", ", "JArray([", varargs.isPrimitive() ? "], " + json(varargs.toString()) + ")" : "])");
            for (int i = fixed; i < args.size(); i++) j.add(coerceExpr(args.get(i), varargs));
            out.add(j.toString());
        }
        return out;
    }

    String localRead(VarSymbol v) {
        String self = curSelf;
        if (localNames.containsKey(v)) return localNames.get(v);
        for (ClassSymbol c = curClass; c != null; c = c.owner.enclClass()) {
            if (captures(c).contains(v)) return self + "._cap_" + v.name;
            if (!hasOuter(c)) break;
            self += "._outer_" + clsName(c);
        }
        return safeId(v.name.toString());
    }

    String newLibraryObject(ClassSymbol cs, List<String> argCodes, List<JCExpression> trees) {
        String qn = cs.flatname.toString(), args = "(" + String.join(", ", argCodes) + ")";
        if (STD_EXCEPTIONS.contains(qn)) {
            // new AssertionError('x') and its like take any value
            return clsName(cs) + args;
        }
        switch (qn) {
            case "java.lang.String":
                if (trees.isEmpty()) return "''";
                if (trees.get(0).type.getTag() == TypeTag.ARRAY) {
                    Type elem = ((Type.ArrayType) trees.get(0).type).elemtype;
                    return (elem.getTag() == TypeTag.BYTE ? "_jstr_from_bytes" : "_jstr_from_chars") + args;
                }
                return "_jstr(_nvl_check" + args + ")";
            case "java.lang.Object": return "JObject()";
            case "java.lang.Integer": case "java.lang.Long": case "java.lang.Double": case "java.lang.Character": case "java.lang.Boolean":
                break;
            case "java.util.concurrent.atomic.AtomicBoolean": return "JAtomicReference(" + (argCodes.isEmpty() ? "False" : argCodes.get(0)) + ")";
            case "java.util.concurrent.atomic.AtomicReference": return "JAtomicReference" + args;
            case "java.util.EnumMap": return "JTreeMap" + (trees.get(0).type.tsym.flatName().contentEquals("java.lang.Class") ? "()" : args);
            case "java.util.AbstractMap$SimpleEntry": return "JMapEntry" + args;
            case "java.util.zip.CRC32": return "JCRC32()";
            case "java.util.zip.Adler32": return "JAdler32()";
            case "java.io.DataOutputStream": return "JDataOutputStream" + args;
            case "java.io.DataInputStream": return "JDataInputStream" + args;
            case "java.util.IntSummaryStatistics": return "JStatistics([], JIntStream)";
            default:
                String mapped = RUNTIME_CLASSES.get(qn);
                if (mapped != null && !mapped.startsWith("_") && !cs.isInterface()) return mapped + args;
        }
        String adapted = matchAdapter(List.of(qn + "#<init>(" + trees.size() + ")", qn + "#<init>", qn + ".<init>"), argCodes);
        if (adapted != null) return adapted;
        traps.put(qn + "#<init>", "unmapped JDK constructor");
        return "_trap(" + json(qn + "#<init>") + ")";
    }

    static String kindOf(Type elem) {
        return elem != null && elem.isPrimitive() ? elem.toString() : "ref";
    }

    static String call(String fn, List<String> args) {
        return fn + "(" + String.join(", ", args) + ")";
    }

    /** A receiver whose null Python would not notice in this use. */
    String sure(JCExpression recv, String r) {
        JCExpression e = recv == null ? null : TreeInfo.skipParens(recv);
        if (e == null || e instanceof JCLiteral || e instanceof JCNewClass || e instanceof JCBinary || e.type != null && (e.type.constValue() != null || e.type.isPrimitive())
            || e instanceof JCIdent id && (id.name.contentEquals("this") || id.name.contentEquals("super"))) return r;
        return "_nvl_check(" + r + ")";
    }

    /** {@code super}; inside a nested function Python needs to be told whose. */
    String superRef() {
        return nested == 0 ? "super()" : "super(" + clsName(curClass) + ", " + curSelf + ")";
    }

    static List<Type> alternatives(Type.UnionClassType t) {
        List<Type> out = new ArrayList<>();
        for (Type alt : t.getAlternativeTypes()) out.add(alt);
        return out;
    }

    static Set<String> words(String s) {
        return Set.of(s.split(" "));
    }

    String mapStringCall(String mn, JCExpression recv, String r, List<String> ea, List<JCExpression> args, List<VarSymbol> params, String owner) {
        if (!owner.equals("java.lang.String")) {
            if (!words("chars isEmpty").contains(mn)) return null;
            r = "_jstr(" + r + ")";
        }
        List<String> all = new ArrayList<>(ea);
        if (r != null) all.add(0, r);
        return switch (mn) {
            case "length" -> "_jstr_len(" + r + ")";
            case "charAt" -> call("_jstr_char_at", all);
            case "substring", "subSequence" -> call("_jstr_substring", all);
            case "indexOf" -> call("_jstr_index_of", all);
            case "lastIndexOf" -> call("_jstr_last_index_of", all);
            case "contains" -> "(_jstr(" + ea.get(0) + ") in " + r + ")";
            case "startsWith" -> ea.size() == 1 ? r + ".startswith(" + ea.get(0) + ")" : call("_jstr_starts", all);
            case "endsWith" -> r + ".endswith(" + ea.get(0) + ")";
            case "equals" -> "(" + sure(recv, r) + " == " + ea.get(0) + ")";
            case "contentEquals" -> "(" + sure(recv, r) + " == _jstr(" + ea.get(0) + "))";
            case "equalsIgnoreCase" -> call("_jstr_eq_ic", all);
            case "compareTo" -> call("_jstr_cmp", all);
            case "compareToIgnoreCase" -> call("_jstr_cmp_ic", all);
            case "hashCode" -> "_jhash(" + sure(recv, r) + ")";
            case "toString", "intern" -> sure(recv, r);
            case "trim" -> "_jstr_trim(" + r + ")";
            case "strip" -> "_jstr_strip(" + r + ")";
            case "stripLeading" -> "_jstr_strip_leading(" + r + ")";
            case "stripTrailing" -> "_jstr_strip_trailing(" + r + ")";
            case "codePointAt" -> call("_jstr_code_point_at", all);
            case "codePointCount" -> call("_jstr_code_point_count", all);
            case "regionMatches" -> call("_jstr_region_matches", all);
            case "toUpperCase" -> r + ".upper()";
            case "toLowerCase" -> r + ".lower()";
            case "concat" -> "(" + r + " + " + ea.get(0) + ")";
            case "replace" -> call("_jstr_replace", all);
            case "matches" -> "JPattern.matches(" + ea.get(0) + ", " + sure(recv, r) + ")";
            case "replaceAll" -> "JPattern.compile(" + ea.get(0) + ").matcher(" + sure(recv, r) + ").replaceAll(" + ea.get(1) + ")";
            case "replaceFirst" -> "JPattern.compile(" + ea.get(0) + ").matcher(" + sure(recv, r) + ").replaceFirst(" + ea.get(1) + ")";
            case "split" -> call("_jstr_split", all);
            case "toCharArray" -> "_jstr_chars(" + r + ")";
            case "chars" -> "JIntStream(_jstr_chars(" + r + "))";
            case "lines" -> "JStream(_jstr_lines(" + r + "))";
            case "getBytes" -> call("_jstr_get_bytes", all);
            case "isEmpty" -> "(len(" + r + ") == 0)";
            case "isBlank" -> "_jstr_is_blank(" + r + ")";
            case "repeat" -> call("_jstr_repeat", all);
            case "valueOf", "copyValueOf" -> params.get(0).type.getTag() == TypeTag.ARRAY ? call("_jstr_from_chars", ea) : emitText(args.get(0));
            case "format", "formatted" -> call("_jstr_format", all);
            case "join" -> {
                boolean iterable = params.size() == 2 && params.get(1).type.getTag() != TypeTag.ARRAY;
                yield "_jstr_join(" + ea.get(0) + ", " + (iterable ? ea.get(1) : "[" + String.join(", ", ea.subList(1, ea.size())) + "]") + ")";
            }
            default -> null;
        };
    }

    /** The classes of {@code java.lang} around primitive values. */
    String mapBoxCall(String owner, String mn, MethodSymbol ms, JCExpression recv, String r, List<String> ea, List<JCExpression> args) {
        if (!BOX_TESTS.contains(owner) || Set.of("java.lang.Object", "java.lang.Comparable", "java.lang.CharSequence").contains(owner)) return null;
        String cls = "J" + owner.substring("java.lang.".length());
        Type ret = ms.getReturnType(), p0 = ms.getParameters().isEmpty() ? null : ms.getParameters().get(0).type;
        if (r != null) {
            if (mn.endsWith("Value") && args.isEmpty()) {
                if (owner.equals("java.lang.Number")) return "_number(" + r + ", " + json(ret.toString()) + ")";
                return coerceCode(r, ms.enclClass().type, ret);
            }
            return switch (mn) {
                case "compareTo" -> "_jcmp(" + r + ", " + ea.get(0) + ")";
                case "equals" -> "_jeq(" + sure(recv, r) + ", " + ea.get(0) + ")";
                case "hashCode" -> "_jhash(" + sure(recv, r) + ")";
                case "toString" -> "_jstr(" + sure(recv, r) + ")";
                case "isNaN", "isInfinite" -> "JDouble." + mn + "(" + r + ")";
                default -> null;
            };
        }
        Type prim = types.unboxedType(ms.enclClass().type);
        if (mn.equals("valueOf") && p0.isPrimitive()) return coerceCode(coerceExpr(args.get(0), p0), p0, ms.enclClass().type);
        if (mn.equals("toString") && args.size() == 1) return textOf(ea.get(0), prim);
        if (mn.equals("hashCode")) return "_jhash(" + box(ea.get(0), prim, syms.objectType) + ")";
        boolean radix = args.size() == 2;
        switch (cls) {
            case "JInteger": case "JLong":
                if (mn.equals("valueOf") || mn.startsWith("parse")) {
                    if (mn.startsWith("parseUnsigned")) return call(cls + ".parseUnsigned", ea);
                    return box(call(cls + "." + (cls.equals("JLong") ? "parseLong" : "parseInt"), ea), prim, ret);
                }
                if (mn.equals("sum")) return narrow(ea.get(0) + " + " + ea.get(1), ret);
                if (mn.equals("max") || mn.equals("min")) return call(mn, ea);
                if (mn.equals("toUnsignedLong")) return "(" + ea.get(0) + " & 0xFFFFFFFF)";
                return words("toString toUnsignedString toHexString toOctalString toBinaryString bitCount numberOfLeadingZeros numberOfTrailingZeros highestOneBit lowestOneBit rotateLeft rotateRight reverse reverseBytes compare compareUnsigned signum divideUnsigned remainderUnsigned").contains(mn)
                    ? call(cls + "." + mn, ea) : null;
            case "JShort": case "JByte":
                if (mn.equals("toUnsignedInt")) return "(" + ea.get(0) + (cls.equals("JByte") ? " & 0xFF)" : " & 0xFFFF)");
                if (mn.equals("valueOf") || mn.startsWith("parse")) return "JInteger.parseSmall(" + ea.get(0) + ", " + (radix ? ea.get(1) : "10") + ", " + (cls.equals("JByte") ? "8" : "16") + ")";
                return mn.equals("compare") ? "(" + ea.get(0) + " - " + ea.get(1) + ")" : null;
            case "JDouble": case "JFloat":
                if (mn.equals("valueOf") || mn.startsWith("parse")) {
                    String parsed = call("JDouble.parseDouble", ea);
                    return cls.equals("JFloat") ? box("_f32(" + parsed + ")", prim, ret) : parsed;
                }
                if (mn.equals("sum")) return arith(Tag.PLUS, ea.get(0), prim, ea.get(1), prim, prim);
                if (mn.equals("max") || mn.equals("min")) return call("JMath." + mn, ea);
                if (words("isNaN isInfinite isFinite compare").contains(mn)) return call("JDouble." + mn, ea);
                return words("doubleToLongBits doubleToRawLongBits longBitsToDouble floatToIntBits floatToRawIntBits intBitsToFloat").contains(mn) ? call("JDouble." + mn, ea) : null;
            case "JBoolean":
                if (mn.equals("valueOf") || mn.equals("parseBoolean")) return "(_jstr(" + ea.get(0) + ").lower() == 'true')";
                if (mn.equals("compare")) return "(" + ea.get(0) + " - " + ea.get(1) + ")";
                if (mn.equals("logicalXor")) return "(" + ea.get(0) + " != " + ea.get(1) + ")";
                return mn.equals("logicalAnd") ? "(" + ea.get(0) + " and " + ea.get(1) + ")" : mn.equals("logicalOr") ? "(" + ea.get(0) + " or " + ea.get(1) + ")" : null;
            case "JCharacter":
                if (mn.equals("compare")) return "(" + ea.get(0) + " - " + ea.get(1) + ")";
                return words("isDigit isLetter isLetterOrDigit isAlphabetic isWhitespace isSpaceChar isUpperCase isLowerCase toUpperCase toLowerCase digit forDigit getNumericValue toChars charCount").contains(mn)
                    ? call("JCharacter." + mn, ea) : null;
            default: return null;
        }
    }

    String mapIoCall(String owner, String mn, MethodSymbol ms, String r, List<String> ea, List<JCExpression> args) {
        String known = switch (owner) {
            case "java.io.ByteArrayOutputStream" -> "write toByteArray toString size reset flush close";
            case "java.io.ByteArrayInputStream" -> "read available skip mark reset markSupported close readAllBytes";
            case "java.io.InputStream", "java.io.FilterInputStream" -> "read readAllBytes readNBytes available skip mark reset markSupported close";
            case "java.io.OutputStream", "java.io.FilterOutputStream" -> "write flush close";
            case "java.io.Reader", "java.io.StringReader", "java.io.InputStreamReader" -> "read ready close";
            case "java.io.BufferedReader" -> "read readLine ready lines close";
            case "java.util.Scanner" -> "next nextInt nextLong nextShort nextByte nextDouble nextFloat nextBoolean nextLine hasNext hasNextInt hasNextLong hasNextDouble hasNextBoolean hasNextLine close";
            case "java.io.DataOutputStream" -> "writeByte writeShort writeInt writeLong writeFloat writeDouble writeUTF flush close";
            case "java.io.DataInputStream" -> "readByte readUnsignedByte readShort readUnsignedShort readInt readLong readFloat readDouble readUTF close";
            case "java.math.BigInteger" -> "valueOf add subtract multiply divide remainder mod pow negate abs bitLength toByteArray intValue longValue compareTo equals toString signum gcd modPow modInverse isProbablePrime sqrt max min shiftLeft shiftRight testBit bitCount doubleValue and or xor not divideAndRemainder hashCode";
            case "java.math.BigDecimal" -> "valueOf add subtract multiply divide remainder pow setScale stripTrailingZeros negate abs signum scale precision unscaledValue max min compareTo equals hashCode toPlainString toBigInteger doubleValue intValue longValue toString";
            case "java.nio.ByteBuffer", "java.nio.Buffer" -> "allocate wrap put get order position limit remaining hasRemaining flip rewind clear array hasArray putShort getShort putInt getInt putLong getLong putFloat getFloat putDouble getDouble";
            case "java.nio.charset.Charset" -> "defaultCharset forName name";
            case "java.security.MessageDigest" -> "getInstance update digest reset";
            case "java.util.Base64" -> "getEncoder getUrlEncoder getDecoder getUrlDecoder";
            case "java.util.Base64$Encoder" -> "withoutPadding encode encodeToString";
            case "java.util.Base64$Decoder" -> "decode";
            case "java.util.zip.CRC32", "java.util.zip.Adler32", "java.util.zip.Checksum" -> "update getValue reset";
            case "java.time.LocalDate" -> "of parse plusDays minusDays getYear getMonthValue getDayOfMonth isBefore isAfter toString";
            case "java.time.Instant" -> "ofEpochMilli ofEpochSecond toEpochMilli getEpochSecond plusSeconds plusMillis toString";
            case "java.time.Duration" -> "ofSeconds ofMillis ofMinutes ofHours between toMillis getSeconds plus minus";
            default -> "";
        };
        if (!words(known).contains(mn)) return null;
        if (owner.equals("java.nio.charset.Charset") && mn.equals("name")) return "_jstr(" + r + ")";
        String simple = owner.equals("java.nio.Buffer") ? "ByteBuffer" : owner.substring(owner.lastIndexOf('.') + 1);
        if (owner.equals("java.nio.ByteBuffer") && mn.equals("put")) mn = args.get(0).type.getTag() == TypeTag.ARRAY ? "put_bytes" : "put_byte";
        if (owner.equals("java.nio.ByteBuffer") && mn.equals("get")) mn = "get_byte";
        return call((ms.isStatic() ? "J" + simple : r) + "." + safeId(mn), ea);
    }
}

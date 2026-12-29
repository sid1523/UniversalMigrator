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

    static final Set<String> STD_EXCEPTIONS = Set.of(
        "java.lang.Throwable", "java.lang.Exception", "java.lang.RuntimeException",
        "java.lang.IllegalArgumentException", "java.lang.IllegalStateException",
        "java.lang.NumberFormatException", "java.lang.NullPointerException",
        "java.lang.ArithmeticException", "java.lang.IndexOutOfBoundsException",
        "java.lang.ArrayIndexOutOfBoundsException", "java.lang.StringIndexOutOfBoundsException",
        "java.lang.UnsupportedOperationException", "java.util.NoSuchElementException",
        "java.lang.ClassCastException", "java.lang.AssertionError", "java.lang.OutOfMemoryError", "java.io.IOException"
    );

    static final Set<String> RUNTIME_SUPERCLASSES = Set.of(
        "java.io.InputStream", "java.io.FilterInputStream",
        "java.io.OutputStream", "java.io.FilterOutputStream"
    );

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
    final Map<ClassSymbol, Integer> anonCounters = new HashMap<>();
    final List<String> deferredClasses = new ArrayList<>();
    final Map<String, List<AdapterRule>> adapterRules = new LinkedHashMap<>();
    final Set<String> appliedAdapters = new TreeSet<>();
    final Set<String> extraImports = new LinkedHashSet<>();
    int tmpCounter = 0;
    int loopDepth = 0;
    boolean asksForClassNames = false;
    Map<VarSymbol, String> capturedFields = new HashMap<>();
    final ArrayDeque<ClassSymbol> anonymous = new ArrayDeque<>();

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

        StringBuilder py = new StringBuilder();
        py.append("# Generated by umig java-python (javac 17 attributed AST)\n");
        py.append("from __future__ import annotations\n");
        py.append("import sys\n");
        py.append("import java_rt as _rt\n");
        py.append("from java_rt import (\n");
        py.append("    _Break, _Continue, _trap, _i8, _i16, _i32, _i64, _u16, _f32, _f2i, _f2l,\n");
        py.append("    _idiv, _irem, _ldiv, _lrem, _ishl, _ishr, _iushr, _lshl, _lshr, _lushr,\n");
        py.append("    _jdiv_f, _jrem_f, _chr, _jstr, _jeq, _jhash, _jcmp, _new_array, _sam, _invoke, _anon,\n");
        py.append("    _jstr_len, _jstr_char_at, _jstr_substring, _jstr_index_of, _jstr_last_index_of,\n");
        py.append("    _jstr_trim, _jstr_strip, _jstr_strip_leading, _jstr_strip_trailing, _jstr_is_blank,\n");
        py.append("    _jstr_code_point_count, _jcs_len, _jcs_char_at, _jstr_region_matches, _jstr_replace, _jstr_split, _jstr_cmp, _jstr_cmp_ic, _jstr_format,\n");
        py.append("    _jstr_get_bytes, _jstr_from_bytes, _jstr_from_chars, _nvl_check,\n");
        py.append("    _jset_attr, _jset_idx, _jupd_attr, _jupd_idx, _JClass, _jclass, _java_name, _Overloads,\n");
        py.append("    JObject, JEnum, JArray, JStringBuilder, JList, JDeque, JMap, JMapEntry, JSet,\n");
        py.append("    JOptional, JMath, JCharacter, JInteger, JLong, JDouble, JArrays, JCollections,\n");
        py.append("    JObjects, JComparator, JPattern, JMatcher, JClassLoader,\n");
        py.append("    JInputStream, JFilterInputStream, JOutputStream, JFilterOutputStream,\n");
        py.append("    JByteArrayOutputStream, JByteArrayInputStream,\n");
        py.append("    JBigInteger, JSystem, JStream, JIntStream, JCollectors, JByteOrder, JByteBuffer, JCharset,\n");
        py.append("    JMessageDigest, JBase64, JCRC32, JAdler32, JLocalDate, JInstant, JDuration,\n");
        py.append("    JRoundingMode, JBigDecimal, JDataOutputStream, JDataInputStream,\n");
        py.append("    JThrowable, JException, JRuntimeException, JIllegalArgumentException,\n");
        py.append("    JIllegalStateException, JNumberFormatException, JNullPointerException,\n");
        py.append("    JArithmeticException, JIndexOutOfBoundsException, JArrayIndexOutOfBoundsException,\n");
        py.append("    JStringIndexOutOfBoundsException, JUnsupportedOperationException,\n");
        py.append("    JNoSuchElementException, JClassCastException, JAssertionError, JOutOfMemoryError, JIOException,\n");
        py.append(")\n\n");

        StringBuilder bodyPy = new StringBuilder();
        List<ClassSymbol> ordered = tr.topologicalOrder();
        List<String> enumClinitCalls = new ArrayList<>();
        List<String> clinitCalls = new ArrayList<>();
        int methodCount = 0;
        for (ClassSymbol cls : ordered) {
            JCClassDecl decl = tr.decls.get(cls);
            if (decl == null) continue;
            try {
                List<String> targetClinit = (cls.flags() & Flags.ENUM) != 0 ? enumClinitCalls : clinitCalls;
                String code = tr.emitClass(cls, decl, targetClinit);
                bodyPy.append(code).append("\n");
                for (JCTree def : decl.defs) if (def instanceof JCMethodDecl) methodCount++;
            } catch (Unsupported u) {
                tr.errors.add(tr.loc(cls, u.at) + ": " + u.getMessage());
            }
        }
        for (String imp : tr.extraImports) {
            if (!imp.startsWith("import ") && !imp.startsWith("from ")) {
                py.append("import ").append(imp).append("\n");
            } else {
                py.append(imp).append("\n");
            }
        }
        if (!tr.extraImports.isEmpty()) py.append("\n");
        py.append(bodyPy);
        for (String extra : tr.deferredClasses) {
            py.append(extra).append("\n");
        }
        if (tr.asksForClassNames) py.append(tr.classNames()).append("\n");
        // Emit enum static initializers before class static initializers (matches Java enum availability).
        for (String init : enumClinitCalls) {
            py.append(init).append("\n");
        }
        for (String init : clinitCalls) {
            py.append(init).append("\n");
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
                py.append("\nif __name__ == '__main__':\n");
                py.append("    ").append(mainCls).append(".main(JArray(sys.argv[1:], 'str'))\n");
            }
        }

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
        return switch (qn) {
            case "java.lang.Object" -> "JObject";
            case "java.lang.Enum" -> "JEnum";
            case "java.lang.String" -> "str";
            case "java.lang.Throwable" -> "JThrowable";
            case "java.lang.Exception" -> "JException";
            case "java.lang.RuntimeException" -> "JRuntimeException";
            case "java.lang.IllegalArgumentException" -> "JIllegalArgumentException";
            case "java.lang.IllegalStateException" -> "JIllegalStateException";
            case "java.lang.NumberFormatException" -> "JNumberFormatException";
            case "java.lang.NullPointerException" -> "JNullPointerException";
            case "java.lang.ArithmeticException" -> "JArithmeticException";
            case "java.lang.IndexOutOfBoundsException" -> "JIndexOutOfBoundsException";
            case "java.lang.ArrayIndexOutOfBoundsException" -> "JArrayIndexOutOfBoundsException";
            case "java.lang.StringIndexOutOfBoundsException" -> "JStringIndexOutOfBoundsException";
            case "java.lang.UnsupportedOperationException" -> "JUnsupportedOperationException";
            case "java.util.NoSuchElementException" -> "JNoSuchElementException";
            case "java.lang.ClassCastException" -> "JClassCastException";
            case "java.lang.AssertionError" -> "JAssertionError";
            case "java.lang.OutOfMemoryError" -> "JOutOfMemoryError";
            case "java.lang.ClassLoader" -> "JClassLoader";
            case "java.io.InputStream" -> "JInputStream";
            case "java.io.FilterInputStream" -> "JFilterInputStream";
            case "java.io.OutputStream" -> "JOutputStream";
            case "java.io.FilterOutputStream" -> "JFilterOutputStream";
            case "java.io.IOException" -> "JIOException";
            default -> {
                String s = qn.replace('.', '_').replace('$', '_');
                yield PY_KEYWORDS.contains(s) ? s + "_" : s;
            }
        };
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

    String paramSig(MethodSymbol m) {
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
        if (owner != null && overloadedNames.getOrDefault(owner, Set.of()).contains(raw)) {
            return safeId(raw) + "__" + paramSig(m);
        }
        return safeId(raw);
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
    final Set<VarSymbol> outerCaptured = new HashSet<>();

    boolean inheritsRuntimeStream(ClassSymbol cls) {
        for (Type t = cls.getSuperclass(); t != null && t.tsym instanceof ClassSymbol c; t = c.getSuperclass()) {
            if (RUNTIME_SUPERCLASSES.contains(c.flatName().toString())) return true;
        }
        return false;
    }

    /** Java names of the classes whose Python names differ, for programs that ask for them. */
    String classNames() {
        StringBuilder sb = new StringBuilder();
        for (ClassSymbol c : userClasses) {
            String full = c.flatname.toString(), simple = c.name.toString();
            if (full.equals(clsName(c)) && !simple.contains("_")) continue;
            sb.append("_java_name(").append(clsName(c)).append(", ").append(json(full)).append(", ").append(json(simple)).append(")\n");
        }
        return sb.toString();
    }

    String emitClass(ClassSymbol cls, JCClassDecl decl, List<String> clinitCalls) {
        ClassSymbol prevCls = curClass;
        curClass = cls;
        StringBuilder sb = new StringBuilder();
        String name = clsName(cls);

        List<String> bases = new ArrayList<>();
        boolean isEnum = (cls.flags() & Flags.ENUM) != 0;
        boolean isInterface = (cls.flags() & Flags.INTERFACE) != 0;
        boolean isRecord = (cls.flags() & Flags.RECORD) != 0;
        if (isEnum) {
            bases.add("JEnum");
        } else if (decl.extending != null && decl.extending.type != null) {
            bases.add(clsName((ClassSymbol) types.erasure(decl.extending.type).tsym));
        } else if (!isInterface) {
            bases.add("JObject");
        }
        for (JCExpression impl : decl.implementing) {
            if (impl.type != null && impl.type.tsym instanceof ClassSymbol ic && userClasses.contains(ic)) {
                String bn = clsName(ic);
                if (!bases.contains(bn)) bases.add(bn);
            }
        }
        sb.append("class ").append(name).append("(").append(String.join(", ", bases)).append("):\n");

        // Collect fields, static initializers, constructors, methods.
        List<JCVariableDecl> staticFields = new ArrayList<>();
        List<JCVariableDecl> instanceFields = new ArrayList<>();
        List<JCBlock> staticBlocks = new ArrayList<>();
        List<JCBlock> instanceBlocks = new ArrayList<>();
        List<JCMethodDecl> ctors = new ArrayList<>();
        List<JCMethodDecl> methods = new ArrayList<>();
        List<JCVariableDecl> enumConsts = new ArrayList<>();

        for (JCTree def : decl.defs) {
            if (def instanceof JCVariableDecl v) {
                if ((v.mods.flags & Flags.ENUM) != 0) enumConsts.add(v);
                else if ((v.mods.flags & Flags.STATIC) != 0 || isInterface) staticFields.add(v);
                else instanceFields.add(v);
            } else if (def instanceof JCBlock b) {
                if ((b.flags & Flags.STATIC) != 0) staticBlocks.add(b);
                else instanceBlocks.add(b);
            } else if (def instanceof JCMethodDecl m) {
                if (m.sym.isConstructor()) ctors.add(m);
                else methods.add(m);
            }
        }

        // Static field placeholders
        for (JCVariableDecl f : staticFields) {
            sb.append("    ").append(safeId(f.name.toString())).append(" = ").append(defaultVal(f.type)).append("\n");
        }
        // Static initializer method
        if (!staticFields.isEmpty() || !staticBlocks.isEmpty() || isEnum) {
            sb.append("    @classmethod\n    def _clinit(cls):\n");
            curStatic = true;
            curSelf = "cls";
            boolean wroteAny = false;
            if (isEnum) {
                int ord = 0;
                for (JCVariableDecl ec : enumConsts) {
                    String en = ec.name.toString();
                    String args = "()";
                    if (ec.init instanceof JCNewClass nc) {
                        args = emitCtorCallArgs(nc.args, (MethodSymbol) nc.constructor);
                    }
                    String target = "_e_" + safeId(en);
                    sb.append("        ").append(target).append(" = object.__new__(cls)\n");
                    sb.append("        ").append(target).append("._name = ").append(json(en)).append("\n");
                    sb.append("        ").append(target).append("._ordinal = ").append(ord++).append("\n");
                    sb.append("        ").append(target).append("._init_fields()\n");
                    MethodSymbol ctorSym = ec.init instanceof JCNewClass nc ? (MethodSymbol) nc.constructor : null;
                    if (ctorSym != null) {
                        sb.append("        ").append(target).append(".").append(methodName(ctorSym)).append(args).append("\n");
                    } else {
                        sb.append("        ").append(target).append("._ctor()\n");
                    }
                    sb.append("        cls.").append(safeId(en)).append(" = ").append(target).append("\n");
                    wroteAny = true;
                }
                sb.append("        cls._values_list = [");
                StringJoiner j = new StringJoiner(", ");
                for (JCVariableDecl ec : enumConsts) j.add("cls." + safeId(ec.name.toString()));
                sb.append(j).append("]\n");
            }
            for (JCVariableDecl f : staticFields) {
                if (f.init != null) {
                    sb.append("        cls.").append(safeId(f.name.toString())).append(" = ").append(emitExpr(f.init)).append("\n");
                    wroteAny = true;
                }
            }
            for (JCBlock b : staticBlocks) {
                String body = emitBlockBody(b.stats, "        ");
                sb.append(body);
                wroteAny = true;
            }
            if (!wroteAny) sb.append("        pass\n");
            clinitCalls.add(name + "._clinit()");
        }
        if (isEnum) {
            sb.append("    @classmethod\n    def values(cls):\n        return JArray(list(cls._values_list))\n");
            sb.append("    @classmethod\n    def valueOf(cls, name):\n");
            sb.append("        for _v in cls._values_list:\n            if _v._name == name: return _v\n");
            sb.append("        raise JIllegalArgumentException('No enum constant ' + str(name))\n");
        }

        // Instance field initializer helper
        sb.append("    def _init_fields(self):\n");
        curStatic = false;
        curSelf = "self";
        boolean hasUserSuper = decl.extending != null && decl.extending.type != null
            && userClasses.contains((ClassSymbol) types.erasure(decl.extending.type).tsym);
        boolean hasRuntimeSuper = decl.extending != null && decl.extending.type != null
            && RUNTIME_SUPERCLASSES.contains(types.erasure(decl.extending.type).tsym.flatName().toString());
        boolean hasSuper = hasUserSuper || hasRuntimeSuper;
        boolean isStdExcSuper = decl.extending != null && decl.extending.type != null
            && STD_EXCEPTIONS.contains(types.erasure(decl.extending.type).tsym.flatName().toString());
        if (hasSuper) {
            sb.append("        super()._init_fields()\n");
        }
        boolean wroteInst = false;
        for (JCVariableDecl f : instanceFields) {
            String fn = safeId(f.name.toString());
            String store = isRecord ? "_rec_" + fn : fn;
            if (f.init != null) {
                sb.append("        self.").append(store).append(" = ").append(emitExpr(f.init)).append("\n");
            } else {
                sb.append("        self.").append(store).append(" = ").append(defaultVal(f.type)).append("\n");
            }
            wroteInst = true;
        }
        for (JCBlock b : instanceBlocks) {
            sb.append(emitBlockBody(b.stats, "        "));
            wroteInst = true;
        }
        if (!wroteInst && !hasSuper) sb.append("        pass\n");

        // Constructors
        if (ctors.isEmpty() && !isRecord && !isInterface) {
            sb.append("    def _ctor(self):\n");
            if (hasSuper) sb.append("        super()._ctor()\n");
            else if (isStdExcSuper) sb.append("        super().__init__()\n");
            else sb.append("        pass\n");
        }
        for (JCMethodDecl m : ctors) {
            sb.append(emitCtor(cls, m, instanceFields, isRecord, hasSuper, isStdExcSuper));
        }
        // Methods
        for (JCMethodDecl m : methods) {
            // Skip javac-generated synthetic enum values/valueOf
            if (isEnum && (m.mods.flags & Flags.SYNTHETIC) != 0) continue;
            if (isEnum && m.sym.name.toString().equals("values") && m.params.isEmpty()) continue;
            if (isEnum && m.sym.name.toString().equals("valueOf") && m.params.size() == 1) continue;
            sb.append(emitMethod(cls, m));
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
        // Record helpers (accessors, equals, hashCode, toString)
        if (isRecord) {
            for (JCVariableDecl f : instanceFields) {
                String fn = safeId(f.name.toString());
                sb.append("    def ").append(fn).append("(self):\n        return self._rec_").append(fn).append("\n");
            }
            sb.append("    def toString(self):\n");
            StringJoiner sj = new StringJoiner(" + ', ' + ");
            for (JCVariableDecl f : instanceFields) {
                String fn = safeId(f.name.toString());
                sj.add(json(f.name.toString() + "=") + " + _jstr(self._rec_" + fn + ")");
            }
            sb.append("        return ").append(json(cls.name.toString() + "[")).append(instanceFields.isEmpty() ? "" : " + " + sj).append(" + ']'\n");
            sb.append("    def equals(self, other):\n");
            sb.append("        if not isinstance(other, ").append(name).append("): return False\n");
            if (instanceFields.isEmpty()) {
                sb.append("        return True\n");
            } else {
                StringJoiner ej = new StringJoiner(" and ");
                for (JCVariableDecl f : instanceFields) {
                    String fn = safeId(f.name.toString());
                    ej.add("_jeq(self._rec_" + fn + ", other._rec_" + fn + ")");
                }
                sb.append("        return ").append(ej).append("\n");
            }
        }
        // Convenience factory method for `new Cls(...)`
        if (!isEnum && !isInterface) {
            for (JCMethodDecl m : ctors) {
                String cn = methodName(m.sym);
                List<String> ps = new ArrayList<>();
                for (JCVariableDecl p : m.params) ps.add(safeId(p.name.toString()));
                String pList = String.join(", ", ps);
                String factory = "_new" + (cn.equals("_ctor") ? "" : cn.substring("_ctor".length()));
                sb.append("    @classmethod\n    def ").append(factory).append("(cls").append(ps.isEmpty() ? "" : ", " + pList).append("):\n");
                sb.append("        _obj = cls.__new__(cls)\n");
                sb.append("        _obj._init_fields()\n");
                sb.append("        _obj.").append(cn).append("(").append(pList).append(")\n");
                sb.append("        return _obj\n");
            }
            if (ctors.isEmpty()) {
                sb.append("    @classmethod\n    def _new(cls):\n");
                sb.append("        _obj = cls.__new__(cls)\n");
                sb.append("        _obj._init_fields()\n");
                sb.append("        _obj._ctor()\n");
                sb.append("        return _obj\n");
            }
        }

        curClass = prevCls;
        return sb.toString();
    }

    String emitCtor(ClassSymbol cls, JCMethodDecl m, List<JCVariableDecl> instanceFields, boolean isRecord, boolean hasSuper, boolean isStdExcSuper) {
        localNames.clear();
        curStatic = false;
        curSelf = "self";
        curRet = syms.voidType;
        StringBuilder sb = new StringBuilder();
        String cn = methodName(m.sym);
        List<String> ps = new ArrayList<>();
        ps.add("self");
        for (JCVariableDecl p : m.params) {
            String pn = allocLocal(p.sym);
            ps.add(pn);
        }
        sb.append("    def ").append(cn).append("(").append(String.join(", ", ps)).append("):\n");
        if (m.body == null || (isRecord && (m.mods.flags & Flags.GENERATEDCONSTR) != 0)) {
            if (isRecord) {
                for (JCVariableDecl f : instanceFields) {
                    String fn = safeId(f.name.toString());
                    sb.append("        self._rec_").append(fn).append(" = ").append(fn).append("\n");
                }
            } else {
                sb.append("        pass\n");
            }
            return sb.toString();
        }
        List<JCStatement> stats = m.body.stats;
        if (!stats.isEmpty() && stats.get(0) instanceof JCExpressionStatement es && es.expr instanceof JCMethodInvocation inv) {
            if (inv.meth instanceof JCIdent id && id.name.toString().equals("this")) {
                MethodSymbol target = (MethodSymbol) id.sym;
                sb.append("        self.").append(methodName(target)).append(emitArgs(inv.args, target)).append("\n");
                stats = stats.subList(1, stats.size());
            } else if (inv.meth instanceof JCIdent id && id.name.toString().equals("super")) {
                MethodSymbol target = (MethodSymbol) id.sym;
                if (hasSuper) {
                    sb.append("        super().").append(methodName(target)).append(emitArgs(inv.args, target)).append("\n");
                } else if (isStdExcSuper) {
                    sb.append("        super().__init__").append(emitArgs(inv.args, target)).append("\n");
                }
                stats = stats.subList(1, stats.size());
            }
        } else if (hasSuper) {
            sb.append("        super()._ctor()\n");
        } else if (isStdExcSuper) {
            sb.append("        super().__init__()\n");
        }
        String body = emitBlockBody(stats, "        ");
        sb.append(body);
        return sb.toString();
    }

    String emitMethod(ClassSymbol cls, JCMethodDecl m) {
        localNames.clear();
        boolean isStatic = (m.mods.flags & Flags.STATIC) != 0;
        boolean isAbstract = (m.mods.flags & Flags.ABSTRACT) != 0 || m.body == null;
        curStatic = isStatic;
        curSelf = isStatic ? clsName(cls) : "self";
        curRet = m.sym.getReturnType();
        StringBuilder sb = new StringBuilder();
        if (isStatic) sb.append("    @staticmethod\n");
        String mn = methodName(m.sym);
        List<String> ps = new ArrayList<>();
        if (!isStatic) ps.add("self");
        int pi = 0;
        for (JCVariableDecl p : m.params) {
            String pn = allocLocal(p.sym);
            boolean isVarArg = (m.sym.flags() & Flags.VARARGS) != 0 && pi == m.params.size() - 1;
            ps.add(isVarArg ? "*" + pn : (isIntegral(p.type) ? pn + ": int" : pn));
            pi++;
        }
        sb.append("    def ").append(mn).append("(").append(String.join(", ", ps)).append("):\n");
        if (isAbstract) {
            sb.append("        pass\n");
            return sb.toString();
        }
        // Convert varargs tuple to JArray
        if ((m.sym.flags() & Flags.VARARGS) != 0 && !m.params.isEmpty()) {
            String last = localNames.get(m.params.get(m.params.size() - 1).sym);
            sb.append("        if len(").append(last).append(") == 1 and isinstance(").append(last).append("[0], JArray):\n");
            sb.append("            ").append(last).append(" = ").append(last).append("[0]\n");
            sb.append("        else:\n");
            sb.append("            ").append(last).append(" = JArray(").append(last).append(")\n");
        }
        sb.append(emitBlockBody(m.body.stats, "        "));
        return sb.toString();
    }

    // ---- statements -----------------------------------------------------------------------

    String emitBlockBody(List<JCStatement> stats, String ind) {
        StringBuilder sb = new StringBuilder();
        for (JCStatement st : stats) sb.append(emitStmt(st, ind, ""));
        return sb.length() == 0 ? ind + "pass\n" : sb.toString();
    }

    String emitStmt(JCStatement st, String ind, String label) {
        if (st == null || st instanceof JCSkip) return ind + "pass\n";
        if (st instanceof JCBlock b) {
            return emitBlockBody(b.stats, ind);
        }
        if (st instanceof JCVariableDecl v) {
            String vn = allocLocal(v.sym);
            String init = v.init == null ? defaultVal(v.type) : coerceExpr(v.init, v.type);
            return ind + vn + " = " + init + "\n";
        }
        if (st instanceof JCExpressionStatement es) {
            return emitExprStmt(es.expr, ind);
        }
        if (st instanceof VCReturnMarker) {
            return ind + "return\n";
        }
        if (st instanceof JCReturn r) {
            if (r.expr == null) return ind + "return\n";
            return ind + "return " + coerceExpr(r.expr, curRet) + "\n";
        }
        if (st instanceof JCIf i) {
            StringBuilder sb = new StringBuilder();
            sb.append(ind).append("if ").append(emitExpr(i.cond)).append(":\n");
            sb.append(emitStmtAsBlock(i.thenpart, ind + "    "));
            if (i.elsepart != null) {
                if (i.elsepart instanceof JCIf) {
                    sb.append(ind).append("el").append(emitStmt(i.elsepart, ind, "").substring(ind.length()));
                } else {
                    sb.append(ind).append("else:\n");
                    sb.append(emitStmtAsBlock(i.elsepart, ind + "    "));
                }
            }
            return sb.toString();
        }
        if (st instanceof JCWhileLoop w) {
            Jumps j = jumps(w, w.body, label, false);
            return emitLoop(j, "while " + emitExpr(w.cond) + ":\n", w.body, "", ind);
        }
        if (st instanceof JCDoWhileLoop d) {
            Jumps j = jumps(d, d.body, label, true);
            return emitLoop(j, "while True:\n", d.body, "if not (" + emitExpr(d.cond) + "): break\n", ind);
        }
        if (st instanceof JCForLoop f) {
            StringBuilder sb = new StringBuilder();
            for (JCStatement init : f.init) sb.append(emitStmt(init, ind, ""));
            Jumps j = jumps(f, f.body, label, !f.step.isEmpty());
            String cond = f.cond == null ? "True" : emitExpr(f.cond);
            StringBuilder step = new StringBuilder();
            for (JCExpressionStatement x : f.step) step.append(emitExprStmt(x.expr, ""));
            return sb.append(emitLoop(j, "while " + cond + ":\n", f.body, step.toString(), ind)).toString();
        }
        if (st instanceof JCEnhancedForLoop ef) {
            String vn = allocLocal(ef.var.sym);
            Jumps j = jumps(ef, ef.body, label, false);
            return emitLoop(j, "for " + vn + " in " + emitExpr(ef.expr) + ":\n", ef.body, "", ind);
        }
        if (st instanceof JCSwitch sw) {
            Jumps j = jumps(sw, sw, label, false);
            return catchBreak(j, ind, bi -> emitSwitchStmt(sw, bi));
        }
        if (st instanceof JCLabeledStatement ls) {
            String name = ls.label.toString();
            if (ls.body instanceof JCSwitch || isLoop(ls.body)) return emitStmt(ls.body, ind, name);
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
        if (st instanceof JCThrow th) {
            return ind + "raise " + emitExpr(th.expr) + "\n";
        }
        if (st instanceof JCAssert a) {
            String msg = a.detail == null ? "''" : "_jstr(" + emitExpr(a.detail) + ")";
            return ind + "if not (" + emitExpr(a.cond) + "): raise JAssertionError(" + msg + ")\n";
        }
        if (st instanceof JCTry t) {
            StringBuilder sb = new StringBuilder();
            List<String> resNames = new ArrayList<>();
            for (JCTree res : t.resources) {
                if (res instanceof JCVariableDecl rv) {
                    String rn = allocLocal(rv.sym);
                    sb.append(ind).append(rn).append(" = ").append(emitExpr(rv.init)).append("\n");
                    resNames.add(rn);
                }
            }
            sb.append(ind).append("try:\n");
            sb.append(emitBlockBody(t.body.stats, ind + "    "));
            for (JCCatch c : t.catchers) {
                String cn = allocLocal(c.param.sym);
                String excTypes = emitCatchType(c.param.type);
                sb.append(ind).append("except ").append(excTypes).append(" as ").append(cn).append(":\n");
                sb.append(emitBlockBody(c.body.stats, ind + "    "));
            }
            if (t.finalizer != null || !resNames.isEmpty()) {
                sb.append(ind).append("finally:\n");
                if (t.finalizer != null) sb.append(emitBlockBody(t.finalizer.stats, ind + "    "));
                for (int k = resNames.size() - 1; k >= 0; k--) {
                    sb.append(ind).append("    if ").append(resNames.get(k)).append(" is not None: ").append(resNames.get(k)).append(".close()\n");
                }
            }
            return sb.toString();
        }
        throw new Unsupported(st, "unsupported statement: " + st.getClass().getSimpleName());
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
        String loop = catchBreak(j, ind, bi -> {
            StringBuilder sb = new StringBuilder(bi).append(head);
            String in = bi + "    ";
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

    String emitSwitchStmt(JCSwitch sw, String ind) {
        String sel = "_sw_" + (++tmpCounter);
        String st = "_sws_" + tmpCounter;
        StringBuilder sb = new StringBuilder();
        sb.append(ind).append(sel).append(" = ").append(emitExpr(sw.selector)).append("\n");
        // Check if arrow-style rule switch (no fallthrough)
        if (ruleStyle(sw)) {
            boolean first = true;
            JCCase def = null;
            for (JCCase c : sw.cases) {
                if (c.labels.isEmpty() || c.labels.get(0) instanceof JCDefaultCaseLabel) { def = c; continue; }
                String cond = caseLabelCond(sel, c, sw.selector.type);
                sb.append(ind).append(first ? "if " : "elif ").append(cond).append(":\n");
                if (c.body instanceof JCStatement bs) sb.append(emitStmtAsBlock(bs, ind + "    "));
                else if (c.body instanceof JCExpression be) sb.append(ind).append("    ").append(emitExpr(be)).append("\n");
                else sb.append(emitBlockBody(c.stats, ind + "    "));
                first = false;
            }
            if (def != null) {
                sb.append(ind).append(first ? "" : "else:\n");
                String di = first ? ind : ind + "    ";
                if (def.body instanceof JCStatement bs) sb.append(emitStmtAsBlock(bs, di));
                else if (def.body instanceof JCExpression be) sb.append(di).append(emitExpr(be)).append("\n");
                else sb.append(emitBlockBody(def.stats, di));
            }
            return sb.toString();
        }
        // Statement switch with faithful fall-through state machine
        sb.append(ind).append(st).append(" = -1\n");
        int defIdx = -1;
        for (int i = 0; i < sw.cases.size(); i++) {
            JCCase c = sw.cases.get(i);
            if (c.labels.isEmpty() || c.labels.get(0) instanceof JCDefaultCaseLabel) { defIdx = i; continue; }
            String cond = caseLabelCond(sel, c, sw.selector.type);
            sb.append(ind).append(st == null ? "" : (i == 0 || (i == 1 && defIdx == 0) ? "if " : "elif ")).append(cond).append(": ").append(st).append(" = ").append(i).append("\n");
        }
        if (defIdx >= 0) {
            sb.append(ind).append("if ").append(st).append(" == -1: ").append(st).append(" = ").append(defIdx).append("\n");
        }
        sb.append(ind).append("while ").append(st).append(" != -1:\n");
        for (int i = 0; i < sw.cases.size(); i++) {
            JCCase c = sw.cases.get(i);
            sb.append(ind).append("    if ").append(st).append(" == ").append(i).append(":\n");
            for (JCStatement s : c.stats) {
                sb.append(emitStmt(s, ind + "        ", ""));
            }
            sb.append(ind).append("        ").append(st).append(" = ").append(i + 1 < sw.cases.size() ? i + 1 : -1).append("\n");
            sb.append(ind).append("        continue\n");
        }
        sb.append(ind).append("    break\n");
        return sb.toString();
    }

    String caseLabelCond(String sel, JCCase c, Type selType) {
        List<String> parts = new ArrayList<>();
        for (JCCaseLabel lbl : c.labels) {
            if (lbl instanceof JCExpression cl) {
                if (selType != null && (selType.tsym.flags() & Flags.ENUM) != 0 && cl instanceof JCIdent id) {
                    parts.add(sel + " is " + clsName((ClassSymbol) types.erasure(selType).tsym) + "." + safeId(id.name.toString()));
                } else {
                    parts.add(sel + " == " + emitExpr(cl));
                }
            }
        }
        return parts.isEmpty() ? "True" : String.join(" or ", parts);
    }

    String emitCatchType(Type t) {
        if (t instanceof Type.UnionClassType ut) {
            StringJoiner j = new StringJoiner(", ", "(", ")");
            for (Type alt : ut.getAlternativeTypes()) j.add(clsName((ClassSymbol) types.erasure(alt).tsym));
            return j.toString();
        }
        if (t != null && t.tsym instanceof ClassSymbol cs) return clsName(cs);
        return "JException";
    }

    String emitExprStmt(JCExpression expr, String ind) {
        if (expr instanceof JCAssign a) {
            return ind + emitLValue(a.lhs) + " = " + coerceExpr(a.rhs, a.lhs.type) + "\n";
        }
        if (expr instanceof JCUnary u && (u.getTag() == Tag.PREINC || u.getTag() == Tag.POSTINC || u.getTag() == Tag.PREDEC || u.getTag() == Tag.POSTDEC)) {
            String target = emitLValue(u.arg);
            String op = (u.getTag() == Tag.PREINC || u.getTag() == Tag.POSTINC) ? " + 1" : " - 1";
            return ind + target + " = " + narrow(target + op, u.arg.type) + "\n";
        }
        if (expr instanceof JCAssignOp ao) {
            String target = emitLValue(ao.lhs);
            String rhs = emitExpr(ao.rhs);
            return ind + emitCompoundAssign(target, ao.lhs.type, ao.getTag(), rhs, ao.rhs.type) + "\n";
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
        if (t == null) return expr;
        return switch (t.getTag()) {
            case BYTE -> "_i8(" + expr + ")";
            case SHORT -> "_i16(" + expr + ")";
            case INT -> "_i32(" + expr + ")";
            case LONG -> "_i64(" + expr + ")";
            case CHAR -> "_u16(" + expr + ")";
            case FLOAT -> "_f32(" + expr + ")";
            case DOUBLE -> "float(" + expr + ")";
            default -> expr;
        };
    }

    String coerceExpr(JCExpression expr, Type target) {
        String s = emitExpr(expr);
        if (target == null || expr.type == null) return s;
        if (isCharLike(expr.type) && target.getTag() == TypeTag.CLASS && isString(target)) return "_chr(" + s + ")";
        if (target.isPrimitive() && !expr.type.isPrimitive()) return narrow(s, target);
        if (isFloat(target) && !isFloat(expr.type)) return "_f32(" + s + ")";
        if (isDouble(target) && isIntegral(expr.type)) return "float(" + s + ")";
        if ((isInt(target) || isLong(target)) && (isFloat(expr.type) || isDouble(expr.type))) {
            return isInt(target) ? "_f2i(" + s + ")" : "_f2l(" + s + ")";
        }
        return s;
    }

    String emitLValue(JCExpression e) {
        if (e instanceof JCIdent id) {
            if (id.sym instanceof VarSymbol vs) {
                if (vs.owner instanceof ClassSymbol owner) {
                    if ((vs.flags() & Flags.STATIC) != 0) return clsName(owner) + "." + safeId(vs.name.toString());
                    boolean inRec = (owner.flags() & Flags.RECORD) != 0;
                    return curSelf + "." + (inRec ? "_rec_" : "") + safeId(vs.name.toString());
                }
                return localNames.getOrDefault(vs, safeId(vs.name.toString()));
            }
            return safeId(id.name.toString());
        }
        if (e instanceof JCFieldAccess fa) {
            if (fa.sym instanceof VarSymbol vs && (vs.flags() & Flags.STATIC) != 0) {
                return clsName(vs.enclClass()) + "." + safeId(vs.name.toString());
            }
            return emitExpr(fa.selected) + "." + safeId(fa.name.toString());
        }
        if (e instanceof JCArrayAccess aa) {
            return emitExpr(aa.indexed) + "[" + emitExpr(aa.index) + "]";
        }
        return emitExpr(e);
    }

    String emitCompoundAssign(String target, Type lhsType, Tag tag, String rhs, Type rhsType) {
        if (tag == Tag.PLUS_ASG && isString(lhsType)) {
            return target + " = _jstr(" + target + ") + _jstr(" + rhs + ")";
        }
        if (tag == Tag.DIV_ASG && isIntegral(lhsType)) {
            return target + " = " + narrow((isLong(lhsType) ? "_ldiv" : "_idiv") + "(" + target + ", " + rhs + ")", lhsType);
        }
        if (tag == Tag.MOD_ASG && isIntegral(lhsType)) {
            return target + " = " + narrow((isLong(lhsType) ? "_lrem" : "_irem") + "(" + target + ", " + rhs + ")", lhsType);
        }
        if (tag == Tag.SL_ASG) return target + " = " + narrow((isLong(lhsType) ? "_lshl" : "_ishl") + "(" + target + ", " + rhs + ")", lhsType);
        if (tag == Tag.SR_ASG) return target + " = " + narrow((isLong(lhsType) ? "_lshr" : "_ishr") + "(" + target + ", " + rhs + ")", lhsType);
        if (tag == Tag.USR_ASG) return target + " = " + narrow((isLong(lhsType) ? "_lushr" : "_iushr") + "(" + target + ", " + rhs + ")", lhsType);
        String op = switch (tag) {
            case PLUS_ASG -> "+"; case MINUS_ASG -> "-"; case MUL_ASG -> "*";
            case DIV_ASG -> "/"; case MOD_ASG -> "%"; case BITAND_ASG -> "&";
            case BITOR_ASG -> "|"; case BITXOR_ASG -> "^";
            default -> throw new Unsupported(null, "unsupported assign op: " + tag);
        };
        if (op.equals("/") && (isFloat(lhsType) || isDouble(lhsType))) {
            return target + " = " + narrow("_jdiv_f(" + target + ", " + rhs + ")", lhsType);
        }
        return target + " = " + narrow("(" + target + " " + op + " " + rhs + ")", lhsType);
    }

    String emitExpr(JCExpression e) {
        if (e == null) return "None";
        if (e instanceof JCParens p) return "(" + emitExpr(p.expr) + ")";
        if (e instanceof JCLiteral lit) return emitLiteral(lit);
        if (e instanceof JCIdent id) return emitIdent(id);
        if (e instanceof JCFieldAccess fa) return emitFieldAccess(fa);
        if (e instanceof JCArrayAccess aa) return emitExpr(aa.indexed) + "[" + emitExpr(aa.index) + "]";
        if (e instanceof JCAssign a) {
            String rv = coerceExpr(a.rhs, a.lhs.type);
            if (a.lhs instanceof JCArrayAccess aa) {
                return "_jset_idx(" + emitExpr(aa.indexed) + ", " + emitExpr(aa.index) + ", " + rv + ")";
            }
            if (a.lhs instanceof JCFieldAccess fa) {
                if (fa.sym instanceof VarSymbol vs && (vs.flags() & Flags.STATIC) != 0) {
                    return "_jset_attr(" + clsName(vs.enclClass()) + ", " + json(safeId(vs.name.toString())) + ", " + rv + ")";
                }
                return "_jset_attr(" + emitExpr(fa.selected) + ", " + json(safeId(fa.name.toString())) + ", " + rv + ")";
            }
            if (a.lhs instanceof JCIdent id && id.sym instanceof VarSymbol vs && vs.owner instanceof ClassSymbol owner) {
                String target = (vs.flags() & Flags.STATIC) != 0 ? clsName(owner) : curSelf;
                String field = ((vs.flags() & Flags.STATIC) == 0 && (owner.flags() & Flags.RECORD) != 0 ? "_rec_" : "") + safeId(vs.name.toString());
                return "_jset_attr(" + target + ", " + json(field) + ", " + rv + ")";
            }
            String lv = emitLValue(a.lhs);
            return "(" + lv + " := " + rv + ")";
        }
        if (e instanceof JCAssignOp ao) {
            String rhs = emitExpr(ao.rhs);
            if (ao.lhs instanceof JCArrayAccess aa) {
                String stmt = emitCompoundAssign("_old", ao.lhs.type, ao.getTag(), rhs, ao.rhs.type);
                int eq = stmt.indexOf(" = ");
                return "_jupd_idx(" + emitExpr(aa.indexed) + ", " + emitExpr(aa.index) + ", lambda _old: " + stmt.substring(eq + 3) + ", False)";
            }
            if (ao.lhs instanceof JCFieldAccess fa) {
                String stmt = emitCompoundAssign("_old", ao.lhs.type, ao.getTag(), rhs, ao.rhs.type);
                int eq = stmt.indexOf(" = ");
                String obj = (fa.sym instanceof VarSymbol vs && (vs.flags() & Flags.STATIC) != 0) ? clsName(vs.enclClass()) : emitExpr(fa.selected);
                String field = safeId(fa.name.toString());
                return "_jupd_attr(" + obj + ", " + json(field) + ", lambda _old: " + stmt.substring(eq + 3) + ", False)";
            }
            if (ao.lhs instanceof JCIdent id && id.sym instanceof VarSymbol vs && vs.owner instanceof ClassSymbol owner) {
                String stmt = emitCompoundAssign("_old", ao.lhs.type, ao.getTag(), rhs, ao.rhs.type);
                int eq = stmt.indexOf(" = ");
                String target = (vs.flags() & Flags.STATIC) != 0 ? clsName(owner) : curSelf;
                String field = ((vs.flags() & Flags.STATIC) == 0 && (owner.flags() & Flags.RECORD) != 0 ? "_rec_" : "") + safeId(vs.name.toString());
                return "_jupd_attr(" + target + ", " + json(field) + ", lambda _old: " + stmt.substring(eq + 3) + ", False)";
            }
            String lv = emitLValue(ao.lhs);
            String stmt = emitCompoundAssign(lv, ao.lhs.type, ao.getTag(), rhs, ao.rhs.type);
            int eq = stmt.indexOf(" = ");
            return "(" + lv + " := " + stmt.substring(eq + 3) + ")";
        }
        if (e instanceof JCUnary u) return emitUnary(u);
        if (e instanceof JCBinary b) return emitBinary(b);
        if (e instanceof JCConditional c) {
            return "(" + emitExpr(c.truepart) + " if " + emitExpr(c.cond) + " else " + emitExpr(c.falsepart) + ")";
        }
        if (e instanceof JCTypeCast tc) {
            String inner = emitExpr(tc.expr);
            Type target = tc.type;
            if (isInt(target) && (isFloat(tc.expr.type) || isDouble(tc.expr.type))) return "_f2i(" + inner + ")";
            if (isLong(target) && (isFloat(tc.expr.type) || isDouble(tc.expr.type))) return "_f2l(" + inner + ")";
            if (target.isPrimitive()) return narrow(inner, target);
            return inner;
        }
        if (e instanceof JCInstanceOf io) {
            if (io.pattern instanceof JCBindingPattern bp) {
                String target = clsName((ClassSymbol) types.erasure(bp.var.type).tsym);
                String vn = allocLocal(bp.var.sym);
                return "(isinstance((" + vn + " := " + emitExpr(io.expr) + "), " + target + "))";
            }
            String target = clsName((ClassSymbol) types.erasure(io.pattern.type).tsym);
            return "isinstance(" + emitExpr(io.expr) + ", " + target + ")";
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
            case CHAR -> String.valueOf((int) ((Number) lit.value).intValue());
            case BYTE, SHORT, INT -> String.valueOf(_toInt(lit.value));
            case LONG -> String.valueOf(((Number) lit.value).longValue());
            case FLOAT, DOUBLE -> {
                double d = ((Number) lit.value).doubleValue();
                if (Double.isNaN(d)) yield "float('nan')";
                if (Double.isInfinite(d)) yield d < 0 ? "float('-inf')" : "float('inf')";
                yield String.valueOf(d);
            }
            case CLASS -> json(lit.value.toString());
            default -> String.valueOf(lit.value);
        };
    }

    static int _toInt(Object v) {
        if (v instanceof Number n) return n.intValue();
        return 0;
    }

    /** The object an unqualified member of `owner` belongs to: this one, or one that an anonymous class was made in. */
    String selfFor(ClassSymbol owner) {
        String self = curSelf;
        for (ClassSymbol c : anonymous) {
            if (c.isSubClass(owner, types)) break;
            self += "._outer";
        }
        return self;
    }

    String emitIdent(JCIdent id) {
        String n = id.name.toString();
        if (n.equals("this")) return curSelf;
        if (n.equals("super")) return "super()";
        if (id.sym instanceof VarSymbol vs) {
            if (vs.owner instanceof ClassSymbol owner) {
                if ((vs.flags() & Flags.STATIC) != 0) {
                    String qn = owner.flatname.toString();
                    if (qn.equals("java.lang.Integer") && n.equals("MAX_VALUE")) return "JInteger.MAX_VALUE";
                    if (qn.equals("java.lang.Integer") && n.equals("MIN_VALUE")) return "JInteger.MIN_VALUE";
                    if (qn.equals("java.lang.Long") && n.equals("MAX_VALUE")) return "JLong.MAX_VALUE";
                    if (qn.equals("java.lang.Long") && n.equals("MIN_VALUE")) return "JLong.MIN_VALUE";
                    if (qn.equals("java.lang.Math") && n.equals("PI")) return "JMath.PI";
                    if (qn.equals("java.lang.Math") && n.equals("E")) return "JMath.E";
                    return clsName(owner) + "." + safeId(n);
                }
                boolean inRec = (owner.flags() & Flags.RECORD) != 0;
                return selfFor(owner) + "." + (inRec ? "_rec_" : "") + safeId(n);
            }
            if (capturedFields.containsKey(vs) && !localNames.containsKey(vs)) return curSelf + "." + capturedFields.get(vs);
            return localNames.getOrDefault(vs, safeId(n));
        }
        return safeId(n);
    }

    String emitFieldAccess(JCFieldAccess fa) {
        String n = fa.name.toString();
        if (n.equals("class") && fa.selected.type != null && fa.selected.type.tsym instanceof ClassSymbol cs) {
            if (userClasses.contains(cs)) {
                asksForClassNames = true;
                return "_JClass(" + clsName(cs) + ")";
            }
            return "_jclass(" + json(cs.flatname.toString()) + ")";
        }
        if (fa.selected.type != null && fa.selected.type.getTag() == TypeTag.ARRAY && n.equals("length")) {
            return "len(" + emitExpr(fa.selected) + ")";
        }
        if (fa.sym instanceof VarSymbol vs && (vs.flags() & Flags.STATIC) != 0) {
            String owner = vs.enclClass().flatname.toString();
            String mapped = mapStaticField(owner, n);
            if (mapped != null) return mapped;
            if (userClasses.contains(vs.enclClass())) {
                return clsName(vs.enclClass()) + "." + safeId(n);
            }
            String adapted = matchAdapter(List.of(owner + "#" + n, owner + "." + n), List.of());
            if (adapted != null) return adapted;
            traps.put(owner + "#" + n, "unmapped static field");
            return "_trap(" + json(owner + "#" + n) + ")";
        }
        return emitExpr(fa.selected) + "." + safeId(n);
    }

    String mapStaticField(String owner, String n) {
        return switch (owner + "#" + n) {
            case "java.lang.System#out" -> "JSystem.out";
            case "java.lang.System#err" -> "JSystem.err";
            case "java.lang.Math#PI" -> "JMath.PI";
            case "java.lang.Math#E" -> "JMath.E";
            case "java.lang.Integer#MAX_VALUE" -> "JInteger.MAX_VALUE";
            case "java.lang.Integer#MIN_VALUE" -> "JInteger.MIN_VALUE";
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
        String a = emitExpr(u.arg);
        return switch (u.getTag()) {
            case POS -> "(" + a + ")";
            case NEG -> narrow("-(" + a + ")", u.type);
            case COMPL -> narrow("~(" + a + ")", u.type);
            case NOT -> "(not (" + a + "))";
            case PREINC, PREDEC, POSTINC, POSTDEC -> {
                String delta = (u.getTag() == Tag.PREINC || u.getTag() == Tag.POSTINC) ? " + 1" : " - 1";
                boolean post = (u.getTag() == Tag.POSTINC || u.getTag() == Tag.POSTDEC);
                if (u.arg instanceof JCArrayAccess aa) {
                    yield "_jupd_idx(" + emitExpr(aa.indexed) + ", " + emitExpr(aa.index) + ", lambda _o: " + narrow("_o" + delta, u.arg.type) + ", " + (post ? "True" : "False") + ")";
                }
                if (u.arg instanceof JCFieldAccess fa) {
                    String obj = (fa.sym instanceof VarSymbol vs && (vs.flags() & Flags.STATIC) != 0) ? clsName(vs.enclClass()) : emitExpr(fa.selected);
                    yield "_jupd_attr(" + obj + ", " + json(safeId(fa.name.toString())) + ", lambda _o: " + narrow("_o" + delta, u.arg.type) + ", " + (post ? "True" : "False") + ")";
                }
                if (u.arg instanceof JCIdent id && id.sym instanceof VarSymbol vs && vs.owner instanceof ClassSymbol owner) {
                    String target = (vs.flags() & Flags.STATIC) != 0 ? clsName(owner) : curSelf;
                    String field = ((vs.flags() & Flags.STATIC) == 0 && (owner.flags() & Flags.RECORD) != 0 ? "_rec_" : "") + safeId(vs.name.toString());
                    yield "_jupd_attr(" + target + ", " + json(field) + ", lambda _o: " + narrow("_o" + delta, u.arg.type) + ", " + (post ? "True" : "False") + ")";
                }
                String lv = emitLValue(u.arg);
                yield post
                    ? "[_o := " + lv + ", " + lv + " := " + narrow("_o" + delta, u.arg.type) + "][0]"
                    : "(" + lv + " := " + narrow(lv + delta, u.arg.type) + ")";
            }
            default -> throw new Unsupported(u, "unsupported unary: " + u.getTag());
        };
    }

    String emitBinary(JCBinary b) {
        String l = emitExpr(b.lhs), r = emitExpr(b.rhs);
        Tag tag = b.getTag();
        if (tag == Tag.PLUS && isString(b.type)) {
            String ls = isCharLike(b.lhs.type) ? "_chr(" + l + ")" : "_jstr(" + l + ")";
            String rs = isCharLike(b.rhs.type) ? "_chr(" + r + ")" : "_jstr(" + r + ")";
            return "(" + ls + " + " + rs + ")";
        }
        if (tag == Tag.DIV) {
            if (isIntegral(b.type)) return (isLong(b.type) ? "_ldiv" : "_idiv") + "(" + l + ", " + r + ")";
            return narrow("_jdiv_f(" + l + ", " + r + ")", b.type);
        }
        if (tag == Tag.MOD) {
            if (isIntegral(b.type)) return (isLong(b.type) ? "_lrem" : "_irem") + "(" + l + ", " + r + ")";
            return narrow("_jrem_f(" + l + ", " + r + ")", b.type);
        }
        if (tag == Tag.SL) return (isLong(b.type) ? "_lshl" : "_ishl") + "(" + l + ", " + r + ")";
        if (tag == Tag.SR) return (isLong(b.type) ? "_lshr" : "_ishr") + "(" + l + ", " + r + ")";
        if (tag == Tag.USR) return (isLong(b.type) ? "_lushr" : "_iushr") + "(" + l + ", " + r + ")";
        if (tag == Tag.EQ || tag == Tag.NE) {
            boolean refCmp = !b.lhs.type.isPrimitive() && !b.rhs.type.isPrimitive() && !isString(b.lhs.type) && !isString(b.rhs.type);
            if (refCmp) return "(" + l + (tag == Tag.EQ ? " is " : " is not ") + r + ")";
            return "(" + l + (tag == Tag.EQ ? " == " : " != ") + r + ")";
        }
        String op = switch (tag) {
            case PLUS -> "+"; case MINUS -> "-"; case MUL -> "*";
            case LT -> "<"; case LE -> "<="; case GT -> ">"; case GE -> ">=";
            case BITAND -> "&"; case BITOR -> "|"; case BITXOR -> "^";
            case AND -> "and"; case OR -> "or";
            default -> throw new Unsupported(b, "unsupported binary op: " + tag);
        };
        if (tag == Tag.AND || tag == Tag.OR) return "(" + l + " " + op + " " + r + ")";
        if (tag == Tag.LT || tag == Tag.LE || tag == Tag.GT || tag == Tag.GE) return "(" + l + " " + op + " " + r + ")";
        if ((tag == Tag.BITAND || tag == Tag.BITOR || tag == Tag.BITXOR) && b.type.getTag() == TypeTag.BOOLEAN) {
            return "(bool(" + l + ") " + op + " bool(" + r + "))";
        }
        return narrow("(" + l + " " + op + " " + r + ")", b.type);
    }

    // ---- calls & JDK mappings -------------------------------------------------------------

    String emitArgs(List<JCExpression> args, MethodSymbol m) {
        StringJoiner j = new StringJoiner(", ", "(", ")");
        List<VarSymbol> ps = m == null ? List.of() : m.getParameters();
        for (int i = 0; i < args.size(); i++) {
            Type pt = i < ps.size() ? ps.get(i).type : null;
            j.add(pt != null && (m.flags() & Flags.VARARGS) != 0 && i >= ps.size() - 1 ? emitExpr(args.get(i)) : coerceExpr(args.get(i), pt));
        }
        return j.toString();
    }

    String emitCtorCallArgs(List<JCExpression> args, MethodSymbol m) {
        return emitArgs(args, m);
    }

    String emitCall(JCMethodInvocation inv) {
        Symbol sym = TreeInfo.symbol(inv.meth);
        if (!(sym instanceof MethodSymbol ms)) {
            throw new Unsupported(inv, "unresolved call: " + inv.meth);
        }
        ClassSymbol owner = ms.enclClass();
        String ownerName = owner == null ? "" : owner.flatname.toString();
        String mn = ms.name.toString();
        List<JCExpression> args = inv.args;

        // Receiver expression (null for unqualified static calls)
        JCExpression recv = inv.meth instanceof JCFieldAccess fa ? fa.selected : null;
        if (recv != null && recv.toString().equals("super") && !userClasses.contains(owner)) {
            // super call on mapped runtime class
        }

        // User-defined class calls
        if (owner != null && userClasses.contains(owner)) {
            String targetName = methodName(ms);
            String a = emitArgs(args, ms);
            if ((ms.flags() & Flags.STATIC) != 0) {
                return clsName(owner) + "." + targetName + a;
            }
            if (recv == null) {
                return selfFor(owner) + "." + targetName + a;
            }
            if (recv instanceof JCIdent id && id.name.toString().equals("super")) {
                return "super()." + targetName + a;
            }
            return emitExpr(recv) + "." + targetName + a;
        }

        // Mapped JDK calls
        String mapped = mapJdkCall(ownerName, mn, ms, recv, args);
        if (mapped != null) return mapped;

        List<String> ea = new ArrayList<>();
        for (JCExpression a : args) ea.add(emitExpr(a));
        String trapKey = ownerName + "#" + mn + "(" + args.size() + ")";
        List<String> adapterKeys = new ArrayList<>(List.of(
            trapKey,
            ownerName + "#" + mn,
            ownerName + "." + mn,
            mn
        ));
        if (!ms.isStatic() && recv != null) {
            String r = emitExpr(recv);
            List<String> recvArgs = new ArrayList<>(ea.size() + 1);
            recvArgs.add(r);
            recvArgs.addAll(ea);
            String adaptedWithRecv = matchAdapter(List.of(trapKey, ownerName + "#" + mn, ownerName + "." + mn), recvArgs);
            if (adaptedWithRecv != null) return adaptedWithRecv;
        }
        String adapted = matchAdapter(adapterKeys, ea);
        if (adapted != null) return adapted;

        traps.put(trapKey, "unmapped JDK method");
        return "_trap(" + json(trapKey) + ")";
    }

    String mapJdkCall(String owner, String mn, MethodSymbol ms, JCExpression recv, List<JCExpression> args) {
        List<String> ea = new ArrayList<>();
        for (JCExpression a : args) ea.add(emitExpr(a));
        String r = recv == null ? null : emitExpr(recv);

        // PrintStream (System.out / System.err)
        if (owner.equals("java.io.PrintStream") && (mn.equals("println") || mn.equals("print") || mn.equals("printf"))) {
            if (mn.equals("println") && args.size() == 1 && isCharLike(args.get(0).type)) {
                return r + ".println(_chr(" + ea.get(0) + "))";
            }
            if (mn.equals("print") && args.size() == 1 && isCharLike(args.get(0).type)) {
                return r + ".print(_chr(" + ea.get(0) + "))";
            }
            return r + "." + mn + "(" + String.join(", ", ea) + ")";
        }
        // System
        if (owner.equals("java.lang.System")) {
            if (mn.equals("arraycopy") || mn.equals("identityHashCode") || mn.equals("currentTimeMillis") || mn.equals("nanoTime") || mn.equals("exit")) {
                return "JSystem." + mn + "(" + String.join(", ", ea) + ")";
            }
            return null;
        }
        // String
        if (owner.equals("java.lang.String")) {
            return switch (mn) {
                case "length" -> "_jstr_len(" + r + ")";
                case "charAt" -> "_jstr_char_at(" + r + ", " + ea.get(0) + ")";
                case "substring" -> "_jstr_substring(" + r + ", " + String.join(", ", ea) + ")";
                case "indexOf" -> "_jstr_index_of(" + r + ", " + String.join(", ", ea) + ")";
                case "lastIndexOf" -> "_jstr_last_index_of(" + r + ", " + String.join(", ", ea) + ")";
                case "contains" -> "(str(" + ea.get(0) + ") in " + r + ")";
                case "startsWith" -> (ea.size() == 1 ? r + ".startswith(" + ea.get(0) + ")" : r + ".startswith(" + ea.get(0) + ", " + ea.get(1) + ")");
                case "endsWith" -> r + ".endswith(" + ea.get(0) + ")";
                case "equals" -> "(" + r + " == " + ea.get(0) + ")";
                case "equalsIgnoreCase" -> "(" + r + ".lower() == str(" + ea.get(0) + ").lower())";
                case "compareTo" -> "_jstr_cmp(" + r + ", " + ea.get(0) + ")";
                case "compareToIgnoreCase" -> "_jstr_cmp_ic(" + r + ", " + ea.get(0) + ")";
                case "trim" -> "_jstr_trim(" + r + ")";
                case "strip" -> "_jstr_strip(" + r + ")";
                case "stripLeading" -> "_jstr_strip_leading(" + r + ")";
                case "stripTrailing" -> "_jstr_strip_trailing(" + r + ")";
                case "codePointCount" -> "_jstr_code_point_count(" + r + ", " + ea.get(0) + ", " + ea.get(1) + ")";
                case "regionMatches" -> "_jstr_region_matches(" + r + ", " + String.join(", ", ea) + ")";
                case "toUpperCase" -> r + ".upper()";
                case "toLowerCase" -> r + ".lower()";
                case "replace" -> "_jstr_replace(" + r + ", " + ea.get(0) + ", " + ea.get(1) + ")";
                case "replaceAll" -> "JPattern.compile(" + ea.get(0) + ").matcher(" + r + ").replaceAll(" + ea.get(1) + ")";
                case "replaceFirst" -> "JPattern.compile(" + ea.get(0) + ").matcher(" + r + ").replaceFirst(" + ea.get(1) + ")";
                case "split" -> "_jstr_split(" + r + ", " + String.join(", ", ea) + ")";
                case "toCharArray" -> "JArray([ord(_c) for _c in " + r + "], 'char')";
                case "getBytes" -> "_jstr_get_bytes(" + r + (ea.isEmpty() ? "" : ", " + ea.get(0)) + ")";
                case "isEmpty" -> "(len(" + r + ") == 0)";
                case "isBlank" -> "_jstr_is_blank(" + r + ")";
                case "repeat" -> "(" + r + " * _i32(" + ea.get(0) + "))";
                case "valueOf" -> (args.size() == 1 && isCharLike(args.get(0).type) ? "_chr(" + ea.get(0) + ")" : (args.size() == 1 && args.get(0).type.getTag() == TypeTag.ARRAY ? "_jstr_from_chars(" + ea.get(0) + ")" : "_jstr(" + ea.get(0) + ")"));
                case "format" -> "_jstr_format(" + String.join(", ", ea) + ")";
                case "join" -> ea.get(0) + ".join(_jstr(_x) for _x in " + (ea.size() == 2 ? ea.get(1) : "[" + String.join(", ", ea.subList(1, ea.size())) + "]") + ")";
                default -> null;
            };
        }
        // StringBuilder / StringBuffer (and javac-attributed superclass AbstractStringBuilder)
        if (owner.equals("java.lang.StringBuilder") || owner.equals("java.lang.StringBuffer")
                || owner.equals("java.lang.AbstractStringBuilder")) {
            if (mn.equals("append") && args.size() == 1 && isCharLike(args.get(0).type)) {
                return r + ".append(_chr(" + ea.get(0) + "))";
            }
            if (Set.of("append", "appendCodePoint", "insert", "deleteCharAt", "delete", "replace", "reverse",
                    "setLength", "setCharAt", "charAt", "length", "substring", "indexOf", "toString").contains(mn)) {
                return r + "." + mn + "(" + String.join(", ", ea) + ")";
            }
            return null;
        }
        // Math
        if (owner.equals("java.lang.Math")) {
            if (mn.equals("abs")) {
                if (isInt(args.get(0).type)) return "JMath.abs_i(" + ea.get(0) + ")";
                if (isLong(args.get(0).type)) return "JMath.abs_l(" + ea.get(0) + ")";
                return "JMath.abs(" + ea.get(0) + ")";
            }
            if (mn.equals("round")) {
                return isFloat(args.get(0).type) ? "JMath.round_f(" + ea.get(0) + ")" : "JMath.round(" + ea.get(0) + ")";
            }
            if (mn.equals("addExact") && isInt(args.get(0).type)) return "JMath.addExact_i(" + String.join(", ", ea) + ")";
            if (mn.equals("subtractExact") && isInt(args.get(0).type)) return "JMath.subtractExact_i(" + String.join(", ", ea) + ")";
            if (mn.equals("multiplyExact") && isInt(args.get(0).type)) return "JMath.multiplyExact_i(" + String.join(", ", ea) + ")";
            if (Set.of("min", "max", "floor", "ceil", "rint", "sqrt", "pow", "sin", "cos", "tan", "exp", "log", "log10", "floorDiv", "floorMod").contains(mn)) {
                return "JMath." + mn + "(" + String.join(", ", ea) + ")";
            }
            return null;
        }
        // Character
        if (owner.equals("java.lang.Character")) {
            if (Set.of("isDigit", "isLetter", "isLetterOrDigit", "isWhitespace", "isUpperCase", "isLowerCase",
                    "toUpperCase", "toLowerCase", "digit", "forDigit").contains(mn)) {
                return "JCharacter." + mn + "(" + String.join(", ", ea) + ")";
            }
            return null;
        }
        // CharSequence / Comparable / Class
        if (owner.equals("java.lang.CharSequence")) {
            if (mn.equals("length")) return "_jcs_len(" + r + ")";
            if (mn.equals("charAt")) return "_jcs_char_at(" + r + ", " + ea.get(0) + ")";
            return null;
        }
        if (owner.equals("java.lang.Comparable") && mn.equals("compareTo") && args.size() == 1 && r != null) {
            return "_jcmp(" + r + ", " + ea.get(0) + ")";
        }
        if (owner.equals("java.lang.Class") && (mn.equals("getSimpleName") || mn.equals("getName") || mn.equals("getClassLoader")) && args.isEmpty() && r != null) {
            return r + "." + mn + "()";
        }
        if (owner.equals("java.lang.ClassLoader") && mn.equals("getResourceAsStream") && args.size() == 1 && r != null) {
            return r + ".getResourceAsStream(" + ea.get(0) + ")";
        }
        // Integer / Long / Double / Float / Short / Byte / Boolean
        if (owner.equals("java.lang.Integer")) {
            return switch (mn) {
                case "valueOf", "intValue" -> (r != null ? r : "_i32(" + ea.get(0) + ")");
                case "parseInt", "toString", "toUnsignedString", "toHexString", "toBinaryString", "bitCount",
                     "numberOfLeadingZeros", "numberOfTrailingZeros", "highestOneBit",
                     "rotateLeft", "rotateRight", "reverseBytes", "compare", "compareUnsigned" -> "JInteger." + mn + "(" + String.join(", ", ea) + ")";
                default -> null;
            };
        }
        if (owner.equals("java.lang.Long")) {
            return switch (mn) {
                case "valueOf", "longValue" -> (r != null ? r : "_i64(" + ea.get(0) + ")");
                case "parseLong", "toString", "toHexString", "toBinaryString", "bitCount",
                     "numberOfLeadingZeros", "reverseBytes", "rotateLeft", "rotateRight", "compare" -> "JLong." + mn + "(" + String.join(", ", ea) + ")";
                default -> null;
            };
        }
        if (owner.equals("java.lang.Double")) {
            return switch (mn) {
                case "valueOf", "doubleValue" -> (r != null ? r : "float(" + ea.get(0) + ")");
                case "parseDouble", "isNaN", "isInfinite", "compare", "toString" -> "JDouble." + mn + "(" + String.join(", ", ea) + ")";
                default -> null;
            };
        }
        if (owner.equals("java.lang.Float")) {
            if (mn.equals("valueOf")) return "_f32(" + ea.get(0) + ")";
            if (mn.equals("floatValue")) return r;
            if (mn.equals("parseFloat")) return "_f32(float(" + ea.get(0) + "))";
        }
        if (owner.equals("java.lang.Byte")) {
            if (mn.equals("valueOf")) return "_i8(" + ea.get(0) + ")";
            if (mn.equals("byteValue")) return r;
            if (mn.equals("toUnsignedInt")) return "(" + ea.get(0) + " & 0xFF)";
        }
        if (owner.equals("java.lang.Short")) {
            if (mn.equals("valueOf")) return "_i16(" + ea.get(0) + ")";
            if (mn.equals("shortValue")) return r;
        }
        if (owner.equals("java.lang.Boolean")) {
            if (mn.equals("valueOf")) return (args.size() == 1 && isString(args.get(0).type) ? "(" + ea.get(0) + ".lower() == 'true')" : "bool(" + ea.get(0) + ")");
            if (mn.equals("booleanValue")) return r;
            if (mn.equals("parseBoolean")) return "(" + ea.get(0) + ".lower() == 'true')";
            if (mn.equals("toString")) return "('true' if " + ea.get(0) + " else 'false')";
        }
        // Arrays / Collections / Objects
        if (owner.equals("java.util.Arrays") && Set.of("sort", "fill", "copyOf", "copyOfRange", "equals", "toString", "asList", "binarySearch").contains(mn)) {
            return "JArrays." + mn + "(" + String.join(", ", ea) + ")";
        }
        if (owner.equals("java.util.Collections") && Set.of("sort", "reverse", "min", "max", "emptyList", "emptyMap", "emptySet", "singletonList", "unmodifiableList", "swap").contains(mn)) {
            return "JCollections." + mn + "(" + String.join(", ", ea) + ")";
        }
        if (owner.equals("java.util.Objects") && Set.of("equals", "hashCode", "hash", "requireNonNull", "toString", "isNull", "nonNull").contains(mn)) {
            return "JObjects." + mn + "(" + String.join(", ", ea) + ")";
        }
        // The one abstract method of a library functional interface: the object may be a plain function.
        if (r != null && (ms.flags() & Flags.ABSTRACT) != 0 && (owner.startsWith("java.util.function.")
                || Set.of("java.lang.Runnable", "java.util.concurrent.Callable", "java.util.Comparator").contains(owner))) {
            ea.add(0, r);
            ea.add(1, json(mn));
            return "_invoke(" + String.join(", ", ea) + ")";
        }
        // Comparator
        if (owner.equals("java.util.Comparator")) {
            if (Set.of("comparingInt", "comparingLong", "comparing", "naturalOrder", "reverseOrder").contains(mn)) {
                return "JComparator." + mn + "(" + String.join(", ", ea) + ")";
            }
            if (Set.of("thenComparingInt", "thenComparingLong", "thenComparing", "reversed", "compare").contains(mn)) {
                return r + "." + mn + "(" + String.join(", ", ea) + ")";
            }
        }
        // List / ArrayList / LinkedList / ArrayDeque / Stack / Queue / Deque / Collection
        if (Set.of("java.util.List", "java.util.ArrayList", "java.util.LinkedList", "java.util.ArrayDeque",
                "java.util.Stack", "java.util.Queue", "java.util.Deque", "java.util.Collection").contains(owner)) {
            if (mn.equals("of") && owner.equals("java.util.List")) return "JList([" + String.join(", ", ea) + "])";
            if (mn.equals("add") && args.size() == 1) return r + ".add_val(" + ea.get(0) + ")";
            if (mn.equals("add") && args.size() == 2) return r + ".add_at(" + ea.get(0) + ", " + ea.get(1) + ")";
            if (mn.equals("remove") && args.size() == 1) {
                return isInt(args.get(0).type) ? r + ".remove_at(" + ea.get(0) + ")" : r + ".remove_val(" + ea.get(0) + ")";
            }
            if (Set.of("addAll", "get", "set", "size", "isEmpty", "contains", "indexOf", "lastIndexOf",
                    "toArray", "sort", "subList", "toString", "equals", "push", "pop", "peek",
                    "offer", "poll", "removeFirst", "removeLast", "addFirst", "addLast",
                    "peekFirst", "peekLast", "clear").contains(mn)) {
                return r + "." + mn + "(" + String.join(", ", ea) + ")";
            }
        }
        // Map / HashMap / LinkedHashMap / TreeMap
        if (Set.of("java.util.Map", "java.util.HashMap", "java.util.LinkedHashMap", "java.util.TreeMap").contains(owner)) {
            if (mn.equals("of") && owner.equals("java.util.Map")) {
                StringJoiner j = new StringJoiner(", ", "JMap({", "})");
                for (int i = 0; i + 1 < ea.size(); i += 2) j.add(ea.get(i) + ": " + ea.get(i + 1));
                return j.toString();
            }
            if (Set.of("put", "putIfAbsent", "putAll", "get", "getOrDefault", "containsKey", "containsValue",
                    "remove", "clear", "size", "isEmpty", "keySet", "values", "entrySet",
                    "computeIfAbsent", "merge", "toString").contains(mn)) {
                return r + "." + mn + "(" + String.join(", ", ea) + ")";
            }
        }
        if ((owner.equals("java.util.Map.Entry") || owner.equals("java.util.Map$Entry"))
                && Set.of("getKey", "getValue", "setValue", "toString").contains(mn)) {
            return r + "." + mn + "(" + String.join(", ", ea) + ")";
        }
        // Set / HashSet / LinkedHashSet / TreeSet
        if (Set.of("java.util.Set", "java.util.HashSet", "java.util.LinkedHashSet", "java.util.TreeSet").contains(owner)) {
            if (mn.equals("of") && owner.equals("java.util.Set")) return "JSet([" + String.join(", ", ea) + "])";
            if (Set.of("add", "contains", "remove", "clear", "size", "isEmpty", "toString").contains(mn)) {
                return r + "." + mn + "(" + String.join(", ", ea) + ")";
            }
        }
        // Optional
        if (owner.equals("java.util.Optional")) {
            if (ms.isStatic() && Set.of("of", "ofNullable", "empty").contains(mn)) return "JOptional." + mn + "(" + String.join(", ", ea) + ")";
            if (Set.of("isPresent", "isEmpty", "get", "orElse", "orElseGet", "map").contains(mn)) return r + "." + mn + "(" + String.join(", ", ea) + ")";
        }
        // Pattern / Matcher
        if (owner.equals("java.util.regex.Pattern") && Set.of("compile", "matcher", "split").contains(mn)) {
            return (ms.isStatic() ? "JPattern." : r + ".") + mn + "(" + String.join(", ", ea) + ")";
        }
        if (owner.equals("java.util.regex.Matcher") && Set.of("matches", "find", "group", "start", "end", "replaceAll", "replaceFirst").contains(mn)) {
            return r + "." + mn + "(" + String.join(", ", ea) + ")";
        }
        // ByteArrayOutputStream / InputStream / FilterInputStream / OutputStream / FilterOutputStream
        if (owner.equals("java.io.ByteArrayOutputStream") && Set.of("write", "toByteArray", "toString", "size", "reset", "flush", "close").contains(mn)) {
            return r + "." + mn + "(" + String.join(", ", ea) + ")";
        }
        if (owner.equals("java.io.ByteArrayInputStream") && Set.of("read", "available", "skip", "mark", "reset", "markSupported", "close").contains(mn)) {
            return r + "." + mn + "(" + String.join(", ", ea) + ")";
        }
        if ((owner.equals("java.io.InputStream") || owner.equals("java.io.FilterInputStream"))
                && Set.of("read", "readAllBytes", "readNBytes", "available", "skip", "mark", "reset", "markSupported", "close").contains(mn) && r != null) {
            return r + "." + mn + "(" + String.join(", ", ea) + ")";
        }
        if ((owner.equals("java.io.OutputStream") || owner.equals("java.io.FilterOutputStream"))
                && Set.of("write", "flush", "close").contains(mn) && r != null) {
            return r + "." + mn + "(" + String.join(", ", ea) + ")";
        }
        if (owner.equals("java.io.Closeable") && mn.equals("close") && args.isEmpty() && r != null) {
            return r + ".close()";
        }
        if (owner.equals("java.io.Flushable") && mn.equals("flush") && args.isEmpty() && r != null) {
            return r + ".flush()";
        }
        // BigInteger
        if (owner.equals("java.math.BigInteger")) {
            if (mn.equals("valueOf")) return "JBigInteger.valueOf(" + ea.get(0) + ")";
            if (Set.of("add", "subtract", "multiply", "divide", "remainder", "mod", "pow", "negate", "abs",
                    "bitLength", "toByteArray", "intValue", "longValue", "compareTo", "equals", "toString").contains(mn)) {
                return r + "." + mn + "(" + String.join(", ", ea) + ")";
            }
        }
        // Streams & Collectors
        if (mn.equals("stream") && r != null && Set.of("java.util.List", "java.util.ArrayList", "java.util.LinkedList", "java.util.Set", "java.util.HashSet", "java.util.LinkedHashSet", "java.util.TreeSet", "java.util.Collection").contains(owner)) {
            return r + ".stream()";
        }
        if (owner.equals("java.util.Arrays") && mn.equals("stream")) {
            return "JStream.of(" + ea.get(0) + ")";
        }
        if (owner.equals("java.util.stream.Stream") || owner.equals("java.util.stream.IntStream")) {
            if (ms.isStatic() && mn.equals("of")) return "JStream.of(" + String.join(", ", ea) + ")";
            if (ms.isStatic() && Set.of("range", "rangeClosed").contains(mn)) return "JIntStream." + mn + "(" + String.join(", ", ea) + ")";
            if (Set.of("filter", "map", "mapToInt", "flatMap", "distinct", "sorted", "limit", "skip",
                    "forEach", "count", "anyMatch", "allMatch", "noneMatch", "findFirst",
                    "reduce", "toList", "collect", "sum", "min", "max", "boxed").contains(mn)) {
                return r + "." + mn + "(" + String.join(", ", ea) + ")";
            }
        }
        if (owner.equals("java.util.stream.Collectors") && Set.of("toList", "toSet", "joining", "counting", "summingInt", "groupingBy").contains(mn)) {
            return "JCollectors." + mn + "(" + String.join(", ", ea) + ")";
        }
        // ByteBuffer / Buffer / Charset
        if (owner.equals("java.nio.ByteBuffer") || owner.equals("java.nio.Buffer")) {
            if (owner.equals("java.nio.ByteBuffer") && ms.isStatic() && Set.of("allocate", "wrap").contains(mn)) return "JByteBuffer." + mn + "(" + String.join(", ", ea) + ")";
            if (mn.equals("put")) {
                return (args.get(0).type.getTag() == TypeTag.ARRAY ? r + ".put_bytes(" : r + ".put_byte(") + String.join(", ", ea) + ")";
            }
            if (mn.equals("get")) return r + ".get_byte(" + String.join(", ", ea) + ")";
            if (Set.of("order", "position", "limit", "remaining", "hasRemaining", "flip", "rewind", "clear",
                    "array", "hasArray", "putShort", "getShort", "putInt", "getInt", "putLong", "getLong",
                    "putFloat", "getFloat", "putDouble", "getDouble").contains(mn)) {
                return r + "." + mn + "(" + String.join(", ", ea) + ")";
            }
        }
        if (owner.equals("java.nio.charset.Charset")) {
            if (ms.isStatic() && Set.of("defaultCharset", "forName").contains(mn)) {
                return "JCharset." + mn + "(" + String.join(", ", ea) + ")";
            }
            if (mn.equals("name") && args.isEmpty() && r != null) {
                return "_jstr(" + r + ")";
            }
        }
        // MessageDigest, Base64, CRC32, Adler32
        if (owner.equals("java.security.MessageDigest")) {
            if (ms.isStatic() && mn.equals("getInstance")) return "JMessageDigest.getInstance(" + ea.get(0) + ")";
            if (Set.of("update", "digest", "reset").contains(mn)) return r + "." + mn + "(" + String.join(", ", ea) + ")";
        }
        if (owner.equals("java.util.Base64") && Set.of("getEncoder", "getUrlEncoder", "getDecoder", "getUrlDecoder").contains(mn)) {
            return "JBase64." + mn + "()";
        }
        if ((owner.equals("java.util.Base64.Encoder") || owner.equals("java.util.Base64$Encoder")) && Set.of("withoutPadding", "encode", "encodeToString").contains(mn)) {
            return r + "." + mn + "(" + String.join(", ", ea) + ")";
        }
        if ((owner.equals("java.util.Base64.Decoder") || owner.equals("java.util.Base64$Decoder")) && mn.equals("decode")) {
            return r + ".decode(" + ea.get(0) + ")";
        }
        if ((owner.equals("java.util.zip.CRC32") || owner.equals("java.util.zip.Adler32") || owner.equals("java.util.zip.Checksum")) && Set.of("update", "getValue", "reset").contains(mn)) {
            return r + "." + mn + "(" + String.join(", ", ea) + ")";
        }
        // java.time
        if (owner.equals("java.time.LocalDate")) {
            if (ms.isStatic() && Set.of("of", "parse").contains(mn)) return "JLocalDate." + mn + "(" + String.join(", ", ea) + ")";
            if (Set.of("plusDays", "minusDays", "getYear", "getMonthValue", "getDayOfMonth", "isBefore", "isAfter", "toString").contains(mn)) {
                return r + "." + mn + "(" + String.join(", ", ea) + ")";
            }
        }
        if (owner.equals("java.time.Instant")) {
            if (ms.isStatic() && Set.of("ofEpochMilli", "ofEpochSecond").contains(mn)) return "JInstant." + mn + "(" + String.join(", ", ea) + ")";
            if (Set.of("toEpochMilli", "getEpochSecond", "plusSeconds", "plusMillis", "toString").contains(mn)) {
                return r + "." + mn + "(" + String.join(", ", ea) + ")";
            }
        }
        if (owner.equals("java.time.Duration")) {
            if (ms.isStatic() && Set.of("ofSeconds", "ofMillis", "ofMinutes", "ofHours", "between").contains(mn)) return "JDuration." + mn + "(" + String.join(", ", ea) + ")";
            if (Set.of("toMillis", "getSeconds", "plus", "minus").contains(mn)) return r + "." + mn + "(" + String.join(", ", ea) + ")";
        }
        // BigDecimal
        if (owner.equals("java.math.BigDecimal")) {
            if (ms.isStatic() && mn.equals("valueOf")) return "JBigDecimal.valueOf(" + ea.get(0) + ")";
            if (Set.of("add", "subtract", "multiply", "divide", "setScale", "compareTo", "toPlainString", "doubleValue", "intValue", "toString").contains(mn)) {
                return r + "." + mn + "(" + String.join(", ", ea) + ")";
            }
        }
        // DataOutputStream / DataInputStream
        if (owner.equals("java.io.DataOutputStream") && Set.of("writeByte", "writeShort", "writeInt", "writeLong", "writeFloat", "writeDouble", "writeUTF", "flush", "close").contains(mn)) {
            return r + "." + mn + "(" + String.join(", ", ea) + ")";
        }
        if (owner.equals("java.io.DataInputStream") && Set.of("readByte", "readUnsignedByte", "readShort", "readUnsignedShort", "readInt", "readLong", "readFloat", "readDouble", "readUTF", "close").contains(mn)) {
            return r + "." + mn + "(" + String.join(", ", ea) + ")";
        }
        // Enum / Object / Throwable common methods
        if (mn.equals("name") && r != null && recv.type != null && (recv.type.tsym.flags() & Flags.ENUM) != 0) return r + ".name()";
        if (mn.equals("ordinal") && r != null && recv.type != null && (recv.type.tsym.flags() & Flags.ENUM) != 0) return r + ".ordinal()";
        if (mn.equals("getMessage") || mn.equals("getLocalizedMessage") || mn.equals("getCause") || mn.equals("printStackTrace")) {
            return r + "." + mn + "(" + String.join(", ", ea) + ")";
        }
        if (mn.equals("toString") && args.isEmpty() && r != null) return "_jstr(" + r + ")";
        if (mn.equals("equals") && args.size() == 1 && r != null) return "_jeq(" + r + ", " + ea.get(0) + ")";
        if (mn.equals("hashCode") && args.isEmpty() && r != null) return "_jhash(" + r + ")";
        if (mn.equals("clone") && args.isEmpty() && recv != null && recv.type.getTag() == TypeTag.ARRAY) return r + ".clone()";
        if (owner.equals("java.lang.Object") && mn.equals("getClass") && r != null) {
            asksForClassNames = true;
            return r + ".getClass()";
        }
        return null;
    }

    String emitNewClass(JCNewClass nc) {
        if (nc.type == null || !(nc.type.tsym instanceof ClassSymbol cs)) {
            throw new Unsupported(nc, "unresolved constructor");
        }
        if (nc.def != null) {
            // Anonymous class: emit as deferred class and instantiate it
            int id = anonCounters.merge(curClass, 1, Integer::sum);
            String name = clsName(curClass) + "_Anon" + id;
            ClassSymbol base = (ClassSymbol) types.erasure(nc.clazz.type).tsym;
            String baseName = userClasses.contains(base) ? clsName(base) : "JObject";
            StringBuilder sb = new StringBuilder("class ").append(name).append("(").append(baseName).append("):\n");
            boolean wrote = false;
            if (!nc.args.isEmpty()) throw new Unsupported(nc, "anonymous class with constructor arguments");
            // The new object keeps the locals it uses, and the object that made it.
            Map<VarSymbol, String> fields = new HashMap<>(capturedFields);
            StringBuilder made = new StringBuilder("_anon(").append(name).append("(), ").append(curStatic ? "None" : curSelf);
            for (var c : capturedLocals(nc.def).entrySet()) {
                made.append(", _cap_").append(c.getValue()).append("=").append(c.getValue());
                fields.put(c.getKey(), "_cap_" + c.getValue());
            }
            for (var c : capturedFields.entrySet()) made.append(", ").append(c.getValue()).append("=").append(curSelf).append(".").append(c.getValue());
            made.append(")");
            Map<VarSymbol, String> prevFields = capturedFields, prevLocals = new HashMap<>(localNames);
            String prevSelf = curSelf;
            boolean prevStatic = curStatic;
            Type prevRet = curRet;
            int prevDepth = loopDepth;
            capturedFields = fields;
            loopDepth = 0;
            ClassSymbol prev = curClass;
            curClass = nc.def.sym != null ? nc.def.sym : curClass;
            anonymous.push(curClass);
            for (JCTree def : nc.def.defs) {
                if (!(def instanceof JCMethodDecl)) throw new Unsupported(def, "anonymous class member that is not a method");
                if (def instanceof JCMethodDecl m && !m.sym.isConstructor()) {
                    sb.append(emitMethod(curClass, m));
                    wrote = true;
                }
            }
            anonymous.pop();
            curClass = prev;
            capturedFields = prevFields;
            localNames.clear();
            localNames.putAll(prevLocals);
            curSelf = prevSelf;
            curStatic = prevStatic;
            curRet = prevRet;
            loopDepth = prevDepth;
            if (!wrote) sb.append("    pass\n");
            deferredClasses.add(sb.toString());
            return made.toString();
        }
        String qn = cs.flatname.toString();
        MethodSymbol ctor = nc.constructor instanceof MethodSymbol ms ? ms : null;
        String args = emitArgs(nc.args, ctor);
        if (userClasses.contains(cs)) {
            String cn = methodName(ctor);
            String factory = "_new" + (cn.equals("_ctor") ? "" : cn.substring("_ctor".length()));
            return clsName(cs) + "." + factory + args;
        }
        return switch (qn) {
            case "java.lang.String" -> {
                if (nc.args.isEmpty()) yield "''";
                if (nc.args.get(0).type.getTag() == TypeTag.ARRAY) {
                    Type elem = ((Type.ArrayType) nc.args.get(0).type).elemtype;
                    yield elem.getTag() == TypeTag.BYTE ? "_jstr_from_bytes" + args : "_jstr_from_chars" + args;
                }
                yield "str" + args;
            }
            case "java.lang.StringBuilder", "java.lang.StringBuffer" -> "JStringBuilder" + args;
            case "java.util.ArrayList", "java.util.LinkedList", "java.util.Stack" -> "JList" + args;
            case "java.util.ArrayDeque" -> "JDeque" + args;
            case "java.util.HashMap", "java.util.LinkedHashMap" -> "JMap" + args;
            case "java.util.TreeMap" -> "JMap(sorted_keys=True)";
            case "java.util.HashSet", "java.util.LinkedHashSet" -> "JSet" + args;
            case "java.util.TreeSet" -> "JSet(sorted_items=True)";
            case "java.io.ByteArrayOutputStream" -> "JByteArrayOutputStream" + args;
            case "java.io.ByteArrayInputStream" -> "JByteArrayInputStream" + args;
            case "java.io.DataOutputStream" -> "JDataOutputStream" + args;
            case "java.io.DataInputStream" -> "JDataInputStream" + args;
            case "java.math.BigInteger" -> "JBigInteger" + args;
            case "java.math.BigDecimal" -> "JBigDecimal" + args;
            case "java.util.zip.CRC32" -> "JCRC32" + args;
            case "java.util.zip.Adler32" -> "JAdler32" + args;
            default -> {
                if (STD_EXCEPTIONS.contains(qn)) yield clsName(cs) + args;
                List<String> ctorArgs = new ArrayList<>();
                for (JCExpression a : nc.args) ctorArgs.add(emitExpr(a));
                String adapted = matchAdapter(List.of(qn + "#<init>(" + nc.args.size() + ")", qn + "#<init>", qn + ".<init>"), ctorArgs);
                if (adapted != null) yield adapted;
                traps.put(qn + "#<init>", "unmapped JDK constructor");
                yield "_trap(" + json(qn + "#<init>") + ")";
            }
        };
    }

    String emitNewArray(JCNewArray na) {
        Type elem = na.type instanceof Type.ArrayType at ? at.elemtype : null;
        String ek = elem == null ? "ref" : (elem.isPrimitive() ? elem.toString() : "ref");
        if (na.elems != null) {
            StringJoiner j = new StringJoiner(", ", "JArray([", "], " + json(ek) + ")");
            for (JCExpression el : na.elems) j.add(coerceExpr(el, elem));
            return j.toString();
        }
        StringJoiner dims = new StringJoiner(", ", "[", "]");
        for (JCExpression d : na.dims) dims.add(emitExpr(d));
        return "_new_array(" + dims + ", " + defaultVal(elem) + ", " + json(ek) + ")";
    }

    String emitLambda(JCLambda lam) {
        StringJoiner ps = new StringJoiner(", ");
        for (JCVariableDecl p : lam.params) ps.add(allocLocal(p.sym));
        if (lam.body instanceof JCExpression expr) {
            // Java copies a captured variable into the lambda; Python would read its latest value.
            Collection<String> captured = loopDepth > 0 ? new TreeSet<>(capturedLocals(lam).values()) : Set.of();
            if (!captured.isEmpty()) ps.add("*");
            for (String c : captured) ps.add(c + "=" + c);
            return asInterface(lam.type, "(lambda " + ps + ": " + emitExpr(expr) + ")");
        }
        // Statement block lambda -> emit helper def in deferredClasses? Use a closure via local exec helper or fail-closed.
        throw new Unsupported(lam, "block lambda not yet lowered in java-python");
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
        String name = userClasses.contains(m.enclClass()) ? methodName(m) : m.name.toString();
        return "_sam(" + clsName(iface) + ", " + json(name) + ", " + fn + ")";
    }

    String emitMemberRef(JCMemberReference mr) {
        return asInterface(mr.type, emitMemberFunction(mr));
    }

    String emitMemberFunction(JCMemberReference mr) {
        if (!(mr.sym instanceof MethodSymbol ms)) {
            throw new Unsupported(mr, "unresolved member reference");
        }
        ClassSymbol owner = ms.enclClass();
        if (owner != null && userClasses.contains(owner)) {
            if (ms.isConstructor()) return clsName(owner) + "._new";
            if ((ms.flags() & Flags.STATIC) != 0) return clsName(owner) + "." + methodName(ms);
            if (mr.expr != null && mr.expr.type != null && !(mr.expr instanceof JCIdent id && id.sym instanceof ClassSymbol)) {
                return emitExpr(mr.expr) + "." + methodName(ms);
            }
            return "(lambda _o, *_a: _o." + methodName(ms) + "(*_a))";
        }
        if (owner != null && owner.flatname.toString().equals("java.lang.System") && mr.expr.toString().equals("System.out")) {
            return "JSystem.out." + ms.name.toString();
        }
        if (owner != null && owner.flatname.toString().equals("java.lang.String")) {
            return "(lambda _s, *_a: _jstr_" + ms.name.toString() + "(_s, *_a))";
        }
        if (owner != null && owner.flatname.toString().equals("java.lang.Integer") && ms.name.toString().equals("compare")) {
            return "JInteger.compare";
        }
        String key = (owner == null ? "" : owner.flatname.toString()) + "::" + ms.name.toString();
        traps.put(key, "unmapped member reference");
        return "(lambda *_a: _trap(" + json(key) + "))";
    }

    String emitSwitchExpr(JCSwitchExpression se) {
        String sel = "_sxe_" + (++tmpCounter);
        String expr = "None";
        for (int i = se.cases.size() - 1; i >= 0; i--) {
            JCCase c = se.cases.get(i);
            String val = "None";
            if (c.body instanceof JCExpression be) {
                val = emitExpr(be);
            } else if (c.stats.size() == 1 && c.stats.get(0) instanceof JCYield y) {
                val = emitExpr(y.value);
            } else if (c.stats.size() == 1 && c.stats.get(0) instanceof JCExpressionStatement es) {
                val = emitExpr(es.expr);
            } else {
                throw new Unsupported(c, "complex switch expression arm");
            }
            if (c.labels.isEmpty() || c.labels.get(0) instanceof JCDefaultCaseLabel) {
                expr = val;
            } else {
                expr = "(" + val + " if " + caseLabelCond(sel, c, se.selector.type) + " else " + expr + ")";
            }
        }
        return "((" + sel + " := " + emitExpr(se.selector) + "), " + expr + ")[1]";
    }
}

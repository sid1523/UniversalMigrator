import com.sun.source.tree.LambdaExpressionTree;
import com.sun.source.tree.MemberReferenceTree;
import com.sun.source.util.JavacTask;
import com.sun.tools.javac.api.BasicJavacTask;
import com.sun.tools.javac.api.JavacTool;
import com.sun.tools.javac.code.*;
import com.sun.tools.javac.code.Symbol.*;
import com.sun.tools.javac.tree.JCTree;
import com.sun.tools.javac.tree.JCTree.*;
import com.sun.tools.javac.tree.TreeInfo;
import com.sun.tools.javac.tree.TreeScanner;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import javax.tools.*;

/**
 * Java to JavaScript modules over {@code jrt.js}, from javac's attributed tree.
 *
 * <p>int, short, byte and char are numbers and long is a BigInt; a boxed char, float or double is an object, so that a value of
 * type Object still knows what it is. What the class path does not have becomes an object that stops the program when it is used.
 * Arguments: a file with one "key value" per line (out, main, source).
 */
public final class JavaJs {
    static final Set<String> RESERVED = Set.of("arguments", "await", "break", "case", "catch", "class", "const", "continue", "debugger", "default",
        "delete", "do", "else", "enum", "eval", "export", "extends", "false", "finally", "for", "function", "if", "implements", "import", "in",
        "instanceof", "interface", "let", "new", "null", "package", "private", "protected", "public", "return", "static", "super", "switch", "this",
        "throw", "true", "try", "typeof", "var", "void", "while", "with", "yield", "undefined", "NaN", "Infinity", "exports", "require", "module",
        "Math", "BigInt", "Number", "String", "$", "async", "of", "get", "set", "process", "Object", "Array");

    final Types types;
    final Symtab syms;
    final Map<ClassSymbol, JCClassDecl> source = new LinkedHashMap<>();
    final Map<ClassSymbol, String> local = new HashMap<>();
    final Map<String, Set<String>> shapes = new HashMap<>();
    final Map<MethodSymbol, MethodSymbol> roots = new HashMap<>();
    final TreeMap<String, String> traps = new TreeMap<>();
    int count;

    // the module and the function being written
    ClassSymbol top;
    Map<ClassSymbol, String> refs;
    StringBuilder out;
    int ind;
    ClassSymbol cur;
    Fn fn = new Fn();

    static final class Fn {
        Type ret;
        boolean boxed;
        boolean isStatic;
        Fn outer;
        final Set<String> names = new HashSet<>();
        final List<String> hoist = new ArrayList<>();
        final Map<Symbol, String> renamed = new HashMap<>();
    }

    JavaJs(Types types, Symtab syms) {
        this.types = types;
        this.syms = syms;
    }

    public static void main(String[] args) throws Exception {
        List<Path> sources = new ArrayList<>();
        Path dest = null;
        String main = null;
        for (String line : Files.readAllLines(Path.of(args[0]), StandardCharsets.UTF_8)) {
            int i = line.indexOf(' ');
            String v = line.substring(i + 1);
            switch (line.substring(0, i)) {
                case "out" -> dest = Path.of(v);
                case "main" -> main = v;
                default -> sources.add(Path.of(v));
            }
        }
        List<String> errors = new ArrayList<>();
        DiagnosticListener<JavaFileObject> listener = d -> {
            if (d.getKind() == Diagnostic.Kind.ERROR && d.getCode() != null && d.getCode().startsWith("compiler.err.") && syntax(d.getCode())) {
                String name = d.getSource() == null ? "" : Path.of(d.getSource().toUri()).getFileName() + ":" + d.getLineNumber() + ": ";
                errors.add(name + d.getMessage(Locale.ROOT));
            }
        };
        JavacTool tool = JavacTool.create();
        StandardJavaFileManager fm = tool.getStandardFileManager(null, Locale.ROOT, StandardCharsets.UTF_8);
        JavacTask task = (JavacTask) tool.getTask(null, fm, listener, List.of("-proc:none", "-Xlint:none", "-XDshould-stop.ifError=FLOW", "-Xmaxerrs", "1000000",
            "-implicit:none", "-encoding", "UTF-8", "-cp", dest.toString()), null, fm.getJavaFileObjectsFromPaths(sources));
        List<JCCompilationUnit> units = new ArrayList<>();
        for (var u : task.parse()) units.add((JCCompilationUnit) u);
        Map<String, String> files = new TreeMap<>();
        TreeMap<String, String> traps = new TreeMap<>();
        String entry = null;
        if (errors.isEmpty()) {
            try {
                task.analyze();
            } catch (RuntimeException | AssertionError | StackOverflowError e) {
                traps.put("javac", "stopped before it had seen every class: " + e.getClass().getSimpleName());
            }
            var context = ((BasicJavacTask) task).getContext();
            JavaJs j = new JavaJs(Types.instance(context), Symtab.instance(context));
            j.traps.putAll(traps);
            for (JCCompilationUnit u : units) j.collect(u);
            for (JCCompilationUnit u : units)
                for (JCTree t : u.defs)
                    if (t instanceof JCClassDecl c && c.sym != null && j.source.get(c.sym) == c) files.put(path(c.sym), j.module(c));
            traps = j.traps;
            for (JCCompilationUnit u : units) {
                boolean wanted = main != null && u.sourcefile != null && Path.of(u.sourcefile.toUri()).toString().equalsIgnoreCase(main);
                for (JCTree t : u.defs)
                    if (t instanceof JCClassDecl c && c.sym != null && j.source.get(c.sym) == c && (entry == null || wanted) && hasMain(c)) {
                        entry = path(c.sym) + " " + "c_" + flat(c.sym);
                        if (wanted) break;
                    }
            }
        }
        StringBuilder report = new StringBuilder("{\"status\": \"" + (errors.isEmpty() ? "translated" : "source_error") + "\", \"errors\": [");
        for (int i = 0; i < Math.min(errors.size(), 20); i++) report.append(i > 0 ? ", " : "").append(quote(errors.get(i)));
        report.append("], \"main\": ").append(entry == null ? "null" : quote(entry)).append(", \"traps\": {");
        String sep = "";
        for (var e : traps.entrySet()) {
            report.append(sep).append(quote(e.getKey())).append(": ").append(quote(e.getValue()));
            sep = ", ";
        }
        report.append("}, \"files\": [");
        sep = "";
        for (var e : files.entrySet()) {
            Path p = dest.resolve(e.getKey());
            Files.createDirectories(p.getParent());
            Files.writeString(p, e.getValue(), StandardCharsets.UTF_8);
            report.append(sep).append(quote(e.getKey()));
            sep = ", ";
        }
        Files.writeString(dest.resolve("report.json"), report.append("]}\n"), StandardCharsets.UTF_8);
    }

    /** The errors of a file that is not Java at all; every other one is about a name that is missing. */
    static boolean syntax(String code) {
        String c = code.substring("compiler.err.".length());
        return c.startsWith("expected") || c.startsWith("illegal.start") || c.equals("premature.eof") || c.startsWith("unclosed") || c.equals("not.stmt")
            || c.equals("illegal.char") || c.startsWith("preview.feature") || c.startsWith("feature.not.supported") || c.equals("orphaned")
            || c.startsWith("else.without") || c.startsWith("catch.without") || c.startsWith("invalid.meth.decl") || c.equals("class.public.should.be.in.file.x")
            || c.equals("int.number.too.large") || c.startsWith("illegal.esc") || c.startsWith("restricted.type");
    }

    static boolean hasMain(JCClassDecl c) {
        for (JCTree t : c.defs)
            if (t instanceof JCMethodDecl m && m.name.contentEquals("main") && m.sym != null && m.sym.isStatic() && m.params.size() == 1) return true;
        return false;
    }

    void collect(JCCompilationUnit unit) {
        new TreeScanner() {
            @Override public void visitClassDef(JCClassDecl c) {
                if (c.sym != null) source.putIfAbsent(c.sym, c);
                super.visitClassDef(c);
            }

            @Override public void visitMethodDef(JCMethodDecl m) {
                if (m.sym != null && m.sym.owner instanceof ClassSymbol) {
                    MethodSymbol r = root(m.sym);
                    shapes.computeIfAbsent(group(r), k -> new TreeSet<>()).add(erased(r));
                }
                super.visitMethodDef(m);
            }
        }.scan(unit);
    }

    // ---- names
    static String flat(ClassSymbol c) {
        String f = c.flatname.toString(), p = c.packge().fullname.toString();
        return ascii(p.isEmpty() ? f : f.substring(p.length() + 1));
    }

    static String path(ClassSymbol c) {
        String f = c.outermostClass().flatname.toString();
        return ascii(f).replace('.', '/') + ".js";
    }

    static String ascii(String s) {
        StringBuilder b = new StringBuilder();
        for (char c : s.toCharArray()) b.append(c < 128 ? "" + c : "$u" + Integer.toHexString(c));
        return b.toString();
    }

    static String group(MethodSymbol m) {
        return (m.isConstructor() ? m.owner.flatName() + " " : "") + m.name + " " + m.params().size();
    }

    String erased(MethodSymbol m) {
        StringBuilder b = new StringBuilder();
        for (VarSymbol p : m.params()) b.append('$').append(tag(p.type).replaceAll("[^A-Za-z0-9]", "_"));
        return b.toString();
    }

    boolean lib(Symbol m) {
        return !(m.enclClass() != null && source.containsKey(m.enclClass()));
    }

    /** The first declaration that {@code m} overrides: the library's if there is one. */
    MethodSymbol root(MethodSymbol m) {
        MethodSymbol known = roots.get(m);
        if (known != null) return known;
        MethodSymbol best = m;
        if (!m.isStatic() && !m.isConstructor() && m.owner instanceof ClassSymbol o && (m.flags() & Flags.PRIVATE) == 0) {
            try {
                for (Type t : types.closure(o.type)) {
                    if (t.tsym == o) continue;
                    for (Symbol s : t.tsym.members().getSymbolsByName(m.name))
                        if (s instanceof MethodSymbol x && x.params().size() == m.params().size() && !x.isStatic() && m.overrides(x, o, types, false)) {
                            if (lib(x) || !lib(best) || best == m) best = x;
                            if (lib(x)) break;
                        }
                    if (best != m && lib(best)) break;
                }
            } catch (RuntimeException | AssertionError e) {
                best = m;
            }
        }
        roots.put(m, best);
        return best;
    }

    String key(MethodSymbol m) {
        MethodSymbol r = root(m);
        String n = (m.isConstructor() ? "new" : ascii(m.name.toString())) + "$" + m.params().size();
        if (lib(r)) return n.equals("remove$1") && kind(r.params().head.type) == 'I' ? "remove$1i" : n;
        Set<String> all = shapes.get(group(r));
        return all != null && all.size() > 1 ? n + erased(r) : n;
    }

    String field(VarSymbol v) {
        String n = "f_" + ascii(v.name.toString());
        if (v.owner instanceof ClassSymbol c && !lib(c) && !v.isStatic()) {
            Type s = c.getSuperclass();
            while (s != null && s.tsym instanceof ClassSymbol p && s.hasTag(TypeTag.CLASS)) {
                for (Symbol x : p.members().getSymbolsByName(v.name)) if (x.kind == Kinds.Kind.VAR && !lib(p)) return n + "$" + flat(c);
                s = p.getSuperclass();
            }
        }
        return n;
    }

    String local(Symbol s, String name) {
        for (Fn f = fn; f != null; f = f.outer) {
            String r = f.renamed.get(s);
            if (r != null) return r;
        }
        return safe(name);
    }

    static String safe(String n) {
        n = ascii(n);
        return RESERVED.contains(n) || n.startsWith("$") || n.startsWith("c_") || n.matches("[rl]_\\d+") ? n + "$v" : n;
    }

    String declare(JCVariableDecl v) {
        fn.names.add(v.name.toString());
        return local(v.sym, v.name.toString());
    }

    boolean known(String name) {
        for (Fn f = fn; f != null; f = f.outer) if (f.names.contains(name)) return true;
        return false;
    }

    /** The class as an expression: this initializes it. */
    String cls(ClassSymbol c) {
        String l = local.get(c);
        if (l != null) return l + "()";
        if (source.containsKey(c)) {
            if (c.outermostClass() == top) return "c_" + flat(c) + "()";
            return refs.computeIfAbsent(c, k -> "r_" + refs.size()) + "()";
        }
        return "$.L(" + quote(c.flatname.toString()) + ")";
    }

    String cls(Type t) {
        if (t == null || t.isErroneous() || !(types.erasure(t).tsym instanceof ClassSymbol c)) return "$.missing(" + quote(String.valueOf(t)) + ")";
        return cls(c);
    }

    // ---- types
    static char kind(Type t) {
        if (t == null) return 'E';
        return switch (t.getTag()) {
            case INT -> 'I';
            case SHORT -> 'S';
            case BYTE -> 'B';
            case CHAR -> 'C';
            case LONG -> 'J';
            case FLOAT -> 'F';
            case DOUBLE -> 'D';
            case BOOLEAN -> 'Z';
            case VOID -> 'V';
            case ERROR, UNKNOWN, NONE, UNDETVAR, DEFERRED -> 'E';
            default -> 'L';
        };
    }

    static boolean prim(char k) {
        return "ISBCJFDZ".indexOf(k) >= 0;
    }

    static boolean tagged(Type t) {
        return "CFD".indexOf(kind(t)) >= 0;
    }

    String tag(Type t) {
        char k = kind(t);
        if (prim(k)) return "" + k;
        if (k == 'E') return "Ljava.lang.Object";
        if (t.hasTag(TypeTag.ARRAY)) return "[" + tag(((Type.ArrayType) t).elemtype);
        Type e = types.erasure(t);
        return e.hasTag(TypeTag.ARRAY) ? "[" + tag(((Type.ArrayType) e).elemtype) : "L" + e.tsym.flatName();
    }

    String conv(String x, Type from, Type to) {
        char a = kind(from), b = kind(to);
        if (b == 'E' || b == 'L' || b == 'V') return !prim(a) ? x : box(x, a);
        if (!prim(a)) {
            Type u = a == 'L' ? types.unboxedType(from) : Type.noType;
            if (prim(kind(u))) return num(tagged(u) ? "$.ub(" + x + ")" : "$.nn(" + x + ")", kind(u), b);
            return "$.ux(" + x + ", \"" + b + "\")";
        }
        return num(x, a, b);
    }

    static String box(String x, char k) {
        return k == 'C' ? "$.bc(" + x + ")" : k == 'D' ? "$.bd(" + x + ")" : k == 'F' ? "$.bf(" + x + ")" : x;
    }

    static String num(String x, char a, char b) {
        if (a == b || a == 'Z' || b == 'Z') return x;
        if (a == 'J') return switch (b) {
            case 'I' -> "$.l2i(" + x + ")";
            case 'F' -> "Math.fround(Number(" + x + "))";
            case 'D' -> "Number(" + x + ")";
            default -> num("$.l2i(" + x + ")", 'I', b);
        };
        if (a == 'F' || a == 'D') return switch (b) {
            case 'D' -> x;
            case 'F' -> "Math.fround(" + x + ")";
            case 'J' -> "$.d2l(" + x + ")";
            case 'I' -> "$.d2i(" + x + ")";
            default -> num("$.d2i(" + x + ")", 'I', b);
        };
        return switch (b) {
            case 'J' -> x.matches("\\d+") ? x + "n" : "BigInt(" + x + ")";
            case 'F' -> "Math.fround(" + x + ")";
            case 'C' -> "(" + x + " & 65535)";
            case 'B' -> "(" + x + " << 24 >> 24)";
            case 'S' -> a == 'B' ? x : "(" + x + " << 16 >> 16)";
            default -> x;
        };
    }

    String str(String x, Type t) {
        char k = kind(t);
        if (k == 'C') return "String.fromCharCode(" + x + ")";
        if (k == 'D') return "$.ds(" + x + ")";
        if (k == 'F') return "$.fs(" + x + ")";
        if (prim(k)) return "String(" + x + ")";
        return x.startsWith("\"") && x.indexOf('"', 1) == x.length() - 1 ? x : "$.str(" + x + ")";
    }

    // ---- text
    static String quote(String s) {
        StringBuilder b = new StringBuilder("\"");
        for (char c : s.toCharArray()) {
            if (c == '"' || c == '\\') b.append('\\').append(c);
            else if (c == '\n') b.append("\\n");
            else if (c < 32 || c > 126) b.append(String.format("\\u%04x", (int) c));
            else b.append(c);
        }
        return b.append('"').toString();
    }

    void w(String s) {
        out.append("  ".repeat(ind)).append(s).append('\n');
    }

    /** The lines that {@code r} writes. */
    String capture(Runnable r) {
        StringBuilder keep = out;
        out = new StringBuilder();
        r.run();
        String s = out.toString();
        out = keep;
        return s;
    }

    // ---- classes
    String module(JCClassDecl c) {
        top = c.sym;
        refs = new LinkedHashMap<>();
        ind = 0;
        String body = capture(() -> member(c));
        String here = path(top);
        StringBuilder b = new StringBuilder("\"use strict\";\n");
        b.append("const $ = require(").append(quote(relative(here, "jrt.js"))).append(");\n");
        for (var e : refs.entrySet())
            b.append("const ").append(e.getValue()).append(" = () => require(").append(quote(relative(here, path(e.getKey())))).append(").c_").append(flat(e.getKey())).append("();\n");
        return b.append(body).toString();
    }

    static String relative(String from, String to) {
        Path p = Path.of(from).getParent();
        String r = (p == null ? Path.of(to) : p.relativize(Path.of(to))).toString().replace('\\', '/');
        return r.startsWith(".") ? r : "./" + r;
    }

    void member(JCClassDecl c) {
        String name = "c_" + flat(c.sym);
        w("const " + name + " = " + classBody(c) + ";");
        w("exports." + name + " = " + name + ";");
        for (JCTree t : c.defs) if (t instanceof JCClassDecl d && d.sym != null && source.get(d.sym) == d) member(d);
    }

    String outerField(ClassSymbol c) {
        return "$o_" + (local.containsKey(c) ? local.get(c) : flat(c));
    }

    String classBody(JCClassDecl c) {
        ClassSymbol keepCur = cur;
        Fn keep = fn;
        cur = c.sym;
        fn = new Fn();
        fn.outer = keep;
        long flags = c.sym.flags();
        boolean isInterface = (flags & Flags.INTERFACE) != 0, isEnum = (flags & Flags.ENUM) != 0 && c.sym.getSuperclass() != null && c.sym.getSuperclass().tsym == syms.enumSym, isRecord = (flags & Flags.RECORD) != 0;
        Type sup = c.sym.getSuperclass();
        String parent = isInterface ? "null" : c.extending != null && (sup == null || sup.isErroneous() || !sup.hasTag(TypeTag.CLASS))
            ? "() => $.missing(" + quote(c.extending.toString()) + ")" : sup == null || !sup.hasTag(TypeTag.CLASS) ? "null" : "() => " + cls(sup);
        List<String> faces = new ArrayList<>();
        for (Type t : c.sym.getInterfaces()) if (!t.isErroneous()) faces.add("() => " + cls(t));
        String text = capture(() -> {
            ind++;
            StringBuilder init = new StringBuilder(), make = new StringBuilder();
            int ordinal = 0;
            List<String> comps = new ArrayList<>();
            for (JCTree t : c.defs) {
                if (t instanceof JCVariableDecl v && v.sym != null) {
                    String f = field(v.sym);
                    if (isRecord && !v.sym.isStatic()) comps.add(quote(v.name.toString()) + ", " + quote(f) + ", \"" + kind(v.sym.type) + "\"");
                    if (v.sym.isStatic() && v.sym.getConstValue() == null || !v.sym.isStatic())
                        w((v.sym.isStatic() ? "C." : "p.") + f + " = " + zero(v.sym.type) + ";");
                    if (v.init == null) continue;
                    if (v.sym.isStatic() && v.sym.getConstValue() != null) {
                        w("C." + f + " = " + constant(v.sym.getConstValue(), v.sym.type) + ";");
                        continue;
                    }
                    int at = ordinal;
                    boolean constant = (v.mods.flags & Flags.ENUM) != 0;
                    if (constant) ordinal++;
                    (v.sym.isStatic() ? init : make).append(function(v.sym.isStatic(), null, false, () -> {
                        String x = to(v.init, v.sym.type);
                        w((v.sym.isStatic() ? "C." : "this.") + f + " = " + (constant ? "$.en(C, " + quote(v.name.toString()) + ", " + at + ", () => " + x + ")" : x) + ";");
                    }));
                } else if (t instanceof JCBlock b) {
                    boolean isStatic = (b.flags & Flags.STATIC) != 0;
                    (isStatic ? init : make).append(function(isStatic, null, false, () -> stat(b)));
                } else if (t instanceof JCMethodDecl m && m.sym != null) {
                    method(c, m, isRecord);
                }
            }
            if (make.length() > 0) {
                w("p[" + quote("$i_" + flat(c.sym)) + "] = function () {");
                out.append(make);
                w("};");
            }
            if (init.length() > 0) {
                w("C.$init = () => {");
                out.append(init);
                w("};");
            }
            if (isRecord) w("$.record(p, [[" + String.join("], [", comps) + "]]);");
            ind--;
        });
        cur = keepCur;
        fn = keep;
        String kind = isInterface ? "i" : isEnum ? "e" : isRecord ? "r" : (flags & Flags.ABSTRACT) != 0 ? "a" : "c";
        return "$.cls(" + quote(c.sym.flatname.toString()) + ", \"" + kind + "\", " + parent + ", [" + String.join(", ", faces) + "], (C, p) => {\n" + text + "  ".repeat(ind) + "})";
    }

    static String zero(Type t) {
        char k = kind(t);
        return k == 'Z' ? "false" : k == 'J' ? "0n" : prim(k) ? "0" : "null";
    }

    /** The statements that {@code body} writes, as those of a function, with the variables it needs first. */
    String function(boolean isStatic, Type ret, boolean boxed, Runnable body) {
        Fn keep = fn;
        fn = new Fn();
        fn.outer = keep;
        fn.ret = ret;
        fn.boxed = boxed;
        fn.isStatic = isStatic;
        ind++;
        String text = capture(body);
        String pad = "  ".repeat(ind);
        ind--;
        if (!fn.hoist.isEmpty()) text = pad + "let " + String.join(", ", fn.hoist) + ";\n" + text;
        fn = keep;
        return text;
    }

    void method(JCClassDecl c, JCMethodDecl m, boolean isRecord) {
        MethodSymbol s = m.sym;
        if (m.body == null) {
            if ((s.flags() & Flags.NATIVE) != 0) {
                traps.put(c.sym.flatname + "." + s.name, "native method");
                w((s.isStatic() ? "C" : "p") + "[" + quote(key(s)) + "] = () => $.trap(" + quote("the native method " + c.sym.flatname + "." + s.name) + ");");
            } else if ((c.sym.flags() & Flags.INTERFACE) != 0 && (c.sym.flags() & Flags.ANNOTATION) == 0) w("C.$one = " + quote(key(s)) + ";");
            return;
        }
        boolean boxed = lib(root(s));
        List<String> params = new ArrayList<>();
        String text = function(s.isStatic(), s.type.getReturnType(), boxed, () -> {
            for (JCVariableDecl v : m.params) {
                String n = declare(v);
                params.add(n);
                if (boxed && tagged(v.sym.type)) w(n + " = $.ub(" + n + ");");
            }
            if (s.isConstructor()) {
                JCMethodInvocation first = TreeInfo.firstConstructorCall(m);
                boolean toThis = first != null && TreeInfo.name(first.meth).contentEquals("this");
                String own = "$.own(this, " + quote("$i_" + flat(c.sym)) + ");";
                boolean did = false;
                if (first == null) {
                    w(own);
                    did = true;
                }
                for (JCStatement x : m.body.stats) {
                    stat(x);
                    if (!did) {
                        did = true;
                        if (!toThis) w(own);
                    }
                }
                if (isRecord && (s.flags() & (Flags.COMPACT_RECORD_CONSTRUCTOR | Flags.GENERATEDCONSTR)) != 0)
                    for (JCTree t : c.defs)
                        if (t instanceof JCVariableDecl v && v.sym != null && !v.sym.isStatic()) w("this." + field(v.sym) + " = " + safe(v.name.toString()) + ";");
            } else if ((s.flags() & Flags.SYNCHRONIZED) != 0) {
                w("$.held++;");
                w("try {");
                block(m.body);
                w("} finally { $.held--; }");
            } else for (JCStatement x : m.body.stats) stat(x);
        });
        w((s.isStatic() ? "C" : "p") + "[" + quote(key(s)) + "] = function (" + String.join(", ", params) + ") {");
        out.append(text);
        w("};");
    }

    // ---- statements
    void block(JCStatement s) {
        ind++;
        if (s instanceof JCBlock b) for (JCStatement x : b.stats) stat(x);
        else if (s != null) stat(s);
        ind--;
    }

    void stat(JCStatement s) {
        if (s instanceof JCBlock) {
            w("{");
            block(s);
            w("}");
        } else if (s instanceof JCExpressionStatement x) {
            w(effect(x.expr) + ";");
        } else if (s instanceof JCVariableDecl v) {
            Type t = v.sym == null ? null : v.sym.type;
            String x = v.init == null ? null : to(v.init, t);
            w("let " + declare(v) + (x == null ? "" : " = " + x) + ";");
        } else if (s instanceof JCIf i) {
            w("if (" + cond(i.cond) + ") {");
            block(i.thenpart);
            if (i.elsepart != null) {
                w("} else {");
                block(i.elsepart);
            }
            w("}");
        } else if (s instanceof JCReturn r) {
            if (r.expr == null) w("return;");
            else if (fn.ret == null || kind(fn.ret) == 'E' || kind(fn.ret) == 'V') w("return " + to(r.expr, null) + ";");
            else {
                String x = to(r.expr, fn.ret);
                w("return " + (fn.boxed && tagged(fn.ret) ? box(x, kind(fn.ret)) : x) + ";");
            }
        } else if (s instanceof JCWhileLoop l) {
            w("while (" + cond(l.cond) + ") {");
            block(l.body);
            w("}");
        } else if (s instanceof JCDoWhileLoop l) {
            w("do {");
            block(l.body);
            w("} while (" + cond(l.cond) + ");");
        } else if (s instanceof JCForLoop l) {
            List<String> init = new ArrayList<>(), step = new ArrayList<>();
            boolean let = false;
            for (JCStatement x : l.init) {
                if (x instanceof JCVariableDecl v) {
                    let = true;
                    String e = v.init == null ? null : to(v.init, v.sym == null ? null : v.sym.type);
                    init.add(declare(v) + (e == null ? "" : " = " + e));
                } else init.add(effect(((JCExpressionStatement) x).expr));
            }
            for (JCExpressionStatement x : l.step) step.add(effect(x.expr));
            w("for (" + (let ? "let " : "") + String.join(", ", init) + "; " + (l.cond == null ? "" : cond(l.cond)) + "; " + String.join(", ", step) + ") {");
            block(l.body);
            w("}");
        } else if (s instanceof JCEnhancedForLoop l) {
            Type t = l.expr.type, item = l.var.sym == null ? null : l.var.sym.type;
            boolean array = t != null && t.hasTag(TypeTag.ARRAY);
            String x = e(l.expr), i = "$" + ++count, a = "$" + ++count, n = declare(l.var);
            if (array) {
                w("for (let " + a + " = " + x + ", " + i + " = 0; " + i + " < " + a + ".length; " + i + "++) {");
                w("  let " + n + " = " + conv(a + "[" + i + "]", ((Type.ArrayType) t).elemtype, item) + ";");
            } else {
                Type elem = null;
                if (kind(t) == 'L') {
                    Type base = types.asSuper(types.cvarUpperBound(t), syms.iterableType.tsym);
                    if (base != null && base.getTypeArguments().nonEmpty()) elem = types.wildUpperBound(base.getTypeArguments().head);
                }
                w("for (let " + i + " = $.iterator(" + x + "); $.m(" + i + ", \"hasNext$0\");) {");
                w("  let " + n + " = " + conv("$.m(" + i + ", \"next$0\")", elem, item) + ";");
            }
            block(l.body);
            w("}");
        } else if (s instanceof JCLabeledStatement l) {
            out.append("  ".repeat(ind)).append("L_").append(l.label).append(":\n");
            stat(l.body);
        } else if (s instanceof JCBreak b) {
            w(b.label == null ? "break;" : "break L_" + b.label + ";");
        } else if (s instanceof JCContinue c) {
            w(c.label == null ? "continue;" : "continue L_" + c.label + ";");
        } else if (s instanceof JCYield y) {
            w("return " + to(y.value, fn.ret) + ";");
        } else if (s instanceof JCThrow t) {
            w("throw $.nn(" + e(t.expr) + ");");
        } else if (s instanceof JCTry t) {
            attempt(t);
        } else if (s instanceof JCSwitch x) {
            choose(x.selector, x.cases, false);
        } else if (s instanceof JCSynchronized y) {
            w("$.nn(" + e(y.lock) + ");");
            w("$.held++;");
            w("try {");
            block(y.body);
            w("} finally { $.held--; }");
        } else if (s instanceof JCClassDecl c) {
            localClass(c);
        } else if (s instanceof JCSkip || s instanceof JCAssert) {
            w(";"); // assertions are off unless the JVM is told otherwise
        } else throw new IllegalStateException("statement " + s.getClass().getSimpleName());
    }

    void localClass(JCClassDecl c) {
        if (c.sym == null) {
            w("const " + "l_" + ++count + " = null;");
            return;
        }
        String n = "l_" + ++count;
        local.put(c.sym, n);
        w("const " + n + " = " + classBody(c) + ";");
    }

    void attempt(JCTry t) {
        if (t.resources.nonEmpty()) {
            if (t.catchers.nonEmpty() || t.finalizer != null) w("try {");
            else w("{");
            ind++;
            resources(t, t.resources, 0);
            ind--;
        } else {
            w("try {");
            block(t.body);
        }
        if (t.catchers.nonEmpty()) {
            String x = "$" + ++count;
            w("} catch (" + x + "$) {");
            ind++;
            w("const " + x + " = $.ex(" + x + "$);");
            String head = "if (";
            for (JCCatch c : t.catchers) {
                List<String> tests = new ArrayList<>();
                List<JCExpression> alts = c.param.vartype instanceof JCTypeUnion u ? u.alternatives : List.of(c.param.vartype);
                for (JCExpression a : alts) tests.add(is(x, a.type, a.toString()));
                w(head + String.join(" || ", tests) + ") {");
                w("  let " + declare(c.param) + " = " + x + ";");
                block(c.body);
                head = "} else if (";
            }
            w("} else throw " + x + ";");
            ind--;
        }
        if (t.finalizer != null) {
            w("} finally {");
            block(t.finalizer);
        }
        w("}");
    }

    void resources(JCTry t, List<JCTree> l, int at) {
        if (at == l.size()) {
            for (JCStatement s : t.body.stats) stat(s);
            return;
        }
        String r, x = "$" + ++count;
        if (l.get(at) instanceof JCVariableDecl v) {
            stat(v);
            r = local(v.sym, v.name.toString());
        } else {
            r = "$" + ++count;
            w("const " + r + " = " + e((JCExpression) l.get(at)) + ";");
        }
        w("let " + x + " = null;");
        w("try {");
        ind++;
        resources(t, l, at + 1);
        ind--;
        w("} catch (e$) {");
        w("  " + x + " = $.ex(e$); throw " + x + ";");
        w("} finally { $.close(" + r + ", " + x + "); }");
    }

    void choose(JCExpression selector, List<JCCase> cases, boolean value) {
        JCExpression sel = TreeInfo.skipParens(selector);
        Type t = sel.type, u = kind(t) == 'L' ? types.unboxedType(t) : t;
        boolean number = prim(kind(u));
        w("switch (" + (number ? to(sel, u) : "$.nn(" + e(sel) + ")") + ") {");
        ind++;
        for (JCCase c : cases) {
            for (JCCaseLabel l : c.labels) {
                if (!(l instanceof JCExpression x)) {
                    w("default:");
                    continue;
                }
                Symbol s = TreeInfo.symbol(x);
                if (s instanceof VarSymbol v && (v.flags() & Flags.ENUM) != 0) w("case " + cls((ClassSymbol) v.owner) + "." + field(v) + ":");
                else if (x instanceof JCIdent i && (s == null || s.kind.isResolutionError() || kind(x.type) == 'E')) w("case $.dynf(" + cls(t) + ", " + quote("" + i.name) + "):");
                else w("case " + (number ? to(x, u) : e(x)) + ":");
            }
            boolean arrow = c.caseKind == com.sun.source.tree.CaseTree.CaseKind.RULE;
            if (arrow) w("{");
            ind++;
            if (arrow && value && c.body instanceof JCExpression x) w("return " + to(x, fn.ret) + ";");
            else for (JCStatement x : c.stats == null ? com.sun.tools.javac.util.List.<JCStatement>nil() : c.stats) stat(x);
            if (arrow && !value) w("break;");
            ind--;
            if (arrow) w("}");
        }
        ind--;
        w("}");
    }

    // ---- expressions
    String cond(JCExpression x) {
        return to(TreeInfo.skipParens(x), syms.booleanType);
    }

    String to(JCExpression x, Type t) {
        x = TreeInfo.skipParens(x);
        if (x instanceof JCNewArray n && n.elemtype == null && t != null && t.hasTag(TypeTag.ARRAY)) return array(n, (Type.ArrayType) t);
        return conv(e(x), typeOf(x), t);
    }

    Type typeOf(JCExpression x) {
        Type t = x.type;
        if (t == null || t.isErroneous()) return null;
        return t.hasTag(TypeTag.BOT) ? syms.objectType : t;
    }

    static String constant(Object v, Type t) {
        switch (kind(t)) {
            case 'Z': return v instanceof Boolean b ? "" + b : ((Number) v).intValue() != 0 ? "true" : "false";
            case 'C': return "" + (v instanceof Character c ? (int) c : ((Number) v).intValue());
            case 'J': { long l = ((Number) v).longValue(); return l < 0 ? "(" + l + "n)" : l + "n"; }
            case 'F': case 'D': {
                double d = kind(t) == 'F' ? ((Number) v).floatValue() : ((Number) v).doubleValue();
                if (d != d) return "NaN";
                if (Double.isInfinite(d)) return d > 0 ? "Infinity" : "(-Infinity)";
                String s = Double.toString(d);
                return s.startsWith("-") ? "(" + s + ")" : s;
            }
            case 'L': return quote(v.toString());
            default: { int i = ((Number) v).intValue(); return i < 0 ? "(" + i + ")" : "" + i; }
        }
    }

    String outer(ClassSymbol want) {
        ClassSymbol c = cur;
        String x = "this";
        while (c != null && c != want && !c.isSubClass(want, types)) {
            x += "." + outerField(c);
            c = c.owner == null || c.owner.enclClass() == c ? null : c.owner.enclClass();
        }
        return c == null ? "this" : x;
    }

    /** An expression for what it does. */
    String effect(JCExpression x) {
        x = TreeInfo.skipParens(x);
        if (x instanceof JCUnary u && (u.hasTag(JCTree.Tag.POSTINC) || u.hasTag(JCTree.Tag.POSTDEC))) return step(u, false);
        return e(x);
    }

    String e(JCExpression x0) {
        JCExpression x = TreeInfo.skipParens(x0);
        if (x.type != null && x.type.constValue() != null && (prim(kind(x.type)) || kind(x.type) == 'L')) return constant(x.type.constValue(), x.type);
        if (x instanceof JCLiteral l) return l.typetag == TypeTag.BOT ? "null" : constant(l.getValue(), l.type);
        if (x instanceof JCIdent i) return ident(i);
        if (x instanceof JCFieldAccess f) return select(f);
        if (x instanceof JCMethodInvocation c) return call(c);
        if (x instanceof JCNewClass n) return create(n);
        if (x instanceof JCNewArray n) return array(n, n.type instanceof Type.ArrayType a ? a : null);
        if (x instanceof JCAssign a) return assign(a.lhs, to(a.rhs, typeOf(a.lhs)));
        if (x instanceof JCAssignOp a) {
            Type t = typeOf(a.lhs);
            return update(a.lhs, v -> {
                if (unknown(a.operator))
                    return conv("$.bin(" + quote(op(a.getTag().noAssignOp())) + ", " + box(v, kind(t)) + ", " + to(a.rhs, null) + ")", null, t);
                return conv(binary(a.getTag().noAssignOp(), a.operator, v, t, a.rhs), a.operator.type.getReturnType(), t);
            }, false);
        }
        if (x instanceof JCUnary u) return unary(u);
        if (x instanceof JCBinary b) {
            if (b.hasTag(JCTree.Tag.AND) || b.hasTag(JCTree.Tag.OR)) return "(" + cond(b.lhs) + (b.hasTag(JCTree.Tag.AND) ? " && " : " || ") + cond(b.rhs) + ")";
            if (unknown(b.operator) || typeOf(b) == null) {
                String r = "$.bin(" + quote(op(b.getTag())) + ", " + to(b.lhs, null) + ", " + to(b.rhs, null) + ")";
                return typeOf(b) == null ? r : conv(r, null, b.type);
            }
            return binary(b.getTag(), b.operator, e(b.lhs), typeOf(b.lhs), b.rhs);
        }
        if (x instanceof JCConditional c) return "(" + cond(c.cond) + " ? " + to(c.truepart, typeOf(x)) + " : " + to(c.falsepart, typeOf(x)) + ")";
        if (x instanceof JCTypeCast c) {
            Type t = c.clazz.type;
            if (c.expr instanceof JCLambda || c.expr instanceof JCMemberReference || t == null || kind(t) == 'E') return to(c.expr, null);
            if (prim(kind(t))) return to(c.expr, t);
            Type from = typeOf(c.expr);
            Type boxed = from != null && prim(kind(from)) && prim(kind(types.unboxedType(t))) ? types.unboxedType(t) : null;
            String v = boxed != null ? conv(to(c.expr, boxed), boxed, t) : to(c.expr, t);
            if (t.hasTag(TypeTag.TYPEVAR) || from != null && kind(from) == 'L' && types.isSubtype(types.erasure(from), types.erasure(t))) return v;
            if (t.isCompound()) return v;
            return "$.cast(" + v + ", " + quote(tag(t)) + (t.hasTag(TypeTag.CLASS) && !lib(t.tsym) ? ", " + cls(t) : "") + ")";
        }
        if (x instanceof JCInstanceOf i) {
            if (i.pattern instanceof JCBindingPattern p) {
                String n = safe(p.var.name.toString()) + "$" + ++count, v = "$" + ++count;
                fn.hoist.add(n);
                fn.hoist.add(v);
                fn.names.add(p.var.name.toString());
                if (p.var.sym != null) fn.renamed.put(p.var.sym, n);
                return "(" + v + " = " + e(i.expr) + ", " + is(v, p.var.vartype.type, "" + p.var.vartype) + " && ((" + n + " = " + v + "), true))";
            }
            return is(e(i.expr), i.pattern.type, i.pattern.toString());
        }
        if (x instanceof JCArrayAccess a) return "$.at(" + e(a.indexed) + ", " + to(a.index, syms.intType) + ")";
        if (x instanceof JCLambda l) return lambda(l);
        if (x instanceof JCMemberReference r) return reference(r);
        if (x instanceof JCSwitchExpression s) {
            String text = function(fn.isStatic, typeOf(s), false, () -> choose(s.selector, s.cases, true));
            return "(() => {\n" + text + "  ".repeat(ind) + "})()";
        }
        if (x instanceof JCErroneous) return "$.missing(\"a part that does not parse\")";
        if (x instanceof JCAnnotation) return "null";
        if (x instanceof JCPrimitiveTypeTree || x instanceof JCArrayTypeTree || x instanceof JCTypeApply) return "$.classOf(" + quote(tag(x.type)) + ")";
        throw new IllegalStateException("expression " + x.getClass().getSimpleName());
    }

    String is(String x, Type t, String text) {
        if (t == null || t.isErroneous()) return "$.isMissing(" + x + ", " + quote(text) + ")";
        Type er = types.erasure(t);
        return "$.is(" + x + ", " + quote(tag(er)) + (er.hasTag(TypeTag.CLASS) && !lib(er.tsym) ? ", " + cls(er) : "") + ")";
    }

    String miss(String name) {
        traps.putIfAbsent(name, "not in the sources or the JDK");
        return "$.missing(" + quote(name) + ")";
    }

    static boolean bad(Symbol s) {
        return s == null || s.kind.isResolutionError() || s.kind == Kinds.Kind.ERR || s.type != null && s.type.isErroneous() && s.kind == Kinds.Kind.TYP;
    }

    String ident(JCIdent i) {
        String n = i.name.toString();
        if (n.equals("this")) return "this";
        if (n.equals("super")) return "this";
        Symbol s = i.sym;
        if (bad(s)) return known(n) ? safe(n) : miss(n);
        if (s instanceof VarSymbol v) {
            if (v.owner.kind != Kinds.Kind.TYP) return local(v, n);
            if (v.isStatic()) return lib(v) ? "$.lf(" + quote("" + v.owner.flatName()) + ", " + quote(n) + ")" : cls((ClassSymbol) v.owner) + "." + field(v);
            return outer((ClassSymbol) v.owner) + "." + field(v);
        }
        return s instanceof ClassSymbol c ? cls(c) : miss(n);
    }

    static boolean typeName(JCTree t) {
        Symbol s = TreeInfo.symbol(t);
        return s != null && (s.kind == Kinds.Kind.TYP || s.kind == Kinds.Kind.PCK);
    }

    String select(JCFieldAccess f) {
        String n = f.name.toString();
        if (n.equals("class")) return "$.classOf(" + (bad(TreeInfo.symbol(f.selected)) && !(f.selected instanceof JCPrimitiveTypeTree) && !(f.selected instanceof JCArrayTypeTree)
            ? quote("L" + f.selected) : quote(tag(f.selected.type)) + (f.selected.type.hasTag(TypeTag.CLASS) && !lib(f.selected.type.tsym) ? ", () => " + cls(f.selected.type) : "")) + ")";
        if (n.equals("this") && f.selected.type != null && f.selected.type.tsym instanceof ClassSymbol c) return outer(c);
        Symbol s = f.sym;
        if (f.selected.type != null && f.selected.type.hasTag(TypeTag.ARRAY) && n.equals("length")) return e(f.selected) + ".length";
        if (bad(s)) return typeName(f.selected) && lib(TreeInfo.symbol(f.selected)) || path(f.selected) && !valued(f.selected) ? miss(f.toString()) : "$.dynf(" + e(f.selected) + ", " + quote(n) + ")";
        if (s instanceof VarSymbol v) {
            if (v.isStatic()) return lib(v) ? "$.lf(" + quote("" + v.owner.flatName()) + ", " + quote(n) + ")" : cls((ClassSymbol) v.owner) + "." + field(v);
            return e(f.selected) + "." + field(v);
        }
        return s instanceof ClassSymbol c ? cls(c) : miss(f.toString());
    }

    static boolean path(JCTree t) {
        return t instanceof JCIdent || t instanceof JCFieldAccess f && path(f.selected);
    }

    /** Whether a path starts at a variable. */
    boolean valued(JCTree t) {
        while (t instanceof JCFieldAccess f) {
            if (f.sym instanceof VarSymbol) return true;
            t = f.selected;
        }
        return t instanceof JCIdent i && (i.sym instanceof VarSymbol || i.name.contentEquals("this") || i.name.contentEquals("super") || bad(i.sym) && known("" + i.name));
    }

    // ---- assignment
    String assign(JCExpression lhs, String v) {
        lhs = TreeInfo.skipParens(lhs);
        if (lhs instanceof JCArrayAccess a) return "$.put(" + e(a.indexed) + ", " + to(a.index, syms.intType) + ", " + v + ")";
        String l = e(lhs);
        return l.startsWith("$.") ? "$.lost(" + l + ", " + v + ")" : "(" + l + " = " + v + ")";
    }

    String update(JCExpression lhs, java.util.function.UnaryOperator<String> f, boolean old) {
        lhs = TreeInfo.skipParens(lhs);
        if (lhs instanceof JCArrayAccess a) return "$." + (old ? "stepAt" : "change") + "(" + e(a.indexed) + ", " + to(a.index, syms.intType) + ", ($v) => " + f.apply("$v") + ")";
        if (lhs instanceof JCFieldAccess s && s.sym instanceof VarSymbol v && !v.isStatic() && !(TreeInfo.skipParens(s.selected) instanceof JCIdent))
            return "$." + (old ? "stepField" : "changeField") + "(" + e(s.selected) + ", " + quote(field(v)) + ", ($v) => " + f.apply("$v") + ")";
        String l = e(lhs);
        if (l.startsWith("$.")) return "$.lost(" + l + ")";
        String set = "(" + l + " = " + f.apply(l) + ")";
        return old ? "$.first(" + l + ", " + set + ")" : set;
    }

    String step(JCUnary u, boolean old) {
        Type t = typeOf(u.arg), p = t == null ? null : kind(t) == 'L' ? types.unboxedType(t) : t;
        boolean inc = u.hasTag(JCTree.Tag.PREINC) || u.hasTag(JCTree.Tag.POSTINC);
        return update(u.arg, v -> {
            if (!prim(kind(p))) return "$.bin(\"" + (inc ? "+" : "-") + "\", " + v + ", 1)";
            char k = kind(p);
            String n = conv(v, t, p), r = k == 'J' ? "BigInt.asIntN(64, " + n + (inc ? " + 1n)" : " - 1n)") : k == 'D' ? "(" + n + (inc ? " + 1)" : " - 1)")
                : k == 'F' ? "Math.fround(" + n + (inc ? " + 1)" : " - 1)") : num("(" + n + (inc ? " + 1" : " - 1") + " | 0)", 'I', k);
            return conv(r, p, t);
        }, old);
    }

    String unary(JCUnary u) {
        switch (u.getTag()) {
            case PREINC: case PREDEC: return step(u, false);
            case POSTINC: case POSTDEC: return step(u, true);
            case NOT: return "!" + cond(u.arg);
            default:
        }
        Type t = typeOf(u);
        if (t == null) return "$.bin(\"0" + op(u.getTag()) + "\", " + to(u.arg, null) + ", null)";
        String x = to(u.arg, t);
        char k = kind(t);
        return switch (u.getTag()) {
            case NEG -> k == 'J' ? "BigInt.asIntN(64, -" + x + ")" : k == 'I' ? "(-" + x + " | 0)" : "(-" + x + ")";
            case COMPL -> k == 'J' ? "(-1n - " + x + ")" : "(~" + x + ")";
            default -> x;
        };
    }

    static boolean unknown(OperatorSymbol o) {
        return o == null || o.kind != Kinds.Kind.MTH || o.type == null || o.type.getParameterTypes().size() != 2 || o.type.getReturnType() == null || o.type.getReturnType().isErroneous();
    }

    static String op(JCTree.Tag t) {
        return switch (t) {
            case PLUS -> "+"; case MINUS -> "-"; case MUL -> "*"; case DIV -> "/"; case MOD -> "%"; case SL -> "<<"; case SR -> ">>"; case USR -> ">>>";
            case BITAND -> "&"; case BITOR -> "|"; case BITXOR -> "^"; case EQ -> "=="; case NE -> "!="; case LT -> "<"; case GT -> ">"; case LE -> "<="; case GE -> ">=";
            case AND -> "&&"; case OR -> "||"; case NEG -> "-"; case COMPL -> "~"; case POS -> "+"; case NOT -> "!";
            default -> throw new IllegalStateException("operator " + t);
        };
    }

    String binary(JCTree.Tag tag, OperatorSymbol o, String l, Type lt, JCExpression rhs) {
        Type res = o.type.getReturnType();
        String s = op(tag);
        if (kind(res) == 'L') return "(" + str(l, lt) + " + " + str(e(rhs), typeOf(rhs)) + ")";
        Type a = o.type.getParameterTypes().head, b = o.type.getParameterTypes().tail.head;
        String x = conv(l, lt, a), y = to(rhs, b);
        char k = kind(a);
        if (tag == JCTree.Tag.EQ || tag == JCTree.Tag.NE) return prim(k) ? "(" + x + " " + s + "= " + y + ")" : (tag == JCTree.Tag.NE ? "!" : "") + "$.same(" + x + ", " + y + ")";
        if (kind(res) == 'Z') return k == 'Z' ? (tag == JCTree.Tag.BITXOR ? "(" + x + " !== " + y + ")" : "$." + (tag == JCTree.Tag.BITAND ? "and" : "or") + "(" + x + ", " + y + ")") : "(" + x + " " + s + " " + y + ")";
        boolean shift = tag == JCTree.Tag.SL || tag == JCTree.Tag.SR || tag == JCTree.Tag.USR;
        if (k == 'J') {
            if (shift) return "$.lsh(" + x + ", " + num(y, kind(b), 'I') + ", \"" + s + "\")";
            if (tag == JCTree.Tag.DIV || tag == JCTree.Tag.MOD) return "$." + (tag == JCTree.Tag.DIV ? "ldiv" : "lrem") + "(" + x + ", " + y + ")";
            if (tag == JCTree.Tag.BITAND || tag == JCTree.Tag.BITOR || tag == JCTree.Tag.BITXOR) return "$.lbit(" + x + ", " + y + ", \"" + s + "\")";
            return "BigInt.asIntN(64, " + x + " " + s + " " + y + ")";
        }
        if (k == 'D') return "(" + x + " " + s + " " + y + ")";
        if (k == 'F') return "Math.fround(" + x + " " + s + " " + y + ")";
        if (shift && kind(b) == 'J') y = "$.l2i(" + y + ")";
        if (tag == JCTree.Tag.MUL) return "Math.imul(" + x + ", " + y + ")";
        if (tag == JCTree.Tag.DIV) return "$.idiv(" + x + ", " + y + ")";
        if (tag == JCTree.Tag.MOD) return "$.irem(" + x + ", " + y + ")";
        return tag == JCTree.Tag.PLUS || tag == JCTree.Tag.MINUS || tag == JCTree.Tag.USR ? "(" + x + " " + s + " " + y + " | 0)" : "(" + x + " " + s + " " + y + ")";
    }

    // ---- calls
    List<String> args(MethodSymbol m, Type site, com.sun.tools.javac.util.List<JCExpression> given, Type varargs, boolean boxed) {
        List<String> r = new ArrayList<>();
        List<VarSymbol> ps = m.params();
        int n = ps.size();
        for (int i = 0; i < (varargs != null ? n - 1 : given.size()); i++) {
            Type p = i < n ? ps.get(i).type : null;
            String x = to(given.get(i), p);
            r.add(boxed && p != null && tagged(p) ? box(x, kind(p)) : x);
        }
        if (varargs != null) {
            List<String> rest = new ArrayList<>();
            Type elem = ((Type.ArrayType) types.erasure(ps.get(n - 1).type)).elemtype;
            for (int i = n - 1; i < given.size(); i++) rest.add(to(given.get(i), elem));
            r.add("$.al(" + quote(tag(elem)) + ", [" + String.join(", ", rest) + "])");
        }
        return r;
    }

    String loose(com.sun.tools.javac.util.List<JCExpression> given) {
        List<String> r = new ArrayList<>();
        for (JCExpression x : given) r.add(to(x, null));
        return "[" + String.join(", ", r) + "]";
    }

    /** A call of {@code m} on {@code recv} (the class for a static one, null for one without a receiver of its own). */
    String invoke(MethodSymbol m, String recv, List<String> args, boolean isSuper) {
        MethodSymbol r = root(m);
        boolean boxed = lib(r);
        String all = String.join(", ", args), k = key(m), x;
        String rest = args.isEmpty() ? "" : ", " + all;
        if (m.isStatic()) x = lib(m) ? "$.sm(" + quote("" + m.owner.flatName()) + ", " + quote(k) + rest + ")" : cls((ClassSymbol) m.owner) + "[" + quote(k) + "](" + all + ")";
        else if (isSuper) x = "$.sup(" + cls((ClassSymbol) m.owner) + ", " + quote(k) + ", this" + rest + ")";
        else x = boxed ? "$.m(" + recv + ", " + quote(k) + rest + ")" : k.matches("\\w+[$\\w]*") ? recv + "." + k + "(" + all + ")" : recv + "[" + quote(k) + "](" + all + ")";
        return boxed && tagged(m.type.getReturnType()) ? "$.ub(" + x + ")" : x;
    }

    String call(JCMethodInvocation c) {
        JCExpression f = TreeInfo.skipParens(c.meth);
        Symbol s = TreeInfo.symbol(f);
        String n = "" + TreeInfo.name(f);
        if (f instanceof JCIdent && (n.equals("this") || n.equals("super")) || f instanceof JCFieldAccess q && n.equals("super") && !(typeName(q.selected))) {
            ClassSymbol to = n.equals("this") ? cur : cur.getSuperclass() != null && cur.getSuperclass().tsym instanceof ClassSymbol p ? p : null;
            if (!(s instanceof MethodSymbol m) || bad(s) || to == null) return "$.superInit(" + (to == null ? "null" : cls(to.type)) + ", this, " + loose(c.args) + ")";
            String out_ = "";
            if (n.equals("super") && !lib(to) && to.hasOuterInstance())
                out_ = "this." + outerField(to) + " = " + (f instanceof JCFieldAccess q ? e(q.selected) : to.owner.kind == Kinds.Kind.TYP ? skipThis(to.owner.enclClass()) : "this." + outerField(cur)) + ", ";
            List<String> a = args(m, to.type, c.args, c.varargsElement, lib(m));
            String x = lib(m) ? "$.superInit(" + cls(to) + ", this, [" + String.join(", ", a) + "])"
                : cls(to) + ".p[" + quote(key(m)) + "].call(this" + (a.isEmpty() ? "" : ", " + String.join(", ", a)) + ")";
            return out_.isEmpty() ? x : "(" + out_ + x + ")";
        }
        if (!(s instanceof MethodSymbol m) || bad(s) || m.type == null) {
            if (f instanceof JCFieldAccess q) {
                if (path(q.selected) && !valued(q.selected) && !(typeName(q.selected) && !lib(TreeInfo.symbol(q.selected)))) return "$.dyn(" + miss(q.selected.toString()) + ", " + quote(n) + ", [])";
                if (q.selected instanceof JCIdent i && i.name.contentEquals("super")) return "$.dyn(" + miss(cur.name + "'s superclass." + n) + ", " + quote(n) + ", " + loose(c.args) + ")";
                return "$.dyn(" + e(q.selected) + ", " + quote(n) + ", " + loose(c.args) + ")";
            }
            return "$.dyn(" + (fn.isStatic || cur == null ? cls(cur) : "this") + ", " + quote(n) + ", " + loose(c.args) + ")";
        }
        List<String> a = args(m, null, c.args, c.varargsElement, lib(root(m)));
        if (f instanceof JCFieldAccess q) {
            boolean sup = q.selected instanceof JCIdent i && i.name.contentEquals("super") || q.selected instanceof JCFieldAccess z && z.name.contentEquals("super");
            if (sup && m.owner == syms.objectType.tsym && !m.isStatic()) return "$.sup($.L(\"java.lang.Object\"), " + quote(key(m)) + ", this" + (a.isEmpty() ? "" : ", " + String.join(", ", a)) + ")";
            String recv = m.isStatic() || sup ? null : to(q.selected, null);
            return invoke(m, recv, a, sup);
        }
        return invoke(m, m.isStatic() ? null : m.owner instanceof ClassSymbol o ? outer(o) : "this", a, false);
    }

    /** The object around the one being made, in the call of its superclass's constructor. */
    String skipThis(ClassSymbol want) {
        ClassSymbol c = cur;
        String x = "this";
        do {
            x += "." + outerField(c);
            c = c.owner == null ? null : c.owner.enclClass();
        } while (c != null && c != want && !c.isSubClass(want, types));
        return c == null ? "null" : x;
    }

    String create(JCNewClass n) {
        ClassSymbol c = n.def != null && n.def.sym != null ? n.def.sym : n.clazz.type != null && !n.clazz.type.isErroneous() && n.clazz.type.tsym instanceof ClassSymbol k ? k : null;
        if (c == null) return "$.dyn(" + miss("" + n.clazz) + ", \"new\", " + loose(n.args) + ")";
        String acc;
        if (n.def != null) {
            String id = "l_" + ++count;
            local.put(c, id);
            source.putIfAbsent(c, n.def);
            acc = "(" + id + " = " + classBody(n.def) + ")()";
            fn.hoist.add(id);
        } else acc = cls(c);
        String key;
        List<String> a;
        if (n.constructor instanceof MethodSymbol m && !bad(m) && m.type != null) {
            key = lib(m) ? "new$" + m.params().size() : key(m);
            a = args(m, null, n.args, n.varargsElement, lib(m));
            if (n.encl != null && n.def != null) a = args(m, null, n.args.size() == m.params().size() ? n.args : n.args.prepend(n.encl), n.varargsElement, lib(m));
        } else {
            key = "new$" + n.args.size();
            String l = loose(n.args);
            return lib(c) ? "$.nl(" + acc + ", " + l + ")" : "$.nw(" + acc + ", " + quote(key) + ", " + l + ", null)";
        }
        String all = "[" + String.join(", ", a) + "]";
        if (lib(c)) return "$.nl(" + acc + ", " + all + ")";
        String o = "null";
        if (c.hasOuterInstance()) o = n.encl != null && n.def == null ? "$.nn(" + e(n.encl) + ")" : fn.isStatic ? "null" : c.owner.kind == Kinds.Kind.TYP && n.def == null ? outer(c.owner.enclClass()) : local.containsKey(c) && n.def == null ? outer(c.owner.enclClass()) : "this";
        return "$.nw(" + acc + ", " + quote(key) + ", " + all + ", " + o + (o.equals("null") ? "" : ", " + quote(outerField(c))) + ")";
    }

    String array(JCNewArray n, Type.ArrayType t) {
        if (t == null) return "$.missing(\"an array of a type that is missing\")";
        if (n.elems != null) {
            List<String> r = new ArrayList<>();
            for (JCExpression x : n.elems) r.add(to(x, t.elemtype));
            return "$.al(" + quote(tag(t.elemtype)) + ", [" + String.join(", ", r) + "])";
        }
        List<String> dims = new ArrayList<>();
        for (JCExpression x : n.dims) dims.add(to(x, syms.intType));
        return "$.na(" + quote(tag(t.elemtype)) + ", [" + String.join(", ", dims) + "])";
    }

    /** What a lambda's interface asks for: its method, or null when the interface is missing. */
    MethodSymbol descriptor(Type target) {
        if (target == null || target.isErroneous() || kind(target) != 'L') return null;
        try {
            Symbol s = types.findDescriptorSymbol(target.isCompound() ? types.interfaces(target).head.tsym : target.tsym);
            return s instanceof MethodSymbol m ? m : null;
        } catch (RuntimeException e) {
            return null;
        }
    }

    String functional(Type target, MethodSymbol d, String f) {
        return d == null ? "$.fn(null, null, " + f + ")" : "$.fn(" + cls(target.isCompound() ? types.interfaces(target).head : target) + ", " + quote(key(d)) + ", " + f + ")";
    }

    String lambda(JCLambda l) {
        MethodSymbol d = descriptor(l.target);
        boolean boxed = d == null || lib(root(d));
        Type ret = d == null ? null : d.type.getReturnType();
        if (d != null && kind(ret) == 'L') {
            try {
                Type r = types.findDescriptorType(l.target).getReturnType();
                if (r != null) ret = r;
            } catch (RuntimeException e) { /* the declared one */ }
        }
        List<String> params = new ArrayList<>();
        Type back = ret;
        String text = function(fn.isStatic, back, boxed, () -> {
            for (JCVariableDecl v : l.params) {
                String n = declare(v);
                params.add(n);
                Type t = v.sym == null ? v.type : v.sym.type;
                if (boxed && tagged(t)) w(n + " = $.ub(" + n + ");");
            }
            if (l.body instanceof JCExpression x) {
                if (back != null && kind(back) == 'V') w(effect(x) + ";");
                else {
                    String r = to(x, back);
                    w("return " + (boxed && back != null && tagged(back) ? box(r, kind(back)) : r) + ";");
                }
            } else for (JCStatement s : ((JCBlock) l.body).stats) stat(s);
        });
        return functional(l.target, d, "(" + String.join(", ", params) + ") => {\n" + text + "  ".repeat(ind) + "}");
    }

    String reference(JCMemberReference r) {
        MethodSymbol d = descriptor(r.target);
        String n = r.name.toString();
        if (d == null || !(r.sym instanceof MethodSymbol m) || bad(r.sym)) {
            if (n.equals("<init>") && r.expr.type != null && r.expr.type.hasTag(TypeTag.ARRAY) && d != null)
                return functional(r.target, d, "(n) => $.na(" + quote(tag(((Type.ArrayType) r.expr.type).elemtype)) + ", [n])");
            boolean type = typeName(r.expr) || r.expr instanceof JCTypeApply || bad(TreeInfo.symbol(r.expr)) && path(r.expr) && !valued(r.expr);
            String on = type ? bad(TreeInfo.symbol(r.expr)) || r.expr.type == null || r.expr.type.isErroneous() ? miss("" + r.expr) : cls(r.expr.type) : e(r.expr);
            return functional(r.target, d, "$.ref(" + on + ", " + quote(n) + ", " + type + ")");
        }
        boolean boxed = lib(root(d)), to = lib(root(m));
        Type dt = types.findDescriptorType(r.target);
        if (n.equals("<init>") && r.expr.type.hasTag(TypeTag.ARRAY)) return functional(r.target, d, "(n) => $.na(" + quote(tag(((Type.ArrayType) r.expr.type).elemtype)) + ", [n])");
        List<String> ps = new ArrayList<>();
        List<Type> ts = new ArrayList<>();
        int i = 0;
        for (Type t : dt.getParameterTypes()) {
            Type declared = d.params().get(i).type;
            ps.add("a" + i++);
            ts.add(boxed && tagged(declared) ? types.boxedClass(declared).type : prim(kind(declared)) ? declared : t);
        }
        int at = 0;
        String recv = null;
        boolean sup = r.expr instanceof JCIdent x && x.name.contentEquals("super");
        String bound = null;
        if (r.kind == JCMemberReference.ReferenceKind.UNBOUND) recv = ps.get(at++);
        else if (!m.isStatic() && !m.isConstructor() && !sup) {
            bound = "$.nn(" + to(r.expr, null) + ")";
            recv = "$b";
        }
        List<String> a = new ArrayList<>();
        int np = m.params().size();
        boolean var = r.varargsElement != null;
        for (int k = 0; k < (var ? np - 1 : np); k++) {
            Type p = m.params().get(k).type;
            String v = at < ps.size() ? conv(ps.get(at), ts.get(at), p) : "null";
            at++;
            a.add(to && tagged(p) ? box(v, kind(p)) : v);
        }
        if (var) {
            Type elem = ((Type.ArrayType) types.erasure(m.params().get(np - 1).type)).elemtype;
            List<String> rest = new ArrayList<>();
            for (; at < ps.size(); at++) rest.add(conv(ps.get(at), ts.get(at), elem));
            a.add("$.al(" + quote(tag(elem)) + ", [" + String.join(", ", rest) + "])");
        }
        String x;
        Type res;
        if (m.isConstructor()) {
            ClassSymbol c = (ClassSymbol) m.owner;
            res = c.type;
            x = lib(c) ? "$.nl(" + cls(c) + ", [" + String.join(", ", a) + "])" : "$.nw(" + cls(c) + ", " + quote(key(m)) + ", [" + String.join(", ", a) + "], "
                + (c.hasOuterInstance() && !fn.isStatic ? outer(c.owner.enclClass()) + ", " + quote(outerField(c)) : "null") + ")";
        } else {
            x = invoke(m, recv, a, sup);
            res = m.type.getReturnType();
        }
        Type want = d.type.getReturnType();
        if (kind(want) != 'V' && kind(res) != 'V') {
            Type real = prim(kind(want)) ? want : dt.getReturnType();
            Type unboxed = kind(real) == 'L' && prim(kind(res)) ? types.unboxedType(real) : null;
            if (unboxed != null && prim(kind(unboxed))) {
                x = num(x, kind(res), kind(unboxed));
                res = unboxed;
            }
            x = conv(x, res, want);
            if (boxed && tagged(want)) x = box(x, kind(want));
        }
        String f = "(" + String.join(", ", ps) + ") => " + x;
        return functional(r.target, d, bound == null ? f : "(($b) => " + f + ")(" + bound + ")");
    }
}

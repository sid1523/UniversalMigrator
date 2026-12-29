import com.sun.tools.javac.api.*;
import com.sun.tools.javac.code.*;
import com.sun.tools.javac.code.Symbol.*;
import com.sun.tools.javac.main.JavaCompiler;
import com.sun.tools.javac.tree.JCTree.*;
import com.sun.tools.javac.util.Context;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import javax.tools.*;

/**
 * Whole-program Java to C# translator. Arguments, one per line in the file named by args[0]:
 * jdk DIR, override FILE, source FILE, library FILE, classpath PATH, main CLASS, out DIR, keep SPEC.
 */
public final class Translator {
    /** The character sets of this JDK, for the runtime's Charset. One with a byte per character comes with its table, read from the JDK; the others only by name. */
    static String charsets() throws IOException {
        StringBuilder all = new StringBuilder(); for (int c = 0; c < 65536; c++) if (!Character.isSurrogate((char) c)) all.append((char) c);
        String text = all.toString(), pair = "\ud83d\ude00"; byte[] every = new byte[256]; for (int i = 0; i < 256; i++) every[i] = (byte) i;
        StringJoiner rows = new StringJoiner(", ");
        for (java.nio.charset.Charset c : java.nio.charset.Charset.availableCharsets().values()) {
            String old = c.name(); try (InputStreamReader r = new InputStreamReader(new ByteArrayInputStream(new byte[0]), c)) { old = r.getEncoding(); }
            StringBuilder row = new StringBuilder(c.name()).append('\t').append(old).append('\t').append(String.join(" ", c.aliases()));
            byte[] none = c.canEncode() ? c.newEncoder().replacement() : new byte[0]; String read = new String(every, c); byte[] written = none.length == 1 && read.length() == 256 ? text.getBytes(c) : new byte[0];
            if (written.length == text.length() && Arrays.equals((pair + "a" + pair.charAt(0)).getBytes(c), new byte[] {none[0], "a".getBytes(c)[0], none[0]})) {
                byte[] back = new byte[65536]; Arrays.fill(back, none[0]); for (int i = 255; i >= 0; i--) if (read.charAt(i) != '\ufffd') back[read.charAt(i)] = (byte) i;
                int low = 0; while (low < 256 && read.charAt(low) == low) low++;
                row.append('\t').append(none[0] & 255).append('\t').append(low).append('\t').append(read, low, 256);
                for (int i = 0; i < written.length; i++) if (written[i] != back[text.charAt(i)]) row.append(text.charAt(i)).append((char) (written[i] & 255));
            }
            rows.add(Emitter.quote(row.toString()));
        }
        return rows.toString();
    }
    private static volatile String CACHED_CHARSETS;
    private static volatile String CACHED_PROPERTIES;

    static String cachedCharsets() throws IOException {
        String s = CACHED_CHARSETS;
        if (s == null) {
            s = charsets();
            CACHED_CHARSETS = s;
        }
        return s;
    }

    static String cachedProperties() {
        String s = CACHED_PROPERTIES;
        if (s == null) {
            StringBuilder values = new StringBuilder();
            for (String n : new TreeSet<>(System.getProperties().stringPropertyNames()))
                if (n.matches("java\\.(class\\.version|runtime\\..*|specification\\..*|vendor.*|version.*|vm\\.(info|name|specification\\..*|vendor|version))|jdk\\.debug|sun\\.(io\\.unicode\\.encoding|java\\.launcher|management\\.compiler)"))
                    values.append(n).append('=').append(n.equals("java.vm.info") ? "mixed mode, sharing" : System.getProperty(n)).append('\n');
            s = Emitter.quote(values.toString());
            CACHED_PROPERTIES = s;
        }
        return s;
    }

    static String jsonStringField(String obj, String field) {
        int n = obj.length(), i = 0;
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
                int depth = 0;
                while (i < n) {
                    char ch = obj.charAt(i);
                    if (ch == '"') {
                        pos[0] = i;
                        if (readJsonString(obj, pos) == null) return null;
                        i = pos[0];
                        continue;
                    }
                    if (ch == '{' || ch == '[') depth++;
                    else if (ch == '}' || ch == ']') { if (depth == 0) break; depth--; }
                    else if (ch == ',' && depth == 0) break;
                    i++;
                }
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
            if (c == '"') { pos[0] = i; return sb.toString(); }
            if (c != '\\') { sb.append(c); continue; }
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
        System.setOut(System.err);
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

    public static void main(String[] args) throws Exception {
        if (args.length > 0 && "--server".equals(args[0])) {
            Throwable[] fail = {null};
            Thread t = new Thread(null, () -> { try { runServer(); } catch (Throwable e) { fail[0] = e; } }, "umig-server", 1L << 29);
            t.start();
            t.join();
            if (fail[0] != null) { fail[0].printStackTrace(); System.exit(3); }
            return;
        }
        int[] rc = {2}; Throwable[] fail = {null};
        Thread t = new Thread(null, () -> { try { rc[0] = run(Files.readAllLines(Path.of(args[0]), StandardCharsets.UTF_8)); } catch (Throwable e) { fail[0] = e; } }, "umig", 1L << 29);
        t.start();
        if (System.getenv("UMIG_PROFILE") != null) {   // where translation time goes, by sampling
            Map<String, Integer> self = new HashMap<>(), all = new HashMap<>(); int n = 0;
            while (t.isAlive()) {
                Thread.sleep(5); StackTraceElement[] st = t.getStackTrace(); if (st.length == 0) continue; n++;
                self.merge(st[0].getClassName() + "." + st[0].getMethodName(), 1, Integer::sum); Set<String> seen = new HashSet<>();
                for (StackTraceElement e : st) if (seen.add(e.getClassName() + "." + e.getMethodName())) all.merge(e.getClassName() + "." + e.getMethodName(), 1, Integer::sum);
            }
            for (var m : List.of(self, all)) { System.err.println("-- samples " + n); m.entrySet().stream().sorted((a, b) -> b.getValue() - a.getValue()).limit(m == self ? 14 : 60).forEach(e -> System.err.println(e.getValue() + " " + e.getKey())); }
        }
        t.join();
        if (fail[0] != null) { fail[0].printStackTrace(); System.exit(3); }
        System.exit(rc[0]);
    }
    static String json(String s) {
        StringBuilder b = new StringBuilder("\"");
        for (char c : s.toCharArray()) b.append(c == '"' || c == '\\' ? "\\" + c : c < 32 ? String.format("\\u%04x", (int) c) : String.valueOf(c));
        return b.append('"').toString();
    }
    static String strings(Collection<String> xs) { StringJoiner j = new StringJoiner(",", "[", "]"); for (String x : xs) j.add(json(x)); return j.toString(); }

    static int run(List<String> lines) throws Exception {
        String jdk = null, trace = null, main = null, out = null, cp = ""; boolean idiomatic = false; List<Path> overrides = new ArrayList<>(); List<String> sources = new ArrayList<>(), libraries = new ArrayList<>(), keep = new ArrayList<>(), trail = new ArrayList<>(), accepted = new ArrayList<>();
        for (String l : lines) {
            int k = l.indexOf(' '); if (k < 0) continue; String v = l.substring(k + 1);
            switch (l.substring(0, k)) {
                case "jdk" -> jdk = v; case "main" -> main = v; case "trace" -> trace = v; case "out" -> out = v; case "classpath" -> cp = v; case "keep" -> keep.add(v); case "trail" -> trail.add(v); case "accept" -> accepted.add(v);
                case "override" -> overrides.add(Path.of(v)); case "source" -> sources.add(v); case "library" -> libraries.add(v);
                case "idiomatic" -> idiomatic = Boolean.parseBoolean(v);
                default -> throw new IllegalArgumentException(l);
            }
        }
        long start = System.nanoTime(); Path dir = Path.of(out);
        JavacTool tool = JavacTool.create();
        try (StandardJavaFileManager fm = tool.getStandardFileManager(null, Locale.ROOT, StandardCharsets.UTF_8)) {
        List<String> diagnostics = new ArrayList<>(); boolean[] userError = {false}; Set<String> own = new HashSet<>(); for (String s : sources) own.add(Path.of(s).toAbsolutePath().normalize().toString());
        DiagnosticListener<JavaFileObject> listener = d -> {
            if (d.getKind() != Diagnostic.Kind.ERROR || d.getSource() == null) return;
            if (own.contains(Path.of(d.getSource().getName()).toAbsolutePath().normalize().toString())) { userError[0] = true; diagnostics.add(d.getSource().getName().replace('\\', '/') + ":" + d.getLineNumber() + ": " + d.getMessage(Locale.ROOT)); }
        };
        List<String> all = new ArrayList<>(sources); all.addAll(libraries);
        List<String> options = new ArrayList<>(List.of("-proc:none", "-implicit:none", "-Xprefer:source", "-Xmaxerrs", "100000", "-Xlint:none", "-classpath", cp));
        try (var jars = Files.list(Path.of(jdk))) { for (Path p : jars.filter(f -> f.toString().endsWith(".jar")).sorted().toList()) { String n = p.getFileName().toString(); options.add("--patch-module"); options.add(n.substring(0, n.length() - 4) + "=" + p); } }
        JavacTaskImpl task = (JavacTaskImpl) tool.getTask(null, fm, listener, options, null, fm.getJavaFileObjectsFromStrings(all));
        Context context = task.getContext(); JavaCompiler compiler = JavaCompiler.instance(context); compiler.keepComments = true;
        List<JCCompilationUnit> units = new ArrayList<>(); for (var u : task.parse()) units.add((JCCompilationUnit) u);
        compiler.keepComments = false;   // only the program's own comments are copied; those of the JDK are a quarter of the work
        task.enter();
        World w = new World(context, Overrides.load(overrides)); Emitter e = new Emitter(w); e.idiomatic = idiomatic; w.accepted.addAll(accepted); w.serialIds = new SerialIds(all, cp);
        String blamePath = System.getenv("UMIG_BLAME");
        w.blameEnabled = blamePath != null && !blamePath.isBlank();
        List<ClassSymbol> tops = new ArrayList<>();
        for (JCCompilationUnit u : units) if (own.contains(Path.of(u.sourcefile.getName()).toAbsolutePath().normalize().toString()))
            for (var d : u.defs) if (d instanceof JCClassDecl c && c.sym != null) { w.user.add(c.sym); tops.add(c.sym); }
        for (ClassSymbol c : tops) w.tree(c);
        StringBuilder report = new StringBuilder("{\n");
        Files.createDirectories(dir);
        if (userError[0]) { report.append("\"status\":\"source_error\",\"errors\":").append(strings(new TreeSet<>(diagnostics))).append("}\n"); Files.writeString(dir.resolve("report.json"), report); return 2; }

        // Class.forName may say "not found" only for names that neither the JDK nor this program has
        TreeSet<String> compiled = new TreeSet<>(); for (JCCompilationUnit u : units) for (var d : u.defs) if (d instanceof JCClassDecl c && c.sym != null) named(c, compiled);
        Overrides.Section reflect = w.overrides.natives.get("java.lang.Class"); String known = reflect.text.toString().replace("$CLASSES$", cp.isBlank() ? String.join(" ", compiled) : "*"); reflect.text.setLength(0); reflect.text.append(known);
        Overrides.Section sets = w.overrides.natives.get("java.nio.charset.Charset"); String charsets = sets.text.toString().replace("\"$CHARSETS$\"", cachedCharsets()); sets.text.setLength(0); sets.text.append(charsets);
        // properties that describe Java itself, not the machine or the run
        Overrides.Section system = w.overrides.natives.get("java.lang.System");
        String filled = system.text.toString().replace("\"$PROPERTIES$\"", cachedProperties()); system.text.setLength(0); system.text.append(filled);

        w.withBlameNode("R:builtin:java.lang.String", () -> w.useNamed("java.lang.String", "keep"));
        for (String r : w.overrides.roots) w.withBlameNode("R:override-root:" + r, () -> w.useNamed(r, "keep"));
        for (String r : keep) w.withBlameNode("R:keep:" + r, () -> w.useNamed(r, "keep"));
        if (main != null) {
            String mainClass = main;
            w.withBlameNode("R:main:" + mainClass, () -> { w.useNamed("umig.Program", "keep"); w.useNamed(mainClass + "#main(java.lang.String[])", "keep"); });
        }
        w.traced = trace != null; if (w.traced) w.withBlameNode("R:trace", () -> w.useNamed("umig.Trace", "keep"));
        Deque<ClassSymbol> todo = new ArrayDeque<>(tops);
        while (!todo.isEmpty()) { ClassSymbol c = todo.poll(); w.instantiateUser(c); for (Symbol s : c.members().getSymbols()) if (s instanceof ClassSymbol k) todo.add(k); }
        w.drain(); long scanned = System.nanoTime(); w.freeze();

        if (!trail.isEmpty()) {
            Map<String, Integer> packages = new TreeMap<>(); for (ClassSymbol c : w.live) packages.merge(c.packge().fullname.toString(), 1, Integer::sum);
            System.err.println(packages);
            for (String t : trail) { int n = 0; for (ClassSymbol c : w.live) if (World.flat(c).startsWith(t) && n++ < 2) System.err.println("TRAIL " + w.trail(c)); }
        }
        Map<String, String> files = new TreeMap<>(); int userTypes = 0, jdkTypes = 0;
        List<ClassSymbol> emitted = w.errors.isEmpty() ? new ArrayList<>(w.live) : List.of();   // rejected: the reasons are complete
        Set<Symbol> known1 = new HashSet<>(w.crossPrivate); known1.addAll(e.dispatchers); int failed1 = e.failures.size();
        for (ClassSymbol c : emitted) {
            if (w.isUser(c)) userTypes++; else jdkTypes++;
            if (c.owner.kind != Kinds.Kind.PCK) continue;
            boolean user = w.isUser(c), lib = !user && w.units.get(c) != null && libraries.contains(w.units.get(c).sourcefile.getName());
            files.put((user ? "src/" : lib ? "lib/" : "jdk/") + World.flat(c).replace('.', '/') + ".cs", e.file(c));
        }
        // What emission itself found out about a member changes the file that declares it, and only that one: write it again.
        Set<ClassSymbol> stale = new HashSet<>(); boolean everything = idiomatic || e.failures.size() != failed1;
        for (Set<? extends Symbol> found : List.of(w.crossPrivate, e.dispatchers)) for (Symbol s : found) if (!known1.contains(s)) stale.add(s.outermostClass());
        e.idiomaticCounts.clear();
        for (ClassSymbol c : emitted) if (c.owner.kind == Kinds.Kind.PCK && (everything || stale.contains(c))) {
            boolean user = w.isUser(c), lib = !user && w.units.get(c) != null && libraries.contains(w.units.get(c).sourcefile.getName());
            files.put((user ? "src/" : lib ? "lib/" : "jdk/") + World.flat(c).replace('.', '/') + ".cs", e.file(c));
        }
        for (String k : w.sections) if (k.startsWith("native umig.") && !k.equals("native umig.Program")) files.put("jdk/" + k.substring(7) + ".cs", w.overrides.natives.get(k.substring(7)).text.toString());
        if (main != null) files.put("Program.cs", w.overrides.natives.get("umig.Program").text.toString().replace("$MAIN$", Emitter.ns(main).replace('$', '.'))
            .replace("1 << 28", e.observed.getOrDefault("stack", false) ? "1 << 24" : "1 << 28"));   // the CLR takes minutes to unwind the frames of a larger one
        if (w.errors.isEmpty()) for (var f : files.entrySet()) { Path p = dir.resolve(f.getKey()); Files.createDirectories(p.getParent()); Files.writeString(p, f.getValue()); }
        if (trace != null) { StringBuilder b = new StringBuilder(); for (String c : w.tracedClasses) b.append("C ").append(c).append('\n'); for (String m : w.tracedMethods) b.append("M ").append(m).append('\n'); Files.writeString(Path.of(trace), b); }
        int um = 0, jm = 0; for (MethodSymbol m : w.reached) if (w.isUser(m)) um++; else jm++;
        long lines1 = 0, lines2 = 0; for (var f : files.entrySet()) { long n = f.getValue().lines().count(); if (f.getKey().startsWith("src/")) lines1 += n; else lines2 += n; }
        report.append("\"status\":").append(json(w.errors.isEmpty() ? "translated" : "rejected")).append(",\n\"errors\":").append(strings(new TreeSet<>(w.errors)))
            .append(",\n\"traps\":{"); boolean first = true;
        for (var t : new TreeMap<>(w.traps).entrySet()) { report.append(first ? "\n" : ",\n").append(json(t.getKey())).append(":").append(json(t.getValue())); first = false; }
        report.append("}");
        if (idiomatic) {
            report.append(",\n\"idiomatic_counts\":{"); boolean f2 = true;
            for (var ic : new TreeMap<>(e.idiomaticCounts).entrySet()) { report.append(f2 ? "" : ",").append(json(ic.getKey())).append(":").append(ic.getValue()); f2 = false; }
            report.append("}");
        }
        report.append(",\n\"files\":").append(strings(files.keySet())).append(",\n\"counts\":{\"user_types\":").append(userTypes).append(",\"user_methods\":").append(um).append(",\"user_lines\":").append(lines1)
            .append(",\"runtime_types\":").append(jdkTypes).append(",\"runtime_methods\":").append(jm).append(",\"runtime_lines\":").append(lines2).append("}\n}\n");
        Files.writeString(dir.resolve("report.json"), report);
        String timings = "{\n\"again\":" + stale.size() + ",\"ms\":{\"scan\":" + ((scanned - start) / 1_000_000) + ",\"total\":" + ((System.nanoTime() - start) / 1_000_000) + "}\n}\n";
        Files.writeString(dir.resolve("timings.json"), timings);
        if (w.blameEnabled) writeBlame(Path.of(blamePath), w, files, userTypes, um, lines1, jdkTypes, jm, lines2);
        return w.errors.isEmpty() ? 0 : 1;
        }
    }
    static void writeBlame(Path out, World w, Map<String, String> files, int userTypes, int userMethods, long userLines, int runtimeTypes, int runtimeMethods, long runtimeLines) throws IOException {
        Map<String, Integer> methodsByClass = new TreeMap<>();
        for (MethodSymbol m : w.reached) {
            ClassSymbol owner = m.owner instanceof ClassSymbol c ? c.outermostClass() : null;
            if (owner != null) methodsByClass.merge(World.flat(owner), 1, Integer::sum);
        }
        Map<String, Integer> methodsByExactClass = new TreeMap<>();
        for (MethodSymbol m : w.reached) {
            if (m.owner instanceof ClassSymbol c) methodsByExactClass.merge(World.flat(c), 1, Integer::sum);
        }
        Map<String, long[]> pkgStats = new TreeMap<>(); // [files, lines, methods]
        List<Map.Entry<String, Long>> fileEntries = new ArrayList<>();
        Map<String, String> fileToClass = new TreeMap<>();
        for (var f : files.entrySet()) {
            String path = f.getKey();
            long n = f.getValue().lines().count();
            fileEntries.add(Map.entry(path, n));
            if (path.startsWith("jdk/") && path.endsWith(".cs")) {
                String cls = path.substring(4, path.length() - 3).replace('/', '.');
                fileToClass.put(path, cls);
                int dot = cls.lastIndexOf('.');
                String pkg = dot < 0 ? "<default>" : cls.substring(0, dot);
                long[] st = pkgStats.computeIfAbsent(pkg, k -> new long[3]);
                st[0]++; st[1] += n; st[2] += methodsByClass.getOrDefault(cls, 0);
            }
        }
        Map<String, Integer> typesByPkg = new TreeMap<>();
        for (ClassSymbol c : w.live) if (!w.isUser(c)) {
            String pkg = c.packge().fullname.toString();
            if (pkg.isEmpty()) pkg = "<default>";
            typesByPkg.merge(pkg, 1, Integer::sum);
        }
        fileEntries.sort((a, b) -> {
            int cmp = Long.compare(b.getValue(), a.getValue());
            return cmp != 0 ? cmp : a.getKey().compareTo(b.getKey());
        });
        List<Map.Entry<String, long[]>> pkgEntries = new ArrayList<>(pkgStats.entrySet());
        pkgEntries.sort((a, b) -> {
            int cmp = Long.compare(b.getValue()[1], a.getValue()[1]);
            return cmp != 0 ? cmp : a.getKey().compareTo(b.getKey());
        });

        StringBuilder sb = new StringBuilder("{\n\"version\":1,\n\"counts\":{\"user_types\":")
            .append(userTypes).append(",\"user_methods\":").append(userMethods).append(",\"user_lines\":").append(userLines)
            .append(",\"runtime_types\":").append(runtimeTypes).append(",\"runtime_methods\":").append(runtimeMethods).append(",\"runtime_lines\":").append(runtimeLines)
            .append("},\n\"edge_kind_counts\":{");
        boolean first = true;
        for (var e : w.edgeKindCounts.entrySet()) {
            sb.append(first ? "" : ",").append(json(e.getKey())).append(":").append(e.getValue());
            first = false;
        }
        sb.append("},\n\"reflection_triggers\":{");
        first = true;
        for (var e : w.reflectionTriggers.entrySet()) {
            sb.append(first ? "\n" : ",\n").append("  ").append(json(e.getKey())).append(":{\"from\":").append(json(e.getValue().from()))
                .append(",\"trigger\":").append(json(e.getValue().kind()))
                .append(",\"chain\":").append(strings(w.blameChain("T:" + e.getKey(), 20))).append("}");
            first = false;
        }
        sb.append("\n},\n\"packages\":[");
        first = true;
        for (var e : pkgEntries) {
            String pkg = e.getKey(); long[] st = e.getValue();
            sb.append(first ? "\n" : ",\n").append("  {\"package\":").append(json(pkg))
                .append(",\"files\":").append(st[0])
                .append(",\"types\":").append(typesByPkg.getOrDefault(pkg, 0))
                .append(",\"methods\":").append(st[2])
                .append(",\"lines\":").append(st[1]).append("}");
            first = false;
        }
        sb.append("\n],\n\"top_files\":[");
        first = true;
        int limit = 0;
        for (var e : fileEntries) {
            if (!e.getKey().startsWith("jdk/")) continue;
            if (limit++ >= 40) break;
            String cls = fileToClass.getOrDefault(e.getKey(), "");
            String node = cls.startsWith("umig.") ? "S:native " + cls : "C:" + cls;
            sb.append(first ? "\n" : ",\n").append("  {\"file\":").append(json(e.getKey()))
                .append(",\"class\":").append(json(cls))
                .append(",\"lines\":").append(e.getValue())
                .append(",\"methods\":").append(methodsByClass.getOrDefault(cls, 0))
                .append(",\"blame_chain\":").append(strings(w.blameChain(node, 20))).append("}");
            first = false;
        }
        sb.append("\n],\n\"blame\":{");
        first = true;
        for (var e : w.blame.entrySet()) {
            sb.append(first ? "\n" : ",\n").append("  ").append(json(e.getKey()))
                .append(":{\"from\":").append(json(e.getValue().from()))
                .append(",\"kind\":").append(json(e.getValue().kind())).append("}");
            first = false;
        }
        sb.append("\n}\n}\n");
        if (out.getParent() != null) Files.createDirectories(out.getParent());
        Files.writeString(out, sb.toString(), StandardCharsets.UTF_8);
    }
    /** A class and its member classes; javac numbers the local ones later. */
    static void named(JCClassDecl c, Set<String> all) { all.add(World.flat(c.sym)); for (var t : c.defs) if (t instanceof JCClassDecl m && m.sym != null) named(m, all); }
}

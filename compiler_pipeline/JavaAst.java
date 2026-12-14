import java.io.*;
import java.net.URI;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.charset.StandardCharsets;
import java.util.*;
import javax.tools.*;
import javax.lang.model.element.Element;
import javax.lang.model.element.ExecutableElement;
import javax.lang.model.type.TypeMirror;
import com.sun.source.tree.*;
import com.sun.source.util.*;

class JavaAst {
    static String encode(String s) {
        return Base64.getEncoder().encodeToString(s.getBytes(StandardCharsets.UTF_8));
    }
    static String decode(String s) {
        return new String(Base64.getDecoder().decode(s), StandardCharsets.UTF_8);
    }
    static int analyzeOne(JavaCompiler compiler, String filePath, String classPath, boolean sourceText, List<String> out, StringBuilder err) throws Exception {
        DiagnosticCollector<JavaFileObject> diagnostics = new DiagnosticCollector<>();
        try (StandardJavaFileManager files = compiler.getStandardFileManager(diagnostics, Locale.ROOT, StandardCharsets.UTF_8)) {
            Iterable<? extends JavaFileObject> sources = files.getJavaFileObjectsFromStrings(List.of(filePath));
            if (sourceText) {
                String source = Files.readString(Path.of(filePath), StandardCharsets.UTF_8);
                sources = List.of(new SimpleJavaFileObject(URI.create("string:///Source.java"), JavaFileObject.Kind.SOURCE) {
                    @Override public CharSequence getCharContent(boolean ignoreEncodingErrors) { return source; }
                    @Override public boolean isNameCompatible(String name, JavaFileObject.Kind kind) {
                        return kind == JavaFileObject.Kind.SOURCE;
                    }
                });
            }
            JavacTask task = (JavacTask) compiler.getTask(null, files, diagnostics,
                List.of("-proc:none", "-implicit:none", "-classpath", classPath, "-sourcepath", classPath), null,
                sources);
            List<CompilationUnitTree> units = new ArrayList<>();
            task.parse().forEach(units::add);
            task.analyze();
            boolean hasError = false;
            for (Diagnostic<?> d : diagnostics.getDiagnostics()) {
                if (d.getKind() == Diagnostic.Kind.ERROR) {
                    hasError = true;
                    err.append(d.getLineNumber()).append(": ").append(d.getMessage(Locale.ROOT)).append('\n');
                }
            }
            if (hasError) return 2;
            Trees trees = Trees.instance(task);
            for (CompilationUnitTree unit : units) {
                new TreePathScanner<Void,Void>() {
                    int nextId = 0;
                    int parent = -1;

                    @Override public Void scan(Tree tree, Void unused) {
                        if (tree == null) return null;
                        TreePath path = tree == unit ? new TreePath(unit) : new TreePath(getCurrentPath(), tree);
                        TypeMirror type = trees.getTypeMirror(path);
                        long begin = trees.getSourcePositions().getStartPosition(unit, tree);
                        long end = trees.getSourcePositions().getEndPosition(unit, tree);
                        int previous = parent;
                        if (begin >= 0 && end >= begin) {
                            String name = "";
                            if (tree instanceof IdentifierTree id) name = id.getName().toString();
                            else if (tree instanceof MemberSelectTree member) name = member.getIdentifier().toString();
                            else if (tree instanceof VariableTree variable) name = variable.getName().toString();
                            else if (tree instanceof MethodTree method) name = method.getName().toString();
                            else if (tree instanceof ClassTree clazz) name = clazz.getSimpleName().toString();

                            Element element = trees.getElement(path);
                            String binding = element == null ? "" : element.getKind().name();
                            String signature = element instanceof ExecutableElement executable
                                ? executable.getEnclosingElement() + "#" + executable.getSimpleName() + executable.asType()
                                : "";
                            String literal = tree instanceof LiteralTree value ? String.valueOf(value.getValue()) : "";
                            String selectedType = tree instanceof MethodInvocationTree call
                                ? Objects.toString(trees.getTypeMirror(new TreePath(path, call.getMethodSelect())), "") : "";
                            ModifiersTree modifiers = tree instanceof ClassTree clazz ? clazz.getModifiers()
                                : tree instanceof MethodTree method ? method.getModifiers()
                                : tree instanceof VariableTree variable ? variable.getModifiers() : null;
                            String flags = modifiers == null ? "" : modifiers.getFlags().toString();
                            int id = nextId++;
                            out.add(tree.getKind() + "\t" + begin + "\t" + end + "\t"
                                + encode(Objects.toString(type, "")) + "\t" + id + "\t" + parent
                                + "\t" + encode(name) + "\t" + encode(literal) + "\t" + encode(binding)
                                + "\t" + encode(signature) + "\t" + encode(selectedType) + "\t" + encode(flags));
                            parent = id;
                        }
                        try { return super.scan(tree, unused); }
                        finally { parent = previous; }
                    }
                }.scan(unit, null);
            }
            return 0;
        }
    }
    public static void main(String[] args) throws Exception {
        JavaCompiler compiler = ToolProvider.getSystemJavaCompiler();
        if (compiler == null) throw new IllegalStateException("JDK required");
        if (args.length == 1 && args[0].equals("--server")) {
            BufferedReader reader = new BufferedReader(new InputStreamReader(System.in, StandardCharsets.UTF_8));
            BufferedWriter writer = new BufferedWriter(new OutputStreamWriter(System.out, StandardCharsets.UTF_8));
            String line;
            while ((line = reader.readLine()) != null) {
                String[] parts = line.split("\t", -1);
                if (parts.length != 3) {
                    writer.write("ERR\t" + encode("invalid request") + "\n");
                    writer.flush();
                    continue;
                }
                List<String> out = new ArrayList<>();
                StringBuilder err = new StringBuilder();
                try {
                    int rc = analyzeOne(compiler, decode(parts[0]), decode(parts[1]), parts[2].equals("1"), out, err);
                    if (rc != 0) {
                        writer.write("ERR\t" + encode(err.toString()) + "\n");
                    } else {
                        writer.write("OK\t" + out.size() + "\n");
                        for (String row : out) {
                            writer.write(row);
                            writer.write('\n');
                        }
                    }
                } catch (Throwable t) {
                    writer.write("ERR\t" + encode(String.valueOf(t)) + "\n");
                }
                writer.flush();
            }
            return;
        }
        List<String> out = new ArrayList<>();
        StringBuilder err = new StringBuilder();
        int rc = analyzeOne(compiler, args[0], args[1], args.length == 3 && args[2].equals("--source-text"), out, err);
        if (err.length() > 0) System.err.print(err);
        if (rc != 0) System.exit(rc);
        for (String row : out) System.out.println(row);
    }
}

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
    public static void main(String[] args) throws Exception {
        JavaCompiler compiler = ToolProvider.getSystemJavaCompiler();
        if (compiler == null) throw new IllegalStateException("JDK required");
        DiagnosticCollector<JavaFileObject> diagnostics = new DiagnosticCollector<>();
        try (StandardJavaFileManager files = compiler.getStandardFileManager(diagnostics, Locale.ROOT, StandardCharsets.UTF_8)) {
            Iterable<? extends JavaFileObject> sources = files.getJavaFileObjectsFromStrings(List.of(args[0]));
            if (args.length == 3 && args[2].equals("--source-text")) {
                String source = Files.readString(Path.of(args[0]), StandardCharsets.UTF_8);
                sources = List.of(new SimpleJavaFileObject(URI.create("string:///Source.java"), JavaFileObject.Kind.SOURCE) {
                    @Override public CharSequence getCharContent(boolean ignoreEncodingErrors) { return source; }
                    @Override public boolean isNameCompatible(String name, JavaFileObject.Kind kind) {
                        return kind == JavaFileObject.Kind.SOURCE;
                    }
                });
            }
            JavacTask task = (JavacTask) compiler.getTask(null, files, diagnostics,
                List.of("-proc:none", "-implicit:none", "-classpath", args[1], "-sourcepath", args[1]), null,
                sources);
            List<CompilationUnitTree> units = new ArrayList<>();
            task.parse().forEach(units::add);
            task.analyze();
            for (Diagnostic<?> d : diagnostics.getDiagnostics()) {
                if (d.getKind() == Diagnostic.Kind.ERROR) {
                    System.err.println(d.getLineNumber() + ": " + d.getMessage(Locale.ROOT));
                }
            }
            if (diagnostics.getDiagnostics().stream().anyMatch(d -> d.getKind() == Diagnostic.Kind.ERROR)) System.exit(2);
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
                            System.out.println(tree.getKind() + "\t" + begin + "\t" + end + "\t"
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
        }
    }
}

import java.io.*;
import java.nio.charset.StandardCharsets;
import java.util.*;
import javax.tools.*;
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
            JavacTask task = (JavacTask) compiler.getTask(null, files, diagnostics,
                List.of("-proc:none", "-implicit:none", "-classpath", args[1], "-sourcepath", args[1]), null,
                files.getJavaFileObjectsFromStrings(List.of(args[0])));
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
                    @Override public Void scan(Tree tree, Void unused) {
                        if (tree == null) return null;
                        TreePath path = tree == unit ? new TreePath(unit) : new TreePath(getCurrentPath(), tree);
                        TypeMirror type = trees.getTypeMirror(path);
                        long begin = trees.getSourcePositions().getStartPosition(unit, tree);
                        long end = trees.getSourcePositions().getEndPosition(unit, tree);
                        if (begin >= 0 && end >= begin) {
                            System.out.println(tree.getKind() + "\t" + begin + "\t" + end + "\t" + encode(type == null ? "" : type.toString()));
                        }
                        return super.scan(tree, unused);
                    }
                }.scan(unit, null);
            }
        }
    }
}

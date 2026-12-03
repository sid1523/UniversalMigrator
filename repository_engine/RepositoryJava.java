import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.Paths;
import java.util.*;
import javax.tools.*;
import javax.lang.model.element.*;
import javax.lang.model.type.*;
import javax.lang.model.util.*;
import com.sun.source.tree.*;
import com.sun.source.util.*;

/* Whole-compilation-unit attribution using the public javac API; no processors. */
class RepositoryJava {
    static String enc(String s) { return Base64.getEncoder().encodeToString(s.getBytes(StandardCharsets.UTF_8)); }
    static void emit(String... fields) { System.out.println(String.join("\t", Arrays.stream(fields).map(RepositoryJava::enc).toArray(String[]::new))); }
    public static void main(String[] args) throws Exception {
        JavaCompiler compiler = ToolProvider.getSystemJavaCompiler();
        DiagnosticCollector<JavaFileObject> diagnostics = new DiagnosticCollector<>();
        try (StandardJavaFileManager files = compiler.getStandardFileManager(diagnostics, Locale.ROOT, StandardCharsets.UTF_8)) {
            JavacTask task = (JavacTask) compiler.getTask(null, files, diagnostics,
                List.of("-proc:none", "-implicit:none", "-classpath", args[0], "-sourcepath", args[0]), null,
                files.getJavaFileObjectsFromStrings(Arrays.asList(args).subList(1,args.length)));
            List<CompilationUnitTree> units = new ArrayList<>();
            task.parse().forEach(units::add); task.analyze();
            for (Diagnostic<?> d : diagnostics.getDiagnostics()) if (d.getKind() == Diagnostic.Kind.ERROR) System.err.println(d.getLineNumber()+": "+d.getMessage(Locale.ROOT));
            if (diagnostics.getDiagnostics().stream().anyMatch(d -> d.getKind()==Diagnostic.Kind.ERROR)) System.exit(2);
            Trees trees=Trees.instance(task); Types types=task.getTypes(); Elements elements=task.getElements();
            for (CompilationUnitTree unit : units) {
                new TreePathScanner<Void,Void>() {
                    String identity(Element e) {
                        if (e instanceof TypeElement) return elements.getBinaryName((TypeElement)e).toString();
                        if (!(e.getEnclosingElement() instanceof TypeElement)) return "";
                        String owner=identity(e.getEnclosingElement());
                        if (owner.isEmpty()) return "";
                        if (e instanceof ExecutableElement) {
                            ExecutableElement m=(ExecutableElement)e;
                            List<String> params=new ArrayList<>();
                            for (VariableElement p:m.getParameters()) params.add(types.erasure(p.asType()).toString());
                            return owner+"#"+m.getSimpleName()+"("+String.join(",",params)+")";
                        }
                        if (e.getKind().isField()) return owner+"#"+e.getSimpleName();
                        return "";
                    }
                    @Override public Void scan(Tree tree, Void unused) {
                        if (tree==null) return null;
                        TreePath path=tree==unit?new TreePath(unit):new TreePath(getCurrentPath(),tree);
                        boolean declaration=tree instanceof MethodTree || tree instanceof ClassTree || tree instanceof VariableTree;
                        boolean call=tree instanceof MethodInvocationTree || tree instanceof NewClassTree || tree instanceof MemberReferenceTree;
                        boolean ref=tree instanceof IdentifierTree || tree instanceof MemberSelectTree;
                        if (declaration || call || ref) {
                            Element e=trees.getElement(path);
                            long start=trees.getSourcePositions().getStartPosition(unit,tree), end=trees.getSourcePositions().getEndPosition(unit,tree);
                            if (e!=null && start>=0 && end>=start) {
                                String id=identity(e);
                                if (!id.isEmpty()) {
                                    TreePath ep=trees.getPath(e); String dest=ep==null?"":Paths.get(ep.getCompilationUnit().getSourceFile().toUri()).toString();
                                    String caller="";
                                    for (TreePath p=path.getParentPath(); p!=null; p=p.getParentPath()) if (p.getLeaf() instanceof MethodTree) { Element ce=trees.getElement(p); if(ce!=null) caller=identity(ce); break; }
                                    TypeMirror tm=trees.getTypeMirror(path);
                                    emit(Paths.get(unit.getSourceFile().toUri()).toString(), declaration?"declaration":call?"call":"reference", tree.getKind().name(), id, dest, caller, Long.toString(start), Long.toString(end), tm==null?"":tm.toString(), e.getKind().name(), e.getModifiers().toString());
                                }
                            }
                        }
                        return super.scan(tree,unused);
                    }
                }.scan(unit,null);
            }
        }
    }
}

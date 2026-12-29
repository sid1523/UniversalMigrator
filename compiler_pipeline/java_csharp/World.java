import com.sun.tools.javac.code.*;
import com.sun.tools.javac.code.Symbol.*;
import com.sun.tools.javac.comp.*;
import com.sun.tools.javac.main.JavaCompiler;
import com.sun.tools.javac.tree.*;
import com.sun.tools.javac.tree.JCTree.*;
import com.sun.tools.javac.util.Context;
import com.sun.tools.javac.util.Names;
import java.util.*;

/** Closed-world model: declarations, method-level reachability, C# names and virtual slots. */
final class World {
    static final class Unsupported extends RuntimeException {
        final JCTree at;
        Unsupported(JCTree at, String message) { super(message); this.at = at; }
    }

    final Types types; final Symtab syms; final Names names; final Enter enter; final JavaCompiler compiler;
    final Overrides overrides;
    Emitter emitter;
    boolean frozen;

    final Map<ClassSymbol, JCClassDecl> decls = new HashMap<>();
    final Map<MethodSymbol, JCMethodDecl> methodDecls = new HashMap<>();
    final Map<VarSymbol, JCVariableDecl> varDecls = new HashMap<>();
    final Map<ClassSymbol, JCCompilationUnit> units = new HashMap<>();
    final Map<ClassSymbol, List<ClassSymbol>> nested = new HashMap<>();
    final Set<ClassSymbol> user = new LinkedHashSet<>();
    final Set<ClassSymbol> loaded = new HashSet<>();

    final Set<ClassSymbol> live = new LinkedHashSet<>(), initialized = new LinkedHashSet<>(), inst = new LinkedHashSet<>();
    final Set<ClassSymbol> lambdas = new LinkedHashSet<>();
    final Set<MethodSymbol> reached = new LinkedHashSet<>();
    final Set<VarSymbol> fields = new LinkedHashSet<>();
    final Set<MethodSymbol> called = new LinkedHashSet<>();
    final Set<Symbol> crossPrivate = new HashSet<>();
    final Set<String> sections = new LinkedHashSet<>();
    final Map<Symbol, Symbol> why = new HashMap<>();
    Symbol current;
    boolean blameEnabled;
    String currentNode = "R:init";
    record BlameEdge(String from, String kind) {}
    final Map<String, BlameEdge> blame = new TreeMap<>();
    final Map<String, BlameEdge> reflectionTriggers = new TreeMap<>();
    final Map<String, Integer> edgeKindCounts = new TreeMap<>();
    final ArrayDeque<Runnable> queue = new ArrayDeque<>();
    final Map<String, String> traps = new TreeMap<>();
    final Set<String> errors = new LinkedHashSet<>();

    static final Set<String> MAPPED = Set.of("java.lang.CharSequence", "java.lang.Comparable", "java.io.Serializable",
        "java.lang.Cloneable", "java.lang.constant.Constable", "java.lang.constant.ConstantDesc");
    static final Set<String> KEYWORDS = Set.of(("abstract as base bool break byte case catch char checked class const continue decimal default "
        + "delegate do double else enum event explicit extern false finally fixed float for foreach goto if implicit in int interface internal is lock "
        + "long namespace new null object operator out override params private protected public readonly ref return sbyte sealed short sizeof "
        + "stackalloc static string struct switch this throw true try typeof uint ulong unchecked unsafe ushort using virtual void volatile while").split(" "));

    World(Context c, Overrides overrides) {
        types = Types.instance(c); syms = Symtab.instance(c); names = Names.instance(c); enter = Enter.instance(c);
        compiler = JavaCompiler.instance(c); this.overrides = overrides;
    }

    // ---- declarations -------------------------------------------------------------------------
    static String qn(Symbol s) { return s.getQualifiedName().toString(); }
    static String flat(ClassSymbol c) { return c.flatname.toString(); }
    boolean isNative(ClassSymbol c) { return nativeText(c) != null; }
    final Map<ClassSymbol, Overrides.Section> texts = new HashMap<>();
    /** The hand-written text that declares a class, which may be the text of an enclosing class. */
    Overrides.Section nativeText(ClassSymbol c) {
        if (texts.containsKey(c)) return texts.get(c);
        Overrides.Section s = overrides.natives.get(flat(c));
        if (s == null && c.owner instanceof ClassSymbol o && !isUser(c)) s = nativeText(o);
        texts.put(c, s); return s;
    }
    final Map<ClassSymbol, Boolean> trapped = new HashMap<>();
    /** Runtime classes outside the translated surface: usable as types, loud when executed. */
    boolean isTrap(ClassSymbol c) { return trapped.computeIfAbsent(c, this::computeTrap); }
    boolean computeTrap(ClassSymbol c) {
        if (isUser(c) || isNative(c)) return false;
        if (c.packge().modle != syms.unnamedModule && !overrides.allows.contains(c.packge().fullname.toString()) && !overrides.allows.contains(flat(c.outermostClass()))) return true;
        for (Symbol s = c; s != null; s = s.owner) if (s instanceof ClassSymbol k && overrides.traps.contains(flat(k))) return true;
        return false;
    }
    boolean isMapped(Symbol c) { return MAPPED.contains(qn(c)); }
    boolean isInterface(Symbol c) { return (c.flags() & Flags.INTERFACE) != 0; }
    boolean isStatic(Symbol s) { return (s.flags() & Flags.STATIC) != 0 || s.owner.kind == Kinds.Kind.TYP && isInterface(s.owner) && s.kind == Kinds.Kind.VAR; }
    boolean isString(Type t) { return t.tsym == syms.stringType.tsym; }
    boolean isObject(Type t) { return t.tsym == syms.objectType.tsym; }
    boolean isEnum(ClassSymbol c) { return c != syms.enumSym && c.isSubClass(syms.enumSym, types); }
    boolean isUser(Symbol s) { return user.contains(s.outermostClass()); }

    void register(JCCompilationUnit unit) {
        new TreeScanner() {
            @Override public void visitClassDef(JCClassDecl t) {
                if (t.sym != null) {
                    decls.put(t.sym, t); units.put(t.sym, unit);
                    if (t.sym.owner.kind != Kinds.Kind.PCK)
                        { List<ClassSymbol> in = nested.computeIfAbsent(t.sym.owner.enclClass(), k -> new ArrayList<>()); if (!in.contains(t.sym)) in.add(t.sym); }   // a file with two top-level classes registers twice
                }
                super.visitClassDef(t);
            }
            @Override public void visitMethodDef(JCMethodDecl t) { if (t.sym != null) methodDecls.put(t.sym, t); super.visitMethodDef(t); }
            @Override public void visitVarDef(JCVariableDecl t) { if (t.sym != null) varDecls.put(t.sym, t); super.visitVarDef(t); }
        }.scan(unit);
    }

    /** A static member imported or named through a subclass is a copy of the symbol; every use here means the member as declared. */
    static void declared(JCTree unit) {
        new TreeScanner() {
            // a call of a VarHandle keeps the symbol that holds the types of this very call
            Symbol base(Symbol s) { return s instanceof VarSymbol || s instanceof MethodSymbol && (s.baseSymbol().flags() & Flags.SIGNATURE_POLYMORPHIC) == 0 ? s.baseSymbol() : s; }
            @Override public void visitIdent(JCIdent t) { t.sym = base(t.sym); }
            @Override public void visitSelect(JCFieldAccess t) { super.visitSelect(t); t.sym = base(t.sym); }
            @Override public void visitReference(JCMemberReference t) { super.visitReference(t); t.sym = base(t.sym); }
        }.scan(unit);
    }
    JCClassDecl tree(ClassSymbol c) {
        ClassSymbol top = c.outermostClass();
        if (loaded.add(top)) {
            top.complete();
            Env<AttrContext> env = enter.getEnv(top);
            if (env != null) { compiler.attribute(env); declared(env.toplevel); register(env.toplevel); }
        }
        return decls.get(c);
    }

    // ---- reachability --------------------------------------------------------------------------
    static String nodeOf(Symbol s) {
        if (s == null) return "R:init";
        if (s instanceof ClassSymbol c) return "C:" + flat(c);
        if (s instanceof MethodSymbol m) return "M:" + (m.owner instanceof ClassSymbol c ? flat(c) : qn(m.owner)) + "#" + m.name + "(" + m.type.getParameterTypes().toString() + ")";
        if (s instanceof VarSymbol v) return "F:" + (v.owner instanceof ClassSymbol c ? flat(c) : qn(v.owner)) + "#" + v.name;
        return "X:" + qn(s);
    }
    String mNode(MethodSymbol m) {
        return "M:" + (m.owner instanceof ClassSymbol c ? flat(c) : qn(m.owner)) + "#" + sig(m);
    }
    String fNode(VarSymbol v) {
        return "F:" + (v.owner instanceof ClassSymbol c ? flat(c) : qn(v.owner)) + "#" + v.name;
    }
    String cNode(ClassSymbol c) { return "C:" + flat(c); }
    void recordBlame(String target, String kind) {
        if (!blameEnabled || target == null) return;
        String from = currentNode == null ? "R:init" : currentNode;
        if (target.equals(from)) return;
        if (blame.putIfAbsent(target, new BlameEdge(from, kind)) == null) {
            edgeKindCounts.merge(kind, 1, Integer::sum);
        }
    }
    void recordReflection(String flag, String triggerNode) {
        if (!blameEnabled) return;
        reflectionTriggers.putIfAbsent(flag, new BlameEdge(currentNode == null ? "R:init" : currentNode, triggerNode));
        recordBlame("T:" + flag, "reflect");
    }
    List<String> blameChain(String start, int maxDepth) {
        List<String> chain = new ArrayList<>();
        Set<String> seen = new HashSet<>();
        String cur = start;
        while (cur != null && seen.add(cur) && chain.size() < maxDepth) {
            BlameEdge e = blame.get(cur);
            if (e == null) { chain.add(cur); break; }
            chain.add(cur + " <-[" + e.kind + "]");
            cur = e.from;
        }
        return chain;
    }
    void work(Symbol cause, Runnable r) {
        Symbol from = current; String fromNode = currentNode;
        String causeNode = cause == null ? fromNode : (cause instanceof MethodSymbol m ? mNode(m) : cause instanceof VarSymbol v ? fNode(v) : nodeOf(cause));
        if (cause != null) why.putIfAbsent(cause, from);
        queue.add(() -> {
            Symbol prevSym = current; String prevNode = currentNode;
            current = cause; currentNode = causeNode;
            try { r.run(); } finally { current = prevSym; currentNode = prevNode; }
        });
    }
    void withBlameNode(String node, Runnable r) {
        if (!blameEnabled) { r.run(); return; }
        String prev = currentNode; currentNode = node;
        try { r.run(); } finally { currentNode = prev; }
    }
    void drain() { while (!queue.isEmpty()) queue.poll().run(); }

    void useType(Type t) { useType(t, "type"); }
    void useType(Type t, String kind) {
        if (frozen || t == null) return;
        while (t.hasTag(TypeTag.ARRAY)) t = types.elemtype(t);
        if (t.tsym instanceof ClassSymbol c && t.hasTag(TypeTag.CLASS)) useClass(c, kind);
    }
    void useClass(ClassSymbol c) { useClass(c, "type"); }
    void useClass(ClassSymbol c, String kind) {
        if (frozen || c == syms.objectType.tsym || c == syms.noSymbol || c.type.isErroneous()) return;
        if (!live.add(c)) return;
        recordBlame(cNode(c), kind);
        work(c, () -> {
            tree(c); keepFields(c); keepMethods(c); keepGenerics(c); keepSerial(c); keepAnnotations(c);
            if (c.owner.kind != Kinds.Kind.PCK) useClass(c.owner.enclClass(), "enclosing");
            if (isNative(c)) {
                sections(nativeText(c));
                for (Symbol s : c.members().getSymbols()) if (s instanceof MethodSymbol m && isVirtual(m) && emits(m)) callVirtual(m);
                return;
            }
            Type sup = types.supertype(c.type); if (sup.hasTag(TypeTag.CLASS)) useClass((ClassSymbol) sup.tsym, "super");
            for (Type i : types.interfaces(c.type)) useClass((ClassSymbol) i.tsym, "interface");
            for (Overrides.Section s : overrides.adds.getOrDefault(flat(c), List.of())) sections(s);
        });
    }
    void sections(Overrides.Section s) {
        if (s == null || frozen || !sections.add(s.key)) return;
        String sn = "S:" + s.key;
        recordBlame(sn, "native-section");
        withBlameNode(sn, () -> { for (String u : s.uses) useNamed(u, "native-section"); });
    }
    /** {@code [Ljava.lang.String;}, as reflection and the traps spell it, becomes {@code java.lang.String[]}. */
    static String plain(String type) {
        int d = 0; while (d < type.length() && type.charAt(d) == '[') d++;
        if (d == 0) return type;
        String e = switch (type.charAt(d)) { case 'Z' -> "boolean"; case 'B' -> "byte"; case 'S' -> "short"; case 'C' -> "char"; case 'I' -> "int"; case 'J' -> "long"; case 'F' -> "float"; case 'D' -> "double"; default -> type.substring(d + 1, type.length() - 1); };
        return e + "[]".repeat(d);
    }
    /** Marks {@code a.b.C}, {@code a.b.C#field} or {@code a.b.C#m(sig)} reachable. */
    void useNamed(String spec) { useNamed(spec, "keep"); }
    void useNamed(String spec, String kind) {
        if (spec.startsWith("umig.")) { Overrides.Section x = overrides.natives.get(spec); if (x == null) throw new IllegalStateException(spec); sections(x); return; }
        int hash = spec.indexOf('#');
        ClassSymbol c = find(hash < 0 ? spec : spec.substring(0, hash));
        if (c == null) throw new IllegalStateException("override refers to missing class: " + spec);
        useClass(c, kind);
        if (hash < 0) return;
        String member = spec.substring(hash + 1);
        if (member.contains("[")) { StringJoiner ps = new StringJoiner(",", member.substring(0, member.indexOf('(') + 1), ")"); for (String t : member.substring(member.indexOf('(') + 1, member.length() - 1).split(",")) ps.add(plain(t)); member = ps.toString(); }
        for (Symbol s : c.members().getSymbols()) {
            if (s instanceof MethodSymbol m && sig(m).equals(member)) {
                if (m.isConstructor()) useNew(c, m); else useMethod(m, isVirtual(m), kind);
                return;
            }
            if (s instanceof VarSymbol v && v.name.contentEquals(member)) { useField(v, kind); return; }
        }
        throw new IllegalStateException("override refers to missing member: " + spec);
    }
    boolean inProgram(String method) {
        if (method.contains(" && ")) { for (String part : method.split(" && ")) if (!inProgram(part.trim())) return false; return true; }
        if (method.startsWith("umig.")) return sections.contains("native " + method);
        int hash = method.indexOf('#'); if (hash < 0) return live.contains(find(method));
        ClassSymbol c = find(method.substring(0, hash)); if (c == null) throw new IllegalStateException("override refers to missing class: " + method);
        for (Symbol s : c.members().getSymbols()) if (s instanceof MethodSymbol m && sig(m).equals(method.substring(hash + 1))) return reached.contains(m) || !isNative(c) && called.contains(m);   // a hand-written class counts all its methods as called
        throw new IllegalStateException("override refers to missing member: " + method);
    }
    ClassSymbol find(String flat) {
        String top = flat.contains("$") ? flat.substring(0, flat.indexOf('$')) : flat;
        ClassSymbol c = syms.getClass(syms.unnamedModule, names.fromString(top));   // a class of the program; asking java.base for it would spoil its symbol
        if (c == null || !c.exists()) for (ModuleSymbol m : List.of(syms.java_base, syms.unnamedModule)) {
            c = syms.enterClass(m, names.fromString(top));
            try { c.complete(); } catch (CompletionFailure e) { c = null; continue; }
            if (c.exists()) break; c = null;
        }
        if (c == null) return null;
        for (String part : flat.equals(top) ? new String[0] : flat.substring(top.length() + 1).split("\\$")) {
            ClassSymbol next = null;
            for (Symbol s : c.members().getSymbolsByName(names.fromString(part))) if (s instanceof ClassSymbol k) next = k;
            if (next == null) return null; c = next;
        }
        return c;
    }
    void useInit(ClassSymbol c) { useInit(c, "static-init"); }
    void useInit(ClassSymbol c, String kind) {
        if (frozen || c == syms.objectType.tsym) return;
        useClass(c, kind);
        if (!initialized.add(c)) return;
        recordBlame(cNode(c) + "#<clinit>", kind);
        Type sup = types.supertype(c.type); if (sup.hasTag(TypeTag.CLASS)) useInit((ClassSymbol) sup.tsym, "super");
        if (!isNative(c)) work(c, () -> {
            if (tree(c) == null) return;
            // values(), EnumMap and ordinals see every constant, named by the program or not
            if (isEnum(c) && !isTrap(c)) for (Symbol s : c.members().getSymbols()) if (s instanceof VarSymbol v && (v.flags() & Flags.ENUM) != 0) useField(v, "static-init");
            withBlameNode(cNode(c) + "#<clinit>", () -> emitter.scanStaticBlocks(c));
        });
    }
    void useNew(ClassSymbol c, MethodSymbol ctor) {
        if (frozen || c == syms.objectType.tsym) return;
        if (ctor != null) useMethod(ctor, false, "method");
        instantiate(c);
    }
    void instantiate(ClassSymbol c) {
        if (frozen || c == syms.objectType.tsym) return;
        useInit(c, "static-init");
        if (!inst.add(c)) return;
        recordBlame(cNode(c) + "#<new>", "type");
        if (STREAMS.contains(flat(c))) enableSerial(cNode(c) + "#<new>");
        Type sup = types.supertype(c.type); if (sup.hasTag(TypeTag.CLASS)) instantiate((ClassSymbol) sup.tsym);
        // a caller outside the migrated sources may use any method of a user object, anonymous classes included
        if (isUser(c) && !(c.owner instanceof ClassSymbol) && c.owner.kind != Kinds.Kind.PCK || isUser(c) && c.name.isEmpty()) for (Symbol k : c.members().getSymbols()) if (k instanceof MethodSymbol m && !m.isConstructor() && (m.flags() & Flags.SYNTHETIC) == 0) useMethod(m, isVirtual(m), "root");
        work(c, () -> {
            if (!isNative(c)) emitter.scanInstanceInit(c);
            for (MethodSymbol m : new ArrayList<>(called)) if (c.isSubClass(m.owner, types)) withBlameNode(mNode(m), () -> reachImpl(m, c));
            // hashing, comparison and printing reach every object without a visible call
            for (String n : new String[]{"toString", "hashCode", "equals"}) for (Symbol k : syms.objectType.tsym.members().getSymbolsByName(names.fromString(n)))
                if (k instanceof MethodSymbol m) { MethodSymbol i = m.implementation(c, types, false); if (i != null && i.owner != syms.objectType.tsym) reach(i, "override"); }
        });
    }
    void useLambda(ClassSymbol fi) {
        if (frozen) return;
        useClass(fi, "type");
        if (lambdas.add(fi)) work(fi, () -> {
            for (MethodSymbol m : new ArrayList<>(called)) if (fi.isSubClass(m.owner, types)) withBlameNode(mNode(m), () -> reachImpl(m, fi));
        });
    }
    static boolean isVirtual(MethodSymbol m) { return !m.isConstructor() && (m.flags() & (Flags.STATIC | Flags.PRIVATE)) == 0 && !m.name.toString().startsWith("<"); }
    void useMethod(MethodSymbol m, boolean virtual) { useMethod(m, virtual, "method"); }
    void useMethod(MethodSymbol m, boolean virtual, String kind) {
        if (frozen) return;
        if (m.owner == syms.objectType.tsym || m.owner == syms.arrayClass) return;
        if (m.owner instanceof ClassSymbol c && !(m.isConstructor())) { if ((m.flags() & Flags.STATIC) != 0) useInit(c, "static-init"); else useClass(c, kind); }
        reach(m, kind);
        if (virtual) callVirtual(m);
    }
    void callVirtual(MethodSymbol m) {
        if (!called.add(m)) return;
        withBlameNode(mNode(m), () -> {
            for (ClassSymbol c : new ArrayList<>(inst)) if (c.isSubClass(m.owner, types)) reachImpl(m, c);
            for (ClassSymbol c : new ArrayList<>(lambdas)) if (c.isSubClass(m.owner, types)) reachImpl(m, c);
        });
    }
    void reachImpl(MethodSymbol m, ClassSymbol c) { MethodSymbol i = impl(m, c); if (i != null) reach(i, "override"); }
    boolean adaptsHandles, readsGenerics, listsMethods, listsFields, findsConstructors, readsModifiers, readsInterfaces;   // some code asks a class for its fields or for a constructor
    void reach(MethodSymbol m) { reach(m, "method"); }
    void reach(MethodSymbol m, String kind) {
        if (m.name.toString().matches("get(Declared)?Fields?") && flat((ClassSymbol) m.owner).equals("java.lang.Class") && !listsFields) { listsFields = true; recordReflection("listsFields", mNode(m)); withBlameNode("T:listsFields", () -> { for (ClassSymbol k : new ArrayList<>(live)) keepFields(k); }); }
        if (m.name.toString().matches("get(Declared)?Methods?") && flat((ClassSymbol) m.owner).equals("java.lang.Class") && !listsMethods) { listsMethods = readsInterfaces = readsModifiers = true; recordReflection("listsMethods", mNode(m)); withBlameNode("T:listsMethods", () -> { for (ClassSymbol k : new ArrayList<>(live)) keepMethods(k); }); }
        if (m.name.contentEquals("asInterfaceInstance") && flat((ClassSymbol) m.owner).equals("java.lang.invoke.MethodHandleProxies") && !adaptsHandles) { adaptsHandles = true; recordReflection("adaptsHandles", mNode(m)); withBlameNode("T:adaptsHandles", () -> { for (ClassSymbol k : new ArrayList<>(live)) keepMethods(k); }); }   // the interface is known only when the program runs
        if (m.name.toString().matches("getTypeParameters|getGeneric(Superclass|Interfaces|Type|ReturnType|ParameterTypes)") && flat((ClassSymbol) m.owner).matches("java\\.lang\\.(Class|reflect\\..*)") && !readsGenerics) { readsGenerics = readsInterfaces = readsModifiers = true; recordReflection("readsGenerics", mNode(m)); withBlameNode("T:readsGenerics", () -> { useNamed("java.lang.Class#getTypeParameters()", "generics"); for (ClassSymbol k : new ArrayList<>(live)) keepGenerics(k); }); }
        if (m.name.contentEquals("getInterfaces") && flat((ClassSymbol) m.owner).equals("java.lang.Class")) { if (!readsInterfaces) recordReflection("readsInterfaces", mNode(m)); readsInterfaces = true; }
        if (m.name.toString().matches("getModifiers|isAnnotation") && flat((ClassSymbol) m.owner).equals("java.lang.Class")) { if (!readsModifiers) recordReflection("readsModifiers", mNode(m)); readsModifiers = true; }
        if (!readsAnnotations && m.name.toString().matches("get(Declared)?Annotations?(ByType)?|getParameterAnnotations|getDefaultValue|isAnnotationPresent") && flat((ClassSymbol) m.owner).matches("java\\.lang\\.(Class|reflect\\.\\w+)") && !flat((ClassSymbol) m.owner).equals("java.lang.reflect.AccessibleObject")) {
            readsAnnotations = readsInterfaces = readsModifiers = true; recordReflection("readsAnnotations", mNode(m)); withBlameNode("T:readsAnnotations", () -> { useNamed("umig.Annotations", "annotation"); for (ClassSymbol k : new ArrayList<>(live)) keepAnnotations(k); });
        }
        if (m.name.toString().matches("newInstance|get(Declared)?Constructors?") && flat((ClassSymbol) m.owner).equals("java.lang.Class") && !findsConstructors) { findsConstructors = true; recordReflection("findsConstructors", mNode(m)); withBlameNode("T:findsConstructors", () -> { for (ClassSymbol k : new ArrayList<>(literals)) keepConstructor(k); }); }
        if (m.owner == syms.objectType.tsym || !reached.add(m)) return;
        recordBlame(mNode(m), kind);
        ClassSymbol c = (ClassSymbol) m.owner;
        if (STREAMS.contains(flat(c))) enableSerial(mNode(m));
        if (isInterface(c) && isVirtual(m)) { MethodSymbol r = interfaceRoot(m); if (r != m) { useClass((ClassSymbol) r.owner, "override"); reach(r, "override"); callVirtual(r); } }
        work(m, () -> {
            if (isNative(c)) { sections(overrides.replaces.get(flat(c) + "#" + sig(m))); return; }   // only what this member needs
            tree(c);
            Overrides.Section s = overrides.replaces.get(flat(c) + "#" + sig(m));
            if (s != null) { sections(s); emitter.scanSignature(m); return; }
            emitter.scanMethod(m);
        });
    }
    /** Classes that user code names as {@code X.class}. One of the library's may be made by reflection, for which Java programs use the constructor without arguments. */
    final Set<ClassSymbol> literals = new LinkedHashSet<>();
    void literal(ClassSymbol c) { if (!frozen && c.packge().modle != syms.unnamedModule && literals.add(c) && findsConstructors) keepConstructor(c); }
    void keepConstructor(ClassSymbol c) {
        if (!isNative(c) && !isTrap(c) && !isInterface(c) && (c.flags() & Flags.ABSTRACT) == 0) for (Symbol s : c.members().getSymbols()) if (s instanceof MethodSymbol m && m.isConstructor() && m.type.getParameterTypes().isEmpty() && (m.flags() & Flags.PUBLIC) != 0) useMethod(m, false, "keep");
    }
    /** A program that looks for methods by name may call any of a user class's own. */
    void keepMethods(ClassSymbol c) {
        if (adaptsHandles && isInterface(c) && (c.flags() & (Flags.ANNOTATION | Flags.SEALED)) == 0 && types.isFunctionalInterface(c)) { useMethod((MethodSymbol) types.findDescriptorSymbol(c), true, "keep"); useLambda(c); }
        if (listsMethods && c.packge().modle == syms.unnamedModule && (c.flags() & Flags.ANNOTATION) == 0) for (Symbol s : c.members().getSymbols(x -> x instanceof MethodSymbol k && !k.isConstructor() && !k.name.toString().startsWith("<") && (k.flags() & (Flags.SYNTHETIC | Flags.BRIDGE)) == 0)) useMethod((MethodSymbol) s, isInterface(c) && isVirtual((MethodSymbol) s), "keep");
    }
    /** The classes that a user class's generic types name, which the program finds by name. */
    void keepGenerics(ClassSymbol c) {
        if (!readsGenerics || c.packge().modle != syms.unnamedModule) return;
        named(c.type); named(types.supertype(c.type)); for (Type t : types.interfaces(c.type)) named(t);
        for (Symbol s : c.members().getSymbols()) if (s instanceof VarSymbol && listsFields) named(s.type); else if (s instanceof MethodSymbol m && listsMethods && !m.isConstructor()) { named(m.type.getReturnType()); for (Type t : m.type.getParameterTypes()) named(t); for (Type t : m.type.getTypeArguments()) named(t); }
    }
    final Set<Type> seenTypes = new HashSet<>();
    void named(Type t) {
        while (t.hasTag(TypeTag.ARRAY)) t = types.elemtype(t);
        if (t instanceof Type.WildcardType k) { if (k.type != null) named(k.type); return; }
        if (!seenTypes.add(t)) return;
        if (t.hasTag(TypeTag.TYPEVAR)) { for (Type b : types.getBounds((Type.TypeVar) t)) named(b); return; }
        if (!t.hasTag(TypeTag.CLASS) || t.isErroneous()) return;
        useType(t, "generics"); for (Type a : t.allparams()) named(a);
    }
    /** A program that lists fields sees all of a user class's fields, also the ones it never names. */
    void keepFields(ClassSymbol c) {
        if (listsFields && c.packge().modle == syms.unnamedModule) for (Symbol s : c.members().getSymbols(x -> x instanceof VarSymbol)) useField((VarSymbol) s, "keep");
    }
    boolean readsAnnotations;
    /** The annotation types and values that a program can find on a class it uses. */
    void keepAnnotations(ClassSymbol c) {
        if (!readsAnnotations || isNative(c) || isTrap(c)) return;
        keepNotes(c);
        if ((c.flags() & Flags.ANNOTATION) != 0) for (Symbol s : c.members().getSymbols()) if (s instanceof MethodSymbol m && !m.name.toString().startsWith("<")) { useMethod(m, true, "annotation"); if (m.getDefaultValue() != null) keepValue(m.getDefaultValue()); }
        if (c.packge().modle == syms.unnamedModule) for (Symbol s : c.members().getSymbols()) { keepNotes(s); if (s instanceof MethodSymbol m && m.params != null) for (VarSymbol p : m.params) keepNotes(p); }
    }
    void keepNotes(Symbol s) { for (Attribute.Compound a : s.getDeclarationAttributes()) if (types.getRetention(a) == Attribute.RetentionPolicy.RUNTIME) keepValue(a); }
    void keepValue(Attribute a) {
        if (a instanceof Attribute.Compound k) { if (isTrap((ClassSymbol) k.type.tsym)) return; useClass((ClassSymbol) k.type.tsym, "annotation"); for (var v : k.values) keepValue(v.snd); }
        else if (a instanceof Attribute.Array k) { useType(k.type, "annotation"); for (Attribute v : k.values) keepValue(v); }
        else if (a instanceof Attribute.Enum k) { if (!isTrap((ClassSymbol) k.value.owner)) useInit((ClassSymbol) k.value.owner, "annotation"); }
        else if (a instanceof Attribute.Class k) useType(k.classType, "annotation");
    }
    static final Set<String> STREAMS = Set.of("java.io.ObjectInputStream", "java.io.ObjectOutputStream", "java.io.ObjectStreamClass");
    boolean serializes; SerialIds serialIds;
    void enableSerial(String trigger) {
        if (serializes) return;
        serializes = readsModifiers = readsInterfaces = true;
        recordReflection("serializes", trigger);
        sections(overrides.natives.get("umig.Serialization"));
        withBlameNode("T:serializes", () -> { for (ClassSymbol k : new ArrayList<>(live)) keepSerial(k); });
    }
    boolean isSerial(ClassSymbol c) { return !isInterface(c) && c.isSubClass(syms.serializableType.tsym, types); }
    boolean isExternal(ClassSymbol c) { ClassSymbol x = find("java.io.Externalizable"); return c.isSubClass(x, types); }
    /** What an object stream calls or changes in a class without a visible use: its fields, its hooks and the constructor that reading runs. */
    void keepSerial(ClassSymbol c) {
        if (!serializes || isNative(c) || isTrap(c) || !isSerial(c)) return;
        if (isEnum(c)) { useInit(c, "serial"); return; }
        for (Symbol s : c.members().getSymbols()) {
            if (s instanceof VarSymbol v && ((v.flags() & (Flags.STATIC | Flags.TRANSIENT)) == 0 || isStatic(v) && v.name.toString().matches("serialVersionUID|serialPersistentFields"))) useField(v, "serial");
            else if (s instanceof MethodSymbol m && isSerialHook(m)) useMethod(m, isVirtual(m), "serial");
        }
        MethodSymbol k = serialMaker(c); if (k != null) useMethod(k, false, "serial");
    }
    boolean isSerialHook(MethodSymbol m) {
        if ((m.flags() & (Flags.STATIC | Flags.ABSTRACT)) != 0) return false; boolean hidden = (m.flags() & Flags.PRIVATE) != 0, nothing = m.type.getReturnType().hasTag(TypeTag.VOID);
        return switch (sig(m)) {
            case "writeObject(java.io.ObjectOutputStream)", "readObject(java.io.ObjectInputStream)", "readObjectNoData()" -> hidden && nothing;
            case "writeReplace()", "readResolve()" -> isObject(m.type.getReturnType());
            default -> false;
        };
    }
    /** The class whose constructor runs when an object is read, or null for Object. */
    ClassSymbol serialBase(ClassSymbol c) {
        if (isExternal(c)) return c;
        while (isSerial(c)) { Type up = types.supertype(c.type); if (!up.hasTag(TypeTag.CLASS) || up.tsym == syms.objectType.tsym) return null; c = (ClassSymbol) up.tsym; }
        return c;
    }
    MethodSymbol serialMaker(ClassSymbol c) {
        ClassSymbol b = serialBase(c); if (b == null || isNative(b) || isTrap(b) || emitter.hasOuter(b) || emitter.isLocal(b)) return null;
        for (Symbol s : b.members().getSymbols()) if (s instanceof MethodSymbol m && m.isConstructor() && m.type.getParameterTypes().isEmpty()) return m;
        return null;
    }
    void useField(VarSymbol v) { useField(v, "field"); }
    void useField(VarSymbol v, String kind) {
        if (frozen || v.owner.kind != Kinds.Kind.TYP) return;
        ClassSymbol c = (ClassSymbol) v.owner;
        if (c == syms.arrayClass || c == syms.noSymbol) return;
        if (isStatic(v)) useInit(c, "static-init"); else useClass(c, kind);
        if (!fields.add(v)) return;
        recordBlame(fNode(v), kind);
        if (STREAMS.contains(flat(c))) enableSerial(fNode(v));
        work(v, () -> { if (isNative(c)) { sections(overrides.replaces.get(flat(c) + "#" + v.name)); return; } tree(c); emitter.scanField(v); });
    }
    String trail(Symbol s) {
        StringBuilder b = new StringBuilder(); int n = 0;
        for (Symbol x = s; x != null && n++ < 12; x = why.get(x)) b.append(b.length() == 0 ? "" : " <- ").append(x.owner instanceof ClassSymbol k ? flat(k) + "." : "").append(x.name);
        return b.toString();
    }

    /** Library mode: every member of a user class is an entry point. */
    void instantiateUser(ClassSymbol c) {
        if (frozen || (c.flags() & Flags.ANNOTATION) != 0) return;
        withBlameNode("R:user:" + flat(c), () -> {
            useInit(c, "static-init");
            work(c, () -> {
                tree(c);
                for (Symbol s : c.members().getSymbols()) {
                    if (s instanceof MethodSymbol m && (m.flags() & (Flags.SYNTHETIC | Flags.BRIDGE)) == 0) { useMethod(m, false, "keep"); if (!m.isConstructor() && isVirtual(m) && isInterface(c)) callVirtual(m); }
                    else if (s instanceof VarSymbol v) useField(v, "keep");
                }
                if (!isInterface(c)) instantiate(c);
            });
        });
    }
    boolean traced; final Set<String> tracedMethods = new TreeSet<>(), tracedClasses = new TreeSet<>();   // see TraceAgent
    /** Runtime members the user accepts losing: they compile to a loud trap. */
    final Set<String> accepted = new HashSet<>();
    final Set<String> allFieldNames = new HashSet<>();
    final Map<ClassSymbol, Set<String>> relatedMethods = new HashMap<>();
    /** Whether a class, one of its supertypes or one of its subtypes has a method of this name. */
    boolean methodNearby(ClassSymbol c, String n) { return relatedMethods.getOrDefault(c, Set.of()).contains(n); }
    void freeze() {
        List<String> lost = new ArrayList<>();
        for (ClassSymbol c : live) {   // an override that names nothing would be ignored silently
            Set<String> known = new HashSet<>(Set.of("<clinit>")); for (Symbol m : c.members().getSymbols()) known.add(m instanceof MethodSymbol k ? sig(k) : m.name.toString());
            for (String key : overrides.replaces.keySet()) if (key.startsWith(flat(c) + "#") && !known.contains(key.substring(flat(c).length() + 1))) lost.add(key);
        }
        if (!lost.isEmpty()) throw new IllegalStateException("overrides refer to missing members: " + lost);
        for (VarSymbol v : fields) allFieldNames.add(v.name.toString());
        Map<ClassSymbol, Set<String>> own = new HashMap<>();
        for (MethodSymbol m : reached) own.computeIfAbsent((ClassSymbol) m.owner, k -> new HashSet<>()).add(m.name.toString());
        for (ClassSymbol c : live) {
            Set<String> mine = own.getOrDefault(c, Set.of()), near = relatedMethods.computeIfAbsent(c, k -> new HashSet<>()); near.addAll(mine);
            for (ClassSymbol s : supers(c)) { near.addAll(own.getOrDefault(s, Set.of())); relatedMethods.computeIfAbsent(s, k -> new HashSet<>()).addAll(mine); }
        }
        frozen = true; emitter.freeze();
    }

    // ---- method relations ----------------------------------------------------------------------
    Type er(Type t) { return types.erasure(t); }
    String sig(MethodSymbol m) {
        StringBuilder b = new StringBuilder(m.name.toString()).append('(');
        boolean first = true;
        for (Type p : er(m.type).getParameterTypes()) { if (!first) b.append(','); first = false; b.append(p.toString()); }
        return b.append(')').toString();
    }
    /** javac marks default methods abstract as well. */
    static boolean isAbstract(Symbol m) { return (m.flags() & (Flags.ABSTRACT | (m instanceof MethodSymbol ? Flags.DEFAULT : 0))) == Flags.ABSTRACT; }
    MethodSymbol impl(MethodSymbol m, ClassSymbol c) {
        if (m.owner == c && !isAbstract(m)) return m;
        if (!isInterface(c)) {
            MethodSymbol r = m.implementation(c, types, false);
            if (r != null && (!isAbstract(r) || !isInterface(r.owner))) return r;
        }
        if (isInterface(m.owner)) {
            MethodSymbol best = null;
            for (MethodSymbol k : types.interfaceCandidates(c.type, m)) if (!isAbstract(k)) {
                if (best == null || k.owner.isSubClass(best.owner, types)) best = k;
            }
            if (best != null) return best;
            if ((m.flags() & Flags.DEFAULT) != 0 && c.isSubClass(m.owner, types)) return m;
        }
        return null;
    }
    Set<ClassSymbol> supers(ClassSymbol c) {  // strict, classes first, then interfaces, deterministic
        LinkedHashSet<ClassSymbol> r = new LinkedHashSet<>();
        for (Type t = types.supertype(c.type); t.hasTag(TypeTag.CLASS); t = types.supertype(t)) r.add((ClassSymbol) t.tsym);
        List<ClassSymbol> base = new ArrayList<>(r); base.add(0, c);
        for (ClassSymbol k : base) addInterfaces(k, r);
        r.remove(c);
        return r;
    }
    void addInterfaces(ClassSymbol c, Set<ClassSymbol> r) {
        for (Type i : types.interfaces(c.type)) { r.add((ClassSymbol) i.tsym); addInterfaces((ClassSymbol) i.tsym, r); }
    }
    final Map<MethodSymbol, MethodSymbol> interfaceRoots = new HashMap<>();
    /** VarHandle accessors, whose signature javac takes from the call. */
    boolean isPolymorphic(MethodSymbol m) { return (m.flags() & (Flags.HYPOTHETICAL | Flags.SIGNATURE_POLYMORPHIC)) != 0 && flat((ClassSymbol) m.owner).equals("java.lang.invoke.VarHandle"); }
    MethodSymbol interfaceRoot(MethodSymbol m) {
        MethodSymbol cached = interfaceRoots.get(m);
        if (cached != null) return cached;
        MethodSymbol best = m;
        for (ClassSymbol s : supers((ClassSymbol) m.owner)) if (isInterface(s))
            for (Symbol k : s.members().getSymbolsByName(m.name)) if (k instanceof MethodSymbol o && isVirtual(o) && m.overrides(o, m.owner.enclClass(), types, false)
                && sameParams(m, o) && best.owner.isSubClass(o.owner, types)) best = o;
        interfaceRoots.put(m, best);
        return best;
    }
    boolean sameParams(MethodSymbol a, MethodSymbol b) { return params(a).equals(params(b)); }
    List<String> params(MethodSymbol m) {
        List<String> r = new ArrayList<>();
        for (Type p : er(m.type).getParameterTypes()) r.add(csKey(p));
        return r;
    }
    /** Context-free spelling of the C# type used to compare signatures. */
    String csKey(Type t) {
        t = er(t);
        if (t.hasTag(TypeTag.ARRAY)) return csKey(types.elemtype(t)) + "[]";
        if (t.isPrimitive() || t.hasTag(TypeTag.VOID)) return t.toString();
        return isObject(t) || isMapped(t.tsym) ? "object" : flat((ClassSymbol) t.tsym);
    }
    String key(MethodSymbol m) { return methodName(m) + params(m); }

    final Map<MethodSymbol, String> methodNames = new HashMap<>();
    /** C# has no overloads that differ only by types we map to object, so those get a suffix. */
    String methodName(MethodSymbol m) {
        if (isPolymorphic(m)) return m.name + ((m.type.getParameterTypes().size() < 2 || m.name.toString().matches("get(Acquire|Volatile|Opaque)?")) && m.type.getReturnType().isPrimitive() && !m.type.getReturnType().hasTag(TypeTag.VOID) ? "_" + m.type.getReturnType() : "");
        String known = methodNames.get(m);
        if (known != null) return known;
        String name = m.name.toString(), result = null;
        if (isVirtual(m)) for (ClassSymbol s : supers((ClassSymbol) m.owner))
            for (Symbol k : s.members().getSymbolsByName(m.name)) if (result == null && k instanceof MethodSymbol o && isVirtual(o)
                && m.overrides(o, m.owner.enclClass(), types, false)
                && er(o.type).getParameterTypes().toString().equals(er(m.type).getParameterTypes().toString())) result = methodName(o);
        if (result == null && isVirtual(m)) for (Symbol k : syms.objectType.tsym.members().getSymbolsByName(m.name))
            if (k instanceof MethodSymbol o && m.overrides(o, m.owner.enclClass(), types, false))
                result = switch (name) { case "toString" -> "ToString"; case "equals" -> "Equals"; case "hashCode" -> "GetHashCode"; default -> name; };
        if (result == null) {
            result = name;
            if (collides(m)) for (Type p : er(m.type).getParameterTypes()) result += "_" + (p.hasTag(TypeTag.ARRAY) ? types.elemtype(p).tsym.name + "Array" : p.tsym.name);
            if (m.owner.name.contentEquals(name) || KEYWORDS.contains(result) && false) result += "_";
        }
        methodNames.put(m, result);
        return result;
    }
    boolean collides(MethodSymbol m) {
        int mine = mappedParams(m);
        List<ClassSymbol> scope = new ArrayList<>(supers((ClassSymbol) m.owner)); scope.add((ClassSymbol) m.owner);
        for (ClassSymbol s : scope) for (Symbol k : s.members().getSymbolsByName(m.name))
            if (k instanceof MethodSymbol o && o != m && (o.flags() & (Flags.SYNTHETIC | Flags.BRIDGE)) == 0 && params(o).equals(params(m))
                && !er(o.type).getParameterTypes().toString().equals(er(m.type).getParameterTypes().toString())
                && !m.overrides(o, m.owner.enclClass(), types, false)
                && (s != m.owner || mappedParams(o) < mine)) return true;
        return false;
    }
    int mappedParams(MethodSymbol m) {
        int n = 0;
        for (Type p : er(m.type).getParameterTypes()) { while (p.hasTag(TypeTag.ARRAY)) p = types.elemtype(p); if (p.tsym != null && isMapped(p.tsym)) n++; }
        return n;
    }
    boolean ctorCollides(MethodSymbol m) { return collides(m); }

    // ---- virtual slots (valid once frozen) -----------------------------------------------------
    static final class Slot {
        String name, key; Type ret; MethodSymbol origin, impl; ClassSymbol introducedBy; boolean fromInterface, isAbstract, hole;
    }
    static final class Plan {
        final LinkedHashMap<String, Slot> slots = new LinkedHashMap<>();
        final List<Slot> forwards = new ArrayList<>(), abstracts = new ArrayList<>(), bridges = new ArrayList<>();
        final List<MethodSymbol[]> explicit = new ArrayList<>();   // {interface method, implementation}
    }
    final Map<ClassSymbol, Plan> plans = new HashMap<>();
    final Map<ClassSymbol, Set<String>> provided = new HashMap<>();
    /** Whether hand-written class text declares a member of this name. */
    boolean provides(ClassSymbol c, String name) {
        if (!provided.containsKey(c)) provided.put(c, provideNames(c));
        return provided.get(c).contains(name);
    }
    Set<String> provideNames(ClassSymbol k) {
            Set<String> r = new HashSet<>(); var m = java.util.regex.Pattern.compile("[@\\w]+").matcher(nativeText(k).text.toString().replaceAll("(?m)^/\\*gap .*$", ""));
            while (m.find()) r.add(m.group().replace("@", ""));
            Type up = types.supertype(k.type); if (up.hasTag(TypeTag.CLASS) && isNative((ClassSymbol) up.tsym)) { provides((ClassSymbol) up.tsym, ""); r.addAll(provided.get(up.tsym)); }
            return r;
    }
    boolean emits(MethodSymbol m) {
        ClassSymbol o = (ClassSymbol) m.owner;
        if (!isNative(o)) return reached.contains(m);
        // a helper constructor that only the hand-written layer may call is not Java's public one
        if (m.isConstructor() && (m.flags() & Flags.PUBLIC) != 0 && !nativeText(o).text.toString().contains("public " + o.name + "(")) return false;
        return provides(o, m.isConstructor() ? o.name.toString() : methodName(m));
    }

    Plan plan(ClassSymbol c) {
        Plan p = plans.get(c);
        if (p != null) return p;
        p = new Plan();
        Type sup = types.supertype(c.type);
        ClassSymbol base = sup.hasTag(TypeTag.CLASS) && sup.tsym != syms.objectType.tsym && !flat((ClassSymbol) sup.tsym).equals("java.lang.AbstractStringBuilder") ? (ClassSymbol) sup.tsym : null;
        if (base != null) for (Slot s : plan(base).slots.values()) p.slots.put(s.key, copy(s));
        List<Symbol> members = new ArrayList<>(); for (Symbol s : c.members().getSymbols()) members.add(0, s);
        for (Symbol s : members) if (s instanceof MethodSymbol m && isVirtual(m) && emits(m) && (m.flags() & (Flags.SYNTHETIC | Flags.BRIDGE)) == 0) {
            Slot old = p.slots.get(key(m));
            if (old == null) {
                Slot n = new Slot(); n.name = methodName(m); n.key = key(m); n.ret = objectRet(m); n.origin = m; n.impl = m; n.introducedBy = c;
                n.isAbstract = isAbstract(m); p.slots.put(n.key, n);
            } else { old.impl = m; old.isAbstract = isAbstract(m); }
        }
        for (Slot s : new ArrayList<>(p.slots.values())) if (s.introducedBy != c) {
            MethodSymbol i = impl(s.origin, c);
            if (i != null && i != s.impl && i.owner == c && !key(i).equals(s.key)) { s.impl = i; s.isAbstract = false; p.bridges.add(s); }
            else if (i != null && isInterface(i.owner) && i != s.impl) { s.impl = i; s.isAbstract = false; p.forwards.add(s); }
        }
        if (!isInterface(c)) for (ClassSymbol i : supers(c)) if (isInterface(i)) for (Symbol s : i.members().getSymbols())
            if (s instanceof MethodSymbol m && isVirtual(m) && emits(m) && interfaceRoot(m) == m && !overridesObject(m)) bind(c, base, m, p);
        plans.put(c, p);
        return p;
    }
    Slot copy(Slot s) {
        Slot n = new Slot(); n.name = s.name; n.key = s.key; n.ret = s.ret; n.origin = s.origin; n.impl = s.impl;
        n.introducedBy = s.introducedBy; n.fromInterface = s.fromInterface; n.isAbstract = s.isAbstract; return n;
    }
    void bind(ClassSymbol c, ClassSymbol base, MethodSymbol m, Plan p) {
        MethodSymbol i = impl(m, c);
        String k = key(m);
        Slot slot = p.slots.get(k);
        if (base != null && base.isSubClass(m.owner, types) && slot == null) {   // already implemented explicitly by the base
            MethodSymbol before = impl(m, base);
            if (before == i || i == null || before != null && key(before).equals(key(i)) && !isInterface(before.owner)) return;
        }
        if (slot != null && csKey(slot.ret).equals(csKey(objectRet(m)))) return;
        if (i == null || isAbstract(i) && isInterface(i.owner)) {
            if (slot != null) { p.explicit.add(new MethodSymbol[]{m, slot.impl}); return; }
            Slot n = fromInterface(c, m, null); n.isAbstract = true; p.slots.put(k, n); p.abstracts.add(n);
        } else if (isInterface(i.owner)) {
            if (slot != null) { p.explicit.add(new MethodSymbol[]{m, slot.impl}); return; }
            Slot n = fromInterface(c, m, i); p.slots.put(k, n); p.forwards.add(n);
        } else if (emits(i)) p.explicit.add(new MethodSymbol[]{m, i});
        else if (slot == null) { Slot n = fromInterface(c, m, null); n.hole = true; p.slots.put(k, n); p.abstracts.add(n); }   // the class is never created
    }
    Slot fromInterface(ClassSymbol c, MethodSymbol m, MethodSymbol impl) {
        Slot n = new Slot(); n.name = methodName(m); n.key = key(m); n.ret = objectRet(m); n.origin = m; n.impl = impl; n.introducedBy = c; n.fromInterface = true;
        return n;
    }
    boolean overridesObject(MethodSymbol m) {
        for (Symbol k : syms.objectType.tsym.members().getSymbolsByName(m.name))
            if (k instanceof MethodSymbol o && isVirtual(o) && (o.flags() & Flags.PUBLIC) != 0 && sameParams(m, o)) return true;
        return false;
    }
    boolean isClone(MethodSymbol m) { return m.name.contentEquals("clone") && m.type.getParameterTypes().isEmpty() && isVirtual(m); }
    Type objectRet(MethodSymbol m) { return isClone(m) ? syms.objectType : er(m.type.getReturnType()); }
    /** The C# return type callers of {@code m} observe. */
    Type ret(MethodSymbol m) {
        if (!isVirtual(m)) return er(m.type.getReturnType());
        if (isClone(m)) return syms.objectType;
        if (isInterface(m.owner)) return er(interfaceRoot(m).type.getReturnType());
        if (!frozen) return er(m.type.getReturnType());
        Slot s = plan((ClassSymbol) m.owner).slots.get(key(m));
        return s == null ? er(m.type.getReturnType()) : s.ret;
    }
}

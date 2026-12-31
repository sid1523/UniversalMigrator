import com.sun.source.tree.CaseTree;
import com.sun.source.tree.LambdaExpressionTree;
import com.sun.source.tree.MemberReferenceTree;
import com.sun.tools.javac.code.*;
import com.sun.tools.javac.code.Symbol.*;
import com.sun.tools.javac.tree.*;
import com.sun.tools.javac.tree.JCTree.*;
import java.util.*;

/** Turns attributed javac trees into C#. The scan pass runs the same code and only records uses. */
final class Emitter {
    record Code(String s, int p, Type t) { }
    static final int PRIMARY = 15, UNARY = 14, MUL = 12, ADD = 11, SHIFT = 10, REL = 9, EQ = 8, COND = 2, ASSIGN = 1;

    static final class Scope { final Set<String> open = new HashSet<>(), closed = new HashSet<>(); }
    static final class Ctx {
        ClassSymbol cls; String self = "this"; boolean superArgs, isStatic; Type ret; boolean yieldReturns;
        final ArrayDeque<Scope> scopes = new ArrayDeque<>(); Set<String> locals = Set.of();
        final Map<JCTree, String> labels = new HashMap<>(); final Set<String> usedLabels = new HashSet<>(), labelNames = new HashSet<>();
        int indent = 2; ArrayDeque<Held> held = new ArrayDeque<>();
    }

    final World w; final Types types; final Symtab syms;
    final Map<VarSymbol, String> localNames = new HashMap<>();
    Ctx ctx = new Ctx();
    Map<String, String> imports = new TreeMap<>();
    String namespace = ""; ClassSymbol fileTop;
    int temp;

    Emitter(World w) { this.w = w; types = w.types; syms = w.syms; w.emitter = this; }

    boolean idiomatic;
    final Map<String, Integer> idiomaticCounts = new LinkedHashMap<>();
    void countIdiomatic(String name) { if (w.frozen && idiomatic && !dependency()) idiomaticCounts.merge(name, 1, Integer::sum); }

    Code simplifyBoxUnbox(JCMethodInvocation t, MethodSymbol m, JCExpression recv, boolean stat) {
        if (stat || recv == null || !t.args.isEmpty()) return null;
        JCTree raw = TreeInfo.skipParens(recv);
        if (!(raw instanceof JCMethodInvocation inner) || inner.args.size() != 1) return null;
        JCTree innerMeth = TreeInfo.skipParens(inner.meth);
        if (innerMeth instanceof JCFieldAccess fa && !pure(fa.selected)) return null;
        Symbol s = TreeInfo.symbol(innerMeth);
        if (!(s instanceof MethodSymbol v) || (v.flags() & Flags.STATIC) == 0 || !v.name.contentEquals("valueOf")) return null;
        if (v.owner != m.owner) return null;
        Type prim = types.unboxedType(m.owner.type);
        if (!prim.isPrimitive()) return null;
        String expected = (prim.hasTag(TypeTag.BOOLEAN) ? "boolean" : prim.toString()) + "Value";
        if (!m.name.contentEquals(expected)) return null;
        JCExpression arg = inner.args.head;
        if (arg.type == null || !arg.type.isPrimitive() || !arg.type.hasTag(prim.getTag())) return null;
        countIdiomatic("redundant_boxing_unboxing");
        Code innerCode = gen(arg);
        String innerText = innerCode.p == PRIMARY && !innerCode.s.startsWith("(") ? innerCode.s : (innerCode.p == PRIMARY ? innerCode.s : "(" + innerCode.s + ")");
        return new Code(innerText, PRIMARY, prim.baseType());
    }

    Code nullCoalesce(JCConditional c) {
        Type r = w.er(c.type);
        if (!ref(r) || r.hasTag(TypeTag.BOT)) return null;
        JCTree q = TreeInfo.skipParens(c.cond);
        if (!(q instanceof JCBinary b) || (b.getTag() != JCTree.Tag.EQ && b.getTag() != JCTree.Tag.NE)) return null;
        boolean isEq = b.getTag() == JCTree.Tag.EQ;
        JCTree lhs = TreeInfo.skipParens(b.lhs), rhs = TreeInfo.skipParens(b.rhs);
        JCIdent ident = null;
        if (rhs.type != null && rhs.type.hasTag(TypeTag.BOT) && lhs instanceof JCIdent id) ident = id;
        else if (lhs.type != null && lhs.type.hasTag(TypeTag.BOT) && rhs instanceof JCIdent id) ident = id;
        if (ident == null || !(ident.sym instanceof VarSymbol v) || v.owner.kind == Kinds.Kind.TYP || isVolatile(ident)) return null;
        JCTree kept = TreeInfo.skipParens(isEq ? c.falsepart : c.truepart);
        if (!(kept instanceof JCIdent id2) || id2.sym != v) return null;
        JCExpression fallback = isEq ? c.truepart : c.falsepart;
        Code x = gen(ident);
        if (!ref(x.t) || !cs(x.t).equals(cs(r))) return null;
        Code fb = expr(fallback, c.type);
        if (!cs(fb.t).equals(cs(r)) || fb.t.hasTag(TypeTag.BOT)) fb = cast(fb, r);
        countIdiomatic("null_coalescing_ternary");
        return new Code("(" + x.s + " ?? (" + fb.s + "))", PRIMARY, r);
    }

    Boolean boolConst(JCTree t) {
        JCTree e = TreeInfo.skipParens(t);
        if (e instanceof JCLiteral lit && lit.type != null && lit.type.hasTag(TypeTag.BOOLEAN) && lit.value != null) {
            return ((Number) (lit.value instanceof Boolean b ? (b ? 1 : 0) : lit.value)).intValue() != 0;
        }
        return null;
    }

    Code boolTernary(JCConditional c) {
        Type r = w.er(c.type);
        if (!r.hasTag(TypeTag.BOOLEAN) || c.cond.type == null || !c.cond.type.hasTag(TypeTag.BOOLEAN)) return null;
        if (c.truepart.type == null || !c.truepart.type.hasTag(TypeTag.BOOLEAN) || c.falsepart.type == null || !c.falsepart.type.hasTag(TypeTag.BOOLEAN)) return null;
        Boolean a = boolConst(c.truepart), b = boolConst(c.falsepart);
        if (a == null || b == null || a.equals(b)) return null;
        Code cond = expr(c.cond, syms.booleanType);
        countIdiomatic("redundant_boolean_ternary");
        return a ? cond : new Code("!" + par(cond, UNARY), UNARY, syms.booleanType);
    }

    Boolean boolReturnValue(JCStatement s) {
        if (s instanceof JCBlock b) return b.stats.size() == 1 ? boolReturnValue(b.stats.head) : null;
        if (!(s instanceof JCReturn r) || r.expr == null) return null;
        return boolConst(r.expr);
    }

    boolean strictBoolReturn() {
        return ctx.ret != null && ctx.ret.hasTag(TypeTag.BOOLEAN)
            && (ctxRaw == null || ctxRaw.hasTag(TypeTag.BOOLEAN))
            && (lambdaRet.isEmpty() || lambdaRet.peek().hasTag(TypeTag.BOOLEAN));
    }

    boolean tryPatternMatchIf(JCIf i, StringBuilder o) {
        if (i.elsepart != null) return false;
        JCTree q = TreeInfo.skipParens(i.cond);
        if (!(q instanceof JCInstanceOf inst) || inst.pattern instanceof JCBindingPattern || !(inst.pattern instanceof JCExpression)) return false;
        Type e = w.er(inst.pattern.type);
        if (w.isObject(e) || objectLike(e) || (e.hasTag(TypeTag.CLASS) && w.isMapped(e.tsym))) return false;
        JCTree exprTree = TreeInfo.skipParens(inst.expr);
        if (!(exprTree instanceof JCIdent id) || !(id.sym instanceof VarSymbol xVar) || xVar.owner.kind == Kinds.Kind.TYP || isVolatile(id)) return false;
        if (!(i.thenpart instanceof JCBlock b) || b.stats.isEmpty()) return false;
        if (!(b.stats.head instanceof JCVariableDecl vd) || vd.init == null) return false;
        JCTree initTree = TreeInfo.skipParens(vd.init);
        if (!(initTree instanceof JCTypeCast tc)) return false;
        JCTree castExpr = TreeInfo.skipParens(tc.expr);
        if (!(castExpr instanceof JCIdent id2) || id2.sym != xVar) return false;
        if (!cs(tc.type).equals(cs(e)) || !cs(vd.sym.type).equals(cs(e))) return false;
        if (vd.sym.name == xVar.name) return false;
        String rawName = id(vd.sym.name.toString());
        for (Scope s : ctx.scopes) if (s.open.contains(rawName) || s.closed.contains(rawName)) return false;
        Code x = gen(inst.expr);
        String n = declare(vd.sym);
        countIdiomatic("pattern_match_is_cast");
        line(o, "if (" + par(x, REL) + " is " + cs(e) + " " + n + ") {");
        ctx.indent++; push();
        emitStatements(b.stats.tail, o);
        pop(); ctx.indent--;
        line(o, "}");
        return true;
    }

    void emitStatements(List<JCStatement> stats, StringBuilder o) {
        for (int idx = 0; idx < stats.size(); idx++) {
            JCStatement s = stats.get(idx);
            if (idiomatic && !dependency() && strictBoolReturn() && s instanceof JCIf i && i.elsepart == null && idx + 1 < stats.size()) {
                Boolean a = boolReturnValue(i.thenpart);
                Boolean b = boolReturnValue(stats.get(idx + 1));
                if (a != null && b != null && !a.equals(b) && i.cond.type != null && i.cond.type.hasTag(TypeTag.BOOLEAN)) {
                    Code cond = expr(i.cond, syms.booleanType);
                    countIdiomatic("redundant_boolean_return");
                    jump(null, a ? cond.s : "!" + par(cond, UNARY), "return;", o);
                    idx++;
                    continue;
                }
            }
            stmt(s, o);
        }
    }

    RuntimeException no(JCTree at, String m) { return new World.Unsupported(at, m); }

    // ================================================================ names and types
    static String id(String n) { return World.KEYWORDS.contains(n) ? "@" + n : n.replace('$', '_'); }
    static String ns(String p) { StringBuilder b = new StringBuilder(); for (String s : p.split("\\.")) b.append(b.length() == 0 ? "" : ".").append(id(s)); return b.toString(); }

    String simple(ClassSymbol c) {
        if (World.flat(c).equals("java.lang.System")) return "JavaSystem";
        if (c.owner.kind == Kinds.Kind.PCK || c.owner.kind == Kinds.Kind.TYP && !c.name.isEmpty()) {
            String n = id(c.name.toString());
            if (c.owner.kind == Kinds.Kind.TYP && c.owner.name == c.name) n += "_";
            return n;
        }
        String tail = World.flat(c).substring(World.flat(c.owner.enclClass()).length() + 1);
        if (c.name.isEmpty()) { ClassSymbol e = c.owner.enclClass(); String up = simple(e); return (up.startsWith("Anonymous") ? up + "_" : "Anonymous") + tail; }
        int d = 0; while (d < tail.length() && Character.isDigit(tail.charAt(d))) d++;
        return d == tail.length() ? "Anonymous" + tail : id(tail.substring(d)) + "_" + tail.substring(0, d);
    }
    Set<String> nestedNames; Map<String, Set<String>> packageTypes;
    void freeze() {
        nestedNames = new HashSet<>(); packageTypes = new HashMap<>();
        for (ClassSymbol c : w.live) if (c.owner.kind == Kinds.Kind.PCK)
            packageTypes.computeIfAbsent(c.packge().fullname.toString(), k -> new HashSet<>()).add(simple(c)); else nestedNames.add(simple(c));
    }
    /** Name of a class as seen from the current file; companion = static holder of an interface. */
    String name(ClassSymbol c, boolean companion) {
        w.useClass(c);
        if (c.owner.kind != Kinds.Kind.PCK) {
            ClassSymbol out = c.owner.enclClass();
            String prefix = name(out, w.isInterface(out));
            return prefix + "." + simple(c) + (companion ? "_" : "");
        }
        String s = simple(c) + (companion ? "_" : ""), pkg = c.packge().fullname.toString();
        if (!w.frozen) return s;
        String full = pkg.isEmpty() ? s : ns(pkg) + "." + s;
        boolean clash = nestedNames.contains(simple(c)) || w.allFieldNames.contains(s) || ctx.locals.contains(s);
        if (pkg.equals(namespace)) return clash ? "global::" + full : s;
        for (String p = namespace; !clash; p = p.substring(0, p.lastIndexOf('.'))) {
            if (packageTypes.getOrDefault(p, Set.of()).contains(simple(c)) && !p.equals(pkg)) clash = true;
            if (!p.contains(".")) break;
        }
        if (packageTypes.getOrDefault("", Set.of()).contains(simple(c))) clash = true;
        String old = clash ? null : imports.putIfAbsent(s, full);
        return clash || old != null && !old.equals(full) ? "global::" + full : s;
    }
    String holder(ClassSymbol c) { return name(c, w.isInterface(c)); }

    String cs(Type t) {
        t = w.er(t);
        return switch (t.getTag()) {
            case BYTE -> "sbyte"; case SHORT -> "short"; case CHAR -> "char"; case INT -> "int"; case LONG -> "long";
            case FLOAT -> "float"; case DOUBLE -> "double"; case BOOLEAN -> "bool"; case VOID -> "void";
            case ARRAY -> cs(types.elemtype(t)) + "[]";
            case BOT -> "object";
            case CLASS -> {
                w.useType(t);
                yield w.isObject(t) || w.isMapped(t.tsym) ? "object" : w.isString(t) ? "string" : name((ClassSymbol) t.tsym, false);
            }
            default -> throw new IllegalStateException("type " + t + " " + t.getTag());
        };
    }
    boolean ref(Type t) { return !t.isPrimitive() && !t.hasTag(TypeTag.VOID); }
    boolean objectLike(Type t) { return t.hasTag(TypeTag.CLASS) && (w.isObject(t) || w.isMapped(t.tsym)); }
    boolean assignable(Type from, Type to) {
        if (from.hasTag(TypeTag.BOT) || objectLike(to)) return true;
        if (objectLike(from)) return false;
        if (from.hasTag(TypeTag.ARRAY) && to.hasTag(TypeTag.ARRAY)) {
            Type a = types.elemtype(from), b = types.elemtype(to);
            return a.isPrimitive() || b.isPrimitive() ? types.isSameType(a, b) : assignable(w.er(a), w.er(b));
        }
        return types.isSubtype(w.er(from), w.er(to));
    }

    String fieldName(VarSymbol v) {
        String n = v.name.toString();
        if (w.isNative((ClassSymbol) v.owner)) return id(n);
        if ((v.flags() & (Flags.PRIVATE | Flags.STATIC)) == Flags.PRIVATE) return "_" + n.replace('$', '_');
        if (w.frozen && (w.methodNearby((ClassSymbol) v.owner, n) || nestedNames.contains(n) || v.owner.name.contentEquals(n))) return id(n) + "_";
        return id(n);
    }

    // ================================================================ literals
    static String quote(String s) {
        StringBuilder b = new StringBuilder("\"");
        for (char c : s.toCharArray()) b.append(esc(c, '"'));
        return b.append('"').toString();
    }
    static String esc(char c, char q) {
        return switch (c) {
            case '\n' -> "\\n"; case '\r' -> "\\r"; case '\t' -> "\\t"; case '\\' -> "\\\\"; case '\0' -> "\\u0000";
            default -> c == q ? "\\" + c : c < 32 || c > 126 ? String.format("\\u%04X", (int) c) : String.valueOf(c);
        };
    }
    Code literal(Object v, Type t) {
        t = w.er(t);
        switch (t.getTag()) {
            case BOOLEAN: return new Code(((Number) (v instanceof Boolean b ? (b ? 1 : 0) : v)).intValue() != 0 ? "true" : "false", PRIMARY, t);
            case CHAR: return new Code("'" + esc(v instanceof Character c ? c : (char) ((Number) v).intValue(), '\'') + "'", PRIMARY, t);
            case BYTE: case SHORT: case INT: case LONG: {
                long n = v instanceof Character c ? c : ((Number) v).longValue();
                String s = Long.toString(n) + (t.hasTag(TypeTag.LONG) ? "L" : "");
                return n < 0 ? new Code("(" + s + ")", PRIMARY, t) : new Code(s, PRIMARY, t);
            }
            case FLOAT: {
                float f = v instanceof Character c ? c : ((Number) v).floatValue();
                if (Float.isNaN(f)) return new Code("JRT.FloatNaN", PRIMARY, t);
                if (Float.isInfinite(f)) return new Code(f > 0 ? "float.PositiveInfinity" : "float.NegativeInfinity", PRIMARY, t);
                String s = f + "f"; return new Code(s.startsWith("-") ? "(" + s + ")" : s, PRIMARY, t);
            }
            case DOUBLE: {
                double d = v instanceof Character c ? c : ((Number) v).doubleValue();
                if (Double.isNaN(d)) return new Code("JRT.DoubleNaN", PRIMARY, t);
                if (Double.isInfinite(d)) return new Code(d > 0 ? "double.PositiveInfinity" : "double.NegativeInfinity", PRIMARY, t);
                String s = Double.toString(d); return new Code(s.startsWith("-") ? "(" + s + ")" : s, PRIMARY, t);
            }
            default: return new Code(quote((String) v), PRIMARY, syms.stringType);
        }
    }

    // ================================================================ conversions
    static String par(Code c, int min) { return c.p < min ? "(" + c.s + ")" : c.s; }
    Code cast(Code c, Type to) { return new Code("(" + cs(to) + ")" + par(c, UNARY), UNARY, w.er(to)); }
    ClassSymbol box(Type prim) { return types.boxedClass(prim); }
    MethodSymbol method(ClassSymbol c, String sig) {
        c.complete();
        for (Symbol s : c.members().getSymbols()) if (s instanceof MethodSymbol m && w.sig(m).equals(sig)) return m;
        throw new IllegalStateException("missing " + c + "#" + sig);
    }
    Code boxed(Code c, Type prim) {
        ClassSymbol b = box(prim); w.useMethod(method(b, "valueOf(" + prim.baseType() + ")"), false);
        return new Code(holder(b) + ".valueOf(" + (c.t != null && c.t.hasTag(prim.getTag()) ? c.s : "(" + cs(prim) + ")" + par(c, UNARY)) + ")", PRIMARY, b.type);
    }
    Code unboxed(Code c, Type javaType, Type hint) {
        Type u = types.unboxedType(javaType);
        if (!u.isPrimitive()) u = hint;   // cast from Object/Number to a primitive
        ClassSymbol b = box(u);
        String m = (u.hasTag(TypeTag.BOOLEAN) ? "boolean" : u.toString()) + "Value";
        w.useMethod(method(b, m + "()"), false);
        Code r = assignable(c.t, b.type) && !c.t.hasTag(TypeTag.BOT) ? c : cast(c, b.type);
        return new Code(par(r, PRIMARY) + "." + m + "()", PRIMARY, u.baseType());
    }
    static boolean widens(Type from, Type to) {
        TypeTag a = from.getTag(), b = to.getTag();
        if (a == b) return true;
        return switch (b) {
            case SHORT -> a == TypeTag.BYTE;
            case INT -> a == TypeTag.BYTE || a == TypeTag.SHORT || a == TypeTag.CHAR;
            case LONG -> a == TypeTag.BYTE || a == TypeTag.SHORT || a == TypeTag.CHAR || a == TypeTag.INT;
            case FLOAT -> a != TypeTag.DOUBLE && a != TypeTag.BOOLEAN; case DOUBLE -> a != TypeTag.BOOLEAN;
            default -> false;
        };
    }
    /** Assignment conversion of an expression with Java type {@code from} to {@code to}. */
    Code coerce(Code c, Type from, Type to) {
        to = w.er(to);
        if (to.hasTag(TypeTag.VOID)) return c;
        if (to.isPrimitive()) {
            if (ref(from)) { c = unboxed(c, from, to); from = c.t; }
            if (from.constValue() != null && !from.hasTag(to.getTag())) return literal(from.constValue(), to);
            if (widens(from, to)) return c.t.isPrimitive() && !widens(c.t, to) ? cast(c, to) : c;
            return narrow(c, from, to);
        }
        if (from.isPrimitive()) {
            Type u = types.unboxedType(to);
            if (u.isPrimitive() && !u.hasTag(from.getTag())) { c = from.constValue() != null ? literal(from.constValue(), u) : cast(c, u); return boxed(c, u); }
            return boxed(c, from.baseType());
        }
        return assignable(c.t, to) ? c : cast(c, to);
    }
    static final java.util.regex.Pattern CONSTANT_PARTS = java.util.regex.Pattern.compile("0[xX][0-9A-Fa-f]+L?|[0-9][0-9.]*(?:[eE][-+]?[0-9]+)?[LfdFD]?|\\((?:sbyte|short|char|int|long|float|double)\\)|(?:int|long)\\.M(?:in|ax)Value|(?:[A-Za-z_][A-Za-z0-9_:]*\\.)*[A-Z][A-Z0-9_]*(?![A-Za-z0-9_(.])|'[^']+'|unchecked");
    static boolean folds(String s) { return !CONSTANT_PARTS.matcher(s).replaceAll("").matches("(?s).*[A-Za-z_@\"].*"); }
    Code narrow(Code c, Type from, Type to) {
        if (from.hasTag(TypeTag.DOUBLE) || from.hasTag(TypeTag.FLOAT)) {
            if (to.hasTag(TypeTag.FLOAT)) return cast(c, to);
            if (to.hasTag(TypeTag.LONG)) return new Code("JRT.d2l(" + c.s + ")", PRIMARY, syms.longType);
            Code i = new Code("JRT.d2i(" + c.s + ")", PRIMARY, syms.intType);
            return to.hasTag(TypeTag.INT) ? i : cast(i, to);
        }
        // C# folds more than Java does and then rejects a constant that does not fit
        if (folds(c.s)) return new Code("unchecked(" + cast(c, to).s + ")", PRIMARY, to);
        return cast(c, to);
    }
    /** An array operand, cast back from object when its type was a type argument. */
    Code array(JCExpression t) { Code x = gen(t); return x.t != null && x.t.hasTag(TypeTag.ARRAY) ? x : coerce(x, t.type, w.er(t.type)); }
    Code expr(JCTree t, Type to) { return coerce(gen(t), t.type, to); }

    // ================================================================ scopes and locals
    void push() { ctx.scopes.push(new Scope()); }
    void pop() { Scope s = ctx.scopes.pop(); if (!ctx.scopes.isEmpty()) { ctx.scopes.peek().closed.addAll(s.open); ctx.scopes.peek().closed.addAll(s.closed); } }
    String fresh(String base) {
        String n = base; int k = 0;
        outer: while (true) {
            boolean bad = ctx.scopes.peek().closed.contains(n) || k > 0 && ctx.locals.contains(n);
            for (Scope s : ctx.scopes) if (s.open.contains(n)) bad = true;
            if (!bad) break;
            n = base + "_" + ++k;
        }
        ctx.scopes.peek().open.add(n);
        return n;
    }
    String declare(VarSymbol v) {
        String n = v.name.toString().equals("_") ? "unused" : id(v.name.toString()); n = fresh(n); localNames.put(v, n); return n;
    }
    String tmp(String base) { return fresh(base + "__"); }

    static Set<String> localsOf(JCTree t) {
        Set<String> r = new HashSet<>();
        new TreeScanner() {
            @Override public void visitVarDef(JCVariableDecl v) { if (v.sym == null || v.sym.owner.kind != Kinds.Kind.TYP) r.add(v.name.toString()); super.visitVarDef(v); }
        }.scan(t);
        return r;
    }

    // ================================================================ captured variables of local classes
    final Map<ClassSymbol, List<VarSymbol>> captured = new HashMap<>();
    boolean isLocal(ClassSymbol c) { return c.owner.kind != Kinds.Kind.TYP && c.owner.kind != Kinds.Kind.PCK; }
    List<VarSymbol> captures(ClassSymbol c) {
        List<VarSymbol> known = captured.get(c);
        if (known != null) return known;
        captured.put(c, List.of());
        LinkedHashSet<VarSymbol> free = new LinkedHashSet<>(); Set<VarSymbol> own = new HashSet<>();
        if (!isLocal(c)) return List.of();
        List<ClassSymbol> more = new ArrayList<>();
        new TreeScanner() {
            @Override public void visitVarDef(JCVariableDecl v) { own.add(v.sym); super.visitVarDef(v); }
            @Override public void visitBindingPattern(JCBindingPattern p) { own.add(p.var.sym); super.visitBindingPattern(p); }
            @Override public void visitIdent(JCIdent i) {
                if (i.sym instanceof VarSymbol v && v.owner.kind != Kinds.Kind.TYP && v.getConstValue() == null && !v.name.contentEquals("this") && !v.name.contentEquals("super")) free.add(v);
            }
            @Override public void visitNewClass(JCNewClass n) { super.visitNewClass(n); if (n.type.tsym instanceof ClassSymbol k && isLocal(k) && k != c) more.add(k); }
        }.scan(w.tree(c));
        if (types.supertype(c.type).tsym instanceof ClassSymbol k && isLocal(k)) more.add(k);
        for (ClassSymbol k : more) free.addAll(captures(k));
        free.removeAll(own);
        List<VarSymbol> r = new ArrayList<>(free); captured.put(c, r);
        return r;
    }
    boolean hasOuter(ClassSymbol c) { return c.type.getEnclosingType().hasTag(TypeTag.CLASS) && (c.flags() & (Flags.INTERFACE | Flags.NOOUTERTHIS)) == 0; }

    /** Path to the innermost enclosing instance that is a subclass of {@code owner}. */
    String path(JCTree at, ClassSymbol owner, boolean exact) {
        ClassSymbol c = ctx.cls; String p = ctx.superArgs ? null : ctx.self;
        while (true) {
            if (p != null && (exact ? c == owner : c.isSubClass(owner, types))) return p;
            if (!hasOuter(c)) throw no(at, "no enclosing instance of " + owner + " in " + ctx.cls);
            p = p == null ? "outerThis" : p.equals("this") ? (ctx.locals.contains("outerThis") ? "this.outerThis" : "outerThis") : p + ".outerThis";
            c = c.owner.enclClass();
        }
    }
    String member(JCTree at, ClassSymbol owner, String name) {
        String p = path(at, owner, false);
        String bare = name.startsWith("@") ? name.substring(1) : name;
        return p.equals("this") && !ctx.locals.contains(bare) ? name : p + "." + name;
    }
    void touch(Symbol s) {
        if ((s.flags() & Flags.PRIVATE) == 0 || !(s.owner instanceof ClassSymbol o)) return;
        for (Symbol k = ctx.cls; k != null && k.kind != Kinds.Kind.PCK; k = k.owner) if (k == o) { if (!w.isInterface(o)) return; }
        w.crossPrivate.add(s);
    }

    Code variable(JCTree at, VarSymbol v) {
        if (v.owner.kind == Kinds.Kind.TYP) return field(at, v, null);
        String n = localNames.get(v);
        ClassSymbol c = ctx.cls; String p = ctx.superArgs ? "" : ctx.self;
        while (isLocal(c) || hasOuter(c)) {
            if (isLocal(c) && captures(c).contains(v)) return new Code((p.isEmpty() || p.equals("this") ? "" : p + ".") + "val_" + v.name.toString().replace('$', '_'), PRIMARY, w.er(v.type));
            if (isLocal(c) && declaredIn(c, v)) break;
            if (!hasOuter(c)) break;
            p = p.isEmpty() || p.equals("this") ? "outerThis" : p + ".outerThis"; c = c.owner.enclClass();
        }
        if (n == null) throw no(at, "unknown variable " + v);
        return new Code(n, PRIMARY, w.er(v.type));
    }
    boolean declaredIn(ClassSymbol c, VarSymbol v) {
        boolean[] f = {false};
        new TreeScanner() { @Override public void visitVarDef(JCVariableDecl d) { if (d.sym == v) f[0] = true; super.visitVarDef(d); } }.scan(w.tree(c));
        return f[0];
    }
    /** Whether a class between the receiver's type and the owner declares another field of the same C# name. */
    boolean hides(Type site, VarSymbol v, String n) {
        for (Type t = site; t != null && t.hasTag(TypeTag.CLASS) && t.tsym != v.owner; t = types.supertype(t))
            for (Symbol s : t.tsym.members().getSymbolsByName(v.name)) if (s instanceof VarSymbol k && fieldName(k).equals(n)) return true;
        return false;
    }
    /** A static member reached through an instance: Java evaluates the instance first and discards it. */
    Code discarding(JCExpression receiver, Code member) {
        if (receiver == null || pure(receiver)) return member;
        return new Code("JRT.Then(" + gen(receiver).s + ", " + (member.t.hasTag(TypeTag.VOID) ? "() => " : "") + member.s + ")", PRIMARY, member.t);
    }
    Code field(JCTree at, VarSymbol v, JCExpression receiver) {
        ClassSymbol o = (ClassSymbol) v.owner; touch(v);
        if (w.isStatic(v) && v.getConstValue() == null && (w.isTrap(o) || w.isNative(o) && !w.provides(o, v.name.toString())))
            return trapValue(at, World.flat(o) + "#" + v.name, w.er(v.type));
        w.useField(v);
        String n = fieldName(v); Type t = w.er(v.type);
        if (w.isStatic(v)) return discarding(receiver, new Code(holder(o) + "." + n, PRIMARY, t));
        if (receiver == null) return new Code(member(at, o, n), PRIMARY, t);
        if (receiver instanceof JCIdent i && i.name.contentEquals("super")) return new Code("base." + n, PRIMARY, t);
        Code r = expr(receiver, o.type);
        if (r.t.tsym != o && hides(r.t, v, n)) r = new Code("(" + name(o, false) + ")" + par(r, UNARY), UNARY, w.er(o.type));
        return new Code(par(r, PRIMARY) + "." + n, PRIMARY, t);
    }

    /** A member with no C# counterpart: rejected in user code, a loud trap in runtime code. */
    Code trapValue(JCTree at, String what, Type t) {
        if (!dependency() && !w.accepted.contains(what)) throw no(at, "no C# counterpart for " + what);
        if (at != null) w.traps.putIfAbsent(what, (dependency() ? "used by " : "accepted, used by ") + ctx.cls);
        return new Code("JRT.TrapValue<" + (t.hasTag(TypeTag.VOID) || t.hasTag(TypeTag.BOT) ? "object" : cs(t)) + ">(" + quote(what) + ")", PRIMARY, t);
    }

    // ================================================================ expressions
    Code gen(JCTree t) {
        while (t instanceof JCParens p) t = p.expr;
        if (t instanceof JCExpression && t.type != null && t.type.constValue() != null && !(t instanceof JCAssign) && !(t instanceof JCUnary u && u.getTag().isIncOrDecUnaryOp())) {
            Symbol s = t instanceof JCIdent || t instanceof JCFieldAccess ? TreeInfo.symbol(t) : null;
            if (s instanceof VarSymbol v && v.owner.kind == Kinds.Kind.TYP && w.isStatic(v)) return field(t, v, null);
            return literal(t.type.constValue(), t.type);
        }
        return switch (t.getTag()) {
            case LITERAL -> new Code("null", PRIMARY, syms.botType);
            case IDENT -> read(t, ident((JCIdent) t));
            case SELECT -> read(t, select((JCFieldAccess) t));
            case APPLY -> apply((JCMethodInvocation) t);
            case NEWCLASS -> newClass((JCNewClass) t);
            case NEWARRAY -> newArray((JCNewArray) t);
            case INDEXED -> { JCArrayAccess a = (JCArrayAccess) t; boolean stored = written == TreeInfo.skipParens(t); Code x = array(a.indexed);
                Type of = w.er(types.elemtype(x.t)); String at = expr(a.index, syms.intType).s, row = par(x, PRIMARY);
                if (!observed("java.lang.ArrayIndexOutOfBoundsException")) yield new Code(row + "[" + at + "]", PRIMARY, of);
                if (pure(a.indexed)) yield new Code(row + "[JRT.At(" + at + ", " + row + ".Length)]", PRIMARY, of);
                yield new Code((stored ? "JRT.Item(" : "JRT.Read(") + x.s + ", " + at + ")", PRIMARY, of); }
            case ASSIGN -> { JCAssign a = (JCAssign) t;
                if (TreeInfo.skipParens(a.lhs) instanceof JCArrayAccess to && !(pure(to.indexed) && pure(a.rhs)) && observed("java.lang.ArrayIndexOutOfBoundsException")) {
                    Code x = array(to.indexed); Type of = w.er(types.elemtype(x.t));   // Java looks at the index after the value
                    yield new Code("JRT.Store(" + x.s + ", " + expr(to.index, syms.intType).s + ", " + coerce(coerce(gen(a.rhs), a.rhs.type, a.lhs.type), a.lhs.type, of).s + ")", PRIMARY, of);
                }
                Code l = target(a.lhs);
                yield written(a.lhs, new Code(l.s + " = " + coerce(coerce(gen(a.rhs), a.rhs.type, a.lhs.type), a.lhs.type, l.t).s, ASSIGN, l.t)); }
            case TYPECAST -> typeCast((JCTypeCast) t);
            case TYPETEST -> instanceOf((JCInstanceOf) t);
            case CONDEXPR -> {
                if (idiomatic && !dependency()) {
                    Code boolTern = boolTernary((JCConditional) t);
                    if (boolTern != null) yield boolTern;
                    Code coalesced = nullCoalesce((JCConditional) t);
                    if (coalesced != null) yield coalesced;
                }
                JCConditional c = (JCConditional) t; Type r = w.er(c.type);
                Code q = expr(c.cond, syms.booleanType), a = expr(c.truepart, c.type), b = expr(c.falsepart, c.type);   // condition first: it may declare pattern variables
                if (ref(r) || !a.t.hasTag(r.getTag())) { if (!cs(a.t).equals(cs(r)) || a.t.hasTag(TypeTag.BOT)) a = cast(a, r); }
                if (r.hasTag(TypeTag.BYTE) || r.hasTag(TypeTag.SHORT) || r.hasTag(TypeTag.CHAR)) {   // C# would widen a constant branch to int
                    if (c.truepart.type.constValue() != null) a = new Code("(" + cs(r) + ")" + "(" + a.s + ")", UNARY, r);
                    if (c.falsepart.type.constValue() != null) b = new Code("(" + cs(r) + ")" + "(" + b.s + ")", UNARY, r);
                }
                yield new Code(par(q, 3) + " ? " + par(a, COND) + " : " + par(b, COND), COND, r); }
            case LAMBDA -> lambda((JCLambda) t);
            case REFERENCE -> reference((JCMemberReference) t);
            case SWITCH_EXPRESSION -> switchExpression((JCSwitchExpression) t);
            default -> {
                if (t instanceof JCUnary u) yield unary(u);
                if (t instanceof JCBinary b) yield binary(b);
                if (t instanceof JCAssignOp a) yield assignOp(a);
                throw no(t, "expression " + t.getTag());
            }
        };
    }
    Code ident(JCIdent i) {
        if (i.name.contentEquals("this")) return new Code(ctx.self, PRIMARY, w.er(i.type));
        return variable(i, (VarSymbol) i.sym);
    }
    Code select(JCFieldAccess f) {
        String n = f.name.toString();
        if (n.equals("class")) { if (ctx.cls != null && w.isUser(ctx.cls) && f.selected.type.hasTag(TypeTag.CLASS) && f.selected.type.tsym instanceof ClassSymbol k) w.literal(k); return classLiteral(f.selected.type); }
        if (n.equals("this")) return new Code(path(f, (ClassSymbol) f.selected.type.tsym, true), PRIMARY, w.er(f.type));
        VarSymbol v = (VarSymbol) f.sym;
        if (v == syms.lengthVar) return new Code(par(array(f.selected), PRIMARY) + ".Length", PRIMARY, syms.intType);
        return field(f, v, f.selected);
    }
    Code classLiteral(Type t) {
        w.useNamed("java.lang.Class"); Type e = w.er(t); w.useType(e);
        String s = t.hasTag(TypeTag.VOID) ? "typeof(void)" : e.hasTag(TypeTag.CLASS) && !w.isObject(e) && !w.isString(e) ? "typeof(" + name((ClassSymbol) e.tsym, false) + ")" : "typeof(" + cs(e) + ")";
        return new Code(name(w.find("java.lang.Class"), false) + ".of(" + s + ")", PRIMARY, syms.classType);
    }

    static final Map<String, String> OPS = Map.of();
    Code unary(JCUnary u) {
        if (u.getTag().isIncOrDecUnaryOp()) return increment(u);
        Code a = expr(u.arg, u.operator.type.getParameterTypes().head); Type r = u.operator.type.getReturnType();
        String op = u.operator.name.toString();
        String s = par(a, UNARY); if (s.startsWith(op)) s = "(" + s + ")";
        return new Code(op + s, UNARY, w.er(r));
    }
    boolean pure(JCTree t) {
        t = TreeInfo.skipParens((JCExpression) t);
        if (t instanceof JCIdent || t instanceof JCLiteral) return true;
        if (t.type != null && t.type.constValue() != null) return true;
        if (t instanceof JCFieldAccess f) return f.sym == null || w.isStatic(f.sym) || pure(f.selected);
        if (t instanceof JCArrayAccess a) return pure(a.indexed) && pure(a.index);
        if (t instanceof JCBinary b) return pure(b.lhs) && pure(b.rhs) && !b.operator.name.contentEquals("/") && !b.operator.name.contentEquals("%");
        return false;
    }
    /** A volatile field that is translated here. */
    boolean isVolatile(JCTree t) { Symbol s = TreeInfo.symbol(TreeInfo.skipParens(t)); return s instanceof VarSymbol v && v.owner instanceof ClassSymbol c && (v.flags() & Flags.VOLATILE) != 0 && !w.isNative(c); }
    static boolean wide(Type t) { return t.hasTag(TypeTag.LONG) || t.hasTag(TypeTag.DOUBLE); }   // C# has no volatile fields of these
    JCTree written;
    Code read(JCTree t, Code c) { return t != written && wide(c.t) && isVolatile(t) ? new Code("JRT.Volatile(ref " + c.s + ")", PRIMARY, c.t) : c; }
    Code target(JCTree t) { written = TreeInfo.skipParens(t); return gen(t); }
    /** Java lets no later read pass a volatile write; C# does, unless a fence follows it. */
    Code written(JCTree t, Code c) { return isVolatile(t) ? new Code("JRT.Fenced(" + c.s + ")", PRIMARY, c.t) : c; }
    Code increment(JCUnary u) { return written(u.arg, stepped(u)); }
    Code stepped(JCUnary u) {
        Code l = target(u.arg); String op = u.operator.name.toString(); boolean post = u.getTag() == JCTree.Tag.POSTINC || u.getTag() == JCTree.Tag.POSTDEC;
        if (l.t.isPrimitive()) return post ? new Code(l.s + op, PRIMARY, l.t) : new Code(op + l.s, UNARY, l.t);
        Type prim = types.unboxedType(u.arg.type);
        Code old = unboxed(new Code("v__", PRIMARY, l.t), u.arg.type, prim);
        Code sum = new Code(old.s + (op.equals("++") ? " + 1" : " - 1"), ADD, types.unboxedType(u.arg.type).hasTag(TypeTag.LONG) ? syms.longType : syms.intType);
        Code next = coerce(boxed(new Code("(" + cs(prim) + ")(" + sum.s + ")", UNARY, prim), prim), u.arg.type, l.t);
        return new Code("JRT." + (post ? "PostUpdate" : "Update") + "(ref " + l.s + ", v__ => " + next.s + ")", PRIMARY, l.t);
    }

    static int prec(String op) {
        return switch (op) { case "*", "/", "%" -> MUL; case "+", "-" -> ADD; case "<<", ">>", ">>>" -> SHIFT; case "<", ">", "<=", ">=" -> REL;
            case "==", "!=" -> EQ; case "&" -> 7; case "^" -> 6; case "|" -> 5; case "&&" -> 4; case "||" -> 3; default -> throw new IllegalStateException(op); };
    }
    Code operate(JCTree at, String op, Code a, Code b, Type r, JCTree divisor) {
        int p = prec(op);
        if ((op.equals("/") || op.equals("%")) && (r.hasTag(TypeTag.INT) || r.hasTag(TypeTag.LONG))) {
            Object k = divisor == null || divisor.type == null ? null : divisor.type.constValue();
            if (!(k instanceof Number n && n.longValue() != 0 && n.longValue() != -1))
                return new Code("JRT." + (op.equals("/") ? "div" : "rem") + "(" + a.s + ", " + b.s + ")", PRIMARY, r);
        }
        String t = par(a, p) + " " + op + " " + par(b, p + 1);
        return (p == ADD || p == MUL) && r.isPrimitive() && folds(t) ? new Code("unchecked(" + t + ")", PRIMARY, r) : new Code(t, p, r);
    }
    Code binary(JCBinary b) {
        String op = b.operator.name.toString();
        if (b.type.tsym == syms.stringType.tsym && op.equals("+")) return concat(b);
        Type l = b.operator.type.getParameterTypes().head, r = b.operator.type.getParameterTypes().tail.head;
        if ((op.equals("==") || op.equals("!=")) && !l.isPrimitive()) {
            Code x = gen(b.lhs), y = gen(b.rhs);
            boolean nul = x.t.hasTag(TypeTag.BOT) || y.t.hasTag(TypeTag.BOT);
            if (!nul && b.lhs.type.isPrimitive()) x = coerce(x, b.lhs.type, syms.objectType);
            if (!nul && b.rhs.type.isPrimitive()) y = coerce(y, b.rhs.type, syms.objectType);
            if (!nul && !(cs(x.t).equals(cs(y.t)) && !w.isString(x.t))) { x = cast(x, syms.objectType); y = w.isString(y.t) ? cast(y, syms.objectType) : y; }
            return new Code(par(x, EQ) + " " + op + " " + par(y, EQ + 1), EQ, syms.booleanType);
        }
        Code x = expr(b.lhs, l), y = expr(b.rhs, r);
        if (prec(op) == SHIFT && r.hasTag(TypeTag.LONG)) y = b.rhs.type.constValue() != null ? literal(((Number) b.rhs.type.constValue()).intValue(), syms.intType) : narrow(y, syms.longType, syms.intType);
        return operate(b, op, x, y, w.er(b.operator.type.getReturnType()), b.rhs);
    }
    void flatten(JCTree t, List<JCTree> out) {
        JCTree s = TreeInfo.skipParens((JCExpression) t);
        if (s instanceof JCBinary b && b.type.constValue() == null && b.type.tsym == syms.stringType.tsym && b.operator.name.contentEquals("+")) { flatten(b.lhs, out); if (TreeInfo.skipParens(b.rhs) instanceof JCBinary) out.add(b.rhs); else flatten(b.rhs, out); }
        else out.add(s);
    }
    Code concat(JCBinary b) {
        List<JCTree> parts = new ArrayList<>(); flatten(b, parts);
        StringBuilder s = new StringBuilder();
        for (JCTree p : parts) s.append(s.length() == 0 ? "" : " + ").append(par(str(p), ADD + 1));
        return new Code(s.toString(), ADD, syms.stringType);
    }
    /** String conversion with Java's null and number formatting. */
    Code str(JCTree p) {
        if (p.type.constValue() != null && !p.type.isPrimitive()) return gen(p);
        if (p.type.constValue() != null) return literal(String.valueOf(p.type.stringValue()), syms.stringType);
        Code c = gen(p);
        if (TreeInfo.skipParens((JCExpression) p) instanceof JCBinary && w.isString(c.t)) return c;
        return strCode(c, p.type);
    }
    Code strCode(Code c, Type t) {
        if (t.hasTag(TypeTag.DOUBLE) || t.hasTag(TypeTag.FLOAT)) {
            ClassSymbol b = box(t); w.useMethod(method(b, "toString(" + t.baseType() + ")"), false);
            return new Code(holder(b) + ".toString(" + c.s + ")", PRIMARY, syms.stringType);
        }
        return new Code("JRT.str(" + c.s + ")", PRIMARY, syms.stringType);
    }
    Code assignOp(JCAssignOp a) { return written(a.lhs, updated(a)); }
    Code updated(JCAssignOp a) {
        String op = a.operator.name.toString(); Code l = target(a.lhs);
        if (w.isString(a.operator.type.getReturnType())) {
            Code r = str(a.rhs);
            if (pure(a.lhs)) return new Code(l.s + " = " + strCode(coerce(l, a.lhs.type, a.lhs.type), a.lhs.type).s + " + " + par(r, ADD + 1), ASSIGN, l.t);
            return new Code("JRT.Update(ref " + l.s + ", v__ => JRT.str(v__) + " + par(r, ADD + 1) + ")", PRIMARY, l.t);
        }
        Type p1 = a.operator.type.getParameterTypes().head, p2 = a.operator.type.getParameterTypes().tail.head, res = w.er(a.operator.type.getReturnType());
        Code r = expr(a.rhs, p2); boolean shift = prec(op) == SHIFT;
        if (shift && p2.hasTag(TypeTag.LONG)) r = a.rhs.type.constValue() != null ? literal(((Number) a.rhs.type.constValue()).intValue(), syms.intType) : narrow(r, syms.longType, syms.intType);
        boolean divides = (op.equals("/") || op.equals("%")) && !(a.rhs.type.constValue() instanceof Number n && n.longValue() != 0 && n.longValue() != -1) && (res.hasTag(TypeTag.INT) || res.hasTag(TypeTag.LONG));
        if (l.t.isPrimitive() && !divides && (l.t.hasTag(res.getTag()) || shift)) return new Code(l.s + " " + op + "= " + r.s, ASSIGN, l.t);
        boolean pure = pure(a.lhs);
        Code cur = coerce(pure ? l : new Code("v__", PRIMARY, l.t), a.lhs.type, p1);
        Code v = operate(a, op, cur, r, res, a.rhs);
        Type lp = a.lhs.type.isPrimitive() ? a.lhs.type : types.unboxedType(a.lhs.type);
        Code n = lp.hasTag(res.getTag()) ? v : narrow(v, res, lp);
        n = coerce(new Code(n.s, n.p, w.er(lp)), lp.baseType(), a.lhs.type);
        return pure ? new Code(l.s + " = " + n.s, ASSIGN, l.t) : new Code("JRT.Update(ref " + l.s + ", v__ => " + n.s + ")", PRIMARY, l.t);
    }

    Code typeCast(JCTypeCast c) {
        Type to = c.type, from = c.expr.type;
        if (idiomatic && !dependency()) {
            JCTree innerTree = TreeInfo.skipParens(c.expr);
            if (innerTree instanceof JCTypeCast innerCast && to.isPrimitive() == innerCast.type.isPrimitive() && cs(to).equals(cs(innerCast.type))) {
                countIdiomatic("redundant_double_cast");
                return gen(innerCast);
            }
        }
        Code x = gen(c.expr);
        if (to.isPrimitive()) {
            if (from.isPrimitive() && !widens(from, to)) return narrow(x, from, to);
            Code r = coerce(x, from, to);
            if (r.t.hasTag(to.getTag())) {
                if (from.isPrimitive() && from.hasTag(to.getTag()) && r == x) countIdiomatic("redundant_typed_cast");
                return r;
            }
            return cast(r, to);
        }
        if (from.isPrimitive()) return coerce(x, from, to);
        Type e = w.er(to);
        if (e.hasTag(TypeTag.CLASS) && w.isMapped(e.tsym) && !types.isSubtype(w.er(from), e) && !x.t.hasTag(TypeTag.BOT))
            return new Code("JRT.cast<" + name((ClassSymbol) e.tsym, false) + ">(" + x.s + ", " + stringIs(e) + ")", PRIMARY, e);
        if (!assignable(x.t, e) || x.t.hasTag(TypeTag.BOT)) return cast(x, e);
        boolean wider = e.hasTag(TypeTag.CLASS) && w.isMapped(e.tsym) || objectLike(x.t);
        // the cast may be what chooses an overload, so the code must have the type it claims
        if (wider && !cs(x.t).equals(cs(e))) return cast(x, e);
        if (!x.t.hasTag(TypeTag.BOT) && cs(x.t).equals(cs(e))) countIdiomatic("redundant_typed_cast");
        return new Code(x.s, x.p, wider ? e : x.t);
    }
    String stringIs(Type mapped) { return types.isSubtype(syms.stringType, mapped) ? "true" : "false"; }
    Code instanceOf(JCInstanceOf i) {
        Code x = gen(i.expr);
        if (i.pattern instanceof JCBindingPattern p) {
            String n = declare(p.var.sym); Type e = w.er(p.var.type);
            if (objectLike(e)) throw no(i, "pattern binding of " + e);
            return new Code(par(x, REL) + " is " + cs(e) + " " + n, REL, syms.booleanType);
        }
        if (!(i.pattern instanceof JCExpression)) throw no(i, "pattern " + i.pattern.getTag());
        Type e = w.er(i.pattern.type);
        if (w.isObject(e)) return new Code(par(x, EQ) + " != null", EQ, syms.booleanType);
        if (e.hasTag(TypeTag.CLASS) && w.isMapped(e.tsym))
            return new Code("JRT.isA<" + name((ClassSymbol) e.tsym, false) + ">(" + x.s + ", " + stringIs(e) + ")", PRIMARY, syms.booleanType);
        return new Code(par(x, REL) + " is " + cs(e), REL, syms.booleanType);
    }

    Code newArray(JCNewArray a) {
        Type t = w.er(a.type), el = types.elemtype(t);
        if (a.elems != null) {
            StringBuilder b = new StringBuilder("new " + cs(t) + " {"); boolean f = true; int col = 0;
            for (JCExpression e : a.elems) { String s = expr(e, el).s; b.append(f ? " " : ", "); if ((col += s.length() + 2) > 110) { b.append("\n").append("    ".repeat(ctx.indent + 1)); col = 0; } b.append(s); f = false; }
            return new Code(b.append(f ? "}" : " }").toString(), PRIMARY, t);
        }
        if (a.dims.size() == 1) {
            String e = cs(el); int k = e.indexOf('['); String base = k < 0 ? e : e.substring(0, k), rest = k < 0 ? "" : e.substring(k);
            return new Code("new " + base + "[" + (a.dims.head.type.constValue() instanceof Integer k0 && k0 < 0 ? "JRT.Size(" + k0 + ")" : (a.dims.head.type.constValue() == null && observed("java.lang.NegativeArraySizeException") ? "JRT.Size(" + expr(a.dims.head, syms.intType).s + ")" : expr(a.dims.head, syms.intType).s)) + "]" + rest, PRIMARY, t);
        }
        StringBuilder b = new StringBuilder(); for (JCExpression d : a.dims) b.append(", ").append(expr(d, syms.intType).s);
        return new Code("(" + cs(t) + ")JRT.newArray(typeof(" + cs(t) + ")" + b + ")", UNARY, t);
    }

    // ---------------------------------------------------------------- calls
    /** Arguments converted to the callee's erased parameter types, spelled so C# picks the same overload. */
    List<String> args(MethodSymbol m, com.sun.tools.javac.util.List<JCExpression> as, Type varargs) {
        List<Type> ps = new ArrayList<>(w.er(m.type).getParameterTypes()); List<String> r = new ArrayList<>();
        if (w.isEnum((ClassSymbol) m.owner) && m.isConstructor() && ps.size() > as.size() + 1 && false) ps = ps.subList(2, ps.size());
        boolean strict = overloaded(m);
        int n = varargs == null ? as.size() : ps.size() - 1, k = 0;
        for (JCExpression a : as) {
            if (varargs != null && k == n) break;
            Code c = expr(a, ps.get(k)); r.add(strict ? exact(c, ps.get(k), m, k).s : c.s); k++;
        }
        if (varargs != null) {
            Type el = w.er(varargs); StringBuilder b = new StringBuilder("new " + cs(new Type.ArrayType(el, syms.arrayClass)) + " {"); boolean f = true;   // a T... that is known to be String... here makes a String[]
            int i = 0; for (JCExpression a : as) if (i++ >= n) { b.append(f ? " " : ", ").append(expr(a, el).s); f = false; }
            r.add(b.append(f ? "}" : " }").toString());
        }
        return r;
    }
    Code exact(Code c, Type p, MethodSymbol m, int idx) {
        boolean same = !c.t.hasTag(TypeTag.BOT) && (p.isPrimitive() ? c.t.hasTag(p.getTag()) && !(c.t.hasTag(TypeTag.BYTE) || c.t.hasTag(TypeTag.SHORT)) : cs(c.t).equals(cs(p)));
        if (same) return c;
        if (idiomatic && !dependency() && unambiguousArgCast(c, p, m, idx)) {
            countIdiomatic("redundant_typed_cast");
            return c;
        }
        return cast(c, p);
    }
    /** True when omitting a widening reference cast on arg {@code idx} of {@code m} cannot match any other same-arity overload in C#. */
    boolean unambiguousArgCast(Code c, Type p, MethodSymbol m, int idx) {
        if (c.t == null || c.t.hasTag(TypeTag.BOT) || p.isPrimitive() || c.t.isPrimitive()) return false;
        if (objectLike(c.t) || !assignable(c.t, p)) return false;
        ClassSymbol o = (ClassSymbol) m.owner;
        List<ClassSymbol> scope = new ArrayList<>(); scope.add(o); if (!m.isConstructor()) scope.addAll(w.supers(o));
        // C# looks at the receiver's own class first, and that may be any subclass with an overload of its own
        if (!m.isConstructor()) for (ClassSymbol k : w.live) if (k != o && k.isSubClass(o, types)) scope.add(k);
        String name = m.isConstructor() ? null : w.methodName(m);
        int arity = m.type.getParameterTypes().size();
        List<String> mine = w.params(m);
        for (ClassSymbol s : scope) for (Symbol sym : s.members().getSymbolsByName(m.name)) {
            if (!(sym instanceof MethodSymbol k)) continue;
            if (k.type.getParameterTypes().size() != arity) continue;
            if (name != null && !w.methodName(k).equals(name)) continue;
            if (w.params(k).equals(mine)) continue;
            Type q = w.er(k.type).getParameterTypes().get(idx);
            if (q.isPrimitive()) continue;
            if (objectLike(q)) return false;
            if (!q.hasTag(TypeTag.CLASS) && !q.hasTag(TypeTag.ARRAY)) return false;
            if (assignable(c.t, q)) return false;
        }
        return true;
    }
    boolean overloaded(MethodSymbol m) {
        int n = 0; ClassSymbol o = (ClassSymbol) m.owner;
        List<ClassSymbol> scope = new ArrayList<>(); scope.add(o); if (!m.isConstructor()) scope.addAll(w.supers(o));
        String name = m.isConstructor() ? null : w.methodName(m);
        Set<String> seen = new HashSet<>();
        for (ClassSymbol c : scope) for (Symbol s : c.members().getSymbolsByName(m.name))
            if (s instanceof MethodSymbol k && k.type.getParameterTypes().size() == m.type.getParameterTypes().size() && (name == null || w.methodName(k).equals(name))) seen.add(w.params(k).toString());
        return seen.size() > 1;
    }

    /**
     * The class to call {@code m} through when the receiver's own class would lead C# to another method: once a subclass has
     * an overload that fits, C# no longer looks at inherited ones, not even at one that fits better. Null when there is no such overload.
     */
    ClassSymbol hiddenBy(MethodSymbol m, Symbol site) {
        if (!w.frozen || !(site instanceof ClassSymbol from) || (m.flags() & Flags.STATIC) != 0 || m.type.getParameterTypes().isEmpty()) return null;
        ClassSymbol owner = w.isInterface(m.owner) ? (ClassSymbol) w.interfaceRoot(m).owner : introducer(m); String name = w.methodName(m);
        List<ClassSymbol> chain = new ArrayList<>(w.supers(from)); chain.add(from);
        for (ClassSymbol c : chain) if (c != owner && c.isSubClass(owner, types)) {
            List<MethodSymbol> own = new ArrayList<>(); for (Symbol k : c.members().getSymbolsByName(m.name)) if (k instanceof MethodSymbol o && w.emits(o) && (w.isInterface(c) || introducer(o) == c)) own.add(o);
            if (!w.isInterface(c) && !w.isNative(c)) for (World.Slot k : w.plan(c).abstracts) if (k.origin.name == m.name) own.add(k.origin);
            for (MethodSymbol o : own) if (w.methodName(o).equals(name) && !w.sameParams(o, m) && takes(o, m)) return owner;
        }
        return null;
    }
    /** The innermost enclosing class that has the member, as Java looks it up. */
    ClassSymbol site(MethodSymbol m) { ClassSymbol c = ctx.cls; while (!c.isSubClass(m.owner, types) && c.owner.enclClass() != null && c.owner.enclClass() != c) c = c.owner.enclClass(); return c; }
    /** The class whose C# declaration of {@code m} is not an override. */
    ClassSymbol introducer(MethodSymbol m) {
        ClassSymbol best = (ClassSymbol) m.owner; if (!World.isVirtual(m) || w.isInterface(best)) return best;
        for (ClassSymbol c : w.supers((ClassSymbol) m.owner)) if (!w.isInterface(c) && c != syms.objectType.tsym) for (Symbol k : c.members().getSymbolsByName(m.name))
            if (k instanceof MethodSymbol o && World.isVirtual(o) && w.sameParams(m, o) && m.overrides(o, m.owner.enclClass(), types, false) && w.emits(o) && best.isSubClass(c, types)) best = c;
        return best;
    }
    /** Whether C# would accept arguments of {@code m}'s types for {@code o}. */
    boolean takes(MethodSymbol o, MethodSymbol m) {
        List<Type> to = w.er(o.type).getParameterTypes(), from = w.er(m.type).getParameterTypes(); if (to.size() != from.size()) return false;
        for (int i = 0; i < to.size(); i++) {
            Type a = from.get(i), b = to.get(i); if (cs(a).equals(cs(b)) || cs(b).equals("object")) continue;
            if (a.hasTag(TypeTag.INT) && (b.hasTag(TypeTag.BYTE) || b.hasTag(TypeTag.SHORT))) continue;   // C# narrows a constant
            if (a.isPrimitive() != b.isPrimitive() || !types.isSubtype(a, b)) return false;
        }
        return true;
    }

    static final Set<String> OBJECT = Set.of("toString", "equals", "hashCode", "getClass", "wait", "notify", "notifyAll");
    Code apply(JCMethodInvocation t) {
        JCExpression meth = (JCExpression) TreeInfo.skipParens(t.meth); MethodSymbol m = (MethodSymbol) TreeInfo.symbol(meth);
        String constant = w.overrides.consts.get(World.flat(m.owner.enclClass()) + "#" + w.sig(m));
        if (constant != null) return new Code(constant, PRIMARY, constant.equals("null") ? syms.botType : w.er(m.type.getReturnType()));
        JCExpression recv = meth instanceof JCFieldAccess f ? f.selected : null;
        boolean sup = recv != null && (TreeInfo.name(recv) != null && TreeInfo.name(recv).contentEquals("super"));
        ClassSymbol o = (ClassSymbol) m.owner; touch(m);
        if (m.owner == syms.arrayClass || recv != null && recv.type != null && recv.type.hasTag(TypeTag.ARRAY) && m.name.contentEquals("clone"))
        {
            Code r = gen(recv); if (!r.t.hasTag(TypeTag.ARRAY)) r = cast(r, w.er(recv.type));   // from a generic method, which returns object
            return new Code("(" + cs(recv.type) + ")" + par(r, PRIMARY) + ".Clone()", UNARY, w.er(recv.type));
        }
        boolean stat = (m.flags() & Flags.STATIC) != 0;
        if (idiomatic && !dependency()) {
            Code unboxedLit = simplifyBoxUnbox(t, m, recv, stat);
            if (unboxedLit != null) return unboxedLit;
        }
        if (!stat) {
            Code special = objectCall(t, m, recv, sup);
            if (special != null) return special;
        }
        if (w.isNative(o) && !w.emits(m)) return trapValue(t, World.flat(o) + "#" + w.sig(m), w.er(m.type.getReturnType()));
        w.useMethod(m, !sup && World.isVirtual(m));
        List<String> as = args(m, t.args, t.varargsElement); Type ret = w.ret(m); String n = id(w.methodName(m)), list = caller(m, String.join(", ", as));
        if (stat && w.traced && w.isUser(ctx.cls) && World.flat(o).equals("java.lang.System") && Set.of("currentTimeMillis", "nanoTime", "identityHashCode").contains(m.name.toString())) return new Code("JRT_Trace." + m.name + "(" + list + ")", PRIMARY, ret);
        if (stat) return discarding(recv, new Code(holder(o) + "." + n + "(" + list + ")", PRIMARY, ret));
        if (sup) {
            JCExpression q = recv instanceof JCFieldAccess f ? f.selected : null;
            if (w.isInterface(o)) return new Code(holder(o) + "." + n + "_default(" + ctx.self + (as.isEmpty() ? "" : ", ") + list + ")", PRIMARY, ret);
            if (q != null && q.type.tsym != ctx.cls) throw no(t, "super call on an enclosing instance");
            if (ctx.self.equals("self")) throw no(t, "super call in extension context");
            if (hiddenBy(m, types.supertype(ctx.cls.type).tsym) != null) throw no(t, "a super call that C# would give to another overload");
            return new Code("base." + n + "(" + list + ")", PRIMARY, ret);
        }
        if (o == syms.stringType.tsym) {
            Code r = recv == null ? new Code(path(t, o, false), PRIMARY, syms.stringType) : expr(recv, syms.stringType);
            stringMethods = true;
            if (n.equals("length")) return new Code(par(r, PRIMARY) + ".Length", PRIMARY, ret);
            return new Code(par(r, PRIMARY) + "." + n + "(" + list + ")", PRIMARY, ret);
        }
        if (w.isInterface(o) && (m.flags() & Flags.PRIVATE) != 0)
            return new Code(holder(o) + "." + n + "_default(" + (recv == null ? path(t, o, false) : expr(recv, o.type).s) + (as.isEmpty() ? "" : ", ") + list + ")", PRIMARY, ret);
        if (recv == null) {
            if (w.isMapped(o)) return dispatch(m, path(t, o, false), list, ret);
            String p = path(t, o, false);
            if (p.equals(ctx.self) && isAmbiguous(m, ctx.cls)) return new Code("((" + name((ClassSymbol) w.interfaceRoot(m).owner, false) + ")" + p + ")." + n + "(" + list + ")", PRIMARY, ret);
            ClassSymbol through = hiddenBy(m, site(m)); if (through != null) return new Code("((" + name(through, false) + ")" + p + ")." + n + "(" + list + ")", PRIMARY, ret);
            return new Code((p.equals("this") && !ctx.locals.contains(n.startsWith("@") ? n.substring(1) : n) ? "" : p + ".") + n + "(" + list + ")", PRIMARY, ret);
        }
        if (w.isMapped(o)) {
            if (w.isString(recv.type)) throw no(t, "mapped receiver");
            return dispatch(m, gen(recv).s, list, ret);
        }
        Code r = expr(recv, o.type);
        if (r.t.hasTag(TypeTag.CLASS) && w.isInterface(r.t.tsym) && isAmbiguous(m, (ClassSymbol) r.t.tsym)) r = cast(r, w.interfaceRoot(m).owner.type);
        else if (r.t.hasTag(TypeTag.CLASS)) { ClassSymbol through = hiddenBy(m, r.t.tsym); if (through != null) r = new Code("(" + name(through, false) + ")" + par(r, UNARY), UNARY, w.er(through.type)); }
        return new Code(par(r, PRIMARY) + "." + n + "(" + list + ")", PRIMARY, ret);
    }
    boolean stringMethods;
    boolean isAmbiguous(MethodSymbol m, ClassSymbol site) {
        if (!w.isInterface(site) || !w.frozen) return false;
        Set<ClassSymbol> roots = new HashSet<>(); List<ClassSymbol> all = new ArrayList<>(w.supers(site)); all.add(site);
        for (ClassSymbol c : all) if (w.isInterface(c)) for (Symbol s : c.members().getSymbolsByName(m.name))
            if (s instanceof MethodSymbol k && World.isVirtual(k) && w.sameParams(k, m) && w.emits(k)) roots.add((ClassSymbol) w.interfaceRoot(k).owner);
        return roots.size() > 1;
    }
    final Set<MethodSymbol> dispatchers = new LinkedHashSet<>();
    Code dispatch(MethodSymbol m, String recv, String list, Type ret) {
        ClassSymbol o = (ClassSymbol) m.owner; dispatchers.add(m);
        MethodSymbol i = types.isSubtype(syms.stringType, w.er(o.type)) ? w.impl(m, (ClassSymbol) syms.stringType.tsym) : null;
        if (i != null) w.useMethod(i, false);
        return new Code(name(o, true) + "." + id(w.methodName(m)) + "(" + recv + (list.isEmpty() ? "" : ", ") + list + ")", PRIMARY, ret);
    }
    Code objectCall(JCMethodInvocation t, MethodSymbol m, JCExpression recv, boolean sup) {
        String n = m.name.toString();
        if (!OBJECT.contains(n) && !(n.equals("clone") && m.type.getParameterTypes().isEmpty()) && !n.equals("finalize")) return null;
        if (n.equals("finalize") && m.type.getParameterTypes().isEmpty()) return sup ? new Code("JRT.nop()", PRIMARY, syms.voidType) : null;
        boolean overridesObj = m.owner == syms.objectType.tsym || w.overridesObject(m) || n.equals("clone");
        if (!overridesObj) return null;
        ClassSymbol o = (ClassSymbol) m.owner;
        if (sup) {
            if (o != syms.objectType.tsym) return null;
            return switch (n) {
                case "toString" -> new Code("JRT.identityString(this)", PRIMARY, syms.stringType);
                case "hashCode" -> new Code("JRT.identityHash(this)", PRIMARY, syms.intType);
                case "equals" -> new Code("(object)this == " + par(expr(t.args.head, syms.objectType), EQ + 1), EQ, syms.booleanType);
                case "clone" -> new Code("base.clone()", PRIMARY, syms.objectType);
                default -> throw no(t, "super." + n);
            };
        }
        if (recv == null && m.owner != syms.objectType.tsym && (n.equals("clone"))) return null;
        Code r; Type rt;
        if (recv == null) {
            ClassSymbol k = ctx.cls;   // innermost enclosing class has the member
            r = new Code(ctx.superArgs ? "outerThis" : ctx.self, PRIMARY, w.er(k.type));
            if (o != syms.objectType.tsym) r = new Code(path(t, o, false), PRIMARY, w.er(o.type));
        } else r = gen(recv);
        rt = r.t; boolean str = w.isString(recv != null ? w.er(recv.type) : rt) || w.isString(rt);
        boolean typed = rt.hasTag(TypeTag.CLASS) && !objectLike(rt) && !w.isInterface(rt.tsym) && !str;
        if (m.owner != syms.objectType.tsym) w.useMethod(m, true);
        String s = par(r, PRIMARY);
        switch (n) {
            case "getClass": w.useNamed("java.lang.Class"); return new Code(name(w.find("java.lang.Class"), false) + ".of(" + s + ".GetType())", PRIMARY, syms.classType);
            case "toString": return str ? new Code("JRT.nonNull(" + r.s + ")", PRIMARY, syms.stringType) : typed ? new Code(s + ".ToString()", PRIMARY, syms.stringType) : new Code("JRT.toString(" + r.s + ")", PRIMARY, syms.stringType);
            case "hashCode": return typed ? new Code(s + ".GetHashCode()", PRIMARY, syms.intType) : new Code("JRT.hashCode(" + r.s + ")", PRIMARY, syms.intType);
            case "equals": { String a = expr(t.args.head, syms.objectType).s; return typed ? new Code(s + ".Equals(" + a + ")", PRIMARY, syms.booleanType) : new Code("JRT.equals(" + r.s + ", " + a + ")", PRIMARY, syms.booleanType); }
            case "clone": w.useMethod(m, true); return m.owner == syms.objectType.tsym ? new Code(s + ".clone()", PRIMARY, syms.objectType) : null;
            default: {
                StringBuilder a = new StringBuilder(r.s); for (JCExpression e : t.args) a.append(", ").append(expr(e, syms.longType).s);
                return new Code("JRT." + n + (n.equals("wait") ? "_" : "") + "(" + a + ")", PRIMARY, syms.voidType);
            }
        }
    }

    Code newClass(JCNewClass n) {
        ClassSymbol c = (ClassSymbol) n.type.tsym; if (n.def != null) c = n.def.sym;
        MethodSymbol k = (MethodSymbol) n.constructor; touch(k);
        if (c == syms.objectType.tsym) return new Code("new object()", PRIMARY, syms.objectType);
        if (c == syms.stringType.tsym) {
            w.useMethod(k, false); List<String> as = args(k, n.args, n.varargsElement);
            return new Code(name(c, false) + ".@new(" + String.join(", ", as) + ")", PRIMARY, syms.stringType);
        }
        w.useNew(c, k);
        List<String> as = new ArrayList<>();
        if (hasOuter(c)) as.add(n.encl != null ? expr(n.encl, c.owner.enclClass().type).s : path(n, c.owner.enclClass(), false));
        as.addAll(args(k, n.args, n.varargsElement)); addCaptures(n, c, as); if (w.ctorCollides(k)) as.add("default(Tag" + k.type.getParameterTypes().size() + ")".replace("Tag", "JRT.Tag"));
        if (w.ctorCollides(k)) { as.remove(as.size() - 1); as.add("default(JRT.Tag)"); }
        return new Code("new " + name(c, false) + "(" + String.join(", ", as) + ")", PRIMARY, w.er(c.type));
    }
    void addCaptures(JCTree at, ClassSymbol c, List<String> as) { for (VarSymbol v : captures(c)) as.add(variable(at, v).s); }

    // ---------------------------------------------------------------- lambdas
    MethodSymbol descriptor(Type fi) { return (MethodSymbol) types.findDescriptorSymbol(w.er(fi).tsym); }
    Type functional(Type t) {
        if (t.isIntersection()) for (Type i : types.directSupertypes(t)) if (i.tsym != syms.objectType.tsym && types.isFunctionalInterface(i.tsym)) return i;
        return t;
    }
    String adapter(Type fi) { ClassSymbol f = (ClassSymbol) w.er(fi).tsym; w.useLambda(f); return name(f, true) + ".Lambda"; }
    Type lambdaParam(MethodSymbol d, int i) { return w.er(w.interfaceRoot(d).type).getParameterTypes().get(i); }

    Code lambda(JCLambda l) {
        Type fi = functional(l.target != null ? l.target : l.type); MethodSymbol d = descriptor(fi); w.useMethod(d, true);
        Type ret = w.er(types.findDescriptorType(fi).getReturnType()), rawRet = w.ret(d);
        Type oldRet = ctx.ret; boolean oldYield = ctx.yieldReturns; ctx.ret = ret.hasTag(TypeTag.VOID) ? syms.voidType : rawRet; ctx.yieldReturns = false;
        Type declaredRet = types.findDescriptorType(fi).getReturnType();
        push();
        List<String> ps = new ArrayList<>(); StringBuilder pre = new StringBuilder(); int i = 0; String pad = "    ".repeat(ctx.indent + 1);
        for (JCVariableDecl p : l.params) {
            Type raw = lambdaParam(d, i++), act = w.er(p.sym.type);
            String n = declare(p.sym);
            if (cs(raw).equals(cs(act)) || objectLike(act)) ps.add(n);
            else { String q = tmp(n.replace("@", "")); ps.add(q); pre.append(pad).append(cs(act)).append(' ').append(n).append(" = ").append(coerce(new Code(q, PRIMARY, raw), types.isSameType(raw, act) ? raw : p.sym.type, act).s).append(";\n"); }
        }
        String head = (ps.size() == 1 ? ps.get(0) : "(" + String.join(", ", ps) + ")") + " => ", body;
        lambdaRet.push(declaredRet);
        if (l.getBodyKind() == LambdaExpressionTree.BodyKind.EXPRESSION) {
            boolean isVoid = ret.hasTag(TypeTag.VOID);
            if (pre.length() == 0) { Code c = isVoid ? gen(l.body) : lambdaResult(l.body, declaredRet, rawRet); body = isVoid ? voidExpr(l.body, c) : par(c, ASSIGN); }
            else { ctx.indent++; Code c = isVoid ? gen(l.body) : lambdaResult(l.body, declaredRet, rawRet); ctx.indent--; body = "{\n" + pre + pad + (isVoid ? voidExpr(l.body, c) : "return " + c.s) + ";\n" + "    ".repeat(ctx.indent) + "}"; }
        } else {
            StringBuilder b = new StringBuilder("{\n").append(pre); ctx.indent++;
            emitStatements(((JCBlock) l.body).stats, b);
            ctx.indent--; body = b.append("    ".repeat(ctx.indent)).append("}").toString();
        }
        lambdaRet.pop(); pop(); ctx.ret = oldRet; ctx.yieldReturns = oldYield;
        return new Code("new " + adapter(fi) + "(" + head + body + ")", PRIMARY, w.er(fi));
    }
    final ArrayDeque<Type> lambdaRet = new ArrayDeque<>();
    Code lambdaResult(JCTree body, Type declared, Type raw) { return coerce(coerce(gen(body), body.type, declared), w.er(declared), raw); }
    /** Whether the text is one parenthesised expression, which C# does not accept as a statement. */
    static boolean wrapped(String s) {
        if (!s.startsWith("(")) return false;
        int depth = 0;
        for (int i = 0; i < s.length(); i++) {
            char ch = s.charAt(i);
            if (ch == '"' || ch == '\'') { for (i++; i < s.length() && s.charAt(i) != ch; i++) if (s.charAt(i) == '\\') i++; }
            else if (ch == '(') depth++; else if (ch == ')' && --depth == 0) return i == s.length() - 1;
        }
        return false;
    }
    String voidExpr(JCTree t, Code c) {
        JCTree x = TreeInfo.skipParens((JCExpression) t);
        boolean stmt = x instanceof JCAssign || x instanceof JCAssignOp || x instanceof JCUnary u && u.getTag().isIncOrDecUnaryOp() || x instanceof JCNewClass || c.p == PRIMARY && c.s.endsWith(")") && !wrapped(c.s);
        return stmt ? c.s : "_ = " + c.s;
    }

    Code reference(JCMemberReference r) {
        Type fi = functional(r.target != null ? r.target : r.type); MethodSymbol d = descriptor(fi); w.useMethod(d, true);
        Type dt = types.findDescriptorType(fi); Type rawRet = w.ret(d); boolean isVoid = dt.getReturnType().hasTag(TypeTag.VOID);
        push();
        List<String> ps = new ArrayList<>(); List<Code> vals = new ArrayList<>(); List<Type> pts = new ArrayList<>(dt.getParameterTypes());
        for (int i = 0; i < pts.size(); i++) { String n = tmp("abcdefgh".substring(i % 8, i % 8 + 1)); ps.add(n); vals.add(new Code(n, PRIMARY, lambdaParam(d, i))); }
        String recvLet = null, recvVal = null; Code result; Type resType;
        MethodSymbol m = r.sym instanceof MethodSymbol x ? x : null; Type site = r.expr.type;
        if (r.getMode() == MemberReferenceTree.ReferenceMode.NEW) {
            if (site.hasTag(TypeTag.ARRAY)) {
                String e = cs(types.elemtype(site)); int k = e.indexOf('[');
                result = new Code("new " + (k < 0 ? e : e.substring(0, k)) + "[" + coerce(vals.get(0), pts.get(0), syms.intType).s + "]" + (k < 0 ? "" : e.substring(k)), PRIMARY, w.er(site));
            } else {
                ClassSymbol c = (ClassSymbol) site.tsym; touch(m);
                if (c == syms.objectType.tsym) result = new Code("new object()", PRIMARY, syms.objectType);
                else {
                    List<String> as = new ArrayList<>(); boolean str = c == syms.stringType.tsym;
                    if (str) w.useMethod(m, false); else w.useNew(c, m);
                    if (hasOuter(c)) as.add(path(r, c.owner.enclClass(), false));
                    as.addAll(refArgs(m, vals, pts, 0, r.varargsElement)); addCaptures(r, c, as); if (w.ctorCollides(m)) as.add("default(JRT.Tag)");
                    result = new Code((str ? name(c, false) + ".@new(" : "new " + name(c, false) + "(") + String.join(", ", as) + ")", PRIMARY, w.er(site));
                }
            }
            resType = site;
        } else {
            boolean stat = (m.flags() & Flags.STATIC) != 0; int skip = 0; Code recv = null; Type recvType = null; boolean sup = r.kind == JCMemberReference.ReferenceKind.SUPER;
            if (!stat && !sup) {
                if (r.kind == JCMemberReference.ReferenceKind.UNBOUND) { skip = 1; recvType = site.isRaw() || true ? site : site; recv = coerce(vals.get(0), pts.get(0).isPrimitive() ? pts.get(0) : w.er(lambdaParam(d, 0)), pts.get(0).isPrimitive() ? site : w.er(site)); }
                else {
                    recvType = r.expr.type; Code c = gen(r.expr);
                    if (r.expr instanceof JCIdent i && (i.name.contentEquals("this") || ((VarSymbol) i.sym).owner.kind != Kinds.Kind.TYP)) recv = c;
                    else { recvVal = c.s; recvLet = "bound__"; recv = new Code(recvLet, PRIMARY, c.t); }
                }
            }
            result = invoke(r, m, recv, recvType, sup, refArgs(m, vals, pts, skip, r.varargsElement));
            resType = types.memberType(site, m).getReturnType();
            if (m.name.contentEquals("getClass")) resType = syms.classType;
            if (site.hasTag(TypeTag.ARRAY)) resType = site;
        }
        pop();
        String body;
        if (isVoid) body = result.p == PRIMARY && result.s.endsWith(")") && !wrapped(result.s) ? result.s : "_ = " + result.s;
        else { Type want = dt.getReturnType(); body = coerce(coerce(result, resType, want), w.er(want), rawRet).s; }
        String s = "new " + adapter(fi) + "(" + (ps.size() == 1 ? ps.get(0) : "(" + String.join(", ", ps) + ")") + " => " + body + ")";
        if (recvLet != null) s = "JRT.Let(" + recvVal + ", bound__ => " + s + ")";
        return new Code(s, PRIMARY, w.er(fi));
    }
    List<String> refArgs(MethodSymbol m, List<Code> vals, List<Type> pts, int skip, Type varargs) {
        List<Type> ps = new ArrayList<>(w.er(m.type).getParameterTypes()); List<String> r = new ArrayList<>(); boolean strict = overloaded(m);
        int n = varargs == null ? vals.size() - skip : ps.size() - 1;
        for (int i = 0; i < n; i++) { Code c = coerce(coerceParam(vals.get(i + skip), pts.get(i + skip)), pts.get(i + skip), ps.get(i)); r.add(strict ? exact(c, ps.get(i), m, i).s : c.s); }
        if (varargs != null) {
            Type el = types.elemtype(ps.get(n)); StringBuilder b = new StringBuilder("new " + cs(ps.get(n)) + " { ");
            for (int i = n + skip; i < vals.size(); i++) b.append(i > n + skip ? ", " : "").append(coerce(coerceParam(vals.get(i), pts.get(i)), pts.get(i), el).s);
            r.add(b.append(" }").toString());
        }
        return r;
    }
    Code coerceParam(Code c, Type actual) { return actual.isPrimitive() && ref(c.t) ? unboxed(c, actual, actual) : c; }
    /** Java looks at who calls these two, so here the caller says it. */
    String caller(MethodSymbol m, String list) {
        String o = World.flat((ClassSymbol) m.owner), n = m.name.toString();
        return n.equals("lookup") && o.equals("java.lang.invoke.MethodHandles") || n.equals("invoke") && o.equals("java.lang.reflect.Method") || n.equals("invokeDefault") && o.equals("java.lang.reflect.InvocationHandler") ? "typeof(" + name(ctx.cls, false) + ")" + (list.isEmpty() ? "" : ", ") + list : list;
    }
    Code invoke(JCTree at, MethodSymbol m, Code recv, Type recvType, boolean sup, List<String> as) {
        ClassSymbol o = (ClassSymbol) m.owner; touch(m); String n = m.name.toString(), list = String.join(", ", as);
        if (recv != null && recv.t.hasTag(TypeTag.ARRAY) && n.equals("clone")) return new Code("(" + cs(recv.t) + ")" + recv.s + ".Clone()", UNARY, recv.t);
        if (recv != null && (o == syms.objectType.tsym || w.overridesObject(m) && OBJECT.contains(n))) {
            if (o != syms.objectType.tsym) w.useMethod(m, true);
            switch (n) {
                case "toString": return new Code("JRT.toString(" + recv.s + ")", PRIMARY, syms.stringType);
                case "hashCode": return new Code("JRT.hashCode(" + recv.s + ")", PRIMARY, syms.intType);
                case "equals": return new Code("JRT.equals(" + recv.s + ", " + list + ")", PRIMARY, syms.booleanType);
                case "getClass": w.useNamed("java.lang.Class"); return new Code(name(w.find("java.lang.Class"), false) + ".of(" + recv.s + ".GetType())", PRIMARY, syms.classType);
                case "wait": case "notify": case "notifyAll": return new Code("JRT." + n + (n.equals("wait") ? "_" : "") + "(" + recv.s + (list.isEmpty() ? "" : ", " + list) + ")", PRIMARY, syms.voidType);
                default: throw no(at, "reference to Object." + n);
            }
        }
        if (w.isNative(o) && !w.emits(m)) return trapValue(at, World.flat(o) + "#" + w.sig(m), w.er(m.type.getReturnType()));
        list = caller(m, list);
        w.useMethod(m, !sup && World.isVirtual(m)); String name = id(w.methodName(m)); Type ret = w.isPolymorphic(m) && ref(w.ret(m)) ? syms.objectType : w.ret(m);
        if (recv == null && !sup) return new Code(holder(o) + "." + name + "(" + list + ")", PRIMARY, ret);
        if (sup) { if (w.isInterface(o)) throw no(at, "super reference to interface"); if (hiddenBy(m, types.supertype(ctx.cls.type).tsym) != null) throw no(at, "a super call that C# would give to another overload"); return new Code("base." + name + "(" + list + ")", PRIMARY, ret); }
        if (o == syms.stringType.tsym) { stringMethods = true; return name.equals("length") ? new Code(par(coerce(recv, syms.objectType, syms.stringType), PRIMARY) + ".Length", PRIMARY, ret) : new Code(par(recv, PRIMARY) + "." + name + "(" + list + ")", PRIMARY, ret); }
        if (w.isMapped(o)) return dispatch(m, recv.s, list, ret);
        if (w.isInterface(o) && (m.flags() & Flags.PRIVATE) != 0) return new Code(holder(o) + "." + name + "_default(" + recv.s + (as.isEmpty() ? "" : ", ") + list + ")", PRIMARY, ret);
        Code r = assignable(recv.t, w.er(o.type)) ? recv : cast(recv, o.type);
        if (w.isInterface(r.t.tsym) && isAmbiguous(m, (ClassSymbol) r.t.tsym)) r = cast(r, w.interfaceRoot(m).owner.type);
        else if (r.t.hasTag(TypeTag.CLASS)) { ClassSymbol through = hiddenBy(m, r.t.tsym); if (through != null) r = new Code("(" + name(through, false) + ")" + par(r, UNARY), UNARY, w.er(through.type)); }
        return new Code(par(r, PRIMARY) + "." + name + "(" + list + ")", PRIMARY, ret);
    }

    // ================================================================ switch
    Type selectorType(JCExpression sel) { Type t = sel.type; Type u = types.unboxedType(t); return u.isPrimitive() ? u : w.er(t); }
    String selector(JCExpression sel) {
        Type t = selectorType(sel); JCExpression s = (JCExpression) TreeInfo.skipParens(sel);
        if (t.isPrimitive()) return expr(s, t).s;
        if (w.isString(t)) return "JRT.nonNull(" + gen(s).s + ")";
        w.useNamed("java.lang.Enum#ordinal()");
        return par(expr(s, t), PRIMARY) + ".ordinal()";
    }
    String label(JCTree l, Type t) {
        if (t.isPrimitive() || w.isString(t)) {
            if (l.type.constValue() == null) throw no(l, "non-constant case label");
            return coerce(literal(l.type.constValue(), l.type), l.type, t).s;
        }
        if (!(TreeInfo.symbol(l) instanceof VarSymbol v)) throw no(l, "case label");
        return ordinal(v) + "/*" + v.name + "*/";
    }
    int ordinal(VarSymbol v) {
        int n = 0; List<Symbol> all = new ArrayList<>(); for (Symbol s : v.owner.members().getSymbols()) all.add(0, s);
        for (Symbol s : all) if (s.kind == Kinds.Kind.VAR && (s.flags() & Flags.ENUM) != 0) { if (s == v) return n; n++; }
        throw new IllegalStateException("ordinal " + v);
    }
    Code switchExpression(JCSwitchExpression s) {
        Type t = selectorType(s.selector), r = w.er(s.type);
        boolean simple = true, dflt = false;
        for (JCCase c : s.cases) { if (c.caseKind != CaseTree.CaseKind.RULE || !(c.body instanceof JCExpression)) simple = false; for (JCTree l : c.labels) if (l.hasTag(JCTree.Tag.DEFAULTCASELABEL)) dflt = true; }
        String pad = "    ".repeat(ctx.indent + 1);
        if (simple) {
            StringBuilder b = new StringBuilder(selector(s.selector)); if (b.indexOf(" ") >= 0 && !b.toString().endsWith(")")) b.insert(0, "(").append(")");
            b.append(" switch {\n"); ctx.indent++; String last = null;
            for (JCCase c : s.cases) {
                List<String> ls = new ArrayList<>(); boolean d = false;
                for (JCTree l : c.labels) if (l.hasTag(JCTree.Tag.DEFAULTCASELABEL)) d = true; else ls.add(label(l, t));
                push(); Code v = expr(c.body, s.type); pop(); if (!cs(v.t).equals(cs(r)) || v.t.hasTag(TypeTag.BOT)) v = cast(v, r);
                String arm = pad + (d ? "_" : String.join(" or ", ls)) + " => " + v.s + ",\n"; if (d) last = arm; else b.append(arm);
            }
            ctx.indent--; if (last == null) last = pad + "_ => throw JRT.unmatched(),\n";
            return new Code(b.append(last).append("    ".repeat(ctx.indent)).append("}").toString(), UNARY, r);
        }
        Type oldRet = ctx.ret; boolean oldYield = ctx.yieldReturns; ctx.ret = s.type; ctx.yieldReturns = true;
        StringBuilder b = new StringBuilder("JRT.Do<" + cs(r) + ">(() => {\n"); ctx.indent++;
        push(); switchBody(s, s.selector, s.cases, b); pop();
        if (!dflt) b.append("    ".repeat(ctx.indent)).append("throw JRT.unmatched();\n");
        ctx.indent--; ctx.ret = oldRet; ctx.yieldReturns = oldYield;
        return new Code(b.append("    ".repeat(ctx.indent)).append("})").toString(), PRIMARY, r);
    }
    void switchBody(JCTree at, JCExpression sel, com.sun.tools.javac.util.List<JCCase> cases, StringBuilder o) {
        Type t = selectorType(sel); String pad = "    ".repeat(ctx.indent);
        if (t.hasTag(TypeTag.CLASS) && !w.isString(t) && !w.isEnum((ClassSymbol) t.tsym)) throw no(at, "pattern switch");
        o.append(pad).append("switch (").append(selector(sel)).append(") {\n");
        ctx.indent++; push(); List<String> pending = new ArrayList<>(); List<JCCase> list = new ArrayList<>(cases);
        for (int i = 0; i < list.size(); i++) {
            JCCase c = list.get(i); boolean rule = c.caseKind == CaseTree.CaseKind.RULE;
            for (JCTree l : c.labels) o.append(pad).append("    ").append(l.hasTag(JCTree.Tag.DEFAULTCASELABEL) ? "default:" : "case " + label(l, t) + ":").append('\n');
            boolean last = i == list.size() - 1;
            if (c.stats.isEmpty() && !last && !rule) continue;
            ctx.indent++;
            if (rule) push();
            for (JCStatement s : c.stats) stmt(s, o);
            if (rule) pop();
            if (c.stats.isEmpty() || !jumps(c.stats.last())) {
                String next = "break;";
                if (!rule && !last) { JCTree l = list.get(i + 1).labels.head; next = l.hasTag(JCTree.Tag.DEFAULTCASELABEL) ? "goto default;" : "goto case " + label(l, t) + ";"; }
                o.append("    ".repeat(ctx.indent)).append(next).append('\n');
            }
            ctx.indent--;
        }
        pop(); ctx.indent--; o.append(pad).append("}\n");
    }
    static boolean jumps(JCStatement s) {
        return s instanceof JCReturn || s instanceof JCThrow || s instanceof JCBreak || s instanceof JCContinue || s instanceof JCYield
            || s instanceof JCBlock b && !b.stats.isEmpty() && jumps(b.stats.last())
            || s instanceof JCIf i && i.elsepart != null && jumps(i.thenpart) && jumps(i.elsepart);
    }

    // ================================================================ statements
    void line(StringBuilder o, String s) { o.append("    ".repeat(Math.max(0, ctx.indent))).append(s).append('\n'); }
    void block(JCStatement s, StringBuilder o) {   // statements of a braced body, braces emitted by the caller
        ctx.indent++; push();
        if (s instanceof JCBlock b) emitStatements(b.stats, o); else if (s != null) stmt(s, o);
        pop(); ctx.indent--;
    }
    String loopLabel(JCTree target, String kind) {
        String base = ctx.labels.get(target);
        String n = (base == null ? "loop" : base) + "_" + kind; ctx.usedLabels.add(System.identityHashCode(target) + kind);
        return n;
    }
    boolean labelUsed(JCTree t, String kind) { return ctx.usedLabels.contains(System.identityHashCode(t) + kind); }
    void loopBody(JCTree loop, JCStatement body, StringBuilder o) {
        block(body, o);
        if (labelUsed(loop, "continue")) line(o, "    " + ctx.labels.get(loop) + "_continue: ;");
    }
    Boolean constant(JCExpression e) {
        JCTree t = TreeInfo.skipParens(e);
        if (e.type.constValue() instanceof Number n) return n.intValue() != 0;
        if (t instanceof JCMethodInvocation m && TreeInfo.symbol(m.meth) instanceof MethodSymbol s) {
            String k = w.overrides.consts.get(World.flat(s.owner.enclClass()) + "#" + w.sig(s)); return k == null || k.equals("null") ? null : k.equals("true");
        }
        if (TreeInfo.symbol(t) instanceof VarSymbol v && v.owner instanceof ClassSymbol o) { String k = w.overrides.consts.get(World.flat(o) + "#" + v.name); return k == null ? null : k.equals("true"); }
        if (t instanceof JCUnary u && u.getTag() == JCTree.Tag.NOT) { Boolean b = constant(u.arg); return b == null ? null : !b; }
        if (t instanceof JCBinary b) {
            Boolean l = b.lhs.type.hasTag(TypeTag.BOOLEAN) ? constant(b.lhs) : null, r = b.rhs.type.hasTag(TypeTag.BOOLEAN) ? constant(b.rhs) : null;
            if (b.getTag() == JCTree.Tag.AND && (Boolean.FALSE.equals(l))) return false;
            if (b.getTag() == JCTree.Tag.OR && (Boolean.TRUE.equals(l))) return true;
            if ((b.getTag() == JCTree.Tag.EQ || b.getTag() == JCTree.Tag.NE) && b.rhs.type.hasTag(TypeTag.BOT) && TreeInfo.skipParens(b.lhs) instanceof JCMethodInvocation m && TreeInfo.symbol(m.meth) instanceof MethodSymbol s
                && "null".equals(w.overrides.consts.get(World.flat(s.owner.enclClass()) + "#" + w.sig(s)))) return b.getTag() == JCTree.Tag.EQ;
        }
        return null;
    }
    /** Whether a handler of the program can tell one exception of this class, which the CLR would raise with a text of its own, from another. */
    boolean observed(String name) {
        return !dependency() && observed.computeIfAbsent(name, n -> {
            ClassSymbol raised = w.find(n); boolean[] seen = {false};
            for (JCCompilationUnit u : new HashSet<>(w.units.values())) for (JCTree d : u.defs) {
                if (!(d instanceof JCClassDecl c) || !w.isUser(c.sym)) continue;
                new TreeScanner() {
                    @Override public void visitCatch(JCCatch c) {
                        List<Type> ts = new ArrayList<>(); if (c.param.vartype instanceof JCTypeUnion t) for (JCExpression e : t.alternatives) ts.add(e.type); else ts.add(c.param.sym.type);
                        for (Type t : ts) if (raised.isSubClass(t.tsym, types)) new TreeScanner() {
                            @Override public void visitIdent(JCIdent i) { seen[0] |= i.sym == c.param.sym; }
                        }.scan(c.body);
                        super.visitCatch(c);
                    }
                }.scan(c);
            }
            return seen[0];
        });
    }
    final Map<String, Boolean> observed = new HashMap<>();
    /** Whether the program recovers from running out of stack. The CLR ends the process there, so its methods must look first. */
    boolean guardsStack() {
        return !dependency() && observed.computeIfAbsent("stack", n -> {
            boolean[] seen = {false};
            for (JCCompilationUnit u : new HashSet<>(w.units.values())) for (JCTree d : u.defs) if (d instanceof JCClassDecl c && w.isUser(c.sym)) new TreeScanner() {
                @Override public void visitCatch(JCCatch c) {
                    for (JCTree t : c.param.vartype instanceof JCTypeUnion x ? x.alternatives : List.of(c.param.vartype))
                        seen[0] |= Set.of("java.lang.StackOverflowError", "java.lang.VirtualMachineError", "java.lang.Error").contains(t.type.tsym.flatName().toString());
                    super.visitCatch(c);
                }
            }.scan(c);
            return seen[0];
        });
    }
    boolean dependency() { return !w.isUser(ctx.cls); }

    void stmt(JCStatement s, StringBuilder o) {
        if (!dependency()) {   // rejected in the end, but keep going so that one run reports every reason
            try { statement(s, o); } catch (World.Unsupported u) { w.errors.add(w.units.get(ctx.cls).sourcefile.getName().replace('\\', '/') + ":" + w.units.get(ctx.cls).getLineMap().getLineNumber((u.at != null ? u.at : s).pos) + " (" + ctx.cls + "): " + u.getMessage()); }
            return;
        }
        int mark = o.length(), indent = ctx.indent, depth = ctx.scopes.size(), lam = lambdaRet.size();
        Type ret = ctx.ret; boolean yields = ctx.yieldReturns;
        try { statement(s, o); }
        catch (World.Unsupported u) {   // runtime code: trap exactly this statement
            o.setLength(mark); ctx.indent = indent; ctx.ret = ret; ctx.yieldReturns = yields; while (ctx.scopes.size() > depth) ctx.scopes.pop(); while (lambdaRet.size() > lam) lambdaRet.pop();
            w.traps.putIfAbsent(ctx.cls + ":" + w.units.get(ctx.cls).getLineMap().getLineNumber(s.pos), u.getMessage());
            if (s instanceof JCVariableDecl v) line(o, cs(v.sym.type) + " " + declare(v.sym) + " = " + trapValue(null, ctx.cls + ": " + u.getMessage(), w.er(v.sym.type)).s + ";");
            else line(o, "throw JRT.Trap(" + quote(ctx.cls + ": " + u.getMessage()) + ");");
        }
    }
    void statement(JCStatement s, StringBuilder o) {
        switch (s.getTag()) {
            case BLOCK -> { line(o, "{"); block(s, o); line(o, "}"); }
            case SKIP, ASSERT -> { }
            case CLASSDEF -> { if (!w.frozen && w.isUser(ctx.cls)) w.instantiateUser(((JCClassDecl) s).sym); }
            case EXEC -> { JCExpression e = ((JCExpressionStatement) s).expr; String x = voidExpr(e, gen(e)); if (!x.equals("JRT.nop()")) line(o, x + ";"); }
            case VARDEF -> {
                JCVariableDecl v = (JCVariableDecl) s; Type t = w.er(v.sym.type);
                String init = v.init == null ? null : expr(v.init, v.sym.type).s; String n = declare(v.sym);
                line(o, cs(t) + " " + n + " = " + (init != null ? init : t.isPrimitive() ? (t.hasTag(TypeTag.BOOLEAN) ? "false" : t.hasTag(TypeTag.CHAR) ? "'\\u0000'" : "0") : "null") + ";");
            }
            case IF -> {
                JCIf i = (JCIf) s; Boolean k = dependency() ? constant(i.cond) : null;
                if (k != null) { JCStatement live = k ? i.thenpart : i.elsepart; if (live != null) stmt(live instanceof JCBlock ? live : live, o); return; }
                if (idiomatic && !dependency()) {
                    if (tryPatternMatchIf(i, o)) return;
                    if (strictBoolReturn() && i.elsepart != null) {
                        Boolean a = boolReturnValue(i.thenpart), b = boolReturnValue(i.elsepart);
                        if (a != null && b != null && !a.equals(b) && i.cond.type != null && i.cond.type.hasTag(TypeTag.BOOLEAN)) {
                            Code cond = expr(i.cond, syms.booleanType);
                            countIdiomatic("redundant_boolean_return");
                            jump(null, a ? cond.s : "!" + par(cond, UNARY), "return;", o);
                            return;
                        }
                    }
                }
                StringBuilder head = new StringBuilder("if (" + expr(i.cond, syms.booleanType).s + ") {");
                while (true) {
                    line(o, head.toString()); block(i.thenpart, o);
                    if (i.elsepart == null) { line(o, "}"); break; }
                    if (i.elsepart instanceof JCIf e && !(dependency() && constant(e.cond) != null)) { i = e; head = new StringBuilder("} else if (" + expr(i.cond, syms.booleanType).s + ") {"); continue; }
                    line(o, "} else {"); block(i.elsepart, o); line(o, "}"); break;
                }
            }
            case WHILELOOP -> { JCWhileLoop l = (JCWhileLoop) s; line(o, "while (" + expr(l.cond, syms.booleanType).s + ") {"); loopBody(l, l.body, o); line(o, "}"); }
            case DOLOOP -> { JCDoWhileLoop l = (JCDoWhileLoop) s; line(o, "do {"); loopBody(l, l.body, o); line(o, "} while (" + expr(l.cond, syms.booleanType).s + ");"); }
            case FORLOOP -> forLoop((JCForLoop) s, o);
            case FOREACHLOOP -> forEach((JCEnhancedForLoop) s, o);
            case LABELLED -> {
                JCLabeledStatement l = (JCLabeledStatement) s; String n = id(l.label.toString()).replace("@", ""); int k = 1; String u = n;
                while (!ctx.labelNames.add(u)) u = n + ++k;
                ctx.labels.put(l.body, u); ctx.labels.put(l, u); stmt(l.body, o);
                if (labelUsed(l, "break")) line(o, u + "_break: ;");
            }
            case SWITCH -> { JCSwitch w1 = (JCSwitch) s; if (w1.patternSwitch) throw no(s, "pattern switch"); switchBody(s, w1.selector, w1.cases, o); }
            case BREAK -> {
                JCBreak b = (JCBreak) s;
                if (b.label == null) jump(b.target, null, "break;", o); else jump(b.target, null, "goto " + loopLabel(b.target, "break") + ";", o);
            }
            case CONTINUE -> {
                JCContinue c = (JCContinue) s;
                if (c.label == null) jump(c.target, null, "continue;", o); else jump(c.target, null, "goto " + loopLabel(c.target instanceof JCLabeledStatement l ? l.body : c.target, "continue") + ";", o);
            }
            case YIELD -> jump(null, expr(((JCYield) s).value, ctx.ret).s, "return;", o);
            case RETURN -> {
                JCReturn r = (JCReturn) s;
                if (r.expr == null) jump(null, null, "return;", o);
                else if (!lambdaRet.isEmpty()) jump(null, lambdaResult(r.expr, lambdaRet.peek(), ctx.ret).s, "return;", o);
                else jump(null, coerce(coerce(gen(r.expr), r.expr.type, ctx.ret), w.er(ctx.ret), ctxRaw != null ? ctxRaw : ctx.ret).s, "return;", o);
            }
            case THROW -> { JCExpression e = ((JCThrow) s).expr; Code c = expr(e, e.type.hasTag(TypeTag.BOT) ? e.type : w.er(e.type)); if (!c.t.hasTag(TypeTag.BOT) && objectLike(c.t)) c = cast(c, syms.throwableType); line(o, "throw " + (c.t.hasTag(TypeTag.BOT) ? "null" : c.s) + ";"); }
            case SYNCHRONIZED -> { JCSynchronized y = (JCSynchronized) s; line(o, "lock (" + gen(y.lock).s + ") {"); block(y.body, o); line(o, "}"); }
            case TRY -> tryStatement((JCTry) s, o);
            default -> throw no(s, "statement " + s.getTag());
        }
    }
    Type ctxRaw;

    /** A try whose finally block can jump out. C# forbids that, so jumps and exceptions are held in variables until the block has run. */
    static final class Held {
        final Set<JCTree> inside = new HashSet<>(); String how, value, done; JCTree finalizer;
        final List<Object[]> exits = new ArrayList<>();   // {target, plain text, has value}
    }
    void jump(JCTree target, String value, String plain, StringBuilder o) {
        Held h = ctx.held.peek();
        if (h == null || target != null && h.inside.contains(target)) { line(o, value == null ? plain : "return " + value + ";"); return; }
        int k = 0; while (k < h.exits.size() && !(h.exits.get(k)[1].equals(plain) && h.exits.get(k)[0] == target)) k++;
        if (k == h.exits.size()) h.exits.add(new Object[]{target, plain, value != null});
        if (value != null) line(o, h.value + " = " + value + ";");
        line(o, h.how + " = " + (k + 1) + ";"); line(o, "goto " + h.done + ";");
    }
    void jumpingFinally(JCTry t, StringBuilder o) {
        Held h = new Held(); h.how = tmp("jump"); h.value = tmp("value"); h.done = tmp("after"); String pending = tmp("pending"), q = tmp("ex");
        new TreeScanner() { @Override public void scan(JCTree x) { if (x != null && x != t.finalizer) { h.inside.add(x); super.scan(x); } } }.scan(t); h.inside.remove(t);
        Type value = lambdaRet.isEmpty() && ctxRaw != null ? ctxRaw : ctx.ret; boolean yields = value != null && !value.hasTag(TypeTag.VOID);
        line(o, "{"); ctx.indent++;
        line(o, "System.Exception " + pending + " = null; int " + h.how + " = 0;" + (yields ? " " + cs(value) + " " + h.value + " = default;" : ""));
        ctx.held.push(h); line(o, "try {"); ctx.indent++;
        if (t.resources.nonEmpty()) resources(t, o, false);
        else if (t.catchers.nonEmpty()) { line(o, "try {"); block(t.body, o); catches(t, o, false); line(o, "}"); }
        else { ctx.indent--; block(t.body, o); ctx.indent++; }
        ctx.indent--; line(o, "} catch (System.Exception " + q + ") { " + pending + " = " + q + "; }"); ctx.held.pop();
        line(o, h.done + ": ;"); ctx.indent--; block(t.finalizer, o); ctx.indent++;
        line(o, "if (" + pending + " != null) System.Runtime.ExceptionServices.ExceptionDispatchInfo.Capture(" + pending + ").Throw();");
        boolean falls = completes(t.body); for (JCCatch c : t.catchers) falls |= completes(c.body);
        for (int k = 0; k < h.exits.size(); k++) {
            Object[] e = h.exits.get(k); boolean last = !falls && k == h.exits.size() - 1;
            line(o, last ? "{" : "if (" + h.how + " == " + (k + 1) + ") {"); ctx.indent++; jump((JCTree) e[0], (Boolean) e[2] ? h.value : null, (String) e[1], o); ctx.indent--; line(o, "}");
        }
        if (!falls && h.exits.isEmpty()) line(o, "throw JRT.unmatched();");
        ctx.indent--; line(o, "}");
    }
    boolean completes(JCBlock b) { return b.stats.isEmpty() || !jumps(b.stats.last()); }

    void forLoop(JCForLoop l, StringBuilder o) {
        push(); boolean hoist = false; List<String> init = new ArrayList<>(); String type = null;
        for (JCStatement s : l.init) if (s instanceof JCVariableDecl v) { String t = cs(v.sym.type); if (type != null && !type.equals(t)) hoist = true; type = t; }
        if (hoist) { line(o, "{"); ctx.indent++; for (JCStatement s : l.init) stmt(s, o); type = null; }
        else for (JCStatement s : l.init) {
            if (s instanceof JCVariableDecl v) { String x = v.init == null ? (v.sym.type.isPrimitive() ? "default" : "null") : expr(v.init, v.sym.type).s; init.add(declare(v.sym) + " = " + x); }
            else { JCExpression e = ((JCExpressionStatement) s).expr; init.add(voidExpr(e, gen(e))); }
        }
        List<String> step = new ArrayList<>(); String cond = l.cond == null ? "" : " " + expr(l.cond, syms.booleanType).s;
        for (JCExpressionStatement s : l.step) step.add(voidExpr(s.expr, gen(s.expr)));
        line(o, "for (" + (type == null ? "" : type + " ") + String.join(", ", init) + ";" + cond + ";" + (step.isEmpty() ? "" : " ") + String.join(", ", step) + ") {");
        loopBody(l, l.body, o); line(o, "}");
        if (hoist) { ctx.indent--; line(o, "}"); }
        pop();
    }
    void forEach(JCEnhancedForLoop l, StringBuilder o) {
        Code e = gen(l.expr); Type vt = w.er(l.var.sym.type), over = types.cvarUpperBound(l.expr.type); push(); String src; Type el, raw;
        if (over.hasTag(TypeTag.ARRAY) && !e.t.hasTag(TypeTag.ARRAY)) e = cast(e, w.er(over));   // from a generic method, which returns object
        if (e.t.hasTag(TypeTag.ARRAY)) { src = e.s; raw = w.er(types.elemtype(e.t)); el = types.elemtype(types.cvarUpperBound(l.expr.type)); }
        else {
            ClassSymbol it = (ClassSymbol) syms.iterableType.tsym; w.useNamed("java.lang.Iterable#iterator()"); w.useNamed("java.util.Iterator#hasNext()"); w.useNamed("java.util.Iterator#next()");
            src = "JRT_Iterable.Each(" + coerce(e, l.expr.type, syms.iterableType).s + ")"; raw = syms.objectType; w.sections(w.overrides.natives.get("umig.Each"));
            Type base = types.asSuper(types.cvarUpperBound(l.expr.type), syms.iterableType.tsym); el = base == null || base.getTypeArguments().isEmpty() ? syms.objectType : types.wildUpperBound(base.getTypeArguments().head);
        }
        boolean assigned = assigned(l.body, l.var.sym) || refTaken(l.body, l.var.sym), convert = vt.isPrimitive() ? !raw.hasTag(vt.getTag()) : el.isPrimitive();
        if (assigned || convert) {
            String q = tmp("item"); line(o, "foreach (" + cs(raw) + " " + q + " in " + src + ") {");
            ctx.indent++; push(); String n = declare(l.var.sym); line(o, cs(vt) + " " + n + " = " + coerce(coerce(new Code(q, PRIMARY, raw), el, l.var.sym.type), l.var.sym.type, vt).s + ";"); ctx.indent--;
            loopBody(l, l.body, o); pop(); line(o, "}");
        } else { String n = declare(l.var.sym); line(o, "foreach (" + cs(vt) + " " + n + " in " + src + ") {"); loopBody(l, l.body, o); line(o, "}"); }
        pop();
    }
    boolean refTaken(JCTree body, VarSymbol v) { return false; }
    boolean assigned(JCTree body, VarSymbol v) {
        boolean[] f = {false};
        new TreeScanner() {
            void hit(JCTree l) { if (TreeInfo.skipParens((JCExpression) l) instanceof JCIdent i && i.sym == v) f[0] = true; }
            @Override public void visitAssign(JCAssign a) { hit(a.lhs); super.visitAssign(a); }
            @Override public void visitAssignop(JCAssignOp a) { hit(a.lhs); super.visitAssignop(a); }
            @Override public void visitUnary(JCUnary u) { if (u.getTag().isIncOrDecUnaryOp()) hit(u.arg); super.visitUnary(u); }
        }.scan(body);
        return f[0];
    }

    /** Exceptions the CLR raises itself; catching their Java counterparts needs a translating filter. */
    static final Set<String> CLR = Set.of("java.lang.NullPointerException", "java.lang.ArrayIndexOutOfBoundsException", "java.lang.ArithmeticException", "java.lang.ClassCastException",
        "java.lang.NegativeArraySizeException", "java.lang.ArrayStoreException", "java.lang.OutOfMemoryError", "java.lang.StackOverflowError", "java.lang.ExceptionInInitializerError");
    boolean clr(Type t) { for (String s : CLR) { ClassSymbol c = w.find(s); if (c != null && c.isSubClass(t.tsym, types)) return true; } return false; }

    void tryStatement(JCTry t, StringBuilder o) {
        if (t.finalizer != null && escapes(t.finalizer)) { jumpingFinally(t, o); return; }
        if (t.resources.nonEmpty()) { resources(t, o, true); return; }
        line(o, "try {"); block(t.body, o); catches(t, o, true); line(o, "}");
    }
    void catches(JCTry t, StringBuilder o, boolean fin) {
        for (JCCatch c : t.catchers) {
            List<Type> ts = new ArrayList<>(); if (c.param.vartype instanceof JCTypeUnion u) for (JCExpression e : u.alternatives) ts.add(e.type); else ts.add(c.param.sym.type);
            boolean map = ts.size() > 1; for (Type x : ts) map |= clr(x);
            push(); String n = declare(c.param.sym);
            if (!map) line(o, "} catch (" + cs(ts.get(0)) + " " + n + ") {");
            else {
                w.useNamed("java.lang.Throwable"); w.sections(w.overrides.natives.get("umig.Exceptions"));
                String q = tmp("ex"); List<String> alt = new ArrayList<>(); for (Type x : ts) alt.add(cs(x));
                line(o, "} catch (System.Exception " + q + ") when (JRT_Exceptions.Map(" + q + ") is " + String.join(" or ", alt) + ") {");
                line(o, "    " + cs(c.param.sym.type) + " " + n + " = (" + cs(c.param.sym.type) + ")JRT_Exceptions.Map(" + q + ");");
            }
            block(c.body, o); pop();
        }
        if (t.finalizer != null && fin) { line(o, "} finally {"); block(t.finalizer, o); }
    }
    void resources(JCTry t, StringBuilder o, boolean fin) {
        boolean outer = t.catchers.nonEmpty() || t.finalizer != null && fin;
        if (outer) { line(o, "try {"); ctx.indent++; }
        push(); int depth = 0; List<String[]> open = new ArrayList<>();
        w.useNamed("java.lang.Throwable#addSuppressed(java.lang.Throwable)"); w.sections(w.overrides.natives.get("umig.Exceptions"));
        for (JCTree r : t.resources) {
            String n; Code v; Type rt;
            line(o, "{"); ctx.indent++;
            if (r instanceof JCVariableDecl d) { stmt(d, o); n = localNames.get(d.sym); rt = d.sym.type; }
            else { rt = r.type; n = tmp("resource"); line(o, cs(rt) + " " + n + " = " + gen(r).s + ";"); }
            MethodSymbol close = null;
            for (Symbol s : types.membersClosure(rt, false).getSymbolsByName(w.names.fromString("close"))) if (s instanceof MethodSymbol m && m.type.getParameterTypes().isEmpty() && (close == null || m.owner.isSubClass(close.owner, types))) close = m;
            w.useMethod(close, true); String p = tmp("primary"); line(o, "System.Exception " + p + " = null;"); line(o, "try {"); ctx.indent++;
            Code call = invoke(r, close, new Code(n, PRIMARY, w.er(rt)), rt, false, List.of()); open.add(new String[]{n, p, call.s});
        }
        ctx.indent--; block(t.body, o); ctx.indent++;
        for (int i = open.size() - 1; i >= 0; i--) {
            String[] x = open.get(i); ctx.indent--; String q = tmp("ex");
            line(o, "} catch (System.Exception " + q + ") { " + x[1] + " = " + q + "; throw; }");
            line(o, "finally {"); line(o, "    if (" + x[0] + " != null) {");
            line(o, "        if (" + x[1] + " != null) { try { " + x[2] + "; } catch (System.Exception " + q + ") { JRT_Exceptions.Map(" + x[1] + ").addSuppressed(JRT_Exceptions.Map(" + q + ")); } }");
            line(o, "        else " + x[2] + ";"); line(o, "    }"); line(o, "}"); ctx.indent--; line(o, "}");
        }
        pop();
        if (outer) { ctx.indent--; catches(t, o, fin); line(o, "}"); }
    }
    boolean escapes(JCTree f) {
        boolean[] e = {false}; Set<JCTree> inside = new HashSet<>();
        new TreeScanner() {
            @Override public void scan(JCTree t) { if (t != null) inside.add(t); super.scan(t); }
            @Override public void visitLambda(JCLambda l) { } @Override public void visitClassDef(JCClassDecl c) { }
            @Override public void visitReturn(JCReturn r) { e[0] = true; }
            @Override public void visitBreak(JCBreak b) { if (!inside.contains(b.target)) e[0] = true; }
            @Override public void visitContinue(JCContinue c) { if (!inside.contains(c.target)) e[0] = true; }
        }.scan(f);
        return e[0];
    }

    // ================================================================ scan pass entry points
    Ctx enter(ClassSymbol c, JCTree body, boolean isStatic) {
        Ctx old = ctx; ctx = new Ctx(); ctx.cls = c; ctx.isStatic = isStatic; ctx.locals = body == null ? Set.of() : localsOf(body);
        if (c == syms.stringType.tsym) ctx.self = "self";
        push(); return old;
    }
    void guarded(Symbol s, Runnable r) {
        Ctx old = ctx; ArrayDeque<Type> lam = new ArrayDeque<>(lambdaRet); Type raw = ctxRaw;
        try { r.run(); }
        catch (World.Unsupported u) { ctx = old; lambdaRet.clear(); lambdaRet.addAll(lam); ctxRaw = raw; failed(s, u.at, u.getMessage()); }
        catch (CompletionFailure | IllegalStateException | NullPointerException | ClassCastException | IndexOutOfBoundsException u) {
            ctx = old; lambdaRet.clear(); lambdaRet.addAll(lam); ctxRaw = raw; StackTraceElement[] st = u.getStackTrace();
            StringBuilder at = new StringBuilder(); int n = 0; for (StackTraceElement e : st) if ((e.getClassName().equals("Emitter") || e.getClassName().equals("World")) && n++ < 9) at.append(' ').append(e.getMethodName()).append(':').append(e.getLineNumber());
            failed(s, null, "internal: " + u.getClass().getSimpleName() + at);
        }
    }
    final Map<Symbol, String> failures = new HashMap<>();
    void failed(Symbol s, JCTree at, String why) {
        if (failures.putIfAbsent(s, why) != null) return;
        String where = s.owner + "." + s.name; ClassSymbol c = s.enclClass();
        if (at != null && w.units.get(c) != null) where = w.units.get(c).sourcefile.getName().replace('\\', '/') + ":" + w.units.get(c).getLineMap().getLineNumber(at.pos) + " (" + where + ")";
        if (w.isUser(s)) w.errors.add(where + ": " + why); else w.traps.put(where, why);
    }
    void scanSignature(MethodSymbol m) { for (Type p : w.er(m.type).getParameterTypes()) cs(p); cs(m.type.getReturnType()); }
    void scanMethod(MethodSymbol m) { guarded(m, () -> { scanSignature(m); method(m, new StringBuilder()); }); }
    void scanStaticBlocks(ClassSymbol c) {
        if (w.isTrap(c) || w.overrides.drops.contains(World.flat(c) + "#<clinit>")) return;
        if (w.overrides.replaces.containsKey(World.flat(c) + "#<clinit>")) { w.sections(w.overrides.replaces.get(World.flat(c) + "#<clinit>")); return; }
        for (JCTree t : w.tree(c).defs) if (t instanceof JCBlock b && (b.flags & Flags.STATIC) != 0) guarded(c, () -> { Ctx old = enter(c, b, true); stmt(b, new StringBuilder()); ctx = old; });
    }
    void scanInstanceInit(ClassSymbol c) {
        if (w.isTrap(c)) return;
        for (JCTree t : w.tree(c).defs) {
            if (t instanceof JCBlock b && (b.flags & Flags.STATIC) == 0) guarded(c, () -> { Ctx old = enter(c, b, false); stmt(b, new StringBuilder()); ctx = old; });
            if (t instanceof JCVariableDecl v && !w.isStatic(v.sym) && w.fields.contains(v.sym)) scanField(v.sym);
        }
    }
    void scanField(VarSymbol v) {
        cs(v.type); ClassSymbol c = (ClassSymbol) v.owner; JCVariableDecl d = w.varDecls.get(v);
        if (d == null || d.init == null || w.isTrap(c) || !w.isStatic(v) && !w.inst.contains(c)) return;
        if (w.overrides.replaces.get(World.flat(c) + "#" + v.name) != null) { w.sections(w.overrides.replaces.get(World.flat(c) + "#" + v.name)); return; }
        guarded(v, () -> { Ctx old = enter(c, d, w.isStatic(v)); expr(d.init, v.type); ctx = old; });
    }

    // ================================================================ members
    /** Java's NaN has another sign than C#'s constant, so it is a value here. */
    static String constant(VarSymbol f) { return f.getConstValue() instanceof Double d && d.isNaN() || f.getConstValue() instanceof Float x && x.isNaN() ? " static readonly " : " const "; }
    String access(Symbol s) { return (s.flags() & Flags.PRIVATE) != 0 && !w.crossPrivate.contains(s) && !w.isInterface(s.owner) ? "private" : (s.flags() & Flags.PRIVATE) != 0 ? "internal" : "public"; }

    /** Emits one method or constructor declaration with its body. */
    void method(MethodSymbol m, StringBuilder o) {
        ClassSymbol c = (ClassSymbol) m.owner; JCMethodDecl d = w.methodDecls.get(m); boolean stat = (m.flags() & Flags.STATIC) != 0, iface = w.isInterface(c), ext = c == syms.stringType.tsym;
        Overrides.Section rep = w.overrides.replaces.get(World.flat(c) + "#" + w.sig(m));
        if (rep != null) { o.append(rep.text); return; }
        if (m.isConstructor()) { constructor(m, d, o); return; }
        Type ret = World.isVirtual(m) && !iface && w.frozen ? w.ret(m) : iface && World.isVirtual(m) ? w.ret(m) : w.er(m.type.getReturnType());
        boolean implicit = (m.flags() & Flags.STATIC) == 0 && (iface || ext), sync = (m.flags() & Flags.SYNCHRONIZED) != 0;
        Ctx old = enter(c, d, stat); if (implicit) ctx.self = "self"; ctx.ret = m.type.getReturnType(); Type oldRaw = ctxRaw; ctxRaw = ret; ctx.indent = 1;
        List<String> ps = new ArrayList<>(); if (implicit) ps.add((ext ? "this string" : name(c, false)) + " self");
        if (d != null) for (JCVariableDecl p : d.params) ps.add(cs(p.sym.type) + " " + declare(p.sym));
        else { int i = 0; for (Type p : w.er(m.type).getParameterTypes()) ps.add(cs(p) + " p" + i++); }
        String n = id(w.methodName(m)) + (implicit && iface ? "_default" : ""), mods = access(m) + " ";
        if (implicit || stat) mods += "static "; else if (w.frozen && World.isVirtual(m)) {
            World.Slot s = w.plan(c).slots.get(w.key(m)); boolean over = s != null && s.introducedBy != c || w.overridesObject(m) || w.isClone(m), fin = (m.flags() & Flags.FINAL) != 0 || (c.flags() & Flags.FINAL) != 0;
            mods = "public "; if (World.isAbstract(m)) mods += "abstract "; if (over) mods += (fin && (c.flags() & Flags.FINAL) == 0 ? "sealed " : "") + "override "; else if (!fin && !World.isAbstract(m)) mods += "virtual ";
        }
        String head = mods + cs(ret) + " " + n + "(" + String.join(", ", ps) + ")";
        if (d == null) {
            if (generated(m, c, head, o)) { ctx = old; ctxRaw = oldRaw; return; }
            if (!w.isUser(c)) { failed(m, null, "no source"); trapBody(m, head, o); ctx = old; ctxRaw = oldRaw; return; }
            throw no(null, "method without source: " + m);
        }
        if ((m.flags() & Flags.NATIVE) != 0) { if (w.isUser(c)) throw no(d, "native method"); failed(m, d, "native method"); trapBody(m, head, o); ctx = old; ctxRaw = oldRaw; return; }
        if (d.body == null) { line(o, head + ";"); ctx = old; ctxRaw = oldRaw; return; }
        doc(d, c, o); int mark = o.length();
        if (w.isTrap(c) || failures.containsKey(m)) { trapBody(m, head, o); ctx = old; ctxRaw = oldRaw; return; }
        if (w.traced && w.frozen && w.isUser(c)) {   // the real body moves aside; this wrapper records the call
            String tid = quote((World.flat(c) + "#" + w.sig(m)).replace('$', '.')), names = "", body = n + "__body", self = stat ? "" : ctx.self; w.tracedClasses.add(World.flat(c)); w.tracedMethods.add((World.flat(c) + "#" + w.sig(m)).replace('$', '.'));
            StringJoiner pass = new StringJoiner(", "); if (implicit) pass.add("self"); for (String p : ps.subList(implicit ? 1 : 0, ps.size())) { String a = p.substring(p.lastIndexOf(' ') + 1); names += ", " + a; pass.add(a); }
            String seen = self + names; seen = ", new object[] {" + (seen.startsWith(", ") ? seen.substring(2) : seen) + "}";
            boolean none = m.type.getReturnType().hasTag(TypeTag.VOID); String call = body + "(" + pass + ")";
            line(o, head + " {"); line(o, "    long call__ = JRT_Trace.Enter(" + tid + seen + ");"); line(o, "    try { " + (none ? call + "; JRT_Trace.Leave(call__, " + tid + ", null" + seen + ");" : "var result__ = " + call + "; JRT_Trace.Leave(call__, " + tid + ", result__" + seen + "); return result__;") + " }");
            line(o, "    catch (System.Exception e__) when (!(e__ is UntranslatedException)) { JRT_Trace.Fail(call__, " + tid + ", e__" + seen + "); throw; }"); line(o, "}");
            head = (stat || implicit ? "private static " : "private ") + cs(ret) + " " + body + "(" + String.join(", ", ps) + ")";
        }
        line(o, head + " {");
        if (guardsStack()) line(o, "    JRT.Deep();");
        if (sync) { line(o, "    lock (" + (stat ? "typeof(" + name(c, false) + ")" : ctx.self) + ") {"); ctx.indent++; }
        ctx.indent++; emitStatements(d.body.stats, o); ctx.indent--;
        if (sync) { ctx.indent--; line(o, "    }"); }
        line(o, "}"); ctx = old; ctxRaw = oldRaw;
    }
    void trapBody(MethodSymbol m, String head, StringBuilder o) {
        if (!w.frozen) return;
        line(o, head + " { throw JRT.Trap(" + quote(World.flat((ClassSymbol) m.owner) + "#" + w.sig(m) + ": " + failures.getOrDefault(m, "outside the translated runtime")) + "); }");
    }
    void doc(JCMethodDecl d, ClassSymbol c, StringBuilder o) {
        if (!w.frozen || !w.isUser(c) || w.units.get(c).docComments == null) return;
        docText(w.units.get(c).docComments.getCommentText(d), o);
    }
    void docText(String text, StringBuilder o) {
        if (text == null) return;
        int cut = text.indexOf("\n @"); if (text.stripLeading().startsWith("@")) return; if (cut >= 0) text = text.substring(0, cut);
        text = text.replaceAll("\\{@(?:code|link|linkplain|literal)\\s+([^}]*)}", "$1").replaceAll("<[^>]+>", "").replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&").strip();
        if (text.isEmpty()) return;
        line(o, "/// <summary>"); for (String l : text.split("\n")) if (!l.isBlank()) line(o, "/// " + l.strip().replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")); line(o, "/// </summary>");
    }

    /** Members javac synthesizes later: enum values/valueOf and record methods. */
    boolean generated(MethodSymbol m, ClassSymbol c, String head, StringBuilder o) {
        String n = m.name.toString();
        if (w.isEnum(c) && n.equals("values")) { line(o, head + " => (" + cs(c.type) + "[])values__.Clone();"); return true; }
        if (w.isEnum(c) && n.equals("valueOf")) {
            w.useNamed("java.lang.IllegalArgumentException#<init>(java.lang.String)"); w.useNamed("java.lang.Enum#name()");
            line(o, head + " {"); line(o, "    foreach (var e in values__) if (e.name() == JRT.nonNull(p0)) return e;");
            line(o, "    throw new " + name(w.find("java.lang.IllegalArgumentException"), false) + "(\"No enum constant " + World.qn(c) + ".\" + p0);"); line(o, "}"); return true;
        }
        if ((c.flags() & Flags.RECORD) != 0) {
            List<VarSymbol> fs = recordFields(c); for (VarSymbol f : fs) w.useField(f);
            switch (n) {
                case "toString": {
                    StringBuilder b = new StringBuilder(quote(c.name + "[")); int i = 0;
                    for (VarSymbol f : fs) b.append(" + ").append(quote((i++ > 0 ? ", " : "") + f.name + "=")).append(" + ").append(strCode(new Code(fieldName(f), PRIMARY, w.er(f.type)), f.type).s);
                    line(o, head + " => " + b + " + \"]\";"); return true;
                }
                case "hashCode": { StringBuilder b = new StringBuilder("0"); for (VarSymbol f : fs) b = new StringBuilder("31 * " + (b.toString().equals("0") ? "0" : "(" + b + ")") + " + " + hash(f)); line(o, head + " => " + b + ";"); return true; }
                case "equals": {
                    StringBuilder b = new StringBuilder("p0 is " + cs(c.type) + " o__"); for (VarSymbol f : fs) b.append(" && ").append(same(f)); line(o, head + " => " + b + ";"); return true;
                }
                default: for (VarSymbol f : fs) if (f.name.contentEquals(n)) { line(o, head + " => " + coerce(new Code(fieldName(f), PRIMARY, w.er(f.type)), f.type, ctxRaw).s + ";"); return true; }
            }
        }
        return false;
    }
    void enumValues(ClassSymbol c, List<String> names, StringBuilder o) {
        if (w.isEnum(c) && !names.isEmpty()) line(o, "private static readonly " + cs(c.type) + "[] values__ = { " + String.join(", ", names) + " };");
    }
    List<VarSymbol> recordFields(ClassSymbol c) { List<VarSymbol> r = new ArrayList<>(); for (JCTree t : w.tree(c).defs) if (t instanceof JCVariableDecl v && !w.isStatic(v.sym)) r.add(v.sym); return r; }
    String hash(VarSymbol f) {
        Type t = w.er(f.type); if (!t.isPrimitive()) return "JRT.hashOrZero(" + fieldName(f) + ")";
        ClassSymbol b = box(t); w.useMethod(method(b, "hashCode(" + t + ")"), false); return holder(b) + ".hashCode(" + fieldName(f) + ")";
    }
    String same(VarSymbol f) {
        Type t = w.er(f.type); String n = fieldName(f); if (!t.isPrimitive()) return "JRT.nullEquals(" + n + ", o__." + n + ")";
        if (t.hasTag(TypeTag.DOUBLE) || t.hasTag(TypeTag.FLOAT)) { ClassSymbol b = box(t); w.useMethod(method(b, "compare(" + t + "," + t + ")"), false); return holder(b) + ".compare(" + n + ", o__." + n + ") == 0"; }
        return n + " == o__." + n;
    }

    void constructor(MethodSymbol m, JCMethodDecl d, StringBuilder o) {
        ClassSymbol c = (ClassSymbol) m.owner; boolean en = w.isEnum(c);
        if (c == syms.stringType.tsym) { failed(m, d, "String constructor without a C# counterpart"); if (w.frozen) line(o, "    public static string @new(" + formals(m) + ") { throw JRT.Trap(" + quote("String." + w.sig(m)) + "); }"); return; }
        Ctx old = enter(c, d, false); Type oldRaw = ctxRaw; ctxRaw = null; ctx.ret = syms.voidType; ctx.indent = 1;
        List<String> ps = new ArrayList<>(); if (en) { ps.add("string name__"); ps.add("int ordinal__"); }
        ClassSymbol sup = (ClassSymbol) types.supertype(c.type).tsym;
        if (hasOuter(c)) ps.add(name(c.owner.enclClass(), false) + " outerThis");
        for (JCVariableDecl p : d.params) ps.add(cs(p.sym.type) + " " + declare(p.sym));
        List<VarSymbol> caps = captures(c); for (VarSymbol v : caps) ps.add(cs(v.type) + " val_" + v.name.toString().replace('$', '_'));
        if (w.ctorCollides(m)) ps.add("JRT.Tag tag__");
        if (w.isTrap(c) || failures.containsKey(m)) {
            if (w.frozen) line(o, access(m) + " " + simple(c) + "(" + String.join(", ", ps) + ")" + shellBase(types.supertype(c.type)) + " { throw JRT.Trap(" + quote(World.flat(c) + "#" + w.sig(m) + ": " + failures.getOrDefault(m, "outside the translated runtime")) + "); }");
            else if (sup != syms.objectType.tsym && !w.isNative(sup)) for (Symbol s : sup.members().getSymbols()) if (s instanceof MethodSymbol k && k.isConstructor() && (k.flags() & Flags.PRIVATE) == 0) { w.useMethod(k, false); break; }
            ctx = old; ctxRaw = oldRaw; return;
        }
        String base = ""; boolean self = false; List<JCStatement> body = new ArrayList<>(d.body.stats);
        if (!body.isEmpty() && body.get(0) instanceof JCExpressionStatement x && x.expr instanceof JCMethodInvocation call && TreeInfo.isSelfCall(x)) {
            body.remove(0); MethodSymbol k = (MethodSymbol) TreeInfo.symbol(call.meth); self = TreeInfo.name(call.meth) == w.names._this; touch(k);
            ClassSymbol target = (ClassSymbol) k.owner; ctx.superArgs = true;
            if (target != syms.objectType.tsym && target != syms.recordType.tsym) {
                w.useMethod(k, false); List<String> as = new ArrayList<>(); if (en) { as.add("name__"); as.add("ordinal__"); }
                if (hasOuter(target) && !(target == w.syms.enumSym)) as.add(call.meth instanceof JCFieldAccess f ? expr(f.selected, target.owner.enclClass().type).s : self ? "outerThis" : path(call, target.owner.enclClass(), false));
                if (target != syms.enumSym) as.addAll(args(k, call.args, call.varargsElement));
                if (self) for (VarSymbol v : caps) as.add("val_" + v.name.toString().replace('$', '_')); else addCaptures(call, target, as);
                if (w.ctorCollides(k)) as.add("default(JRT.Tag)");
                if (!as.isEmpty() || self) base = " : " + (self ? "this" : "base") + "(" + String.join(", ", as) + ")";
            }
            ctx.superArgs = false;
        }
        if (w.frozen) doc(d, c, o);
        String head = access(m) + " " + simple(c) + "(" + String.join(", ", ps) + ")" + base;
        if (w.isTrap(c) || failures.containsKey(m)) { if (w.frozen) line(o, head + " { throw JRT.Trap(" + quote(World.flat(c) + "#" + w.sig(m) + ": " + failures.getOrDefault(m, "outside the translated runtime")) + "); }"); ctx = old; ctxRaw = oldRaw; return; }
        line(o, head + " {"); ctx.indent++;
        if (!self) {
            if (hasOuter(c)) line(o, "this.outerThis = outerThis;");
            for (VarSymbol v : caps) { String n = "val_" + v.name.toString().replace('$', '_'); line(o, "this." + n + " = " + n + ";"); }
            if (w.frozen && !inits.isEmpty()) if (inlineInit) initializers(c, o); else line(o, "init__" + simple(c) + "();");
        }
        for (JCStatement s : body) stmt(s, o);
        if ((m.flags() & Flags.COMPACT_RECORD_CONSTRUCTOR) != 0) for (VarSymbol f : recordFields(c)) for (JCVariableDecl p : d.params) if (p.name == f.name) line(o, "this." + fieldName(f) + " = " + localNames.get(p.sym) + ";");
        ctx.indent--; line(o, "}"); ctx = old; ctxRaw = oldRaw;
    }
    List<JCTree> inits = List.of(); boolean inlineInit;
    void initializers(ClassSymbol c, StringBuilder o) {
        for (JCTree t : inits) {
            Set<String> keep = ctx.locals; ctx.locals = new HashSet<>(keep); ctx.locals.addAll(localsOf(t));
            if (t instanceof JCVariableDecl v) line(o, "this." + fieldName(v.sym) + " = " + fieldInit(v) + ";"); else stmt((JCBlock) t, o);
            ctx.locals = keep;
        }
    }
    String fieldInit(JCVariableDecl v) {
        if (failures.containsKey(v.sym)) return "throw JRT.Trap(" + quote(v.sym.owner + "." + v.name + ": " + failures.get(v.sym)) + ")";
        return expr(v.init, v.sym.type).s;
    }
    /** Whether evaluating this can be noticed: it runs code of the program or reads a field. */
    boolean acts(JCExpression e) {
        boolean[] found = {false};
        new TreeScanner() {
            boolean user(Symbol s) { return s != null && s.owner instanceof ClassSymbol c && w.isUser(c); }
            @Override public void visitIdent(JCIdent i) { found[0] |= i.sym instanceof VarSymbol v && v.owner instanceof ClassSymbol && v.getConstValue() == null; }
            @Override public void visitSelect(JCFieldAccess f) { visitSymbol(f.sym); super.visitSelect(f); }
            void visitSymbol(Symbol s) { found[0] |= s instanceof VarSymbol v && user(v) && v.getConstValue() == null; }
            @Override public void visitApply(JCMethodInvocation m) { found[0] = true; }
            @Override public void visitNewClass(JCNewClass n) { found[0] |= w.isUser((ClassSymbol) n.type.tsym); super.visitNewClass(n); }
            @Override public void visitLambda(JCLambda l) { }
            @Override public void visitReference(JCMemberReference r) { }
        }.scan(e);
        return found[0];
    }
    boolean safeInline(JCExpression e) {
        boolean[] ok = {true};
        new TreeScanner() {
            @Override public void visitIdent(JCIdent i) { if (i.sym != null && (i.sym.kind == Kinds.Kind.VAR || i.sym.kind == Kinds.Kind.MTH) && !w.isStatic(i.sym)) ok[0] = false; }
            @Override public void visitLambda(JCLambda l) { super.visitLambda(l); if (l.params.nonEmpty()) ok[0] = false; }
            @Override public void visitNewClass(JCNewClass n) { ClassSymbol k = (ClassSymbol) n.type.tsym; if (n.def != null || hasOuter(k) || isLocal(k)) ok[0] = false; super.visitNewClass(n); }
            @Override public void visitReference(JCMemberReference r) { super.visitReference(r); }
        }.scan(e);
        return ok[0];
    }

    // ================================================================ classes
    void type(ClassSymbol c, StringBuilder o) {
        if (w.isNative(c)) { if (w.overrides.natives.containsKey(World.flat(c))) for (String l : w.overrides.natives.get(World.flat(c)).text.toString().split("(?<=\n)")) {
            // "/*if a.b.C#m()*/ code" is written only when that method is part of the program
            // "/*gap a.b.C#m()*/" is the same, for an interface's member that this class must have but does not support
            if (!l.startsWith("/*if ") && !l.startsWith("/*gap ")) { o.append(l); continue; }
            int k = l.indexOf("*/"); if (w.inProgram(l.substring(l.indexOf(' ') + 1, k).trim())) o.append("   ").append(l.substring(k + 2));
        } return; }
        List<JCTree> oldInits = inits; boolean oldInline = inlineInit; Ctx oldCtx = ctx; ctx = new Ctx(); ctx.cls = c; ctx.indent = 0; push();
        if (w.isInterface(c)) interfaceType(c, o); else classType(c, o);
        inits = oldInits; inlineInit = oldInline; ctx = oldCtx;
    }
    static String indentAll(String s) { StringBuilder b = new StringBuilder(); for (String l : s.split("\n", -1)) b.append(l.isEmpty() ? "" : "    ").append(l).append('\n'); b.setLength(b.length() - 1); return b.toString(); }
    void nestedTypes(ClassSymbol c, StringBuilder o) { for (ClassSymbol n : w.nested.getOrDefault(c, List.of())) if (w.live.contains(n)) { o.append('\n'); StringBuilder b = new StringBuilder(); type(n, b); o.append(indentAll(b.toString())); } }
    void javaName(ClassSymbol c, StringBuilder o) { o.append("[JavaName(").append(quote(World.flat(c))).append(")]\n"); }

    /** Java's own modifiers and list of fields, for reflection. */
    void listFields(ClassSymbol c, JCClassDecl d, StringBuilder o) {
        if (w.readsModifiers) line(o, "[JavaModifiers(" + (c.flags() & (0x4000 | 0x2000 | Flags.PUBLIC | Flags.PRIVATE | Flags.PROTECTED | Flags.STATIC | Flags.FINAL | Flags.INTERFACE | Flags.ABSTRACT)) + ")]");
        if (w.readsInterfaces) {
            StringJoiner b = new StringJoiner(", "); for (Type t : types.interfaces(c.type)) b.add("typeof(" + name((ClassSymbol) t.tsym, false) + ")");
            line(o, "[JavaInterfaces(" + b + ")]");
        }
        if (w.serializes && w.isSerial(c)) listSerial(c, d, o);
        if (w.listsMethods) listMethods(c, d, o);
        if (w.readsAnnotations) listAnnotations(c, d, o);
        if (w.readsGenerics) listSignatures(c, o);
        if (w.listsFields) {
            boolean[] hidden = {!captures(c).isEmpty()}; StringBuilder b = new StringBuilder();
            new TreeScanner() { @Override public void visitAssert(JCAssert t) { hidden[0] = true; } @Override public void visitClassDef(JCClassDecl t) { if (t == d) super.visitClassDef(t); } }.scan(d);
            for (JCTree t : d.defs) if (t instanceof JCVariableDecl v) b.append(", ").append(quote(v.name + " " + (v.sym.flags() & (Flags.StandardFlags | Flags.ENUM)) + " " + fieldName(v.sym).replace("@", "") + kept(v.sym)));
            if (hasOuter(c)) { int depth = 0; for (Type t = c.type.getEnclosingType(); (t = t.getEnclosingType()).hasTag(TypeTag.CLASS); ) depth++; b.append(", \"this$").append(depth).append(" 4112 -\""); }   // javac's own field, last
            if (w.isEnum(c)) b.append(", \"$VALUES 4122 -\"");
            line(o, "[JavaFields(" + hidden[0] + b + ")]");
        }
    }
    /** What an object stream needs to know: the serialVersionUID, the constructor that reading runs, the hooks, and the fields that are written. */
    void listSerial(ClassSymbol c, JCClassDecl d, StringBuilder o) {
        String id = null, maker; boolean record = (c.flags() & Flags.RECORD) != 0;
        for (JCTree t : d.defs) if (t instanceof JCVariableDecl v && v.name.contentEquals("serialVersionUID") && w.isStatic(v.sym) && (v.sym.flags() & Flags.FINAL) != 0) id = v.sym.type.isIntegral() && v.sym.getConstValue() instanceof Number n ? "" + n.longValue() : "?";
        if (id == null) { Long n = w.isEnum(c) || record ? Long.valueOf(0) : c.packge().modle != syms.unnamedModule ? SerialIds.ofJdk(World.flat(c)) : w.serialIds.of(World.flat(c)); id = n == null ? "?" : "" + n; }
        ClassSymbol b = w.serialBase(c); MethodSymbol k = w.serialMaker(c);
        if (record) maker = "record"; else if (b == null) maker = "";
        else if (w.isNative(b) || w.isTrap(b)) maker = "?";
        else if (k == null || (k.flags() & Flags.PRIVATE) != 0 || b == c && (k.flags() & Flags.PUBLIC) == 0 || (k.flags() & (Flags.PUBLIC | Flags.PROTECTED)) == 0 && k.packge() != c.packge()) maker = "-";
        else maker = w.reached.contains(k) && !w.ctorCollides(k) ? World.flat(b) : "?";
        StringBuilder all = new StringBuilder();
        for (Symbol s : c.members().getSymbols()) if (s instanceof MethodSymbol m && w.isSerialHook(m) && !(record && m.type.getReturnType().hasTag(TypeTag.VOID))) all.append(", ").append(quote(m.name + "()|" + (m.flags() & 7) + "|" + id(w.methodName(m)).replace("@", "")));
        for (JCTree t : d.defs) if (t instanceof JCVariableDecl v && !w.isStatic(v.sym) && (v.sym.flags() & Flags.TRANSIENT) == 0) all.append(", ").append(quote(v.name + "|" + typeDescriptor(types.erasure(v.sym.type)).replace('.', '/') + "|" + fieldName(v.sym).replace("@", "")));
        if (hasOuter(c)) { int depth = 0; for (Type t = c.type.getEnclosingType(); (t = t.getEnclosingType()).hasTag(TypeTag.CLASS); ) depth++; all.append(", ").append(quote("this$" + depth + "|" + typeDescriptor(types.erasure(c.type.getEnclosingType())).replace('.', '/') + "|outerThis")); }
        for (VarSymbol v : captures(c)) all.append(", ").append(quote("val$" + v.name + "|" + typeDescriptor(types.erasure(v.type)).replace('.', '/') + "|val_" + v.name.toString().replace('$', '_')));
        line(o, "[JavaSerial(" + quote(id) + ", " + quote(maker) + all + ")]");
    }
    /** Java's own list of methods, bridges included: modifiers, whether translated, name, C# name, result, parameters, exceptions, annotations, and a bridge's real parameters. */
    void listMethods(ClassSymbol c, JCClassDecl d, StringBuilder o) {
        boolean[] hidden = {false};   // javac makes methods of its own out of lambdas
        new TreeScanner() { @Override public void visitLambda(JCLambda t) { hidden[0] = true; } @Override public void visitReference(JCMemberReference t) { hidden[0] = true; } @Override public void visitClassDef(JCClassDecl t) { if (t == d) super.visitClassDef(t); } }.scan(d);
        StringBuilder b = new StringBuilder(); List<Symbol> all = new ArrayList<>(); for (Symbol s : c.members().getSymbols()) all.add(0, s);
        for (Symbol s : all) if (s instanceof MethodSymbol m && !m.isConstructor() && !m.name.toString().startsWith("<") && (m.flags() & (Flags.SYNTHETIC | Flags.BRIDGE)) == 0)
            b.append(", ").append(quote(entry(m, m, m.flags() & 0xFFF & ~(Flags.VOLATILE | Flags.TRANSIENT | ((m.flags() & Flags.DEFAULT) != 0 ? Flags.ABSTRACT : 0)) | (m.isVarArgs() ? 0x80 : 0), "")));
        if (w.isEnum(c)) b.append(", ").append(quote("4106|-|$values|-|" + "[L" + World.flat(c) + ";|||||"));
        for (MethodSymbol[] e : bridges(c)) b.append(", ").append(quote(entry(e[0], e[1], e[1].flags() & Flags.AccessFlags | 0x1040, params(e[1]))));
        line(o, "[JavaMethods(" + hidden[0] + b + ")]");
    }
    /** Generic types as javac writes them into a class file: of the class, then of its fields and methods. A type without any is left out. */
    void listSignatures(ClassSymbol c, StringBuilder o) {
        StringBuilder b = new StringBuilder(); boolean generic = c.type.allparams().nonEmpty() && c.type.getTypeArguments().nonEmpty() || types.supertype(c.type).allparams().nonEmpty(); for (Type t : types.interfaces(c.type)) generic |= t.allparams().nonEmpty();
        Signatures g = new Signatures();
        if (generic) { if (c.type.getTypeArguments().nonEmpty()) g.assembleParamsSig(c.type.getTypeArguments()); Type up = types.supertype(c.type); g.assembleSig(up.hasTag(TypeTag.CLASS) ? up : syms.objectType); for (Type t : types.interfaces(c.type)) g.assembleSig(t); }
        b.append(quote(g.take()));
        if (c.packge().modle == syms.unnamedModule) for (Symbol s : c.members().getSymbols()) {
            if (s instanceof VarSymbol v && w.listsFields && !types.isSameType(v.type, types.erasure(v.type))) { g.assembleSig(v.type); b.append(", ").append(quote(v.name + " " + g.take())); }
            else if (s instanceof MethodSymbol m && w.listsMethods && !m.isConstructor() && (!types.isSameType(m.type, m.erasure(types)) || hasGenericThrown(m))) { g.assembleSig(m.type); b.append(", ").append(quote(m.name + "(" + params(m) + ")" + javaName(w.er(m.type.getReturnType())) + " " + g.take())); }
        }
        line(o, "[JavaSignatures(" + b + ")]");
    }
    boolean hasGenericThrown(MethodSymbol m) { for (Type t : m.type.getThrownTypes()) if (t.hasTag(TypeTag.TYPEVAR)) return true; return false; }
    final class Signatures extends Types.SignatureGenerator {
        StringBuilder text = new StringBuilder(); Signatures() { super(types); }
        @Override protected void append(char c) { text.append(c); } @Override protected void append(byte[] b) { text.append(new String(b, java.nio.charset.StandardCharsets.UTF_8)); } @Override protected void append(com.sun.tools.javac.util.Name n) { text.append(n); }
        String take() { String s = text.toString(); text.setLength(0); return s; }
    }
    String params(MethodSymbol m) { StringJoiner ps = new StringJoiner(","); for (Type p : w.er(m.type).getParameterTypes()) ps.add(javaName(p)); return ps.toString(); }
    String entry(MethodSymbol shape, MethodSymbol real, long flags, String to) {
        StringJoiner thrown = new StringJoiner(","); for (Type t : types.erasure(real.type.getThrownTypes())) thrown.add(javaName(t));
        return flags + "|" + (w.emits(real) && !failures.containsKey(real) ? "r" : "-") + "|" + real.name + "|" + id(w.methodName(real)).replace("@", "") + "|" + javaName(w.er(shape.type.getReturnType())) + "|" + params(shape) + "|" + thrown + "|" + kept(real).trim() + "|" + to + "|" + (shape == real && generic(real) ? "g" : "");
    }
    boolean generic(MethodSymbol m) { for (Type p : m.type.getParameterTypes()) if (!types.isSameType(p, types.erasure(p)) || p.isParameterized()) return true; return false; }
    final Map<ClassSymbol, List<MethodSymbol[]>> bridgesOf = new HashMap<>();
    /** The bridges javac adds to a class: the method whose erased shape it has, and the one it calls. */
    List<MethodSymbol[]> bridges(ClassSymbol c) {
        List<MethodSymbol[]> known = bridgesOf.get(c); if (known != null) return known;
        List<MethodSymbol[]> r = new ArrayList<>(); LinkedHashSet<ClassSymbol> ups = new LinkedHashSet<>(); above(c, ups); ups.remove(c);
        for (ClassSymbol u : ups) for (Symbol s : u.members().getSymbols()) if (s instanceof MethodSymbol m && World.isVirtual(m) && !m.name.toString().startsWith("<") && (m.flags() & (Flags.SYNTHETIC | Flags.BRIDGE)) == 0 && m.isMemberOf(c, types)) {
            MethodSymbol impl = m.implementation(c, types, true); if (impl == null) continue; ClassSymbol at = null; boolean itself = false;
            for (Type t = c.type; at == null && t.hasTag(TypeTag.CLASS); t = types.supertype(t)) {
                ClassSymbol k = (ClassSymbol) t.tsym;
                for (Symbol x : k.members().getSymbolsByName(m.name)) if (x instanceof MethodSymbol q && World.isVirtual(q) && shape(q).equals(shape(m))) { at = k; itself = q == m; }
                for (MethodSymbol[] e : k == c ? r : bridges(k)) if (e[0].name == m.name && shape(e[0]).equals(shape(m))) at = k;
            }
            if (at != null && !itself && at.isSubClass(impl.owner, types)) continue;
            Type e1 = m.erasure(types), e2 = impl.erasure(types); boolean differs = !same(c, m, e1);
            if (impl != m ? differs || !same(c, impl, e2) || !types.isSameType(e1.getReturnType(), e2.getReturnType()) : false) { if (!shape(m).equals(shape(impl)) || impl.owner != c) r.add(new MethodSymbol[] {m, impl}); }
            else if (impl == m && impl.owner != c && (impl.flags() & Flags.FINAL) == 0 && (m.flags() & (Flags.ABSTRACT | Flags.PUBLIC)) == Flags.PUBLIC && (c.flags() & Flags.PUBLIC) > (impl.owner.flags() & Flags.PUBLIC)) r.add(new MethodSymbol[] {m, impl});
        }
        bridgesOf.put(c, r); return r;
    }
    String shape(MethodSymbol m) { return params(m) + ")" + javaName(w.er(m.type.getReturnType())); }
    boolean same(ClassSymbol c, MethodSymbol m, Type erased) { return types.isSameType(types.erasure(types.memberType(c.type, m)), erased); }
    void above(ClassSymbol c, Set<ClassSymbol> to) {
        to.add(c); Type s = types.supertype(c.type); if (s.hasTag(TypeTag.CLASS)) above((ClassSymbol) s.tsym, to); for (Type i : types.interfaces(c.type)) above((ClassSymbol) i.tsym, to);
    }
    /** Every annotation that Java keeps at run time: the element it is on, its type and its values. See runtime/annotations.txt. */
    void listAnnotations(ClassSymbol c, JCClassDecl d, StringBuilder o) {
        List<String> all = new ArrayList<>(); boolean own = c.packge().modle == syms.unnamedModule;
        notes("", c, true, all);
        for (Symbol s : c.members().getSymbols()) {
            if (s instanceof VarSymbol v) notes("f:" + v.name, v, own, all);
            else if (s instanceof MethodSymbol m && m.isConstructor()) {
                StringJoiner ps = new StringJoiner(","); if (hasOuter(c)) ps.add(World.flat((ClassSymbol) c.type.getEnclosingType().tsym)); for (Type p : m.type.getParameterTypes()) ps.add(javaName(types.erasure(p)));
                notes("c:(" + ps + ")", m, own, all); if (w.isEnum(c) || isLocal(c)) all.add("c:(" + ps + ")#|?|?"); else parameterNotes("c:(" + ps + ")", m, hasOuter(c) ? 1 : 0, own, all);
            }
            else if (s instanceof MethodSymbol m && !m.name.toString().startsWith("<") && (m.flags() & (Flags.SYNTHETIC | Flags.BRIDGE)) == 0) {
                String key = "m:" + m.name + "(" + shape(m); notes(key, m, own, all); parameterNotes(key, m, 0, own, all);
                if ((c.flags() & Flags.ANNOTATION) != 0 && m.getDefaultValue() != null) { String v = noteValue(m.getDefaultValue()); all.add("d:" + m.name + "||" + (v == null ? "?" : v)); }
            }
        }
        for (MethodSymbol[] e : bridges(c)) { String key = "m:" + e[1].name + "(" + shape(e[0]); notes(key, e[1], own, all); parameterNotes(key, e[1], 0, own, all); }
        StringJoiner b = new StringJoiner(", "); for (String x : all) b.add(quote(x)); line(o, "[JavaAnnotations(" + b + ")]");
    }
    void parameterNotes(String key, MethodSymbol m, int first, boolean own, List<String> to) { if (m.params != null) for (VarSymbol p : m.params) notes(key + "#" + first++, p, own, to); }
    void notes(String key, Symbol s, boolean known, List<String> to) {
        for (Attribute.Compound a : s.getDeclarationAttributes()) if (types.getRetention(a) == Attribute.RetentionPolicy.RUNTIME) { String v = known ? noteValue(a) : null; to.add(key + "|" + World.flat((ClassSymbol) a.type.tsym) + "|" + (v == null ? "?" : v)); }
    }
    /** An annotation's value as text, or null when it needs a class that is not part of the program. */
    String noteValue(Attribute a) {
        if (a instanceof Attribute.Constant k) {
            Object v = k.value;
            return switch (k.type.getTag()) {
                case BOOLEAN -> "Z" + v + ";"; case BYTE -> "B" + v + ";"; case SHORT -> "S" + v + ";"; case CHAR -> "C" + v + ";"; case INT -> "I" + v + ";"; case LONG -> "J" + v + ";";
                case FLOAT -> "F" + Float.floatToIntBits((Float) v) + ";"; case DOUBLE -> "D" + Double.doubleToLongBits((Double) v) + ";";
                default -> { StringBuilder b = new StringBuilder(); for (char x : ((String) v).toCharArray()) if (x == '\\') b.append("\\\\"); else if (Character.isSurrogate(x)) b.append(String.format("\\u%04x", (int) x)); else b.append(x); yield "T" + sized(b.toString()); }
            };
        }
        if (a instanceof Attribute.Class k) return usable(k.classType) ? "L" + sized(javaName(types.erasure(k.classType))) : null;
        if (a instanceof Attribute.Enum k) return usable(k.type) ? "E" + sized(World.flat((ClassSymbol) k.value.owner)) + sized(k.value.name.toString()) : null;
        if (a instanceof Attribute.Array k) {
            Type e = types.erasure(types.elemtype(k.type)); if (!usable(e)) return null; StringBuilder b = new StringBuilder("[" + sized(javaName(e)) + k.values.length + ":");
            for (Attribute v : k.values) { String x = noteValue(v); if (x == null) return null; b.append(x); } return b.toString();
        }
        if (a instanceof Attribute.Compound k && usable(k.type)) {
            StringBuilder b = new StringBuilder("A" + sized(World.flat((ClassSymbol) k.type.tsym)) + k.values.size() + ":");
            for (var v : k.values) { String x = noteValue(v.snd); if (x == null) return null; b.append(sized(v.fst.name.toString())).append(x); } return b.toString();
        }
        return null;
    }
    static String sized(String s) { return s.length() + ":" + s; }
    boolean usable(Type t) { while (t.hasTag(TypeTag.ARRAY)) t = types.elemtype(t); return !(t.tsym instanceof ClassSymbol c) || !t.hasTag(TypeTag.CLASS) || c == syms.objectType.tsym || w.live.contains(c) && !w.isTrap(c); }
    /** The annotations Java keeps at run time, by name. */
    String kept(Symbol s) {
        StringBuilder b = new StringBuilder();
        for (Attribute.Compound a : s.getDeclarationAttributes()) if (types.getRetention(a) == Attribute.RetentionPolicy.RUNTIME) b.append(' ').append(World.flat((ClassSymbol) a.type.tsym));
        return b.toString();
    }
    void classType(ClassSymbol c, StringBuilder o) {
        JCClassDecl d = w.tree(c); if (d == null) throw new IllegalStateException("no source for " + World.flat(c) + ", reached through " + w.trail(c)); World.Plan plan = w.plan(c); boolean inst = w.inst.contains(c), ext = c == syms.stringType.tsym, abs = (c.flags() & Flags.ABSTRACT) != 0 || !inst && !ext;
        if (w.isEnum(c) && !abs) for (World.Slot s : plan.slots.values()) if (s.isAbstract) abs = true;
        if (w.isUser(c) && w.units.get(c).docComments != null) docText(w.units.get(c).docComments.getCommentText(d), o);
        if (isLocal(c) || c.owner.kind == Kinds.Kind.TYP) javaName(c, o);
        List<String> bases = new ArrayList<>(); Type sup = types.supertype(c.type);
        if (!ext) {
            bases.add(sup.tsym == syms.objectType.tsym ? "JavaObject" : name((ClassSymbol) sup.tsym, false));
            LinkedHashSet<ClassSymbol> is = new LinkedHashSet<>(); for (Type i : types.interfaces(c.type)) is.add((ClassSymbol) i.tsym);
            for (MethodSymbol[] e : plan.explicit) { boolean covered = false; for (ClassSymbol i : is) covered |= i.isSubClass(e[0].owner, types); if (!covered) is.add((ClassSymbol) e[0].owner); }
            for (ClassSymbol i : is) bases.add(name(i, false));
        }
        String mods = "public " + (ext ? "static " : abs ? "abstract " : (c.flags() & Flags.FINAL) != 0 ? "sealed " : "");
        for (Type t : types.interfaces(c.type)) if (t.tsym.flatName().contentEquals("java.lang.Comparable") && t.getTypeArguments().nonEmpty() && t.getTypeArguments().head.tsym == c && t.getTypeArguments().head.getTypeArguments().isEmpty()) line(o, "[JavaSelfComparable]");
        if (w.findsConstructors) {
            StringBuilder b = new StringBuilder().append(w.isEnum(c) || isLocal(c) || !captures(c).isEmpty()); StringJoiner thrown = new StringJoiner(", "); boolean throwing = false;
            for (Symbol s : c.members().getSymbols()) if (s instanceof MethodSymbol k && k.isConstructor()) {
                StringJoiner ps = new StringJoiner(","); if (hasOuter(c)) ps.add(World.flat((ClassSymbol) c.type.getEnclosingType().tsym)); for (Type p : k.type.getParameterTypes()) ps.add(javaName(types.erasure(p)));
                b.append(", ").append(quote(Long.toHexString(k.flags() & 7 | (k.isVarArgs() ? 8 : 0)) + (w.reached.contains(k) ? "r" : "-") + ps));
                StringJoiner ts = new StringJoiner(","); for (Type t : k.type.getThrownTypes()) { ts.add(javaName(types.erasure(t))); throwing = true; } thrown.add(quote(ts.toString()));
            }
            line(o, "[JavaConstructors(" + b + (throwing ? ", Throws = new string[] {" + thrown + "}" : "") + ")]");
        }
        listFields(c, d, o);
        line(o, mods + "partial class " + simple(c) + (bases.isEmpty() ? "" : " : " + String.join(", ", bases)) + " {");
        if (w.traced && w.frozen && w.isUser(c)) {
            TreeMap<String, String> names = new TreeMap<>(); for (JCTree t : d.defs) if (t instanceof JCVariableDecl v && !w.isStatic(v.sym)) names.put(v.name.toString(), fieldName(v.sym).replace("@", ""));
            StringBuilder b = new StringBuilder(); names.forEach((k, v) -> b.append(k).append('=').append(v).append(';')); line(o, "    internal const string umigFields = " + quote(b.toString()) + ";"); w.tracedClasses.add(World.flat(c));
        }
        ctx.indent = 1;
        // constants and statics
        JCTree clinit = null;   // the first static block, when hand-written text replaces them all
        List<JCTree> statics = new ArrayList<>(), insts = new ArrayList<>(); boolean trap = w.isTrap(c), blockSeen = false, mixed = false; List<MethodSymbol> ctors = new ArrayList<>(); int primary = 0;
        for (JCTree t : d.defs) {
            if (t instanceof JCVariableDecl v && w.fields.contains(v.sym)) { if (w.isStatic(v.sym)) { if (v.init != null && v.sym.getConstValue() == null) { statics.add(v); mixed |= blockSeen; } } else if (v.init != null) insts.add(v); }
            else if (t instanceof JCBlock b) { if ((b.flags & Flags.STATIC) != 0) { if (w.initialized.contains(c) && !w.overrides.drops.contains(World.flat(c) + "#<clinit>") && !(clinit != null && statics.contains(clinit))) { statics.add(b); if (w.overrides.replaces.containsKey(World.flat(c) + "#<clinit>")) clinit = b; blockSeen = true; } } else insts.add(b); }
            else if (t instanceof JCMethodDecl k && k.sym.isConstructor() && w.reached.contains(k.sym)) { ctors.add(k.sym); if (!TreeInfo.isSelfCall(k.body.stats.isEmpty() ? null : k.body.stats.head) || TreeInfo.name(((JCMethodInvocation) ((JCExpressionStatement) k.body.stats.head).expr).meth) != w.names._this) primary++; }
        }
        boolean direct = sup.tsym == syms.objectType.tsym || w.isEnum(c); boolean allSafe = direct && inst;
        for (JCTree t : insts) if (!(t instanceof JCVariableDecl v && safeInline(v.init))) allSafe = false;
        if (trap) { statics.clear(); insts.clear(); }
        inits = allSafe || !inst ? List.of() : insts; inlineInit = primary <= 1;
        boolean baseInit = sup.tsym instanceof ClassSymbol b && b != syms.objectType.tsym && !w.isNative(b) && hasStaticInit(b);
        // C# runs the initializers of static fields before the constructor that initializes the superclass; Java, after.
        boolean late = false; if (baseInit && w.isUser(c)) for (JCTree t : statics) late |= !(t instanceof JCVariableDecl v && !acts(v.init));
        List<String> enumNames = new ArrayList<>();
        boolean valued = false;
        for (JCTree t : d.defs) if (t instanceof JCVariableDecl v && w.fields.contains(v.sym)) {
            if (ext && !w.isStatic(v.sym)) continue;
            VarSymbol f = v.sym; boolean stat = w.isStatic(f), fin = (f.flags() & Flags.FINAL) != 0; Overrides.Section rep = w.overrides.replaces.get(World.flat(c) + "#" + f.name);
            if (rep != null) { o.append(rep.text); statics.remove(v); continue; }
            if (w.isUser(c) && w.units.get(c).docComments != null) docText(w.units.get(c).docComments.getCommentText(v), o);
            String vol = (f.flags() & Flags.VOLATILE) != 0 && !(f.type.hasTag(TypeTag.LONG) || f.type.hasTag(TypeTag.DOUBLE)) ? "volatile " : "", acc = access(f), line;
            if (stat && f.getConstValue() != null) line = acc + constant(f) + cs(f.type) + " " + fieldName(f) + " = " + coerce(literal(f.getConstValue(), f.type), f.type, f.type).s + ";";
            else if (stat && (f.flags() & Flags.ENUM) != 0 && w.isEnum(c)) { enumNames.add(fieldName(f)); line = null; Ctx old = enter(c, v, true); ctx.indent = 1; String e = expr(v.init, f.type).s; int k = e.indexOf('('); line = "public static readonly " + cs(f.type) + " " + fieldName(f) + " = " + e.substring(0, k + 1) + quote(f.name.toString()) + ", " + ordinal(f) + (e.charAt(k + 1) == ')' ? "" : ", ") + e.substring(k + 1) + ";"; ctx = old; statics.remove(v); }
            else {
                boolean inline = v.init != null && !trap && (stat ? statics.contains(v) && !mixed && !late && !failures.containsKey(f) : allSafe && insts.contains(v) && !failures.containsKey(f)); String init = "";
                if (inline) { Ctx old = enter(c, v, stat); ctx.indent = 1; init = " = " + fieldInit(v); ctx = old; if (stat) statics.remove(v); }
                boolean ro = fin && vol.isEmpty() && (stat || allSafe || inlineInit || v.init == null) && !trap;
                line = acc + " " + (stat ? "static " : "") + (ro ? "readonly " : "") + vol + cs(f.type) + " " + fieldName(f) + init + ";";
            }
            if ((f.flags() & Flags.ENUM) == 0 && !valued) { valued = true; enumValues(c, enumNames, o); }   // Java fills the array before the other static fields
            line(o, line);
        }
        if (!valued) enumValues(c, enumNames, o);
        if (hasOuter(c)) line(o, "internal readonly " + name(c.owner.enclClass(), false) + " outerThis;");
        for (VarSymbol v : captures(c)) line(o, "internal readonly " + cs(v.type) + " val_" + v.name.toString().replace('$', '_') + ";");
        boolean preciseInit = false; for (JCTree t : d.defs) if (t instanceof JCVariableDecl v && w.fields.contains(v.sym) && w.isStatic(v.sym) && v.init != null && v.sym.getConstValue() == null) preciseInit = true;
        if (!statics.isEmpty() || preciseInit || baseInit && w.initialized.contains(c)) {
            if (statics.isEmpty() && !baseInit) line(o, "static " + simple(c) + "() { }");
            else {
                line(o, "static " + simple(c) + "() {"); if (baseInit) line(o, "    System.Runtime.CompilerServices.RuntimeHelpers.RunClassConstructor(typeof(" + name((ClassSymbol) sup.tsym, false) + ").TypeHandle);");
                for (JCTree t : statics) { if (t == clinit) { o.append(w.overrides.replaces.get(World.flat(c) + "#<clinit>").text); continue; } Ctx old = enter(c, t, true); ctx.indent = 2; if (t instanceof JCVariableDecl v) line(o, fieldName(v.sym) + " = " + (failures.containsKey(v.sym) ? "JRT.TrapValue<" + cs(v.sym.type) + ">(" + quote(v.sym.owner + "." + v.name + ": " + failures.get(v.sym)) + ")" : fieldInit(v)) + ";"); else if (failures.containsKey(c)) line(o, "throw JRT.Trap(" + quote(failures.get(c)) + ");"); else if (statics.size() == 1) for (JCStatement s : ((JCBlock) t).stats) stmt(s, o); else stmt((JCBlock) t, o); ctx = old; }
                line(o, "}");
            }
        }
        for (Overrides.Section s : w.overrides.adds.getOrDefault(World.flat(c), List.of())) o.append(s.text);
        if (!inits.isEmpty() && !inlineInit) { Ctx old = enter(c, null, false); ctx.indent = 1; line(o, "private void init__" + simple(c) + "() {"); ctx.indent++; initializers(c, o); ctx.indent--; line(o, "}"); ctx = old; }
        if (ctors.isEmpty() && !ext) shellConstructor(c, sup, o);
        for (JCTree t : d.defs) if (t instanceof JCMethodDecl k && w.reached.contains(k.sym)) { o.append('\n'); method(k.sym, o); }
        for (Symbol s : c.members().getSymbols()) if (s instanceof MethodSymbol m && w.reached.contains(m) && !w.methodDecls.containsKey(m)) { o.append('\n'); method(m, o); }
        if (w.isEnum(c) || (c.flags() & Flags.RECORD) != 0) { }
        ctx.indent = 1; synthesized(c, plan, abs, o);
        nestedTypes(c, o);
        ctx.indent = 0; line(o, "}");
    }
    boolean hasStaticInit(ClassSymbol c) {
        if (c == syms.objectType.tsym || w.isNative(c)) return false;
        for (JCTree t : w.tree(c).defs) if (t instanceof JCBlock b && (b.flags & Flags.STATIC) != 0 && w.isUser(c)) return true;
            else if (t instanceof JCVariableDecl v && w.isStatic(v.sym) && v.init != null && w.isUser(c) && acts(v.init)) return true;
        return types.supertype(c.type).tsym instanceof ClassSymbol s && hasStaticInit(s);
    }
    void shellConstructor(ClassSymbol c, Type sup, StringBuilder o) { line(o, "internal " + simple(c) + "()" + shellBase(sup) + " { }"); }
    /** A base call that only has to compile: the object is never created. */
    String shellBase(Type sup) {
        if (sup.tsym == syms.objectType.tsym) return "";
        ClassSymbol b = (ClassSymbol) sup.tsym; MethodSymbol pick = null; boolean any = false;
        for (Symbol s : b.members().getSymbols()) if (s instanceof MethodSymbol m && m.isConstructor() && w.emits(m)) { any = true; if (pick == null || m.type.getParameterTypes().size() < pick.type.getParameterTypes().size()) pick = m; }
        if (!any) return "";
        List<String> as = new ArrayList<>(); if (w.isEnum(b) || b == syms.enumSym) { as.add("null"); as.add("0"); }
        if (b != syms.enumSym) { if (hasOuter(b)) as.add("null"); for (Type p : w.er(pick.type).getParameterTypes()) as.add("default(" + cs(p) + ")"); for (VarSymbol v : captures(b)) as.add("default(" + cs(v.type) + ")"); if (w.ctorCollides(pick)) as.add("default(JRT.Tag)"); }
        if ((pick.flags() & Flags.PRIVATE) != 0) w.crossPrivate.add(pick);
        return " : base(" + String.join(", ", as) + ")";
    }
    /** Bridges, default-method forwarders and abstract placeholders that Java leaves implicit. */
    void synthesized(ClassSymbol c, World.Plan p, boolean abs, StringBuilder o) {
        if (c == syms.stringType.tsym) return;
        for (World.Slot s : p.bridges) line(o, "public override " + cs(s.ret) + " " + id(s.name) + "(" + formals(s.origin) + ") => " + forwardTo(s.impl, s.origin, s.ret, "this") + ";");
        String open = (c.flags() & Flags.FINAL) != 0 ? "" : "virtual ";
        for (World.Slot s : p.forwards) line(o, "public " + (s.introducedBy == c ? open : "override ") + cs(s.ret) + " " + id(s.name) + "(" + formals(s.origin) + ") => " + defaultCall(s.impl, s.origin, s.ret, "this") + ";");
        for (World.Slot s : p.abstracts) if (abs) line(o, "public abstract " + cs(s.ret) + " " + id(s.name) + "(" + formals(s.origin) + ");");
        else line(o, "public " + open + cs(s.ret) + " " + id(s.name) + "(" + formals(s.origin) + ") { throw JRT.Trap(" + quote("abstract " + s.name) + "); }");
        for (MethodSymbol[] e : p.explicit) line(o, cs(w.ret(e[0])) + " " + name((ClassSymbol) e[0].owner, false) + "." + id(w.methodName(e[0])) + "(" + formals(e[0]) + ") => "
            + (w.isInterface(e[1].owner) ? defaultCall(e[1], e[0], w.ret(e[0]), "this") : forwardTo(e[1], e[0], w.ret(e[0]), "this")) + ";");
    }
    String formals(MethodSymbol m) { StringBuilder b = new StringBuilder(); int i = 0; for (Type t : w.er(m.type).getParameterTypes()) b.append(i > 0 ? ", " : "").append(cs(t)).append(" p").append(i++); return b.toString(); }
    String actuals(MethodSymbol to, MethodSymbol from) {
        StringBuilder b = new StringBuilder(); int i = 0; List<Type> src = new ArrayList<>(w.er(from.type).getParameterTypes());
        for (Type t : w.er(to.type).getParameterTypes()) { Code c = new Code("p" + i, PRIMARY, src.get(i)); b.append(i > 0 ? ", " : "").append(cs(src.get(i)).equals(cs(t)) ? c.s : cast(c, t).s); i++; }
        return b.toString();
    }
    String forwardTo(MethodSymbol to, MethodSymbol from, Type ret, String self) {
        Code c = new Code(self + "." + id(w.methodName(to)) + "(" + actuals(to, from) + ")", PRIMARY, w.ret(to)); return ret.hasTag(TypeTag.VOID) || assignable(c.t, ret) || ret.isPrimitive() ? c.s : cast(c, ret).s;
    }
    String defaultCall(MethodSymbol to, MethodSymbol from, Type ret, String self) {
        String a = actuals(to, from); Code c = new Code(name((ClassSymbol) to.owner, true) + "." + id(w.methodName(to)) + "_default(" + self + (a.isEmpty() ? "" : ", ") + a + ")", PRIMARY, w.ret(to));
        return ret.hasTag(TypeTag.VOID) || assignable(c.t, ret) || ret.isPrimitive() ? c.s : cast(c, ret).s;
    }

    void interfaceType(ClassSymbol c, StringBuilder o) {
        JCClassDecl d = w.tree(c); if (w.isUser(c) && w.units.get(c).docComments != null) docText(w.units.get(c).docComments.getCommentText(d), o);
        if (c.owner.kind == Kinds.Kind.TYP) javaName(c, o);
        listFields(c, d, o);
        List<String> bases = new ArrayList<>(); for (Type i : types.interfaces(c.type)) bases.add(name((ClassSymbol) i.tsym, false));
        List<MethodSymbol> all = new ArrayList<>(); for (Symbol s : c.members().getSymbols()) if (s instanceof MethodSymbol m && w.reached.contains(m)) all.add(0, m);
        List<MethodSymbol> own = new ArrayList<>(); for (MethodSymbol m : all) if (World.isVirtual(m) && w.interfaceRoot(m) == m && !w.overridesObject(m)) own.add(m);
        StringBuilder h = new StringBuilder("public interface " + simple(c) + (bases.isEmpty() ? "" : " : " + String.join(", ", bases)) + " {");
        if (own.isEmpty()) line(o, h + " }"); else { line(o, h.toString()); for (MethodSymbol m : own) line(o, "    " + cs(w.ret(m)) + " " + id(w.methodName(m)) + "(" + named(m) + ");"); line(o, "}"); }
        // companion: constants, static methods, default bodies, lambda adapter, nested types
        StringBuilder b = new StringBuilder(); ctx.indent = 1; boolean trap = w.isTrap(c), init = false;
        for (JCTree t : d.defs) if (t instanceof JCVariableDecl v && w.fields.contains(v.sym)) {
            VarSymbol f = v.sym; Overrides.Section rep = w.overrides.replaces.get(World.flat(c) + "#" + f.name); if (rep != null) { b.append(rep.text); continue; }
            if (f.getConstValue() != null) line(b, "public" + constant(f) + cs(f.type) + " " + fieldName(f) + " = " + coerce(literal(f.getConstValue(), f.type), f.type, f.type).s + ";");
            else { init = true; Ctx old = enter(c, v, true); ctx.indent = 1; line(b, "public static readonly " + cs(f.type) + " " + fieldName(f) + " = " + (trap || failures.containsKey(f) ? "null" : fieldInit(v)) + ";"); ctx = old; }
        }
        if (init) line(b, "static " + simple(c) + "_() { }");
        for (Overrides.Section s : w.overrides.adds.getOrDefault(World.flat(c), List.of())) b.append(s.text);
        for (MethodSymbol m : all) { JCMethodDecl k = w.methodDecls.get(m); if (k != null && k.body != null) method(m, b); }
        for (MethodSymbol m : dispatchers) if (m.owner == c) dispatcher(m, b);
        if (w.lambdas.contains(c)) lambdaAdapter(c, b);
        nestedTypes(c, b);
        if (b.length() > 0) { ctx.indent = 0; line(o, "public static partial class " + simple(c) + "_ {"); o.append(b); line(o, "}"); }
    }
    String named(MethodSymbol m) {
        JCMethodDecl k = w.methodDecls.get(m); if (k == null) return formals(m);
        StringBuilder b = new StringBuilder(); for (JCVariableDecl p : k.params) b.append(b.length() > 0 ? ", " : "").append(cs(p.sym.type)).append(' ').append(id(p.name.toString())); return b.toString();
    }
    void dispatcher(MethodSymbol m, StringBuilder o) {
        ClassSymbol c = (ClassSymbol) m.owner; String f = formals(m), n = id(w.methodName(m)); StringBuilder a = new StringBuilder(); int i = 0; for (Type t : m.type.getParameterTypes()) a.append(i > 0 ? ", " : "").append("p").append(i++);
        MethodSymbol s = types.isSubtype(syms.stringType, w.er(c.type)) ? w.impl(m, (ClassSymbol) syms.stringType.tsym) : null; String other = "((" + name(c, false) + ")self)." + n + "(" + a + ")";
        String str = s == null ? null : w.isInterface(s.owner) ? null : n.equals("length") ? "s.Length" : name((ClassSymbol) syms.stringType.tsym, false) + "." + id(w.methodName(s)) + "(s" + (i > 0 ? ", " : "") + actuals(s, m) + ")";
        if (s != null && str == null) str = name(c, true) + "." + id(w.methodName(s)) + "_default((" + name(c, false) + ")(object)s" + (i > 0 ? ", " : "") + a + ")";
        line(o, "public static " + cs(w.ret(m)) + " " + n + "(object self" + (f.isEmpty() ? "" : ", ") + f + ") => " + (str == null ? "" : "self is string s ? " + str + " : ") + other + ";");
    }
    /** What {@code Class.getName} gives for an erased type. */
    String javaName(Type t) { return t.hasTag(TypeTag.ARRAY) ? typeDescriptor(t) : t.isPrimitive() ? t.toString() : World.flat((ClassSymbol) t.tsym); }
    String typeDescriptor(Type t) {
        if (t.hasTag(TypeTag.ARRAY)) return "[" + typeDescriptor(types.elemtype(t));
        return switch (t.getTag()) { case INT -> "I"; case LONG -> "J"; case SHORT -> "S"; case BYTE -> "B"; case CHAR -> "C"; case BOOLEAN -> "Z"; case FLOAT -> "F"; case DOUBLE -> "D"; default -> "L" + World.flat((ClassSymbol) t.tsym) + ";"; };
    }
    void lambdaAdapter(ClassSymbol c, StringBuilder o) {
        MethodSymbol d = (MethodSymbol) types.findDescriptorSymbol(c), root = w.interfaceRoot(d); String ret = cs(w.ret(d));
        line(o, "public delegate " + ret + " Body(" + formals(root) + ");"); line(o, "public sealed class Lambda : JavaObject, " + name(c, false) + " {");
        ctx.indent++; if (w.adaptsHandles) line(o, "internal const string Throws = " + quote(d.getThrownTypes().stream().map(t -> World.flat((ClassSymbol) w.er(t).tsym)).collect(java.util.stream.Collectors.joining(","))) + ";");
        line(o, "private readonly Body body;"); line(o, "public Lambda(Body body) { this.body = body; }");
        List<ClassSymbol> all = new ArrayList<>(w.supers(c)); all.add(c); Set<String> done = new HashSet<>();
        for (ClassSymbol i : all) if (w.isInterface(i)) for (Symbol s : i.members().getSymbols()) if (s instanceof MethodSymbol m && World.isVirtual(m) && w.emits(m) && w.interfaceRoot(m) == m && !w.overridesObject(m)) {
            MethodSymbol k = w.impl(m, c); String own = name(i, false) + ".", head = cs(w.ret(m)) + " "; boolean first = done.add(w.key(m) );
            String sig = (first ? "public " + head : head + own) + id(w.methodName(m)) + "(" + formals(m) + ") => ";
            if (k != null) line(o, sig + defaultCall(k, m, w.ret(m), "this") + ";");
            else { Code r = new Code("body(" + actuals(root, m) + ")", PRIMARY, w.ret(d)); line(o, sig + (w.ret(m).hasTag(TypeTag.VOID) || w.ret(m).isPrimitive() || assignable(r.t, w.ret(m)) ? r.s : cast(r, w.ret(m)).s) + ";"); }
        }
        ctx.indent--; line(o, "}");
    }

    /** One C# file per top-level class. */
    String file(ClassSymbol c) {
        fileTop = c; namespace = c.packge().fullname.toString(); imports = new TreeMap<>(); stringMethods = false; ctx = new Ctx(); ctx.cls = c; push();
        StringBuilder body = new StringBuilder(); type(c, body);
        if (w.isInterface(c) || !w.isNative(c)) { }
        StringBuilder o = new StringBuilder("// Generated by umig java-csharp from " + World.flat(c) + ". Do not edit.\n");
        if (stringMethods || w.isNative(c)) o.append("using static java.lang.String;\n");
        for (var e : imports.entrySet()) o.append("using ").append(e.getKey()).append(" = ").append(e.getValue()).append(";\n");
        if (!namespace.isEmpty()) o.append("\nnamespace ").append(ns(namespace)).append(";\n");
        String text = o.append('\n').append(body).toString();
        return namespace.startsWith("java.lang") ? text.replaceAll("(?<![\\w.:])System\\.", "global::System.") : text;
    }
}

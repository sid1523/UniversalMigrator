"""Seeded generator of terminating Java programs for differential testing.

Each program is one class with nested types whose ``run()`` returns a log of
everything it computed. Programs avoid only what Java itself leaves open
(identity hashes, clocks, thread timing); overflow, narrowing, NaN, division by
zero, bad casts and bad indices are generated on purpose.
"""
from __future__ import annotations

import random

NUMERIC = ("int", "long", "double", "float", "byte", "short", "char")
RANK = {"byte": 0, "short": 1, "char": 1, "int": 2, "long": 3, "float": 4, "double": 5}
BOX = {"int": "Integer", "long": "Long", "double": "Double", "float": "Float", "byte": "Byte", "short": "Short", "char": "Character", "boolean": "Boolean"}
LITERALS = {
    "int": ["0", "1", "-1", "2", "7", "31", "-13", "255", "65536", "Integer.MAX_VALUE", "Integer.MIN_VALUE", "0x5bd1e995", "1_000_003"],
    "long": ["0L", "1L", "-1L", "5L", "-77L", "(1L << 40)", "Long.MAX_VALUE", "Long.MIN_VALUE", "0x9E3779B97F4A7C15L", "4294967296L"],
    "double": ["0.0", "-0.0", "1.5", "-2.25", "0.1", "1e10", "1e300", "1e-7", "Double.NaN", "Double.POSITIVE_INFINITY", "3.0", "123456.789"],
    "float": ["0f", "1.5f", "-0.1f", "3.4e38f", "1e-10f", "16777217f", "2f"],
    "byte": ["(byte) 1", "(byte) -128", "(byte) 127", "(byte) 200"], "short": ["(short) 3", "(short) -32768", "(short) 40000"],
    "char": ["'a'", "'Z'", "'\\uffff'", "'0'", "'\\n'", "' '"], "boolean": ["true", "false"],
    "String": ['"a"', '""', '"Hello"', '"x,y,,z"', '"42"', '"-7"', '"\\u00e9\\u20ac"', '"null"', "null"],
}


class _Program:
    def __init__(self, rng, name):
        self.r, self.name, self.fresh, self.methods, self.depth = rng, name, 0, [], 0
        self.assigned = set()   # variables a lambda may not capture

    def new(self, prefix="v"):
        self.fresh += 1
        return f"{prefix}{self.fresh}"

    def pick(self, scope, kind):
        found = [name for name, t in scope.items() if t == kind]
        return self.r.choice(found) if found else None

    def numeric(self):
        return self.r.choice(NUMERIC + ("int", "int", "long", "double"))

    # -- expressions: always of exactly the static type asked for ------------------------------
    def expr(self, t, scope, d=3, lam=False):
        r = self.r
        if lam:
            scope = {k: v for k, v in scope.items() if k not in self.assigned}
        name = self.pick(scope, t)
        if d <= 0 or r.random() < 0.15:
            return name if name and r.random() < 0.75 else (r.choice(LITERALS[t]) if t in LITERALS else self.make(t, scope, 0, lam))
        if t == "boolean":
            return self.boolean(scope, d, lam)
        if t == "String":
            return self.string(scope, d, lam)
        if t not in RANK:
            return name if name and r.random() < 0.6 else self.make(t, scope, d, lam)
        k = r.randrange(17)
        e = lambda x=t: self.expr(x, scope, d - 1, lam)  # noqa: E731
        if k < 5:
            low = [x for x in NUMERIC if RANK[x] <= RANK[t]] or [t]
            if RANK[t] < 2:
                return f"({t}) ({e(self.numeric())} {r.choice('+-*')} {e(self.numeric())})"
            a, b = (t, r.choice(low)) if r.random() < 0.5 else (r.choice(low), t)
            return f"({e(a)} {r.choice(['+', '-', '*', '+', '-', '*', '/', '%'])} {e(b)})"
        if k == 5 and t in ("int", "long"):
            return f"({e()} {r.choice(['&', '|', '^'])} {e()})"
        if k == 6 and t in ("int", "long"):
            return f"({e()} {r.choice(['<<', '>>', '>>>'])} {e(r.choice(['int', 'long', 'byte']))})"
        if k == 7 and RANK[t] >= 2:
            return f"({r.choice(['-', '~'] if t in ('int', 'long') else ['-'])} {e()})"
        if k == 8:
            return f"({t}) {self.expr(self.numeric(), scope, d - 1, lam)}" if r.random() < 0.7 else f"({self.boolean(scope, d - 1, lam)} ? {e()} : {e()})"
        if k == 9 and name and not lam and name not in self.frozen:
            self.assigned.add(name)
            return r.choice([f"{name}++", f"++{name}", f"{name}--", f"({name} = {e()})", f"({name} {r.choice(['+=', '-=', '*='])} {e(self.numeric())})"])
        if k == 10 and t in ("int", "long", "double", "float"):
            f = r.choice(["Math.max", "Math.min"])
            return f"{f}({e()}, {e()})" if r.random() < 0.6 else f"Math.abs({e()})"
        if k == 11 and t == "int":
            return r.choice([lambda: f"{self.str1(scope, d, lam)}.length()", lambda: f"{self.str1(scope, d, lam)}.hashCode()", lambda: f"{self.str1(scope, d, lam)}.indexOf({e('char')})", lambda: f"{self.str1(scope, d, lam)}.compareTo({self.str1(scope, d, lam)})", lambda: f"Integer.bitCount({e()})", lambda: f"Integer.parseInt({self.str1(scope, d, lam)})", lambda: f"Double.hashCode({e('double')})", lambda: f"Long.compare({e('long')}, {e('long')})"])()
        if k == 11 and t == "char":
            return f"{self.str1(scope, d, lam)}.charAt({e('int')} & 3)"
        if k == 12:
            box = self.pick(scope, BOX[t]) or f"{BOX[t]}.valueOf({e()})"
            return f"{box}.{t}Value()" if r.random() < 0.5 else f"({t}) ({BOX[t]}) {box}"
        if k == 13:
            a = self.pick(scope, "int[]")
            if a and t == "int":
                return r.choice([f"{a}[{e('int')} & 3]", f"{a}[{e('int')} % 5]", f"{a}.length", f"{a}[1]++" if a not in self.frozen else f"{a}[2]"])
        if k == 14 and self.methods:
            fit = [m for m in self.methods if m[1] == t]
            if fit:
                m = r.choice(fit)
                return f"{m[0]}({', '.join(e(p) for p in m[2])})"
        if k == 15 and t in ("int", "long"):
            o = self.pick(scope, "Base") or self.make("Base", scope, d - 1, lam)
            return f"{o}.{'weigh' if t == 'int' else 'total'}({e('int')})"
        if k == 16 and t == "int":
            li = self.pick(scope, "List<Integer>") or self.make("List<Integer>", scope, d - 1, lam)
            return r.choice([f"{li}.size()", f"((int) {li}.get({e('int')} & 1))", f"{li}.hashCode()", f"{li}.stream().mapToInt(z -> z * 3).sum()", f"apply(z -> z + 1, {e()})"])
        return name or r.choice(LITERALS[t])

    def str1(self, scope, d, lam):
        return self.pick(scope, "String") or self.r.choice(LITERALS["String"][:-1])

    def boolean(self, scope, d, lam):
        r, k = self.r, self.r.randrange(9)
        e = lambda x: self.expr(x, scope, d - 1, lam)  # noqa: E731
        if k < 4:
            return f"({e(self.numeric())} {r.choice(['<', '<=', '>', '>=', '==', '!='])} {e(self.numeric())})"
        if k == 4:
            return f"({e('boolean')} {r.choice(['&&', '||', '&', '|', '^', '=='])} {e('boolean')})"
        if k == 5:
            return f"!{e('boolean')}"
        if k == 6:
            return f"{self.str1(scope, d, lam)}.{r.choice(['equals', 'startsWith', 'contains', 'endsWith'])}({self.str1(scope, d, lam)})"
        if k == 7:
            return f"((Object) {self.pick(scope, 'Base') or self.make('Base', scope, 1, lam)} instanceof {r.choice(['Left', 'Right', 'Leaf', 'Sized'])})"
        return f"Objects.equals({e(r.choice(['int', 'String', 'long', 'double']))}, {e(r.choice(['int', 'String', 'char', 'double']))})"

    def string(self, scope, d, lam):
        r, k = self.r, self.r.randrange(9)
        e = lambda x: self.expr(x, scope, d - 1, lam)  # noqa: E731
        if k < 4:
            other = e(r.choice([*NUMERIC, "boolean", "String", "Integer", "Base", "List<Integer>"]))
            return f'((String) {e("String")} + {other})' if r.random() < 0.6 else f'({other} + "" + {e("String")})'
        s = self.str1(scope, d, lam)
        return r.choice([lambda: f"{s}.substring({e('int')} & 1)", lambda: f"{s}.toUpperCase()", lambda: f"{s}.replace('a', {e('char')})", lambda: f"String.valueOf({e(self.numeric())})", lambda: f"Integer.toHexString({e('int')})", lambda: f"Long.toString({e('long')}, 7)",
                         lambda: f"{s}.trim().concat({self.str1(scope, d, lam)})", lambda: f'String.format("%d|%5.2f|%s|%x", {e("int")}, {e("double")}, {e("String")}, {e("long")})', lambda: f'String.join("-", {s}.split(","))', lambda: f"new StringBuilder({s}).reverse().append({e(self.numeric())}).toString()"])()

    def make(self, t, scope, d, lam):
        r = self.r
        e = lambda x: self.expr(x, scope, max(0, d - 1), lam)  # noqa: E731
        if t == "int[]":
            return r.choice([lambda: f"new int[] {{{e('int')}, {e('int')}, {e('int')}, {e('int')}}}", lambda: "new int[5]", lambda: f"new int[{e('int')} & 7]"])()
        if t == "List<Integer>":
            return r.choice([lambda: f"new ArrayList<>(List.of({e('int')}, {e('int')}))", lambda: f"new LinkedList<>(Arrays.asList({e('int')}, {e('int')}, {e('int')}))"])()
        if t == "Map<String, Long>":
            return f"new TreeMap<>(Map.of(\"k\", {e('long')}))"
        if t == "Base":
            return r.choice([lambda: f"new Left({e('int')})", lambda: f"new Right({e('int')}, {e('long')})", lambda: f"new Leaf({e('int')}, {self.str1(scope, d, lam)})"])()
        prim = {v: k for k, v in BOX.items()}[t]
        return f"{t}.valueOf({e(prim)})" if r.random() < 0.9 else f"({t}) null"

    # -- statements ----------------------------------------------------------------------------
    def block(self, scope, n, d, pad, loop):
        out, scope = [], dict(scope)
        for _ in range(n):
            out += self.stmt(scope, d, pad, loop)
        return out

    def stmt(self, scope, d, pad, loop):
        r, k = self.r, self.r.randrange(22)
        log = lambda e: [f'{pad}log.append({e}).append(\';\');']  # noqa: E731
        if k < 6 or not scope:
            t = r.choice([*NUMERIC, "int", "long", "String", "boolean", "int[]", "List<Integer>", "Base", "Integer", "Long", "Character", "Double", "Map<String, Long>"])
            value, name = self.expr(t, scope), self.new()
            scope[name] = t
            return [f"{pad}{t} {name} = {value};"]
        if k < 9:
            t = r.choice([*NUMERIC, "String", "boolean", "Base", "Integer", "List<Integer>"])
            return log(("(String) " if t == "String" else "") + self.expr(t, scope))
        if k < 11:
            name = r.choice(list(scope))
            t = scope[name]
            if name in self.frozen:
                return log(name if t != "int[]" else f"Arrays.toString({name})")
            self.assigned.add(name)
            if t in RANK and r.random() < 0.6:
                ops = ["+=", "-=", "*=", "/=", "%="] + (["&=", "|=", "^=", "<<=", ">>=", ">>>="] if RANK[t] < 4 else [])
                op = r.choice(ops)
                return [f"{pad}{name} {op} {self.expr(r.choice(['int', 'long', 'byte', 'char']) if op[0] in '&|^<>' else self.numeric(), scope)};"]
            return [f"{pad}{name} = {self.expr(t, scope)};"]
        if d <= 0:
            return log(self.expr("int", scope))
        if k < 13:
            out = [f"{pad}if ({self.boolean(scope, 2, False)}) {{", *self.block(scope, r.randint(1, 3), d - 1, pad + "    ", loop)]
            return out + ([f"{pad}}} else {{", *self.block(scope, r.randint(1, 2), d - 1, pad + "    ", loop)] if r.random() < 0.5 else []) + [pad + "}"]
        if k < 15:
            i = self.new("i")
            inner = {**scope, i: "int"}
            self.frozen.add(i)
            self.assigned.add(i)
            body = self.block(inner, r.randint(1, 3), d - 1, pad + "    ", True)
            if r.random() < 0.3:
                body.append(f"{pad}    if ({self.boolean(inner, 1, False)}) {r.choice(['break', 'continue'])};")
            return [f"{pad}for (int {i} = 0; {i} < {r.randint(1, 5)}; {i}++) {{", *body, pad + "}"]
        if k == 15:
            v = self.new("e")
            self.frozen.add(v)
            source, t = r.choice([("int[]", "int"), ("List<Integer>", "Integer")])
            return [f"{pad}for ({t} {v} : {self.pick(scope, source) or self.make(source, scope, 1, False)}) {{", *self.stmt({**scope, v: t}, 0, pad + "    ", True), pad + "}"]
        if k == 16:
            x = self.new("x")
            out = [f"{pad}try {{", *self.block(scope, r.randint(1, 3), d - 1, pad + "    ", loop)]
            if r.random() < 0.4:
                out.append(f"{pad}    if ({self.boolean(scope, 1, False)}) throw new {r.choice(['IllegalStateException', 'Custom', 'UnsupportedOperationException'])}({self.str1(scope, 1, False)});")
            out += [f"{pad}}} catch ({r.choice(['ArithmeticException | IndexOutOfBoundsException', 'RuntimeException', 'Custom'])} {x}) {{", f"{pad}    log.append({x}.getClass().getSimpleName());"]
            return out + ([f"{pad}}} finally {{", *self.block(scope, 1, 0, pad + "    ", False)] if r.random() < 0.5 else []) + [pad + "}"]
        if k == 17:
            v = self.expr("int", scope, 2)
            cases = r.sample(range(-1, 6), 3)
            if r.random() < 0.5:
                return [f"{pad}switch ({v} % 6) {{", *[line for c in cases for line in (f"{pad}    case {c}:", *self.stmt(dict(scope), 0, pad + "        ", False)[:0], f"{pad}        log.append({c + 10});", *([f"{pad}        break;"] if r.random() < 0.6 else []))], f"{pad}    default: log.append('d');", pad + "}"]
            n = self.new()
            scope[n] = "int"
            return [f"{pad}int {n} = switch ({v} & 3) {{ case 0 -> {self.expr('int', scope | {n: 'boolean'} if False else {k: t for k, t in scope.items() if k != n}, 1)}; case 1, 2 -> 5; default -> {{ log.append('y'); yield -1; }} }};"]
        if k == 18:
            fixed = {a: b for a, b in scope.items() if a not in self.assigned}
            f, body = self.new("f"), self.expr("int", {**fixed, "q": "int"}, 2, True)
            used = {a for a in fixed if a in body}
            self.frozen |= used | {"q"}   # captured variables stay effectively final
            return [f"{pad}IntUnaryOperator {f} = q -> {body};", f"{pad}log.append({f}.applyAsInt({self.expr('int', scope, 1)})).append(';');"]
        if k == 19:
            m = self.pick(scope, "Map<String, Long>")
            if m:
                return [f"{pad}{m}.merge({self.str1(scope, 1, False)}, {self.expr('long', scope, 1)}, Long::sum);", *log(m)]
            li = self.pick(scope, "List<Integer>")
            if li:
                return [pad + r.choice([f"{li}.add({self.expr('int', scope, 1)});", f"{li}.remove(0);", f"{li}.sort(Comparator.reverseOrder());", f"Collections.reverse({li});", f"{li}.set(0, {self.expr('int', scope, 1)});"]), *log(li)]
        if k == 20:
            a = self.pick(scope, "int[]")
            if a:
                return [f"{pad}{a}[{self.expr('int', scope, 1)} & 3] {r.choice(['=', '+=', '^='])} {self.expr('int', scope, 2)};", *log(f"Arrays.toString({a})")]
        return log(self.expr("Base", scope))

    def method(self, name, ret, params):
        self.frozen, self.assigned = set(), set()
        scope = {f"p{i}": t for i, t in enumerate(params)}
        body = self.block(scope, self.r.randint(2, 5), 2, "        ", False)
        text = [f"    static {ret} {name}({', '.join(f'{t} {n}' for n, t in scope.items())}) {{", *body, f"        return {self.expr(ret, scope)};", "    }"]
        self.methods.append((name, ret, params))
        return text

    def source(self):
        r = self.r
        out = [f"class {self.name} {{", "    static StringBuilder log = new StringBuilder();", "    static int apply(IntUnaryOperator f, int x) { return f.applyAsInt(x); }"]
        out.append("    static class Custom extends RuntimeException { Custom(String m) { super(m); } }")
        self.frozen, field = {"n", "p"}, {"n": "int", "p": "int"}
        pure = lambda t, s: self.expr(t, s, 2)  # noqa: E731
        saved, self.methods = self.methods, []
        self.depth = 1
        simple = lambda t, s: _pure(self, t, s)  # noqa: E731
        out += ["    interface Sized { int size(); default int twice() { return size() * 2; } }",
                f"    static abstract class Base {{ int n; static int made; Base(int n) {{ this.n = n; made++; setup(); }} void setup() {{ }} abstract int weigh(int p); long total(int p) {{ return {simple('long', field)} + weigh(p); }} public String toString() {{ return getClass().getSimpleName() + n; }} }}",
                f"    static class Left extends Base implements Sized {{ int extra = 3; Left(int n) {{ super(n); }} void setup() {{ extra += n; }} int weigh(int p) {{ return {simple('int', field)} + extra; }} public int size() {{ return n & 15; }} public boolean equals(Object o) {{ return o instanceof Left l && l.n == n; }} public int hashCode() {{ return n; }} }}",
                f"    static class Right extends Base {{ final long w; Right(int n, long w) {{ super(n); this.w = w; }} int weigh(int p) {{ return (int) (w ^ {simple('int', field)}); }} long total(int p) {{ return super.total(p) - w; }} }}",
                "    static final class Leaf extends Left { String s; Leaf(int n, String s) { super(n + 1); this.s = s; } int weigh(int p) { return super.weigh(p) + s.length(); } public String toString() { return s + super.toString() + twice(); } }"]
        self.methods, _ = saved, pure
        for i in range(r.randint(2, 4)):
            out += self.method(f"m{i}", r.choice(["int", "long", "double", "String", "int", "char", "boolean", "float", "short"]), [r.choice(["int", "long", "double", "String", "byte", "char"]) for _ in range(r.randint(0, 3))])
        self.frozen, self.assigned = set(), set()
        out += ["    static void body() {", *self.block({}, r.randint(6, 12), 3, "        ", False), "    }",
                "    static String run() {", "        try { body(); } catch (RuntimeException e) { log.append(\"!\").append(e.getClass().getName()); }", "        return log.toString();", "    }", "}"]
        return "\n".join(out)


def _pure(program, t, scope):
    """An expression for a class body: numbers and operators only."""
    r = program.r
    a = r.choice([k for k in scope])
    if t == "long":
        return f"(({a} * {r.choice(LITERALS['long'])}) {r.choice(['+', '-', '^'])} (long) ({r.choice(list(scope))} {r.choice(['/', '+'])} 3.5))"
    return f"(({a} {r.choice(['*', '+', '-', '^', '>>>', '<<'])} {r.choice(LITERALS['int'])}) {r.choice(['+', '-', '|'])} {r.choice(list(scope))})"


def program(seed: int, name: str = "P") -> str:
    """One Java class; the same seed always gives the same text."""
    return _Program(random.Random(f"umig-java-{seed}"), name).source()


def batch(seeds, package_prefix: str = "P") -> dict[str, str]:
    """Java files for many programs plus ``Batch``, whose main prints one line for each."""
    header = "import java.util.*;\nimport java.util.function.*;\n"
    names = [f"{package_prefix}{seed}" for seed in seeds]
    files = {f"{name}.java": header + program(seed, name) + "\n" for seed, name in zip(seeds, names)}
    calls = "\n".join(f'        System.out.println("{name} " + {name}.run().replace("\\n", "\\\\n").replace("\\r", "\\\\r"));' for name in names)
    files["Batch.java"] = "public class Batch {\n    public static void main(String[] args) {\n" + calls + "\n    }\n}\n"
    return files

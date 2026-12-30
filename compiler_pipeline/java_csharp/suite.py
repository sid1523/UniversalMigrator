"""Find JUnit 5 and JUnit 4 tests in Java sources and write a plain runner that works on the JVM and as C#."""
from __future__ import annotations

import re
import subprocess
import threading
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

JUNIT = Path(__file__).resolve().parent / "junit"
JUNIT4 = JUNIT.with_name("junit4")
_USES_JUNIT4 = re.compile(r"^\s*import\s+(?:static\s+)?(?:org\.junit\.(?!jupiter\b)|junit\.framework\.|org\.hamcrest\.)", re.M)
_NOISE = re.compile(r'"""(?:\\.|[^\\])*?"""|"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])+\'|/\*.*?\*/|//[^\n]*', re.S)
_CLASS = re.compile(r"((?:(?:public|abstract|final|static|protected|private)\s+)*)class\s+(\w+)\s*(<(?:[^<>{]|<[^<>{]*>)*>)?\s*(?:extends\s+([\w.]+))?[^{]*\{")
_METHOD = re.compile(r"((?:@\w+(?:\.\w+)*\s*(?:\([^()]*(?:\([^()]*\)[^()]*)*\))?\s*)+)((?:(?:public|protected|private|static|final|synchronized)\s+)*)(?:<[^>]*>\s*)?([\w.<>\[\]?, ]+?)\s+(\w+)\s*\(([^)]*)\)")
_MARKS = {"Test": "test", "ParameterizedTest": "test", "BeforeEach": "before", "AfterEach": "after", "BeforeAll": "first", "AfterAll": "last", "TestFactory": "dynamic",
          "Before": "before", "After": "after", "BeforeClass": "first", "AfterClass": "last"}
_OUTSIDE = {"RunWith": "@RunWith", "Rule": "@Rule", "ClassRule": "@ClassRule", "ExtendWith": "@ExtendWith", "RegisterExtension": "@RegisterExtension"}


@dataclass
class _Method:
    owner: _Class
    name: str
    kind: str
    parameters: list[str]
    disabled: bool
    source: str | None
    values: str | None
    expected: str | None = None
    defaults: dict[str, str] = field(default_factory=dict)


@dataclass
class _Class:
    package: str
    name: str
    base: str | None
    abstract: bool
    disabled: bool
    imports: list[str]
    generic: str = ""
    outer: _Class | None = None
    runs: bool = True
    needs: str | None = None   # what this runner does not have
    defaults: dict[str, str] = field(default_factory=dict)
    methods: list[_Method] = field(default_factory=list)

    @property
    def full(self):
        return f"{self.outer.full}.{self.name}" if self.outer else f"{self.package}.{self.name}" if self.package else self.name


def _blank(text: str) -> str:
    """The same text with comments and literals blanked, so that braces and annotations can be trusted."""
    return _NOISE.sub(lambda m: (m.group(0)[0] + " " * (len(m.group(0)) - 2) + m.group(0)[-1]) if m.group(0)[0] in "\"'" else " " * len(m.group(0)), text)


_DYNAMIC = """    static void dynamic(Object s) throws Throwable {
        Object[] all = s instanceof java.util.stream.Stream<?> t ? t.toArray() : s instanceof java.util.Collection<?> c ? c.toArray() : (Object[]) s;
        for (Object x : all) ((org.junit.jupiter.api.DynamicTest) x).getExecutable().execute();
    }"""


def _constants(tests) -> dict[str, str]:
    """String constants by name, for annotations that name one."""
    return {name: value for t in tests for name, value in re.findall(r'\bString\s+(\w+)\s*=\s*"([^"\\]*)"\s*;', Path(t).read_text(encoding="utf-8"))}


def _defaults(annotations: str) -> dict[str, str]:
    """The locale and time zone that JUnit Pioneer's annotations set, as Java expressions."""
    found = {}
    if m := re.search(r"@DefaultTimeZone\s*\(\s*(?:value\s*=\s*)?([^()]+)\)", annotations):
        found["zone"] = m.group(1).strip()
    if m := re.search(r"@DefaultLocale\s*\(([^()]*)\)", annotations):
        parts = dict(re.findall(r"(\w+)\s*=\s*([^,]+)", m.group(1)))
        if "language" in parts:
            found["locale"] = "new java.util.Locale(" + ", ".join(parts.get(k, '""').strip() for k in ("language", "country", "variant")) + ")"
        else:
            found["locale"] = f"java.util.Locale.forLanguageTag({parts.get('value', m.group(1)).strip()})"
    return found


def _flat(body: str) -> str:
    """The members of a class without what stands in their braces."""
    out, depth = [], 0
    for part in re.split(r"([{}])", body):
        depth += {"{": 1, "}": -1}.get(part, 0)
        if depth == 0:
            out.append(part if part != "}" else ";")
    return "".join(out)


def _classes(path: Path, constants=None) -> list[_Class]:
    text = path.read_text(encoding="utf-8")
    plain = _blank(text)
    package = re.search(r"^\s*package\s+([\w.]+)\s*;", plain, re.M)
    imports = re.findall(r"^\s*import\s+(?!static\b)[\w.*]+\s*;", plain, re.M)
    constants = {**(constants or {}), **_constants([path])}   # a name in the same file comes first
    found, spans = [], []
    for match in _CLASS.finditer(plain):
        depth = plain.count("{", 0, match.start()) - plain.count("}", 0, match.start())
        around = [(c, e) for c, e in spans if e > match.start()]
        if depth != len(around):
            continue   # a class inside a method
        end, level = match.end(), 1
        while level and end < len(plain):
            level += {"{": 1, "}": -1}.get(plain[end], 0)
            end += 1
        start = max(plain.rfind(x, 0, match.start()) for x in ";{}") + 1
        head, notes = plain[start:match.start()], text[start:match.start()]
        item = _Class(package.group(1) if package else "", match.group(2), match.group(4), "abstract" in match.group(1), bool(re.search(r"@(?:Disabled|Ignore)\b", head)), imports, match.group(3) or "",
                      around[-1][0] if around else None, not around or ("@Nested" in head and around[-1][0].runs), _defaults(notes) if "@Default" in head else {})
        # rules and runners do work around each test that a plain call would leave out
        level0 = _flat(plain[match.end():end - 1])
        item.needs = next((_OUTSIDE[x] for x in re.findall(r"@(?:\w+\.)*(\w+)", head + " " + level0) if x in _OUTSIDE), None)
        if item.needs == "@RunWith" and re.search(r"@RunWith\s*\(\s*JUnit4\s*\.", head):
            item.needs = None
        spans.append((item, end))
        for m in _METHOD.finditer(plain, match.end(), end):
            if plain.count("{", match.end(), m.start()) != plain.count("}", match.end(), m.start()):
                continue
            marks = re.findall(r"@(?:\w+\.)*(\w+)", m.group(1))
            kind = next((_MARKS[x] for x in marks if x in _MARKS), None)
            if kind is None or "private" in m.group(2).split():   # JUnit does not run private methods
                continue
            annotations = text[m.start(1):m.end(1)]
            source = re.search(r'@MethodSource\s*(?:\(\s*(?:value\s*=\s*)?(?:"([^"]*)"|(?:\w+\.)*(\w+))\s*\))?', annotations)
            named = source and (source.group(1) or constants.get(source.group(2), source.group(2)) or m.group(4))
            values = re.search(r"@ValueSource\s*\(\s*\w+\s*=\s*(\{.*?\}|[^)]*)\s*\)", annotations, re.S)
            expected = re.search(r"@Test\s*\([^)]*\bexpected\s*=\s*([\w.]+)\.class", annotations)
            parameters = [re.sub(r"\bfinal\s+|@\w+\s+", "", p).strip().rsplit(None, 1)[0].replace("...", "[]") for p in re.split(r",(?![^<]*>)", m.group(5)) if p.strip()]
            item.methods.append(_Method(item, m.group(4), kind, parameters, bool({"Disabled", "Ignore"} & set(marks)), named.removesuffix("()") if source else None, values.group(1) if values else None,
                                        expected.group(1) if expected else None, _defaults(annotations)))
        found.append(item)
    return found


_BOXES = {"int": "Integer", "long": "Long", "double": "Double", "float": "Float", "byte": "Byte", "short": "Short", "char": "Character", "boolean": "Boolean"}


def _qualified(name: str, owner: _Class) -> str:
    """The parameter type as another file of the same package would write it."""
    head = re.match(r"\w+", name).group(0)
    full = next((i.split()[1].rstrip(";") for i in owner.imports if i.rstrip("; ").endswith("." + head)), None)
    return full + name[len(head):] if full else name


def _spelled(code: str, owner: _Class) -> str:
    """Code from an annotation or a type, with each class named so that another file finds it."""
    return re.sub(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])+\'|(?<![\w.])[A-Z]\w*', lambda v: v.group(0) if v.group(0)[0] in "\"'" else _qualified(v.group(0), owner), code)


def _reachable_factories(tests, directory: Path) -> list[Path]:
    """The tests, with copies of those whose ``@MethodSource`` methods are private.

    JUnit calls such a method by reflection, the runner by name. A copy differs only in
    ``private`` being blanked on that static method, and both sides run the copy.
    """
    tests = [Path(t) for t in tests]
    constants = _constants(tests)
    names = {m.source.rpartition("#")[2] for t in tests for c in _classes(t, constants) for m in c.methods if m.source}
    if not names:
        return tests
    declared = re.compile(r"\bprivate(?=\s+(?:final\s+)?static\s+(?:final\s+)?(?:<[^>]*>\s*)?[\w.<>\[\]?, ]+?\s+(?:" + "|".join(map(re.escape, sorted(names))) + r")\s*\(\s*\))")
    result = []
    for number, path in enumerate(tests):
        text = path.read_text(encoding="utf-8")
        spans = [m.span() for m in declared.finditer(_blank(text))]
        if spans:
            for start, end in spans:
                text = text[:start] + " " * (end - start) + text[end:]
            path = directory / str(number) / path.name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        result.append(path)
    return result


def _without_suites(tests) -> list[Path]:
    """The test files, without those that only list other test classes for a JUnit 4 runner."""
    texts = {Path(t): _blank(Path(t).read_text(encoding="utf-8")) for t in tests}

    def lists(path):
        return re.search(r"^\s*import\s+org\.junit\.runners\.Suite\b", texts[path], re.M) and not any(c.methods for c in _classes(path))

    return [t for t in texts if not lists(t) or any(re.search(rf"\b{t.stem}\b", text) for other, text in texts.items() if other != t)]


def write_runner(tests, directory: Path) -> tuple[list[Path], int, dict[str, str]]:
    """Write ``UmigTests`` and one helper per package; return the files, the number of test methods and those that it cannot run."""
    known: dict[str, list[_Class]] = {}
    constants = _constants(tests)
    for path in tests:
        for item in _classes(Path(path), constants):
            known.setdefault(item.name, []).append(item)
    everything = [c for group in known.values() for c in group]

    def parent(item):
        options = known.get((item.base or "").rsplit(".", 1)[-1], [])
        return next((c for c in options if c.package == item.package), options[0] if options else None)

    calls: dict[str, list[str]] = {}
    order, count = [], 0
    left: dict[str, str] = {}
    wild: dict[str, set[str]] = {}
    for item in sorted(everything, key=lambda c: c.full):
        if not item.abstract and not item.runs and item.outer and item.outer.needs:   # its runner would have run them
            left.update({f"{item.full}#{m.name}": item.outer.needs for m in item.methods if m.kind == "test"})
        if item.abstract or not item.runs:
            continue

        def members_of(at):
            line, found = [], {}
            while at is not None:
                line.insert(0, at)
                at = parent(at)
            for level in line:
                for m in level.methods:
                    found[(m.name, len(m.parameters))] = m   # the most derived annotated version
            return found

        seen, members = set(), members_of(item)
        tests_here = [m for m in members.values() if m.kind in ("test", "dynamic")]
        if not tests_here:
            continue
        around, at, needs = [], item, None
        while at is not None:   # a rule of a base class counts too
            around.append(at)
            at = parent(at) or at.outer
        needs = next((c.needs for c in around if c.needs), None)
        if needs:
            left.update({f"{item.full}#{m.name}": needs for m in tests_here})
            continue

        def hook(m, target):
            name = f"h{len(calls.setdefault(m.owner.package, []))}"
            receiver = m.owner.full if m.kind in ("first", "last") else f"(({m.owner.full}) t)"
            calls[m.owner.package].append(f"    public static void {name}(Object t) throws Throwable {{ {receiver}.{m.name}(); }}")
            return f"{m.owner.package + '.' if m.owner.package else ''}UmigCalls.{name}({target})"

        # a @Nested class runs inside an instance of the class around it, whose hooks come first
        chain = [item]
        while chain[0].outer:
            chain.insert(0, chain[0].outer)
        create, before, after = "", [], []
        here = calls.setdefault(item.package, [])
        for depth, level in enumerate(chain):
            target = "t" if level is item else f"t{depth}"
            name = f"n{len(here)}"
            made = f"(({level.outer.full}) o).new {level.name}()" if level.outer else f"new {level.full}()"
            here.append(f"    public static Object {name}(Object o) throws Throwable {{ return {made}; }}")
            create += f"Object {target} = {item.package + '.' if item.package else ''}UmigCalls.{name}({f't{depth - 1}' if depth else 'null'}); "
            hooks = members_of(level).values()
            before += [hook(m, target) for m in hooks if m.kind == "before"]
            after[:0] = [hook(m, target) for m in hooks if m.kind == "after"]
        order += [f"        static_(() -> {{ Object t = null; {hook(m, 't')}; }});" for m in members.values() if m.kind == "first"]
        for m in sorted(tests_here, key=lambda x: x.name):
            if (m.name, len(m.parameters)) in seen:
                continue
            seen.add((m.name, len(m.parameters)))
            count += 1
            label = f"{item.full}#{m.name}"
            if m.disabled or any(c.disabled for c in chain):
                order.append(f'        skip("{label}");')
                continue
            bodies = calls.setdefault(m.owner.package, [])
            name = f"t{len(bodies)}"
            casts = ", ".join(f"({_BOXES.get(p, _spelled(p, m.owner))}) a[{i}]" for i, p in enumerate(m.parameters))
            act = f"(({m.owner.full}) t).{m.name}({casts})"
            if m.kind == "dynamic":
                act = f"dynamic({act})"
                if _DYNAMIC not in bodies:
                    bodies.append(_DYNAMIC)
            act += ";"
            if m.expected:
                wild.setdefault(m.owner.package, set()).update(i.split()[1].rstrip(";") for i in m.owner.imports if i.rstrip("; ").endswith(".*"))
                act = f"try {{ {act} }} catch ({_spelled(m.expected, m.owner)} e_) {{ return; }} throw new AssertionError(\"Expected exception: {m.expected}\");"
            bodies.append(f"    @SuppressWarnings(\"unchecked\") public static {_spelled(m.owner.generic, m.owner) + ' ' if m.owner.generic else ''}void {name}(Object t, Object[] a) throws Throwable {{ {act} }}")
            helper = f"{m.owner.package + '.' if m.owner.package else ''}UmigCalls"
            if m.source:
                owner, _, method = m.source.rpartition("#")
                source = f"s{len(bodies)}"
                bodies.append(f"    public static Object {source}() throws Throwable {{ return {owner or m.owner.full}.{method}(); }}")
                data = f"rows({helper}.{source}())"
            elif m.values is not None:
                values = m.values.strip()
                values = values[1:-1] if values.startswith("{") else values
                # a class or constant is named as the test's own file names it
                values = _spelled(values, m.owner)
                source = f"v{len(bodies)}"
                bodies.append(f"    public static java.util.List<?> {source}() {{ return java.util.Arrays.asList({values}); }}")
                data = f"values({helper}.{source}())"
            else:
                data = "ONCE"
            steps = "".join(f" {b};" for b in before)
            finish = "".join(f" {a};" for a in after)
            body = f"{create}{steps.lstrip()} {helper}.{name}(t, a);".replace("  ", " ")
            if finish:   # what the test itself throws comes first
                body = (f"{create}Throwable e_ = null; try {{ {steps.lstrip()} {helper}.{name}(t, a); }} catch (Throwable x) {{ e_ = x; }} "
                        f"try {{{finish} }} catch (Throwable x) {{ if (e_ == null) e_ = x; }} if (e_ != null) throw e_;").replace("  ", " ")
            defaults = {k: v for c in chain for k, v in c.defaults.items()} | m.defaults
            if defaults:
                zone, spot = defaults.get("zone", ""), f"d{len(bodies)}"
                sets = f"java.util.Locale.setDefault({defaults['locale']}); " if "locale" in defaults else ""
                if zone:
                    sets += f"java.util.TimeZone.setDefault(java.util.TimeZone.getTimeZone({_spelled(zone, m.owner)})); "
                bodies.append(f"    public static void {spot}() {{ {sets}}}")
                kept = ("java.util.Locale l_ = java.util.Locale.getDefault(); " if "locale" in defaults else "") + ("java.util.TimeZone z_ = java.util.TimeZone.getDefault(); " if zone else "")
                back = (" java.util.Locale.setDefault(l_);" if "locale" in defaults else "") + (" java.util.TimeZone.setDefault(z_);" if zone else "")
                body = f"{kept}try {{ {helper}.{spot}(); {body} }} finally {{{back} }}"
            order.append(f"        test(\"{label}\", () -> {data}, a -> {{ {body} }});")
        order += [f"        static_(() -> {{ Object t = null; {hook(m, 't')}; }});" for m in members.values() if m.kind == "last"]

    files = []
    for package, bodies in calls.items():
        path = directory.joinpath(*package.split("."), "UmigCalls.java")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text((f"package {package};\n" if package else "") + "".join(f"import {name};\n" for name in sorted(wild.get(package, ()))) + "/** Calls package-private tests. */\npublic class UmigCalls {\n" + "\n".join(bodies) + "\n}\n", encoding="utf-8")
        files.append(path)
    groups = [order[i:i + 100] for i in range(0, len(order), 100)]
    runner = directory / "UmigTests.java"
    runner.parent.mkdir(parents=True, exist_ok=True)
    runner.write_text("""import java.util.*;
import java.util.function.*;
/** Runs every test and prints one line for each. Optional arguments select tests by the text in their names; {@code --from=N} starts at the N-th of them. */
public class UmigTests {
    interface Body { void run(Object[] a) throws Throwable; }
    interface Step { void run() throws Throwable; }
    interface Data { List<Object[]> get() throws Throwable; }
    static final List<Object[]> ONCE = List.<Object[]>of(new Object[0]);
    static String[] only;
    static int passed, failed, skipped, from, index;
    static boolean chosen(String name) { return (only.length == 0 || Arrays.stream(only).anyMatch(name::contains)) && index++ >= from; }
    static void skip(String name) { if (chosen(name)) { skipped++; System.out.println("SKIP " + name); System.out.flush(); } }
    static List<Object[]> rows(Object s) {
        List<Object[]> r = new ArrayList<>();
        java.util.stream.Stream<?> all = s instanceof java.util.stream.Stream<?> t ? t : s instanceof Collection<?> c ? c.stream() : Arrays.stream((Object[]) s);
        all.forEach(x -> r.add(x instanceof org.junit.jupiter.params.provider.Arguments a ? a.get() : new Object[] {x}));
        return r;
    }
    static List<Object[]> values(List<?> v) { List<Object[]> r = new ArrayList<>(); for (Object x : v) r.add(new Object[] {x}); return r; }
    static void static_(Step s) { try { s.run(); } catch (Throwable t) { System.out.println("SETUP " + t.getClass().getName()); } }
    static void test(String name, Data data, Body body) {
        if (!chosen(name)) return;
        int n = 0, ran = 0;
        try {
            for (Object[] a : data.get()) { n++; try { body.run(a); ran++; } catch (org.opentest4j.TestAbortedException e) { } }
            if (ran == 0) { skipped++; System.out.println("SKIP " + name); } else { passed++; System.out.println("PASS " + name + (n == 1 ? "" : " x" + ran + " of " + n)); }
        }
        catch (Throwable e) { failed++; System.out.println("FAIL " + name + " case " + n + " " + e.getClass().getName()); System.err.println(name + ": " + e); }
        System.out.flush();
    }
    public static void main(String[] args) {
        only = args;
        if (args.length > 0 && args[0].startsWith("--from=")) { from = Integer.parseInt(args[0].substring(7)); only = Arrays.copyOfRange(args, 1, args.length); }
""" + "".join(f"        part{i}();\n" for i in range(len(groups))) + '        System.out.println("TOTAL " + passed + " passed, " + failed + " failed, " + skipped + " skipped");\n    }\n'
        + "".join(f"    static void part{i}() {{\n" + "\n".join(g) + "\n    }\n" for i, g in enumerate(groups)) + "}\n", encoding="utf-8")
    return [runner, *files], count, left


def _watched(command, directory, stall) -> tuple[int | None, str, str, float]:
    """Run a program that prints as it goes. One that prints nothing for ``stall`` seconds is stopped, and has no exit code.

    The last value is the longest time it printed nothing.
    """
    from repository_engine.trusted_tools import OutputLimitExceeded, stream

    from . import JavaCSharpError

    buffers = [bytearray(), bytearray()]
    last, longest = time.monotonic(), 0.0
    lock = threading.Lock()

    def consume(index, data):
        nonlocal last, longest
        with lock:
            now = time.monotonic()
            longest = max(longest, now - last)
            last = now
        buffers[index].extend(data)

    try:
        code = stream(command, cwd=directory, timeout=stall, idle=True,
                      max_output=64 * 1024 * 1024, consume=consume)
    except subprocess.TimeoutExpired:
        code = None
    except OutputLimitExceeded as error:
        raise JavaCSharpError("test program exceeded 64 MiB of output") from error
    output, errors = (buf.decode("utf-8", "replace") for buf in buffers)
    return code, output, errors, longest


def run_suite(sources, tests, destination, *, libraries=(), classpath=(), accept=(), keep=(), resources=None, directory=None, timeout=1200, stall=180, java_options=(), tfm="auto", native_bcl=False, native_bcl_types=None) -> dict:
    """Run JUnit tests on the JVM and, migrated together with the code they test, as C#.

    ``resources`` maps names to files for ``getResource``; tests run in ``directory``.
    ``java_options`` go to the JVM that runs the tests, such as the ``--add-opens`` of the library's own build.
    A test is ``same`` when both sides report the same result for the same number of cases.
    """
    from . import JavaCSharpError, _compile_java, build, migrate, run_command, toolchain

    home, _, _ = toolchain()
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    tests = _reachable_factories(_without_suites(tests), destination / "opened")
    runner, count, left = write_runner(tests, destination / "runner")
    if not count:
        raise JavaCSharpError("no JUnit tests found that can run", [f"{name}: {why}" for name, why in left.items()][:20])
    stand_ins = [JUNIT, *([JUNIT4] if any(_USES_JUNIT4.search(Path(t).read_text(encoding="utf-8")) for t in tests) else [])]
    extra = [*libraries, *tests, *(f for root in stand_ins for f in sorted(root.rglob("*.java"))), *runner]
    path = _compile_java(home, destination, [*sources, *extra], classpath, resources, timeout)
    migration = migrate(sources, destination / "csharp", main="UmigTests", libraries=extra, classpath=classpath, accept=accept, keep=keep, resources=resources, tfm=tfm, native_bcl=native_bcl, native_bcl_types=native_bcl_types, timeout=timeout)
    program = build(migration, tfm=migration.tfm, timeout=timeout)

    def results(command, limit, order=()) -> tuple[dict[str, str], float]:
        """One line per test, and the longest wait for one. With ``order``, a test that ends the program is recorded and the rest still run."""
        found, start, times, slowest = {}, 0, Counter(), 0.0
        while True:
            code, output, errors, silent = _watched([*command, f"--from={start}"], directory, limit)
            slowest = max(slowest, silent)
            lines = [x for x in output.replace("\r\n", "\n").splitlines() if x.startswith(("PASS ", "FAIL ", "SKIP "))]
            for line in lines:   # overloads of a test share its name
                name = line.split(" ")[1]
                times[name] += 1
                found[name if times[name] == 1 else f"{name}~{times[name]}"] = line
            start += len(lines)
            if code != 0 and not order:   # nothing can be said about the tests that did not run
                raise JavaCSharpError("the tests did not run to their end on the JVM", [f"no output for {limit:.0f} seconds" if code is None else f"exit {code}", errors[-3000:]])
            if code == 0 or start >= len(order):
                return found, slowest
            reason = f"no end after {limit:.0f} seconds" if code is None else f"exit {code}: {(errors.strip().splitlines() or ['no message'])[-1][:500]}"
            found[order[start]] = f"STOP {order[start]} {reason}"
            times[order[start].partition("~")[0]] += 1
            start += 1

    java, slowest = results([str(home / "bin" / "java"), *java_options, "-Xmx600m", "-XX:+UseSerialGC", "-Dfile.encoding=UTF-8", "-Duser.language=en", "-Duser.country=US", "-cp", path, "UmigTests"], timeout)
    csharp, _ = results(run_command(program.resolve()), max(stall, 4 * slowest), list(java))   # some tests take minutes on either side
    different = {name: {"java": line, "csharp": csharp.get(name, "did not run")} for name, line in java.items() if csharp.get(name) != line}
    if not java:
        raise JavaCSharpError("the tests did not run on the JVM")
    return {"tests": len(java), "same": len(java) - len(different), "passed_on_jvm": sum(line.startswith("PASS") for line in java.values()), "different": different, "not_run": left, "migration": migration.report}

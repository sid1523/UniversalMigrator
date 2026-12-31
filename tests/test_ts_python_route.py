"""Live differential tests for compiler-backed `umig ts-python` (Node.js vs Python 3)."""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from compiler_pipeline.routes.contract import TRAP_EXIT_CODE, RouteError
from compiler_pipeline.ts_python import migrate
from universal_migrator.schemas import validate_against_schema
from universal_migrator.uir.frontends.ecma import typescript_path


def _has_node_ts() -> bool:
    if not shutil.which("node"):
        return False
    try:
        typescript_path()
        return True
    except ValueError:
        return False


@unittest.skipUnless(_has_node_ts(), "Node.js + TypeScript required")
class TsPythonRouteTests(unittest.TestCase):
    def test_whole_programs_match(self):
        """Classes, generators, errors and what console.log writes for nested objects."""
        programs = sorted((Path(__file__).parent / "data" / "ts_python").glob("*.ts"))
        self.assertTrue(programs)
        for program in programs:
            with self.subTest(program=program.name):
                self._diff({program.name: program.read_text(encoding="utf-8")}, program.name)

    def _diff(self, files: dict[str, str], entry: str):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = []
            for rel, code in files.items():
                p = root / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(code, encoding="utf-8")
                paths.append(p)
            out = root / "out"
            rep = migrate(paths, out, entry=root / entry, compare=True, trusted=True)
            self.assertEqual(validate_against_schema(rep, "ts-python-v1"), [])
            self.assertEqual(rep["status"], "tested-only")
            self.assertFalse(rep["proof"])
            return rep

    def test_floats_math_and_negative_zero(self):
        self._diff(
            {
                "math_demo.ts": """
                const x: number = 3.14159;
                console.log(x.toFixed(2));
                console.log(Math.round(2.5));
                console.log(Math.round(-1.5));
                console.log(Math.round(-2.5));
                console.log(Math.floor(3.9), Math.ceil(3.1), Math.trunc(-3.9));
                console.log(0.5 + 0.25);
                console.log(1 / 0);
                console.log(Math.sqrt(-1));
                console.log(parseInt("42px", 10));
                console.log(parseFloat("3.5abc"));
                """,
            },
            entry="math_demo.ts",
        )

    def test_multi_file_modules_classes_enums_generics(self):
        self._diff(
            {
                "model.ts": """
                export enum Role {
                    Admin = 1,
                    User = 2,
                }
                export interface Named {
                    label(): string;
                }
                export class Person implements Named {
                    constructor(public name: string, public role: Role) {}
                    get upper(): string {
                        return this.name.toUpperCase();
                    }
                    label(): string {
                        return `${this.upper}#${this.role}`;
                    }
                }
                export function identity<T>(x: T): T {
                    return x;
                }
                """,
                "app.ts": """
                import { Person, Role, identity } from "./model";
                const p = identity(new Person("alice", Role.Admin));
                console.log(p.label());
                const maybe: { x?: number } | null = null;
                console.log(maybe?.x ?? 99);
                const { name, role } = p;
                console.log(name, role);
                const nums: number[] = [5, 1, 4, 2, 3];
                const out = nums.filter(n => n % 2 === 1).map(n => n * 10);
                console.log(out.join("-"));
                console.log(nums.reduce((a, b) => a + b, 0));
                console.log(JSON.stringify({ ok: true, count: out.length }));
                """,
            },
            entry="app.ts",
        )

    def test_async_await_promise_all(self):
        self._diff(
            {
                "async_demo.ts": """
                async function double(n: number): Promise<number> {
                    return n * 2;
                }
                async function run(): Promise<void> {
                    const vals = await Promise.all([double(3), double(5), double(7)]);
                    console.log(vals.join(","));
                    const one = await Promise.resolve(42);
                    console.log(one);
                }
                run().then(() => {});
                """,
            },
            entry="async_demo.ts",
        )

    def test_collections_switch_try_catch(self):
        self._diff(
            {
                "coll.mjs": """
                const m = new Map();
                m.set("a", 10);
                m.set("b", 20);
                console.log(m.size, m.get("a"), m.has("c"));
                const s = new Set([1, 2, 2, 3]);
                console.log(s.size, s.has(2));
                let acc = 0;
                const v = 2;
                switch (v) {
                    case 1: acc += 1;
                    case 2: acc += 10;
                    case 3: acc += 100; break;
                    default: acc += 1000;
                }
                console.log(acc);
                try {
                    throw new Error("boom");
                } catch (e) {
                    console.log("caught", e.message);
                } finally {
                    console.log("done");
                }
                const rx = /\\d+/g;
                console.log("a1b23c4".match(rx).join(":"));
                """,
            },
            entry="coll.mjs",
        )

    def test_unmapped_node_api_traps_with_exit_70(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "trap.ts"
            src.write_text("console.log(process.version);\n", encoding="utf-8")
            out = root / "out"
            rep = migrate([src], out)
            self.assertTrue(rep["traps"])
            proc = subprocess.run([sys.executable, str(out / "migrated.py")], capture_output=True, text=True)
            self.assertEqual(proc.returncode, TRAP_EXIT_CODE)
            self.assertIn("TRAP:", proc.stderr)

    def test_date_url_and_search_params(self):
        self._diff(
            {
                "date_url.ts": """
                const d = new Date(Date.UTC(2026, 11, 26, 14, 30, 5, 42));
                console.log(d.toISOString());
                console.log(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate(), d.getUTCMilliseconds());
                const u = new URL("https://example.com:8080/a/b?x=1&y=2#frag");
                console.log(u.protocol, u.hostname, u.port, u.pathname, u.hash);
                u.searchParams.set("x", "99");
                u.searchParams.append("z", "hi there");
                console.log(u.searchParams.get("x"), u.searchParams.has("y"));
                console.log(u.searchParams.toString());
                """,
            },
            entry="date_url.ts",
        )

    def test_buffer_text_codec_crypto_and_path(self):
        self._diff(
            {
                "node_std.mjs": """
                import crypto from "node:crypto";
                import path from "node:path";
                const enc = new TextEncoder();
                const dec = new TextDecoder();
                const raw = enc.encode("hello-umig");
                console.log(raw.length, dec.decode(raw));
                const buf = Buffer.from("hello-umig", "utf8");
                console.log(buf.toString("hex"));
                console.log(buf.toString("base64"));
                console.log(Buffer.byteLength("hello-umig", "utf8"));
                const h = crypto.createHash("sha256").update("universal-migrator").digest("hex");
                console.log(h);
                const mac = crypto.createHmac("sha256", "secret").update("msg").digest("base64");
                console.log(mac);
                console.log(path.posix.join("/a/b", "c/../d.ts"));
                console.log(path.posix.dirname("/a/b/c.ts"), path.posix.basename("/a/b/c.ts", ".ts"), path.posix.extname("/a/b/c.ts"));
                """,
            },
            entry="node_std.mjs",
        )

    def test_es2022_array_string_number_helpers(self):
        self._diff(
            {
                "es2022.ts": """
                const arr: number[] = [3, 1, 4, 1, 5];
                console.log(arr.at(-1), arr.at(-2));
                console.log(arr.findLast(x => x < 4));
                console.log(arr.findLastIndex(x => x === 1));
                console.log(arr.toSorted((a, b) => a - b).join(","));
                console.log(arr.toReversed().join(","));
                console.log(arr.reduceRight((a, b) => a + b, 0));
                console.log(String.fromCharCode(65, 66, 67));
                const n: number = 255;
                console.log(n.toString(16), (3.14159).toPrecision(3));
                """,
            },
            entry="es2022.ts",
        )

    def test_source_error_refused(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "bad.ts"
            src.write_text("const x: number = ;\n", encoding="utf-8")
            with self.assertRaises(RouteError) as ctx:
                migrate([src], root / "out")
            self.assertIn("source_error", str(ctx.exception))

    def test_validation_probe_cases_match_node(self):
        from compiler_pipeline.routes.conformance import load_probe_cases

        probes = {p.name: p for p in load_probe_cases("javascript")}
        for name in ("javascript_list.mjs", "javascript_round.mjs"):
            with self.subTest(probe=name):
                self.assertIn(name, probes)
                self._diff({name: probes[name].read_text(encoding="utf-8")}, entry=name)

    def test_multi_file_oop_codec_library_matches_node(self):
        fixture_dir = Path(__file__).resolve().parents[1] / "compiler_pipeline" / "ts_python" / "fixtures" / "codec_lib"
        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            rep = migrate(
                [fixture_dir],
                out,
                entry=fixture_dir / "driver.ts",
                compare=True,
                trusted=True,
            )
            self.assertEqual(validate_against_schema(rep, "ts-python-v1"), [])
            self.assertEqual(rep["status"], "tested-only")
            self.assertEqual(rep["traps"], {})
            self.assertEqual(rep["counts"].get("files"), 6)
            self.assertFalse(rep["proof"])

    def test_warm_node_worker_reuse_and_shutdown(self):
        from compiler_pipeline.routes.node_toolchain import (
            active_node_worker_pids,
            shutdown_node_workers,
        )

        shutdown_node_workers()
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "hi.ts"
            src.write_text('console.log("ok");\n', encoding="utf-8")
            migrate([src], root / "out1", use_daemon=True)
            pids1 = active_node_worker_pids()
            self.assertEqual(len(pids1), 1)
            migrate([src], root / "out2", use_daemon=True)
            pids2 = active_node_worker_pids()
            self.assertEqual(pids1, pids2)
        shutdown_node_workers()
        self.assertEqual(active_node_worker_pids(), [])

    def test_node_worker_timeout_eviction_and_crash_recovery(self):
        from compiler_pipeline.routes.node_toolchain import (
            NodeWorkerError,
            NodeWorkerTimeoutError,
            active_node_worker_pids,
            find_node,
            node_worker_request,
            shutdown_node_workers,
        )

        node = find_node()
        self.assertIsNotNone(node)
        shutdown_node_workers()
        script = (
            "const rl = require('readline').createInterface({input: process.stdin});"
            "rl.on('line', (l) => {"
            "  const req = JSON.parse(l);"
            "  if (req.op === 'sleep') { setTimeout(() => process.stdout.write(JSON.stringify({ok:true})+'\\n'), req.ms || 5000); return; }"
            "  if (req.op === 'crash') { process.exit(3); }"
            "  process.stdout.write(JSON.stringify({ok: true, pid: process.pid}) + '\\n');"
            "});"
        )
        cmd = [node, "-e", script]
        try:
            first = node_worker_request(cmd, {"op": "ping"}, timeout=5.0)
            self.assertTrue(first["ok"])
            pid1 = first["pid"]
            with self.assertRaises(NodeWorkerTimeoutError):
                node_worker_request(cmd, {"op": "sleep", "ms": 5000}, timeout=0.2)
            self.assertNotIn(pid1, active_node_worker_pids())
            recovered = node_worker_request(cmd, {"op": "ping"}, timeout=5.0)
            self.assertTrue(recovered["ok"])
            pid2 = recovered["pid"]
            self.assertNotEqual(pid1, pid2)
            with self.assertRaises(NodeWorkerError):
                node_worker_request(cmd, {"op": "crash"}, timeout=5.0)
            self.assertNotIn(pid2, active_node_worker_pids())
            recovered2 = node_worker_request(cmd, {"op": "ping"}, timeout=5.0)
            self.assertTrue(recovered2["ok"])
            self.assertNotEqual(pid2, recovered2["pid"])
        finally:
            shutdown_node_workers()
        self.assertEqual(active_node_worker_pids(), [])

    def test_property_and_index_update_expressions_match_node(self):
        code = """
class Counter {
  next: number = 1;
  vals: number[] = [10, 20];
  take(): number {
    return this.next++;
  }
  bumpPre(): number {
    return ++this.next;
  }
  bumpAt(i: number): number {
    return this.vals[i]++;
  }
  assignAt(i: number, v: number): number {
    return (this.vals[i] = v);
  }
}
const c = new Counter();
const a = c.take();
const b = c.bumpPre();
const d = c.bumpAt(0);
const e = c.assignAt(1, 99);
console.log(`${a},${b},${c.next},${d},${c.vals[0]},${e},${c.vals[1]}`);
"""
        self._diff({"updates.ts": code}, entry="updates.ts")

    def test_block_shadowing_bigint_object_is_fround_and_map_iterator(self):
        code = """
let x: number = 1;
{
  let x: number = 2;
  console.log(x);
}
console.log(x);
console.log((1n << 65n).toString(), (9007199254740993n - 1n).toString(), (-7n / 2n).toString());
const nz: number = -0.0;
console.log(Object.is(nz, -0), Object.is(nz, 0), -1 / 0, Math.fround(16777216) + Math.fround(1));
const m = new Map<string, number>();
m.set("a", 10);
m.set("b", 20);
console.log(m.keys().next().value, m.values().next().value);
"""
        self._diff({"edge_fixes.ts": code}, entry="edge_fixes.ts")

    def test_isnan_precedence_regex_dollar_backref_and_hoisted_arrows(self):
        code = """
const cleanNum = (s: string) => s.replace(/(?:\\.0*|(\\.[^0]+)0+)$/, "$1");
const fmt = function (v: any) {
  if (typeof v === "number" && !isNaN(v) && isFinite(v)) {
    return cleanNum(v.toFixed(2));
  }
  return "bad";
};
const pick = hoisted(3);
function hoisted(n: number): number {
  const fn = (k: number) => {
    let acc = 0;
    for (let i = 0; i < k; i++) acc += i;
    return acc;
  };
  return fn(n);
}
console.log(fmt(1.5), fmt(1.2), fmt(NaN), fmt(Infinity), "a-b".replace(/([a-z])-([a-z])/g, "$$:$&:$2-$1"), pick);
"""
        self._diff({"phase3_js.ts": code}, entry="phase3_js.ts")

    def test_jumps_out_of_nested_loops_switches_and_blocks(self):
        code = """
let n = 0;
for (let i = 0; i < 3; i++) { let k = 0; while (true) { k++; if (k > 2) break; } n += k; if (n > 50) { console.log("LOOPING"); break; } }
console.log("t1", n); n = 0;
for (let i = 0; i < 3; i++) { for (const v of [1, 2, 3]) { if (v === 2) break; n += v; } if (n > 50) break; }
console.log("t2", n); n = 0;
for (let i = 0; i < 4; i++) { switch (i) { case 1: continue; default: n += 1; } n += 5; if (n > 500) break; }
console.log("t3", n); n = 0;
let i4 = 0; do { i4++; if (i4 % 2 === 0) continue; n += i4; if (n > 500) break; } while (i4 < 6);
console.log("t4", i4, n); n = 0;
let i5 = 0; try { for (i5 = 0; i5 < 5; i5++) { if (i5 === 2) throw new Error("x"); if (i5 === 1) continue; } } catch (e) { console.log("t5", i5); }
for (let i = 0; i < 4; i++) { try { if (i === 1) continue; n += 1; } finally { n += 10; } }
console.log("t6", n); n = 0;
for (let i = 0; i < 4; i++) { switch (i) { case 1: n += 10; break; case 2: n += 100; break; default: n += 1; } }
console.log("t7", n);
const cnt = { k: 0 }; function f8(): number { for (; ; cnt.k++) { if (cnt.k === 2) return 7; } }
console.log("t8", f8(), cnt.k);
n = 0;
outer: for (let i = 0; i < 4; i++) { for (let j = 0; j < 4; j++) { if (j === 2) continue outer; if (i === 3) break outer; n += 10 * i + j; } }
console.log("u1", n); n = 0;
b: { if (n === 0) break b; n = 99; }
console.log("u2", n);
o2: for (const [a, c] of [[1, 2], [3, 4], [5, 6]]) { let w = 0; while (w < 3) { w++; if (a === 3) continue o2; if (a === 5) break o2; n += c; } }
console.log("u3", n);
"""
        self._diff({"jumps.ts": code}, entry="jumps.ts")

    def test_functions_made_in_loops_keep_the_values_of_their_iteration(self):
        code = """
const fs: any[] = [];
for (let i = 0; i < 3; i++) { fs.push(() => i); }
for (const v of [7, 8]) { fs.push(() => v); }
for (let i = 0; i < 2; i++) { const j = i * 10; fs.push(() => { const q = j + 1; return q; }); }
let w = 0; while (w < 2) { const k = w; w++; fs.push(function () { return k; }); }
console.log(fs.map((f) => f()).join(","));
function mk() { const r: any[] = []; for (let i = 0; i < 2; i++) { r.push((x: number) => x + i); } return r.map((f) => f(10)); }
console.log(mk().join(","));
let z = 0; const setz = () => (z = 5); setz(); console.log(z);
function outer() { let y = 1; const s = () => { y = y + 1; }; s(); s(); const t = () => (y = y * 10); t(); return y; }
console.log(outer());
for (let i = 0; i < 2; i++) { function nm() { return i; } fs.push(nm); }
console.log(fs[fs.length - 2](), fs[fs.length - 1]());
for (const k in { a: 1, b: 2 }) fs.push(() => k); console.log(fs[fs.length - 2]());
var vf: any[] = []; for (var q = 0; q < 2; q++) vf.push(() => q); console.log(vf.map((f) => f()).join(","));
"""
        self._diff({"clos.ts": code}, entry="clos.ts")

    def test_function_made_in_a_loop_over_a_changing_variable_is_refused(self):
        code = """
const fs: any[] = [];
for (let i = 0; i < 2; i++) { let c = 0; fs.push(() => { c++; return c; }); }
"""
        with TemporaryDirectory(prefix="umig-ts-refuse-") as tmp:
            src = Path(tmp) / "app.ts"
            src.write_text(code, encoding="utf-8")
            with self.assertRaisesRegex(RouteError, "function made in a loop: it keeps 'c'"):
                migrate([src], Path(tmp) / "out", entry=src)

    def test_functions_that_assign_outer_variables_and_object_methods(self):
        code = """
let count = 0;
function inc() { count++; return count; }
inc(); inc(); console.log(count);
function counter() { let n = 0; return { up() { n += 1; return n; }, get: () => n }; }
const c = counter(); c.up(); c.up(); console.log(c.get());
class A { m() { count += 10; return count; } static s = 0; }
console.log(new A().m());
"""
        self._diff({"cnt.ts": code}, entry="cnt.ts")

    def test_large_numbers_assignments_and_rest_parameters(self):
        code = """
let a = 0, b = 1; for (let i = 0; i < 90; i++) { const t = a + b; a = b; b = t; } console.log(a, b);
console.log(9007199254740991 + 1 + 1, 9223372036854775807, 1099511627776, 1e21, 0.1 + 0.2);
let calls = 0; const arr = [1, 2, 3]; const idx = () => { calls++; return 1; };
arr[idx()] += 5; arr[idx()]++; console.log(arr.join(","), calls);
let e = 2; e **= 3; let f: any = 0; f ||= 7; let g: any = 1; g &&= 9; console.log(e, f, g);
let x = 1, y = 2; [x, y] = [y, x]; console.log(x, y); [arr[0], arr[1]] = [arr[1], arr[0]]; console.log(arr.join(","));
function outer() { return helper(3); function helper(n: number) { return n + base; } }
const base = 10; console.log(outer());
function shadow() { const v = 1; { const v = 2; const h = () => use(); function use() { return v; } console.log(h()); } return v; }
console.log(shadow());
let total = 0; for (let i = 0; i < 3; i++) { [1, 2].forEach((q) => { total += q * i; }); } console.log(total);
const ms: any = {}; for (const n of ["p", "q"]) { ms[n] = (s: string, ...rest: number[]) => n + s + rest.length; } console.log(ms.p("1", 2, 3), ms.q("2"));
for (let i = 0; i < 2; i++) { const sq = [1, 2].map((v) => v * i); console.log(sq.join("|")); }
const o = { add(p: number, q: number) { return p + q; } }; console.log(o.add(1, 2));
console.log(1e21,1.5e300,1e-7,1.5e-10,0.00001,0.000001234,-0.00002,123456789012345680000,1e-100);const h={items(){return 4;},get:(k:string)=>k+"!"};console.log(h.items(),h.get("a"));const mm=new Map([["a",1]]);console.log(mm.get("a"));const an:any=new Map([["b",2]]);console.log(an.get("b"));let big=2**53;big+=1;console.log(big, 5+3);
"""
        self._diff({"mix.ts": code}, entry="mix.ts")

    def test_text_outside_the_console_code_page_is_printed(self):
        with TemporaryDirectory(prefix="umig-ts-utf8-") as tmp:
            src = Path(tmp) / "app.ts"
            src.write_text('console.log("h\u00e9llo \U0001f600");', encoding="utf-8")
            migrate([src], Path(tmp) / "out", entry=src)
            env = {**os.environ, "PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0"}
            done = subprocess.run([sys.executable, str(Path(tmp) / "out" / "migrated.py")], capture_output=True, env=env, timeout=60)
            self.assertEqual((done.returncode, done.stdout.decode("utf-8").strip()), (0, "h\u00e9llo \U0001f600"), done.stderr)

    def test_imports_are_live_views_of_exports(self):
        self._diff(
            {
                "app.ts": """
import hi, { count, inc, early } from "./m";
import * as ns from "./m";
import { total, fromB, count as c2 } from "./b";
inc(); inc();
console.log(count, ns.count, early, hi(), total, c2, fromB(5));
[1].forEach(() => { inc(); console.log(count); });
""",
                "m.ts": """
export { early };
export let count = 0;
export function inc() { count++; }
const early = 5;
export default function hi() { return "hi"; }
""",
                "b.ts": """
import { fromC } from "./c";
export * from "./m";
export { count as total } from "./m";
export function fromB(n: number): number { return n <= 0 ? base : fromC(n - 1); }
export const base = 100;
""",
                "c.ts": """
import { fromB, base } from "./b";
export function fromC(n: number): number { return fromB(n - 1) + base; }
""",
            },
            entry="app.ts",
        )


if __name__ == "__main__":
    unittest.main()

"""Findings of the run over 400 open-source repositories (2026-12-30), each compared with the original program."""
from __future__ import annotations

from pathlib import Path

import pytest

from compiler_pipeline import csharp_java, py_target, rust_java, ts_python
from compiler_pipeline.routes import c_cpp
from compiler_pipeline.routes.contract import RouteError
from compiler_pipeline.routes.includes import project_include_dirs

PROGRAMS = {
    "this_is_decided_by_the_call.js": r"""
const o = { n: 1, f: function () { return this.n; }, g() { return this.n + 1; }, async h() { return this.n; } };
console.log(o.f(), o.g(), o['f']());
const o2 = { n: 9, f: o.f }; o2.g = o.g; const o3 = { ...o, n: 5 };
console.log(o2.f(), o2.g(), o3.f(), o.f === o2.f, o.f.call({ n: 7 }), o.f.apply({ n: 8 }, []), o.f.bind({ n: 6 })());
function P(x) { this.x = x; var self = this; this.sum = function (y) { return self.x + this.x + y; }; }
P.prototype.get = function () { return this.x; };
P.prototype.chain = function (k) { this.x += k; return this; };
const p = new P(4);
console.log(p.get(), p.chain(2).get(), p.sum(1), p instanceof P, Object.keys(p).join(), 'get' in p, p.hasOwnProperty('get'));
for (const k in p) console.log(k);
try { const g = p.nope; g(); } catch (e) { console.log('thrown'); }
o.h().then((v) => console.log('async', v));
""",
    "delete_comma_assignment_arguments_templates_object_functions.js": r"""
const o = { a: 1, b: { c: 2 }, class: 3 };
console.log(delete o.a, 'a' in o, delete o.zz, delete o.b.c, JSON.stringify(o), delete o['class'], Object.keys(o).length);
let u; console.log(delete u?.x);
let i, j, log = [];
for (i = 0, j = 5; i < j; i++, j--) log.push(i * j);
console.log(log.join(), (log.push(1), log.length));
let x = null, y = 0, z = 4; const q = { v: null, w: 3 };
console.log(x ??= 5, y ||= 6, z &&= 7, z += 1, q.v ??= 'n', q['w'] *= 2, q.w, x, y, z);
function va(a, b = 2) { return arguments.length + ':' + Array.prototype.slice.call(arguments, 1).join('-') + a + b; }
console.log(va(1), va(1, 5, 6), (function () { return arguments.length; })(1, 2, 3));
const tag = (s, ...v) => s.raw.join('|') + s.join('/') + v.join();
console.log(tag`a${1}b\n${2}`, String.raw`x\y${3}`, tag`plain`);
console.log(typeof window, typeof define === 'function', 0 in [5], 5 in [5], '1' in [5]);
console.log(Object.keys([7, 8]).join(), Object.entries({ b: 1, 2: 2, 1: 0 }).join(), Object.assign([1, 2], [9]).join());
for (const k in ['p', 'q']) console.log(k);
const fact = function f(n) { return n < 2 ? 1 : n * f(n - 1); };
console.log(fact(5), Object.prototype.toString.call([]), Object.prototype.hasOwnProperty.call(q, 'v'));
console.log([1] instanceof Array, new Map() instanceof Map);
""",
    "declarations_reserved_names_and_generators.ts": r"""
declare const VERSION: string; declare module "zz" { export const a: number; }
namespace T { export interface A { x: number } }
class C { from = 1; $p = 2; x: number; constructor() { this.x = 3; } delete(k: string) { return 'd' + k; } get(): T.A { return { x: this.x }; } }
const c = new C();
c.from = 5;
console.log(c.from, (c as any)['from'], c.$p, c.delete('k'), c.get().x);
const key = 'dyn'; const m = { [key](n: number) { return n * 2; }, *gen() { yield 1; yield 2; } };
console.log(m.dyn(4), [...m.gen()].join());
let n = 0; const next = () => (n++, n); console.log(next(), next());
""",
    "strict_mode_this.js": r"""
'use strict';
const o = { n: 1, f() { return this.n; } };
try { const g = o.f; g(); } catch (e) { console.log('thrown', e instanceof TypeError); }
""",
    "reserved_property_names.js": r"""
const o = {}; o.class = 1; o.from = 2; o.in = 3; o.x = 4;
console.log(o.class, o.from, o.in, o.x, Object.keys(o).join());
""",
    "await_of_a_plain_value_at_the_top.mjs": r"""
const v = await Promise.resolve(3); console.log(v);
""",
    "await_of_a_plain_value_in_functions.mjs": r"""
const f = async (xs) => Promise.all(xs.map(async (x) => { const y = await x; return y + 1; }));
const g = async (o) => ({ a: await o, b: [await o] });
console.log((await f([1, Promise.resolve(2)])).join(), (await g(5)).b[0]);
""",
}


@pytest.mark.parametrize("name", PROGRAMS)
def test_javascript_program_prints_the_same_in_python(tmp_path: Path, name: str):
    source = tmp_path / name
    source.write_text(PROGRAMS[name], encoding="utf-8")
    report = ts_python.migrate([source], tmp_path / "out", compare=True, trusted=True)
    assert report["status"] == "tested-only"
    assert report["traps"] == {}


def test_commonjs_module_this_and_arguments_length(tmp_path: Path):
    (tmp_path / "dep.js").write_text("exports.k = 2;\n", encoding="utf-8")
    (tmp_path / "main.js").write_text(
        "(function (root) { root.val = 5; })(this);\nconst m = require('./dep.js');\ndebugger;\n"
        "function d(a, b) { if (arguments.length < 2) { b = 7; } return a + b; }\n"
        "console.log(module.exports.val, m.k, d(1), d(1, 2));\n", encoding="utf-8")
    assert ts_python.migrate([tmp_path / "main.js"], tmp_path / "out", compare=True, trusted=True)["status"] == "tested-only"


def test_unknown_globals_and_packages_are_listed_as_traps(tmp_path: Path):
    source = tmp_path / "app.ts"
    source.write_text("import React from 'react';\nexport const f = () => React.version;\nexport const g = () => window.name;\n"
                      "export const h = typeof window;\n", encoding="utf-8")
    assert set(ts_python.migrate([source], tmp_path / "out")["traps"]) == {"import(react)", "window"}


@pytest.mark.parametrize("text", ["function f(a) { a = 2; return arguments[0]; }", "const f = (x) => x instanceof Object;"])
def test_javascript_without_a_faithful_translation_is_refused(tmp_path: Path, text: str):
    source = tmp_path / "x.js"
    source.write_text(text, encoding="utf-8")
    with pytest.raises(RouteError):
        ts_python.migrate([source], tmp_path / "out")


def _package(root: Path) -> list[Path]:
    files = {
        "pkg/__init__.py": "", "pkg/base.py": "RATE = 3\n", "pkg/sub/__init__.py": "",
        "pkg/sub/calc.py": "from ..base import RATE\n\ndef scale(x: int) -> int:\n    return x * RATE\n",
        "pkg/other.py": "def lonely(a: int, b: int) -> int:\n    return a - b\n",
    }
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")
    return [root / name for name in files]


@pytest.mark.parametrize("target,name", [("javascript", "migrated.mjs"), ("java", "Main.java")])
def test_every_file_of_a_python_library_is_in_the_output(tmp_path: Path, target: str, name: str):
    py_target.migrate(_package(tmp_path / "src"), tmp_path / "out", target=target, library=True, build=False)
    text = (tmp_path / "out" / name).read_text(encoding="utf-8")
    assert all(word in text for word in ("RATE", "scale", "lonely"))


def test_rust_files_that_no_module_reaches_are_not_dropped_silently(tmp_path: Path):
    for name in "ab":
        (tmp_path / f"{name}.rs").write_text(f"pub fn {name}(x: i32) -> i32 {{ x + 1 }}\n", encoding="utf-8")
    with pytest.raises(RouteError, match="b.rs"):
        rust_java.migrate([tmp_path / "a.rs", tmp_path / "b.rs"], tmp_path / "out", library=True, build=False)


def test_include_directories_come_from_the_project_and_are_never_guessed(tmp_path: Path):
    def write(name: str, text: str) -> Path:
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
        return tmp_path / name
    write("LICENSE", "")
    main = write("src/main.c", '#include <lib/api.h>\n#include "twice.h"\n#include "gone.h"\nint main(void) { return K; }\n')
    write("include/lib/api.h", '#include "deep.h"\n')
    write("internal/deep.h", "#define K 0\n")
    write("a/twice.h", "#define T 1\n")
    write("b/twice.h", "#define T 2\n")
    assert project_include_dirs([main]) == [tmp_path / "include", tmp_path / "internal"]


def test_the_parts_of_a_csharp_type_and_the_settings_of_its_project(tmp_path: Path):
    files = {
        "Shop.csproj": "<Project Sdk=\"Microsoft.NET.Sdk\"><PropertyGroup><ImplicitUsings>enable</ImplicitUsings>"
                       "<DefineConstants>$(DefineConstants);TOTALS</DefineConstants></PropertyGroup></Project>",
        "A.cs": """namespace Shop;
public interface INamed { string Name(); }
public abstract class Base { public int Id = 7; }
public partial class Cart : INamed {
#if TOTALS
    /// <summary>What is in it.</summary>
    private readonly List<int> items = new();
#endif
    partial void Added(int x);
    public void Add(int x) { items.Add(x); Added(x); }
    string INamed.Name() => "cart" + Id;
    partial class Inner { public int A() => 1; }
}
""",
        "B.cs": """using System.Text;
namespace Shop;
public sealed partial class Cart : Base {
    partial void Added(int x) { log.Append(x).Append(';'); }
    private readonly StringBuilder log = new();
    public int Total() => items.Sum() + new Inner().A() + new Inner().B();
    public string Log() => log.ToString();
    partial class Inner { public int B() => 2; }
}
public static class Program {
    public static void Main() {
        var c = new Cart(); c.Add(3); c.Add(4); INamed n = c;
        Console.WriteLine(c.Total() + " " + c.Log() + " " + n.Name());
    }
}
""",
    }
    for name, text in files.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    report = csharp_java.migrate([tmp_path / "A.cs", tmp_path / "B.cs"], tmp_path / "out", compare_runs=[()], trusted=True)
    assert report["comparison"]["cases"][0]["actual"]["stdout"] == "10 3;4; cart7\n"


def test_parts_whose_names_would_change_their_meaning_are_refused(tmp_path: Path):
    (tmp_path / "A.cs").write_text("using X; public partial class P { public static int A() => new T().V; static void Main() { } }\n"
                                   "namespace X { public class T { public int V = 1; } }\n", encoding="utf-8")
    (tmp_path / "B.cs").write_text("using Y; public partial class P { public static int B() => new T().V; }\n"
                                   "namespace Y { public class T { public int V = 2; } }\n", encoding="utf-8")
    with pytest.raises(RouteError, match="partial type P"):
        csharp_java.migrate([tmp_path / "A.cs", tmp_path / "B.cs"], tmp_path / "out", build=False)


def test_a_cpp_type_of_a_missing_library_is_not_dropped(tmp_path: Path):
    from compiler_pipeline.routes.migrate_cli import main
    source = tmp_path / "main.cpp"
    source.write_text("#include <zmq.hpp>\nint main() { zmq::context_t context; return 0; }\n", encoding="utf-8")
    assert main([str(source), "--from", "cpp", "--to", "python", "--fallback", "uir", "-o", str(tmp_path / "out")]) != 0
    assert not (tmp_path / "out").exists()


def test_c_to_cpp_finds_the_standard_headers_and_those_above_the_source(tmp_path: Path):
    (tmp_path / "LICENSE").write_text("", encoding="utf-8")
    (tmp_path / "src").mkdir()
    (tmp_path / "config.h").write_text("#define GREETING \"hi\"\n", encoding="utf-8")
    source = tmp_path / "src" / "main.c"
    source.write_text("#include <stdio.h>\n#include <stdlib.h>\n#include <string.h>\n#include \"../config.h\"\n"
                      "int main(void) { char *p = malloc(8); strcpy(p, GREETING); puts(p); free(p); return 0; }\n", encoding="utf-8")
    report = c_cpp.migrate([source], tmp_path / "out", include_dirs=project_include_dirs([source]), compare=True, trusted=True)
    assert report["comparison"]["matched"]


def test_a_killed_cache_build_is_swept_later(tmp_path):
    import os
    import time

    from compiler_pipeline.routes.javac_toolchain import publish_cache

    old, fresh = tmp_path / "data-0123456789ab.tmp", tmp_path / "data-ba9876543210.tmp"
    old.mkdir()
    fresh.mkdir()
    os.utime(old, (time.time() - 2 * 86400,) * 2)
    publish_cache(lambda work: (work / "x").write_text("1", encoding="utf-8"), tmp_path / "data")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["data", fresh.name]

"""Migrate a Java program or library to C#, and check it against the JVM."""
from __future__ import annotations

import argparse
import codecs
import json
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path

from . import JavaCSharpError, _compile_java, build, compare, csc, migrate, run_command, toolchain
from .generate import batch
from .suite import run_suite


def java_files(paths) -> list[Path]:
    """Every ``.java`` file under ``paths``, without module and package descriptors."""
    found = []
    for path in map(Path, paths):
        if not path.exists():
            raise JavaCSharpError(f"no such file or directory: {path}")
        found += [path] if path.is_file() else sorted(path.rglob("*.java"))
    return [p for p in dict.fromkeys(found) if p.name not in ("module-info.java", "package-info.java")]


def in_utf8(files, encoding, directory) -> list[Path]:
    """The same sources, with a UTF-8 copy in place of each one that has other than ASCII text."""
    try:
        name = codecs.lookup(encoding).name
    except LookupError:
        raise JavaCSharpError(f"unknown source encoding: {encoding}") from None
    if name == "utf-8":
        return list(files)
    result = []
    for number, path in enumerate(files):
        data = path.read_bytes()
        if not data.isascii():
            try:
                text = data.decode(name)
            except UnicodeDecodeError as error:
                raise JavaCSharpError(f"{path} is not {encoding}: {error}") from None
            path = Path(directory) / str(number) / path.name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text.encode("utf-8"))
        result.append(path)
    return result


def differential(seeds, directory, *, tfm="auto", timeout=300) -> dict:
    """Run seeded random programs on the JVM and as C#; list the seeds whose logs differ."""
    seeds, directory = list(seeds), Path(directory)
    home, _, _ = toolchain()
    source = directory / "random"
    shutil.rmtree(source, ignore_errors=True)
    source.mkdir(parents=True)
    texts = batch(seeds)
    for name, text in texts.items():
        (source / name).write_text(text, encoding="utf-8")
    files = [source / n for n in texts]
    path = _compile_java(home, directory, files, (), None, timeout, folder="random-classes")
    java = subprocess.run([str(home / "bin" / "java"), "-Dfile.encoding=UTF-8", "-cp", path, "Batch"], capture_output=True, timeout=timeout)
    migration = migrate(files, directory / "csharp", main="Batch", tfm=tfm, timeout=timeout)
    program = build(migration, tfm=migration.tfm, timeout=timeout)
    csharp = subprocess.run(run_command(program), capture_output=True, timeout=timeout)
    left, right = (r.stdout.decode("utf-8", "replace").replace("\r\n", "\n").splitlines() for r in (java, csharp))
    if java.returncode or len(left) != len(seeds):
        raise JavaCSharpError("the random programs did not finish on the JVM", [java.stderr.decode("utf-8", "replace")[-2000:]])
    right += [""] * (len(left) - len(right))
    different = [{"seed": s, "java": a, "csharp": b} for s, a, b in zip(seeds, left, right) if a != b]
    return {"programs": len(seeds), "matched": len(seeds) - len(different), "different": different}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="umig java-csharp", description=__doc__, epilog="Needs JDK 17 with lib/src.zip on PATH and a Roslyn csc (Visual Studio or build tools). See docs/JAVA_CSHARP.md.")
    parser.add_argument("sources", nargs="*", type=Path, help="Java files or source directories")
    parser.add_argument("--out", type=Path, required=True, help="directory for the C# project and its evidence")
    parser.add_argument("--main", help="class whose main method starts the program; omit for a library")
    parser.add_argument("--library", action="append", default=[], type=Path, help="Java sources the program depends on")
    parser.add_argument("--classpath", action="append", default=[], help="jar needed only to compile")
    parser.add_argument("--accept", action="append", default=[], metavar="CLASS#MEMBER", help="Java runtime member you agree to lose; reaching it stops the program")
    parser.add_argument("--keep", action="append", default=[], metavar="CLASS#MEMBER", help="Java runtime member to translate although only reflection reaches it, such as java.util.Date#<init>()")
    parser.add_argument("--encoding", default="UTF-8", help="text encoding of the Java files, as javac's -encoding (default UTF-8)")
    parser.add_argument("--no-build", action="store_true", help="write C# without compiling it")
    parser.add_argument("--tfm", choices=("auto", "net8.0", "net10.0", "net48"), default="auto", help="target framework moniker (default auto: highest installed .NET SDK, fallback net48 on Windows)")
    parser.add_argument("--idiomatic", action="store_true", help="apply checked ABI-preserving proved idiomatic C# rewrites to user code")
    parser.add_argument("--idiomatic-bounded", action="store_true", help="also apply bounded idiomatic C# rewrites (#20-#23) to user code")
    parser.add_argument("--native-bcl", action="store_true", help="use the types of .NET for the few JDK types where a program cannot tell the difference")
    parser.add_argument("--native-bcl-types", help="comma-separated subset of safe JDK types for --native-bcl")
    parser.add_argument("--compare", action="append", metavar="ARGS", help="run on the JVM and as C# with these space-separated arguments and compare every method call; repeatable")
    parser.add_argument("--stdin", type=Path, help="file given to every compared run as standard input")
    parser.add_argument("--resources", action="append", default=[], type=Path, metavar="DIR", help="directory whose non-Java files the program reads with getResource")
    parser.add_argument("--tests", action="append", default=[], type=Path, metavar="DIR", help="JUnit 5 or JUnit 4 tests: run them on the JVM and as C#, and compare every result")
    parser.add_argument("--test-dir", type=Path, help="directory that the tests run in, usually that of the project (default: the current one)")
    parser.add_argument("--java-option", action="append", default=[], metavar="OPTION", help="option for the JVM that runs the tests, written --java-option=--add-opens=java.base/java.util=ALL-UNNAMED")
    parser.add_argument("--random", metavar="FIRST:LAST", help="instead of migrating sources, check the engine on random programs with these seeds")
    parser.add_argument("--trusted", action="store_true", help="required with --compare and --tests, which run the Java program and its C# on this computer")
    options = parser.parse_args(argv)
    if (options.tests or options.compare is not None) and not options.trusted:
        sys.stderr.write("--compare and --tests run the program on this computer; add --trusted if you trust its sources\n")
        return 1
    try:
        if options.random:
            first, _, last = options.random.partition(":")
            result = differential(range(int(first), int(last)), options.out, tfm=options.tfm)
            print(f"{result['matched']} of {result['programs']} random programs behave the same")
            for item in result["different"][:20]:
                print(f"seed {item['seed']}\n  java   {item['java'][:300]}\n  c#     {item['csharp'][:300]}")
            return 1 if result["different"] else 0
        if not options.sources:
            parser.error("give at least one Java file or directory")
        copies = options.out / "utf8"
        shutil.rmtree(copies, ignore_errors=True)
        sources, libraries, tests = (in_utf8(java_files(paths), options.encoding, copies / name) for name, paths in (("sources", options.sources), ("libraries", options.library), ("tests", options.tests)))
        resources = {f.relative_to(d).as_posix(): f for d in options.resources for f in sorted(d.rglob("*")) if f.is_file() and f.suffix != ".java"}
        native_bcl_types = tuple(t.strip() for t in options.native_bcl_types.split(",") if t.strip()) if options.native_bcl_types else None
        shared = dict(main=options.main, libraries=libraries, classpath=options.classpath, accept=options.accept, keep=options.keep, resources=resources, tfm=options.tfm, native_bcl=options.native_bcl, native_bcl_types=native_bcl_types)
        if options.tests:
            result = run_suite(sources, tests, options.out, libraries=libraries, classpath=options.classpath, accept=options.accept, keep=options.keep, resources=resources, directory=options.test_dir, java_options=options.java_option, tfm=options.tfm, native_bcl=options.native_bcl, native_bcl_types=native_bcl_types)
            (options.out / "tests.json").write_text(json.dumps({k: v for k, v in result.items() if k != "migration"}, indent=1, sort_keys=True), encoding="utf-8")
            print(f"{result['same']} of {result['tests']} tests give the same result ({result['passed_on_jvm']} pass on the JVM)")
            if result["not_run"]:
                print(f"{len(result['not_run'])} tests were not run, because of " + ", ".join(sorted(set(result["not_run"].values()))) + "; tests.json names them")
            for name, item in list(result["different"].items())[:20]:
                print(f"{name}\n  java   {item['java'][:300]}\n  c#     {item['csharp'][:300]}")
            return 1 if result["different"] else 0
        if options.compare is not None:
            if not options.main:
                parser.error("--compare needs --main")
            data = options.stdin.read_bytes() if options.stdin else b""
            result = compare(sources, options.out, runs=[{"args": a.split(), "stdin": data} for a in options.compare], idiomatic=options.idiomatic, idiomatic_bounded=options.idiomatic_bounded, **shared)
            report = result.pop("migration")
            (options.out / "evidence.json").write_text(json.dumps(result, indent=1, sort_keys=True), encoding="utf-8")
            counts = Counter(f["status"] for f in result["functions"].values())
            print(f"{result['status']}: " + ", ".join(f"{n} {s}" for s, n in sorted(counts.items())) + f" functions; {sum(f['calls'] for f in result['functions'].values())} calls")
            for name in result["culprits"]:
                print("  first wrong in", name)
        else:
            migration = migrate(sources, options.out, idiomatic=options.idiomatic, idiomatic_bounded=options.idiomatic_bounded, **shared)
            report = migration.report
            if not options.no_build and csc():
                print("built", build(migration, library=not options.main, tfm=migration.tfm))
        print("migrated {user_types} types, {user_methods} methods; {runtime_types} Java runtime types translated".format(**report["counts"]))
        if report["traps"]:
            print(f"{len(report['traps'])} runtime members were not translated; reaching one stops the program (report.json lists them)")
        return 1 if options.compare is not None and result["status"] != "match" else 0
    except JavaCSharpError as error:
        print(error, file=sys.stderr)
        return 1

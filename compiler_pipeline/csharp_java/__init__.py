"""Compiler-backed C# -> Java 17 migration route using Roslyn SemanticModel.

Compiles and executes the Roslyn translator via cross-platform ``dotnet`` SDK
(``Roslyn/bincore/csc.dll`` on Linux, macOS, and Windows) or Visual Studio's
``csc.exe`` targeting .NET Framework 4.8 on Windows.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory

from compiler_pipeline.routes.conformance import compare_runs as compare_all
from compiler_pipeline.routes.contract import (
    RouteError,
    build_report,
    new_destination,
    publish_outputs,
    read_translation,
    source_files,
)
from compiler_pipeline.routes.javac_toolchain import (
    compile_helper_jar,
    find_jdk17,
    javac_binary,
    route_cache_root,
    run_java,
)
from compiler_pipeline.routes.json_worker import (
    JsonWorkerError,
    JsonWorkerPool,
    JsonWorkerTimeoutError,
    PersistentJsonWorker,
)
from compiler_pipeline.routes.roslyn_toolchain import (
    compile_roslyn_tool,
    dotnet_reference_dlls,
    find_dotnet_roslyn,
    write_runtimeconfig,
)
from universal_migrator.cache import INCREMENTAL_CACHE, hash_source_files

HERE = Path(__file__).resolve().parent
TRANSLATOR_CS = HERE / "CSharpJavaTranslator.cs"
RUNTIME_JAVA = HERE / "runtime" / "CsRuntime.java"
_NEW_TEXTS = 11   # the .NET that changed some messages and formats
SCHEMA = "csharp-java-v1"
FRONTEND = "Roslyn CSharpCompilation + SemanticModel"


class RoslynWorkerError(JsonWorkerError):
    """Raised when a persistent CLR/Roslyn translator worker crashes or violates RPC."""


class RoslynWorkerTimeoutError(RoslynWorkerError, JsonWorkerTimeoutError):
    """Raised when a persistent CLR/Roslyn translator worker exceeds its timeout."""


class PersistentRoslynWorker(PersistentJsonWorker):
    """Thread-safe newline-delimited JSON RPC worker backed by one warm CLR process."""

    label = "Roslyn"
    error_cls = RoslynWorkerError
    timeout_error_cls = RoslynWorkerTimeoutError

    def request(self, payload: dict[str, object], *, timeout: float = 180.0) -> dict[str, object]:
        return super().request(payload, timeout=timeout)


_ROSLYN_POOL = JsonWorkerPool(PersistentRoslynWorker, default_timeout=180.0)


def shutdown_roslyn_workers() -> None:
    """Terminate all persistent CLR/Roslyn translator workers."""
    _ROSLYN_POOL.shutdown()


def active_roslyn_worker_pids() -> list[int]:
    """Return PIDs of currently alive CLR/Roslyn translator workers."""
    return _ROSLYN_POOL.active_pids()


@lru_cache(maxsize=8)
def _roslyn_toolchain_cached(
    umig_csc: str | None,
    umig_dotnet: str | None,
    umig_cache: str | None,
    path_env: str | None,
    mtime_ns: int,
    size: int,
) -> tuple[tuple[str, ...], Path, tuple[str, ...], str]:
    del umig_csc, umig_dotnet, umig_cache, path_env, mtime_ns, size
    compile_prefix, roslyn_dir, run_prefix, tfm = compile_roslyn_tool(
        TRANSLATOR_CS,
        route_cache_root("csharp-java"),
        exe_name="CSharpJavaTranslator.exe",
        cache_tag="umig-csj-v4",
    )
    return tuple(compile_prefix), roslyn_dir, tuple(run_prefix), tfm


def _roslyn_toolchain() -> tuple[list[str], Path, list[str], str]:
    """Return ``(compile_prefix, roslyn_dir, run_prefix, tfm)``."""
    stats = [p.stat() for p in sorted(HERE.glob("*.cs"))]
    key = (
        os.environ.get("UMIG_CSC"),
        os.environ.get("UMIG_DOTNET"),
        os.environ.get("UMIG_CACHE"),
        os.environ.get("PATH"),
        max(st.st_mtime_ns for st in stats),
        sum(st.st_size for st in stats),
    )
    compile_prefix, roslyn_dir, run_prefix, tfm = _roslyn_toolchain_cached(*key)
    if not Path(run_prefix[-1]).is_file():
        _roslyn_toolchain_cached.cache_clear()
        compile_prefix, roslyn_dir, run_prefix, tfm = _roslyn_toolchain_cached(*key)
    return list(compile_prefix), roslyn_dir, list(run_prefix), tfm


@lru_cache(maxsize=8)
def _jdk17_cached(javac_path: str | None) -> tuple[Path, str]:
    del javac_path
    return find_jdk17()


def _cached_jdk17() -> tuple[Path, str]:
    return _jdk17_cached(shutil.which("javac"))


def _runtime_java(net: int) -> bytes:
    """Return the Java runtime, set to the .NET that the C# program runs on here."""
    text = RUNTIME_JAVA.read_bytes()
    return text.replace(b"int NET = 8;", b"int NET = 11;") if net >= _NEW_TEXTS else text


@lru_cache(maxsize=8)
def _runtime_jar_cached(jdk_home_str: str, umig_cache: str | None, mtime_ns: int, size: int, net: int) -> Path:
    del umig_cache, mtime_ns, size
    with TemporaryDirectory(prefix="umig-csj-rt-") as tmp:
        source = Path(tmp) / RUNTIME_JAVA.name
        source.write_bytes(_runtime_java(net))
        return compile_helper_jar(
            Path(jdk_home_str),
            [source],
            route_cache_root("csharp-java"),
            jar_name="cs-runtime.jar",
        )


def _cached_runtime_jar(jdk_home: Path, net: int) -> Path:
    st = RUNTIME_JAVA.stat()
    key = (str(jdk_home), os.environ.get("UMIG_CACHE"), st.st_mtime_ns, st.st_size, net)
    jar = _runtime_jar_cached(*key)
    if not jar.is_file():
        _runtime_jar_cached.cache_clear()
        jar = _runtime_jar_cached(*key)
    return jar


def _compile_java_outputs(
    jdk_home: Path,
    java_dir: Path,
    java_files: list[str],
    timeout: int,
    *,
    runtime_jar: Path | None = None,
) -> Path:
    classes = java_dir / "classes"
    classes.mkdir(parents=True, exist_ok=True)
    targets = [f for f in java_files if not (runtime_jar is not None and f == "umig/rt/CsRuntime.java")]
    if not targets:
        return classes
    cmd = [
        str(javac_binary(jdk_home)),
        "-encoding", "UTF-8",
        "-proc:none",
    ]
    if runtime_jar is not None:
        cmd.extend(["-cp", str(runtime_jar)])
    cmd.extend(["-d", str(classes), *[str(java_dir / f) for f in targets]])
    done = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
    if done.returncode:
        raise RouteError("javac compilation of generated Java failed", [(done.stderr or done.stdout)[-4000:]])
    return classes


# On Windows a redirected .NET console writes in the console's code page, which loses every character outside it.
_UTF8_CONSOLE = """[System.Runtime.CompilerServices.ModuleInitializer]
    internal static void Start() {
        // The generated Java writes numbers for the invariant culture, whatever the machine is set to.
        System.Globalization.CultureInfo.DefaultThreadCurrentCulture = System.Globalization.CultureInfo.InvariantCulture;
        System.Threading.Thread.CurrentThread.CurrentCulture = System.Globalization.CultureInfo.InvariantCulture;
        var utf8 = new System.Text.UTF8Encoding(false);
        System.Console.SetOut(new System.IO.StreamWriter(System.Console.OpenStandardOutput(), utf8) { AutoFlush = true });
        System.Console.SetError(new System.IO.StreamWriter(System.Console.OpenStandardError(), utf8) { AutoFlush = true });
    }"""


def _write_console_setup(folder: Path, tfm: str) -> Path:
    path = folder / "Utf8Console.cs"
    attribute = "namespace System.Runtime.CompilerServices { internal sealed class ModuleInitializerAttribute : System.Attribute { } }\n"
    path.write_text((attribute if tfm == "net48" else "") + f"internal static class UmigUtf8Console {{\n    {_UTF8_CONSOLE}\n}}\n", encoding="utf-8")
    return path


def _compile_csharp_baseline(compile_prefix: list[str], tfm: str, cs_files: list[Path], out_dir: Path, timeout: int, *, options: tuple[str, ...] = ()) -> list[str]:
    cs_files = [*cs_files, _write_console_setup(out_dir, tfm)]
    if tfm != "net48":
        dn = find_dotnet_roslyn(preferred_tfm=tfm)
        if dn is None:
            raise RouteError(f"no .NET SDK supporting {tfm} found for baseline compilation")
        dotnet_exe, roslyn_dir, resolved_tfm, ref_dir = dn
        dll = out_dir / "original.dll"
        refs = [f"-r:{r}" for r in dotnet_reference_dlls(ref_dir)]
        cmd = [dotnet_exe, str(roslyn_dir / "csc.dll"), "-nologo", "-langversion:latest", "-target:exe", *options, *refs, f"-out:{dll}", *map(str, cs_files)]
        done = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
        if done.returncode:
            raise RouteError("csc compilation of original C# failed", [(done.stderr or done.stdout)[-4000:]])
        write_runtimeconfig(dll.with_suffix(".runtimeconfig.json"), resolved_tfm)
        return [dotnet_exe, str(dll)]
    exe = out_dir / "original.exe"
    cmd = [*compile_prefix, "-nologo", "-langversion:latest", "-platform:x64", "-r:System.Numerics.dll", *options, f"-out:{exe}", *map(str, cs_files)]
    done = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
    if done.returncode:
        raise RouteError("csc compilation of original C# failed", [(done.stderr or done.stdout)[-4000:]])
    return [str(exe)]


_CRASH = re.compile(rb'^\s*Unhandled [Ee]xception[:.] (?P<name>[\w.+`]+)(?:: (?P<text>[^\r\n]*))?|^Exception in thread "main" (?P<jname>[\w.$]+)(?:: (?P<jtext>[^\r\n]*))?')


_IN_UTF8_CONSOLE = (
    "import ctypes,subprocess,sys; k=ctypes.windll.kernel32; k.SetConsoleOutputCP(65001); k.SetConsoleCP(65001); "
    "k.ExitProcess(subprocess.run(sys.argv[1:]).returncode & 0xFFFFFFFF)"
)


def _run_csharp(command: list[str], stdin: bytes, timeout: int) -> subprocess.CompletedProcess[bytes]:
    """Run a C# program so that it prints UTF-8, as the Java program does.

    .NET encodes redirected output in the code page of the console, in which most characters come out as others or
    as ``?``. The program gets a hidden console of its own, set to UTF-8.
    """
    if os.name == "nt":
        return subprocess.run([sys.executable, "-I", "-c", _IN_UTF8_CONSOLE, *command], input=stdin, capture_output=True,
                              timeout=timeout, check=False, creationflags=subprocess.CREATE_NO_WINDOW)
    return subprocess.run(command, input=stdin, capture_output=True, timeout=timeout, check=False)


def _plain_crash(run: subprocess.CompletedProcess[bytes]) -> subprocess.CompletedProcess[bytes]:
    """An uncaught exception as its name and message.

    The two platforms print different stack traces and end with different codes (1 for Java, 0xE0434352 or 134 for
    .NET), so a crash is the same crash when the exception and its message are. Everything printed before it still counts.
    """
    crash = _CRASH.search(run.stderr or b"") if run.returncode else None
    if crash is None:
        return run
    name = re.split(rb"[.$+]", crash["name"] or crash["jname"])[-1]
    text = re.sub(rb" \(Parameter '\w+'\)$", b"", crash["text"] or crash["jtext"] or b"")
    if crash["jname"] and re.match(rb"Cs[A-Z]", name):
        name = name[2:]
    return subprocess.CompletedProcess(run.args, 1, run.stdout, b"uncaught " + name + b": " + text)


def _compare_parallel(runs, run_orig, run_trans, *, label: str) -> dict[str, object]:
    specs = [
        (
            list(spec.get("args", ()) if isinstance(spec, dict) else spec),
            spec.get("stdin", b"") if isinstance(spec, dict) else b"",
        )
        for spec in runs
    ]
    if not specs:
        return compare_all(runs, run_orig, run_trans, label=label)
    with ThreadPoolExecutor(max_workers=min(4, 2 * len(specs))) as pool:
        pairs = [
            (pool.submit(run_orig, args, stdin), pool.submit(run_trans, args, stdin))
            for args, stdin in specs
        ]
        results = [(f_orig.result(), f_trans.result()) for f_orig, f_trans in pairs]
    it_orig = iter(r[0] for r in results)
    it_trans = iter(r[1] for r in results)
    return compare_all(
        runs,
        lambda _a, _s: next(it_orig),
        lambda _a, _s: next(it_trans),
        label=label,
    )


_SDK_USINGS = ("System", "System.Collections.Generic", "System.IO", "System.Linq", "System.Net.Http", "System.Threading", "System.Threading.Tasks")
_WEB_USINGS = ("System.Net.Http.Json", "Microsoft.AspNetCore.Builder", "Microsoft.AspNetCore.Hosting", "Microsoft.AspNetCore.Http",
               "Microsoft.AspNetCore.Routing", "Microsoft.Extensions.Configuration", "Microsoft.Extensions.DependencyInjection",
               "Microsoft.Extensions.Hosting", "Microsoft.Extensions.Logging")


def project_settings(files: list[Path]) -> tuple[list[str], list[str]]:
    """What the project files of ``files`` add to every source file: namespaces, and constants for ``#if``."""
    projects: set[Path] = set()
    for folder in {f.resolve().parent for f in files}:
        for directory in (folder, *folder.parents):
            found = sorted(directory.glob("*.csproj"))
            if found:
                projects.update(found)
            projects.update(p for p in (directory / "Directory.Build.props",) if found and p.is_file())
            if found:
                projects.update(p for up in directory.parents if (p := up / "Directory.Build.props").is_file())
                break
            if (directory / ".git").exists():
                break
    names: dict[str, None] = {}
    constants: dict[str, None] = {}
    for project in sorted(projects):
        text = project.read_text(encoding="utf-8-sig", errors="replace")
        if re.search(r"<ImplicitUsings>\s*(enable|true)\s*</ImplicitUsings>", text, re.IGNORECASE):
            names.update(dict.fromkeys((*_SDK_USINGS, *(_WEB_USINGS if "Microsoft.NET.Sdk.Web" in text else ()))))
        names.update(dict.fromkeys(re.findall(r'<Using\s+Include\s*=\s*"([\w.]+)"\s*/>', text)))
        for group in re.findall(r"<PropertyGroup>(.*?)</PropertyGroup>", text, re.DOTALL):   # one with a Condition is not for every build
            for value in re.findall(r"<DefineConstants>(.*?)</DefineConstants>", group, re.DOTALL):
                constants.update(dict.fromkeys(c for c in re.split(r"[;,\s]+", value) if re.fullmatch(r"[A-Za-z_]\w*", c)))
    return list(names), list(constants)


def migrate(
    sources,
    destination,
    *,
    main: str | None = None,
    build: bool = True,
    compare_runs=(),
    trusted: bool = False,
    timeout: int = 180,
    use_daemon: bool = True,
    tests: tuple[Path | str, ...] | list[Path | str] = (),
) -> dict[str, object]:
    """Translate C# sources to Java 17 using Roslyn's SemanticModel."""
    if isinstance(sources, (str, Path)):
        sources = [sources]
    if (compare_runs or tests) and not trusted:
        raise RouteError("running original C# and generated Java requires --trusted for trusted inputs")

    dest = new_destination(destination)

    src_files = source_files(sources, frozenset({".cs"}))
    if not src_files:
        raise RouteError("no C# source files found")

    extra_usings, constants = project_settings(src_files)
    cache_key: str | None = None
    if not compare_runs and not tests:
        tool_fp = hashlib.sha256(b"".join(p.read_bytes() for p in (*sorted(HERE.glob("*.cs")), RUNTIME_JAVA))).hexdigest()
        cache_key = INCREMENTAL_CACHE.key_for(
            "csharp-java",
            tool_fp,
            {"main": main, "build": bool(build), "usings": extra_usings, "constants": constants},
            hash_source_files(src_files),
        )
        hit = INCREMENTAL_CACHE.get_artifacts(cache_key)
        if hit is not None:
            cached_files, cached_report = hit
            publish_outputs(dest, cached_files, cached_report)
            return cached_report

    compile_prefix, roslyn_dir, run_prefix, tfm = _roslyn_toolchain()
    jdk_home, _ = _cached_jdk17() if (build or compare_runs) else (None, "")

    with TemporaryDirectory(prefix="umig-csj-") as tmp:
        work = Path(tmp)
        gen_dir = work / "gen"
        gen_dir.mkdir()
        baseline_path = (work / ("original.exe" if tfm == "net48" else "original.dll")) if compare_runs else None
        cfg = work / "args.txt"
        lines = [f"out {gen_dir}"]
        if main:
            lines.append(f"main {main}")
        if baseline_path is not None:
            lines.append(f"emit_baseline {baseline_path}")
            lines.append(f"baseline_source {_write_console_setup(work, tfm)}")
        for p in src_files:
            lines.append(f"source {p}")
        lines.extend(f"implicit_using {name}" for name in extra_usings)
        lines.extend(f"define {name}" for name in constants)
        cfg.write_text("\n".join(lines) + "\n", encoding="utf-8")

        if use_daemon:
            server_cmd = [*run_prefix, "--server", "--roslyn-dir", str(roslyn_dir)]
            resp = _ROSLYN_POOL.request(server_cmd, {"config": str(cfg)}, timeout=timeout)
            rc = int(resp.get("rc", 0 if resp.get("ok") else 1))
            err = str(resp.get("error") or "")
            proc = subprocess.CompletedProcess(server_cmd, rc, stdout="", stderr=err)
        else:
            env = os.environ.copy()
            env["UMIG_ROSLYN_DIR"] = str(roslyn_dir)
            proc = subprocess.run(
                [*run_prefix, str(cfg)],
                env=env,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
        raw, files = read_translation(gen_dir, proc, route="csharp-java", tool="CSharpJavaTranslator")

        rt_rel = "umig/rt/CsRuntime.java"
        net = int(str(raw.get("runtime_major", 0)))   # the .NET that ran the translator runs the C# program too
        outputs = {rt_rel: _runtime_java(net), **files}
        java_files = sorted(k for k in outputs if k.endswith(".java"))

        status = "generated"
        comparison = None
        if build or compare_runs:
            assert jdk_home is not None
            rt_jar = _cached_runtime_jar(jdk_home, net)
            if compare_runs:
                entry_class = raw.get("entry_class")
                if not entry_class:
                    raise RouteError("--compare requires a C# entry point (Main)")
                if raw.get("baseline_emitted") and baseline_path is not None and baseline_path.is_file():
                    if tfm != "net48":
                        write_runtimeconfig(baseline_path.with_suffix(".runtimeconfig.json"), tfm)
                        cs_cmd = [compile_prefix[0], str(baseline_path)]
                    else:
                        cs_cmd = [str(baseline_path)]
                    classes = _compile_java_outputs(jdk_home, gen_dir, java_files, timeout, runtime_jar=rt_jar)
                else:
                    with ThreadPoolExecutor(max_workers=2) as pool:
                        java_fut = pool.submit(_compile_java_outputs, jdk_home, gen_dir, java_files, timeout, runtime_jar=rt_jar)
                        cs_fut = pool.submit(_compile_csharp_baseline, compile_prefix, tfm, src_files, work, timeout)
                        classes = java_fut.result()
                        cs_cmd = cs_fut.result()
                status = "compiled"
                java_cp = f"{classes}{os.pathsep}{rt_jar}"
                comparison = _compare_parallel(
                    compare_runs,
                    lambda args, stdin: _plain_crash(_run_csharp([*cs_cmd, *args], stdin, timeout)),
                    lambda args, stdin: _plain_crash(run_java(jdk_home, java_cp, entry_class, args, stdin=stdin, timeout=timeout)),
                    label="C# and Java",
                )
                status = "tested-only"
            else:
                _compile_java_outputs(jdk_home, gen_dir, java_files, timeout, runtime_jar=rt_jar)
                status = "compiled"

        extra_meta: dict[str, object] = {"entry_class": raw.get("entry_class")}
        if tests:
            from .tests_gate import run_csharp_java_tests_gate

            test_files = source_files(tests, frozenset({".cs"}))
            if not test_files:
                raise RouteError("no C# test files found for --tests")
            for rel, data in outputs.items():
                target_path = gen_dir / rel
                target_path.parent.mkdir(parents=True, exist_ok=True)
                target_path.write_bytes(data)
            gate_res = run_csharp_java_tests_gate(src_files, test_files, gen_dir)
            extra_meta["tests_gate"] = gate_res
            for rel_test in gate_res.get("generated_tests", ()):
                tp = gen_dir / str(rel_test)
                if tp.is_file():
                    outputs[str(rel_test)] = tp.read_bytes()
            if gate_res.get("different"):
                raise RouteError(
                    "C# and Java test outcomes differ",
                    [f"different={gate_res['different']}"],
                )
            status = "tested-only"

        report = build_report(
            SCHEMA,
            status=status,
            source_language="csharp",
            target_language="java",
            frontend=FRONTEND,
            files=sorted(outputs.keys()),
            traps=raw.get("traps", {}),
            errors=raw.get("errors", []),
            counts=raw.get("counts", {}),
            comparison=comparison,
            extra=extra_meta,
        )
        publish_outputs(dest, outputs, report)
        if cache_key is not None:
            INCREMENTAL_CACHE.put_artifacts(cache_key, outputs, report)
        return report

"""CI determinism gate: run every registered route twice and verify byte-identical outputs.

Each runnable route in ``compiler_pipeline.routes.list_routes()`` is executed
twice as separate Python subprocesses with:
- different ``PYTHONHASHSEED`` values (``1`` vs ``424242``), and
- different output directory paths (``dir_a/out_alpha`` vs ``dir_b/out_beta_longer_path``).

Every generated file (excluding explicitly non-canonical sidecar ``timings.json``)
must have an identical relative file set and identical SHA-256 digest.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass, field
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from compiler_pipeline.routes import CompilerRoute, list_routes  # noqa: E402

HASH_SEEDS: tuple[str, str] = ("1", "424242")
OUT_SUBDIRS: tuple[str, str] = ("dir_a/out_alpha", "dir_b/out_beta_longer_path")
IGNORED_SIDECARS: frozenset[str] = frozenset({"timings.json"})

CANONICAL_SAMPLES: dict[str, tuple[str, str]] = {
    "c": (
        "sample.c",
        """#include <stdio.h>

int add(int a, int b) {
    return a + b;
}

int sum_to(int n) {
    int acc = 0;
    for (int i = 0; i < n; i++) {
        acc += i;
    }
    return acc;
}

int main(void) {
    printf("%d %d\\n", add(3, 4), sum_to(10));
    return 0;
}
""",
    ),
    "cpp": (
        "sample.cpp",
        """#include <cstdio>

int add(int a, int b) {
    return a + b;
}

int sum_to(int n) {
    int acc = 0;
    for (int i = 0; i < n; ++i) {
        acc += i;
    }
    return acc;
}

int main() {
    std::printf("%d %d\\n", add(3, 4), sum_to(10));
    return 0;
}
""",
    ),
    "java": (
        "Sample.java",
        """public class Sample {
    public static int add(int a, int b) {
        return a + b;
    }

    public static int sumTo(int n) {
        int acc = 0;
        for (int i = 0; i < n; i++) {
            acc += i;
        }
        return acc;
    }

    public static void main(String[] args) {
        System.out.println(add(3, 4) + " " + sumTo(10));
    }
}
""",
    ),
    "csharp": (
        "Sample.cs",
        """using System;

public class Sample {
    public static int Add(int a, int b) {
        return a + b;
    }

    public static int SumTo(int n) {
        int acc = 0;
        for (int i = 0; i < n; i++) {
            acc += i;
        }
        return acc;
    }

    public static void Main() {
        Console.WriteLine(Add(3, 4) + " " + SumTo(10));
    }
}
""",
    ),
    "python": (
        "sample.py",
        """def add(a: int, b: int) -> int:
    return a + b


def sum_to(n: int) -> int:
    acc: int = 0
    i: int = 0
    while i < n:
        acc += i
        i += 1
    return acc


def main() -> None:
    print(add(3, 4), sum_to(10))


if __name__ == "__main__":
    main()
""",
    ),
    "rust": (
        "sample.rs",
        """fn add(a: i32, b: i32) -> i32 {
    a + b
}

fn sum_to(n: i32) -> i32 {
    let mut acc: i32 = 0;
    let mut i: i32 = 0;
    while i < n {
        acc += i;
        i += 1;
    }
    acc
}

fn main() {
    println!("{} {}", add(3, 4), sum_to(10));
}
""",
    ),
    "typescript": (
        "sample.ts",
        """export function add(a: number, b: number): number {
    return a + b;
}

export function sumTo(n: number): number {
    let acc = 0;
    for (let i = 0; i < n; i++) {
        acc += i;
    }
    return acc;
}

console.log(add(3, 4), sumTo(10));
""",
    ),
    "javascript": (
        "sample.js",
        """export function add(a, b) {
    return a + b;
}

export function sumTo(n) {
    let acc = 0;
    for (let i = 0; i < n; i++) {
        acc += i;
    }
    return acc;
}

console.log(add(3, 4), sumTo(10));
""",
    ),
}

# Only messages that name a missing tool. Loose words such as "not found" or "cannot find" also
# appear in real compiler errors ("cannot find symbol"), which must fail the check.
_MISSING_TOOL_MARKERS: tuple[str, ...] = (
    "not on PATH",
    "not installed on PATH",
    "TypeScript compiler API not found",
    "no .NET",
    "no Roslyn",
    "with lib/src.zip is required",
)


@dataclass
class FileDiff:
    path: str
    kind: str  # "only_in_a" | "only_in_b" | "content_mismatch"
    sha_a: str | None = None
    sha_b: str | None = None
    first_diff_line: int | None = None
    line_a: str | None = None
    line_b: str | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "path": self.path,
            "kind": self.kind,
            "sha_a": self.sha_a,
            "sha_b": self.sha_b,
            "first_diff_line": self.first_diff_line,
            "line_a": self.line_a,
            "line_b": self.line_b,
        }


@dataclass
class RouteResult:
    route: str
    source: str
    target: str
    status: str  # "passed" | "skipped" | "drifted" | "error"
    files_checked: int = 0
    reason: str = ""
    diffs: list[FileDiff] = field(default_factory=list)

    def to_dict(self) -> dict[str, object]:
        return {
            "route": self.route,
            "source": self.source,
            "target": self.target,
            "status": self.status,
            "files_checked": self.files_checked,
            "reason": self.reason,
            "diffs": [d.to_dict() for d in self.diffs],
        }


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _hash_tree(
    root: Path,
    *,
    ignored: frozenset[str] = IGNORED_SIDECARS,
    include_report: bool = True,
) -> dict[str, str]:
    hashes: dict[str, str] = {}
    for entry in sorted(root.rglob("*")):
        if not entry.is_file():
            continue
        rel = entry.relative_to(root).as_posix()
        if rel in ignored:
            continue
        if not include_report and rel == "report.json":
            continue
        hashes[rel] = _sha256_file(entry)
    return hashes


def _first_diff(bytes_a: bytes, bytes_b: bytes) -> tuple[int, str, str]:
    try:
        lines_a = bytes_a.decode("utf-8").splitlines(keepends=True)
        lines_b = bytes_b.decode("utf-8").splitlines(keepends=True)
    except UnicodeDecodeError:
        for idx, (ba, bb) in enumerate(zip(bytes_a, bytes_b), 1):
            if ba != bb:
                return idx, f"<binary byte 0x{ba:02x}>", f"<binary byte 0x{bb:02x}>"
        return min(len(bytes_a), len(bytes_b)) + 1, f"<len {len(bytes_a)}>", f"<len {len(bytes_b)}>"
    for idx, (la, lb) in enumerate(zip(lines_a, lines_b), 1):
        if la != lb:
            return idx, la.rstrip("\r\n")[:160], lb.rstrip("\r\n")[:160]
    if len(lines_a) != len(lines_b):
        la = lines_a[len(lines_b)].rstrip("\r\n")[:160] if len(lines_a) > len(lines_b) else "<EOF>"
        lb = lines_b[len(lines_a)].rstrip("\r\n")[:160] if len(lines_b) > len(lines_a) else "<EOF>"
        return min(len(lines_a), len(lines_b)) + 1, la, lb
    return 0, "<identical>", "<identical>"


def compare_directories(
    dir_a: Path,
    dir_b: Path,
    *,
    ignored: frozenset[str] = IGNORED_SIDECARS,
    include_report: bool = True,
) -> tuple[int, list[FileDiff]]:
    """Compare relative file sets and SHA-256 digests between two output trees."""
    map_a = _hash_tree(dir_a, ignored=ignored, include_report=include_report)
    map_b = _hash_tree(dir_b, ignored=ignored, include_report=include_report)
    all_keys = sorted(map_a.keys() | map_b.keys())
    diffs: list[FileDiff] = []
    for rel in all_keys:
        sha_a = map_a.get(rel)
        sha_b = map_b.get(rel)
        if sha_a is None:
            diffs.append(FileDiff(path=rel, kind="only_in_b", sha_b=sha_b))
        elif sha_b is None:
            diffs.append(FileDiff(path=rel, kind="only_in_a", sha_a=sha_a))
        elif sha_a != sha_b:
            lineno, la, lb = _first_diff((dir_a / rel).read_bytes(), (dir_b / rel).read_bytes())
            diffs.append(
                FileDiff(
                    path=rel,
                    kind="content_mismatch",
                    sha_a=sha_a,
                    sha_b=sha_b,
                    first_diff_line=lineno,
                    line_a=la,
                    line_b=lb,
                )
            )
    return len(all_keys), diffs


def _missing_toolchain(route: CompilerRoute) -> str | None:
    """Return a skip reason if the route's required external toolchain is absent."""
    if route.name in ("java-csharp", "java-python"):
        javac = shutil.which("javac")
        if not javac:
            return "JDK 17 (javac) not on PATH"
        home = Path(javac).resolve().parent.parent
        proc = subprocess.run([str(home / "bin" / "java"), "-version"], capture_output=True, text=True, timeout=30)
        version = (proc.stderr or proc.stdout).splitlines()[0] if (proc.stderr or proc.stdout) else "unknown"
        if '"17' not in version:
            return f"JDK 17 required (found {version})"
        if route.name == "java-csharp" and not (home / "lib" / "src.zip").is_file():
            return f"{home} has no lib/src.zip"
    elif route.name == "c-python":
        if not shutil.which("gcc"):
            return "gcc not on PATH"
    elif route.name == "c-cpp":
        if not (shutil.which("clang") and shutil.which("clang++")):
            return "clang and clang++ are required on PATH"
    elif route.name in ("rust-c", "rust-cpp", "rust-java"):
        if not shutil.which("rustc"):
            return "rustc not on PATH"
    elif route.name in ("ts-python", "ts-python-js"):
        from compiler_pipeline.routes.node_toolchain import find_node_and_typescript
        try:
            find_node_and_typescript()
        except Exception as exc:
            return f"node/typescript unavailable: {exc}"
    elif route.name == "csharp-java":
        from compiler_pipeline.routes.roslyn_toolchain import find_csc
        if not find_csc():
            return "Roslyn compiler (csc.exe or dotnet csc.dll) not found"
    return None


def _run_route_in_process(route: CompilerRoute, src_path: Path, out_dir: Path) -> None:
    """Invoke a single registered route inside the current Python process."""
    import importlib

    mod = importlib.import_module(route.module)
    if route.name == "java-csharp":
        mod.migrate([src_path], out_dir, use_daemon=False)
    elif route.name == "c-rust":
        mod.migrate([src_path], out_dir, build=False, compare=False)
    elif route.name == "c-cpp":
        mod.migrate([src_path], out_dir, build=False, compare=False)
    elif route.name == "c-python":
        mod.migrate([src_path], out_dir, build=False, compare=False)
    elif route.name == "java-python":
        mod.migrate([src_path], out_dir, compare_runs=(), use_daemon=False)
    elif route.name in ("ts-python", "ts-python-js"):
        mod.migrate([src_path], out_dir, compare=False, use_daemon=False)
    elif route.name == "csharp-java":
        mod.migrate([src_path], out_dir, build=False, compare_runs=(), use_daemon=False)
    elif route.name == "cpp-csharp":
        mod.migrate([src_path], out_dir, build=False, compare=False)
    elif route.name in ("rust-c", "rust-cpp"):
        mod.migrate([src_path], out_dir, target=route.target, build=False, compare=False)
    elif route.name == "rust-java":
        mod.migrate([src_path], out_dir, build=False, compare=False)
    elif route.module == "compiler_pipeline.composed":
        mod.migrate([src_path], out_dir, source=route.source, target=route.target, build=False, compare=False)
    elif route.module in ("compiler_pipeline.py_target", "compiler_pipeline.dynamic"):
        mod.migrate([src_path], out_dir, target=route.target, build=False, compare=False)
    elif route.name == "python-java":
        mod.migrate([src_path], out_dir, build=False, compare=False)
    else:
        mod.migrate([src_path], out_dir, build=False, compare=False)


def _invoke_worker(route_name: str, src_path: Path, out_dir: Path, hash_seed: str, timeout: int) -> tuple[int, str]:
    env = dict(os.environ)
    env["PYTHONHASHSEED"] = hash_seed
    env["PYTHONUTF8"] = "1"
    env["UMIG_NO_CACHE"] = "1"   # the second run must translate too, not copy the first
    proc = subprocess.run(
        [
            sys.executable,
            str(Path(__file__).resolve()),
            "--_worker",
            route_name,
            str(src_path),
            str(out_dir),
        ],
        env=env,
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    diag = (proc.stderr or proc.stdout).strip()
    return proc.returncode, diag


def check_route_determinism(
    route: CompilerRoute,
    work_root: Path,
    *,
    timeout: int = 180,
    include_report: bool = True,
) -> RouteResult:
    """Run ``route`` twice with different hash seeds and output paths and compare outputs."""
    missing = _missing_toolchain(route)
    if missing is not None:
        return RouteResult(route=route.name, source=route.source, target=route.target, status="skipped", reason=missing)

    sample = CANONICAL_SAMPLES.get(route.source)
    if sample is None:
        return RouteResult(
            route=route.name,
            source=route.source,
            target=route.target,
            status="error",
            reason=f"no canonical sample registered for source language {route.source!r}",
        )

    route_dir = work_root / route.name
    src_dir = route_dir / "src"
    src_dir.mkdir(parents=True, exist_ok=True)
    src_file = src_dir / sample[0]
    src_file.write_text(sample[1], encoding="utf-8", newline="\n")

    out_a = route_dir / OUT_SUBDIRS[0]
    out_b = route_dir / OUT_SUBDIRS[1]
    out_a.parent.mkdir(parents=True, exist_ok=True)
    out_b.parent.mkdir(parents=True, exist_ok=True)

    for label, out_dir, seed in (("A", out_a, HASH_SEEDS[0]), ("B", out_b, HASH_SEEDS[1])):
        try:
            rc, diag = _invoke_worker(route.name, src_file, out_dir, seed, timeout)
        except subprocess.TimeoutExpired:
            return RouteResult(
                route=route.name,
                source=route.source,
                target=route.target,
                status="error",
                reason=f"run {label} (PYTHONHASHSEED={seed}) timed out after {timeout}s",
            )
        if rc != 0:
            low = diag.lower()
            if any(marker.lower() in low for marker in _MISSING_TOOL_MARKERS):
                return RouteResult(
                    route=route.name,
                    source=route.source,
                    target=route.target,
                    status="skipped",
                    reason=diag.splitlines()[-1][:200] if diag else "missing toolchain",
                )
            return RouteResult(
                route=route.name,
                source=route.source,
                target=route.target,
                status="error",
                reason=f"run {label} (PYTHONHASHSEED={seed}) exited {rc}: {diag[-500:]}",
            )

    files_checked, diffs = compare_directories(out_a, out_b, include_report=include_report)
    if files_checked == 0:
        return RouteResult(
            route=route.name,
            source=route.source,
            target=route.target,
            status="error",
            reason="route produced zero output files",
        )
    if diffs:
        return RouteResult(
            route=route.name,
            source=route.source,
            target=route.target,
            status="drifted",
            files_checked=files_checked,
            diffs=diffs,
        )
    return RouteResult(
        route=route.name,
        source=route.source,
        target=route.target,
        status="passed",
        files_checked=files_checked,
    )


def run_checks(
    route_names: list[str] | None = None,
    *,
    timeout: int = 180,
    keep_temp: bool = False,
    include_report: bool = True,
) -> tuple[list[RouteResult], Path | None]:
    all_routes = list_routes()
    by_name = {r.name: r for r in all_routes}
    if route_names:
        selected: list[CompilerRoute] = []
        for name in route_names:
            if name not in by_name:
                raise SystemExit(f"unknown route {name!r}; known: {', '.join(sorted(by_name))}")
            selected.append(by_name[name])
    else:
        selected = list(all_routes)

    tmp_dir = Path(tempfile.mkdtemp(prefix="umig-det-"))
    results: list[RouteResult] = []
    try:
        for route in selected:
            results.append(
                check_route_determinism(
                    route,
                    tmp_dir,
                    timeout=timeout,
                    include_report=include_report,
                )
            )
    finally:
        if not keep_temp:
            shutil.rmtree(tmp_dir, ignore_errors=True)
    return results, (tmp_dir if keep_temp else None)


def _worker_main(args: list[str]) -> int:
    route_name, src_str, out_str = args
    by_name = {r.name: r for r in list_routes()}
    route = by_name[route_name]
    try:
        _run_route_in_process(route, Path(src_str), Path(out_str))
    except Exception as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    args_list = list(sys.argv[1:] if argv is None else argv)
    if args_list and args_list[0] == "--_worker":
        return _worker_main(args_list[1:])

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--routes",
        default="all",
        help="Comma-separated route names to check, or 'all' (default: all).",
    )
    parser.add_argument(
        "--json-out",
        type=Path,
        default=None,
        help="Optional path to write structured JSON results.",
    )
    parser.add_argument(
        "--keep-temp",
        action="store_true",
        help="Keep temporary run directories for inspection.",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=180,
        help="Per-run timeout in seconds (default: 180).",
    )
    parser.add_argument(
        "--source-only",
        action="store_true",
        help="Compare only generated source files (skip report.json).",
    )
    parser.add_argument(
        "--fail-on-skip",
        action="store_true",
        help="Fail when a selected route is skipped (for CI jobs whose toolchain is known).",
    )
    args = parser.parse_args(args_list)

    selected = None if args.routes.strip().lower() == "all" else [r.strip() for r in args.routes.split(",") if r.strip()]
    results, kept_dir = run_checks(
        selected,
        timeout=args.timeout,
        keep_temp=args.keep_temp,
        include_report=not args.source_only,
    )

    passed = [r for r in results if r.status == "passed"]
    skipped = [r for r in results if r.status == "skipped"]
    drifted = [r for r in results if r.status == "drifted"]
    errored = [r for r in results if r.status == "error"]

    for r in results:
        tag = r.status.upper()
        if r.status == "passed":
            print(f"[{tag:7}] {r.route:14} ({r.source} -> {r.target}): {r.files_checked} file(s) byte-identical")
        elif r.status == "skipped":
            print(f"[{tag:7}] {r.route:14} ({r.source} -> {r.target}): {r.reason}")
        elif r.status == "drifted":
            print(f"[{tag:7}] {r.route:14} ({r.source} -> {r.target}): {len(r.diffs)} differing file(s)")
            for d in r.diffs[:10]:
                if d.kind == "content_mismatch":
                    print(f"          - {d.path}: line {d.first_diff_line}: A={d.line_a!r} vs B={d.line_b!r}")
                else:
                    print(f"          - {d.path}: {d.kind}")
        else:
            print(f"[{tag:7}] {r.route:14} ({r.source} -> {r.target}): {r.reason}")

    print(f"\nSummary: {len(passed)} passed, {len(skipped)} skipped, {len(drifted)} drifted, {len(errored)} error")
    if kept_dir is not None:
        print(f"Temp directory kept at: {kept_dir}")

    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema": "determinism-check-v1",
            "hash_seeds": list(HASH_SEEDS),
            "out_subdirs": list(OUT_SUBDIRS),
            "ignored_sidecars": sorted(IGNORED_SIDECARS),
            "summary": {
                "passed": len(passed),
                "skipped": len(skipped),
                "drifted": len(drifted),
                "error": len(errored),
            },
            "results": [r.to_dict() for r in results],
            "ok": not drifted and not errored and not (args.fail_on_skip and skipped),
        }
        args.json_out.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    return 1 if (drifted or errored or (args.fail_on_skip and skipped)) else 0


if __name__ == "__main__":
    raise SystemExit(main())

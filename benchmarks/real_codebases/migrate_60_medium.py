"""Migrate and validate all 60 pinned medium-difficulty repositories using UIR."""
from __future__ import annotations

import argparse
import ast
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import queue
import re
import shutil
import subprocess
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

from benchmark import materialize
from fetch import archive_path, sha256
from universal_migrator.uir.pipeline import (
    EXT_BY_LANG,
    SKIP_DIRS,
    _map_repo_output_paths,
    _repo_include_dirs,
    migrate_file_to_uir_result,
)
from universal_migrator.io import is_linked, write_new_file

MANIFESTS = (
    HERE / "c-medium.json",
    HERE / "python-medium.json",
    HERE / "four-medium.json",
)

TARGET_BY_SOURCE = {
    "c": "python",
    "python": "cpp",
    "java": "python",
    "rust": "python",
    "csharp": "python",
    "cpp": "python",
}

NON_PROD_DIRS = frozenset({
    "test", "tests", "testing", "unittest", "unittests",
    "benchmark", "benchmarks", "bench", "benches",
    "example", "examples", "sample", "samples",
    "doc", "docs", "fuzz", "fuzzing",
    "third_party", "vendor", "external", "deps",
    "cmake", "scripts", "tools", "testdata", "test_data",
    "fixtures", "perf", "demo", "demos",
})

_UIR_LEAK_RE = re.compile(r"\b(?:UIRType|Lit|Var|Binary|Unary|Intrinsic|FieldAccess|MethodCall|StaticCall)\(")
_DECL_HINT_RE = re.compile(r"\b(?:def|class|fn|struct|enum|impl|interface|namespace|public|private|protected|static|void|int|long|double|float|bool|char|const)\b")


def load_60_repos() -> list[dict]:
    rows: list[dict] = []
    for m in MANIFESTS:
        rows.extend(json.loads(m.read_text(encoding="utf-8")))
    if len(rows) != 60:
        raise ValueError(f"Expected 60 medium repos, got {len(rows)}")
    return rows


def repo_slug(repo: str) -> str:
    return repo.replace("/", "__")


def collect_production_files(repo_dir: Path, source_lang: str, entry: str) -> list[Path]:
    root = repo_dir.resolve()
    exts = EXT_BY_LANG[source_lang]
    files: list[Path] = []
    seen: set[Path] = set()

    entry_path = (root / entry).resolve()
    if entry_path.is_file() and entry_path.is_relative_to(root) and not is_linked(entry_path.lstat()):
        files.append(entry_path)
        seen.add(entry_path)

    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        folder = Path(dirpath)
        kept: list[str] = []
        for d in sorted(dirnames):
            dl = d.lower()
            if d in SKIP_DIRS or dl in NON_PROD_DIRS or dl.startswith("test_") or dl.endswith("_test"):
                continue
            dp = folder / d
            try:
                if not is_linked(dp.lstat()):
                    kept.append(d)
            except OSError:
                continue
        dirnames[:] = kept
        for name in sorted(filenames):
            nl = name.lower()
            if nl.startswith("test_") or nl.endswith(("_test.py", "_test.go", "_test.rs", "tests.cs", "test.cs", "test.java", "tests.java")):
                continue
            child = folder / name
            if child.suffix.lower() not in exts:
                continue
            try:
                if is_linked(child.lstat()) or not child.is_file():
                    continue
                res = child.resolve()
                if not res.is_relative_to(root) or res in seen:
                    continue
                seen.add(res)
                files.append(res)
            except OSError:
                continue

    return sorted(files)


def _count_code_lines(src_path: Path) -> tuple[int, bool]:
    try:
        text = src_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return 0, False
    lines = [ln.strip() for ln in text.splitlines()]
    non_empty = [
        ln for ln in lines
        if ln and not ln.startswith(("//", "#", "/*", "*", "--", "///", "//!"))
    ]
    has_decl_hint = any(_DECL_HINT_RE.search(ln) for ln in non_empty[:200])
    return len(non_empty), has_decl_hint


class SubprocessMigrationWorker:
    """Persistent subprocess worker with per-file OS-level timeout protection."""

    def __init__(self) -> None:
        self._proc: subprocess.Popen[str] | None = None
        self._q: queue.Queue[str | None] = queue.Queue()
        self._reader: threading.Thread | None = None

    def _start(self) -> None:
        self.close()
        self._q = queue.Queue()
        self._proc = subprocess.Popen(
            [sys.executable, str(Path(__file__).resolve()), "--_worker"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )

        def _read_loop(pipe, q: queue.Queue[str | None]) -> None:
            try:
                for line in pipe:
                    q.put(line)
            finally:
                q.put(None)

        self._reader = threading.Thread(target=_read_loop, args=(self._proc.stdout, self._q), daemon=True)
        self._reader.start()

    def migrate_one(self, payload: dict, timeout: float = 25.0) -> dict:
        if self._proc is None or self._proc.poll() is not None:
            self._start()
        assert self._proc is not None and self._proc.stdin is not None
        try:
            self._proc.stdin.write(json.dumps(payload) + "\n")
            self._proc.stdin.flush()
            line = self._q.get(timeout=timeout)
            if line is None:
                err = self._proc.stderr.read() if self._proc.stderr else ""
                self.close()
                return {"status": "failed", "error": f"WorkerExited: {err[:400]}"}
            return json.loads(line)
        except queue.Empty:
            self.close()
            return {
                "status": "failed", "error": f"TimeoutError: exceeded {timeout:.0f}s",
                "constants": 0, "enums": 0, "structs": 0, "functions": 0, "main_stmts": 0, "output_lines": 0,
            }
        except Exception as exc:
            self.close()
            return {
                "status": "failed", "error": f"WorkerCommError: {type(exc).__name__}: {exc}",
                "constants": 0, "enums": 0, "structs": 0, "functions": 0, "main_stmts": 0, "output_lines": 0,
            }

    def close(self) -> None:
        if self._proc is not None:
            try:
                self._proc.kill()
                self._proc.wait(timeout=3)
            except Exception:
                pass
            self._proc = None


def _worker_loop() -> int:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        req = json.loads(line)
        src_file = Path(req["src_file"])
        out_path = Path(req["out_path"])
        inc_dirs = [Path(p) for p in req["include_dirs"]]
        try:
            mod, code = migrate_file_to_uir_result(
                src_file,
                req["source_lang"],
                req["target_lang"],
                include_dirs=inc_dirs,
                include_main=True,
                optimize=True,
            )
            out_path.parent.mkdir(parents=True, exist_ok=True)
            if out_path.exists() or out_path.is_symlink():
                if is_linked(out_path.lstat()) or not out_path.is_file():
                    raise ValueError(f"refusing to overwrite non-regular or linked file: {out_path}")
                out_path.write_bytes(code.encode("utf-8"))
            else:
                write_new_file(out_path, code.encode("utf-8"))
            resp = {
                "status": "migrated",
                "error": None,
                "constants": len(mod.constants),
                "enums": len(mod.enums),
                "structs": len(mod.structs),
                "functions": len(mod.functions),
                "main_stmts": len(mod.main_body),
                "output_lines": code.count("\n") + 1,
            }
        except Exception as exc:
            resp = {
                "status": "failed",
                "error": f"{type(exc).__name__}: {exc}",
                "constants": 0,
                "enums": 0,
                "structs": 0,
                "functions": 0,
                "main_stmts": 0,
                "output_lines": 0,
            }
        sys.stdout.write(json.dumps(resp) + "\n")
        sys.stdout.flush()
    return 0


def validate_output_file(out_path: Path, target_lang: str) -> tuple[str, str | None]:
    if target_lang == "python":
        try:
            text = out_path.read_text(encoding="utf-8")
            ast.parse(text, filename=str(out_path))
            # Compile in memory so deep source trees never require a longer
            # __pycache__ path or write bytecode into the output directory.
            compile(text, str(out_path), "exec", dont_inherit=True)
            # Check for raw UIR AST repr leaks outside quoted strings
            for ln in text.splitlines():
                if ln.lstrip().startswith("#"):
                    continue
                stripped_strs = re.sub(r'"(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\'', '""', ln)
                if _UIR_LEAK_RE.search(stripped_strs):
                    return "failed", f"UIRLeak: raw UIR node repr in Python output: {ln.strip()[:160]}"
            return "passed", None
        except Exception as exc:
            return "failed", f"{type(exc).__name__}: {exc}"
    if target_lang == "cpp":
        gxx = shutil.which("g++")
        if not gxx:
            return "tool_missing", "g++ not found on PATH"
        try:
            res = subprocess.run(
                [gxx, "-std=c++17", "-fsyntax-only", str(out_path)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
            )
            if res.returncode != 0:
                msg = (res.stderr or res.stdout).strip()
                first_lines = " | ".join(msg.splitlines()[:6])
                return "failed", first_lines[:500]
            return "passed", None
        except subprocess.TimeoutExpired:
            return "failed", "g++ syntax check timed out"
    return "skipped", f"no validator for {target_lang}"


def run_repo(
    row: dict,
    cache_dir: Path,
    repos_dir: Path,
    migrated_dir: Path,
    worker: SubprocessMigrationWorker,
    *,
    per_file_timeout: float = 25.0,
) -> dict:
    repo = row["repo"]
    lang = row["language"]
    target = TARGET_BY_SOURCE[lang]
    commit = row["commit"]
    slug = repo_slug(repo)

    zip_path = archive_path(cache_dir, repo, commit)
    if not zip_path.is_file():
        raise FileNotFoundError(f"missing archive {zip_path}")
    if sha256(zip_path) != row["archive_sha256"]:
        raise ValueError(f"archive sha256 mismatch for {repo}")

    repo_checkout = repos_dir / lang / slug
    if not repo_checkout.exists():
        repo_checkout.mkdir(parents=True, exist_ok=True)
        materialize(zip_path, repo_checkout)

    out_dir = migrated_dir / f"{lang}_to_{target}" / slug
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    prod_files = collect_production_files(repo_checkout, lang, row["entry"])
    root_res = repo_checkout.resolve()
    inc_dirs = _repo_include_dirs(root_res, prod_files, None)
    out_map = _map_repo_output_paths(root_res, prod_files, target)

    file_records: list[dict] = []
    for src_file in prod_files:
        rel_src = src_file.relative_to(root_res).as_posix()
        rel_out = out_map[src_file]
        out_path = out_dir / rel_out
        file_inc = [str(src_file.parent), *(str(d) for d in inc_dirs if d != src_file.parent)]
        t0 = time.perf_counter()
        res = worker.migrate_one(
            {
                "src_file": str(src_file),
                "out_path": str(out_path),
                "source_lang": lang,
                "target_lang": target,
                "include_dirs": file_inc,
            },
            timeout=per_file_timeout,
        )
        elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
        code_lines, has_decl_hint = _count_code_lines(src_file)
        extracted_total = (
            res.get("constants", 0) + res.get("enums", 0) + res.get("structs", 0)
            + res.get("functions", 0) + res.get("main_stmts", 0)
        )
        looks_off = False
        if res["status"] == "migrated" and extracted_total == 0 and code_lines >= 20 and has_decl_hint:
            looks_off = True

        file_records.append({
            "source_file": rel_src,
            "is_entry": rel_src == row["entry"],
            "output_file": rel_out.as_posix(),
            "output_path": str(out_path),
            "status": res["status"],
            "error": res.get("error"),
            "constants": res.get("constants", 0),
            "enums": res.get("enums", 0),
            "structs": res.get("structs", 0),
            "functions": res.get("functions", 0),
            "main_stmts": res.get("main_stmts", 0),
            "source_code_lines": code_lines,
            "output_lines": res.get("output_lines", 0),
            "looks_off": looks_off,
            "validate_status": "not_run",
            "validate_error": None,
            "elapsed_ms": elapsed_ms,
        })

    migrated_recs = [r for r in file_records if r["status"] == "migrated"]
    if target == "cpp":
        with ThreadPoolExecutor(max_workers=6) as pool:
            val_results = list(pool.map(lambda r: validate_output_file(Path(r["output_path"]), target), migrated_recs))
    else:
        val_results = [validate_output_file(Path(r["output_path"]), target) for r in migrated_recs]
    for r, (vst, verr) in zip(migrated_recs, val_results):
        r["validate_status"] = vst
        r["validate_error"] = verr

    entry_recs = [r for r in file_records if r["is_entry"]]
    entry_rec = entry_recs[0] if entry_recs else None

    return {
        "repo": repo,
        "language": lang,
        "target_language": target,
        "entry": row["entry"],
        "output_dir": str(out_dir),
        "total_files": len(file_records),
        "migrated_files": len(migrated_recs),
        "validated_files": sum(1 for r in file_records if r["validate_status"] == "passed"),
        "failed_migrate": sum(1 for r in file_records if r["status"] != "migrated"),
        "failed_validate": sum(1 for r in file_records if r["status"] == "migrated" and r["validate_status"] != "passed"),
        "looks_off_files": sum(1 for r in file_records if r["looks_off"]),
        "entry_migrated": bool(entry_rec and entry_rec["status"] == "migrated"),
        "entry_validated": bool(entry_rec and entry_rec["validate_status"] == "passed"),
        "entry_looks_off": bool(entry_rec and entry_rec["looks_off"]),
        "entry_error": (entry_rec["error"] or entry_rec["validate_error"]) if entry_rec else "entry file missing",
        "files": file_records,
    }


def summarize_batch(repo_reports: list[dict]) -> dict:
    total_repos = len(repo_reports)
    total_files = sum(r["total_files"] for r in repo_reports)
    migrated_files = sum(r["migrated_files"] for r in repo_reports)
    validated_files = sum(r["validated_files"] for r in repo_reports)
    looks_off = sum(r["looks_off_files"] for r in repo_reports)
    entry_migrated = sum(1 for r in repo_reports if r["entry_migrated"])
    entry_validated = sum(1 for r in repo_reports if r["entry_validated"])

    migrate_errors: Counter[str] = Counter()
    validate_errors: Counter[str] = Counter()
    for r in repo_reports:
        for f in r["files"]:
            if f["status"] != "migrated" and f["error"]:
                migrate_errors[f["error"][:140]] += 1
            elif f["validate_status"] != "passed" and f["validate_error"]:
                validate_errors[f["validate_error"][:140]] += 1

    return {
        "repos": total_repos,
        "total_files": total_files,
        "migrated_files": migrated_files,
        "validated_files": validated_files,
        "looks_off_files": looks_off,
        "entry_migrated": entry_migrated,
        "entry_validated": entry_validated,
        "top_migrate_errors": migrate_errors.most_common(20),
        "top_validate_errors": validate_errors.most_common(20),
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--batch", choices=("c", "python", "java", "rust", "csharp", "cpp", "all"), default="all")
    p.add_argument("--repo", default="", help="Substring filter for repo name")
    p.add_argument("--timeout", type=float, default=25.0, help="Per-file timeout in seconds")
    p.add_argument("--_worker", action="store_true", help=argparse.SUPPRESS)
    args = p.parse_args(argv)

    if args._worker:
        return _worker_loop()

    cache_dir = ROOT / "benchmark-cache" / "archives"
    repos_dir = ROOT / "benchmark-cache" / "repos"
    migrated_dir = ROOT / "benchmark-cache" / "migrated"
    migrated_dir.mkdir(parents=True, exist_ok=True)

    rows = load_60_repos()
    if args.batch != "all":
        rows = [r for r in rows if r["language"] == args.batch]
    if args.repo:
        rows = [r for r in rows if args.repo.lower() in r["repo"].lower()]

    worker = SubprocessMigrationWorker()
    reports: list[dict] = []
    try:
        for idx, row in enumerate(rows, 1):
            print(f"[{idx}/{len(rows)}] {row['language']} -> {TARGET_BY_SOURCE[row['language']]} :: {row['repo']} ...", flush=True)
            rep = run_repo(row, cache_dir, repos_dir, migrated_dir, worker, per_file_timeout=args.timeout)
            reports.append(rep)
            print(
                f"    files={rep['validated_files']}/{rep['total_files']} validated "
                f"(migrated={rep['migrated_files']}, looks_off={rep['looks_off_files']}) | "
                f"entry={'PASS' if rep['entry_validated'] else 'FAIL'}",
                flush=True,
            )
            if not rep["entry_validated"] and rep["entry_error"]:
                print(f"    entry_err: {rep['entry_error'][:200]}", flush=True)
    finally:
        worker.close()

    summary = summarize_batch(reports)
    out_report = migrated_dir / f"report_{args.batch}.json"
    out_report.write_text(json.dumps({"summary": summary, "repos": reports}, indent=2), encoding="utf-8")
    print("\n=== SUMMARY ===", flush=True)
    print(json.dumps(summary, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

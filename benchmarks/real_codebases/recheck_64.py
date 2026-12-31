"""Revalidate the 64 cached pinned checkouts without running upstream code."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import migrate_60_medium as batch


def scan(row, cache, scratch):
    name, lang = row["repo"], row["language"]
    archive = batch.archive_path(cache / "archives", name, row["commit"])
    if batch.sha256(archive) != row["archive_sha256"]:
        raise ValueError(f"archive mismatch for {name}")
    root = (cache / "repos" / lang / batch.repo_slug(name)).resolve(strict=True)
    files = batch.collect_production_files(root, lang, row["entry"])
    with ZipFile(archive) as z:
        members = {p.partition("/")[2]: p for p in z.namelist()}
        for src in files:
            path = src.relative_to(root).as_posix()
            if z.read(members[path]) != src.read_bytes():
                raise ValueError(f"checkout mismatch for {name}/{path}")
    worker = batch.SubprocessMigrationWorker()
    try:
        with TemporaryDirectory(dir=scratch) as out:
            result = batch.run_repo(row, cache / "archives", cache / "repos", Path(out), worker)
    finally:
        worker.close()
    records = result.pop("files")
    del result["output_dir"]
    entry, = [r for r in records if r["is_entry"]]
    def count(r):
        return sum(r[k] for k in ("constants", "enums", "structs", "functions", "main_stmts"))
    result.update(commit=row["commit"], counted=count(entry),
                  sha256=batch.sha256(root / row["entry"]),
                  validation=entry["validate_status"] if entry["status"] == "migrated" else "rejected",
                  nonempty_valid=sum(r["validate_status"] == "passed" and count(r) > 0 for r in records))
    if len(files) != len(records):
        raise ValueError(f"source inventory changed for {name}")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cache", type=Path, default=batch.ROOT / "benchmark-cache")
    parser.add_argument("--workers", type=int, choices=range(1, 9), default=3)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    rows = batch.load_60_repos() + json.loads((batch.HERE / "python-pilot.json").read_text("utf8"))
    with (batch.ROOT / "validation/corpus-64.csv").open(encoding="utf8") as stream:
        old = {r["repo"]: r for r in csv.DictReader(stream)}
    if len(rows) != 64 or {r["repo"] for r in rows} != old.keys():
        raise ValueError("repository set changed")
    results = {}
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        jobs = [pool.submit(scan, r, args.cache.resolve(), args.output.resolve()) for r in sorted(
            rows, key=lambda r: -float(old[r["repo"]]["final_worker_ms"]))]
        for job in as_completed(jobs):
            r = job.result()
            name = r["repo"]
            if r["commit"] != old[name]["commit"] or r["total_files"] != int(old[name]["files"]):
                raise ValueError(f"revision or file count changed for {name}")
            results[name] = r
            print(name, r["validated_files"], "/", r["total_files"], flush=True)
            (args.output / (batch.repo_slug(name) + ".json")).write_text(json.dumps(r, indent=2), "utf8")
    entries = []
    summary = []
    for row in rows:
        r = results[row["repo"]]
        entries.append(dict(repo=r["repo"], commit=r["commit"], entry=r["entry"], source=r["language"],
                            target=r["target_language"], sha256=r["sha256"], validation=r["validation"],
                            diagnostic=r["entry_error"], counted=r["counted"], previous_pass=int(old[r["repo"]]["final_entry"])))
        summary.append({key: r[key] for key in ("repo", "commit", "language", "total_files", "validated_files",
                                                "nonempty_valid", "failed_migrate", "failed_validate", "looks_off_files")})
    (args.output / "entries.json").write_text(json.dumps(entries, indent=2) + "\n", "utf8")
    with (args.output / "summary.csv").open("w", encoding="utf8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(summary[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(summary)


if __name__ == "__main__":
    main()

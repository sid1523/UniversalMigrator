"""Collect the second holdout: published programs drawn by a fixed rule, before anyone reads them.

The rule was written before any program was downloaded:

1. Pool: every single-file program in the Rosetta Code mirror at ``COMMIT`` for our eight languages.
2. Order: by SHA-256 of ``SEED`` and the path. Nobody chooses.
3. Keep a program if it is 400 to 8,000 bytes, names no file, network, process, clock, random or input
   facility, and its own toolchain runs it twice with exit code 0 and the same non-empty output.
4. Take the first ``QUOTA`` programs of each language, at most one per task over all languages.

No migrator runs here, so neither a refusal nor a wrong answer can influence the choice. Rosetta Code text is
under the GNU FDL 1.3, so the programs are not copied into this repository: ``manifest.json`` records their
paths and hashes, and ``--restore`` downloads exactly those.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import re
import sys
from urllib.parse import quote
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

HERE = Path(__file__).resolve().parent
COMMIT = "1d475861d7141ef2fafff293d9339f56e4b0f5db"
RAW = f"https://raw.githubusercontent.com/acmeism/RosettaCodeData/{COMMIT}/"
SEED = "umig-holdout-v2"
QUOTA = {"c": 4, "cpp": 4, "java": 4, "csharp": 4, "rust": 4, "python": 4, "javascript": 3, "typescript": 3}
FOLDERS = {
    "c": ("C", ".c"), "cpp": ("C++", ".cpp"), "java": ("Java", ".java"), "csharp": ("C-sharp", ".cs"),
    "rust": ("Rust", ".rs"), "python": ("Python", ".py"), "javascript": ("JavaScript", ".js"),
    "typescript": ("TypeScript", ".ts"),
}
UNSUITABLE = re.compile(
    r"""(?ix)
    (?:(?<!\w)|(?<=std::))(fopen|freopen|fstream|ifstream|ofstream|filesystem|unlink|remove\s*\(\s*"|system\s*\(|popen|fork|exec[lv]\w*\s*\(
    |windows\.h|unistd\.h|sys/|pthread|curses|socket|urllib|requests|http|ftp|smtp|subprocess|ctypes|winreg|shutil|tempfile
    |tkinter|turtle|pygame|numpy|scipy|sympy|swing|awt|javafx|System\.(IO|Net|Diagnostics|Windows|Drawing)|DllImport|Registry
    |java\.(io\.File|nio|net|sql|rmi)|FileReader|FileWriter|ProcessBuilder|getRuntime|std::(fs|net|process|env|time|thread)
    |extern\s+crate|child_process|require|import\s*\(|XMLHttpRequest|document\.|window\.|alert\s*\(|prompt\s*\(|WScript|eval
    |scanf|gets|getchar|std::cin|cin\s*>>|getline\s*\(\s*(std::)?cin|Scanner|System\.in|Console\.Read\w*|stdin|input\s*\(|open\s*\(
    |rand|random(_device)?|srand|mt19937|time\s*\(|datetime|DateTime\.Now|Date\s*\(|currentTimeMillis|nanoTime|Stopwatch|clock)
    (?!(?<=[a-z0-9_])\w)   # whole words: "rand" is not "random_access", "gets" is not "getstate"
    """
)


def _get(path: str) -> bytes:
    request = Request(RAW + quote(path), headers={"User-Agent": "holdout-collector"})
    with urlopen(request, timeout=30) as reply:  # noqa: S310 - a fixed https address
        return reply.read()


def _file_name(lang: str, path: str, text: str) -> str:
    if lang == "java":
        found = re.search(r"public\s+(?:final\s+)?class\s+(\w+)", text) or re.search(r"\bclass\s+(\w+)", text)
        return (found.group(1) if found else "Main") + ".java"
    stem = re.sub(r"\W+", "_", Path(path).stem).strip("_").lower()
    return ("p_" + stem if stem[:1].isdigit() else stem) + (".mjs" if lang == "javascript" else FOLDERS[lang][1])


def _task(path: str) -> str:
    """The folder of a task. Two Java programs may both be called Main."""
    return re.sub(r"\W+", "_", path.split("/")[1]).strip("_").lower()


def _suitable(lang: str, path: str) -> dict | None:
    from compiler_pipeline.oracle_tools import observe_program

    try:
        data = _get(path)
        text = data.decode("utf-8")
        if not 400 <= len(data) <= 8000 or UNSUITABLE.search(text):
            return None
        first = observe_program(text, lang, timeout=10)
        if first[0] != 0 or not first[1].strip() or observe_program(text, lang, timeout=10)[:2] != first[:2]:
            return None
    except Exception:  # noqa: BLE001 - does not build or run here, so it is not a usable program
        return None
    return {"language": lang, "path": path, "file": f"{lang}/{_task(path)}/{_file_name(lang, path, text)}", "sha256": hashlib.sha256(data).hexdigest()}


def select(listing: Path, jobs: int) -> list[dict]:
    paths = listing.read_text(encoding="utf-8").splitlines()
    chosen: list[dict] = []
    tasks: set[str] = set()
    tried: dict[str, int] = {}
    with ThreadPoolExecutor(jobs) as pool:
        for lang, quota in QUOTA.items():
            folder, suffix = FOLDERS[lang]
            shape = re.compile(rf"Task/[^/]+/{re.escape(folder)}/[^/]+{re.escape(suffix)}")
            order = sorted((p for p in paths if shape.fullmatch(p)), key=lambda p: hashlib.sha256(f"{SEED}:{p}".encode()).digest())
            taken = 0
            order = [p for p in order if p.split("/")[1] not in tasks]   # nothing to gain from downloading these
            for start in range(0, len(order), jobs):
                batch = order[start:start + jobs]
                for path, found in zip(batch, pool.map(lambda p, lang=lang: _suitable(lang, p), batch)):
                    if taken == quota:
                        break
                    tried[lang] = tried.get(lang, 0) + 1
                    task = path.split("/")[1]
                    if found and task not in tasks:
                        chosen.append(found)
                        tasks.add(task)
                        taken += 1
                if taken == quota:
                    break
            print(f"{lang}: {taken} kept of {tried.get(lang, 0)} tried", flush=True)
    return chosen


def restore(out: Path) -> int:
    programs = json.loads((HERE / "manifest.json").read_text(encoding="utf-8"))["programs"]
    base = out.resolve()
    for program in programs:
        target = (base / program["file"]).resolve()
        if not target.is_relative_to(base) or target == base:
            raise SystemExit(f"{program['file']}: outside the output folder")
        data = _get(program["path"])
        if hashlib.sha256(data).hexdigest() != program["sha256"]:
            raise SystemExit(f"{program['path']}: the download does not match the recorded hash")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    return len(programs)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--select", type=Path, metavar="LISTING", help="draw the programs from this list of paths")
    parser.add_argument("--restore", type=Path, metavar="FOLDER", help="download the recorded programs")
    parser.add_argument("-j", "--jobs", type=int, default=4)
    args = parser.parse_args()
    if args.select:
        programs = select(args.select, args.jobs)
        record = {
            "schema": "umig-holdout-v2-manifest", "source": "https://github.com/acmeism/RosettaCodeData", "commit": COMMIT,
            "licence": "GNU Free Documentation License 1.3 (Rosetta Code)", "seed": SEED, "programs": programs,
        }
        (HERE / "manifest.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8", newline="\n")
    if args.restore:
        print(f"restored {restore(args.restore)} programs")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

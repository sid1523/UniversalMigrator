"""run.py LANGUAGE TARGET [name-prefix]: run each everyday snippet as written and translated, and list what differs.

A line of ``java.txt`` or ``python.txt`` is ``area.name|code``. All snippets are one program that runs the one named by its argument, so a
call that has no counterpart stops only its own snippet.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import re
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))


def snippets(language: str, prefix: str) -> list[tuple[str, str]]:
    found = []
    for line in re.split(r"\n(?=[a-z]+\.\w+\|)", (HERE / f"{language}.txt").read_text(encoding="utf-8").strip()):
        name, _, code = line.partition("|")
        if name.startswith(prefix):
            found.append((name, code))
    return found


def program(language: str, items: list[tuple[str, str]], folder: Path) -> Path:
    if language == "java":
        body = "\n".join(f"  static void s{i}() throws Exception {{ {code} }}" for i, (_, code) in enumerate(items))
        cases = "\n".join(f"      case {i} -> s{i}();" for i in range(len(items)))
        text = ("import java.util.*;\nimport java.util.stream.*;\n\npublic class Everyday {\n" + body +
                "\n  public static void main(String[] args) throws Exception {\n    switch (Integer.parseInt(args[0])) {\n" + cases + "\n      default -> { }\n    }\n  }\n}\n")
        path = folder / "Everyday.java"
    else:
        parts = [
                 f"def s{i}():\n" + "\n".join("    " + x for x in unfold(code)) for i, (_, code) in enumerate(items)]
        text = "import sys as _sys\n\n" + "\n\n".join(parts) + "\n\n_all = [" + ", ".join(f"s{i}" for i in range(len(items))) + "]\nif len(_sys.argv) > 1:\n    _all[int(_sys.argv[1])]()\n"
        path = folder / "everyday.py"
    path.write_text(text, encoding="utf-8")
    return path


def unfold(code: str) -> list[str]:
    """A ``\\n`` outside quotes in the list is a line break."""
    out, quote, line, i = [], "", "", 0
    while i < len(code):
        c = code[i]
        if not quote and code.startswith("\\n", i):
            out.append(line.rstrip().removesuffix(";"))
            line, i = "", i + 2
            continue
        if quote:
            if c == "\\":
                line += code[i:i + 2]
                i += 2
                continue
            if c == quote:
                quote = ""
        elif c in "'\"":
            quote = c
        line += c
        i += 1
    return [*out, line]


def main() -> None:
    from compiler_pipeline import dynamic
    from compiler_pipeline.routes.conformance import utf8_env
    from compiler_pipeline.routes.node_toolchain import find_node_and_typescript

    language, target = sys.argv[1:3]
    items = snippets(language, sys.argv[3] if len(sys.argv) > 3 else "")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        work = Path(tmp)
        source = program(language, items, work)
        if language == "java":
            done = subprocess.run([dynamic._tool("javac"), "-nowarn", "-encoding", "UTF-8", "-d", str(work / "cls"), str(source)], capture_output=True, text=True, encoding="utf-8", check=False)
            if done.returncode:
                sys.exit(done.stderr[:3000])
            first = [dynamic._java(), "-Duser.language=en", "-Duser.country=US", "-Dfile.encoding=UTF-8", "-Dstdout.encoding=UTF-8", "-cp", str(work / "cls"), "Everyday"]
        else:
            first = [sys.executable, str(source)]
        dynamic.migrate([source], work / "out", target=target, build=False)
        node = find_node_and_typescript()[0]
        second = [node, "--stack-size=4000", str(work / "out" / "main_.js")] if target == "javascript" else dynamic.build_output(target, work / "out", library=False)

        def run(i: int):
            both = [subprocess.run([*c, str(i)], capture_output=True, timeout=60, env=utf8_env(), check=False) for c in (first, second)]
            return [(r.returncode, r.stdout.decode("utf-8", "replace").replace("\r\n", "\n"), r.stderr.decode("utf-8", "replace")) for r in both]

        with ThreadPoolExecutor(6) as pool:
            results = list(pool.map(run, range(len(items))))
    good = 0
    for (name, _), (want, got) in zip(items, results, strict=True):
        if want[:2] == got[:2]:
            good += 1
            continue
        lines = next(((a, b) for a, b in zip(want[1].split("\n") + [""], got[1].split("\n") + [""], strict=False) if a != b), ("", ""))
        at = next((k for k, (x, y) in enumerate(zip(*lines, strict=False)) if x != y), min(map(len, lines)))
        lines = tuple(x[max(0, at - 25):at + 60] for x in lines)
        print(f"{name:16}", f"exit {want[0]}/{got[0]}", "|".join(got[2].strip().split("\n")[-1:])[:170] if got[0] else "", "" if got[0] == 70 else lines, want[2].strip()[-120:] if want[0] else "")
    print(f"{language} to {target}: {good} of {len(items)} snippets behave the same")


if __name__ == "__main__":
    main()

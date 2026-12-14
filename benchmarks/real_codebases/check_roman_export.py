"""Compare one pinned Python library export against its generated ES module."""
from __future__ import annotations

import ast
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from universal_migrator.uir.pipeline import main as migrate

SOURCE = ROOT / "benchmark-cache/repos/python/zopefoundation__roman/src/roman/__init__.py"
EXPECTED_SHA256 = "7d8962ca4ed71a67e0d07d0f6e81deb0f0b177565375d5ff39be1b1dc50e16f5"


def main() -> int:
    node = shutil.which("node")
    if not node or not SOURCE.is_file():
        raise SystemExit(f"requires Node.js and the cached source at {SOURCE}")
    data = SOURCE.read_bytes()
    if hashlib.sha256(data).hexdigest() != EXPECTED_SHA256:
        raise SystemExit("unexpected benchmark revision, refusing to run")
    # Select only the reviewed data table and pure function from this exact revision.
    tree = ast.parse(data)
    tree.body = [n for n in tree.body if (isinstance(n, ast.FunctionDef) and n.name == "toRoman")
                 or (isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name)
                     and n.targets[0].id == "romanNumeralMap")]
    env = {"__builtins__": {"isinstance": isinstance, "int": int, "str": str}}
    exec(compile(tree, str(SOURCE), "exec"), env)
    expected = [env["toRoman"](i) for i in range(5000)]
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        snapshot = root / "roman.py"
        snapshot.write_bytes(data)
        output = root / "roman.mjs"
        rc = migrate([str(snapshot), "--library", "--export", "toRoman", "--to", "javascript",
                      "--check", "-o", str(output)])
        if rc:
            return rc
        script = ("import {toRoman} from './roman.mjs';"
                  "console.log(JSON.stringify(Array.from({length:5000}, (_,i) => toRoman(BigInt(i)))));")
        actual = json.loads(subprocess.check_output(
            [node, "--input-type=module", "-e", script], cwd=root, timeout=20,
        ))
        if len(actual) != len(expected):
            raise SystemExit("wrong number of results")
        mismatches = [i for i in range(5000) if expected[i] != actual[i]]
        print(json.dumps({"source_sha256": EXPECTED_SHA256, "symbol": "toRoman",
                          "target_sha256": hashlib.sha256(output.read_bytes()).hexdigest(),
                          "domain": [0, 4999], "matched": len(expected) - len(mismatches),
                          "first_mismatches": mismatches[:10]}, indent=2))
        return int(bool(mismatches))


if __name__ == "__main__":
    raise SystemExit(main())

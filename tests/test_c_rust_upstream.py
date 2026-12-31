"""Unmodified C libraries in hybrid mode against the C original. They are not in the repository: unpack them into build/upstream."""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from compiler_pipeline.c_rust import migrate

ROOT = Path(__file__).resolve().parents[1]
UPSTREAM = ROOT / "build" / "upstream"
DRIVERS = Path(__file__).with_name("c_upstream_drivers")

# directory: (C files, all files needed, own files, functions that must run as typed Rust)
LIBRARIES = {
    "tiny-regex-c": (["re.c"], ["re.c", "re.h"], {}, 2),
    "cJSON": (["cJSON.c"], ["cJSON.c", "cJSON.h"], {}, 1),
    "parson": (["parson.c"], ["parson.c", "parson.h"], {}, 2),
    "xxHash": (["xxhash.c"], ["xxhash.c", "xxhash.h"], {}, 10),
    "stb": (["use.c"], ["stb_sprintf.h"], {"use.c": '#define STB_SPRINTF_IMPLEMENTATION\n#include "stb_sprintf.h"\n'}, 0),
    "miniz": (["miniz.c", "miniz_tdef.c", "miniz_tinfl.c"],
              ["miniz.c", "miniz.h", "miniz_common.h", "miniz_tdef.c", "miniz_tdef.h", "miniz_tinfl.c", "miniz_tinfl.h", "miniz_zip.h"],
              {"miniz_export.h": "#define MINIZ_EXPORT\n"}, 0),
}
OWN_TESTS = {"tiny-regex-c": "tests/test1.c", "cJSON": "test.c"}
NEW_DRIVERS = {"parson": "parson.c", "xxHash": "xxhash.c", "stb": "stb_sprintf.c", "miniz": "miniz.c"}


@pytest.mark.upstream_checkout
@pytest.mark.skipif(not (shutil.which("rustc") and shutil.which("gcc")), reason="requires rustc and gcc")
@pytest.mark.parametrize("library", LIBRARIES)
def test_library_behaves_as_in_c(library: str, tmp_path: Path) -> None:
    compiled, needed, own, typed = LIBRARIES[library]
    lib_dir = UPSTREAM / library
    if not lib_dir.is_dir():
        matches = sorted(p for p in UPSTREAM.glob(f"*__{library}") if p.is_dir())
        lib_dir = matches[0] if matches else lib_dir
    found = {name: next(iter(sorted(lib_dir.glob(f"**/{name}"))), None) for name in needed}
    if None in found.values():
        pytest.skip(f"{library} is not in build/upstream")
    for name, path in found.items():
        shutil.copy(path, tmp_path / name)
    for name, text in own.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    driver = found[needed[0]].parent / OWN_TESTS[library] if library in OWN_TESTS else DRIVERS / NEW_DRIVERS[library]
    shutil.copy(driver, tmp_path / "driver.c")
    report = migrate([tmp_path / n for n in compiled], tmp_path / "out", tests=[tmp_path / "driver.c"], memory="hybrid", compare=True, trusted=True)
    assert report["status"] == "tested-only"
    assert len(report["hybrid_partition"]["typed"]) >= typed

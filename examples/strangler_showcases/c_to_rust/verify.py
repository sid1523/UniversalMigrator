"""Offline verification for Enterprise Strangler Showcase 1 (C -> Safe Rust)."""
from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory

from compiler_pipeline.c_rust import migrate
from universal_migrator.strangle_exec import _write_cmake_strangle_shim

HERE = Path(__file__).resolve().parent


def verify() -> dict[str, object]:
    with TemporaryDirectory(prefix="umig-showcase-cr-") as tmp:
        out = Path(tmp) / "out"
        rep = migrate(
            [HERE / "src" / "mathcore.c"],
            out,
            tests=[HERE / "tests" / "driver.c"],
            memory="hybrid",
            c_abi=True,
            compare=True,
            trusted=True,
        )
        assert rep["status"] == "tested-only"
        lib_rs = (out / "src" / "lib.rs").read_text(encoding="utf-8")
        assert lib_rs.startswith("#![forbid(unsafe_code)]")
        shim = _write_cmake_strangle_shim(out, "mathcore")
        assert shim.is_file()
        assert (out / "include" / "migrated.h").is_file()
        return {"showcase": "c_to_rust", "status": rep["status"], "cmake_shim": shim.name}


if __name__ == "__main__":
    print(verify())

"""Tests for Clang JSON AST + compile_commands.json support in c_rust flat memory mode (Ticket 8.1)."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from unittest import mock

import pytest
from pycparser import c_ast as c

from compiler_pipeline.c_rust import migrate
from compiler_pipeline.c_rust.clang_frontend import clang_json_to_pycparser
from compiler_pipeline.native_tools import msvc_rust_env

pytest.importorskip("pycparser", minversion="3.0")


def _sample_clang_ast(src_path: str) -> dict:
    """Minimal Clang -ast-dump=json TranslationUnitDecl containing a union, function, and variadic decl."""
    return {
        "kind": "TranslationUnitDecl",
        "inner": [
            {
                "id": "0x1",
                "kind": "RecordDecl",
                "tagUsed": "union",
                "name": "Word",
                "loc": {"file": src_path, "line": 2, "col": 1},
                "inner": [
                    {
                        "id": "0x2",
                        "kind": "FieldDecl",
                        "name": "u",
                        "type": {"qualType": "unsigned int"},
                        "loc": {"line": 3, "col": 5},
                    },
                    {
                        "id": "0x3",
                        "kind": "FieldDecl",
                        "name": "i",
                        "type": {"qualType": "int"},
                        "loc": {"line": 4, "col": 5},
                    },
                ],
            },
            {
                "id": "0x4",
                "kind": "FunctionDecl",
                "name": "vfmt",
                "type": {"qualType": "int (const char *, ...)"},
                "loc": {"line": 6, "col": 1},
                "inner": [
                    {
                        "id": "0x5",
                        "kind": "ParmVarDecl",
                        "name": "fmt",
                        "type": {"qualType": "const char *"},
                        "loc": {"line": 6, "col": 10},
                    }
                ],
            },
            {
                "id": "0x6",
                "kind": "FunctionDecl",
                "name": "reint",
                "type": {"qualType": "unsigned int (int)"},
                "loc": {"line": 8, "col": 1},
                "inner": [
                    {
                        "id": "0x7",
                        "kind": "ParmVarDecl",
                        "name": "x",
                        "type": {"qualType": "int"},
                        "loc": {"line": 8, "col": 20},
                    },
                    {
                        "id": "0x8",
                        "kind": "CompoundStmt",
                        "loc": {"line": 8, "col": 23},
                        "inner": [
                            {
                                "kind": "DeclStmt",
                                "loc": {"line": 9, "col": 5},
                                "inner": [
                                    {
                                        "id": "0x9",
                                        "kind": "VarDecl",
                                        "name": "w",
                                        "type": {"qualType": "union Word"},
                                        "loc": {"line": 9, "col": 16},
                                    }
                                ],
                            },
                            {
                                "kind": "BinaryOperator",
                                "opcode": "=",
                                "type": {"qualType": "int"},
                                "loc": {"line": 10, "col": 5},
                                "inner": [
                                    {
                                        "kind": "MemberExpr",
                                        "name": "i",
                                        "isArrow": False,
                                        "type": {"qualType": "int"},
                                        "inner": [
                                            {
                                                "kind": "DeclRefExpr",
                                                "referencedDecl": {"name": "w"},
                                                "type": {"qualType": "union Word"},
                                            }
                                        ],
                                    },
                                    {
                                        "kind": "DeclRefExpr",
                                        "referencedDecl": {"name": "x"},
                                        "type": {"qualType": "int"},
                                    },
                                ],
                            },
                            {
                                "kind": "ReturnStmt",
                                "loc": {"line": 11, "col": 5},
                                "inner": [
                                    {
                                        "kind": "MemberExpr",
                                        "name": "u",
                                        "isArrow": False,
                                        "type": {"qualType": "unsigned int"},
                                        "inner": [
                                            {
                                                "kind": "DeclRefExpr",
                                                "referencedDecl": {"name": "w"},
                                                "type": {"qualType": "union Word"},
                                            }
                                        ],
                                    }
                                ],
                            },
                        ],
                    },
                ],
            },
        ],
    }


def test_clang_json_preserves_variadic_ellipsis() -> None:
    ast = clang_json_to_pycparser(_sample_clang_ast("unit.c"), source_file="unit.c")
    vfmt = next(n for n in ast.ext if isinstance(n, c.Decl) and n.name == "vfmt")
    assert isinstance(vfmt.type, c.FuncDecl)
    assert any(isinstance(p, c.EllipsisParam) for p in vfmt.type.args.params)


def test_flat_memory_accepts_clang_frontend_and_compile_commands(tmp_path: Path) -> None:
    src = tmp_path / "unit.c"
    src.write_text("union Word { unsigned u; int i; };\nunsigned reint(int x) { union Word w; w.i = x; return w.u; }\n", encoding="utf-8")
    inc = tmp_path / "inc"
    inc.mkdir()
    cc_db = tmp_path / "compile_commands.json"
    cc_db.write_text(
        json.dumps([{"directory": str(tmp_path), "file": str(src), "arguments": ["clang", f"-I{inc}", "-DTEST_FLAG=1", "-c", str(src)]}]),
        encoding="utf-8",
    )

    captured_calls: list[tuple[Path, tuple[Path, ...], tuple[str, ...]]] = []

    def fake_parse_c_with_clang(path: Path, *, include_dirs=(), extra_flags=(), **_kw):
        captured_calls.append((Path(path), tuple(include_dirs), tuple(extra_flags)))
        return clang_json_to_pycparser(_sample_clang_ast(str(path)), source_file=str(path))

    out = tmp_path / "out_crate"
    with mock.patch("compiler_pipeline.c_rust.clang_frontend.parse_c_with_clang", side_effect=fake_parse_c_with_clang):
        report = migrate(
            src,
            out,
            memory="flat",
            frontend="clang",
            compile_commands=cc_db,
            long_bytes=8,
            build=False,
        )

    assert report["memory"] == "flat"
    assert report["frontend"] == "clang"
    assert "reint" in report["functions"]
    assert len(captured_calls) == 1
    assert f"-I{inc.resolve()}" in captured_calls[0][2]
    assert "-DTEST_FLAG=1" in captured_calls[0][2]

    lib_rs = (out / "src/lib.rs").read_text(encoding="utf-8")
    assert lib_rs.startswith("#![forbid(unsafe_code)]")

    rustc = shutil.which("rustc")
    if rustc:
        rlib = tmp_path / "libmigrated.rlib"
        proc = subprocess.run(
            [rustc, "--edition=2021", "-F", "unsafe-code", "--crate-type=rlib", "--crate-name=migrated", str(out / "src/lib.rs"), "-o", str(rlib)],
            env=msvc_rust_env(),
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        assert proc.returncode == 0, proc.stderr

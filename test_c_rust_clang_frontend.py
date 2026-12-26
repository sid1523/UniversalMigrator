"""Tests for compiler_pipeline.c_rust.clang_frontend (Clang JSON AST -> pycparser -> safe Rust)."""
from __future__ import annotations

import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest

from pycparser import c_ast as c

from compiler_pipeline.c_rust.clang_frontend import (
    clang_json_to_pycparser,
    load_compile_commands,
    parse_c_with_clang,
)


class ClangFrontendTests(unittest.TestCase):
    def test_load_compile_commands_arguments_and_command(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            inc = root / "include"
            inc.mkdir()
            src_a = root / "a.c"
            src_b = root / "b.c"
            cc = root / "compile_commands.json"
            cc.write_text(
                json.dumps([
                    {
                        "directory": str(root),
                        "file": "a.c",
                        "arguments": ["clang", "-Iinclude", "-DFOO=1", "-c", "a.c"],
                    },
                    {
                        "directory": str(root),
                        "file": str(src_b),
                        "command": "clang -I include -D BAR=2 -UOLD -c b.c",
                    },
                ]),
                encoding="utf-8",
            )
            parsed = load_compile_commands(cc)
            self.assertIn(src_a.resolve(), parsed)
            self.assertIn(src_b.resolve(), parsed)
            self.assertIn(f"-I{inc.resolve()}", parsed[src_a.resolve()])
            self.assertIn("-DFOO=1", parsed[src_a.resolve()])
            self.assertIn(f"-I{inc.resolve()}", parsed[src_b.resolve()])
            self.assertIn("-DBAR=2", parsed[src_b.resolve()])
            self.assertIn("-UOLD", parsed[src_b.resolve()])

    def test_clang_json_to_pycparser_function_struct_enum_loop_and_filters_headers(self):
        src = "/project/kernel.c"
        ast_json = {
            "kind": "TranslationUnitDecl",
            "inner": [
                # System header decl should be filtered out
                {
                    "kind": "FunctionDecl",
                    "name": "printf",
                    "loc": {"file": "/usr/include/stdio.h", "line": 10},
                    "type": {"qualType": "int (const char *, ...)"},
                },
                {
                    "kind": "RecordDecl",
                    "tagUsed": "struct",
                    "name": "Pair",
                    "loc": {"file": src, "line": 3},
                    "inner": [
                        {"kind": "FieldDecl", "name": "a", "type": {"qualType": "int"}, "loc": {"line": 4}},
                        {"kind": "FieldDecl", "name": "b", "type": {"qualType": "int"}, "loc": {"line": 5}},
                    ],
                },
                {
                    "kind": "EnumDecl",
                    "name": "Mode",
                    "loc": {"file": src, "line": 7},
                    "inner": [
                        {
                            "kind": "EnumConstantDecl",
                            "name": "MODE_ADD",
                            "loc": {"line": 8},
                            "inner": [{"kind": "IntegerLiteral", "value": "1", "type": {"qualType": "int"}}],
                        },
                    ],
                },
                {
                    "kind": "FunctionDecl",
                    "name": "sum_slice",
                    "loc": {"file": src, "line": 10},
                    "type": {"qualType": "int (const int *, int)"},
                    "inner": [
                        {"kind": "ParmVarDecl", "name": "xs", "type": {"qualType": "const int *"}, "loc": {"line": 10}},
                        {"kind": "ParmVarDecl", "name": "n", "type": {"qualType": "int"}, "loc": {"line": 10}},
                        {
                            "kind": "CompoundStmt",
                            "inner": [
                                {
                                    "kind": "DeclStmt",
                                    "inner": [{
                                        "kind": "VarDecl",
                                        "name": "acc",
                                        "type": {"qualType": "int"},
                                        "inner": [{"kind": "IntegerLiteral", "value": "0", "type": {"qualType": "int"}}],
                                    }],
                                },
                                {
                                    "kind": "ForStmt",
                                    "inner": [
                                        {
                                            "kind": "DeclStmt",
                                            "inner": [{
                                                "kind": "VarDecl",
                                                "name": "i",
                                                "type": {"qualType": "int"},
                                                "inner": [{"kind": "IntegerLiteral", "value": "0", "type": {"qualType": "int"}}],
                                            }],
                                        },
                                        {},
                                        {
                                            "kind": "BinaryOperator",
                                            "opcode": "<",
                                            "inner": [
                                                {"kind": "DeclRefExpr", "referencedDecl": {"name": "i"}},
                                                {"kind": "DeclRefExpr", "referencedDecl": {"name": "n"}},
                                            ],
                                        },
                                        {
                                            "kind": "UnaryOperator",
                                            "opcode": "++",
                                            "isPostfix": True,
                                            "inner": [{"kind": "DeclRefExpr", "referencedDecl": {"name": "i"}}],
                                        },
                                        {
                                            "kind": "CompoundStmt",
                                            "inner": [{
                                                "kind": "CompoundAssignOperator",
                                                "opcode": "+=",
                                                "inner": [
                                                    {"kind": "DeclRefExpr", "referencedDecl": {"name": "acc"}},
                                                    {
                                                        "kind": "ArraySubscriptExpr",
                                                        "inner": [
                                                            {"kind": "DeclRefExpr", "referencedDecl": {"name": "xs"}},
                                                            {"kind": "DeclRefExpr", "referencedDecl": {"name": "i"}},
                                                        ],
                                                    },
                                                ],
                                            }],
                                        },
                                    ],
                                },
                                {
                                    "kind": "ReturnStmt",
                                    "inner": [{"kind": "DeclRefExpr", "referencedDecl": {"name": "acc"}}],
                                },
                            ],
                        },
                    ],
                },
            ],
        }
        unit = clang_json_to_pycparser(ast_json, source_file=src)
        self.assertIsInstance(unit, c.FileAST)
        # System header printf must be filtered out
        self.assertEqual(len(unit.ext), 3)
        self.assertIsInstance(unit.ext[0].type, c.Struct)
        self.assertEqual(unit.ext[0].type.name, "Pair")
        self.assertIsInstance(unit.ext[1].type, c.Enum)
        self.assertEqual(unit.ext[1].type.name, "Mode")
        self.assertIsInstance(unit.ext[2], c.FuncDef)
        self.assertEqual(unit.ext[2].decl.name, "sum_slice")

    def test_clang_json_invalid_root_rejected(self):
        with self.assertRaises(ValueError):
            clang_json_to_pycparser({"kind": "NotATU"})

    @unittest.skipUnless(shutil.which("clang"), "clang required for live AST extraction")
    def test_live_clang_parse_and_safe_rust(self):
        with TemporaryDirectory() as tmp:
            src = Path(tmp) / "add.c"
            src.write_text("int add_two(int a, int b) { return a + b; }\n", encoding="utf-8")
            unit = parse_c_with_clang(src)
            self.assertEqual(len(unit.ext), 1)
            self.assertEqual(unit.ext[0].decl.name, "add_two")


if __name__ == "__main__":
    unittest.main()

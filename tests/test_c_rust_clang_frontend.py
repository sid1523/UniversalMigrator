"""Tests for compiler_pipeline.c_rust.clang_frontend (Clang JSON AST -> pycparser -> safe Rust)."""
from __future__ import annotations

import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest

from unittest.mock import patch

from pycparser import c_ast as c

from compiler_pipeline.c_rust.clang_frontend import (
    _format_clang_error,
    _parse_type,
    _validate_local_includes,
    clang_json_to_pycparser,
    load_compile_commands,
    parse_c_with_clang,
)
from compiler_pipeline.c_rust.types import kind, literal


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

    def test_constant_expr_predefined_expr_assert_errno_and_designated_init(self):
        src = "/project/unit.c"
        ast_json = {
            "kind": "TranslationUnitDecl",
            "inner": [
                {
                    "kind": "FunctionDecl",
                    "name": "f",
                    "loc": {"file": src, "line": 3, "col": 1},
                    "type": {"qualType": "int (int)"},
                    "inner": [
                        {"kind": "ParmVarDecl", "name": "n", "type": {"qualType": "int"}, "loc": {"col": 7}},
                        {
                            "kind": "CompoundStmt",
                            "inner": [
                                {
                                    "kind": "SwitchStmt",
                                    "inner": [
                                        {"kind": "DeclRefExpr", "referencedDecl": {"name": "n"}},
                                        {
                                            "kind": "CompoundStmt",
                                            "inner": [
                                                {
                                                    "kind": "CaseStmt",
                                                    "inner": [
                                                        {
                                                            "kind": "ConstantExpr",
                                                            "value": "0",
                                                            "inner": [{"kind": "IntegerLiteral", "value": "0", "type": {"qualType": "int"}}],
                                                        },
                                                        {
                                                            "kind": "ReturnStmt",
                                                            "inner": [{"kind": "PredefinedExpr", "name": "__func__"}],
                                                        },
                                                    ],
                                                },
                                            ],
                                        },
                                    ],
                                },
                                # glibc assert(n > 0) expansion
                                {
                                    "kind": "ConditionalOperator",
                                    "inner": [
                                        {
                                            "kind": "CStyleCastExpr",
                                            "type": {"qualType": "_Bool"},
                                            "inner": [{
                                                "kind": "BinaryOperator",
                                                "opcode": ">",
                                                "inner": [
                                                    {"kind": "DeclRefExpr", "referencedDecl": {"name": "n"}},
                                                    {"kind": "IntegerLiteral", "value": "0", "type": {"qualType": "int"}},
                                                ],
                                            }],
                                        },
                                        {
                                            "kind": "CStyleCastExpr",
                                            "type": {"qualType": "void"},
                                            "inner": [{"kind": "IntegerLiteral", "value": "0", "type": {"qualType": "int"}}],
                                        },
                                        {
                                            "kind": "CallExpr",
                                            "inner": [
                                                {"kind": "ImplicitCastExpr", "inner": [{"kind": "DeclRefExpr", "referencedDecl": {"name": "__assert_fail"}}]},
                                                {"kind": "StringLiteral", "value": "n > 0"},
                                                {"kind": "StringLiteral", "value": "unit.c"},
                                                {"kind": "IntegerLiteral", "value": "5", "type": {"qualType": "unsigned int"}},
                                                {"kind": "PredefinedExpr", "name": "__PRETTY_FUNCTION__"},
                                            ],
                                        },
                                    ],
                                },
                                # glibc errno expansion (*__errno_location())
                                {
                                    "kind": "ReturnStmt",
                                    "inner": [{
                                        "kind": "UnaryOperator",
                                        "opcode": "*",
                                        "inner": [{
                                            "kind": "CallExpr",
                                            "inner": [{"kind": "ImplicitCastExpr", "inner": [{"kind": "DeclRefExpr", "referencedDecl": {"name": "__errno_location"}}]}],
                                        }],
                                    }],
                                },
                            ],
                        },
                    ],
                },
            ],
        }
        unit = clang_json_to_pycparser(ast_json, source_file=src)
        body = unit.ext[0].body.block_items
        sw = body[0]
        self.assertIsInstance(sw.stmt.block_items[0].expr, c.Constant)
        self.assertEqual(sw.stmt.block_items[0].expr.value, "0")
        self.assertIsInstance(sw.stmt.block_items[0].stmts[0].expr, c.Constant)
        self.assertEqual(sw.stmt.block_items[0].stmts[0].expr.type, "string")
        # assert(...) reconstructed
        self.assertIsInstance(body[1], c.FuncCall)
        self.assertEqual(body[1].name.name, "assert")
        self.assertIsInstance(body[1].args.exprs[0], c.BinaryOp)
        # errno reconstructed
        self.assertIsInstance(body[2].expr, c.ID)
        self.assertEqual(body[2].expr.name, "errno")

    def test_lp64_portable_types_quals_and_anonymous_typedef_struct(self):
        src = "/project/packet.c"
        ast_json = {
            "kind": "TranslationUnitDecl",
            "inner": [
                {
                    "kind": "RecordDecl",
                    "id": "0x1",
                    "tagUsed": "struct",
                    "loc": {"file": src, "line": 2, "col": 9},
                    "inner": [
                        {"kind": "FieldDecl", "name": "total", "type": {"qualType": "int64_t", "desugaredQualType": "long"}, "loc": {"line": 3, "col": 13}},
                        {"kind": "FieldDecl", "name": "data", "type": {"qualType": "uint8_t [8]", "desugaredQualType": "unsigned char [8]"}, "loc": {"line": 4, "col": 13}},
                    ],
                },
                {
                    "kind": "TypedefDecl",
                    "name": "Packet",
                    "ownedTagDecl": {"id": "0x1", "kind": "RecordDecl"},
                    "type": {"qualType": "Packet", "desugaredQualType": "struct (unnamed at packet.c:2:9)"},
                    "loc": {"line": 5, "col": 3},
                },
                {
                    "kind": "VarDecl",
                    "name": "hex_digits",
                    "storageClass": "static",
                    "type": {"qualType": "const uint8_t [16]", "desugaredQualType": "const unsigned char [16]"},
                    "loc": {"line": 6, "col": 22},
                },
                {
                    "kind": "FunctionDecl",
                    "name": "crc",
                    "loc": {"line": 7, "col": 1},
                    "type": {"qualType": "uint32_t (const uint8_t *, size_t)", "desugaredQualType": "unsigned int (const unsigned char *, unsigned long)"},
                    "inner": [
                        {"kind": "ParmVarDecl", "name": "buf", "type": {"qualType": "const uint8_t *", "desugaredQualType": "const unsigned char *"}},
                        {"kind": "ParmVarDecl", "name": "n", "type": {"qualType": "size_t", "desugaredQualType": "unsigned long"}},
                        {
                            "kind": "CompoundStmt",
                            "inner": [
                                {
                                    "kind": "DeclStmt",
                                    "inner": [
                                        {"kind": "VarDecl", "name": "i", "type": {"qualType": "int"}, "inner": [{"kind": "IntegerLiteral", "value": "0", "type": {"qualType": "int"}}]},
                                        {"kind": "VarDecl", "name": "j", "type": {"qualType": "int"}, "inner": [{"kind": "IntegerLiteral", "value": "1", "type": {"qualType": "int"}}]},
                                    ],
                                },
                                {
                                    "kind": "DeclStmt",
                                    "inner": [{
                                        "kind": "VarDecl",
                                        "name": "p",
                                        "type": {"qualType": "Packet"},
                                        "inner": [{
                                            "kind": "InitListExpr",
                                            "inner": [{
                                                "kind": "DesignatedInitExpr",
                                                "designators": [{"field": {"name": "total"}}],
                                                "inner": [{"kind": "IntegerLiteral", "value": "42", "type": {"qualType": "int"}}],
                                            }],
                                        }],
                                    }],
                                },
                                {
                                    "kind": "ReturnStmt",
                                    "inner": [{"kind": "DeclRefExpr", "referencedDecl": {"name": "i"}}],
                                },
                            ],
                        },
                    ],
                },
            ],
        }
        unit = clang_json_to_pycparser(ast_json, source_file=src)
        self.assertEqual(len(unit.ext), 3)
        self.assertIsInstance(unit.ext[0], c.Typedef)
        self.assertEqual(unit.ext[0].name, "Packet")
        self.assertIsInstance(unit.ext[0].type.type, c.Struct)
        self.assertEqual(kind(unit.ext[0].type.type.decls[0].type), "i64")
        # static const array keeps 'const' in Decl.quals so table() recognizes it
        self.assertEqual(unit.ext[1].name, "hex_digits")
        self.assertIn("const", unit.ext[1].quals)
        # const uint8_t * keeps 'const' on TypeDecl, not PtrDecl
        buf_param = unit.ext[2].decl.type.args.params[0]
        self.assertEqual(buf_param.type.quals, [])
        self.assertEqual(buf_param.type.type.quals, ["const"])
        # size_t preserved (not desugared to unsigned long)
        n_param = unit.ext[2].decl.type.args.params[1]
        self.assertEqual(kind(n_param.type), "u64")
        # Multi-var DeclStmt flattened directly into Compound.block_items
        items = unit.ext[2].body.block_items
        self.assertEqual([d.name for d in items[:2]], ["i", "j"])
        # DesignatedInitExpr -> NamedInitializer
        init_item = items[2].init.exprs[0]
        self.assertIsInstance(init_item, c.NamedInitializer)
        self.assertEqual(init_item.name[0].name, "total")

        # Real `long` must still be rejected by types.kind
        long_ty, _ = _parse_type("long", "x", unit.ext[2].coord)
        with self.assertRaisesRegex(ValueError, "declarator or type"):
            kind(long_ty)

    def test_string_literal_binary_escapes_and_goto_label_id(self):
        src = "/project/bytes.c"
        ast_json = {
            "kind": "TranslationUnitDecl",
            "inner": [{
                "kind": "FunctionDecl",
                "name": "g",
                "loc": {"file": src, "line": 2, "col": 1},
                "type": {"qualType": "int ()"},
                "inner": [{
                    "kind": "CompoundStmt",
                    "inner": [
                        {"kind": "DeclStmt", "inner": [{
                            "kind": "VarDecl", "name": "s", "type": {"qualType": "const char *"},
                            "inner": [{"kind": "StringLiteral", "value": "\x00\xffab"}],
                        }]},
                        {"kind": "GotoStmt", "labelDeclId": "0xL1"},
                        {"kind": "LabelStmt", "name": "done", "declId": "0xL1", "inner": [{"kind": "ReturnStmt", "inner": [{"kind": "IntegerLiteral", "value": "0", "type": {"qualType": "int"}}]}]},
                    ],
                }],
            }],
        }
        unit = clang_json_to_pycparser(ast_json, source_file=src)
        items = unit.ext[0].body.block_items
        self.assertEqual(literal(items[0].init), b"\x00\xffab")
        self.assertEqual(items[1].name, "done")

    def test_goto_target_label_decl_id_and_typedef_anon_struct_desugared(self):
        src = "/project/unit.c"
        ast_json = {
            "kind": "TranslationUnitDecl",
            "inner": [
                {
                    "kind": "RecordDecl", "id": "0xr1", "tagUsed": "struct", "completeDefinition": True,
                    "loc": {"file": src, "line": 5, "col": 9},
                    "inner": [{"kind": "FieldDecl", "name": "mean", "type": {"qualType": "double"}}],
                },
                {
                    "kind": "TypedefDecl", "id": "0xt1", "name": "Stats",
                    "type": {"qualType": "struct Stats", "desugaredQualType": "struct Stats"},
                },
                {
                    "kind": "FunctionDecl", "name": "main", "type": {"qualType": "int ()"},
                    "inner": [{
                        "kind": "CompoundStmt",
                        "inner": [
                            {"kind": "GotoStmt", "targetLabelDeclId": "0xl1"},
                            {
                                "kind": "LabelStmt", "name": "found", "declId": "0xl1",
                                "inner": [{"kind": "ReturnStmt", "inner": [{"kind": "IntegerLiteral", "value": "0", "type": {"qualType": "int"}}]}],
                            },
                        ],
                    }],
                },
            ],
        }
        unit = clang_json_to_pycparser(ast_json, source_file=src)
        self.assertEqual(len(unit.ext), 2)
        self.assertIsInstance(unit.ext[0], c.Typedef)
        self.assertEqual(unit.ext[0].name, "Stats")
        self.assertEqual(unit.ext[1].body.block_items[0].name, "found")

    def test_escaping_include_validation_and_error_formatting(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "src"
            root.mkdir()
            (Path(tmp) / "external.h").write_text("int outside(void);\n", encoding="utf-8")
            (root / "local.h").write_text("int inside(void);\n", encoding="utf-8")
            ok_c = root / "ok.c"
            ok_c.write_text('#include "local.h"\n// #include "../external.h"\nint f(void){return 1;}\n', encoding="utf-8")
            _validate_local_includes(ok_c, [root])
            bad_c = root / "bad.c"
            bad_c.write_text('#include "../external.h"\nint f(void){return 1;}\n', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "include"):
                _validate_local_includes(bad_c, [root])

            sys_c = root / "sys.c"
            sys_c.write_text("#include <unknown.h>\nint f(void){return 1;}\n", encoding="utf-8")
            self.assertIn("system header", _format_clang_error(sys_c, "fatal error: 'unknown.h' file not found"))
            self.assertIn("unsupported call", _format_clang_error(ok_c, "error: call to undeclared function 'external'"))
            self.assertIn("duplicate function", _format_clang_error(ok_c, "error: redefinition of 'f'"))
            self.assertIn("incompatible declaration", _format_clang_error(ok_c, "error: conflicting types for 'f'"))
            self.assertIn("return type", _format_clang_error(ok_c, "error: non-void function 'f' should return a value [-Wreturn-type]"))

            with patch("compiler_pipeline.c_rust.clang_frontend.shutil.which", return_value="/usr/bin/clang"):
                with self.assertRaisesRegex(ValueError, "include"):
                    parse_c_with_clang(bad_c, include_dirs=[root])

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

"""Tests for compiler_pipeline.cpp_csharp.clang_frontend (Clang JSON AST -> C#)."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from compiler_pipeline.cpp_csharp import (
    RUNTIME,
    USINGS,
    migrate,
    resolve_frontend,
    to_csharp,
)
from compiler_pipeline.cpp_csharp.clang_frontend import (
    BUILTIN_FRONTEND_LABEL,
    CLANG_FRONTEND_LABEL,
    clang_json_to_ast,
    load_compile_commands,
    parse_cpp_with_clang,
)
from compiler_pipeline.cpp_csharp.cli import main as cli_main
from compiler_pipeline.cpp_csharp.lower import Translator
from compiler_pipeline.cpp_csharp.parser import Unsupported
from compiler_pipeline.routes.roslyn_toolchain import (
    dotnet_reference_dlls,
    find_csc,
    find_dotnet_roslyn,
    find_framework_csc,
    run_managed_cmd,
    write_runtimeconfig,
)

GXX = shutil.which("g++")
CSC = find_csc()
CAN_RUN_BOTH = bool(GXX and CSC)


def _compile_and_compare(cpp_source: str, ast_json: dict, work: Path, stem: str) -> tuple[tuple[int, bytes], tuple[int, bytes]]:
    src = work / f"{stem}.cpp"
    src.write_text(cpp_source, encoding="utf-8")
    items = clang_json_to_ast(ast_json, source_file=str(src))
    cs_body = Translator(items, library=False).translate()
    cs_file = work / f"{stem}.cs"
    cs_file.write_text(f"{USINGS}\n{cs_body}\n{RUNTIME.read_text(encoding='utf-8')}", encoding="utf-8")
    cpp_exe = work / f"{stem}_cpp.exe"
    subprocess.run([GXX, "-std=c++17", str(src), "-o", str(cpp_exe)], check=True, capture_output=True, timeout=60)
    dn = None if os.environ.get("UMIG_CSC") else find_dotnet_roslyn()
    if dn is not None:
        dotnet_exe, roslyn_dir, tfm, ref_dir = dn
        cs_out = work / f"{stem}_cs.dll"
        refs = [f"-r:{dll}" for dll in dotnet_reference_dlls(ref_dir)]
        built = subprocess.run(
            [dotnet_exe, str(roslyn_dir / "csc.dll"), "-nologo", "-langversion:latest", "-warn:0",
             "-target:exe", *refs, f"-out:{cs_out}", str(cs_file)],
            capture_output=True, text=True, timeout=60,
        )
        if built.returncode:
            raise AssertionError(f"csc failed:\n{built.stdout}\n{built.stderr}")
        write_runtimeconfig(cs_out.with_suffix(".runtimeconfig.json"), tfm)
        cs_cmd = run_managed_cmd(cs_out, dotnet_exe=dotnet_exe)
    else:
        fw = find_framework_csc()
        if not fw:
            raise AssertionError("no Roslyn compiler found")
        cs_out = work / f"{stem}_cs.exe"
        built = subprocess.run(
            [*fw, "-nologo", "-noconfig", "-langversion:latest", "-warn:0",
             "-r:System.dll", "-r:System.Core.dll", f"-out:{cs_out}", str(cs_file)],
            capture_output=True, text=True, timeout=60,
        )
        if built.returncode:
            raise AssertionError(f"csc failed:\n{built.stdout}\n{built.stderr}")
        cs_cmd = [str(cs_out)]
    want = subprocess.run([str(cpp_exe)], capture_output=True, timeout=30)
    got = subprocess.run(cs_cmd, capture_output=True, timeout=30)
    return (want.returncode, want.stdout.replace(b"\r\n", b"\n")), (got.returncode, got.stdout.replace(b"\r\n", b"\n"))


class CppClangFrontendTests(unittest.TestCase):
    def test_load_compile_commands_arguments_and_command(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            inc = root / "include"
            inc.mkdir()
            src_a = root / "a.cpp"
            src_b = root / "b.cpp"
            cc = root / "compile_commands.json"
            cc.write_text(
                json.dumps([
                    {
                        "directory": str(root),
                        "file": "a.cpp",
                        "arguments": ["clang++", "-std=c++17", "-Iinclude", "-DSCALE=3", "-c", "a.cpp"],
                    },
                    {
                        "directory": str(root),
                        "file": str(src_b),
                        "command": "clang++ -std=c++17 -I include -D OFFSET=7 -UOLD -c b.cpp",
                    },
                ]),
                encoding="utf-8",
            )
            parsed = load_compile_commands(cc)
            self.assertIn(f"-I{inc.resolve()}", parsed[src_a.resolve()])
            self.assertIn("-DSCALE=3", parsed[src_a.resolve()])
            self.assertIn(f"-I{inc.resolve()}", parsed[src_b.resolve()])
            self.assertIn("-DOFFSET=7", parsed[src_b.resolve()])
            self.assertIn("-UOLD", parsed[src_b.resolve()])

    def test_frontend_resolution_and_no_silent_fallback_on_refusal(self):
        with patch("compiler_pipeline.cpp_csharp.find_clangxx", return_value="/usr/bin/clang++"):
            self.assertEqual(resolve_frontend("auto"), "builtin")
            self.assertEqual(resolve_frontend("builtin"), "builtin")
        with patch("compiler_pipeline.cpp_csharp.find_clangxx", return_value=None):
            self.assertEqual(resolve_frontend("auto"), "builtin")
            self.assertEqual(resolve_frontend("clang"), "clang")
        with self.assertRaises(ValueError):
            resolve_frontend("bogus")

        # A frontend that was asked for by name is the only one tried: its refusal MUST propagate!
        with TemporaryDirectory() as tmp:
            src = Path(tmp) / "refuse.cpp"
            src.write_text("int main() { return 0; }\n", encoding="utf-8")
            with (
                patch("compiler_pipeline.cpp_csharp.find_clangxx", return_value="/usr/bin/clang++"),
                patch(
                    "compiler_pipeline.cpp_csharp.parse_cpp_with_clang",
                    side_effect=Unsupported("refuse.cpp:1:1: reinterpret_cast is not supported"),
                ),
            ):
                with self.assertRaisesRegex(Unsupported, "reinterpret_cast is not supported"):
                    to_csharp([src], "csharp", False, [], frontend="clang")
                # auto needs clang only for what the builtin parser refuses, whose reason it then gives
                self.assertIn("Main", to_csharp([src], "csharp", False, [], frontend="auto"))
                with patch("compiler_pipeline.cpp_csharp.parse", side_effect=Unsupported("refuse.cpp:1:1: builtin says no")):
                    with self.assertRaisesRegex(Unsupported, "builtin says no"):
                        to_csharp([src], "csharp", False, [], frontend="auto")

        # Under --frontend clang without clang++ installed, fail loudly.
        with TemporaryDirectory() as tmp:
            src = Path(tmp) / "ok.cpp"
            src.write_text("int main() { return 0; }\n", encoding="utf-8")
            with patch("compiler_pipeline.cpp_csharp.clang_frontend.find_clangxx", return_value=None):
                with self.assertRaisesRegex(ValueError, "clang\\+\\+ is not installed"):
                    parse_cpp_with_clang([src])

    def test_semantic_refusals_in_clang_json(self):
        for label, node, expected in (
            ("union", {"kind": "CXXRecordDecl", "tagUsed": "union", "name": "U", "completeDefinition": True}, "unions"),
            ("goto", {
                "kind": "FunctionDecl", "name": "f", "type": {"qualType": "int ()"},
                "inner": [{"kind": "CompoundStmt", "inner": [{"kind": "GotoStmt"}]}],
            }, "goto"),
            ("reinterpret_cast", {
                "kind": "FunctionDecl", "name": "f", "type": {"qualType": "int ()"},
                "inner": [{"kind": "CompoundStmt", "inner": [{
                    "kind": "ReturnStmt",
                    "inner": [{"kind": "CXXReinterpretCastExpr", "type": {"qualType": "int"}, "inner": [{"kind": "IntegerLiteral", "value": "0", "type": {"qualType": "int"}}]}],
                }]}],
            }, "reinterpret_cast"),
            ("specialization", {"kind": "ClassTemplateSpecializationDecl", "name": "Box"}, "specialization"),
            ("variadic_template", {
                "kind": "FunctionTemplateDecl", "name": "f",
                "inner": [
                    {"kind": "TemplateTypeParmDecl", "name": "Ts", "isParameterPack": True},
                    {"kind": "FunctionDecl", "name": "f", "type": {"qualType": "int ()"}},
                ],
            }, "variadic"),
        ):
            with self.subTest(label):
                with self.assertRaisesRegex(Unsupported, expected):
                    clang_json_to_ast({"kind": "TranslationUnitDecl", "inner": [node]}, source_file="bad.cpp")

    def test_invalid_root_rejected(self):
        with self.assertRaises(ValueError):
            clang_json_to_ast({"kind": "NotATU"})

    def test_default_init_implicit_value_init_and_delta_locations(self):
        # Line 1: #include <bits/stdc++.h>; line 2: invalid goto / reinterpret_cast
        ast_delta = {
            "kind": "TranslationUnitDecl",
            "inner": [
                {
                    "kind": "FunctionDecl",
                    "name": "sys_fn",
                    "isImplicit": True,
                    "loc": {"file": "/usr/include/stdio.h", "line": 42, "col": 1},
                    "type": {"qualType": "int ()"},
                },
                {
                    "kind": "FunctionDecl",
                    "name": "f",
                    "loc": {"file": "/tmp/bad.cpp", "line": 2, "col": 1},
                    "type": {"qualType": "int ()"},
                    "inner": [{
                        "kind": "CompoundStmt",
                        "loc": {"col": 9},
                        "inner": [{"kind": "GotoStmt", "loc": {"col": 11}}],
                    }],
                },
            ],
        }
        with self.assertRaisesRegex(Unsupported, r"bad\.cpp:2:\d+: .*goto"):
            clang_json_to_ast(ast_delta, source_file="/tmp/bad.cpp")

        # CXXDefaultInitExpr in CXXCtorInitializer and ImplicitValueInitExpr in InitListExpr
        ast_init = {
            "kind": "TranslationUnitDecl",
            "inner": [
                {
                    "kind": "CXXRecordDecl",
                    "tagUsed": "class",
                    "name": "Account",
                    "completeDefinition": True,
                    "loc": {"file": "/tmp/bank.cpp", "line": 3, "col": 1},
                    "inner": [
                        {
                            "kind": "FieldDecl",
                            "name": "balance_",
                            "type": {"qualType": "int"},
                            "inner": [{"kind": "IntegerLiteral", "value": "0", "type": {"qualType": "int"}}],
                        },
                        {
                            "kind": "CXXConstructorDecl",
                            "name": "Account",
                            "inner": [
                                {
                                    "kind": "CXXCtorInitializer",
                                    "anyInit": {"name": "balance_"},
                                    "inner": [{"kind": "CXXDefaultInitExpr", "type": {"qualType": "int"}}],
                                },
                                {"kind": "CompoundStmt", "inner": []},
                            ],
                        },
                    ],
                },
                {
                    "kind": "FunctionDecl",
                    "name": "main",
                    "type": {"qualType": "int ()"},
                    "inner": [{
                        "kind": "CompoundStmt",
                        "inner": [
                            {
                                "kind": "DeclStmt",
                                "inner": [{
                                    "kind": "VarDecl",
                                    "name": "hist",
                                    "init": "list",
                                    "type": {"qualType": "std::array<int, 6>"},
                                    "inner": [{
                                        "kind": "InitListExpr",
                                        "inner": [{"kind": "ImplicitValueInitExpr", "type": {"qualType": "int [6]"}}],
                                    }],
                                }],
                            },
                            {
                                "kind": "DeclStmt",
                                "inner": [{
                                    "kind": "VarDecl",
                                    "name": "z",
                                    "type": {"qualType": "int"},
                                    "inner": [{"kind": "ImplicitValueInitExpr", "type": {"qualType": "int"}}],
                                }],
                            },
                            {
                                "kind": "ReturnStmt",
                                "inner": [{"kind": "DeclRefExpr", "referencedDecl": {"name": "z"}}],
                            },
                        ],
                    }],
                },
            ],
        }
        items = clang_json_to_ast(ast_init, source_file="/tmp/bank.cpp")
        # Translate through Translator to verify no duplicate/unknown meminit issues
        cs = Translator(items, library=False).translate()
        self.assertIn("class Account", cs)
        self.assertIn("hist", cs)

    def test_local_header_class_visible_and_deduplicated_across_tus(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            hdr = root / "shape.hpp"
            shape_cpp = root / "shape.cpp"
            main_cpp = root / "main.cpp"
            shape_class = {
                "kind": "CXXRecordDecl",
                "id": "0xS1",
                "tagUsed": "class",
                "name": "Shape",
                "completeDefinition": True,
                "loc": {"file": str(hdr), "line": 2, "col": 7},
                "inner": [
                    {"kind": "FieldDecl", "name": "n_", "type": {"qualType": "int"}},
                    {
                        "kind": "CXXConstructorDecl",
                        "name": "Shape",
                        "id": "0xC1",
                        "inner": [{"kind": "ParmVarDecl", "name": "n", "type": {"qualType": "int"}}],
                    },
                    {
                        "kind": "CXXMethodDecl",
                        "name": "val",
                        "id": "0xM1",
                        "type": {"qualType": "int () const"},
                    },
                ],
            }
            tu_shape = {
                "kind": "TranslationUnitDecl",
                "inner": [
                    {"kind": "FunctionDecl", "name": "printf", "loc": {"file": "/usr/include/stdio.h", "line": 1}, "type": {"qualType": "int (const char *)"}},
                    shape_class,
                    {
                        "kind": "CXXConstructorDecl",
                        "name": "Shape",
                        "parentDeclContextId": "0xS1",
                        "loc": {"file": str(shape_cpp), "line": 2, "col": 8},
                        "inner": [
                            {"kind": "ParmVarDecl", "name": "n", "type": {"qualType": "int"}},
                            {"kind": "CXXCtorInitializer", "anyInit": {"name": "n_"}, "inner": [{"kind": "DeclRefExpr", "referencedDecl": {"name": "n"}}]},
                            {"kind": "CompoundStmt", "inner": []},
                        ],
                    },
                    {
                        "kind": "CXXMethodDecl",
                        "name": "val",
                        "parentDeclContextId": "0xS1",
                        "type": {"qualType": "int () const"},
                        "loc": {"file": str(shape_cpp), "line": 3, "col": 12},
                        "inner": [{
                            "kind": "CompoundStmt",
                            "inner": [{"kind": "ReturnStmt", "inner": [{"kind": "MemberExpr", "name": "n_", "isArrow": True, "inner": [{"kind": "CXXThisExpr"}]}]}],
                        }],
                    },
                ],
            }
            tu_main = {
                "kind": "TranslationUnitDecl",
                "inner": [
                    shape_class,
                    {
                        "kind": "FunctionDecl",
                        "name": "main",
                        "type": {"qualType": "int ()"},
                        "loc": {"file": str(main_cpp), "line": 2, "col": 5},
                        "inner": [{
                            "kind": "CompoundStmt",
                            "inner": [{"kind": "ReturnStmt", "inner": [{"kind": "IntegerLiteral", "value": "0", "type": {"qualType": "int"}}]}],
                        }],
                    },
                ],
            }
            seen: set[tuple] = set()
            items = clang_json_to_ast(tu_main, source_file=str(main_cpp), local_dirs=[root], seen_header_decls=seen)
            items.extend(clang_json_to_ast(tu_shape, source_file=str(shape_cpp), local_dirs=[root], seen_header_decls=seen))
            # Class Shape must be emitted exactly once, system printf excluded
            self.assertEqual(sum(1 for it in items if it.kind == "class" and it.name == "Shape"), 1)
            self.assertFalse(any(it.kind == "func" and it.name == "printf" for it in items))
            cs = Translator(items, library=False).translate()
            self.assertIn("class Shape", cs)

    @unittest.skipUnless(CAN_RUN_BOTH, "requires g++ and Roslyn csc")
    def test_namespaces_aliases_overloads_templates_and_macros_match_gxx(self):
        """Convert Clang-style resolved C++17 AST JSON covering nested namespaces,
        using aliases, overloads, templated struct methods, enums, and macro expansions,
        lower to C#, compile with Roslyn, and assert exact match against g++."""
        cpp_source = """
#include <iostream>
#define SCALE(x) ((x) * 3)
namespace outer {
namespace inner {
using I = int;
enum class Mode { Add = 1, Mul = 2 };
template <typename T>
struct Box {
    T val;
    T apply(T k, Mode m) const {
        return m == Mode::Add ? (val + k) : (val * k);
    }
};
I combine(I a, I b) { return a + b; }
I combine(I a, I b, I c) { return a + b + c; }
}
}
int main() {
    outer::inner::Box<outer::inner::I> b{SCALE(4)};
    int r1 = b.apply(5, outer::inner::Mode::Add);
    int r2 = b.apply(2, outer::inner::Mode::Mul);
    int r3 = outer::inner::combine(r1, r2);
    int r4 = outer::inner::combine(1, 2, 3);
    return (r3 + r4) % 100;
}
""".lstrip()
        src = "sample.cpp"
        ast_json = {
            "kind": "TranslationUnitDecl",
            "inner": [
                # Filtered system header declaration
                {
                    "kind": "FunctionDecl",
                    "name": "printf",
                    "loc": {"file": "/usr/include/stdio.h", "line": 1},
                    "type": {"qualType": "int (const char *)"},
                },
                {
                    "kind": "NamespaceDecl",
                    "name": "outer",
                    "loc": {"file": src, "line": 3},
                    "inner": [{
                        "kind": "NamespaceDecl",
                        "name": "inner",
                        "loc": {"file": src, "line": 4},
                        "inner": [
                            {"kind": "TypeAliasDecl", "name": "I", "type": {"qualType": "int"}, "loc": {"line": 5}},
                            {
                                "kind": "EnumDecl",
                                "name": "Mode",
                                "scopedEnumTag": "class",
                                "loc": {"line": 6},
                                "inner": [
                                    {"kind": "EnumConstantDecl", "name": "Add", "loc": {"line": 6}, "inner": [{"kind": "IntegerLiteral", "value": "1", "type": {"qualType": "int"}}]},
                                    {"kind": "EnumConstantDecl", "name": "Mul", "loc": {"line": 6}, "inner": [{"kind": "IntegerLiteral", "value": "2", "type": {"qualType": "int"}}]},
                                ],
                            },
                            {
                                "kind": "ClassTemplateDecl",
                                "name": "Box",
                                "loc": {"line": 7},
                                "inner": [
                                    {"kind": "TemplateTypeParmDecl", "name": "T", "loc": {"line": 7}},
                                    {
                                        "kind": "CXXRecordDecl",
                                        "tagUsed": "struct",
                                        "name": "Box",
                                        "completeDefinition": True,
                                        "loc": {"line": 8},
                                        "inner": [
                                            {"kind": "FieldDecl", "name": "val", "type": {"qualType": "T"}, "loc": {"line": 9}},
                                            {
                                                "kind": "CXXMethodDecl",
                                                "name": "apply",
                                                "type": {"qualType": "T (T, Mode) const"},
                                                "loc": {"line": 10},
                                                "inner": [
                                                    {"kind": "ParmVarDecl", "name": "k", "type": {"qualType": "T"}, "loc": {"line": 10}},
                                                    {"kind": "ParmVarDecl", "name": "m", "type": {"qualType": "Mode"}, "loc": {"line": 10}},
                                                    {
                                                        "kind": "CompoundStmt",
                                                        "loc": {"line": 10},
                                                        "inner": [{
                                                            "kind": "ReturnStmt",
                                                            "loc": {"line": 11},
                                                            "inner": [{
                                                                "kind": "ConditionalOperator",
                                                                "type": {"qualType": "T"},
                                                                "inner": [
                                                                    {
                                                                        "kind": "BinaryOperator",
                                                                        "opcode": "==",
                                                                        "inner": [
                                                                            {"kind": "DeclRefExpr", "referencedDecl": {"name": "m"}},
                                                                            {"kind": "DeclRefExpr", "qualifier": "Mode::", "referencedDecl": {"name": "Add"}},
                                                                        ],
                                                                    },
                                                                    {
                                                                        "kind": "ParenExpr",
                                                                        "inner": [{
                                                                            "kind": "BinaryOperator",
                                                                            "opcode": "+",
                                                                            "inner": [
                                                                                {"kind": "MemberExpr", "name": "val", "isArrow": True, "inner": [{"kind": "CXXThisExpr"}]},
                                                                                {"kind": "DeclRefExpr", "referencedDecl": {"name": "k"}},
                                                                            ],
                                                                        }],
                                                                    },
                                                                    {
                                                                        "kind": "ParenExpr",
                                                                        "inner": [{
                                                                            "kind": "BinaryOperator",
                                                                            "opcode": "*",
                                                                            "inner": [
                                                                                {"kind": "MemberExpr", "name": "val", "isArrow": True, "inner": [{"kind": "CXXThisExpr"}]},
                                                                                {"kind": "DeclRefExpr", "referencedDecl": {"name": "k"}},
                                                                            ],
                                                                        }],
                                                                    },
                                                                ],
                                                            }],
                                                        }],
                                                    },
                                                ],
                                            },
                                        ],
                                    },
                                ],
                            },
                            {
                                "kind": "FunctionDecl",
                                "name": "combine",
                                "id": "fn_combine_2",
                                "type": {"qualType": "int (int, int)"},
                                "loc": {"line": 14},
                                "inner": [
                                    {"kind": "ParmVarDecl", "name": "a", "type": {"qualType": "int"}},
                                    {"kind": "ParmVarDecl", "name": "b", "type": {"qualType": "int"}},
                                    {"kind": "CompoundStmt", "inner": [{
                                        "kind": "ReturnStmt",
                                        "inner": [{
                                            "kind": "BinaryOperator", "opcode": "+",
                                            "inner": [
                                                {"kind": "DeclRefExpr", "referencedDecl": {"name": "a"}},
                                                {"kind": "DeclRefExpr", "referencedDecl": {"name": "b"}},
                                            ],
                                        }],
                                    }]},
                                ],
                            },
                            {
                                "kind": "FunctionDecl",
                                "name": "combine",
                                "id": "fn_combine_3",
                                "type": {"qualType": "int (int, int, int)"},
                                "loc": {"line": 15},
                                "inner": [
                                    {"kind": "ParmVarDecl", "name": "a", "type": {"qualType": "int"}},
                                    {"kind": "ParmVarDecl", "name": "b", "type": {"qualType": "int"}},
                                    {"kind": "ParmVarDecl", "name": "c", "type": {"qualType": "int"}},
                                    {"kind": "CompoundStmt", "inner": [{
                                        "kind": "ReturnStmt",
                                        "inner": [{
                                            "kind": "BinaryOperator", "opcode": "+",
                                            "inner": [
                                                {
                                                    "kind": "BinaryOperator", "opcode": "+",
                                                    "inner": [
                                                        {"kind": "DeclRefExpr", "referencedDecl": {"name": "a"}},
                                                        {"kind": "DeclRefExpr", "referencedDecl": {"name": "b"}},
                                                    ],
                                                },
                                                {"kind": "DeclRefExpr", "referencedDecl": {"name": "c"}},
                                            ],
                                        }],
                                    }]},
                                ],
                            },
                        ],
                    }],
                },
                {
                    "kind": "FunctionDecl",
                    "name": "main",
                    "type": {"qualType": "int ()"},
                    "loc": {"file": src, "line": 18},
                    "inner": [{
                        "kind": "CompoundStmt",
                        "loc": {"line": 18},
                        "inner": [
                            {
                                "kind": "DeclStmt",
                                "inner": [{
                                    "kind": "VarDecl",
                                    "name": "b",
                                    "init": "list",
                                    "type": {"qualType": "outer::inner::Box<outer::inner::I>"},
                                    "loc": {"line": 19},
                                    "inner": [{
                                        "kind": "InitListExpr",
                                        "inner": [{
                                            # Macro-expanded SCALE(4) -> ((4) * 3) with expansionLoc
                                            "kind": "ParenExpr",
                                            "loc": {"expansionLoc": {"file": src, "line": 19, "col": 44}},
                                            "inner": [{
                                                "kind": "BinaryOperator",
                                                "opcode": "*",
                                                "inner": [
                                                    {"kind": "IntegerLiteral", "value": "4", "type": {"qualType": "int"}},
                                                    {"kind": "IntegerLiteral", "value": "3", "type": {"qualType": "int"}},
                                                ],
                                            }],
                                        }],
                                    }],
                                }],
                            },
                            {
                                "kind": "DeclStmt",
                                "inner": [{
                                    "kind": "VarDecl", "name": "r1", "type": {"qualType": "int"},
                                    "inner": [{
                                        "kind": "CXXMemberCallExpr",
                                        "inner": [
                                            {"kind": "MemberExpr", "name": "apply", "isArrow": False, "inner": [{"kind": "DeclRefExpr", "referencedDecl": {"name": "b"}}]},
                                            {"kind": "IntegerLiteral", "value": "5", "type": {"qualType": "int"}},
                                            {"kind": "DeclRefExpr", "qualifier": "outer::inner::Mode::", "referencedDecl": {"name": "Add"}},
                                        ],
                                    }],
                                }],
                            },
                            {
                                "kind": "DeclStmt",
                                "inner": [{
                                    "kind": "VarDecl", "name": "r2", "type": {"qualType": "int"},
                                    "inner": [{
                                        "kind": "CXXMemberCallExpr",
                                        "inner": [
                                            {"kind": "MemberExpr", "name": "apply", "isArrow": False, "inner": [{"kind": "DeclRefExpr", "referencedDecl": {"name": "b"}}]},
                                            {"kind": "IntegerLiteral", "value": "2", "type": {"qualType": "int"}},
                                            {"kind": "DeclRefExpr", "qualifier": "outer::inner::Mode::", "referencedDecl": {"name": "Mul"}},
                                        ],
                                    }],
                                }],
                            },
                            {
                                "kind": "DeclStmt",
                                "inner": [{
                                    "kind": "VarDecl", "name": "r3", "type": {"qualType": "int"},
                                    "inner": [{
                                        "kind": "CallExpr",
                                        "inner": [
                                            {"kind": "DeclRefExpr", "referencedDecl": {"id": "fn_combine_2", "name": "combine"}},
                                            {"kind": "DeclRefExpr", "referencedDecl": {"name": "r1"}},
                                            {"kind": "DeclRefExpr", "referencedDecl": {"name": "r2"}},
                                        ],
                                    }],
                                }],
                            },
                            {
                                "kind": "DeclStmt",
                                "inner": [{
                                    "kind": "VarDecl", "name": "r4", "type": {"qualType": "int"},
                                    "inner": [{
                                        "kind": "CallExpr",
                                        "inner": [
                                            {"kind": "DeclRefExpr", "referencedDecl": {"id": "fn_combine_3", "name": "combine"}},
                                            {"kind": "IntegerLiteral", "value": "1", "type": {"qualType": "int"}},
                                            {"kind": "IntegerLiteral", "value": "2", "type": {"qualType": "int"}},
                                            {"kind": "IntegerLiteral", "value": "3", "type": {"qualType": "int"}},
                                        ],
                                    }],
                                }],
                            },
                            {
                                "kind": "ReturnStmt",
                                "inner": [{
                                    "kind": "BinaryOperator", "opcode": "%",
                                    "inner": [
                                        {
                                            "kind": "ParenExpr",
                                            "inner": [{
                                                "kind": "BinaryOperator", "opcode": "+",
                                                "inner": [
                                                    {"kind": "DeclRefExpr", "referencedDecl": {"name": "r3"}},
                                                    {"kind": "DeclRefExpr", "referencedDecl": {"name": "r4"}},
                                                ],
                                            }],
                                        },
                                        {"kind": "IntegerLiteral", "value": "100", "type": {"qualType": "int"}},
                                    ],
                                }],
                            },
                        ],
                    }],
                },
            ],
        }
        with TemporaryDirectory() as tmp:
            want, got = _compile_and_compare(cpp_source, ast_json, Path(tmp), "sample")
            self.assertEqual(want, (47, b""))
            self.assertEqual(got, want)

    def test_migrate_and_cli_record_clang_frontend_label(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "prog.cpp"
            src.write_text("int main() { return 0; }\n", encoding="utf-8")
            fake_tu = [{
                "kind": "FunctionDecl",
                "name": "main",
                "type": {"qualType": "int ()"},
                "loc": {"file": str(src), "line": 1},
                "inner": [{"kind": "CompoundStmt", "inner": [{"kind": "ReturnStmt", "inner": [{"kind": "IntegerLiteral", "value": "0", "type": {"qualType": "int"}}]}]}],
            }]
            fake_items = clang_json_to_ast({"kind": "TranslationUnitDecl", "inner": fake_tu}, source_file=str(src))
            with (
                patch("compiler_pipeline.cpp_csharp.find_clangxx", return_value="/usr/bin/clang++"),
                patch("compiler_pipeline.cpp_csharp.parse_cpp_with_clang", return_value=fake_items),
            ):
                rep = migrate([src], root / "out", frontend="clang", build=False)
                self.assertEqual(rep["frontend"], CLANG_FRONTEND_LABEL)
                self.assertEqual(cli_main([str(src), "--out", str(root / "out2"), "--frontend", "auto", "--no-build"]), 0)
                rep2 = json.loads((root / "out2" / "report.json").read_text(encoding="utf-8"))
                self.assertEqual(rep2["frontend"], BUILTIN_FRONTEND_LABEL)
                with patch("compiler_pipeline.cpp_csharp.parse", side_effect=Unsupported("no")):
                    rep3 = migrate([src], root / "out3", build=False)
                self.assertEqual(rep3["frontend"], CLANG_FRONTEND_LABEL)

    @unittest.skipUnless(shutil.which("clang++") and CAN_RUN_BOTH, "requires clang++, g++, and Roslyn csc")
    def test_live_clangxx_complex_cpp17_matches_gxx(self):
        cpp_source = """
namespace math {
using Num = int;
template <typename T>
struct Accum {
    T total;
    void add(T v) { total = total + v; }
};
Num sum(Num a, Num b) { return a + b; }
Num sum(Num a, Num b, Num c) { return a + b + c; }
}
#define DOUBLE_IT(x) ((x) + (x))
int main() {
    math::Accum<math::Num> acc{0};
    acc.add(DOUBLE_IT(math::sum(2, 3)));
    acc.add(math::sum(1, 2, 4));
    return acc.total;
}
""".lstrip()
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "live.cpp"
            src.write_text(cpp_source, encoding="utf-8")
            rep = migrate([src], root / "out", frontend="clang", compare=True, trusted=True)
            self.assertEqual(rep["status"], "tested-only")
            self.assertEqual(rep["frontend"], CLANG_FRONTEND_LABEL)
            self.assertTrue(rep["comparison"]["matched"])

    def test_compile_commands_preserves_windows_backslashes_and_strips_quotes(self):
        from compiler_pipeline.cpp_csharp.clang_frontend import _split_command, load_compile_commands

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "src" / "main.cpp"
            src.parent.mkdir(parents=True)
            src.write_text("int main() { return 0; }\n", encoding="utf-8")
            inc_dir = root / "third_party" / "include"
            inc_dir.mkdir(parents=True)
            inc_spaced = root / "dir with spaces" / "inc"
            inc_spaced.mkdir(parents=True)
            cdb = root / "compile_commands.json"
            cdb.write_text(
                json.dumps([{
                    "directory": str(root),
                    "file": str(src),
                    "command": f'clang++ -std=c++17 -I"{inc_dir}" -I "{inc_spaced}" -DFOO="bar" -c "{src}"',
                }]),
                encoding="utf-8",
            )
            # Test Windows-style backslash preservation directly without breaking pathlib.Path on POSIX.
            win_cmd = r'clang++ -I"C:\third_party\include" -I "C:\dir with spaces\inc" -DFOO="bar" -c "C:\src\main.cpp"'
            self.assertEqual(
                _split_command(win_cmd, posix=False),
                [
                    "clang++",
                    r'-I"C:\third_party\include"',
                    "-I",
                    r"C:\dir with spaces\inc",
                    '-DFOO="bar"',
                    "-c",
                    r"C:\src\main.cpp",
                ],
            )
            with patch(
                "compiler_pipeline.cpp_csharp.clang_frontend._split_command",
                side_effect=lambda cmd: _split_command(cmd, posix=False),
            ):
                mapping = load_compile_commands(cdb)
            flags = mapping[src.resolve()]
            self.assertIn(f"-I{inc_dir.resolve()}", flags)
            self.assertIn(f"-I{inc_spaced.resolve()}", flags)
            self.assertTrue(any(f.startswith("-DFOO=") for f in flags))

    def test_virtual_call_from_ctor_and_object_slicing_refused(self):
        # Clang emits an implicit CXXThisExpr MemberExpr for unqualified virtual calls inside a ctor.
        ast_virt = {
            "kind": "TranslationUnitDecl",
            "inner": [
                {
                    "kind": "CXXRecordDecl", "tagUsed": "struct", "name": "A", "completeDefinition": True,
                    "loc": {"file": "/tmp/bad.cpp", "line": 2, "col": 1},
                    "inner": [
                        {
                            "kind": "CXXConstructorDecl", "name": "A",
                            "type": {"qualType": "void ()"},
                            "inner": [{
                                "kind": "CompoundStmt",
                                "inner": [{
                                    "kind": "CXXMemberCallExpr",
                                    "type": {"qualType": "void"},
                                    "inner": [{
                                        "kind": "MemberExpr", "name": "f", "isArrow": True,
                                        "inner": [{"kind": "CXXThisExpr", "isImplicit": True, "type": {"qualType": "A *"}}],
                                    }],
                                }],
                            }],
                        },
                        {
                            "kind": "CXXMethodDecl", "name": "f", "virtual": True,
                            "type": {"qualType": "void ()"},
                            "inner": [{"kind": "CompoundStmt", "inner": []}],
                        },
                    ],
                },
                {
                    "kind": "CXXRecordDecl", "tagUsed": "struct", "name": "B", "completeDefinition": True,
                    "bases": [{"type": {"qualType": "A"}}],
                    "inner": [{
                        "kind": "CXXMethodDecl", "name": "f",
                        "type": {"qualType": "void ()"},
                        "inner": [{"kind": "OverrideAttr"}, {"kind": "CompoundStmt", "inner": []}],
                    }],
                },
                {
                    "kind": "FunctionDecl", "name": "main", "type": {"qualType": "int ()"},
                    "inner": [{"kind": "CompoundStmt", "inner": [
                        {"kind": "DeclStmt", "inner": [{"kind": "VarDecl", "name": "b", "type": {"qualType": "B"}}]},
                    ]}],
                },
            ],
        }
        with self.assertRaisesRegex(ValueError, r"bad\.cpp:2:\d+: .*virtual function from a constructor"):
            Translator(clang_json_to_ast(ast_virt, "/tmp/bad.cpp"), library=False).translate()

        # Clang wraps derived-to-base slicing copies in CXXConstructExpr -> ImplicitCastExpr(DerivedToBase).
        ast_slice = {
            "kind": "TranslationUnitDecl",
            "inner": [
                {
                    "kind": "CXXRecordDecl", "tagUsed": "struct", "name": "A", "completeDefinition": True,
                    "loc": {"file": "/tmp/bad.cpp", "line": 2, "col": 1},
                    "inner": [
                        {"kind": "FieldDecl", "name": "a", "type": {"qualType": "int"}},
                        {
                            "kind": "CXXMethodDecl", "name": "f", "virtual": True, "type": {"qualType": "int ()"},
                            "inner": [{"kind": "CompoundStmt", "inner": [
                                {"kind": "ReturnStmt", "inner": [{"kind": "IntegerLiteral", "value": "1", "type": {"qualType": "int"}}]},
                            ]}],
                        },
                    ],
                },
                {
                    "kind": "CXXRecordDecl", "tagUsed": "struct", "name": "B", "completeDefinition": True,
                    "bases": [{"type": {"qualType": "A"}}],
                    "inner": [{
                        "kind": "CXXMethodDecl", "name": "f", "type": {"qualType": "int ()"},
                        "inner": [{"kind": "OverrideAttr"}, {"kind": "CompoundStmt", "inner": [
                            {"kind": "ReturnStmt", "inner": [{"kind": "IntegerLiteral", "value": "2", "type": {"qualType": "int"}}]},
                        ]}],
                    }],
                },
                {
                    "kind": "FunctionDecl", "name": "main", "type": {"qualType": "int ()"},
                    "inner": [{"kind": "CompoundStmt", "inner": [
                        {"kind": "DeclStmt", "inner": [{"kind": "VarDecl", "name": "b", "type": {"qualType": "B"}}]},
                        {
                            "kind": "DeclStmt",
                            "inner": [{
                                "kind": "VarDecl", "name": "a", "init": "copy", "type": {"qualType": "A"},
                                "inner": [{
                                    "kind": "CXXConstructExpr", "type": {"qualType": "A"},
                                    "inner": [{
                                        "kind": "ImplicitCastExpr", "castKind": "NoOp", "type": {"qualType": "const A"},
                                        "inner": [{
                                            "kind": "ImplicitCastExpr", "castKind": "DerivedToBase", "type": {"qualType": "A"},
                                            "inner": [{"kind": "DeclRefExpr", "referencedDecl": {"name": "b"}}],
                                        }],
                                    }],
                                }],
                            }],
                        },
                        {
                            "kind": "ReturnStmt",
                            "inner": [{"kind": "CXXMemberCallExpr", "inner": [
                                {"kind": "MemberExpr", "name": "f", "inner": [{"kind": "DeclRefExpr", "referencedDecl": {"name": "a"}}]},
                            ]}],
                        },
                    ]}],
                },
            ],
        }
        with self.assertRaisesRegex(ValueError, r"bad\.cpp:2:\d+: .*part of a derived object"):
            Translator(clang_json_to_ast(ast_slice, "/tmp/bad.cpp"), library=False).translate()

    def test_libstdcxx_namespaces_floats_std_function_iter_and_stream_bool(self):
        from compiler_pipeline.cpp_csharp.clang_frontend import _extract_method_ret_and_params, _parse_type_str

        ret, params = _extract_method_ret_and_params("std::function<int ()> ()", "t.cpp:2:1")
        self.assertEqual(ret.name, "fn")
        self.assertEqual(params, [])

        self.assertEqual(
            _parse_type_str("__gnu_cxx::__normal_iterator<int *, std::vector<int>>", "t.cpp:2:1").name,
            "auto",
        )

        ast_fl = {
            "kind": "TranslationUnitDecl",
            "inner": [{
                "kind": "FunctionDecl", "name": "f", "type": {"qualType": "double ()"},
                "inner": [{"kind": "CompoundStmt", "inner": [{
                    "kind": "ReturnStmt",
                    "inner": [{
                        "kind": "BinaryOperator", "opcode": "/", "type": {"qualType": "double"},
                        "inner": [
                            {"kind": "FloatingLiteral", "value": "100", "type": {"qualType": "double"}},
                            {"kind": "IntegerLiteral", "value": "3", "type": {"qualType": "int"}},
                        ],
                    }],
                }]}],
            }],
        }
        cs = Translator(clang_json_to_ast(ast_fl, "/tmp/t.cpp"), library=True).translate()
        self.assertIn("100.0", cs)

        ast_ns = {
            "kind": "TranslationUnitDecl",
            "inner": [
                {"kind": "NamespaceDecl", "name": "std", "inner": [
                    {"kind": "LinkageSpecDecl", "inner": [
                        {"kind": "NamespaceDecl", "name": "__cxx11", "isInline": True, "inner": [
                            {"kind": "FunctionDecl", "id": "0xts", "name": "to_string", "type": {"qualType": "std::string (int)"}},
                        ]},
                    ]},
                ]},
                {"kind": "CXXRecordDecl", "tagUsed": "class", "name": "Account", "completeDefinition": True, "inner": [
                    {"kind": "EnumDecl", "name": "Type", "inner": [
                        {"kind": "EnumConstantDecl", "id": "0xchk", "name": "Checking"},
                    ]},
                ]},
                {"kind": "FunctionDecl", "name": "g", "type": {"qualType": "void ()"}, "inner": [
                    {"kind": "CompoundStmt", "inner": [
                        {"kind": "CallExpr", "inner": [
                            {"kind": "DeclRefExpr", "referencedDecl": {"id": "0xts", "name": "to_string", "kind": "FunctionDecl"}},
                            {"kind": "IntegerLiteral", "value": "5", "type": {"qualType": "int"}},
                        ]},
                        {"kind": "DeclRefExpr", "referencedDecl": {"id": "0xchk", "name": "Checking", "kind": "EnumConstantDecl"}},
                        {"kind": "CXXMemberCallExpr", "inner": [
                            {"kind": "MemberExpr", "name": "operator bool", "inner": [
                                {"kind": "DeclRefExpr", "referencedDecl": {"name": "iss"}},
                            ]},
                        ]},
                    ]},
                ]},
            ],
        }
        g_body = clang_json_to_ast(ast_ns, "/tmp/t.cpp")[-1].body.items
        self.assertEqual(g_body[0].e.f.path, [("std", None), ("to_string", None)])
        self.assertEqual(g_body[1].e.path, [("Account", None), ("Checking", None)])
        self.assertEqual((g_body[2].e.kind, g_body[2].e.path), ("name", [("iss", None)]))


if __name__ == "__main__":
    unittest.main()

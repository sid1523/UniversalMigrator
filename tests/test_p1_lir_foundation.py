"""Phase P1 Milestone 1 tests: lossless LIR foundation, disposition ledger, legacy deprecation, and consolidation."""
from __future__ import annotations

import json
from pathlib import Path
import unittest
import warnings

from compiler_pipeline.ir_verify import verify_lir_transformation
from compiler_pipeline.lir import contract_for_language, from_uir, lower_lir_for_target, validate_lir_module
from compiler_pipeline.memory_model import verify_memory_equivalence
from migrator import translate_legacy
from test_uir import _SOURCES
from test_uir_projects import JS, TS
from universal_migrator.emit import object_extensions
from universal_migrator.frameworks import registry
from universal_migrator.portable import translate_modules
from universal_migrator.uir.disposition import enforce_dispositions, summarize_dispositions
from universal_migrator.uir.frontends import parse_to_uir
from universal_migrator.uir.pipeline import LANGS, migrate_source
from universal_migrator.uir.typecheck import infer_types

_ADD_SOURCES = {**_SOURCES, "javascript": JS, "typescript": TS}


class P1LIRFoundationTests(unittest.TestCase):
    def test_stability_cases_lower_and_verify_through_lir(self):
        cases_path = Path(__file__).resolve().parents[1] / "validation" / "uir-stability.json"
        cases = json.loads(cases_path.read_text(encoding="utf-8"))
        accepted = [c for c in cases if not c["reject"]]
        self.assertGreaterEqual(len(accepted), 38)
        for case in accepted:
            with self.subTest(case=case["id"]):
                mod = parse_to_uir(case["source"], case["src"])
                infer_types(mod)
                src_lir = from_uir(mod, source_contract=contract_for_language(case["src"]))
                tgt_lir = lower_lir_for_target(src_lir, contract_for_language(case["dst"]))
                self.assertTrue(validate_lir_module(src_lir))
                self.assertTrue(validate_lir_module(tgt_lir))
                mem = verify_memory_equivalence(src_lir, tgt_lir)
                self.assertEqual(mem["status"], "EQUIVALENT", mem)
                ver = verify_lir_transformation(src_lir, tgt_lir, use_smt=False)
                self.assertNotIn(ver["status"], ("COUNTEREXAMPLE", "MISMATCH", "UNSOUND_LOWERING"), ver)

    def test_all_56_addition_directions_lower_and_verify_through_lir(self):
        count = 0
        for src in LANGS:
            for dst in LANGS:
                if src == dst:
                    continue
                count += 1
                with self.subTest(src=src, dst=dst):
                    mod = parse_to_uir(_ADD_SOURCES[src], src)
                    infer_types(mod)
                    src_lir = from_uir(mod, source_contract=contract_for_language(src))
                    tgt_lir = lower_lir_for_target(src_lir, contract_for_language(dst))
                    mem = verify_memory_equivalence(src_lir, tgt_lir)
                    self.assertEqual(mem["status"], "EQUIVALENT", mem)
                    ver = verify_lir_transformation(src_lir, tgt_lir, use_smt=False)
                    self.assertIn(ver["status"], ("PROVED", "PROVED_BOUNDED", "BOUNDED_MATCH"), ver)
        self.assertEqual(count, 56)

    def test_disposition_ledger_records_and_enforces_rust_macros(self):
        mod = parse_to_uir("def add(x: int, y: int) -> int:\n    return x + y\nprint(add(1, 2))\n", "python")
        summary = summarize_dispositions(mod.dispositions)
        self.assertEqual(summary["lowered"], 2)
        self.assertEqual(summary["rejected"], 0)
        self.assertTrue(all(d["location"] for d in mod.dispositions))

        # Top-level unreferenced macro_rules! is retained, not rejected.
        retained_mod = parse_to_uir("macro_rules! mk { ($v:expr) => { $v }; }\npub fn id(x: i64) -> i64 { x }\n", "rust")
        ret_summary = summarize_dispositions(retained_mod.dispositions)
        self.assertGreaterEqual(ret_summary["retained"], 1)
        self.assertEqual(ret_summary["rejected"], 0)
        enforce_dispositions(retained_mod.dispositions)

        # Reachable unknown macro invocation inside a function body is rejected by default.
        bad_rust = "pub fn run() -> i64 { unknown_macro!(1); 0 }\n"
        bad_mod = parse_to_uir(bad_rust, "rust")
        self.assertGreaterEqual(summarize_dispositions(bad_mod.dispositions)["rejected"], 1)
        with self.assertRaisesRegex(ValueError, "rejected macro_invocation"):
            migrate_source(bad_rust, "rust", "python", use_cache=False)

    def test_legacy_portable_emits_deprecation_warnings(self):
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            translate_legacy("def f(x: int) -> int:\n    return x + 1\n", "python", "python", rich=True, use_cache=False)
        self.assertTrue(any(issubclass(w.category, DeprecationWarning) for w in caught))

        with warnings.catch_warnings(record=True) as caught2:
            warnings.simplefilter("always")
            translate_modules({"main": "def f(x: int) -> int:\n    return x + 1\n"}, "main", "python")
        self.assertTrue(any(issubclass(w.category, DeprecationWarning) for w in caught2))

    def test_folded_round_and_v06_modules(self):
        root = Path(__file__).resolve().parents[1]
        for deleted in (
            "framework_round6.py",
            "framework_round7.py",
            "framework_round8.py",
            "graph_v06.py",
            "exceptions_v06.py",
        ):
            self.assertFalse((root / deleted).exists(), deleted)
        self.assertTrue(registry.EXTRA6 and registry.EMITTERS6)
        self.assertTrue(registry.EXTRA7 and registry.EMITTERS7)
        self.assertTrue(registry.EXTRA8 and registry.EMITTERS8)
        self.assertTrue(hasattr(object_extensions, "GraphMixin"))
        self.assertTrue(hasattr(object_extensions, "ExceptionEmit"))
        self.assertTrue(hasattr(object_extensions, "ExceptionNormalize"))
        from ci import freeze_check
        self.assertEqual(freeze_check.check_freeze(root), [])

    def test_short_circuit_operand_and_type_only_module(self):
        mod = parse_to_uir("def pick(a: int, b: int) -> int:\n    return a or b\n", "python")
        infer_types(mod)
        lir_mod = from_uir(mod, source_contract=contract_for_language("python"))
        self.assertTrue(validate_lir_module(lir_mod))
        self.assertEqual(lir_mod["functions"]["pick"]["return_type"]["kind"], "i64")

        type_only = parse_to_uir("class Point:\n    x: int\n    y: int\n", "python")
        infer_types(type_only)
        type_lir = from_uir(type_only, source_contract=contract_for_language("python"))
        self.assertTrue(validate_lir_module(type_lir))
        self.assertIn("Point", type_lir["structs"])

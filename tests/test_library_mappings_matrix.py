"""Verification tests for the complete 8x8 stdlib registry and 56-pair library mappings matrix."""
from __future__ import annotations

import unittest

from compiler_pipeline.routes.conformance import (
    library_mapping_matrix_summary,
    list_library_mapping_pairs,
    load_library_mappings,
)
from universal_migrator import stdlib_registry as registry

FROZEN_8 = ("python", "c", "cpp", "java", "rust", "csharp", "javascript", "typescript")


class LibraryMappingsMatrixTests(unittest.TestCase):
    def test_stdlib_registry_is_complete_8x8(self):
        report = registry.coverage_report()
        self.assertEqual(tuple(report["languages"]), FROZEN_8)
        self.assertTrue(report["complete_6x6"])
        self.assertTrue(report["complete_8x8"])
        self.assertEqual(report["missing"], [])
        self.assertGreaterEqual(report["total_operations"], 165)

        for op_id, entry in registry.REGISTRY.items():
            expected_params = set(entry.parameters)
            for lang in FROZEN_8:
                spec = entry.langs[lang]
                _, fields = registry.template_fields(spec.template)
                self.assertEqual(fields, expected_params, f"{op_id} [{lang}]: {spec.template}")

        self.assertIn("Math.clz32", registry.translate_call("rust", "javascript", "u32::leading_zeros", {"x": "v"})["target_expression"])
        self.assertIn("__builtin_clz", registry.translate_call("rust", "c", "u32::leading_zeros", {"x": "v"})["target_expression"])
        self.assertIn("std::uint32_t", registry.translate_call("rust", "cpp", "u32::leading_zeros", {"x": "v"})["target_expression"])
        self.assertIn("wrapping_add32", registry.translate_call("rust", "typescript", "u32::wrapping_add", {"a": "x", "b": "y"})["operation"])

    def test_all_56_directed_library_mapping_pairs_exist_and_validate(self):
        expected_pairs = {(s, d) for s in FROZEN_8 for d in FROZEN_8 if s != d}
        actual_pairs = set(list_library_mapping_pairs())
        self.assertEqual(expected_pairs - actual_pairs, set())
        self.assertEqual(len(actual_pairs), 56)

        for src, dst in sorted(expected_pairs):
            doc = load_library_mappings(src, dst)
            self.assertIsNotNone(doc, f"missing {src}->{dst}")
            assert doc is not None
            self.assertEqual(doc["schema"], "umig-handoff-library-mapping-v1")
            self.assertEqual(doc["source_language"], src)
            self.assertEqual(doc["target_language"], dst)
            rows = doc["rows"]
            summ = doc["summary"]
            self.assertEqual(summ["total"], len(rows))
            self.assertEqual(summ["exact"] + summ["differs"] + summ["none"], summ["total"])
            self.assertEqual(summ["tested"] + summ["untested"], summ["total"])
            for row in rows:
                self.assertIn(row["relation"], ("exact", "differs", "none"))
                if row["verification"] == "tested" and "test_evidence" in row and "mismatched_cases" in row["test_evidence"]:
                    mismatches = row["test_evidence"]["mismatched_cases"]
                    if row["relation"] == "exact":
                        self.assertEqual(mismatches, [], f"{src}->{dst} {row['id']} claims exact with mismatches")
                    elif row["relation"] == "differs":
                        has_doc_diff = any(v and v != "none" for v in (row.get("differences") or {}).values())
                        self.assertTrue(
                            bool(mismatches) or has_doc_diff,
                            f"{src}->{dst} {row['id']} claims differs without mismatches or documented differences",
                        )

        summary = library_mapping_matrix_summary()
        self.assertTrue(summary["complete"])
        self.assertEqual(summary["pairs"], 56)
        self.assertGreater(summary["total_rows"], 1800)


if __name__ == "__main__":
    unittest.main()

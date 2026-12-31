"""Programs that differ must never be reported as proved, and a certificate must prove the function it names."""
from __future__ import annotations

from copy import deepcopy
import hashlib
import importlib.util
import json

import pytest

from compiler_pipeline import certificate, ir_verify, lir, memory_model
import compiler_pipeline.native.semantic_core as core

needs_z3 = pytest.mark.skipif(importlib.util.find_spec("z3") is None, reason="needs z3-solver")
BOOL = lir.scalar_type("bool")


def module(instructions, *, kind="i32", returns=None, lang="java", name="f", checks=None):
    contract = lir.contract_for_language(lang, **({"rust_overflow_checks": checks} if checks is not None else {}))
    typ = lir.scalar_type(kind)
    fn = {
        "name": name, "ir_version": 1, "entry": "b0",
        "parameters": [
            {"id": f"arg:{p}", "name": p, "type": typ, "bounds": None, "is_ref": False, "ownership": "value"} for p in "ab"
        ],
        "return_type": returns or typ, "contract": contract,
        "blocks": {"b0": {
            "predecessors": [], "phis": [], "instructions": instructions,
            "terminator": {"kind": "return", "targets": [], "exceptional_targets": [], "value": "r", "attrs": {}},
        }},
        "external_effects": {}, "ownership_hints": {},
    }
    return lir.make_lir_module(name, {name: fn}, contract)


def op(iid, operator, x, y, kind="i32", **attrs):
    return lir.make_inst(iid, "binop", lir.scalar_type(kind), [x, y], {"operator": operator, **attrs})


def const(iid, value, kind="i32"):
    return lir.make_inst(iid, "const", lir.scalar_type(kind), (), {"value": value})


def compare(iid, operator, x, y):
    return lir.make_inst(iid, "cmp", BOOL, [x, y], {"operator": operator})


@needs_z3
def test_unsigned_comparison_is_unsigned():
    big = module([const("c", 2**31 - 1, "u32"), compare("r", "gt", "arg:a", "c")], kind="u32", returns=BOOL)
    never = module([lir.make_inst("r", "const", BOOL, (), {"value": False})], kind="u32", returns=BOOL)
    assert ir_verify.verify_lir_transformation(big, never)["status"] == "COUNTEREXAMPLE"
    flipped = module([const("c", 2**31, "u32"), compare("r", "ge", "arg:a", "c")], kind="u32", returns=BOOL)
    assert ir_verify.verify_lir_transformation(big, flipped)["status"] == "PROVED"


@pytest.mark.parametrize("use_smt", [False, True])
def test_overflow_that_stops_the_program_is_part_of_the_result(use_smt):
    # a + b - b is a only when a + b does not overflow
    checked = module([op("s", "add", "arg:a", "arg:b"), op("r", "sub", "s", "arg:b")], lang="rust", checks=True)
    direct = module([lir.make_inst("r", "copy", lir.scalar_type("i32"), ["arg:a"], {})], lang="rust", checks=True)
    assert ir_verify.verify_lir_transformation(checked, direct, use_smt=use_smt)["status"] == "COUNTEREXAMPLE"


@pytest.mark.parametrize("use_smt", [False, True])
def test_dropped_overflow_check_is_found(use_smt):
    check = lir.make_inst(None, "overflow_check", lir.scalar_type("void"), ["arg:a", "arg:b"], {"operator": "add", "int_kind": "i32"})
    add = op("r", "add", "arg:a", "arg:b", overflow="wrapping")
    guarded, bare = module([check, add]), module([add])
    result = ir_verify.verify_lir_transformation(guarded, bare, use_smt=use_smt)
    assert result["status"] == "COUNTEREXAMPLE"
    assert result["semantic_variants"]["short_circuit_and_traps"]["status"] == "FAIL"
    assert ir_verify.verify_lir_transformation(guarded, deepcopy(guarded), use_smt=use_smt)["status"] == "PROVED"


def test_a_check_followed_by_wrapping_arithmetic_is_checked_arithmetic():
    check = lir.make_inst(None, "overflow_check", lir.scalar_type("void"), ["arg:a", "arg:b"], {"operator": "add", "int_kind": "i32"})
    checked = module([op("r", "add", "arg:a", "arg:b")], lang="rust", checks=True)
    lowered = module([check, op("r", "add", "arg:a", "arg:b", overflow="wrapping")], lang="rust", checks=True)
    assert ir_verify.verify_lir_transformation(checked, lowered, use_smt=False)["status"] == "PROVED"


def test_unused_division_can_still_stop_the_program():
    unused = module([op("d", "div", "arg:a", "arg:b"), const("r", 1)])
    without = module([const("r", 1)])
    assert ir_verify.verify_lir_transformation(unused, without, use_smt=False)["status"] == "COUNTEREXAMPLE"


def test_shift_by_zero_keeps_the_sign():
    assert lir.apply_int_shift("ushr", -1, 0, "i32", "masked") == ("ok", -1)
    assert lir.apply_int_shift("ushr", -1, 28, "i32", "masked") == ("ok", 15)


def test_mismatch_of_one_function_survives_the_next(monkeypatch):
    def fake(source, target, **_):
        bad = source["name"] == "a"
        code = "USE_AFTER_FREE" if bad else "LIVE_ALLOCATION_AT_EXIT"
        dims = {d: {"status": "PASS", "violations": []} for d in memory_model._DIMENSIONS}
        dims["ownership"] = {"status": "FAIL", "violations": [{"code": code, "detail": "x:list_1"}]}
        return {"status": "MISMATCH", "dimensions": dims, "site_map": {}}

    monkeypatch.setattr(memory_model, "_verify_function_memory", fake)
    one = module([const("r", 1)], lang="rust", name="a")
    both = deepcopy(one)
    both["functions"]["b"] = {**deepcopy(one["functions"]["a"]), "name": "b"}
    assert memory_model.verify_memory_equivalence(both, both)["status"] == "MISMATCH"
    del both["functions"]["a"]
    assert memory_model.verify_memory_equivalence(both, both)["status"] == "EQUIVALENT"


def replay(tmp_path, claim, files):
    for name, text in files.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    artifacts = {name: hashlib.sha256((tmp_path / name).read_bytes()).hexdigest() for name in files}
    evidence = {
        "semantic_digest": "0" * 64, "provenance_digest": "0" * 64, "toolchains": {"python": "3"},
        "functions": {"wanted": {"evidence": "replay", **claim}},
    }
    certificate._replay_finite_proofs(evidence, tmp_path, artifacts)


@pytest.mark.parametrize("claim", [{"status": "proved"}, {"status": "bounded", "bound": 1}])
def test_certificate_needs_the_function_it_names(tmp_path, claim):
    other = module([const("r", 1)], name="other")
    empty = {**deepcopy(other), "functions": {}, "constants": {"X": {"type": lir.scalar_type("i32"), "value": 1}}}
    claim = {**claim, "lir_equivalence_proof": {"left_lir": "l.json", "right_lir": "r.json"}}
    for mod in (other, empty):
        with pytest.raises(ValueError, match="no function wanted"):
            replay(tmp_path, claim, {"l.json": json.dumps(mod), "r.json": json.dumps(mod)})


def test_affine_certificate_needs_both_sources(tmp_path):
    claim = {"status": "proved", "affine_proof": {"certificate": "c.json"}}
    with pytest.raises(ValueError, match="invalid affine proof reference"):
        replay(tmp_path, claim, {"c.json": "{}"})


def test_smt_certificate_needs_one_set_of_language_rules(tmp_path):
    def function(checks):
        return json.dumps({
            "name": "wanted", "parameters": [{"name": "x", "type": {"width": 32, "signed": True}}],
            "returns": {"width": 32, "signed": True},
            "body": {"kind": "parameter", "type": {"width": 32, "signed": True}, "value": "x"},
            "source": {"language": "rust", "rust_overflow_checks": checks, "rust_panic": "abort"},
        })

    assert core.SemanticProfile("rust", rust_overflow_checks=True, rust_panic="abort")
    claim = {"status": "proved", "smt_proof": {"left_ir": "l.json", "right_ir": "r.json"}}
    with pytest.raises(ValueError, match="language rules differ"):
        replay(tmp_path, claim, {"l.json": function(True), "r.json": function(False)})

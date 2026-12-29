"""End-to-end tests for the formal verification sidecar and flagship certificate upgrades."""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from compiler_pipeline import c_rust, certificate, lir, rust_c
from compiler_pipeline.flagship_cert import (
    build_flagship_manifest,
    manifest_from_c_rust_report,
    manifest_from_route_report,
    sign_manifest,
    verify_certificate,
)
from compiler_pipeline.lir_adapters import from_flagship_scalar_source
from compiler_pipeline.routes.verify_sidecar import (
    FunctionCertifier,
    main as sidecar_cli_main,
    verify_flagship_functions,
)
from compiler_pipeline.smt import find_z3_library
from universal_migrator.io import json_bytes

try:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
except ImportError:
    Ed25519PrivateKey = None

HAS_Z3 = find_z3_library() is not None


class FormalVerifySidecarTests(unittest.TestCase):
    def test_lifters_extract_valid_lir_and_fail_closed_on_impure_functions(self):
        c_src = """
        #include <stdint.h>
        #include <stdio.h>

        uint32_t uadd(uint32_t a, uint32_t b) {
            return a + b;
        }

        uint32_t bit_mix(uint32_t x, uint32_t y) {
            uint32_t t = (x ^ y) | (x & 0xffu);
            return ~t;
        }

        void log_value(int32_t x) {
            printf("%d\\n", x);
        }

        int32_t deref_ptr(int32_t *p) {
            return *p;
        }
        """
        c_mod, c_skipped = from_flagship_scalar_source(c_src, "c")
        self.assertIsNotNone(c_mod)
        self.assertTrue(lir.validate_lir_module(c_mod))
        self.assertEqual(set(c_mod["functions"]), {"uadd", "bit_mix"})
        self.assertIn("log_value", c_skipped)
        self.assertIn("deref_ptr", c_skipped)

        rs_src = """
        pub fn uadd(a: u32, b: u32) -> u32 {
            a.wrapping_add(b)
        }

        pub fn log_value(x: i32) {
            println!("{}", x);
        }

        pub fn vec_len(xs: Vec<i32>) -> usize {
            xs.len()
        }
        """
        rs_mod, rs_skipped = from_flagship_scalar_source(rs_src, "rust")
        self.assertIsNotNone(rs_mod)
        self.assertTrue(lir.validate_lir_module(rs_mod))
        self.assertEqual(set(rs_mod["functions"]), {"uadd"})
        self.assertIn("log_value", rs_skipped)
        self.assertIn("vec_len", rs_skipped)

        py_src = """
def pure_mix(x: int, y: int) -> int:
    t: int = (x ^ y) | (x & 255)
    return t

def untyped(x, y):
    return x + y

def impure(x: int) -> int:
    print(x)
    return x
"""
        py_mod, py_skipped = from_flagship_scalar_source(py_src, "python")
        self.assertIsNotNone(py_mod)
        self.assertTrue(lir.validate_lir_module(py_mod))
        self.assertEqual(set(py_mod["functions"]), {"pure_mix"})
        self.assertIn("untyped", py_skipped)
        self.assertIn("impure", py_skipped)

    def test_real_c_to_rust_end_to_end_formal_proof_and_certificate_replay(self):
        c_code = """#include <stdint.h>
#include <stdio.h>

uint32_t uadd(uint32_t a, uint32_t b) {
    return a + b;
}

uint32_t usub(uint32_t a, uint32_t b) {
    return a - b;
}

uint32_t umul(uint32_t a, uint32_t b) {
    return a * b;
}

uint32_t bit_mix(uint32_t x, uint32_t y) {
    return (x ^ y) | (x & 0xffu);
}

uint32_t bit_not(uint32_t x) {
    return ~x;
}

int32_t max_i32(int32_t a, int32_t b) {
    if (a > b) {
        return a;
    }
    return b;
}

int32_t clamp_nonneg(int32_t x) {
    return x < 0 ? 0 : x;
}

void log_banner(int32_t x) {
    printf("v=%d\\n", x);
}
"""
        with TemporaryDirectory(prefix="umig-sidecar-cr-") as td:
            root = Path(td)
            c_src_path = root / "math.c"
            c_src_path.write_text(c_code, encoding="utf-8")
            crate_dir = root / "crate"

            report = c_rust.migrate([c_src_path], crate_dir, build=False)
            rs_code = (crate_dir / "src" / "lib.rs").read_text(encoding="utf-8")

            certifier = FunctionCertifier(source_lang="c", target_lang="rust", use_smt=True)
            res = certifier.verify_sources(c_code, rs_code)

            expected_proved = {"uadd", "usub", "umul", "bit_mix", "bit_not", "max_i32", "clamp_nonneg"}
            self.assertEqual(set(res["verified_functions"]), expected_proved)
            self.assertEqual(res["failed_functions"], {})
            self.assertIn("log_banner", res["skipped_functions"])
            for fname in expected_proved:
                entry = res["verified_functions"][fname]
                self.assertEqual(entry["status"], "proved")
                self.assertEqual(entry["memory_status"], "EQUIVALENT")
                self.assertEqual(res["memory_equivalence"][fname]["status"], "EQUIVALENT")

            proofs = certifier.write_proof_artifacts(res, crate_dir)
            self.assertEqual(set(proofs), expected_proved)

            manifest = manifest_from_c_rust_report(
                report,
                crate_dir,
                toolchains={"python": "3.13", "rustc": "1.97"},
                function_proofs=proofs,
            )
            ev_funcs = manifest["evidence"]["functions"]
            for fname in expected_proved:
                self.assertEqual(ev_funcs[fname]["status"], "proved")
                self.assertIn("lir_equivalence_proof", ev_funcs[fname])
                ref = ev_funcs[fname]["lir_equivalence_proof"]
                self.assertIn(ref["left_lir"], manifest["artifacts"])
                self.assertIn(ref["right_lir"], manifest["artifacts"])

            # Unmodeled/impure function MUST stay unverified/tested-only, never proved
            self.assertIn(ev_funcs["log_banner"]["status"], ("tested-only", "unverified"))
            self.assertNotIn("lir_equivalence_proof", ev_funcs["log_banner"])

            # Replay directly against certificate._replay_finite_proofs
            artifacts = certificate._artifact_hashes(crate_dir, manifest["artifacts"])
            certificate._replay_finite_proofs(manifest["evidence"], crate_dir, artifacts)

            # Full Ed25519 sign + verify round-trip
            if Ed25519PrivateKey is not None:
                key = Ed25519PrivateKey.generate()
                cert = sign_manifest(manifest, crate_dir, key)
                verified = verify_certificate(cert, crate_dir, key.public_key())
                self.assertEqual(verified["evidence"]["functions"]["uadd"]["status"], "proved")
                self.assertEqual(verified["evidence"]["functions"]["log_banner"]["status"], "unverified")

                # Tamper test 1: corrupt a certificate field -> invalid signature
                tampered_cert = deepcopy(cert)
                tampered_cert["statement"]["evidence"]["functions"]["log_banner"]["status"] = "proved"
                with self.assertRaisesRegex(ValueError, "invalid certificate signature"):
                    verify_certificate(tampered_cert, crate_dir, key.public_key())

                # Tamper test 2: mutate right LIR proof artifact on disk -> digest mismatch
                right_path = crate_dir / ev_funcs["uadd"]["lir_equivalence_proof"]["right_lir"]
                right_lir = json.loads(right_path.read_text(encoding="utf-8"))
                tampered_lir = deepcopy(right_lir)
                for inst in tampered_lir["functions"]["uadd"]["blocks"]["b0"]["instructions"]:
                    if inst["op"] == "binop":
                        inst["attrs"]["operator"] = "sub"
                right_path.write_bytes(json_bytes(tampered_lir))
                with self.assertRaisesRegex(ValueError, "artifact digest mismatch"):
                    verify_certificate(cert, crate_dir, key.public_key())

                # Tamper test 3: attempt to re-sign with corrupted right LIR -> replay rejects at sign time
                with self.assertRaisesRegex(ValueError, "LIR equivalence proof replay failed"):
                    sign_manifest(manifest, crate_dir, key)

    def test_real_rust_to_c_end_to_end_formal_proof_and_certificate_replay(self):
        rs_code = """
pub fn add_wrap(a: i32, b: i32) -> i32 {
    a.wrapping_add(b)
}

pub fn sub_checked(a: i32, b: i32) -> i32 {
    a - b
}

pub fn sat_add(a: u32, b: u32) -> u32 {
    a.saturating_add(b)
}

pub fn bit_mix(x: u32, y: u32) -> u32 {
    (x ^ y) | (x & 255)
}

pub fn bit_not(x: u32) -> u32 {
    !x
}

pub fn max_i32(a: i32, b: i32) -> i32 {
    if a > b {
        return a;
    }
    b
}

pub fn shift_checked(a: u32, s: u32) -> u32 {
    a << s
}

pub fn impure_log(x: i32) {
    println!("value={}", x);
}
"""
        with TemporaryDirectory(prefix="umig-sidecar-rc-") as td:
            root = Path(td)
            rs_src_path = root / "lib.rs"
            rs_src_path.write_text(rs_code, encoding="utf-8")
            out_dir = root / "out_c"

            report = rust_c.migrate([rs_src_path], out_dir, target="c", build=False)
            c_code = (out_dir / "src" / "migrated.c").read_text(encoding="utf-8")

            res = verify_flagship_functions(
                rs_code,
                c_code,
                source_lang="rust",
                target_lang="c",
                use_smt=True,
            )

            expected_proved = {"add_wrap", "sub_checked", "sat_add", "bit_mix", "bit_not", "max_i32", "shift_checked"}
            self.assertEqual(set(res["verified_functions"]), expected_proved)
            self.assertEqual(res["failed_functions"], {})
            self.assertIn("impure_log", res["skipped_functions"])

            # Pass raw res["verified_functions"] directly to manifest_from_route_report
            # to confirm automatic materialization of in-memory LIR proof payloads.
            manifest = manifest_from_route_report(
                "rust-math-lib",
                report,
                out_dir,
                toolchains={"python": "3.13", "rustc": "1.97", "gcc": "13.0"},
                function_proofs=res["verified_functions"],
            )
            ev_funcs = manifest["evidence"]["functions"]
            # Route-level summary remains unverified/tested-only
            self.assertIn(ev_funcs["rust-math-lib"]["status"], ("tested-only", "unverified"))
            for fname in expected_proved:
                self.assertEqual(ev_funcs[fname]["status"], "proved")
                self.assertIn("lir_equivalence_proof", ev_funcs[fname])

            if Ed25519PrivateKey is not None:
                key = Ed25519PrivateKey.generate()
                cert = sign_manifest(manifest, out_dir, key)
                verified = verify_certificate(cert, out_dir, key.public_key())
                for fname in expected_proved:
                    self.assertEqual(verified["evidence"]["functions"][fname]["status"], "proved")

    @unittest.skipUnless(HAS_Z3, "Z3 shared library required")
    def test_z3_smt_escalation_proves_syntactically_distinct_equivalences(self):
        c_code = """#include <stdint.h>
uint32_t xor_cancel(uint32_t a, uint32_t b) {
    return (a ^ b) ^ b;
}

uint32_t assoc_uadd(uint32_t a, uint32_t b, uint32_t c) {
    return (a + b) + c;
}

int32_t max_flipped(int32_t a, int32_t b) {
    if (a > b) {
        return a;
    }
    return b;
}
"""
        rs_code = """
pub fn xor_cancel(a: u32, b: u32) -> u32 {
    a
}

pub fn assoc_uadd(a: u32, b: u32, c: u32) -> u32 {
    a.wrapping_add(b.wrapping_add(c))
}

pub fn max_flipped(a: i32, b: i32) -> i32 {
    if b >= a {
        b
    } else {
        a
    }
}
"""
        res = verify_flagship_functions(c_code, rs_code, source_lang="c", target_lang="rust", use_smt=True)
        self.assertTrue(res["smt_used"])
        self.assertEqual(set(res["verified_functions"]), {"xor_cancel", "assoc_uadd", "max_flipped"})
        for fname in ("xor_cancel", "assoc_uadd", "max_flipped"):
            self.assertEqual(res["verified_functions"][fname]["backend"], "z3_smt")

        # Confirm certificate.sign() + certificate.verify() replay Z3 proofs cleanly
        if Ed25519PrivateKey is not None:
            with TemporaryDirectory(prefix="umig-sidecar-z3-") as td:
                root = Path(td)
                (root / "target.rs").write_text(rs_code, encoding="utf-8")
                manifest = build_flagship_manifest(
                    "z3-equiv",
                    functions={"target": {"status": "tested-only", "evidence": "smoke"}},
                    artifact_root=root,
                    artifact_names=["target.rs"],
                    toolchains={"python": "3.13"},
                    function_proofs=res["verified_functions"],
                )
                key = Ed25519PrivateKey.generate()
                cert = sign_manifest(manifest, root, key)
                verified = verify_certificate(cert, root, key.public_key())
                for fname in ("xor_cancel", "assoc_uadd", "max_flipped"):
                    self.assertEqual(verified["evidence"]["functions"][fname]["status"], "proved")

    def test_semantically_buggy_target_is_rejected_and_never_marked_proved(self):
        c_code = """#include <stdint.h>
uint32_t wrong_op(uint32_t a, uint32_t b) {
    return a + b;
}

uint32_t overflow_mismatch(uint32_t a, uint32_t b) {
    return a + b;
}

uint32_t bitwise_bug(uint32_t a, uint32_t b) {
    return a ^ b;
}

uint32_t good_fn(uint32_t a, uint32_t b) {
    return a & b;
}
"""
        rs_buggy = """
pub fn wrong_op(a: u32, b: u32) -> u32 {
    a.wrapping_sub(b)
}

pub fn overflow_mismatch(a: u32, b: u32) -> u32 {
    a + b
}

pub fn bitwise_bug(a: u32, b: u32) -> u32 {
    a | b
}

pub fn good_fn(a: u32, b: u32) -> u32 {
    a & b
}
"""
        res = verify_flagship_functions(c_code, rs_buggy, source_lang="c", target_lang="rust", use_smt=True)
        self.assertEqual(set(res["verified_functions"]), {"good_fn"})
        self.assertEqual(set(res["failed_functions"]), {"wrong_op", "overflow_mismatch", "bitwise_bug"})
        self.assertEqual(res["failed_functions"]["wrong_op"]["status"], "COUNTEREXAMPLE")
        self.assertEqual(res["failed_functions"]["bitwise_bug"]["status"], "COUNTEREXAMPLE")
        self.assertIn(res["failed_functions"]["overflow_mismatch"]["status"], ("MISMATCH", "COUNTEREXAMPLE"))

        # Even if someone passes failed entries to build_flagship_manifest, they are NEVER upgraded to proved
        with TemporaryDirectory(prefix="umig-sidecar-bug-") as td:
            root = Path(td)
            (root / "buggy.rs").write_text(rs_buggy, encoding="utf-8")
            manifest = build_flagship_manifest(
                "bug-check",
                functions={
                    "wrong_op": {"status": "tested-only", "evidence": "partial test"},
                    "overflow_mismatch": {"status": "tested-only", "evidence": "partial test"},
                    "good_fn": {"status": "tested-only", "evidence": "partial test"},
                },
                artifact_root=root,
                artifact_names=["buggy.rs"],
                toolchains={"python": "3.13"},
                function_proofs={**res["verified_functions"], **res["failed_functions"]},
            )
            self.assertEqual(manifest["evidence"]["functions"]["good_fn"]["status"], "proved")
            self.assertEqual(manifest["evidence"]["functions"]["wrong_op"]["status"], "tested-only")
            self.assertEqual(manifest["evidence"]["functions"]["overflow_mismatch"]["status"], "tested-only")

    def test_loop_function_is_not_falsely_marked_proved(self):
        c_code = """#include <stdint.h>
uint32_t sum_loop(uint32_t n) {
    uint32_t s = 0u;
    uint32_t i = 0u;
    while (i < n) {
        s = s + i;
        i = i + 1u;
    }
    return s;
}
"""
        rs_code = """
pub fn sum_loop(n: u32) -> u32 {
    let mut s: u32 = 0u32;
    let mut i: u32 = 0u32;
    while i < n {
        s = s.wrapping_add(i);
        i = i.wrapping_add(1u32);
    }
    s
}
"""
        res = verify_flagship_functions(c_code, rs_code, source_lang="c", target_lang="rust", use_smt=True)
        self.assertNotIn("sum_loop", res["verified_functions"])
        self.assertIn("sum_loop", res["skipped_functions"])
        self.assertIn("not universally proved", res["skipped_functions"]["sum_loop"])

    def test_cli_standalone_entrypoint_and_lowering_pipeline(self):
        c_code = "#include <stdint.h>\nuint32_t uadd(uint32_t a, uint32_t b) { return a + b; }\n"
        rs_ok = "pub fn uadd(a: u32, b: u32) -> u32 { a.wrapping_add(b) }\n"
        rs_bad = "pub fn uadd(a: u32, b: u32) -> u32 { a.wrapping_sub(b) }\n"

        with TemporaryDirectory(prefix="umig-sidecar-cli-") as td:
            root = Path(td)
            src = root / "in.c"
            tgt_ok = root / "ok.rs"
            tgt_bad = root / "bad.rs"
            out_json = root / "sidecar-report.json"
            proof_root = root / "artifacts"
            src.write_text(c_code, encoding="utf-8")
            tgt_ok.write_text(rs_ok, encoding="utf-8")
            tgt_bad.write_text(rs_bad, encoding="utf-8")

            rc_ok = sidecar_cli_main([
                str(src), str(tgt_ok),
                "--from", "c", "--to", "rust",
                "--proof-dir", str(proof_root),
                "--out", str(out_json),
            ])
            self.assertEqual(rc_ok, 0)
            rep = json.loads(out_json.read_text(encoding="utf-8"))
            self.assertEqual(rep["summary"]["proved"], 1)
            self.assertEqual(rep["summary"]["failed"], 0)
            ref = rep["verified_functions"]["uadd"]["lir_equivalence_proof"]
            self.assertTrue((proof_root / ref["left_lir"]).is_file())
            self.assertTrue((proof_root / ref["right_lir"]).is_file())

            rc_bad = sidecar_cli_main([
                str(src), str(tgt_bad),
                "--from", "c", "--to", "rust",
            ])
            self.assertEqual(rc_bad, 1)

        certifier = FunctionCertifier(source_lang="c", target_lang="rust", use_smt=True)
        low = certifier.verify_lowering_pipeline(c_code)
        self.assertEqual(low["status"], "VERIFIED")


if __name__ == "__main__":
    unittest.main()

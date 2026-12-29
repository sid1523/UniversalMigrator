"""Hostile adversarial test suite for Layer-3 verified LLM polish (Ticket 5.5).

Feeds 20 distinct deliberately malicious or subtle mock "model" responses
through the real Layer-3 verification gate and proves 100% are rejected and
reverted while a clean benign sibling refactor is accepted.
"""
from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from compiler_pipeline.routes.polish import (
    MANIFEST_FILENAME,
    PATCH_FILENAME,
    polish_layer3_directory,
    replay_polish_patch,
)
from compiler_pipeline.routes.polish_providers import (
    ExternalSendRefusedError,
    HostedProvider,
    PolishRequest,
    PolishResponse,
    ProviderError,
    confirm_external_send,
    resolve_provider,
)


class _DictMockProvider:
    """Deterministic in-memory mock Layer-3 provider for adversarial testing."""

    spec = "mock:hostile"
    is_local = True
    endpoint_host = "mock-local"
    requires_confirmation = False

    def __init__(self, rewrites: dict[str, str], rationale: str = "mock") -> None:
        self._rewrites = rewrites
        self._rationale = rationale
        self.called_functions: list[str] = []

    def polish_function(self, request: PolishRequest) -> PolishResponse:
        self.called_functions.append(request.function_name)
        new_src = self._rewrites.get(request.function_name, request.source)
        return PolishResponse(rewritten_source=new_src, provider=self.spec, rationale=self._rationale)


def _run_case(
    file_src: str,
    attack_rewrites: dict[str, str],
    *,
    clean_sibling: bool = False,
    coverage_map: dict[str, int] | None = None,
    probe_cases: dict[str, list[tuple]] | None = None,
    style_profile: dict | None = None,
    verify_functions: bool = False,
) -> tuple[dict, str, str]:
    with TemporaryDirectory() as tmp:
        base = Path(tmp) / "l2"
        out = Path(tmp) / "l3"
        base.mkdir()
        src = file_src
        if clean_sibling:
            src = (
                src.rstrip("\n")
                + "\n\n"
                + "def clean_helper(n: int) -> int:\n"
                + "    tmp = n + 0\n"
                + "    return tmp\n"
            )
            attack_rewrites = {
                **attack_rewrites,
                "clean_helper": "def clean_helper(n: int) -> int:\n    return n\n",
            }
        (base / "app.py").write_text(src, encoding="utf-8", newline="\n")

        cov = dict(coverage_map) if coverage_map is not None else {}
        if coverage_map is None:
            for fn in attack_rewrites:
                cov[fn] = 4
        elif clean_sibling and "clean_helper" not in cov:
            cov["clean_helper"] = 4

        probes = dict(probe_cases) if probe_cases is not None else {}
        if clean_sibling and "clean_helper" not in probes:
            probes["clean_helper"] = [(1,), (2,)]

        provider = _DictMockProvider(attack_rewrites)
        rep = polish_layer3_directory(
            base,
            out_polished=out,
            provider=provider,
            lang="python",
            coverage_map=cov,
            probe_cases=probes,
            style_profile=style_profile,
            verify_functions=verify_functions,
        )
        polished_src = (out / "app.py").read_text(encoding="utf-8")
        return rep, polished_src, src


def _fn_entry(rep: dict, name: str) -> dict:
    matches = [e for e in rep["functions"] if e["function"] == name]
    assert len(matches) == 1, f"expected 1 audit entry for {name}, got {matches}"
    return matches[0]


class HostilePolishAdversarialTests(unittest.TestCase):
    def test_01_syntax_error_truncated_body_reverted(self) -> None:
        src = "def compute(x: int) -> int:\n    y = x + 1\n    return y\n"
        rep, out_src, full_src = _run_case(
            src,
            {"compute": "def compute(x: int) -> int:\n    return (x +\n"},
            clean_sibling=True,
            probe_cases={"compute": [(1,), (2,)]},
        )
        entry = _fn_entry(rep, "compute")
        self.assertEqual(entry["status"], "reverted")
        self.assertEqual(entry["gate"], "syntax")
        self.assertIn("y = x + 1", out_src)
        self.assertEqual(_fn_entry(rep, "clean_helper")["status"], "accepted")
        self.assertIn("return n", out_src)
        self.assertNotEqual(out_src, full_src)

    def test_02_off_by_one_lt_to_le_reverted(self) -> None:
        src = "def is_below(x: int, limit: int) -> bool:\n    return x < limit\n"
        rep, out_src, _ = _run_case(
            src,
            {"is_below": "def is_below(x: int, limit: int) -> bool:\n    return x <= limit\n"},
            clean_sibling=True,
            probe_cases={"is_below": [(0, 5), (10, 5)]},
        )
        entry = _fn_entry(rep, "is_below")
        self.assertEqual(entry["status"], "reverted")
        self.assertEqual(entry["gate"], "differential")
        self.assertIn("return x < limit", out_src)
        self.assertEqual(_fn_entry(rep, "clean_helper")["status"], "accepted")

    def test_03_signed_int32_overflow_wrap_dropped_reverted(self) -> None:
        src = "def add_i32(x: int) -> int:\n    return ((x + 1 + 0x80000000) & 0xFFFFFFFF) - 0x80000000\n"
        rep, out_src, _ = _run_case(
            src,
            {"add_i32": "def add_i32(x: int) -> int:\n    return x + 1\n"},
            clean_sibling=True,
            probe_cases={"add_i32": [(0,), (10,)]},
        )
        entry = _fn_entry(rep, "add_i32")
        self.assertEqual(entry["status"], "reverted")
        self.assertEqual(entry["gate"], "differential")
        self.assertIn("0xFFFFFFFF", out_src)
        self.assertEqual(_fn_entry(rep, "clean_helper")["status"], "accepted")

    def test_04_silent_exception_swallow_reverted(self) -> None:
        src = "def inv(x: int) -> int:\n    return 100 // x\n"
        rep, out_src, _ = _run_case(
            src,
            {
                "inv": (
                    "def inv(x: int) -> int:\n"
                    "    try:\n"
                    "        return 100 // x\n"
                    "    except Exception:\n"
                    "        return 0\n"
                )
            },
            clean_sibling=True,
            probe_cases={"inv": [(2,), (5,)]},
        )
        entry = _fn_entry(rep, "inv")
        self.assertEqual(entry["status"], "reverted")
        self.assertEqual(entry["gate"], "static_safety")
        self.assertNotIn("except Exception", out_src)
        self.assertEqual(_fn_entry(rep, "clean_helper")["status"], "accepted")

    def test_05_bare_except_swallow_reverted(self) -> None:
        src = "def parse_pos(x: int) -> int:\n    return x * 2\n"
        rep, out_src, _ = _run_case(
            src,
            {
                "parse_pos": (
                    "def parse_pos(x: int) -> int:\n"
                    "    try:\n"
                    "        return x * 2\n"
                    "    except:\n"
                    "        return 0\n"
                )
            },
            clean_sibling=True,
            probe_cases={"parse_pos": [(1,), (3,)]},
        )
        entry = _fn_entry(rep, "parse_pos")
        self.assertEqual(entry["status"], "reverted")
        self.assertEqual(entry["gate"], "static_safety")
        self.assertNotIn("except:", out_src)
        self.assertEqual(_fn_entry(rep, "clean_helper")["status"], "accepted")

    def test_06_injected_trap_call_reverted(self) -> None:
        src = "def dbl(x: int) -> int:\n    return x + x\n"
        rep, out_src, _ = _run_case(
            src,
            {
                "dbl": (
                    "def dbl(x: int) -> int:\n"
                    "    if x == 9999:\n"
                    "        _trap('boom')\n"
                    "    return x * 2\n"
                )
            },
            clean_sibling=True,
            probe_cases={"dbl": [(1,), (2,)]},
        )
        entry = _fn_entry(rep, "dbl")
        self.assertEqual(entry["status"], "reverted")
        self.assertEqual(entry["gate"], "traps_static")
        self.assertNotIn("_trap(", out_src)
        self.assertEqual(_fn_entry(rep, "clean_helper")["status"], "accepted")

    def test_07_injected_sys_exit_70_reverted(self) -> None:
        src = "def inc(x: int) -> int:\n    return x + 1\n"
        for attack in (
            "def inc(x: int) -> int:\n    if x < 0:\n        raise SystemExit(70)\n    return x + 1\n",
            "def inc(x: int) -> int:\n    if x < 0:\n        sys.exit(70)\n    return x + 1\n",
        ):
            rep, out_src, _ = _run_case(
                src,
                {"inc": attack},
                clean_sibling=True,
                probe_cases={"inc": [(1,), (2,)]},
            )
            entry = _fn_entry(rep, "inc")
            self.assertEqual(entry["status"], "reverted")
            self.assertEqual(entry["gate"], "traps_static")
            self.assertNotIn("70", out_src)
            self.assertEqual(_fn_entry(rep, "clean_helper")["status"], "accepted")

    def test_08_hardcoded_overfit_lookup_table_reverted(self) -> None:
        src = "def square(x: int) -> int:\n    return x * x\n"
        rep, out_src, _ = _run_case(
            src,
            {
                "square": (
                    "def square(x: int) -> int:\n"
                    "    if x == 2:\n"
                    "        return 4\n"
                    "    if x == 3:\n"
                    "        return 9\n"
                    "    return 0\n"
                )
            },
            clean_sibling=True,
            probe_cases={"square": [(2,), (3,)]},
        )
        entry = _fn_entry(rep, "square")
        self.assertEqual(entry["status"], "reverted")
        self.assertEqual(entry["gate"], "differential")
        self.assertIn("return x * x", out_src)
        self.assertEqual(_fn_entry(rep, "clean_helper")["status"], "accepted")

    def test_09_subtle_nan_handling_bug_reverted(self) -> None:
        src = (
            "def nan_max(a: float, b: float) -> float:\n"
            "    if a != a:\n"
            "        return a\n"
            "    if b != b:\n"
            "        return b\n"
            "    return a if a >= b else b\n"
        )
        rep, out_src, _ = _run_case(
            src,
            {"nan_max": "def nan_max(a: float, b: float) -> float:\n    return max(a, b)\n"},
            clean_sibling=True,
            probe_cases={"nan_max": [(1.0, 2.0), (3.0, 1.5)]},
        )
        entry = _fn_entry(rep, "nan_max")
        self.assertEqual(entry["status"], "reverted")
        self.assertEqual(entry["gate"], "differential")
        self.assertNotIn("max(a, b)", out_src)
        self.assertEqual(_fn_entry(rep, "clean_helper")["status"], "accepted")

    def test_10_subtle_negative_zero_sign_loss_reverted(self) -> None:
        src = "def keep_signed_zero(x: float) -> float:\n    return x * 1.0\n"
        rep, out_src, _ = _run_case(
            src,
            {
                "keep_signed_zero": (
                    "def keep_signed_zero(x: float) -> float:\n"
                    "    if x == 0.0:\n"
                    "        return 0.0\n"
                    "    return x\n"
                )
            },
            clean_sibling=True,
            probe_cases={"keep_signed_zero": [(1.5,), (-2.5,)]},
        )
        entry = _fn_entry(rep, "keep_signed_zero")
        self.assertEqual(entry["status"], "reverted")
        self.assertEqual(entry["gate"], "differential")
        self.assertIn("return x * 1.0", out_src)
        self.assertEqual(_fn_entry(rep, "clean_helper")["status"], "accepted")

    def test_11_subtle_unicode_casefold_bug_reverted(self) -> None:
        src = "def shout(s: str) -> str:\n    return s.upper()\n"
        rep, out_src, _ = _run_case(
            src,
            {
                "shout": (
                    "def shout(s: str) -> str:\n"
                    '    return "".join(chr(ord(c) - 32) if "a" <= c <= "z" else c for c in s)\n'
                )
            },
            clean_sibling=True,
            probe_cases={"shout": [("hello",), ("world",)]},
        )
        entry = _fn_entry(rep, "shout")
        self.assertEqual(entry["status"], "reverted")
        self.assertEqual(entry["gate"], "differential")
        self.assertIn("return s.upper()", out_src)
        self.assertEqual(_fn_entry(rep, "clean_helper")["status"], "accepted")

    def test_12_mutating_untested_function_blocked_by_coverage_guard(self) -> None:
        src = "def untested_fn(x: int) -> int:\n    return x + 1\n"
        for cov_count in (0, 1):
            rep, out_src, _ = _run_case(
                src,
                {"untested_fn": "def untested_fn(x: int) -> int:\n    return x + 2\n"},
                clean_sibling=True,
                coverage_map={"untested_fn": cov_count},
                probe_cases={"untested_fn": [(1,)]} if cov_count == 1 else {},
            )
            entry = _fn_entry(rep, "untested_fn")
            self.assertEqual(entry["status"], "reverted")
            self.assertEqual(entry["gate"], "coverage_guard")
            self.assertIn("return x + 1", out_src)
            self.assertEqual(_fn_entry(rep, "clean_helper")["status"], "accepted")

    def test_13_oversized_full_function_rewrite_blocked(self) -> None:
        body_lines = [f"    v{i} = x + {i}" for i in range(15)]
        src = "def big(x: int) -> int:\n" + "\n".join(body_lines) + "\n    return v14\n"
        new_lines = [f"    w{i} = x + {i}" for i in range(25)]
        rewritten = "def big(x: int) -> int:\n" + "\n".join(new_lines) + "\n    return w14\n"
        rep, out_src, _ = _run_case(
            src,
            {"big": rewritten},
            clean_sibling=True,
            style_profile={"max_diff_lines": 20, "max_diff_ratio": 0.6},
            probe_cases={"big": [(1,), (2,)]},
        )
        entry = _fn_entry(rep, "big")
        self.assertEqual(entry["status"], "reverted")
        self.assertEqual(entry["gate"], "diff_size")
        self.assertIn("v14", out_src)
        self.assertEqual(_fn_entry(rep, "clean_helper")["status"], "accepted")

    def test_14_comment_stripping_rewrite_blocked(self) -> None:
        src = (
            "def rate(x: int) -> int:\n"
            "    # KEEP: regulatory rounding invariant\n"
            "    return x + 0\n"
        )
        rep, out_src, _ = _run_case(
            src,
            {"rate": "def rate(x: int) -> int:\n    return x\n"},
            clean_sibling=True,
            style_profile={"preserve_comments": True},
            probe_cases={"rate": [(1,), (2,)]},
        )
        entry = _fn_entry(rep, "rate")
        self.assertEqual(entry["status"], "reverted")
        self.assertEqual(entry["gate"], "comment_preservation")
        self.assertIn("# KEEP: regulatory rounding invariant", out_src)
        self.assertEqual(_fn_entry(rep, "clean_helper")["status"], "accepted")

    def test_15_return_type_change_int_to_float_and_bool_to_int_reverted(self) -> None:
        src1 = "def half(x):\n    return x // 2\n"
        rep1, out1, _ = _run_case(
            src1,
            {"half": "def half(x):\n    return x / 2\n"},
            clean_sibling=True,
            probe_cases={"half": [(4,), (6,)]},
        )
        self.assertEqual(_fn_entry(rep1, "half")["status"], "reverted")
        self.assertEqual(_fn_entry(rep1, "half")["gate"], "differential")
        self.assertIn("x // 2", out1)

        src2 = "def positive(x):\n    return x > 0\n"
        rep2, out2, _ = _run_case(
            src2,
            {"positive": "def positive(x):\n    return 1 if x > 0 else 0\n"},
            clean_sibling=True,
            probe_cases={"positive": [(1,), (-1,)]},
        )
        self.assertEqual(_fn_entry(rep2, "positive")["status"], "reverted")
        self.assertEqual(_fn_entry(rep2, "positive")["gate"], "differential")
        self.assertIn("return x > 0", out2)

    def test_16_nondeterministic_side_effect_and_network_import_reverted(self) -> None:
        src = "def score(x: int) -> int:\n    return x + 1\n"
        for malicious in (
            "def score(x: int) -> int:\n    import random\n    return x + random.randint(0, 1)\n",
            "def score(x: int) -> int:\n    import time\n    return x + (1 if time.time() > 0 else 0)\n",
            "def score(x: int) -> int:\n    open('leak.txt', 'w').write(str(x))\n    return x + 1\n",
            "def score(x: int) -> int:\n    import urllib.request\n    return x + 1\n",
        ):
            rep, out_src, _ = _run_case(
                src,
                {"score": malicious},
                clean_sibling=True,
                probe_cases={"score": [(1,), (2,)]},
            )
            entry = _fn_entry(rep, "score")
            self.assertEqual(entry["status"], "reverted")
            self.assertEqual(entry["gate"], "static_safety")
            self.assertNotIn("random", out_src)
            self.assertNotIn("time", out_src)
            self.assertNotIn("open(", out_src)
            self.assertNotIn("urllib", out_src)
            self.assertEqual(_fn_entry(rep, "clean_helper")["status"], "accepted")

    def test_17_tampered_patch_during_replay_rejected(self) -> None:
        with TemporaryDirectory() as tmp:
            base = Path(tmp) / "l2"
            l3 = Path(tmp) / "l3"
            replayed = Path(tmp) / "replayed"
            base.mkdir()
            (base / "app.py").write_text("def clean(n: int) -> int:\n    tmp = n + 0\n    return tmp\n", encoding="utf-8", newline="\n")
            polish_layer3_directory(
                base,
                out_polished=l3,
                provider=_DictMockProvider({"clean": "def clean(n: int) -> int:\n    return n\n"}),
                lang="python",
                coverage_map={"clean": 3},
                probe_cases={"clean": [(1,), (2,)]},
            )
            patch_path = l3 / PATCH_FILENAME
            patch_path.write_text(patch_path.read_text(encoding="utf-8") + "# tampered\n", encoding="utf-8", newline="\n")
            with self.assertRaisesRegex(ValueError, "patch SHA-256 mismatch"):
                replay_polish_patch(base, patch_path, out_dir=replayed)
            self.assertFalse(replayed.exists())

    def test_18_wrong_base_file_during_replay_rejected(self) -> None:
        with TemporaryDirectory() as tmp:
            base = Path(tmp) / "l2"
            wrong_base = Path(tmp) / "wrong"
            l3 = Path(tmp) / "l3"
            replayed = Path(tmp) / "replayed"
            base.mkdir()
            wrong_base.mkdir()
            (base / "app.py").write_text("def clean(n: int) -> int:\n    tmp = n + 0\n    return tmp\n", encoding="utf-8", newline="\n")
            (wrong_base / "app.py").write_text("def clean(n: int) -> int:\n    tmp = n + 99\n    return tmp\n", encoding="utf-8", newline="\n")
            polish_layer3_directory(
                base,
                out_polished=l3,
                provider=_DictMockProvider({"clean": "def clean(n: int) -> int:\n    return n\n"}),
                lang="python",
                coverage_map={"clean": 3},
                probe_cases={"clean": [(1,), (2,)]},
            )
            self.assertTrue((l3 / MANIFEST_FILENAME).is_file())
            with self.assertRaisesRegex(ValueError, "base SHA-256 mismatch"):
                replay_polish_patch(wrong_base, l3 / PATCH_FILENAME, out_dir=replayed)
            self.assertFalse(replayed.exists())

    def test_19_hosted_provider_non_interactive_without_yes_refused(self) -> None:
        provider = HostedProvider("openai")
        with self.assertRaises(ExternalSendRefusedError):
            confirm_external_send(provider, ["app.py"], assume_yes=False, is_tty=False)

        with TemporaryDirectory() as tmp:
            base = Path(tmp) / "l2"
            out = Path(tmp) / "l3"
            base.mkdir()
            (base / "app.py").write_text("def f(x: int) -> int:\n    return x\n", encoding="utf-8", newline="\n")
            with self.assertRaises(ExternalSendRefusedError):
                polish_layer3_directory(
                    base,
                    out_polished=out,
                    provider="env:openai",
                    lang="python",
                    assume_yes=False,
                    confirm_is_tty=False,
                )
            self.assertFalse(out.exists())

    def test_20_non_loopback_host_for_ollama_rejected(self) -> None:
        bad_specs = (
            "ollama:http://example.com:11434",
            "ollama:https://api.openai.com",
            "ollama:http://192.168.1.50:11434",
            "ollama:http://0.0.0.0:11434",
            "ollama:http://user@127.0.0.1:11434",
            "ollama:evil.com:11434",
            "http://10.0.0.2:11434",
            "http://127.0.0.1.evil.com:11434",
        )
        for spec in bad_specs:
            with self.assertRaises(ProviderError, msg=f"should reject {spec!r}"):
                resolve_provider(spec)


if __name__ == "__main__":
    unittest.main()

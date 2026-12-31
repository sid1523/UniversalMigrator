"""Tests for Layer-3 polish providers, verification gate, replay, and style profile."""
from __future__ import annotations

import io
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

from compiler_pipeline.routes.polish import (
    MANIFEST_FILENAME,
    PATCH_FILENAME,
    load_style_profile,
    main as polish_main,
    measure_python_coverage,
    polish_layer3_directory,
    replay_polish_patch,
)
from compiler_pipeline.routes.polish_providers import (
    CommandProvider,
    ExternalSendRefusedError,
    HostedProvider,
    NoOpProvider,
    OllamaProvider,
    PolishRequest,
    PolishResponse,
    confirm_external_send,
    is_loopback_host,
    resolve_provider,
)


class _SimpleMockProvider:
    spec = "mock:clean"
    is_local = True
    endpoint_host = "local-mock"
    requires_confirmation = False

    def __init__(self, rewrites: dict[str, str]) -> None:
        self._rewrites = rewrites
        self.seen_styles: list[dict] = []

    def polish_function(self, request: PolishRequest) -> PolishResponse:
        self.seen_styles.append(dict(request.style_profile))
        return PolishResponse(
            rewritten_source=self._rewrites.get(request.function_name, request.source),
            provider=self.spec,
            rationale="simplify redundant temp",
        )


class Layer3PolishTests(unittest.TestCase):
    def test_provider_resolution_and_loopback_checks(self) -> None:
        self.assertIsInstance(resolve_provider(None), NoOpProvider)
        self.assertIsInstance(resolve_provider("none"), NoOpProvider)
        self.assertIsInstance(resolve_provider("ollama:llama3.2"), OllamaProvider)
        self.assertIsInstance(resolve_provider("ollama:qwen2.5:7b"), OllamaProvider)
        self.assertIsInstance(resolve_provider("ollama:http://localhost:11434/llama3.2"), OllamaProvider)
        self.assertIsInstance(resolve_provider("http://127.0.0.1:11434/llama3.2"), OllamaProvider)
        self.assertIsInstance(resolve_provider("env:openai"), HostedProvider)
        self.assertIsInstance(resolve_provider("env:anthropic:claude-3-5-haiku-latest"), HostedProvider)
        self.assertIsInstance(resolve_provider(f'cmd:"{sys.executable}" -V'), CommandProvider)

        self.assertTrue(is_loopback_host("localhost"))
        self.assertTrue(is_loopback_host("127.0.0.1"))
        self.assertTrue(is_loopback_host("::1"))
        self.assertTrue(is_loopback_host("[::1]"))
        self.assertFalse(is_loopback_host("0.0.0.0"))
        self.assertFalse(is_loopback_host("example.com"))
        self.assertFalse(is_loopback_host("127.0.0.1.evil.com"))

    def test_external_send_confirmation_discloses_provider_host_and_files(self) -> None:
        provider = HostedProvider("anthropic")
        buf = io.StringIO()
        with self.assertRaises(ExternalSendRefusedError):
            confirm_external_send(
                provider,
                ["b.py", "a.py"],
                assume_yes=False,
                input_fn=lambda _p: "n",
                output_stream=buf,
            )
        text = buf.getvalue()
        self.assertIn("env:anthropic", text)
        self.assertIn("api.anthropic.com", text)
        self.assertIn("a.py", text)
        self.assertIn("b.py", text)

        buf_yes = io.StringIO()
        self.assertTrue(
            confirm_external_send(
                provider,
                ["a.py"],
                assume_yes=True,
                output_stream=buf_yes,
                is_tty=False,
            )
        )
        self.assertIn("--yes", buf_yes.getvalue())

        buf_eof = io.StringIO()

        def _raise_eof(_p: str) -> str:
            raise EOFError

        with self.assertRaises(ExternalSendRefusedError):
            confirm_external_send(
                provider,
                ["a.py"],
                assume_yes=False,
                input_fn=_raise_eof,
                output_stream=buf_eof,
            )

    def test_cmd_provider_end_to_end_and_byte_identical_replay(self) -> None:
        with TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            worker = tdir / "fake_llm.py"
            worker.write_text(
                "import json, sys\n"
                "payload = json.loads(sys.stdin.read())\n"
                "src = payload['source']\n"
                "if payload['function_name'] == 'add_one':\n"
                "    out = 'def add_one(x: int) -> int:\\n    return x + 1\\n'\n"
                "else:\n"
                "    out = src\n"
                "print(json.dumps({'rewritten_source': out, 'rationale': 'inline temp'}))\n",
                encoding="utf-8",
                newline="\n",
            )
            base = tdir / "l2"
            l3 = tdir / "l3"
            replayed = tdir / "replayed"
            base.mkdir()
            (base / "report.json").write_text(json.dumps({"target_language": "python"}), encoding="utf-8")
            (base / "app.py").write_text(
                "def add_one(x: int) -> int:\n    res = x + 1\n    return res\n",
                encoding="utf-8",
                newline="\n",
            )
            (base / "test_app.py").write_text(
                "from app import add_one\n"
                "assert add_one(1) == 2\n"
                "assert add_one(10) == 11\n",
                encoding="utf-8",
                newline="\n",
            )
            cmd_spec = f'cmd:"{sys.executable}" "{worker}"'
            test_cmd = f'"{sys.executable}" test_app.py'
            command = [
                str(base),
                "--provider", cmd_spec,
                "--out-polished", str(l3),
                "--test-cmd", test_cmd,
                "--json",
            ]
            self.assertEqual(polish_main(command), 2)   # it runs the project's code, so it needs --trusted
            self.assertFalse(l3.exists())
            rc = polish_main([*command, "--trusted"])
            self.assertEqual(rc, 0)
            self.assertTrue((l3 / PATCH_FILENAME).is_file())
            self.assertTrue((l3 / MANIFEST_FILENAME).is_file())
            self.assertIn("return x + 1", (l3 / "app.py").read_text(encoding="utf-8"))
            self.assertIn("res = x + 1", (base / "app.py").read_text(encoding="utf-8"))

            # Model-free deterministic replay must reproduce l3 byte-identically.
            rc2 = polish_main([
                str(base),
                "--replay", str(l3 / PATCH_FILENAME),
                "--out-polished", str(replayed),
                "--json",
            ])
            self.assertEqual(rc2, 0)
            self.assertEqual((l3 / "app.py").read_bytes(), (replayed / "app.py").read_bytes())

            # Determinism: patch itself has no timestamps and matches manifest SHA-256.
            rep_direct = replay_polish_patch(base, l3 / PATCH_FILENAME, out_dir=tdir / "replayed2")
            self.assertEqual(rep_direct["model_calls"], 0)
            self.assertTrue(rep_direct["manifest_verified"])
            self.assertEqual((l3 / "app.py").read_bytes(), (tdir / "replayed2" / "app.py").read_bytes())

    def test_style_profile_toml_validation_and_prompt_passing(self) -> None:
        with TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            good = tdir / "umig-style.toml"
            good.write_text(
                'naming_convention = "snake_case"\n'
                "max_line_length = 88\n"
                "indent_width = 4\n"
                'quote_style = "double"\n'
                "preserve_comments = true\n"
                'preferred_idioms = ["early return", "comprehensions"]\n'
                "max_diff_lines = 25\n"
                "max_diff_ratio = 0.75\n"
                "min_coverage_inputs = 3\n",
                encoding="utf-8",
            )
            profile = load_style_profile(good)
            self.assertEqual(profile["naming_convention"], "snake_case")
            self.assertEqual(profile["max_line_length"], 88)
            self.assertEqual(profile["min_coverage_inputs"], 3)

            bad = tdir / "bad.toml"
            bad.write_text('unknown_option = "boom"\n', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "unknown style profile key"):
                load_style_profile(bad)

            bad_bool = tdir / "bad_bool.toml"
            bad_bool.write_text("max_diff_lines = true\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "invalid max_diff_lines"):
                load_style_profile(bad_bool)

            base = tdir / "l2"
            out = tdir / "l3"
            base.mkdir()
            (base / "app.py").write_text("def f(x: int) -> int:\n    t = x + 0\n    return t\n", encoding="utf-8", newline="\n")
            mock = _SimpleMockProvider({"f": "def f(x: int) -> int:\n    return x\n"})
            rep = polish_layer3_directory(
                base,
                out_polished=out,
                provider=mock,
                lang="python",
                style_path=good,
                coverage_map={"f": 3},
                probe_cases={"f": [(1,), (2,), (3,)]},
            )
            self.assertEqual(rep["accepted_count"], 1)
            self.assertEqual(mock.seen_styles[0]["naming_convention"], "snake_case")
            self.assertEqual(mock.seen_styles[0]["preferred_idioms"], ["early return", "comprehensions"])

    def test_z3_verify_functions_rejects_mismatch_and_proves_equivalent(self) -> None:
        with TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            base = tdir / "l2"
            out = tdir / "l3"
            base.mkdir()
            (base / "app.py").write_text(
                "def good(x: int) -> int:\n"
                "    return (x + 0) * 1\n\n"
                "def bad(x: int) -> int:\n"
                "    return x + 1\n",
                encoding="utf-8",
                newline="\n",
            )
            mock = _SimpleMockProvider({
                "good": "def good(x: int) -> int:\n    return x\n",
                "bad": "def bad(x: int) -> int:\n    return x + 2\n",
            })
            rep = polish_layer3_directory(
                base,
                out_polished=out,
                provider=mock,
                lang="python",
                coverage_map={"good": 2, "bad": 2},
                verify_functions=True,
            )
            by_name = {e["function"]: e for e in rep["functions"]}
            self.assertEqual(by_name["good"]["status"], "accepted")
            self.assertEqual(by_name["bad"]["status"], "reverted")
            self.assertEqual(by_name["bad"]["gate"], "z3_verify")
            result_src = (out / "app.py").read_text(encoding="utf-8")
            self.assertIn("return x\n", result_src)
            self.assertIn("return x + 1", result_src)

    def test_sys_settrace_coverage_measurement_and_separate_dir_required(self) -> None:
        with TemporaryDirectory() as tmp:
            base = Path(tmp) / "l2"
            base.mkdir()
            (base / "app.py").write_text(
                "def covered(x: int) -> int:\n    return x + 1\n"
                "def once(x: int) -> int:\n    return x + 2\n",
                encoding="utf-8",
                newline="\n",
            )
            (base / "run_tests.py").write_text(
                "from app import covered, once\n"
                "assert covered(1) == 2\n"
                "assert covered(2) == 3\n"
                "assert once(5) == 7\n",
                encoding="utf-8",
                newline="\n",
            )
            cov = measure_python_coverage(base, f'"{sys.executable}" run_tests.py')
            self.assertGreaterEqual(cov.get("covered", 0), 2)
            self.assertEqual(cov.get("once", 0), 1)

            with self.assertRaisesRegex(ValueError, "separate directory"):
                polish_layer3_directory(base, out_polished=base, provider="none", lang="python")

    def test_layer2_polish_never_imports_polish_providers(self) -> None:
        # Ensure `polish_providers` is NOT imported by default Layer-2 execution.
        import subprocess
        code = (
            "import sys; "
            "import compiler_pipeline.routes.polish as p; "
            "assert 'compiler_pipeline.routes.polish_providers' not in sys.modules"
        )
        proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 0, proc.stderr)


if __name__ == "__main__":
    unittest.main()

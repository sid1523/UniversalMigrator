import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from universal_migrator.uir.frontends.c_preproc import CPreprocessor


class ConditionalTests(unittest.TestCase):
    def test_modern_branches(self):
        source = """#if FIRST
first
#elifdef SECOND
second
#elifndef THIRD
fallback
#else
last
#endif"""
        for macros, expected in [
            ({"FIRST": "1", "SECOND": "0"}, "first"),
            ({"SECOND": "0"}, "second"),
            ({}, "fallback"),
            ({"THIRD": "1"}, "last"),
        ]:
            self.assertEqual(CPreprocessor(defines=macros).process(source), expected)

    def test_branch_diagnostics(self):
        for source in ("#elifdef X", "#if 0\n#else\n#elifndef X\n#endif", "#if 0\n#elifdef\n#endif"):
            with self.assertRaises(ValueError):
                CPreprocessor().process(source)

    def test_cpp_alternative_tokens(self):
        source = "#if true and not false and (7 bitand 2) not_eq 0\nok\n#endif"
        self.assertEqual(CPreprocessor(is_cpp=True).process(source), "ok")
        self.assertEqual(CPreprocessor().process("#if true\nbad\n#endif"), "")

    def test_macro_include_and_guard_alternative(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / "config.h").write_text("#ifndef GUARD\n#define GUARD\none\n#elifdef GUARD\ntwo\n#endif")
            pp = CPreprocessor(include_dirs=[root])
            source = '#define HEADER "config.h"\n#include HEADER\n#include HEADER'
            self.assertEqual(pp.process(source).splitlines(), ["one", "two"])
            with self.assertRaisesRegex(ValueError, "unresolved local include"):
                pp.process('#define OUT "../outside.h"\n#include OUT')

    def test_deep_conditional_is_bounded(self):
        with self.assertRaisesRegex(ValueError, "unsupported #if"):
            CPreprocessor().process("#if " + "0 ? 1 : " * 1000 + "1\n#endif")

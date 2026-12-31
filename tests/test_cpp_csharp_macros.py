"""Unit tests for `<cstdint>` / `<stdint.h>` macros in `compiler_pipeline.cpp_csharp`."""
from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from compiler_pipeline.cpp_csharp import to_csharp
from compiler_pipeline.cpp_csharp.library import Library
from compiler_pipeline.cpp_csharp.lower import Translator
from compiler_pipeline.cpp_csharp.parser import N, Unsupported


def _lower_builtin(source: str) -> str:
    with TemporaryDirectory(prefix="umig-cpp-macros-") as tmp:
        p = Path(tmp) / "prog.cpp"
        p.write_text(source, encoding="utf-8")
        return to_csharp([p], "csharp", False, [], frontend="builtin")


class CppCSharpMacrosTests(unittest.TestCase):
    def test_int64_min_max_and_uint64_max(self):
        cs = _lower_builtin(
            """
#include <cstdint>
#include <iostream>
int main() {
    int64_t a = INT64_MIN;
    int64_t b = INT64_MAX;
    uint64_t c = UINT64_MAX;
    std::cout << a << " " << b << " " << c << std::endl;
}
"""
        )
        self.assertIn("long a = -9223372036854775808L;", cs)
        self.assertIn("long b = 9223372036854775807L;", cs)
        self.assertIn("ulong c = 18446744073709551615UL;", cs)

    def test_int64_c_variants(self):
        cs = _lower_builtin(
            """
#include <cstdint>
int main() {
    int64_t z = INT64_C(0);
    int64_t n = INT64_C(-1);
    int64_t p = INT64_C(42);
    int64_t hi = INT64_C(9223372036854775807);
    int64_t neg_hi = (-INT64_C(9223372036854775807));
    int64_t min_expr = (-INT64_C(9223372036854775807) - INT64_C(1));
    int64_t hx = INT64_C(0x10);
    uint64_t uhi = UINT64_C(18446744073709551615);
    return (int)(z + n + p + hi + neg_hi + min_expr + hx + (int64_t)uhi);
}
"""
        )
        self.assertIn("long z = 0L;", cs)
        self.assertIn("long n = -1L;", cs)
        self.assertIn("long p = 42L;", cs)
        self.assertIn("long hi = 9223372036854775807L;", cs)
        self.assertIn("long neg_hi = -9223372036854775807L;", cs)
        self.assertIn("long min_expr = -9223372036854775808L;", cs)
        self.assertIn("long hx = 16L;", cs)
        self.assertIn("ulong uhi = 18446744073709551615UL;", cs)

    def test_sibling_stdint_limits_and_c_macros(self):
        cs = _lower_builtin(
            """
#include <stdint.h>
int main() {
    int8_t i8lo = INT8_MIN;
    int8_t i8hi = INT8_MAX;
    uint8_t u8hi = UINT8_MAX;
    int16_t i16lo = INT16_MIN;
    int16_t i16hi = INT16_MAX;
    uint16_t u16hi = UINT16_MAX;
    int32_t i32lo = INT32_MIN;
    int32_t i32hi = INT32_MAX;
    uint32_t u32hi = UINT32_MAX;
    intmax_t imlo = INTMAX_MIN;
    intmax_t imhi = INTMAX_MAX;
    uintmax_t umhi = UINTMAX_MAX;
    int32_t c32 = INT32_C(-7);
    uint32_t uc32 = UINT32_C(4294967295);
    int16_t c16 = INT16_C(-1);
    uint16_t uc16 = UINT16_C(65535);
    int8_t c8 = INT8_C(-1);
    uint8_t uc8 = UINT8_C(255);
    return i8lo + i8hi + u8hi + i16lo + i16hi + u16hi + i32lo + i32hi + (int)u32hi
         + (int)imlo + (int)imhi + (int)umhi + c32 + (int)uc32 + c16 + uc16 + c8 + uc8;
}
"""
        )
        self.assertIn("sbyte i8lo = (sbyte)(-128);", cs)
        self.assertIn("sbyte i8hi = (sbyte)127;", cs)
        self.assertIn("byte u8hi = (byte)255;", cs)
        self.assertIn("short i16lo = (short)(-32768);", cs)
        self.assertIn("short i16hi = (short)32767;", cs)
        self.assertIn("ushort u16hi = (ushort)65535;", cs)
        self.assertIn("int i32lo = -2147483648;", cs)
        self.assertIn("int i32hi = 2147483647;", cs)
        self.assertIn("uint u32hi = 4294967295u;", cs)
        self.assertIn("long imlo = -9223372036854775808L;", cs)
        self.assertIn("long imhi = 9223372036854775807L;", cs)
        self.assertIn("ulong umhi = 18446744073709551615UL;", cs)
        self.assertIn("int c32 = -7;", cs)
        self.assertIn("uint uc32 = 4294967295u;", cs)
        self.assertIn("short c16 = (short)(-1);", cs)
        self.assertIn("ushort uc16 = (ushort)65535;", cs)
        self.assertIn("sbyte c8 = (sbyte)(-1);", cs)
        self.assertIn("byte uc8 = (byte)255;", cs)

    def test_macros_work_in_preprocessor_if_and_without_include(self):
        cs = _lower_builtin(
            """
#if INT64_C(1) == 1 && UINT64_C(2) == 2
int64_t val() {
    return INT64_MIN;
}
#endif
int main() {
    int64_t x = val();
    return x == INT64_MIN ? 0 : 1;
}
"""
        )
        self.assertIn("return -9223372036854775808L;", cs)
        self.assertIn("x == -9223372036854775808L", cs)

    def test_int64_min_div_minus_one_still_rejected(self):
        with self.assertRaises(Unsupported):
            _lower_builtin(
                """
#include <cstdint>
int main() {
    int64_t x = INT64_MIN / -1;
    return (int)x;
}
"""
            )

    def test_library_std_name_fallback_for_stdint_limits(self):
        tr = Translator([], library=False)
        node = N("name", "t.cpp:1:1")
        self.assertEqual(Library.std_name(tr, [("INT64_MIN", None)], node).code, "-9223372036854775808L")
        self.assertEqual(Library.std_name(tr, [("INT64_MAX", None)], node).code, "9223372036854775807L")
        self.assertEqual(Library.std_name(tr, [("UINT64_MAX", None)], node).code, "18446744073709551615UL")
        self.assertEqual(Library.std_name(tr, [("INT32_MIN", None)], node).code, "-2147483648")
        self.assertEqual(Library.std_name(tr, [("UINT8_MAX", None)], node).code, "(byte)255")


if __name__ == "__main__":
    unittest.main()

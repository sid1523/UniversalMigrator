"""Tests for Phase 10.1 `java-csharp --native-bcl` opt-in BCL overrides."""
from __future__ import annotations

from pathlib import Path
import shutil

import pytest

from compiler_pipeline.java_csharp import (
    NATIVE_BCL_FORBIDDEN_TYPES,
    NATIVE_BCL_SAFE_TYPES,
    JavaCSharpError,
    compare,
    migrate,
)
from compiler_pipeline.routes.roslyn_toolchain import find_csc

LIVE = pytest.mark.skipif(not (find_csc() and shutil.which("javac")), reason="requires csc and javac")

_KEPT = r"""
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.util.*;
public class N {
    static String t(java.util.concurrent.Callable<Object> r) { try { return "" + r.call(); } catch (Exception e) { String m = e.getMessage(); return e.getClass().getName() + ": " + (m == null || m.startsWith("Cannot ") ? "-" : m); } }
    public static void main(String[] a) throws Exception {
        for (String s : new String[] { "x1", "+7", "-", "", null, "2147483648", "-2147483648", "\u0663", "0_1", " 1" }) System.out.println(t(() -> Integer.parseInt(s)));
        System.out.println(t(() -> Integer.parseInt("zz", 36)) + t(() -> Integer.parseInt("1", 40)) + t(() -> Integer.parseInt("9", 8)));
        System.out.println(Objects.equals(null, null) + " " + Objects.hash(1, "a", null) + " " + Objects.hash() + " " + Objects.deepEquals(new int[] { 1 }, new int[] { 1 }) + " " + Objects.toString(null, "d") + " " + Objects.hashCode(null));
        System.out.println(t(() -> Objects.requireNonNull(null)) + t(() -> Objects.requireNonNull(null, "m")) + t(() -> Objects.checkIndex(5, 5)) + t(() -> Objects.checkFromToIndex(3, 2, 9)) + t(() -> Objects.requireNonNullElse(null, null)) + t(() -> Objects.requireNonNull(null, () -> "sup")));
        ByteArrayInputStream in = new ByteArrayInputStream(new byte[] { 1, -2, 3, 4, 5 }, 1, 3);
        byte[] b = new byte[4];
        System.out.println(in.read() + " " + in.available() + " " + in.read(b, 1, 0) + " " + in.read(b, 0, 9 > b.length ? 4 : 9) + " " + in.read(b, 0, 0) + " " + in.read() + " " + in.skip(4) + " " + Arrays.toString(b));
        System.out.println(t(() -> in.read(new byte[2], 1, 5)) + " " + t(() -> new ByteArrayInputStream(null)));
        in.reset(); System.out.println(in.read() + " " + Arrays.toString(in.readAllBytes()));
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        out.write(300); out.write(new byte[] { 65, 66, -61, -87 }, 0, 4);
        System.out.println(Arrays.toString(out.toByteArray()) + " " + out.size() + " " + out.toString(StandardCharsets.ISO_8859_1).length() + " " + out.toString("UTF-8").length());
        System.out.println(t(() -> { out.write(new byte[2], 1, 5); return "none"; }) + " " + t(() -> new ByteArrayOutputStream(-1)) + " " + t(() -> out.toString("nope")));
        out.reset(); System.out.println(out.size() + " " + new String("h\u00e9\uD83D\uDE00".getBytes(StandardCharsets.UTF_16LE), StandardCharsets.UTF_16LE).length() + " " + StandardCharsets.US_ASCII + " " + "h\u00e9".getBytes(StandardCharsets.UTF_16).length);
    }
}
"""

_REFUSED = r"""
import java.util.*;
public class N {
    static String t(Runnable r) { try { r.run(); return "ok"; } catch (RuntimeException e) { String m = e.getMessage(); return e.getClass().getName() + ": " + (m == null || m.startsWith("Cannot ") ? "-" : m); } }
    public static void main(String[] a) {
        List<int[]> p = new ArrayList<>();
        for (int i = 0; i < 40; i++) p.add(new int[] { i % 3, i });
        p.sort((x, y) -> x[0] - y[0]);
        StringBuilder s = new StringBuilder();
        for (int[] x : p) s.append(x[1]).append(' ');
        System.out.println(s);
        List<Integer> l = new ArrayList<>(Arrays.asList(1, 2, 3, 4, 5, 6));
        l.subList(1, 3).clear();
        System.out.println(l);
        System.out.println(t(() -> { for (Integer x : l) if (x == 4) l.remove(x); }));
        System.out.println(t(() -> new ArrayList<Integer>().iterator().next()));
        System.out.println(t(() -> new ArrayList<Integer>((Collection<Integer>) null)));
        System.out.println(new StringBuilder("a\uD83D\uDE00b").reverse().length() + " " + (int) new StringBuilder("a\uD83D\uDE00b").reverse().charAt(1));
        System.out.println(t(() -> new StringBuilder("abc").charAt(5)));
        System.out.println(t(() -> new StringBuilder("abc").substring(2, 1)));
        System.out.println(new StringBuilder("abc").indexOf("c", 9) + " " + new StringBuilder("abc").lastIndexOf(""));
        System.out.println(t(() -> new StringBuilder("abc").deleteCharAt(3)));
        System.out.println(t(() -> Integer.parseInt("x1")) + Integer.parseInt("+7") + " " + Math.round(0.49999999999999994) + " " + Math.round(-2.5) + " " + Math.floorMod(-7, 3) + " " + t(() -> Math.addExact(Integer.MAX_VALUE, 1)));
        System.out.println(Double.compare(0.0, -0.0) + " " + Double.toString(1e21) + " " + Double.parseDouble("0x1p3") + " " + Integer.toString(-255, 16) + " " + Math.pow(1, Double.NaN) + " " + Math.max(-0.0, 0.0));
    }
}
"""


def test_native_bcl_refuses_forbidden_types(tmp_path: Path) -> None:
    src = tmp_path / "Empty.java"
    src.write_text("public class Empty { public static void main(String[] a) {} }\n", encoding="utf-8")
    for bad in NATIVE_BCL_FORBIDDEN_TYPES:
        with pytest.raises(JavaCSharpError, match="unsafe --native-bcl"):
            migrate([src], tmp_path / f"out_{bad}", main="Empty", native_bcl=True, native_bcl_types=(bad,))
    assert not NATIVE_BCL_FORBIDDEN_TYPES & set(NATIVE_BCL_SAFE_TYPES)


@LIVE
@pytest.mark.parametrize("program", [_KEPT, _REFUSED], ids=["types that .NET has just so", "types that only look alike"])
def test_native_bcl_cannot_be_told_from_java(tmp_path: Path, program: str) -> None:
    source = tmp_path / "N.java"
    source.write_text(program, encoding="utf-8")
    assert compare([source], tmp_path / "out", main="N", native_bcl=True)["status"] == "match"

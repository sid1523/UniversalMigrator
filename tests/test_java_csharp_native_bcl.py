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

_DEMO_WITH_MAP = r"""
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.util.*;
public class BclDemoMap {
    public static void main(String[] args) throws Exception {
        StringBuilder sb = new StringBuilder();
        sb.append("sum=").append(Math.max(3, Math.abs(-7))).append(",");
        sb.append(Objects.equals("a", "a")).append(",");
        sb.append(Integer.parseInt("42")).append(",");
        ArrayList<String> list = new ArrayList<>();
        list.add("x"); list.add("y");
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        out.write("hi".getBytes(StandardCharsets.UTF_8));
        ByteArrayInputStream inp = new ByteArrayInputStream(out.toByteArray());
        sb.append(list.size()).append(",").append(inp.read()).append(",");
        HashMap<String, Integer> map = new HashMap<>();
        map.put("k", 42);
        sb.append(map.get("k"));
        System.out.println(sb.toString());
    }
}
"""

_DEMO_NO_MAP = r"""
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.util.*;
public class BclDemoNoMap {
    public static void main(String[] args) throws Exception {
        StringBuilder sb = new StringBuilder();
        sb.append("sum=").append(Math.max(3, Math.abs(-7))).append(",");
        sb.append(Objects.equals("a", "a")).append(",");
        sb.append(Integer.parseInt("42")).append(",");
        ArrayList<String> list = new ArrayList<>();
        list.add("x"); list.add("y");
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        out.write("hi".getBytes(StandardCharsets.UTF_8));
        ByteArrayInputStream inp = new ByteArrayInputStream(out.toByteArray());
        sb.append(list.size()).append(",").append(inp.read());
        System.out.println(sb.toString());
    }
}
"""


def test_native_bcl_refuses_forbidden_types(tmp_path: Path) -> None:
    src = tmp_path / "Empty.java"
    src.write_text("public class Empty { public static void main(String[] a) {} }\n", encoding="utf-8")
    for bad in NATIVE_BCL_FORBIDDEN_TYPES:
        with pytest.raises(JavaCSharpError, match="unsafe --native-bcl"):
            migrate([src], tmp_path / f"out_{bad}", main="Empty", native_bcl=True, native_bcl_types=(bad,))
    assert "java.util.HashMap" not in NATIVE_BCL_SAFE_TYPES
    assert "java.util.Locale" not in NATIVE_BCL_SAFE_TYPES


@LIVE
def test_native_bcl_parity_keeps_hashmap_and_reduces_loc(tmp_path: Path) -> None:
    src_map = tmp_path / "BclDemoMap.java"
    src_map.write_text(_DEMO_WITH_MAP, encoding="utf-8")
    m_base = migrate([src_map], tmp_path / "base_map", main="BclDemoMap")
    m_bcl = migrate([src_map], tmp_path / "bcl_map", main="BclDemoMap", native_bcl=True)
    assert m_bcl.report["native_bcl"]["enabled"] is True
    assert "jdk/java/util/HashMap.cs" in m_bcl.report["files"]

    base_loc = sum(len((tmp_path / "base_map" / f).read_text(encoding="utf-8").splitlines()) for f in m_base.report["files"])
    bcl_loc = sum(len((tmp_path / "bcl_map" / f).read_text(encoding="utf-8").splitlines()) for f in m_bcl.report["files"])
    # Verified safe subset (without replacing HashMap/Locale/Character) cuts >= 35% here.
    assert bcl_loc <= base_loc * 0.65, f"expected >=35% reduction, got {base_loc} -> {bcl_loc}"

    cmp_map = compare([src_map], tmp_path / "cmp_map", main="BclDemoMap", native_bcl=True)
    assert cmp_map["status"] == "match"

    src_nomap = tmp_path / "BclDemoNoMap.java"
    src_nomap.write_text(_DEMO_NO_MAP, encoding="utf-8")
    m_base_nm = migrate([src_nomap], tmp_path / "base_nm", main="BclDemoNoMap")
    m_bcl_nm = migrate([src_nomap], tmp_path / "bcl_nm", main="BclDemoNoMap", native_bcl=True)
    base_nm_loc = sum(len((tmp_path / "base_nm" / f).read_text(encoding="utf-8").splitlines()) for f in m_base_nm.report["files"])
    bcl_nm_loc = sum(len((tmp_path / "bcl_nm" / f).read_text(encoding="utf-8").splitlines()) for f in m_bcl_nm.report["files"])
    assert bcl_nm_loc <= base_nm_loc * 0.65, f"expected >=35% reduction, got {base_nm_loc} -> {bcl_nm_loc}"

    cmp_nm = compare([src_nomap], tmp_path / "cmp_nm", main="BclDemoNoMap", native_bcl=True)
    assert cmp_nm["status"] == "match"

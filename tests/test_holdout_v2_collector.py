"""The rule that draws the second holdout, checked without a network."""
from __future__ import annotations

import hashlib
import json

import pytest

from benchmarks.holdout_v2 import collect


@pytest.mark.parametrize("text", [
    "x = rand();", "std::cin >> x;", "std::filesystem::path p;", "FILE *f = fopen(name, mode);", "#include <windows.h>", "import random",
    "new Date()", "Console.ReadLine()", "using System.IO;", "std::random_device rd;", "clock()", "std::getline(std::cin, s)",
])
def test_programs_that_touch_the_outside_are_left_out(text):
    assert collect.UNSUITABLE.search(text)


@pytest.mark.parametrize("text", ["int operand = 1;", "random_access_iterator_tag", "widgets(3)", "void refork();", "evaluate(x)", "requirement = 2", "int clockwise;"])
def test_words_that_only_contain_a_forbidden_name_are_kept(text):
    assert not collect.UNSUITABLE.search(text)


def test_programs_of_two_tasks_never_share_a_file():
    a, b = "Task/Sum-digits/Java/a.java", "Task/Queens/Java/a.java"
    assert collect._task(a) != collect._task(b)


@pytest.mark.parametrize("name", ["../escape.py", "."])
def test_restore_stays_inside_its_folder(tmp_path, monkeypatch, name):
    program = {"path": "Task/A/Python/a.py", "file": name, "sha256": hashlib.sha256(b"x").hexdigest()}
    (tmp_path / "manifest.json").write_text(json.dumps({"programs": [program]}), encoding="utf-8")
    monkeypatch.setattr(collect, "HERE", tmp_path)
    monkeypatch.setattr(collect, "_get", lambda path: b"x")
    with pytest.raises(SystemExit, match="outside"):
        collect.restore(tmp_path / "out")
    assert not (tmp_path / "escape.py").exists()


def test_select_takes_one_program_per_task_and_skips_taken_tasks(tmp_path, monkeypatch):
    listing = tmp_path / "list"
    listing.write_text("Task/A/C/a.c\nTask/A/C++/a.cpp\nTask/B/C++/b.cpp\n", encoding="utf-8")
    asked = []
    monkeypatch.setattr(collect, "_suitable", lambda lang, path: asked.append(path) or {"path": path})
    assert [p["path"] for p in collect.select(listing, 1)] == ["Task/A/C/a.c", "Task/B/C++/b.cpp"]
    assert "Task/A/C++/a.cpp" not in asked

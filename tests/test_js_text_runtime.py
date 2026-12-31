"""The JavaScript string and regular expression functions of the Python runtime, against Node on random input."""
from __future__ import annotations

import json
from pathlib import Path
import random
import shutil
import subprocess
import sys

import pytest

from compiler_pipeline import ts_python

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="Node.js required")
ROOT = Path(__file__).resolve().parents[1]
LETTERS = ["a", "B", "_", " ", "1", "\u00e9", "\U0001f600", "\n", "\r", "\u00a0", "\ufeff", "\x1c", "-", "\u0663", ".", "$"]
PATTERNS = ["\\d", "\\w+", "\\s", "\\b", ".", "$", "^", "[^\\s]", "[\\w-]", "a|", "(a)?", "\\S+", "(?:)", "[^\\d]", "\\W", ".$", "^.", "(.)\\1",
            "a*", "[\\s\\S]", "\\.", "B{1,2}", "\\B"]
SCRIPT = """
const c=JSON.parse(require("fs").readFileSync("CASES","utf8"));const S=JSON.stringify;for(const [s,u,p,f,a,b] of c){let r;try{r=new RegExp(p,f)}catch(e){console.log("bad");continue}
const N=()=>new RegExp(p,f);const m=N().exec(s);
console.log(S([s.slice(a,b),s.substring(a,b),s.charCodeAt(a),s.charAt(a),s.at(a)??null,s.codePointAt(a)??null,s.indexOf(u,a),s.lastIndexOf(u,a),s.split(u),s.replace(u,"<$&$`$'>"),s.replaceAll(u,"-"),s.trim(),s.startsWith(u,a),s.endsWith(u,b),s.padStart(9,u),N().test(s),m&&[m.index,...m],s.split(N()),s.replace(N(),"<$&$1>"),s.match(N())?.length??null]))}
"""


def _runtime():
    folder = str(ROOT / "compiler_pipeline/ts_python/runtime")
    sys.path.insert(0, folder)
    try:
        import js_rt
        return js_rt
    finally:
        sys.path.remove(folder)


def test_random_strings_and_patterns(tmp_path):
    j, pick, cases = _runtime(), random.Random(7), []
    for _ in range(1500):
        text, part = ("".join(pick.choices(LETTERS, k=pick.randint(0, most))) for most in (7, 2))
        pattern, flags = "".join(pick.choices(PATTERNS, k=pick.randint(1, 2))), pick.choice(["", "g", "m", "s", "u", "gu", "gm"])
        if "u" in flags and "\\B" in pattern:
            continue   # V8 also finds \\B between the halves of a surrogate pair
        cases.append([text, part, pattern, flags, pick.randint(-3, 8), pick.randint(-3, 8)])
    (tmp_path / "cases.json").write_text(json.dumps(cases), encoding="utf-8")
    script = SCRIPT.replace('"CASES"', json.dumps(str(tmp_path / "cases.json")))
    run = subprocess.run(["node", "-e", script], capture_output=True, text=True, encoding="utf-8", check=True)
    differ = []
    for (s, u, p, f, a, b), want in zip(cases, run.stdout.splitlines(), strict=True):
        found = [None if x is None else x for x in (j.JSRegExp(p, f).exec(s), j.js_str_match(s, j.JSRegExp(p, f)))]
        got = j.JSJSON.stringify(j.JSArray([
            j.js_str_slice(s, a, b), j.js_str_substring(s, a, b), j.js_str_char_code_at(s, a), j.js_str_char_at(s, a), j.js_str_at(s, a),
            j.js_str_code_point_at(s, a), j.js_index_of(s, u, a), j.js_str_last_index_of(s, u, a), j.js_str_split(s, u),
            j.js_str_replace(s, u, "<$&$`$'>"), j.js_str_replace_all(s, u, "-"), j.js_str_trim(s), j.js_str_starts_with(s, u, a),
            j.js_str_ends_with(s, u, b), j.js_str_pad(s, True, 9, u), j.JSRegExp(p, f).test(s),
            found[0] and j.JSArray([found[0].index, *found[0]]), j.js_str_split(s, j.JSRegExp(p, f)),
            j.js_str_replace(s, j.JSRegExp(p, f), "<$&$1>"), found[1] and len(found[1]),
        ]))
        if got != want:
            differ.append((s, u, p, f, a, b, got, want))
    assert not differ, ascii(differ[:3])


def test_text_program_prints_what_node_prints(tmp_path):
    ts_python.migrate([ROOT / "tests/fixtures/js_text.mjs"], tmp_path / "out", compare=True, trusted=True)


def test_text_that_needs_a_locale_stops():
    with pytest.raises(SystemExit) as stop:
        _runtime().js_str_locale_compare("\u00e9", "z")
    assert stop.value.code == 70

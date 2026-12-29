"""Phase 4 Tickets 4.1a-c (multi-file CJS/ESM + node-semver 7.6.3) and 4.4 (ts-python --adapters).

Exercises:
- Multi-file CommonJS ``require("./...")`` / ``require("../...")``, cyclic CJS modules,
  ``module.exports`` / ``exports.*``, and isolated relative ESM (``export default``,
  ``import * as``, ``export { a as b }``, ``export * from``, colliding local names).
- Unmodified upstream ``node-semver`` 7.6.3 (``build/upstream/npm__node-semver/node-semver-7.6.3``):
  all 13 upstream fixture files (1,236 assertions) plus an extended API differential suite
  (105 assertions) compared byte-for-byte against Node.js v22 with 0 traps.
  Note: upstream ``test/*.js`` harness files require the external npm package ``tap``,
  so the tests below run the unmodified ``test/fixtures/*.js`` datasets directly against
  the unmodified library modules.
- Pre-trap ``stdlib_bridge`` + ``--adapters FILE.json`` via both ``migrate()`` and ``cli.main()``.
"""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

import pytest

from compiler_pipeline.routes.contract import TRAP_EXIT_CODE, RouteError
from compiler_pipeline.ts_python import cli as ts_cli
from compiler_pipeline.ts_python import migrate
from universal_migrator.schemas import validate_against_schema
from universal_migrator.uir.frontends.ecma import typescript_path

REPO_ROOT = Path(__file__).resolve().parents[1]
SEMVER_ROOT = REPO_ROOT / "build" / "upstream" / "npm__node-semver" / "node-semver-7.6.3"


def _has_node_ts() -> bool:
    if not shutil.which("node"):
        return False
    try:
        typescript_path()
        return True
    except ValueError:
        return False


def _copy_semver_sources(dest: Path, *, include_fixtures: bool = False) -> None:
    for sub in ("classes", "functions", "internal", "ranges"):
        shutil.copytree(SEMVER_ROOT / sub, dest / sub)
    shutil.copy2(SEMVER_ROOT / "index.js", dest / "index.js")
    if include_fixtures:
        shutil.copytree(SEMVER_ROOT / "test" / "fixtures", dest / "test" / "fixtures")


_FIXTURE_DRIVER = r"""
const semver = require('./index.js');
const comparisons = require('./test/fixtures/comparisons.js');
const equality = require('./test/fixtures/equality.js');
const increments = require('./test/fixtures/increments.js');
const invalidVersions = require('./test/fixtures/invalid-versions.js');
const rangeInclude = require('./test/fixtures/range-include.js');
const rangeExclude = require('./test/fixtures/range-exclude.js');
const rangeParse = require('./test/fixtures/range-parse.js');
const rangeIntersection = require('./test/fixtures/range-intersection.js');
const compIntersection = require('./test/fixtures/comparator-intersection.js');
const vGt = require('./test/fixtures/version-gt-range.js');
const vLt = require('./test/fixtures/version-lt-range.js');
const vNotGt = require('./test/fixtures/version-not-gt-range.js');
const vNotLt = require('./test/fixtures/version-not-lt-range.js');

let total = 0;
let ok = 0;
const failures = [];

function check(group, idx, actual, expected) {
  total++;
  const a = JSON.stringify(actual);
  const e = JSON.stringify(expected);
  if (a === e) ok++;
  else if (failures.length < 20) failures.push(group + '[' + idx + ']: got ' + a + ' exp ' + e);
}

comparisons.forEach(([v0, v1, opts], i) => {
  check('gt', i, semver.gt(v0, v1, opts), true);
  check('lt', i, semver.lt(v1, v0, opts), true);
  check('gte', i, semver.gte(v0, v1, opts), true);
  check('lte', i, semver.lte(v1, v0, opts), true);
  check('cmp', i, semver.compare(v0, v1, opts), 1);
  check('rcmp', i, semver.rcompare(v0, v1, opts), -1);
  check('neq', i, semver.neq(v0, v1, opts), true);
  check('eq', i, semver.eq(v0, v1, opts), false);
});
equality.forEach(([v0, v1, opts], i) => {
  check('eq_t', i, semver.eq(v0, v1, opts), true);
  check('neq_f', i, semver.neq(v0, v1, opts), false);
  check('cmp0', i, semver.compare(v0, v1, opts), 0);
  check('gte_t', i, semver.gte(v0, v1, opts), true);
  check('lte_t', i, semver.lte(v0, v1, opts), true);
});
invalidVersions.forEach(([v, opts], i) => {
  check('invalid_v', i, semver.valid(v, opts), null);
  check('invalid_p', i, semver.parse(v, opts), null);
});
increments.forEach(([v, rel, exp, opts, id, idBase], i) => {
  check('inc', i, semver.inc(v, rel, opts, id, idBase), exp);
});
rangeInclude.forEach(([range, ver, opts], i) => {
  check('sat_t', i, semver.satisfies(ver, range, opts), true);
});
rangeExclude.forEach(([range, ver, opts], i) => {
  check('sat_f', i, semver.satisfies(ver, range, opts), false);
});
rangeParse.forEach(([input, exp, opts], i) => {
  check('rparse', i, semver.validRange(input, opts), exp);
});
rangeIntersection.forEach(([r0, r1, exp, opts], i) => {
  check('rinter', i, semver.intersects(r0, r1, opts), exp);
});
compIntersection.forEach(([c0, c1, exp, opts], i) => {
  const a = new semver.Comparator(c0, opts);
  const b = new semver.Comparator(c1, opts);
  check('cinter', i, a.intersects(b, opts), exp);
});
vGt.forEach(([r, v, opts], i) => check('gtr_t', i, semver.gtr(v, r, opts), true));
vLt.forEach(([r, v, opts], i) => check('ltr_t', i, semver.ltr(v, r, opts), true));
vNotGt.forEach(([r, v, opts], i) => check('gtr_f', i, semver.gtr(v, r, opts), false));
vNotLt.forEach(([r, v, opts], i) => check('ltr_f', i, semver.ltr(v, r, opts), false));

console.log('FIXTURES:' + ok + '/' + total);
for (const f of failures) console.log('FAIL ' + f);
"""


_EXTENDED_API_DRIVER = r"""
const semver = require('./index.js');
const lines = [];
function log(k, v) {
  let s;
  try {
    if (v === null) s = 'null';
    else if (v === undefined) s = 'undefined';
    else if (typeof v === 'object' && v && typeof v.version === 'string') s = v.version;
    else if (typeof v === 'object' && v && typeof v.format === 'function') s = v.format();
    else s = JSON.stringify(v);
  } catch (e) { s = 'ERR:' + e.name; }
  lines.push(k + '=' + s);
}
function tryLog(k, fn) {
  try { log(k, fn()); } catch (e) { lines.push(k + '=THROW:' + e.name); }
}

const coerceCases = [
  ['42', undefined], ['42.6.7.9.3-alpha', undefined], ['v2', undefined],
  ['1.2.3.4', { rtl: true }], ['1.2.3.4-rc', { rtl: true, includePrerelease: true }],
  ['foo 1.2.3-beta.1+build.2 bar', { includePrerelease: true }],
  ['1.2.3.4.5', { rtl: false }], [1, undefined], [null, undefined],
  ['no version', undefined], ['99999999999999999999', undefined],
  ['v1.2', undefined], ['1.2.3.4-alpha.1', { includePrerelease: true }],
];
coerceCases.forEach(([v, o], i) => tryLog('coerce_' + i, () => semver.coerce(v, o)));

const diffCases = [
  ['1.2.3', '2.0.0'], ['1.2.3', '1.3.0'], ['1.2.3', '1.2.4'],
  ['1.2.3', '1.2.3'], ['1.2.3', '2.0.0-alpha.1'], ['1.2.3', '1.3.0-alpha.1'],
  ['1.2.3', '1.2.4-alpha.1'], ['1.2.3-alpha.1', '1.2.3-alpha.2'],
  ['1.2.3-alpha.1', '1.2.3'], ['1.2.3-alpha.1', '1.2.4-alpha.1'],
  ['1.2.3-0', '1.2.3-1'], ['1.2.3+a', '1.2.3+b'], ['1.2.3-0', '2.0.0-0'],
];
diffCases.forEach(([a, b], i) => tryLog('diff_' + i, () => semver.diff(a, b)));

['1.2.3', 'v2.4.6-alpha.1+b.2', '0.0.0-0', '  =v3.5.7  '].forEach((v, i) => {
  tryLog('major_' + i, () => semver.major(v, true));
  tryLog('minor_' + i, () => semver.minor(v, true));
  tryLog('patch_' + i, () => semver.patch(v, true));
  tryLog('pre_' + i, () => semver.prerelease(v, true));
  tryLog('clean_' + i, () => semver.clean(v));
});

log('cmpBuild_1', semver.compareBuild('1.0.0+build.1', '1.0.0+build.2'));
log('cmpBuild_2', semver.compareBuild('1.0.0+build.10', '1.0.0+build.2'));
log('cmpBuild_3', semver.compareBuild('1.0.0+alpha', '1.0.0+1'));
log('cmpBuild_4', semver.compareBuild('1.0.0', '1.0.0+build.1'));
log('cmpBuild_5', semver.compareBuild('1.0.0+a.1', '1.0.0+a.1'));
log('cmpLoose_1', semver.compareLoose('v1.0.0', '1.0.0alpha1'));
log('cmpId_1', semver.compareIdentifiers('2', '10'));
log('cmpId_2', semver.compareIdentifiers('1', 'alpha'));
log('rcmpId_1', semver.rcompareIdentifiers('2', '10'));

const unsorted = ['1.2.3', '0.0.1', '1.2.3-alpha.2', '1.2.3-alpha.1', '1.2.3+b', '1.2.3+a', '2.0.0'];
log('sort', semver.sort(unsorted.slice()));
log('rsort', semver.rsort(unsorted.slice()));

const vers = ['1.0.0', '1.2.3', '1.2.4-alpha.1', '1.3.0', '2.0.0', '2.1.0'];
log('maxSat_1', semver.maxSatisfying(vers, '^1.0.0'));
log('maxSat_2', semver.maxSatisfying(vers, '^1.2.4-alpha.0', { includePrerelease: true }));
log('maxSat_3', semver.maxSatisfying(vers, '>=5.0.0'));
log('minSat_1', semver.minSatisfying(vers, '>=1.2.0 <2.0.0'));
log('minSat_2', semver.minSatisfying(vers, '>=9.0.0'));
['*', '^1.2.3', '~1.2', '>=1.0.0 <2.0.0', '>1.0.0', '1.2.x - 2.0.0', '<0.0.0'].forEach((r, i) => {
  tryLog('minVer_' + i, () => semver.minVersion(r));
});

['^1.2.3', '~1.2 || >=2.0.0', '1.x', '*'].forEach((r, i) => log('tocomp_' + i, semver.toComparators(r)));
log('simp_1', semver.simplifyRange(['1.0.0', '1.0.1', '1.0.2', '1.0.3'], '1.0.0 || 1.0.1 || 1.0.2 || 1.0.3'));
log('simp_2', semver.simplifyRange(['1.0.0', '1.0.1', '1.0.2', '1.0.3'], '1.0.1 || 1.0.2'));
log('simp_3', semver.simplifyRange(['1.0.0', '1.0.1', '1.0.2', '1.0.3'], '>=1.0.2'));
log('simp_4', semver.simplifyRange(['1.0.0', '1.0.1', '1.0.2', '1.0.3'], '<=1.0.1'));
log('simp_5', semver.simplifyRange(['1.0.0', '1.0.1', '1.0.2', '1.0.3'], '1.0.0'));

const subsetCases = [
  ['^1.2.3', '^1.0.0'], ['^1.0.0', '^1.2.3'], ['1.2.3', '^1.0.0'],
  ['>=1.2.0 <2.0.0', '>=1.0.0 <3.0.0'], ['^1.2.3 || ^2.0.0', '>=1.0.0'],
  ['^1.2.3-alpha.1', '^1.0.0'], ['<1.0.0 >2.0.0', '^5.0.0'],
  ['*', '*'], ['>=1.0.0', '*'], ['^1.2.3', '1.2.3'],
];
subsetCases.forEach(([a, b], i) => log('subset_' + i, semver.subset(a, b)));
log('subset_pre', semver.subset('^1.2.3-alpha.1', '^1.0.0', { includePrerelease: true }));

log('outside_gt', semver.outside('2.0.0', '^1.0.0', '>'));
log('outside_lt', semver.outside('0.5.0', '^1.0.0', '<'));
log('outside_in', semver.outside('1.5.0', '^1.0.0', '>'));
tryLog('outside_bad', () => semver.outside('1.5.0', '^1.0.0', 'x'));

const s1 = new semver.SemVer('1.2.3-alpha.1+build.5');
const s2 = new semver.SemVer(s1);
log('sv_same', s1 === s2);
log('sv_fmt', s1.format());
log('sv_str', String(s1));
log('sv_inc', s1.inc('prerelease', 'alpha').version);
const c1 = new semver.Comparator('>=1.2.3');
const c2 = new semver.Comparator('');
log('comp_any', c2.semver === semver.Comparator.ANY);
log('comp_test', c1.test('1.2.3') && !c1.test('1.2.2'));
const r1 = new semver.Range('^1.2.3');
const r2 = new semver.Range(r1);
log('rng_same', r1 === r2);
log('rng_prop', r1.range);
log('rng_comp', new semver.Range(c1).format());
log('spec', semver.SEMVER_SPEC_VERSION);
log('reltypes', semver.RELEASE_TYPES);
log('re_len_match', semver.re.length === semver.src.length);
console.log(lines.join('\n'));
"""


@unittest.skipUnless(_has_node_ts(), "Node.js + TypeScript required")
class TsPythonMultiFileAndSemverTests(unittest.TestCase):
    def _diff(self, files: dict[str, str], entry: str):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for rel, code in files.items():
                p = root / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(code, encoding="utf-8")
            out = root / "out"
            rep = migrate([root / entry], out, entry=root / entry, compare=True, trusted=True)
            self.assertEqual(validate_against_schema(rep, "ts-python-v1"), [])
            self.assertEqual(rep["status"], "tested-only")
            self.assertEqual(rep["traps"], {})
            self.assertFalse(rep["proof"])
            return rep

    def test_cjs_cyclic_and_nested_relative_requires(self):
        self._diff(
            {
                "internal/counter.js": """
                exports = module.exports = {};
                let n = 0;
                exports.next = () => {
                    n++;
                    return n;
                };
                """,
                "models/a.js": """
                const { next } = require('../internal/counter');
                class NodeA {
                    constructor(name) {
                        this.name = name;
                        this.id = next();
                    }
                    makePeer(peerName) {
                        return new NodeB(peerName);
                    }
                }
                module.exports = NodeA;
                const NodeB = require('./b');
                """,
                "models/b.js": """
                const { next } = require('../internal/counter');
                class NodeB {
                    constructor(name) {
                        this.name = name;
                        this.id = next();
                    }
                    backToA(aName) {
                        return new NodeA(aName);
                    }
                }
                module.exports = NodeB;
                const NodeA = require('./a');
                """,
                "entry.js": """
                const NodeA = require('./models/a');
                const a = new NodeA('root');
                const b = a.makePeer('child');
                const a2 = b.backToA('leaf');
                console.log(a.name, a.id, b.name, b.id, a2.name, a2.id);
                """,
            },
            entry="entry.js",
        )

    def test_esm_relative_default_namespace_reexport_and_collisions(self):
        self._diff(
            {
                "math/add.mjs": """
                const helper = 10;
                export default function add(a, b) {
                    return a + b + helper;
                }
                export function scale(x) {
                    return x * helper;
                }
                """,
                "math/index.mjs": """
                const helper = 100;
                export { default as addWithOffset, scale as timesTen } from './add.mjs';
                export const base = helper;
                """,
                "main.mjs": """
                import * as M from './math/index.mjs';
                import addFn, { scale } from './math/add.mjs';
                const helper = 1;
                console.log(M.addWithOffset(2, 3), M.timesTen(4), M.base, addFn(1, 2), scale(3), helper);
                """,
            },
            entry="main.mjs",
        )

    def test_js_edge_semantics_symbol_static_get_new_dowhile_label_regex(self):
        self._diff(
            {
                "edges.js": """
                const TAG = Symbol('tag');
                class Box {
                    static get TAG() { return TAG; }
                    constructor(v) {
                        if (v instanceof Box) return v;
                        this.v = v;
                    }
                }
                const b1 = new Box(42);
                const b2 = new Box(b1);
                console.log(b1 === b2, typeof Box.TAG, b1.v);

                let i = 0;
                const seen = [];
                do {
                    if (i === 1) continue;
                    seen.push(i);
                } while (++i < 4);
                console.log(seen.join(','));

                const hits = [];
                OUTER: for (const a of [1, 2, 3]) {
                    for (const b of [10, 20]) {
                        if (a === 2 && b === 10) continue OUTER;
                        hits.push(a + ':' + b);
                    }
                }
                console.log(hits.join(','));

                const rx = /(\\d+)(?:-([a-z]+))?/g;
                const m1 = rx.exec('12 34-ok');
                const m2 = rx.exec('12 34-ok');
                console.log(m1[1], m1[2] === undefined, m1.index, m2[1], m2[2], m2.index, rx.lastIndex);

                const noop = () => {};
                noop(1, 2, 3);
                const curried = (prefix) => (match, g1) => {
                    return prefix + ':' + g1;
                };
                console.log('a1b2'.replace(/[a-z](\\d)/g, curried('X')));
                console.log(JSON.stringify([1.0, -1.0, 0.0, 2.5]));
                """,
            },
            entry="edges.js",
        )

    @pytest.mark.upstream_checkout
    @unittest.skipUnless(SEMVER_ROOT.is_dir(), "unmodified node-semver 7.6.3 checkout required")
    def test_node_semver_index_entry_zero_traps(self):
        entry = SEMVER_ROOT / "index.js"
        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            rep = migrate([entry], out, entry=entry)
            self.assertEqual(validate_against_schema(rep, "ts-python-v1"), [])
            self.assertEqual(rep["status"], "compiled")
            self.assertEqual(rep["traps"], {})
            self.assertEqual(rep["errors"], [])
            self.assertEqual(rep["counts"]["files"], 45)
            self.assertFalse(rep["proof"])

    @pytest.mark.upstream_checkout
    @unittest.skipUnless(SEMVER_ROOT.is_dir(), "unmodified node-semver 7.6.3 checkout required")
    def test_node_semver_upstream_fixtures_and_extended_apis_match_node(self):
        with TemporaryDirectory() as tmp:
            work = Path(tmp) / "semver"
            _copy_semver_sources(work, include_fixtures=True)

            fix_entry = work / "fixture_driver.js"
            fix_entry.write_text(_FIXTURE_DRIVER, encoding="utf-8")
            fix_out = Path(tmp) / "out_fixtures"
            fix_rep = migrate([fix_entry], fix_out, entry=fix_entry, compare=True, trusted=True)
            self.assertEqual(validate_against_schema(fix_rep, "ts-python-v1"), [])
            self.assertEqual(fix_rep["status"], "tested-only")
            self.assertEqual(fix_rep["traps"], {})
            self.assertEqual(fix_rep["comparison"]["matched"], 1)
            self.assertEqual(fix_rep["comparison"]["cases"][0]["actual"]["stdout"], "FIXTURES:1236/1236\n")

            ext_entry = work / "ext_driver.js"
            ext_entry.write_text(_EXTENDED_API_DRIVER, encoding="utf-8")
            ext_out = Path(tmp) / "out_ext"
            ext_rep = migrate([ext_entry], ext_out, entry=ext_entry, compare=True, trusted=True)
            self.assertEqual(validate_against_schema(ext_rep, "ts-python-v1"), [])
            self.assertEqual(ext_rep["status"], "tested-only")
            self.assertEqual(ext_rep["traps"], {})
            self.assertEqual(ext_rep["comparison"]["matched"], 1)

    def test_adapters_flag_replaces_would_be_trap(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "app.ts"
            src.write_text(
                'const host = require("os");\n'
                'console.log(process.version, host.sep());\n',
                encoding="utf-8",
            )
            # Without --adapters: traps cleanly with exit code 70.
            out_trap = root / "out_trap"
            rep_trap = migrate([src], out_trap, use_daemon=False)
            self.assertIn("process.version", rep_trap["traps"])
            self.assertIn("require(os)", rep_trap["traps"])
            trap_proc = subprocess.run([sys.executable, str(out_trap / "migrated.py")], capture_output=True, text=True)
            self.assertEqual(trap_proc.returncode, TRAP_EXIT_CODE)

            # With --adapters: replaces both would-be traps cleanly via stdlib_bridge.
            adapters_file = root / "adapters.json"
            adapters_file.write_text(
                json.dumps({
                    "schema": 1,
                    "rules": [
                        {
                            "id": "ts.process.version",
                            "source_lang": "ts",
                            "target_lang": "python",
                            "source_symbol": "process.version",
                            "target_template": "'v22-adapted'",
                        },
                        {
                            "id": "ts.require.os",
                            "source_lang": "ts",
                            "target_lang": "python",
                            "source_symbol": "require(os)",
                            "target_template": "JSObj({{'sep': lambda: 'SLASH'}})",
                        },
                    ],
                }),
                encoding="utf-8",
            )
            out_adapted = root / "out_adapted"
            rc = ts_cli.main([str(src), "--out", str(out_adapted), "--adapters", str(adapters_file), "--no-daemon"])
            self.assertEqual(rc, 0)
            rep = json.loads((out_adapted / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(validate_against_schema(rep, "ts-python-v1"), [])
            self.assertEqual(rep["traps"], {})
            self.assertEqual(len(rep["adapters_applied"]), 2)
            self.assertEqual(rep["adapters"]["applicable_rule_ids"], ["ts.process.version", "ts.require.os"])
            run_proc = subprocess.run([sys.executable, str(out_adapted / "migrated.py")], capture_output=True, text=True)
            self.assertEqual(run_proc.returncode, 0)
            self.assertEqual(run_proc.stdout.strip(), "v22-adapted SLASH")

            # Invalid adapter file fails cleanly.
            bad_adapters = root / "bad_adapters.json"
            bad_adapters.write_text('{"schema": 1, "rules": [{"bad": true}]}', encoding="utf-8")
            with self.assertRaises(RouteError):
                migrate([src], root / "out_bad", adapters=bad_adapters, use_daemon=False)


if __name__ == "__main__":
    unittest.main()

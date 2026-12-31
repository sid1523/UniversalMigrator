"""Count skipped test cases in pytest's JUnit report for a runner's skip budget."""
import argparse
from pathlib import Path
import re
from xml.etree import ElementTree

TOOL_SKIP_PATTERN = (
    r'(?<![A-Za-z0-9_])(clang|c#|csharp|\.net|dotnet|jdk|java|node|typescript|rustc|gcc|g\+\+|'
    r'cmake|ninja|z3|llvmlite|ed25519|cython|pygments|numpy|pandas|fastapi|httpx|'
    r'toolchain unavailable|sanitizer compiler unavailable|'
    r'no working verification toolchain|no working ubsan toolchain|'
    r'rustc native linker unavailable|cargo or rust native linker unavailable|'
    r'lld unavailable)(?![A-Za-z0-9_])'
)


def check_report(report_path: Path, max_skips: int, forbid_patterns: list[str] | None = None) -> tuple[int, int, list[tuple[str, str]]]:
    """Return (total, skip_count, forbidden_hits) from a JUnit XML report."""
    tests = list(ElementTree.parse(report_path).iter('testcase'))
    if not tests:
        raise ValueError('JUnit report has no collected test cases')
    compiled = [re.compile(p, re.IGNORECASE) for p in (forbid_patterns or ())]
    skipped = [test for test in tests if test.find('skipped') is not None]
    forbidden_hits: list[tuple[str, str]] = []
    for test in skipped:
        node = test.find('skipped')
        msg = (node.get('message') or '') if node is not None else ''
        name = f"{test.get('classname')}.{test.get('name')}"
        if any(rx.search(msg) for rx in compiled):
            forbidden_hits.append((name, msg))
    return len(tests), len(skipped), forbidden_hits


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report', type=Path)
    parser.add_argument('--max-skips', required=True, type=int)
    parser.add_argument('--forbid-skip-pattern', action='append', default=[],
                        help='Regex matched case-insensitively against skip messages; fail on any match')
    parser.add_argument('--require-zero-tool-skips', action='store_true',
                        help='Fail if any skipped test cites a missing compiler, runtime, or Python tool extra')
    options = parser.parse_args(argv)
    if options.max_skips < 0:
        parser.error('--max-skips must be nonnegative')
    patterns = list(options.forbid_skip_pattern)
    if options.require_zero_tool_skips:
        patterns.append(TOOL_SKIP_PATTERN)
    tests = list(ElementTree.parse(options.report).iter('testcase'))
    if not tests:
        parser.error('JUnit report has no collected test cases')
    skipped = [test for test in tests if test.find('skipped') is not None]
    for test in skipped:
        node = test.find('skipped')
        msg = (node.get('message') or '') if node is not None else ''
        print(f"{test.get('classname')}.{test.get('name')} — {msg}")
    total, skip_count, forbidden_hits = check_report(options.report, options.max_skips, patterns)
    for name, msg in forbidden_hits:
        print(f'FORBIDDEN TOOL SKIP: {name} — {msg}')
    print(f'{skip_count} skipped / {total} collected; budget {options.max_skips}; forbidden hits {len(forbidden_hits)}')
    return int(skip_count > options.max_skips or bool(forbidden_hits))


if __name__ == '__main__':
    raise SystemExit(main())

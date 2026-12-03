"""Count skipped test cases in pytest's JUnit report for a runner's skip budget."""
import argparse
from pathlib import Path
from xml.etree import ElementTree


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report', type=Path)
    parser.add_argument('--max-skips', required=True, type=int)
    options = parser.parse_args()
    if options.max_skips < 0:
        parser.error('--max-skips must be nonnegative')
    tests = list(ElementTree.parse(options.report).iter('testcase'))
    if not tests:
        parser.error('JUnit report has no collected test cases')
    skipped = [test for test in tests if test.find('skipped') is not None]
    for test in skipped:
        print(f"{test.get('classname')}.{test.get('name')} — {test.find('skipped').get('message')}")
    print(f'{len(skipped)} skipped / {len(tests)} collected; budget {options.max_skips}')
    return int(len(skipped) > options.max_skips)


if __name__ == '__main__':
    raise SystemExit(main())

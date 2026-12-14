"""Plot successful unchanged-source comparisons and detect a decline."""
import argparse
from html import escape
import json
from pathlib import Path


def score(path, *, expected_archives=None, expected_pairs=None):
    report = json.loads(path.read_text(encoding='utf-8'))
    pairs = report['portable_pairs']
    attempted = sum(row['attempted'] for row in pairs)
    if ((expected_archives is not None and report['archives_verified'] != expected_archives)
            or (expected_pairs is not None and attempted != expected_pairs)
            or report['archives_verified'] <= 0 or attempted <= 0):
        raise ValueError(f'incomplete development corpus report: {path}')
    return sum(row['equivalence'] for row in pairs), attempted


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('current', type=Path)
    parser.add_argument('plot', type=Path)
    parser.add_argument('history', type=Path, nargs='*', help='past reports in chronological order')
    parser.add_argument('--expected-archives', type=int, default=64)
    parser.add_argument('--expected-pairs', type=int, default=320)
    parser.add_argument('--overwrite', action='store_true')
    options = parser.parse_intermixed_args()
    measured = [score(path, expected_archives=options.expected_archives, expected_pairs=options.expected_pairs)
                for path in (*options.history, options.current)]
    scores = [value for value, _ in measured]
    total_pairs = measured[-1][1]
    peak = max(max(scores), 1)
    points = [(45 + int(i * 630 / max(len(scores) - 1, 1)), 183 - int(value / peak * 130))
              for i, value in enumerate(scores)]
    coordinates = ' '.join(f'{x},{y}' for x, y in points)
    mode = 'w' if options.overwrite else 'x'
    with options.plot.open(mode, encoding='utf-8') as plot:
        plot.write('<svg xmlns="http://www.w3.org/2000/svg" width="720" height="225" viewBox="0 0 720 225">'
                   '<title>Unchanged-source comparisons that matched</title>'
                   '<rect width="720" height="225" fill="white"/>'
                   f'<text x="45" y="24" font-family="sans-serif" font-size="17">Matched comparisons out of {total_pairs}</text>'
                   '<path d="M45 42V183H675" fill="none" stroke="#475569"/>'
                   f'<polyline points="{coordinates}" fill="none" stroke="#2563eb" stroke-width="2"/>')
        for (x, y), value in zip(points, scores, strict=True):
            plot.write(f'<circle cx="{x}" cy="{y}" r="4" fill="#2563eb"/>'
                       f'<text x="{x}" y="{y - 10}" text-anchor="middle" font-family="sans-serif">{escape(str(value))}</text>')
        plot.write('</svg>\n')
    latest = scores[-1]
    previous = scores[-2] if len(scores) > 1 else None
    print(f'Matched **{latest}/{total_pairs}** unchanged-source comparisons.')
    if previous is not None:
        print(f'Previous complete report matched **{previous}/{total_pairs}**.')
    return int(previous is not None and latest < previous)


if __name__ == '__main__':
    raise SystemExit(main())

"""Plot successful unchanged-source comparisons and detect a decline."""
import argparse
from html import escape
import json
from pathlib import Path


def score(path):
    report = json.loads(path.read_text(encoding='utf-8'))
    pairs = report['portable_pairs']
    if (report['archives_verified'] != 64 or sum(row['attempted'] for row in pairs) != 320):
        raise ValueError(f'incomplete development corpus report: {path}')
    return sum(row['equivalence'] for row in pairs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('current', type=Path)
    parser.add_argument('plot', type=Path)
    parser.add_argument('history', type=Path, nargs='*', help='past reports in chronological order')
    options = parser.parse_intermixed_args()
    scores = [score(path) for path in (*options.history, options.current)]
    peak = max(max(scores), 1)
    points = [(45 + int(i * 630 / max(len(scores) - 1, 1)), 183 - int(value / peak * 130))
              for i, value in enumerate(scores)]
    coordinates = ' '.join(f'{x},{y}' for x, y in points)
    with options.plot.open('x', encoding='utf-8') as plot:
        plot.write('<svg xmlns="http://www.w3.org/2000/svg" width="720" height="225" viewBox="0 0 720 225">'
                   '<title>Unchanged-source comparisons that matched</title>'
                   '<rect width="720" height="225" fill="white"/>'
                   '<text x="45" y="24" font-family="sans-serif" font-size="17">Matched comparisons out of 320</text>'
                   '<path d="M45 42V183H675" fill="none" stroke="#475569"/>'
                   f'<polyline points="{coordinates}" fill="none" stroke="#2563eb" stroke-width="2"/>')
        for (x, y), value in zip(points, scores, strict=True):
            plot.write(f'<circle cx="{x}" cy="{y}" r="4" fill="#2563eb"/>'
                       f'<text x="{x}" y="{y - 10}" text-anchor="middle" font-family="sans-serif">{escape(str(value))}</text>')
        plot.write('</svg>\n')
    latest = scores[-1]
    previous = scores[-2] if len(scores) > 1 else None
    print(f'Matched **{latest}/320** unchanged-source comparisons.')
    if previous is not None:
        print(f'Previous complete report matched **{previous}/320**.')
    return int(previous is not None and latest < previous)


if __name__ == '__main__':
    raise SystemExit(main())

"""Build and compare bounded, manually adapted cores from the medium Python corpus."""
import argparse
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from importlib import import_module
from itertools import product
import json
from math import comb
from pathlib import Path
import subprocess
import sys
from types import ModuleType

from benchmark import invoke
from fetch import sha256
from python_pilot import run_adapted


CORPUS = Path(__file__).with_name('python-medium.json')


@dataclass(frozen=True)
class Probe:
    module: str
    core: str
    cases: tuple[tuple, ...]
    statement: Callable[..., str]
    upstream: Callable[..., object]


def print_call(name):
    def statement(*args):
        return f'print({name}({", ".join(map(repr, args))}))'
    return statement


def combination(n, r, index):
    return '\n'.join(f'print(combination_member({n}, {r}, {index}, {i}))' for i in range(r))


def cache_trace(capacity, ops):
    return f'''stamps = [0, 0, 0, 0, 0, 0]
ops = {ops!r}
used = 0
step = 0
while step < len(ops):
    operation = ops[step]
    if operation > 0:
        if stamps[operation] == 0:
            if used == {capacity}:
                drop = oldest(stamps)
                stamps[drop] = 0
            else:
                used += 1
        stamps[operation] = step + 1
    else:
        key = -operation
        if stamps[key] == 0:
            print(-1)
        else:
            print(key * 10)
            stamps[key] = step + 1
    step += 1
key = 1
while key < len(stamps):
    print(stamps[key] != 0)
    key += 1'''


def upstream_cache(module, capacity, ops):
    cache = module.LRUCache(capacity)
    observed = []
    for operation in ops:
        if operation > 0:
            cache[operation] = operation * 10
        else:
            try:
                observed.append(cache[-operation])
            except KeyError:
                observed.append(-1)
    return observed + [key in cache for key in range(1, 6)]


def roman_core():
    start = 'def encode(n: int) -> str:\n    if n == 0:\n        return "N"\n    result: str = ""\n'
    mapping = ((1000, 'M'), (900, 'CM'), (500, 'D'), (400, 'CD'), (100, 'C'), (90, 'XC'),
               (50, 'L'), (40, 'XL'), (10, 'X'), (9, 'IX'), (5, 'V'), (4, 'IV'), (1, 'I'))
    return start + ''.join(
        f'    while n >= {value}:\n        result = result + "{symbol}"\n        n -= {value}\n'
        for value, symbol in mapping
    ) + '    return result\n'


def signatures():
    prefixes = (b'\xff\xd8\xff\xe0', b'\x89PNG\r\n\x1a\n', b'GIF89a', b'RIFF0000WEBPVP8 ')
    inputs = [b'', b'plain text', bytes(range(32)), b'RIFF0000WAVEXXXX']
    for prefix in prefixes:
        inputs.extend(prefix[:i] for i in range(1, len(prefix) + 1))
        for i in range(len(prefix)):
            inputs.append(prefix[:i] + bytes((prefix[i] ^ 1,)) + prefix[i + 1:])
    return tuple((list(data),) for data in dict.fromkeys(inputs))


def upstream_image(module, data):
    for matcher in (module.Jpeg, module.Png, module.Gif, module.Webp):
        detector = matcher()
        if detector.match(bytes(data)):
            return detector.extension
    return 'unknown'


def probes():
    triples = ((0, 0, 0), (0, 9, 100), (1, 0, 0), (1, 0, 5), (1, 2, 0), (2, 0, 0), (2**40, 0, 0))
    arrays = ([], [0], [1], [0, 1], [1, 1, 2], [2, 1, 0, 3], [4, 4, 4, 4, 4])
    return {
        'python-semver': Probe('semver', '''def compare(a: int, b: int, c: int, x: int, y: int, z: int) -> int:
    if a < x or (a == x and b < y) or (a == x and b == y and c < z):
        return -1
    if a > x or (a == x and b > y) or (a == x and b == y and c > z):
        return 1
    return 0
''', tuple(a + b for a, b in product(triples, repeat=2)), print_call('compare'),
        lambda m, a, b, c, x, y, z: m.Version(a, b, c).compare(m.Version(x, y, z))),
        'humanize': Probe('humanize.number', '''def ordinal(n: int) -> str:
    last_two: int = n % 100
    last: int = n % 10
    if last_two >= 11 and last_two <= 13:
        return f"{n}th"
    if last == 1:
        return f"{n}st"
    if last == 2:
        return f"{n}nd"
    if last == 3:
        return f"{n}rd"
    return f"{n}th"
''', tuple((n,) for n in (*range(-27, 29), 100, 101, 102, 103, 111, 112, 113, 123456789)),
        print_call('ordinal'), lambda m, n: m.ordinal(n)),
        'more-itertools': Probe('more_itertools', '''def choose(n: int, r: int) -> int:
    if r > n:
        return 0
    result: int = 1
    k: int = 1
    while k <= r:
        result = result * (n - k + 1) // k
        k += 1
    return result

def combination_member(n: int, r: int, index: int, position: int) -> int:
    if index < 0:
        index += choose(n, r)
    candidate: int = 0
    selected: int = 0
    block: int = 0
    while selected <= position:
        block = choose(n - candidate - 1, r - selected - 1)
        if index < block:
            if selected == position:
                return candidate
            selected += 1
        else:
            index -= block
        candidate += 1
    return -1
''', tuple((n, r, i) for n, r in ((0, 0), (1, 1), (4, 2), (5, 3), (7, 4), (10, 3))
           for i in sorted({-comb(n, r), -1, 0, comb(n, r)//2, comb(n, r)-1})),
        combination, lambda m, n, r, i: m.nth_combination(range(n), r, i)),
        'boltons': Probe('boltons.mathutils', '''def boundary(options: list[int], x: int, ceiling: bool) -> int:
    low: int = 0
    high: int = len(options)
    middle: int = 0
    while low < high:
        middle = (low + high) // 2
        if options[middle] < x or (not ceiling and options[middle] == x):
            low = middle + 1
        else:
            high = middle
    if ceiling:
        return options[low]
    return options[low - 1]
''', tuple((options, x, ceiling) for options in ([-10, 0, 0, 5, 10], [-10, -10, 10], [0])
           for x in range(options[0], options[-1]+1) for ceiling in (True, False)),
        print_call('boundary'), lambda m, options, x, ceiling: (m.ceil if ceiling else m.floor)(x, options)),
        'base58': Probe('base58', '''def base58_digit(c: int) -> int:
    if c <= 57:
        return c - 49
    if c <= 72:
        return c - 56
    if c <= 78:
        return c - 57
    if c <= 90:
        return c - 58
    if c <= 107:
        return c - 64
    return c - 65

def decode(data: list[int]) -> int:
    total: int = 0
    i: int = 0
    while i < len(data):
        total = total * 58 + base58_digit(data[i])
        i += 1
    return total
''', tuple((list(data),) for data in (
            b'', b'111', b'zzzzzzzzzz', b'1BvBMSEYst',
            *(bytes((c,)) for c in b'123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz'))),
        print_call('decode'), lambda m, data: m.b58decode_int(bytes(data))),
        'textdistance': Probe('textdistance', '''def hamming(a: list[int], b: list[int], truncate: bool) -> int:
    if len(a) == 0 or len(b) == 0:
        return len(a) + len(b)
    i: int = 0
    count: int = 0
    while i < len(a) and i < len(b):
        if a[i] != b[i]:
            count += 1
        i += 1
    if not truncate:
        count += len(a) + len(b) - 2 * i
    return count
''', tuple(product(arrays, arrays, (False, True))), print_call('hamming'),
        lambda m, a, b, truncate: m.Hamming(truncate=truncate, external=False)(a, b)),
        'cachetools': Probe('cachetools', '''def oldest(stamps: list[int]) -> int:
    candidate: int = 0
    i: int = 1
    while i < len(stamps):
        if stamps[i] != 0 and (candidate == 0 or stamps[i] < stamps[candidate]):
            candidate = i
        i += 1
    return candidate
''', tuple(product((1, 2, 3), ([], [-1], [1, 2, -1, 3, -1, -2, -3],
        [1, 2, 1, 3, -1, -2, -3], [1, 2, 3, -2, 4, -4, 5, -2, -1, -3],
        [5, 5, 5, -4, -5, 4, 2, -4, 3, -5, -4, -2]))), cache_trace, upstream_cache),
        'roman': Probe('roman', roman_core(), tuple((n,) for n in (
            *range(31), 39, 40, 49, 50, 89, 90, 99, 100, 399, 400, 499, 500, 899, 900,
            999, 1000, 1666, 1984, 2026, 3999, 4000, 4444, 4999)),
            print_call('encode'), lambda m, n: m.toRoman(n)),
        'filetype.py': Probe('filetype.types.image', '''def match(data: list[int]) -> str:
    size: int = len(data)
    if size >= 3 and data[0] == 255 and data[1] == 216 and data[2] == 255:
        return "jpg"
    if size >= 4 and data[0] == 137 and data[1] == 80 and data[2] == 78 and data[3] == 71:
        return "png"
    if size >= 3 and data[0] == 71 and data[1] == 73 and data[2] == 70:
        return "gif"
    if size >= 14 and data[0] == 82 and data[1] == 73 and data[2] == 70 and data[3] == 70:
        if data[8] == 87 and data[9] == 69 and data[10] == 66 and data[11] == 80 and data[12] == 86 and data[13] == 80:
            return "webp"
    return "unknown"
''', signatures(), print_call('match'), upstream_image),
        'tqdm': Probe('tqdm.std', '''def pad_two(n: int) -> str:
    if n < 10:
        return f"0{n}"
    return f"{n}"

def interval(t: int) -> str:
    sign: str = ""
    if t < 0:
        sign = "-"
        t = -t
    minutes: int = (t // 60) % 60
    output_seconds: str = pad_two(t % 60)
    output_minutes: str = pad_two(minutes)
    hours: int = t // 3600
    if hours != 0:
        return f"{sign}{hours}:{output_minutes}:{output_seconds}"
    return f"{sign}{output_minutes}:{output_seconds}"
''', tuple((sign*n,) for sign, n in product((1, -1), (1, 9, 10, 59, 60, 61, 3599, 3600, 3601, 86400, 360001))) + ((0,),),
           print_call('interval'), lambda m, t: m.tqdm.format_interval(t)),
    }


def reference(name, root):
    probe = probes()[name]
    sys.path[:0] = [str(root / 'src'), str(root)]
    if name == 'humanize':
        # The release build writes this version-only module; the archive excludes it.
        version = ModuleType('humanize._version')
        version.__version__ = '0+snapshot'
        sys.modules[version.__name__] = version
    module = import_module(probe.module)
    if not Path(module.__file__).resolve().is_relative_to(root):
        raise ValueError(f'{probe.module} was imported from outside the pinned snapshot')
    rows = []
    for args in probe.cases:
        value = probe.upstream(module, *args)
        rows.append(list(map(str, value)) if isinstance(value, (tuple, list)) else [str(value)])
    print(json.dumps(rows))


def run(record, snapshots, work, configurations):
    name = record['repo'].split('/')[-1]
    folder = work / name
    folder.mkdir()
    probe = configurations[name]
    root = (snapshots / record['repo'] / 'source').resolve()
    if sha256(root / record['entry']) != record['selected_source_sha256']:
        raise ValueError(f'pinned source changed for {name}')
    command = [sys.executable, '-I', '-B', '-c',
               'import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); '
               'from python_medium import reference; reference(sys.argv[2], Path(sys.argv[3]))',
               str(Path(__file__).resolve().parent), name, str(root)]
    result = invoke(command, folder)
    if result.returncode:
        return {'repo': record['repo'], 'status': 'reference_failed', 'diagnostic': result.stderr.strip()}
    expected = json.loads(result.stdout)
    rows = [(probe.statement(*args), value) for args, value in zip(probe.cases, expected, strict=True)]
    try:
        outcome = run_adapted(name, folder, probe.core, rows)
    except (RuntimeError, subprocess.TimeoutExpired) as error:
        return {'repo': record['repo'], 'status': 'adaptation_failed', 'diagnostic': str(error)}
    return {'repo': record['repo'], 'commit': record['commit'], 'probe': probe.module, **outcome}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('unchanged_report', type=Path)
    parser.add_argument('snapshots', type=Path)
    parser.add_argument('work', type=Path, help='new directory for adapted programs and results')
    parser.add_argument('--jobs', type=int, default=1)
    parser.add_argument('--repo', action='append', help='repository name to rerun, without its owner')
    args = parser.parse_args()
    records = json.loads(args.unchanged_report.read_text(encoding='utf-8'))['repositories']
    expected = {r['repo']: r['commit'] for r in json.loads(CORPUS.read_text(encoding='utf-8'))}
    if {r['repo']: r['commit'] for r in records} != expected:
        parser.error('the unchanged report must describe the pinned medium corpus')
    if args.repo:
        records = [row for row in records if row['repo'].split('/')[-1] in args.repo]
        if len(records) != len(set(args.repo)):
            parser.error('one or more requested repository names are unknown')
    if args.jobs < 1:
        parser.error('--jobs must be positive')
    work = args.work.resolve()
    work.mkdir(parents=True)
    configurations = probes()
    with ThreadPoolExecutor(max_workers=args.jobs) as workers:
        results = list(workers.map(lambda row: run(row, args.snapshots, work, configurations), records))
    (work / 'adapted.json').write_text(json.dumps(results, indent=2) + '\n', encoding='utf-8')
    return int(any(result.get('status') or any(
        row.get('runtime', {}).get('status') != 'matched' for row in result.get('trials', ())
    ) for result in results))


if __name__ == '__main__':
    sys.exit(main())

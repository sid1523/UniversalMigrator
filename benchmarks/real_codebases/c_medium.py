"""Build pinned C references and migrate bounded C cores to five targets."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from itertools import product
import json
from pathlib import Path
import re
import subprocess
import sys

from benchmark import invoke, trial
from fetch import sha256
from python_pilot import check_runtime, output


CORPUS = Path(__file__).with_name('c-medium.json')
TARGETS = ('python', 'cpp', 'java', 'rust', 'csharp')
HEADERS = '#include <inttypes.h>\n#include <stdint.h>\n#include <stdio.h>\n'


@dataclass(frozen=True)
class Probe:
    portable: str
    upstream: str
    cases: tuple[tuple[tuple, tuple], ...]


def mirror(cases):
    return tuple((args, args) for args in cases)


def packed(cases):
    return tuple(((data, len(data), *extra), (int.from_bytes(data, 'little'), len(data), *extra))
                 for data, *extra in cases)


def c_literal(value):
    if isinstance(value, bytes):
        return '"' + ''.join(f'\\x{byte:02x}' for byte in value) + '"'
    return str(value)


def program(core, cases, *, scalar=False):
    if scalar:
        # The legacy C scalar frontend requires explicit long long literals.
        core = re.sub(r'\b[0-9]+\b', r'\g<0>LL', core)
    lines = [HEADERS, core, 'int main(void) {']
    for index, args in enumerate(cases):
        suffix = 'LL' if scalar else ''
        arguments = ', '.join(c_literal(value) + suffix for value in args)
        lines.append(f'    printf("%" PRId64 "\\n", (int64_t)({index}{suffix}));')
        lines.append(f'    printf("%" PRId64 "\\n", (int64_t)(probe({arguments})));')
    lines.extend(('    return 0;', '}'))
    return '\n'.join(lines) + '\n'


def tinyexpr():
    return Probe('''
int64_t probe(int64_t n, int64_t r, int64_t combination) {
    int64_t result = 1;
    int64_t i = 0;
    while (i < r) {
        result = result * (n - i);
        if (combination == 1) {
            result = result / (i + 1);
        }
        i = i + 1;
    }
    return result;
}
''', '''
#include "tinyexpr.c"
static int64_t probe(int n, int r, int combination) {
    char expression[64];
    int error;
    snprintf(expression, sizeof(expression), "%s(%d,%d)", combination ? "ncr" : "npr", n, r);
    double result = te_interp(expression, &error);
    if (error || !isfinite(result)) abort();
    return (int64_t)result;
}
''', mirror((n, r, mode) for n in (0, 1, 2, 4, 8, 12, 16)
            for r in range(n + 1) for mode in (0, 1)))


def genann():
    return Probe('''
int64_t probe(int64_t x, int64_t y, int64_t bias, int64_t w1, int64_t w2) {
    if (x * w1 + y * w2 - bias > 0) {
        return 1;
    }
    return 0;
}
''', '''
#include "genann.c"
static int64_t probe(int x, int y, int bias, int w1, int w2) {
    genann *ann = genann_init(2, 0, 0, 1);
    if (!ann) abort();
    double inputs[] = {x, y};
    ann->activation_output = genann_act_threshold;
    ann->weight[0] = bias;
    ann->weight[1] = w1;
    ann->weight[2] = w2;
    int64_t result = (int64_t)*genann_run(ann, inputs);
    genann_free(ann);
    return result;
}
''', mirror((x, y, bias, w1, w2) for (x, y), bias, (w1, w2)
            in product(((-5, 0), (-2, 3), (0, 0), (0, 9), (1, 1), (2, -1), (4, 5)),
                       (-4, 0, 4), ((0, 0), (1, 1), (2, -2), (-3, 1)))))


def vec():
    return Probe('''
int64_t push_capacity(int64_t length, int64_t capacity) {
    if (length == capacity) {
        if (capacity == 0) {
            return 1;
        }
        return capacity * 2;
    }
    return capacity;
}

int64_t probe(int64_t first, int64_t removed, int64_t compact, int64_t more) {
    int64_t capacity = 0;
    int64_t size = 0;
    int64_t trace = 0;
    while (size < first) {
        capacity = push_capacity(size, capacity);
        size = size + 1;
    }
    trace = capacity;
    size = size - removed;
    if (compact == 1) {
        capacity = size;
    }
    trace = trace * 1024 + capacity;
    while (more > 0) {
        capacity = push_capacity(size, capacity);
        size = size + 1;
        more = more - 1;
    }
    return (trace * 1024 + capacity) * 1024 + size;
}
''', '''
#include "src/vec.c"
static int64_t probe(int first, int removed, int compact, int more) {
    vec_int_t data;
    vec_init(&data);
    for (int i = 0; i < first; i++) {
        if (vec_push(&data, i)) abort();
    }
    int64_t trace = data.capacity;
    for (int i = 0; i < removed; i++) (void)vec_pop(&data);
    if (compact && vec_compact(&data)) abort();
    trace = trace * 1024 + data.capacity;
    for (int i = 0; i < more; i++) {
        if (vec_push(&data, i)) abort();
    }
    trace = (trace * 1024 + data.capacity) * 1024 + data.length;
    vec_deinit(&data);
    return trace;
}
''', mirror((n, removed, compact, extra) for n in (0, 1, 3, 7, 8, 17, 33)
            for removed, compact, extra in product(sorted({0, n // 2, n}), (0, 1), (0, 1, 9))))


def map_probe():
    return Probe('''
int64_t xor_ascii(int64_t value, int64_t byte) {
    int64_t low = 0;
    int64_t bit = 1;
    while (byte > 0) {
        if (value % 2 != byte % 2) {
            low = low + bit;
        }
        value = value / 2;
        byte = byte / 2;
        bit = bit * 2;
    }
    return value * bit + low;
}

int64_t probe(int64_t key_bytes, int64_t length, int64_t buckets) {
    int64_t hash = 5381;
    while (length > 0) {
        hash = xor_ascii((hash * 33) % 4294967296, key_bytes % 256);
        key_bytes = key_bytes / 256;
        length = length - 1;
    }
    return hash * 1024 + hash % buckets;
}
''', '''
#include "src/map.c"
static int64_t probe(const char *key, int length, int buckets) {
    map_base_t map = {0};
    if ((int)strlen(key) != length || sizeof(unsigned) != 4) abort();
    map.nbuckets = buckets;
    unsigned hash = map_hash(key);
    return (int64_t)hash * 1024 + map_bucketidx(&map, hash);
}
''', packed((s, count) for s, count in product(
        (b'', b'a', b'A', b'abc', b'cba', b'map', b'map ', b'0', b'ZZZZZZZ', b'~sevend', b'abcDEF!'),
        (1, 2, 4, 16, 64, 256))))


def optparse():
    return Probe('''
int64_t probe(int64_t packed_arg, int64_t length) {
    int64_t trace = 1;
    int64_t next_arg = 1;
    int64_t code = 0;
    if (length >= 2 && packed_arg % 256 == 45) {
        packed_arg = packed_arg / 256;
        length = length - 1;
        if (packed_arg % 256 == 45) {
            if (length == 1) {
                next_arg = 2;
            }
        } else {
            next_arg = 2;
            while (length > 0) {
                code = packed_arg % 256;
                if (code != 97 && code != 98 && code != 99) {
                    return (trace * 128 + 63) * 10 + next_arg;
                }
                trace = trace * 128 + code;
                packed_arg = packed_arg / 256;
                length = length - 1;
            }
        }
    }
    return trace * 10 + next_arg;
}
''', '''
#define OPTPARSE_IMPLEMENTATION
#include "optparse.h"
static int64_t probe(const char *arg, int len) {
    char item[9] = {0};
    char program_name[] = "probe";
    char *argv[] = {program_name, item, NULL};
    struct optparse state;
    memcpy(item, arg, (size_t)len);
    optparse_init(&state, argv);
    state.permute = 0;
    int64_t trace = 1;
    int code;
    while ((code = optparse(&state, "abc")) != -1) trace = trace * 128 + code;
    return trace * 10 + state.optind;
}
''', packed((value,) for value in (
        b'', b'-', b'--', b'--ab', b'bare', b'-a', b'-b', b'-c', b'-ab', b'-cba', b'-bbbbbb',
        b'-aaaaaa', b'-x', b'-bxa', b'-acbx', b'-a-b', b'-Zc', b'-0')))


def inih():
    return Probe('''
int64_t probe(int64_t data, int64_t length, int64_t mode) {
    int64_t i = 0;
    int64_t code = 0;
    int64_t space = 0;
    while (i < length) {
        code = data % 256;
        if ((mode == 1 && (code == 58 || code == 61)) || (mode == 2 && code == 93)) {
            return i;
        }
        if (space == 1 && code == 59) {
            return i;
        }
        if (code == 32 || (code >= 9 && code <= 13)) {
            space = 1;
        } else {
            space = 0;
        }
        data = data / 256;
        i = i + 1;
    }
    return i;
}
''', '''
#include "ini.c"
static int64_t probe(const char *text, int len, int mode) {
    if ((int)strlen(text) != len) abort();
    const char *delimiters = mode == 1 ? "=:" : mode == 2 ? "]" : NULL;
    return ini_find_chars_or_comment(text, delimiters) - text;
}
''', packed((value, mode) for value, mode in product(
        (b'', b';abc', b' ;abc', b'a;b', b'a ;b', b'a\t;b', b'a\r;b', b'a=b', b'a:b',
         b'ab]=c', b'ab# c', b'a; =;b', b'aaaabbb', b'= : ];'), (0, 1, 2))))


def klib():
    return Probe('''
int64_t probe(int64_t data, int64_t length, int64_t rank) {
    int64_t value = 0;
    int64_t rest = 0;
    int64_t i = 0;
    while (value < 256) {
        rest = data;
        i = 0;
        while (i < length) {
            if (rest % 256 == value) {
                if (rank == 0) {
                    return value;
                }
                rank = rank - 1;
            }
            rest = rest / 256;
            i = i + 1;
        }
        value = value + 1;
    }
    return -1;
}
''', '''
#ifdef _WIN32
/* The header instantiates unrelated random algorithms. This probe only calls selection. */
static double unused_random(void) { abort(); }
#define drand48 unused_random
#else
extern double drand48(void);
#endif
#include "ksort.h"
KSORT_INIT_GENERIC(int)
static int64_t probe(const char *bytes, int length, int rank) {
    int data[7];
    for (int i = 0; i < length; i++) data[i] = (unsigned char)bytes[i];
    return ks_ksmall(int, (size_t)length, data, (size_t)rank);
}
''', packed((data, rank) for data in (
        b'\0', b'\xff', b'ba', b'ab', b'aa', b'cba', b'abc', b'\xff\0\x80\x7f',
        b'zzzzzzz', b'abababa', b'\xff\xff\0\xff\0\0\x80', b'0746351')
        for rank in range(len(data))))


def smaz():
    table = b' ', b'the', b'e', b't', b'a', b'of', b'o', b'and'
    dictionary = 'int64_t word(int64_t code) {\n' + ''.join(
        f'    if (code == {index}) {{ return {int.from_bytes(value, "little") + 256 ** len(value)}; }}\n'
        for index, value in enumerate(table)
    ) + '    return 1;\n}\n'
    return Probe(dictionary + '''
int64_t probe(int64_t data, int64_t length) {
    int64_t result = 1;
    int64_t token_code = 0;
    int64_t count = 0;
    int64_t entry = 0;
    while (length > 0) {
        token_code = data % 256;
        data = data / 256;
        length = length - 1;
        if (token_code == 254 || token_code == 255) {
            count = 1;
            if (token_code == 255) {
                count = data % 256 + 1;
                data = data / 256;
                length = length - 1;
            }
            while (count > 0) {
                result = result * 256 + data % 256;
                data = data / 256;
                count = count - 1;
                length = length - 1;
            }
        } else {
            entry = word(token_code);
            while (entry > 1) {
                result = result * 256 + entry % 256;
                entry = entry / 256;
            }
        }
    }
    return result;
}
''', '''
#include "smaz.c"
static int64_t probe(const char *input, int length) {
    char bytes[7] = {0};
    char decoded[16];
    memcpy(bytes, input, (size_t)length);
    int decoded_len = smaz_decompress(bytes, length, decoded, sizeof(decoded));
    if (decoded_len < 0 || decoded_len > 7) abort();
    int64_t result = 1;
    for (int i = 0; i < decoded_len; i++) result = result * 256 + (unsigned char)decoded[i];
    return result;
}
''', packed((data,) for data in (
        b'', *(bytes((i,)) for i in range(8)), b'\1\7\0', b'\5\1\3', b'\0\2\3\4\5\6',
        b'\xfe\x00', b'\xfe\xff', b'\xff\x00Q', b'\xff\x02abc', b'\xff\x04\0\xffabc',
        b'\x01\xfeX\xff\x01ab', b'\xfe\x01\xfe\x02\x01')))


def yyjson():
    return Probe('''
int64_t probe(int64_t data, int64_t length, int64_t stop) {
    int64_t byte = 0;
    int64_t i = 0;
    int64_t width = 0;
    int64_t line = 1;
    int64_t last = 0;
    int64_t chars = 0;
    if (stop > length) {
        return 0;
    }
    if (stop >= 3 && data % 16777216 == 12565487) {
        data = data / 16777216;
        i = 3;
    }
    while (i < stop) {
        byte = data % 256;
        chars = chars + 1;
        width = 1;
        if (byte == 10) {
            line = line + 1;
            last = chars;
        }
        if (byte >= 192 && byte < 224) {
            width = 2;
        }
        if (byte >= 224 && byte < 240) {
            width = 3;
        }
        if (byte >= 240 && byte < 248) {
            width = 4;
        }
        i = i + width;
        while (width > 0) {
            data = data / 256;
            width = width - 1;
        }
    }
    return line * 10000 + (chars - last + 1) * 100 + chars;
}
''', '''
#include "src/yyjson.c"
static int64_t probe(const char *input, int length, int pos) {
    size_t line, col, chr;
    if (!yyjson_locate_pos(input, (size_t)length, (size_t)pos, &line, &col, &chr)) return 0;
    return (int64_t)(line * 10000 + col * 100 + chr);
}
''', packed((data, i) for data in (
        b'', b'{}', b'\n[]', b'\r\nx\n', b'a\0b\n', 'é\n😀'.encode(), 'a€\n'.encode(),
        b'\xef\xbb\xbfx\n', b'\xef\xbb\xbf', b'\n\n\n', b'\r\r\r')
        for i in range(len(data) + 2)))


def fastbase64():
    return Probe('''
int64_t ascii_digit(int64_t digit) {
    if (digit < 26) { return digit + 65; }
    if (digit < 52) { return digit + 71; }
    if (digit < 62) { return digit - 4; }
    if (digit == 62) { return 43; }
    return 47;
}

int64_t probe(int64_t data, int64_t length) {
    int64_t result = 1;
    int64_t a = 0;
    int64_t b = 0;
    int64_t c = 0;
    int64_t third = 0;
    int64_t fourth = 0;
    while (length > 0) {
        a = data % 256;
        b = (data / 256) % 256;
        c = (data / 65536) % 256;
        third = 61;
        fourth = 61;
        if (length >= 2) {
            third = ascii_digit((b % 16) * 4 + c / 64);
        }
        if (length >= 3) {
            fourth = ascii_digit(c % 64);
        }
        result = result * 128 + ascii_digit(a / 4);
        result = result * 128 + ascii_digit((a % 4) * 16 + b / 16);
        result = (result * 128 + third) * 128 + fourth;
        data = data / 16777216;
        length = length - 3;
    }
    return result;
}
''', '''
#include "src/scalarbase64.c"
static int64_t probe(const char *input, int length) {
    char encoded[16];
    size_t count;
    scalar_base64_encode(input, (size_t)length, encoded, &count);
    if (count > 8) abort();
    int64_t result = 1;
    for (size_t i = 0; i < count; i++) result = result * 128 + (unsigned char)encoded[i];
    return result;
}
''', packed((data,) for data in (
        b'', b'f', b'fo', b'foo', b'foob', b'fooba', b'foobar', b'\0\xff\x80\x7f\xfd\xff',
        b'\xff', b'\xff\xff', b'\xff\xff\xff',
        *(bytes((a, b, c)) for a, b, c in product((0, 63, 255), (0, 15, 128), (0, 64, 255))))))


PROBES = dict(zip(
    ('tinyexpr', 'genann', 'vec', 'map', 'optparse', 'inih', 'klib', 'smaz', 'yyjson', 'fastbase64'),
    (tinyexpr, genann, vec, map_probe, optparse, inih, klib, smaz, yyjson, fastbase64),
))


def compile_reference(source, directory, include=()):
    executable = directory / ('reference.exe' if sys.platform == 'win32' else 'reference')
    command = ['gcc', '-std=c11', '-O0', *(f'-I{path}' for path in include),
               str(source), '-lm', '-o', str(executable)]
    result = invoke(command, directory)
    if result.returncode:
        raise RuntimeError(f'C reference build failed: {(result.stderr + result.stdout).strip()}')
    return output([str(executable)], directory)


def run(record, snapshots, work):
    name = record['repo'].split('/')[-1]
    folder = work / name
    folder.mkdir()
    upstream = (snapshots / record['repo'] / 'source').resolve()
    if sha256(upstream / record['entry']) != record['selected_source_sha256']:
        raise ValueError(f'pinned source changed for {name}')
    probe = PROBES[name]()
    reference_dir = folder / 'upstream'
    reference_dir.mkdir()
    reference = reference_dir / 'probe.c'
    reference.write_text(program('#include <stdlib.h>\n#include <string.h>\n' + probe.upstream,
                                 (args for args, _ in probe.cases)), encoding='utf-8')
    source = folder / 'portable.c'
    source.write_text(program(probe.portable, (args for _, args in probe.cases), scalar=True), encoding='utf-8')
    try:
        expected = compile_reference(reference, reference_dir, (upstream, upstream / 'include'))
        if len(expected) != 2 * len(probe.cases):
            raise RuntimeError('C reference produced an unexpected number of output lines')
        (folder / 'expected.txt').write_text('\n'.join(expected) + '\n', encoding='utf-8')
        if compile_reference(source, folder) != expected:
            raise RuntimeError('adapted C output differs from upstream')
    except (RuntimeError, OSError, subprocess.TimeoutExpired) as error:
        print(f'{name}: {error}', flush=True)
        return {'repo': record['repo'], 'status': 'reference_or_adaptation_failed', 'diagnostic': str(error)}
    trials = []
    for target in TARGETS:
        destination = folder / target
        result = trial(source, 'c', target, 'scalar', destination)
        if result.get('compile', {}).get('status') == 'passed':
            result['runtime'] = check_runtime(destination, target, expected)
        trials.append(result)
    print(f"{name}: {sum(row.get('runtime', {}).get('status') == 'matched' for row in trials)}/{len(TARGETS)} targets matched", flush=True)
    return {'repo': record['repo'], 'commit': record['commit'], 'source_sha256': sha256(source),
            'reference_sha256': sha256(reference), 'input_cases': len(probe.cases), 'trials': trials}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('unchanged_report', type=Path)
    parser.add_argument('snapshots', type=Path)
    parser.add_argument('work', type=Path, help='new directory for generated programs and results')
    parser.add_argument('--jobs', type=int, default=1)
    parser.add_argument('--repo', action='append', help='repository name to rerun, without its owner')
    args = parser.parse_args()
    records = json.loads(args.unchanged_report.read_text(encoding='utf-8'))['repositories']
    expected = {r['repo']: r['commit'] for r in json.loads(CORPUS.read_text(encoding='utf-8'))}
    if {r['repo']: r['commit'] for r in records} != expected:
        parser.error('the unchanged report must describe the pinned C corpus')
    if args.repo:
        records = [row for row in records if row['repo'].split('/')[-1] in args.repo]
        if len(records) != len(set(args.repo)):
            parser.error('one or more requested repository names are unknown')
    if args.jobs < 1:
        parser.error('--jobs must be positive')
    work = args.work.resolve()
    work.mkdir(parents=True)
    with ThreadPoolExecutor(max_workers=args.jobs) as workers:
        results = list(workers.map(lambda row: run(row, args.snapshots, work), records))
    (work / 'adapted.json').write_text(json.dumps(results, indent=2) + '\n', encoding='utf-8')
    return int(any(result.get('status') or any(
        row.get('runtime', {}).get('status') != 'matched' for row in result.get('trials', ())
    ) for result in results))


if __name__ == '__main__':
    sys.exit(main())

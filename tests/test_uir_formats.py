"""Widths and decimals in formats, signs that a format changes, escapes, enums of C, arrays that a function changes, rows of a matrix, arrays with fewer values than their size, and any/all over nested loops."""
import pytest

from compiler_pipeline import oracle
from universal_migrator.uir.pipeline import migrate_source

PROGRAMS = {
    "rust_widths": ("rust", """
fn main() {
    let names = vec!["ab", "héé", "toolongname", ""];
    let mut n: i64 = -7;
    for s in names.iter() {
        println!("[{:>5}] [{:<5}] [{:^5}] [{:5}]", s, s, s, s);
        println!("[{:>4}] [{:<4}] [{:^4}] [{:4}] {n:>6}|", n, n, n, n);
        n = n * 11;
    }
    let k: u32 = 42;
    println!("{:*>6} {:-<6} {:=^7}", k, k, "mid");
}
"""),
    "c_widths": ("c", """
#include <stdio.h>
#include <string.h>
int main(void) {
    const char *names[] = {"ab", "h\\xc3\\xa9", "toolongname", ""};
    int v = -42;
    unsigned int u = 4000000000u;
    long long big = 9000000000LL;
    for (int i = 0; i < 4; i++) {
        printf("[%5s] [%-5s]|\\n", names[i], names[i]);
    }
    printf("[%6d] [%-6d] [%2d]\\n", v, v, v);
    printf("[%12u] [%-12u]\\n", u, u);
    printf("[%12lld] [%-12lld] %5zu %zu\\n", big, big, strlen("abc"), strlen(names[2]));
    return 0;
}
"""),
    "c_signs": ("c", """
#include <stdio.h>
int main(void){ int a=-1; unsigned b=4000000000u; printf("%u %d\\n", a, b); return 0; }
"""),
    "c_escapes": ("c", """
#include <stdio.h>
#include <string.h>
int main(void) {
    printf("\\033[1mbold\\033[0m \\x41\\102 tab\\there\\n");
    const char *s = "h\\x65\\x7e";
    printf("%s\\n", s);
    char c = '\\101';
    printf("%d", c);
    printf("\\n");
    printf("%5d|%u|%d\\n", 7, 3000000000u, 12);
    int k = -1;
    unsigned int u = 4294967290u;
    printf("%u %d %12u %-6d|\\n", k, u, k, u);
    return 0;
}
"""),
    "c_counts": ("c", """
#include <stdio.h>
static const char *names[] = {"a", "bb", "ccc"};
static int table[6] = {1, 2, 3};
int main(void) {
    int local[] = {5, 6, 7, 8};
    size_t n = sizeof names / sizeof names[0];
    printf("%zu %zu %zu\\n", n, sizeof(table) / sizeof(table[0]), sizeof(local) / sizeof(*local));
    int sum = 0;
    for (size_t i = 0; i < sizeof table / sizeof table[0]; i++) sum += table[i];
    printf("%d\\n", sum);
    return 0;
}
"""),
    "c_short_arrays": ("c", """
#include <stdio.h>
static const int grid[2][3] = {{1, 2, 3}, {4, 5}};
static const double w[4] = {0.5, 1.5};
int main(void) {
    int local[5] = {9};
    int m[2][2] = {{1}, {2, 3}};
    int s = 0;
    for (int i = 0; i < 5; i++) s = s * 10 + local[i];
    printf("%d %d %d %d\\n", s, m[0][1], m[1][1], grid[1][2] + grid[1][1]);
    printf("%d\\n", w[3] == 0.0);
    return 0;
}
"""),
    "python_nested_any": ("python", """
def look(tag: str, value: int) -> bool:
    print(tag, value)
    return value > 3


def main() -> None:
    m: list[list[int]] = [[1, 2], [2, 5]]
    e: list[list[int]] = []
    print(all(m[i][j] == m[j][i] for i in range(2) for j in range(2)))
    print(any(x > 4 for row in m for x in row), any(x > 9 for row in m for x in row))
    print(all(x > 0 for row in e for x in row), any(x > 0 for row in e for x in row))
    print(all(x < 5 for row in m if len(row) == 2 for x in row if x != 5))
    found = any(look("a", x * y) for x in range(1, 4) for y in range(1, 4))
    print(found)
    whole = all(look("b", x + y + z) for x in range(3, 5) for y in range(2) for z in range(2))
    print(whole)


main()
"""),
    "rust_accents": ("rust", """
fn main() {
    println!("héé");
    let s = "é";
    println!("{}", s);
}
"""),
    "c_zeros": ("c", """
#include <stdio.h>
int main(void){ printf("%05d|%03d\\n", -42, 7); return 0; }
"""),
    "python_decimals": ("python", """
def show(x: float) -> None:
    print(f"{x:.2f} {x:.0f} {x:.1f} {x:.10f} [{x:12.3f}] [{x:<12.3f}] [{x:*^14.1f}]")


def main() -> None:
    for x in [0.125, 0.375, -0.125, 2.5, 0.5, 1.5, 1.005, -0.001, 1e22, 123456789.987654321, 0.045, -0.0, 0.0, 9.995, 99.999, 0.95, 5e-324, 1.7976931348623157e308, 4503599627370497.5, 0.1]:
        show(x)
    n: int = 7
    print(f"{n:.2f} {n / 3:.3f}")


main()
"""),
    "c_decimals": ("c", """
#include <stdio.h>
int main(void) {
    double v[] = {0.125, 0.375, -0.125, 2.5, 1.005, -0.001, 1e22, 9.995, 99.999, 0.1};
    for (int i = 0; i < 10; i++) printf("%.2f %.0f %f [%10.3f] [%-10.1f] %lf\\n", v[i], v[i], v[i], v[i], v[i], v[i]);
    printf("%8.2f%%\\n", 45.678);
    return 0;
}
"""),
    "rust_decimals": ("rust", """
fn main() {
    let v = vec![0.125, 0.375, -0.125, 2.5, 1.005, -0.001, 9.995, 99.999, 0.1];
    for x in v.iter() {
        println!("{:.2} {:.0} [{:>10.3}] [{:<10.1}] [{:^10.2}] [{:8.2}]", x, x, x, x, x, x);
    }
    let total: f64 = 12.5;
    println!("{total:.3} {:.1}", total / 3.0);
}
"""),
    "c_enum_tag": ("c", """
#include <stdio.h>
enum state { IDLE, RUNNING, DONE = 7, LAST };
static const char *name(enum state s){ switch (s) { case IDLE: return "idle"; case RUNNING: return "run"; default: return "other"; } }
int main(void){ enum state s = RUNNING; printf("%s %d %s\\n", name(s), LAST, name(DONE)); if (s == RUNNING) puts("yes"); return 0; }
"""),
    "c_enum_values": ("c", """
#include <stdio.h>
enum level { LOW = -1, MID, HIGH = 1 << 3, TOP = HIGH + 1 };
typedef enum kind { A, B, C, KINDS } kind;
enum { LIMIT = 4 };
static const int cost[KINDS] = {5, 6};
static int hidden(int C) { return C + B; }
int main(void) {
    enum level level = LOW;
    kind k = A;
    int used[LIMIT] = {1};
    int B2 = 0;
    printf("%d %d %d %d\\n", level, MID, HIGH, TOP);
    printf("%d %d\\n", k - 1 < 0, level - 1 < 0);
    printf("%d %d\\n", A - C, LIMIT * 2 + used[0] + used[3] + B2);
    for (kind i = A; i < KINDS; i++) printf("%d ", cost[i]);
    printf("%d\\n", hidden(3));
    level = TOP;
    printf("%d %u\\n", level == TOP, k);
    return 0;
}
"""),
    "c_array_parameters": ("c", """
#include <stdio.h>
static void fill(int m[], int n) { for (int i = 0; i < n; i++) m[i] = i * i; }
static void via(int m[4]) { fill(m, 4); m[0] = 7; }
static void half(double *d) { d[1] = 0.5; }
int main(void) { int a[4]; double d[2] = {1.0, 1.0}; via(a); half(d); printf("%d %d %d %.1f\\n", a[0], a[2], a[3], d[1]); return 0; }
"""),
    "c_sorted_in_place": ("c", """
#include <stdio.h>
static void sort(int *v, int n) {
    for (int i = 1; i < n; i++) { int x = v[i], j = i - 1; while (j >= 0 && v[j] > x) { v[j + 1] = v[j]; j--; } v[j + 1] = x; }
}
static int total(int v[], int n) { int s = 0; for (int i = 0; i < n; i++) s += v[i]; return s; }
static void twice(int v[], int n) { sort(v, n); v[0] = -1; }
int main(void) {
    int a[5] = {5, 3, 9, 1, 4};
    sort(a, 5);
    printf("%d %d %d %d\\n", a[0], a[1], a[4], total(a, 5));
    twice(a, 5);
    printf("%d %d\\n", a[0], a[1]);
    return 0;
}
"""),
    "c_matrices": ("c", """
#include <stdio.h>
#define R 2
#define C 3
static int grid[R][C] = {{1, 2, 3}, {4}};
static void bump(int m[][C], int rows) { for (int i = 0; i < rows; i++) for (int j = 0; j < C; j++) m[i][j] += 10 * i + j; }
static int sum(const int m[R][C]) { int s = 0; for (int i = 0; i < R; i++) for (int j = 0; j < C; j++) s += m[i][j]; return s; }
int main(void) {
    int a[R][C];
    double d[2][2];
    for (int i = 0; i < R; i++) for (int j = 0; j < C; j++) a[i][j] = grid[i][j];
    bump(a, R);
    d[0][0] = 0.5; d[1][1] = 1.5;
    printf("%d %d %.1f %d\\n", sum(a), sum(grid), d[0][0] + d[1][1], a[1][2]);
    return 0;
}
"""),
    "c_matrix_product": ("c", """
/* Matrix multiply and transpose with fixed-size 2D arrays. */
#include <stdio.h>

#define N 3

static void multiply(int dst[N][N], const int a[N][N], const int b[N][N])
{
    for (int i = 0; i < N; i++) {
        for (int j = 0; j < N; j++) {
            int sum = 0;
            for (int k = 0; k < N; k++) {
                sum += a[i][k] * b[k][j];
            }
            dst[i][j] = sum;
        }
    }
}

static void transpose(int dst[N][N], const int src[N][N])
{
    for (int i = 0; i < N; i++) {
        for (int j = 0; j < N; j++) {
            dst[j][i] = src[i][j];
        }
    }
}

static int trace(const int m[N][N])
{
    int total = 0;
    for (int i = 0; i < N; i++) {
        total += m[i][i];
    }
    return total;
}

static void print_matrix(const char *label, const int m[N][N])
{
    printf("%s\\n", label);
    for (int i = 0; i < N; i++) {
        for (int j = 0; j < N; j++) {
            printf("%4d", m[i][j]);
        }
        printf("\\n");
    }
}

int main(void)
{
    int a[N][N] = { {1, 2, 3}, {4, 5, 6}, {7, 8, 9} };
    int b[N][N] = { {1, 0, 2}, {0, 1, 0}, {3, 0, 1} };
    int c[N][N];
    int t[N][N];

    multiply(c, a, b);
    transpose(t, a);

    print_matrix("A x B:", c);
    printf("trace %d\\n", trace(c));
    print_matrix("A transposed:", t);

    int u[N][N];
    transpose(u, t);
    printf("transposed twice equals A: %s\\n",
           (u[0][1] == a[0][1] && u[2][0] == a[2][0]) ? "yes" : "no");
    return 0;
}
"""),
    "python_rows": ("python", """
def main() -> None:
    m: list[list[int]] = [[1, 2], [3, 4]]
    i: int = 1
    m[i][0] += 5
    m[0][i] = m[0][i] * 2
    print(m[1][0], m[0][1])


main()
"""),
    "python_nested_changes": ("python", """
class Box:
    def __init__(self) -> None:
        self.items: list[int] = [1, 2, 3]
        self.n: int = 0


def bump(row: list[int]) -> None:
    row[0] += 100
    row.append(7)


def pick(n: int) -> int:
    print("pick", n)
    return n


def main() -> None:
    m: list[list[int]] = [[1, 2], [3, 4]]
    i: int = 1
    m[i][0] += 5
    m[0][i] = m[0][i] * 2

    m[0][0] = 9 if m[1][1] > 3 else 8
    m[1].append(6)
    print(m[1][0], m[0][1], m[0][0], len(m[1]), m[1][2])
    b = Box()
    b.items[1] = 50
    b.items[2] += 1
    b.items.append(4)
    b.n += 1
    print(b.items[1], b.items[2], len(b.items), b.n)
    d: dict[str, list[int]] = {"a": [1]}
    d["a"].append(2)
    d["a"][0] = 5
    print(d["a"][0], len(d["a"]))


main()
"""),
    "python_row_given_away": ("python", """
def bump(row: list[int]) -> None:
    row[0] += 100
    row.append(7)


def main() -> None:
    m: list[list[int]] = [[1, 2], [3, 4]]
    bump(m[1])
    print(m[1][0], len(m[1]))


main()
"""),
    "c_bytes_changed": ("c", """
#include <stdio.h>
#include <stdint.h>
static void mark(uint8_t *b, int at) { b[at] = 200; }
int main(void) { uint8_t b[3] = {1, 2, 3}; mark(b, 1); printf("%d\\n", b[1] + b[2]); return 0; }
"""),
    "c_dyn_width": ("c", """
#include <stdio.h>
typedef struct { int left, right; } Node;
static Node pool[4];
static int used = 0;
static void init_next(void) { pool[used].left = pool[used].right = -1; used++; }
int main(void) {
    init_next();
    printf("%d %d %d\\n", pool[0].left, pool[0].right, used);
    printf("%*s|%*s|%-*s|%*s\\n", 4, "", 5, "ab", 5, "ab", -5, "ab");
    return 0;
}
"""),
}
# C output has no lists of lists or addressable map-element mutations
NOT_YET = {("c_bytes_changed", "javascript"), ("c_bytes_changed", "typescript"), ("python_nested_changes", "c"), ("python_nested_changes", "rust"),
           ("python_row_given_away", "cpp"), ("python_row_given_away", "rust")}
CASES = [(name, target) for name, (source, _) in PROGRAMS.items() for target in oracle.ALL_LANGS
         if target != source and (name, target) not in NOT_YET]


@pytest.mark.parametrize("name, target", CASES)
def test_prints_the_same(name, target):
    lang, source = PROGRAMS[name]
    ready = oracle.available_toolchains()
    if not (ready[lang] and ready[target]):
        pytest.skip(f"cannot run {lang} or {target} here")
    want = oracle.observe_program(source, lang)
    assert want[0] == 0 and want[1]
    assert oracle.observe_program(migrate_source(source, lang, target, use_cache=False), target)[:2] == want[:2]


@pytest.mark.parametrize("source, reason", [
    ("""#include <stdio.h>
static int bad(int v[4]) { return (int)(sizeof(v) / sizeof(v[0])); }
int main(void) { int v[4] = {1,2,3,4}; printf("%d\\n", bad(v)); return 0; }
""", "sizeof"),
    ('int main(void) { printf("%s", "\\xff"); return 0; }', "not UTF-8"),
    ('int main(void) { printf("%.3s", "abcdef"); return 0; }', "format would be lost"),
])
def test_refused_by_name(source, reason):
    with pytest.raises(ValueError, match=reason):
        migrate_source(source, "c", "python", use_cache=False)


@pytest.mark.parametrize("name, target", sorted(NOT_YET))
def test_not_yet(name, target):
    lang, source = PROGRAMS[name]
    with pytest.raises(ValueError):
        migrate_source(source, lang, target, use_cache=False)

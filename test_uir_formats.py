"""Widths in formats, signs that a format changes, escapes, arrays with fewer values than their size, and any/all over nested loops."""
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
}
# C output has no lists of lists; filling a number with zeros is refused in C++ and Rust
NOT_YET = {("python_nested_any", "c"), ("c_zeros", "cpp"), ("c_zeros", "rust")}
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
    ('int main(void) { printf("%.2f", 1.5); return 0; }', "format would be lost"),
])
def test_refused_by_name(source, reason):
    with pytest.raises(ValueError, match=reason):
        migrate_source(source, "c", "python", use_cache=False)


@pytest.mark.parametrize("name, target", sorted(NOT_YET))
def test_not_yet(name, target):
    lang, source = PROGRAMS[name]
    with pytest.raises(ValueError):
        migrate_source(source, lang, target, use_cache=False)

"""Exercise generated C++ with a trusted driver, optionally under ASan and UBSan."""
import argparse
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from universal_migrator.uir.pipeline import migrate_source


SOURCE = """
def get_item(xs: list[int], i: int) -> int:
    return xs[i]

def update_item(xs: list[int], i: int) -> None:
    xs[i] = 42

def product(x: int, y: int) -> int:
    return x * y
"""

DRIVER = r"""
int main() {
    std::vector<int64_t> xs{1,2,3};
    update_item(xs, -1);
    if (get_item(xs, -3) != 1 || get_item(xs, 2) != 42) return 1;
    for (auto i : std::vector<int64_t>{INT64_MIN, -4, 3, INT64_MAX}) {
        try { (void)get_item(xs, i); return 2; } catch (const std::out_of_range&) {}
        try { update_item(xs, i); return 3; } catch (const std::out_of_range&) {}
    }
    xs.clear();
    try { (void)get_item(xs, 0); return 4; } catch (const std::out_of_range&) {}
    if (product(INT64_MIN, 1) != INT64_MIN || product(-3, -2) != 6) return 5;
    try { (void)product(INT64_MIN, -1); return 6; } catch (const std::overflow_error&) {}
    try { (void)product(INT64_MAX, 2); return 7; } catch (const std::overflow_error&) {}
    try { (void)_um_vec_pop(xs); return 8; } catch (const std::out_of_range&) {}
    if (_um_gcd(INT64_MIN, 6) != 2 || _um_lcm(-6, 8) != 24) return 9;
    try { (void)_um_lcm(INT64_MAX, 2); return 10; } catch (const std::overflow_error&) {}
    try { (void)_um_fdiv(INT64_MIN, -1); return 11; } catch (const std::overflow_error&) {}
    if (_um_fmod_py(INT64_MIN, -1) != 0) return 12;
    try { (void)_um_py_divide(1, -0.0); return 13; } catch (const std::domain_error&) {}
    try { (void)_um_from_bytes({128,0,0,0,0,0,0,0}, false); return 14; } catch (const std::overflow_error&) {}
}
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sanitize", action="store_true")
    parser.add_argument("--compiler", default="g++")
    args = parser.parse_args()
    code = migrate_source(SOURCE, "python", "cpp", include_main=False, use_cache=False)
    flags = ["-std=c++17", "-O1", "-D_GLIBCXX_ASSERTIONS"]
    if args.sanitize:
        flags.extend(["-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-fno-omit-frame-pointer"])
    with TemporaryDirectory() as directory:
        path = Path(directory) / "bounds.cpp"
        path.write_text(code + DRIVER, encoding="utf-8")
        exe = path.with_suffix(".exe")
        subprocess.run([args.compiler, *flags, str(path), "-o", str(exe)], check=True, timeout=60)
        subprocess.run([str(exe)], check=True, timeout=10)


if __name__ == "__main__":
    main()

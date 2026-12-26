"""Cross-language behavior checks for the v0.16 release."""
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest

from repository_engine.linked_console import link_console
from test_uir_projects import run
from universal_migrator.frameworks.registry import merge_extensions
from universal_migrator.stdlib_registry import translate_call
from universal_migrator.uir.pipeline import migrate_source


class ReleaseTests(unittest.TestCase):
    def execute(self, code, lang):
        with TemporaryDirectory() as tmp:
            proc = run(code, lang, Path(tmp))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            return proc.stdout

    def test_framework_registry_rejects_collisions(self):
        group = ({"op": None}, {"op": str})
        with self.assertRaises(RuntimeError):
            merge_extensions(group, group)
        with self.assertRaises(RuntimeError):
            merge_extensions((group[0], {}))

    def test_repeated_arguments(self):
        with self.assertRaisesRegex(ValueError, "temporary"):
            translate_call("python", "c", "bitwise.ctz", {"x": "next()"})
        call = translate_call("python", "c", "bitwise.ctz", {"x": "value"})
        self.assertEqual(call["repeated_parameters"], ["x"])

    @unittest.skipUnless(shutil.which("gcc"), "gcc required")
    def test_char_cursor_and_struct_field(self):
        src = r'''#include <stdio.h>
typedef struct {int x;} A;
int take(A *a){return a->x++;}
unsigned h(const char *str){
    unsigned hash=5381;
    while(*str){hash=((hash<<5)+hash)^ *str++;}
    return hash;
}
'''
        native = src + r'''
int main(){ A a={41}; int old=take(&a);
    printf("%d %d %u %u %u\n",old,a.x,h(""),h("teststring"),h("A\0B")); return 0;
}'''
        generated = migrate_source(src, "c", "python") + """
a = A(41)
print(take(a), a.x, h(""), h("teststring"), h("A\\0B"))
"""
        self.assertEqual(self.execute(native, "c"), self.execute(generated, "python"))
        with self.assertRaisesRegex(ValueError, "pointer increment"):
            migrate_source("int f(const char *p){int x=*p++;return x+p[0];}", "c", "python")

    @unittest.skipUnless(shutil.which("javac"), "JDK required")
    def test_element_postfix_once(self):
        src = """class Main {static int f(int[] a) {
    int i=0; int x=a[i++]++; return x*10+a[0]+i;
}}"""
        native = src[:-1] + "public static void main(String[] args){System.out.println(f(new int[]{4}));}}"
        generated = migrate_source(src, "java", "python") + "\nprint(f([4]))\n"
        self.assertEqual(self.execute(native, "java"), self.execute(generated, "python"))

    @unittest.skipUnless(shutil.which("g++"), "C++17 required")
    def test_console(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "project"
            root.mkdir()
            (root / "pyproject.toml").write_text('[project]\nname="demo"\nversion="1"\n[project.scripts]\nrun="app:main"')
            (root / "lib.py").write_text("def double(x: int) -> int: return x * 2")
            entry = root / "app.py"
            entry.write_text('from lib import double\ndef main() -> int:\n print(double(21))\n return 0\nif __name__ == "__main__": print(99)')
            out = Path(tmp) / "out"
            target = "target:pyproject.toml#run"
            report = link_console(root, target, out)
            self.assertEqual(set(report["linked_inputs"]), {"app.py", "lib.py"})
            self.assertEqual(report["untranslated_inputs"], ["pyproject.toml"])
            self.assertEqual(self.execute((out / "migrated.cpp").read_text(), "cpp"), "42\n")
            entry.write_text("import missing\ndef main(): pass")
            with self.assertRaises(ValueError):
                link_console(root, target, out.parent / "invalid")
            self.assertFalse((out.parent / "invalid").exists())

    @unittest.skipUnless(shutil.which("g++"), "C++17 required")
    def test_checked_operations(self):
        src = """def read(xs: list[int]) -> int:
    try:
        return xs[6]
    except IndexError:
        return 27
def decode(b: bytes) -> int:
    return int.from_bytes(b, byteorder='big') + int.from_bytes(b, 'little')
def take(xs: list[int]) -> int:
    return xs.pop()
xs = [1, 2]
print(read(xs))
print(decode(b'AB'))
print(take(xs))
print(len(xs))
"""
        self.assertEqual(self.execute(src, "python"), self.execute(migrate_source(src, "python", "cpp"), "cpp"))
        with self.assertRaisesRegex(ValueError, "int.from_bytes for java"):
            migrate_source(src, "python", "java")
        with self.assertRaisesRegex(ValueError, "finally"):
            migrate_source(src.replace("return 27", "return 27\n    finally:\n        print(4)"), "python", "cpp")

    def test_numeric_mapping_oracles(self):
        # Index each observation by operation and input, compare unsigned bit patterns.
        pairs = [(0, 0), (1, 1), (8, -1), (2147483648, 32), (9223372036854775807, 64), (19, 65)]
        for lang, tool in (("cpp", "g++"), ("java", "javac")):
            if not shutil.which(tool):
                continue
            expected, lines = [], []
            for x, n in pairs:
                values = {"bit_length": x.bit_length(), "clz": 64-x.bit_length(),
                          "ctz": (x & -x).bit_length()-1 if x else 64, "popcount": x.bit_count()}
                for w in (32, 64):
                    for op, k in (("rotl", n % w), ("rotr", (-n) % w)):
                        mask = (1 << w)-1
                        v = x & mask
                        values[op+str(w)] = ((v << k) | (v >> (w-k))) & mask
                for op, value in values.items():
                    args = {"x": str(x) + ("LL" if lang == "cpp" else "L")}
                    if op.startswith("rot"):
                        args["n"] = str(n)
                    expr = translate_call("python", lang, "bitwise."+op, args)["target_expression"]
                    if lang == "java":
                        convert = "Integer" if op.endswith("32") else "Long"
                        lines.append(f"System.out.println({convert}.toUnsignedString({expr}));")
                    else:
                        lines.append(f"std::cout << {expr} << std::endl;")
                    expected.append(str(value))
            if lang == "java":
                code = "class Main {public static void main(String[] args){" + "\n".join(lines) + "}}"
            else:
                code = "#include <bitset>\n#include <cstdint>\n#include <iostream>\nint main(){" + "\n".join(lines) + "}"
            self.assertEqual(self.execute(code, lang).splitlines(), expected, lang)

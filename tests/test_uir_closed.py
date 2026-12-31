"""Nothing the engine does not model may reach generated code, and nested conditions keep their meaning."""
import itertools
import unittest

from compiler_pipeline.oracle import observe_program
from universal_migrator.uir.pipeline import migrate_source

HELPERS = '''def f(x: int) -> bool:
    print("f", x)
    return x > 1
def g(x: int) -> int:
    print("g", x)
    return x + 1
'''
BODIES = {
    "and3": "return 1 if a > 0 and b > 0 and c > 0 else 0",
    "mixed": "if a > 0 and (b > 1 or c > 1) and not (a == c or b == c):\n    return 1\nreturn 0",
    "calls": "if f(a) or f(b) or g(c) > g(a):\n    return 1\nreturn 0",
    "ternaries": "return (1 if a > c else 4) if a > b else (g(b) if b > c else 3)",
    "while": "n = 0\nwhile n < a and n < b or g(n) < c:\n    n += 1\nreturn n",
    "endless": "n = 0\nwhile True:\n    if n > a and n > b or f(n):\n        return n\n    n += 1",
    "continue": "n = 0\nm = 0\nwhile n < 6 and m < 9:\n    n += 1\n    if n % 2 == 0 and a > 0:\n        continue\n    m += n\nreturn m",
    "arguments": "print(a > 0 and b > 0, b > 0 or c > 0, 1 if a > b else 2)\nreturn 0",
}
C_BODIES = {
    "do_while": "int n=0;do{n++;}while(n<a+2&&n<b+3&&n<c+4);return n;",
    "do_if": "int n=0,m=0;do{if(n>a&&n>b){m+=2;}n++;if(n==c+2)continue;m++;}while(n<5);return m;",
    "for_step": "int n=0;for(int i=9;i>2;i+=-1){if(i%2==0||n<a){n++;continue;}if(n>b&&i<5){break;}n+=2;}return n;",
    "for_moving_end": "int n=0;for(int i=0;i<c;i++){n++;if(a>0&&n<4)c++;}return n;",
    "for_moved_counter": "int n=0;for(int i=0;i<9;i++){if(i==a)i+=3;n+=i;}return n;",
    "for": "int n=0;for(int i=0;i<5&&i<a+2&&n<b+3;i++)n+=i;return n;",
}
REJECTED = {
    "lambda": ("java", "public class Main{public static void main(String[] a){Runnable r = () -> System.out.println(1); r.run();}}"),
    "goto": ("c", "int main(void){int i=0;again: i++; if(i<3) goto again; return i;}"),
    "function pointer": ("c", "int d(int x){return x;}\nint ap(int(*f)(int),int x){return f(x);}\nint main(void){return ap(d,1);}"),
    "enum as text": ("java", "enum C { R, G }\npublic class Main{public static void main(String[] a){C c = C.G; System.out.println(c);}}"),
    "byte variable": ("java", "public class Main{public static void main(String[] a){byte b = 1; b += 127; System.out.println(b);}}"),
    "unknown function": ("c", "int main(void){return mystery(1);}"),
}


def _observed(code: str, language: str) -> str:
    status, out, *_ = observe_program(code, language)
    return f"{status}\n{out}".replace("\r\n", "\n")


class ClosedProgramTests(unittest.TestCase):
    def test_nested_conditions_keep_their_meaning(self):
        for name, body in BODIES.items():
            inner = "".join(f"    {line}\n" for line in body.split("\n"))
            src = f"{HELPERS}def run(a: int, b: int, c: int) -> int:\n{inner}" + "".join(
                f"print(run({a}, {b}, {c}))\n" for a, b, c in itertools.product(range(3), repeat=3))
            want = _observed(src, "python")
            for target in ("python", "javascript"):
                with self.subTest(name=name, target=target):
                    self.assertEqual(_observed(migrate_source(src, "python", target, use_cache=False), target), want)

    def test_do_while_conditions(self):
        for name, body in C_BODIES.items():
            src = "#include <stdio.h>\nint run(int a,int b,int c){" + body + "}\nint main(void){" + "".join(
                f'printf("%d\\n",run({a},{b},{c}));' for a, b, c in itertools.product(range(3), repeat=3)) + "return 0;}\n"
            want = _observed(src, "c")
            for target in ("python", "javascript"):
                with self.subTest(name=name, target=target):
                    self.assertEqual(_observed(migrate_source(src, "c", target, use_cache=False), target), want)

    def test_zero_declaration_shells_are_rejected(self):
        for lang, src in (
            ("rust", "mod imp;\npub use imp::*;\n"),
            ("cpp", "#pragma once\n#define FOO 1\n"),
        ):
            with self.subTest(lang=lang), self.assertRaisesRegex(ValueError, "zero lowered declarations"):
                migrate_source(src, lang, "python", use_cache=False)

    def test_unmodelled_source_is_rejected_with_a_reason(self):
        for name, (language, src) in REJECTED.items():
            with self.subTest(name), self.assertRaisesRegex(ValueError, "does not model|unresolved|unsupported"):
                migrate_source(src, language, "python", use_cache=False)

    def test_characters_print_as_letters(self):
        cases = {
            "java": "public class Main{public static void main(String[] a){char c='a'; String s=\"x\"; s+=c; System.out.println(\"p\"+c+'q'); System.out.println(s); System.out.println((char)(c+1)); System.out.println(c+1);}}",
            "rust": "fn main(){let c='a'; let s=format!(\"{}x{}\",c,3); println!(\"{} {}\",c,s); for i in 1..4{println!(\"{}\",i);} for i in (1..9).step_by(3){println!(\"{}\",i);} for i in (0..3).rev(){println!(\"{}\",i);}}",
            "cpp": "#include <iostream>\nint main(){char c='a'; std::cout<<c<<'x'<<(int)c<<'\\n'<<sizeof(int)<<'\\n';}",
        }
        for language, src in cases.items():
            want = _observed(src, language)
            for target in ("python", "rust" if language != "rust" else "java"):
                with self.subTest(language=language, target=target):
                    self.assertEqual(_observed(migrate_source(src, language, target, use_cache=False), target), want)

    def test_rust_overflow_panic_may_become_a_java_exception(self):
        src = "fn f(mut p:i64)->i64{for i in 1..7{p+=6;} p}\nfn main(){println!(\"{}\",f(1));}"
        self.assertEqual(_observed(migrate_source(src, "rust", "java", use_cache=False), "java"), "0\n37\n")

    def test_java_narrow_casts_and_bytes_are_signed(self):
        src = "public class Main{public static void main(String[] a){int x=200; System.out.println((byte)x); System.out.println((short)70000); byte[] d={1,2}; System.out.println(d[1]);}}"
        self.assertEqual(_observed(migrate_source(src, "java", "python", use_cache=False), "python").split()[1:], ["-56", "4464", "2"])


if __name__ == "__main__":
    unittest.main()

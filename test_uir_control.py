"""Jumps, cases and handlers: the same path in every target, or a refusal. Each of these once took another path."""
from concurrent.futures import ThreadPoolExecutor

import pytest

from compiler_pipeline import oracle
from universal_migrator.uir.pipeline import migrate_source


def java(cases: str) -> str:
    return "class Main { static void f(int x) { switch (x) { " + cases + ' } System.out.println("-"); } public static void main(String[] a) { for (int i = 0; i < 10; i++) f(i); } }\n'


def csharp(body: str, more: str = "") -> str:
    return "using System; class P { " + more + " static void Main() { " + body + " } }\n"


SAME = {
    "java-fall-through": ("java", java('case 1: System.out.println("a"); case 2: System.out.println("b"); break; case 3: { System.out.println("c"); break; } case 4: if (x > 3) return; else break; '
                                       'default: System.out.println("d"); case 9: System.out.println("n");')),
    "java-break-inside": ("java", java('case 1: if (x == 1) break; System.out.println("a"); case 2: for (int i = 0; i < 3; i++) { if (i == 1) break; System.out.println(i); } default: System.out.println("z");')),
    "java-arrows": ("java", java('case 1, 2 -> System.out.println("a"); case 3 -> { System.out.println("b"); } default -> System.out.println("c");')),
    "c-continue-in-a-switch": ("c", '#include <stdio.h>\nint main(void) { for (int i = 0; i < 5; i++) { switch (i) { case 0: case 1: printf("a\\n"); break; case 2: printf("b\\n"); case 3: printf("c\\n"); continue; default: printf("d\\n"); } printf("-\\n"); } return 0; }\n'),
    "csharp-cases": ("csharp", csharp("F(1); F(-1); F(4);", 'static void F(int o) { switch (o) { case 1: case 2: Console.WriteLine("s"); break; case -1: Console.WriteLine("m"); return; default: Console.WriteLine("d"); break; } }')),
    "rust-match": ("rust", 'fn f(x: i64) { match x { 1 => println!("a"), 2 | 3 => { println!("b"); } -4 => println!("m"), _ => println!("c"), } }\nfn main() { for i in 0..5 { f(i); } f(-4); }\n'),
}
CATCHING = ("java", 'class Main { public static void main(String[] a) { try { int[] v = new int[1]; System.out.println(v[2]); } catch (Exception e) { System.out.println("caught"); } finally { System.out.println("end"); } } }\n')

REFUSED = [
    ("rust", 'fn f(x: i64) -> i64 { let v = x else { println!("no"); return 0; }; v }\nfn main() { println!("{}", f(3)); }\n', "let with else"),
    ("rust", 'fn f(x: i64) { if let 3 = x { println!("yes"); } }\nfn main() { f(4); }\n', "if let"),
    ("rust", 'fn f(x: i64, y: bool) { match x { 1 if y => println!("a"), _ => println!("c"), } }\nfn main() { f(1, false); }\n', "match pattern or condition"),
    ("rust", 'fn f(x: i64) { match x { 1..=5 => println!("a"), _ => println!("c"), } }\nfn main() { f(9); }\n', "match pattern"),
    ("rust", 'fn f(x: i64) -> i64 { let n = 2; match x { 1 => 10, n => n * 2 } }\nfn main() { println!("{}", f(3)); }\n', "match pattern"),
    ("csharp", csharp("F(3);", 'static void F(int o) { switch (o) { case > 5: Console.WriteLine("big"); break; default: Console.WriteLine("d"); break; } }'), "case pattern"),
    ("csharp", csharp("int x = 2147483647; checked { x = x * 2; } Console.WriteLine(x);"), "checked"),
    ("csharp", csharp('try { F(0); } catch (Exception e) when (1 > 2) { Console.WriteLine("no"); }', "static void F(int x) { Console.WriteLine(1 / x); }"), "catch with a condition"),
    ("java", java('case 1: try { System.out.println(1 / (x - 1)); } finally { System.out.println("end"); }'), "finally"),
    ("java", java('case 1: try { System.out.println(1 / (x - 1)); return; } catch (Exception e) { System.out.println("c"); } finally { System.out.println("end"); }'), "finally"),
    ("java", java('case 1: try { System.out.println(1 / (x - 1)); } catch (NumberFormatException e) { System.out.println("c"); }'), "catch of one kind"),
    ("java", java('case 1: try { System.out.println(1 / (x - 1)); } catch (ArithmeticException e) { System.out.println("c"); } catch (Exception e) { System.out.println("d"); }'), "more than one catch"),
]


def agree(lang: str, source: str, targets) -> None:
    ready = oracle.available_toolchains()
    if not ready[lang]:
        pytest.skip(f"cannot run {lang} here")
    expected = oracle.observe_program(source, lang)[:2]
    targets = [t for t in targets if ready[t]]
    with ThreadPoolExecutor(4) as pool:
        got = list(pool.map(lambda t: oracle.observe_program(migrate_source(source, lang, t, use_cache=False), t)[:2], targets))
    assert dict(zip(targets, got)) == dict.fromkeys(targets, expected)


@pytest.mark.parametrize("name", SAME)
def test_every_target_takes_the_same_path(name):
    agree(*SAME[name], oracle.ALL_LANGS)


def test_a_handler_and_what_follows_it():
    agree(*CATCHING, ("python", "cpp", "java", "csharp"))


@pytest.mark.parametrize("lang, source, why", REFUSED, ids=[f"{r[0]}-{i}" for i, r in enumerate(REFUSED)])
def test_what_would_take_another_path_is_refused(lang, source, why):
    for target in ("python", "cpp", "java"):
        with pytest.raises(ValueError, match=why):
            migrate_source(source, lang, target, use_cache=False)

"""Independent source/target execution for expanded integer and collection operations."""
import random
import unittest

from concurrent.futures import ThreadPoolExecutor
from universal_migrator.errors import Unsupported
from migrator import LANGS, translate, translate_legacy
from universal_migrator.portable import translate_modules
from test_migrator import available, execute, execute_many
from pools import pool_size


def java_main(body):
    return 'public class Main { public static void main(String[] args) {\n' + body + '\n} }'


class StrictJavaIntegerExpansion(unittest.TestCase):
    @unittest.skipUnless(available('java'), 'JDK unavailable')
    def test_bitwise_radix_and_api_differential(self):
        rng = random.Random(18471)
        edges = [-2**31, -1, 0, 1, 31, 32, 63, 64, 2**31-1]
        cases = ['0xffff_ffff', '-0x80000000', '0b1010_0011', '0_77', '1__000',
                 '0xffffffffffffffffL', '0x8000000000000000L', 'Integer.SIZE', 'Long.BYTES',
                 'Math.abs(Integer.MIN_VALUE)', 'Math.abs(Long.MIN_VALUE)', 'Math.floorDiv(Long.MIN_VALUE,-1)',
                 'Math.floorMod(-11L, 3)', 'Math.floorMod(11L, -3)', 'Math.toIntExact(42L)',
                 'Math.addExact(20,22)', 'Math.multiplyExact(3L,14)', 'Math.subtractExact(50,8)',
                 'Math.incrementExact(41)', 'Math.decrementExact(43L)', 'Math.negateExact(-42)',
                 'Math.min(1,Long.MAX_VALUE)', 'Math.max(-1L,0)', 'Integer.sum(Integer.MAX_VALUE,1)',
                 'Long.sum(Long.MAX_VALUE,1L)', 'Long.compareUnsigned(-1L,1)',
                 'Integer.divideUnsigned(-1,2)', 'Long.remainderUnsigned(-1L,3L)',
                 '1 | 2 ^ 3 & 7 << 2 + 1', '~0', '~0L', '1 << 32L', '1L << 64',
                 'Integer.compare(-1,1)', 'Long.signum(Long.MIN_VALUE)', 'Integer.signum(0)',
                 'Integer.min(-1,1)', 'Long.max(-1L,1)']
        for owner, values in [('Integer', edges), ('Long', [-2**63, -1, 0, 1, 2**63-1])]:
            suffix = 'L' if owner == 'Long' else ''
            for n in values:
                for method in ('bitCount','numberOfLeadingZeros','numberOfTrailingZeros','highestOneBit','lowestOneBit','reverse','reverseBytes','signum'):
                    cases.append(f'{owner}.{method}({n}{suffix})')
                for d in (-65, -1, 0, 32, 64, 65):
                    cases.extend([f'{owner}.rotateLeft({n}{suffix},{d})', f'{owner}.rotateRight({n}{suffix},{d})'])
        for _ in range(80):
            a, b = rng.randint(-2**31, 2**31-1), rng.choice(edges)
            op = rng.choice(('<<','>>','>>>','&','|','^'))
            cases.append(f'({a}) {op} ({b})')
        batches = [(start, java_main('\n'.join(f'System.out.println({c});' for c in cases[start:start+60])))
                   for start in range(0, len(cases), 60)]
        def _run_batch(item):
            start, source = item
            generated = translate(source, 'java', 'python')
            return start, generated, translate(source, 'java', 'python'), execute('python', generated), execute('java', source)
        with ThreadPoolExecutor(max_workers=pool_size(6)) as pool:
            for start, gen1, gen2, py_out, java_out in pool.map(_run_batch, batches):
                with self.subTest(batch=start):
                    self.assertEqual(gen1, gen2)
                    self.assertEqual(py_out, java_out)

    @unittest.skipUnless(available('java'), 'JDK unavailable')
    def test_compound_assignment_and_mixed_width(self):
        source = java_main('''int a = -1; a >>>= 2; a <<= 32L; a ^= 0xffffffffffffffffL;
            a &= 0x7fff_ffff; a |= 0x8000_0000; a >>= -1;
            long b = 0x8000000000000000L; b >>>= 63; b |= a;
            System.out.println(a); System.out.println(b);
            int m = Math.floorMod(-19L, 5); int z = Long.bitCount(b);
            System.out.println(m + z); System.out.println(Integer.rotateLeft(a, z));''')
        self.assertEqual(execute('python',translate(source,'java','python')), execute('java',source))

    def test_reject_bad_literals_overloads_and_exceptional_execution(self):
        for expression in ('0x_1','0b2','08','1_', '2147483648','0x100000000',
                           '0xfffffffffffffffffL','Integer.bitCount(1L)', 'Long.rotateLeft(1,1L)',
                           'Math.addExact(Integer.MAX_VALUE,1)','Math.toIntExact(Long.MAX_VALUE)',
                           'Integer.divideUnsigned(1,0)','Math.floorMod(1,0)', 'Math.random()', 'Math.abs(1,2)'):
            with self.subTest(expression=expression), self.assertRaises(Unsupported):
                translate(java_main(f'System.out.println({expression});'),'java','python')


COLLECTION_SOURCE = '''def transform(s: str) -> str:
    return s.removeprefix("😀").removesuffix("é").replace("", "|")
a = "😀a😀aaa😀é"
print(transform(a))
print(a.find("a"))
print(a.rfind("aa"))
print(a.find("absent"))
print(a.rfind(""))
print(a.count("aa"))
print(a.count(""))
print(a.count("😀"))
print(a.startswith("😀"))
print(a.endswith("é"))
print(a.isascii())
print("".isascii())
print("abc".isascii())
print(a.removeprefix("x"))
print(a.removesuffix(""))
print(a[-2:])
print(a[:3])
print(a[1:-1])
print(a[9223372036854775807:])
print(a[-9223372036854775808:2])
print(a[4:2])
print(a[-1])
print(a[0])
print("😀".replace("", "✨"))
print("".replace("", "x"))
print("aaa".replace("aa", "b"))
v = [1, -9223372036854775808, 1, 9223372036854775807]
w = v.copy()
x = v[1:3]
y = v[:]
w[0] = 9
x[0] = 0
y[3] = 8
print(v.count(1))
print(w.index(1))
print(v[1])
print(v[3])
print(x[0])
print(v[-4:][-1])
print(len(v[3:1]))
print(len(v[:0]))
print(len(v[-9223372036854775808:9223372036854775807]))
'''


class PortableCollectionExpansion(unittest.TestCase):
    def test_all_emitters_and_available_differential(self):
        jobs = [('ref', 'python', COLLECTION_SOURCE)]
        for target in LANGS:
            for optimize in (True, False):
                with self.subTest(target=target, optimize=optimize):
                    code = translate_legacy(COLLECTION_SOURCE, 'python', target, rich=True, optimize_ir=optimize)
                    self.assertEqual(code, translate_legacy(COLLECTION_SOURCE, 'python', target, rich=True, optimize_ir=optimize))
                    if available(target):
                        jobs.append(((target, optimize), target, code))
        results = execute_many(jobs)
        expected = results['ref']
        for key, actual in results.items():
            if key != 'ref':
                with self.subTest(target=key[0], optimize=key[1]):
                    self.assertEqual(actual, expected)

    def test_linked_module(self):
        sources = {'entry':'from helper import clean\nprint(clean("😀abc😀"))\n',
                   'helper':'def clean(s: str) -> str:\n    return s[1:-1].replace("b", "!")\n'}
        jobs = []
        for target in LANGS:
            code = translate_modules(sources, 'entry', target)
            if available(target):
                jobs.append((target, target, code))
        for target, actual in execute_many(jobs).items():
            with self.subTest(target=target):
                self.assertEqual(actual, 'a!c\n')

    def test_reject_unsupported_signatures_and_strict_mode(self):
        for source in ('print("abc".find("a", 1))','print("abc"[::2])','print("abc"[True])',
                       'print([1,2].count("1"))','print("abc".startswith(("a", "b")))',
                       'print([1,2].copy(1))','print("a".replace("a","b",1))'):
            with self.subTest(source=source), self.assertRaises(Unsupported):
                translate_legacy(source,'python','c',rich=True)
        with self.assertRaises(Unsupported): translate('print("a".find("a"))','python','c')
        with self.assertRaises(Unsupported):
            translate_legacy('def f() -> str:\n    print(1)\n    return "a"\nprint(f().find(f()))\n','python','c',rich=True)

    def test_runtime_errors_are_not_silently_successful(self):
        for source in ('print("😀"[1])','print([1].index(2))'):
            for target in LANGS:
                if not available(target): continue
                with self.subTest(source=source,target=target), self.assertRaises(Exception):
                    execute(target,translate_legacy(source,'python',target,rich=True))


ARRAY_SOURCES = {
    'python': '''a = [3, -9223372036854775808, 3, 9223372036854775807, 1]
b = a
c = a.copy()
a.sort()
print(b[0])
print(b[4])
a.reverse()
print(b[0])
print(b[4])
print(c[0])
e: list[int] = []
e.reverse()
e.sort()
print(len(e))
''',
    'java': '''import java.util.Arrays;
public class Main {public static void main(String[] args) {
long[] a = new long[]{3L, Long.MIN_VALUE, 3L, Long.MAX_VALUE, 1L};
long[] b = a; long[] c = Arrays.copyOf(a, 7); long[] d = Arrays.copyOf(a, 3);
System.out.println(Arrays.equals(a,b)); System.out.println(Arrays.equals(a,c));
System.out.println(Arrays.equals(d, Arrays.copyOf(a,3)));
Arrays.sort(a); System.out.println(b[0]); System.out.println(b[4]);
System.out.println(c[0]); System.out.println(c[5]); System.out.println(d[2]);
long[] e = new long[0]; Arrays.sort(e);
System.out.println(Arrays.equals(e,Arrays.copyOf(a,0)));
}}''',
    'csharp': '''using System;
long[] a = new long[]{3L, long.MinValue, 3L, long.MaxValue, 1L};
long[] b = a; Array.Sort(a); Console.WriteLine(b[0]); Console.WriteLine(b[4]);
Console.WriteLine(Array.IndexOf(a, 3L)); Console.WriteLine(Array.LastIndexOf(a, 3L));
Array.Reverse(a); Console.WriteLine(b[0]); Console.WriteLine(b[4]);
Console.WriteLine(Array.IndexOf(a, 2L)); Console.WriteLine(Array.LastIndexOf(a, 2L));
long[] e = new long[0]; Array.Sort(e); Array.Reverse(e);
Console.WriteLine(Array.LastIndexOf(e, 3L));
''',
}


class SharedArrayExpansion(unittest.TestCase):
    def test_array_mutations_and_value_operations(self):
        expected_csharp = '-9223372036854775808\n9223372036854775807\n2\n3\n9223372036854775807\n-9223372036854775808\n-1\n-1\n-1\n'
        jobs = []
        for source_lang, source in ARRAY_SOURCES.items():
            if available(source_lang):
                jobs.append((('ref', source_lang), source_lang, source))
            for target in LANGS:
                code = translate_legacy(source, source_lang, target, rich=True)
                if available(target):
                    jobs.append(((source_lang, target), target, code))
        results = execute_many(jobs)
        for source_lang in ARRAY_SOURCES:
            expected = results.get(('ref', source_lang), expected_csharp)
            for target in LANGS:
                if (source_lang, target) in results:
                    with self.subTest(source=source_lang, target=target):
                        self.assertEqual(results[source_lang, target], expected)

    def test_reject_overloads_and_binding_conflicts(self):
        invalid = [
            ('python','a=[1]\na.sort(reverse=True)\n'),
            ('python','a="a"\na.reverse()\n'),
            ('java','public class Main {public static void main(String[] args) {long[] a=new long[2]; Arrays.sort(a);}}'),
            ('java','import java.util.Arrays; public class Main {public static void main(String[] args) {long[] a=new long[2]; Arrays.sort(a,0,1);}}'),
            ('csharp','using System; long[] a=new long[2]; Array.Sort(a,0,1);'),
            ('csharp','using System; long[] a=new long[2]; Console.WriteLine(Array.IndexOf(a,1L,0));'),
        ]
        for lang,source in invalid:
            with self.subTest(source=source),self.assertRaises(Unsupported):
                translate_legacy(source,lang,'python',rich=True)


class RustIntegerMethodsExpansion(unittest.TestCase):
    def test_model_and_native_target_execution(self):
        import pathlib
        import tempfile
        import compiler_pipeline.native.semantic_core as s
        import compiler_pipeline.native.rust_frontend as rust
        profile=s.SemanticProfile('rust',rust_overflow_checks=True,rust_panic='abort')
        methods={
            'complement': ('!x', lambda x: ~x),
            'wrapneg': ('x.wrapping_neg()', lambda x: (-(x)+(1<<31))%(1<<32)-(1<<31)),
            'satneg': ('x.saturating_neg()', lambda x: min(-x,(1<<31)-1)),
            'wrapabs': ('x.wrapping_abs()', lambda x: x if x==-(1<<31) else abs(x)),
            'satabs': ('x.saturating_abs()', lambda x: min(abs(x),(1<<31)-1)),
            'bounded': ('x.min(5i32).max(-5i32)', lambda x: min(max(x,-5),5)),
            'sign': ('x.signum()', lambda x: (x>0)-(x<0)),
            'positive': ('if x.is_positive() { 1i32 } else { 0i32 }', lambda x: int(x>0)),
            'negative': ('if x.is_negative() { 1i32 } else { 0i32 }', lambda x: int(x<0)),
        }
        values=[-(1<<31),-100,-5,-1,0,1,5,100,(1<<31)-1]
        source='\n'.join(f'pub fn {name}(x:i32)->i32 {{ {expression} }}' for name,(expression,_) in methods.items())
        with tempfile.TemporaryDirectory() as d:
            path=pathlib.Path(d)/'source.rs';path.write_text(source)
            # Without rustc this is deliberately a model-only preview, not
            # evidence of a compiler-validated Rust source program.
            functions=rust.extract(path,profile,list(methods),trusted=available('rust'),allow_uncompiled=not available('rust'))
            expected=[];calls=[]
            for fn in functions:
                for x in values:
                    result=methods[fn.name][1](x);expected.append(str(result))
                    self.assertEqual(s.evaluate(fn,{'x':x}),result)
                    calls.append(f'printf("%lld\\n", (long long){fn.name}({s._literal(s.IntegerType(32,True),x,"c")}));')
            for target in ('c','cpp'):
                if not available(target):continue
                code='';seen=set()
                for fn in functions:
                    lowered=s.lower_function(fn,s.SemanticProfile(target))['code']
                    for line in lowered.splitlines():
                        if line.startswith(('#include','static inline')):
                            if line in seen:continue
                            seen.add(line)
                        code+=line+'\n'
                code+='\n#include <stdio.h>\nint main(void){\n'+'\n'.join(calls)+'\nreturn 0;}'
                self.assertEqual(execute(target,code),'\n'.join(expected)+'\n')
            if available('rust'):
                program=source+'\nfn main(){\n'+'\n'.join(f'println!("{{}}",{name}({x}i32));' for name in methods for x in values)+'\n}'
                self.assertEqual(execute('rust',program),'\n'.join(expected)+'\n')

    def test_invalid_unsigned_method_rejected(self):
        import pathlib
        import compiler_pipeline.native.semantic_core as s
        from compiler_pipeline.native.rust_frontend import Parser
        profile=s.SemanticProfile('rust',rust_overflow_checks=True,rust_panic='abort')
        for expression in ('x.saturating_neg()','x.wrapping_abs()','x.signum()','x.min(1i32)'):
            with self.subTest(expression=expression),self.assertRaises(s.SemanticError):
                Parser(pathlib.Path('source.rs'),f'pub fn calc(x:u32)->u32 {{ {expression} }}',profile,{}).functions(['calc'])

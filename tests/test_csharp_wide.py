"""Focused regressions for the C# for-loop subset."""
import contextlib
import io

from universal_migrator.frontends.csharp import translate_csharp
from universal_migrator.legacy.frontend import Unsupported


SOURCE = '''using System;
public class Program {
    public static void Main() {
        long total = 0L;
        for (long i = 0L; i < 6L; i++) {
            total = total + i;
        }
        long j = 0L;
        for (j = 0L; j < 3L; j += 1L) {
            total = total + 10L;
        }
        for (; j > 0L; --j) total = total + 1L;
        Console.WriteLine(total);
    }
}
'''


def main():
    csharp = translate_csharp(SOURCE, 'csharp')
    assert 'while ((v___um_csharp_for_0 < 6L)) {' in csharp
    assert 'v___um_csharp_for_0 = add(v___um_csharp_for_0, 1L);' in csharp
    assert 'while ((v_j < 3L)) {' in csharp
    assert 'v_j = add(v_j, 1L);' in csharp
    assert 'v_j = sub(v_j, 1L);' in csharp

    python = translate_csharp(SOURCE, 'python')
    namespace = {'__name__': 'csharp_for_test'}
    stdout = io.StringIO()
    with contextlib.redirect_stdout(stdout):
        exec(compile(python, '<translated-csharp-for>', 'exec'), namespace)
        namespace['main']()
    assert stdout.getvalue() == '48\n'

    # The source loop variable has for-statement scope and cannot escape it.
    out_of_scope = '''class Program {
        static void Main() {
            for (long i = 0L; i < 1L; i++) { }
            Console.WriteLine(i);
        }
    }'''
    try:
        translate_csharp(out_of_scope, 'python')
    except Unsupported as exc:
        assert 'uninitialized variable i' in str(exc)
    else:
        raise AssertionError('for-local variable escaped its source scope')

    shadowing = '''class Program {
        static void Main() {
            long i = 7L;
            for (long i = 0L; i < 1L; i++) { }
        }
    }'''
    try:
        translate_csharp(shadowing, 'python')
    except Unsupported as exc:
        assert 'for-local shadows an active local or parameter' in str(exc)
    else:
        raise AssertionError('for-local shadowing an active local was accepted')

    parameter_shadowing = '''class Program {
        static long keep(long i) {
            for (long i = 0L; i < 1L; i++) { }
            return i;
        }
        static void Main() { Console.WriteLine(keep(7L)); }
    }'''
    try:
        translate_csharp(parameter_shadowing, 'python')
    except Unsupported as exc:
        assert 'for-local shadows an active local or parameter' in str(exc)
    else:
        raise AssertionError('for-local shadowing a parameter was accepted')

    # Sibling declaration spaces can reuse a loop-local name.
    following_local = '''class Program {
        static void Main() {
            for (long i = 0L; i < 1L; i++) { }
            { long i = 7L; Console.WriteLine(i); }
        }
    }'''
    translated = translate_csharp(following_local, 'python')
    namespace = {'__name__': 'csharp_for_scope_test'}
    stdout = io.StringIO()
    with contextlib.redirect_stdout(stdout):
        exec(compile(translated, '<translated-csharp-for-scope>', 'exec'), namespace)
        namespace['main']()
    assert stdout.getvalue() == '7\n'

    for jump, expected in (('break', '1\n'), ('continue', '2\n')):
        loop_control = f'''class Program {{
            static void Main() {{
                long count = 0L;
                for (long i = 0L; i < 2L; i++) {{ count++; {jump}; }}
                Console.WriteLine(count);
            }}
        }}'''
        namespace = {'__name__': '__main__'}
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            exec(compile(translate_csharp(loop_control, 'python'), '<translated-csharp-loop>', 'exec'), namespace)
        assert stdout.getvalue() == expected

    for invalid in (
        '''class Program { static void Main() {
            for (long i = 0L; i < 1L; i++) { }
            long i = 7L;
        } }''',
        '''class Program { static void Main() {
            long i = 0L; long j = 0L;
            for (long k = 0L; k < 2L; j++) { }
        } }''',
        '''class Program { static void Main() {
            for (long i = 0L; ; i++) { }
        } }''',
    ):
        try:
            translate_csharp(invalid, 'python')
        except Unsupported:
            pass
        else:
            raise AssertionError('unsupported C# for-loop form was accepted')

    print('C# for-loop regressions passed')


import unittest as _unittest


class CSharpWideTests(_unittest.TestCase):
    def test_csharp_for_loop_regressions(self):
        main()


if __name__ == '__main__':
    main()

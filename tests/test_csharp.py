"""Focused parser, semantic and output regressions for the C# subset."""
import contextlib
import io

from universal_migrator.frontends.csharp import CSharpParser, lex_csharp, translate_csharp
from universal_migrator.legacy.frontend import Unsupported


SOURCE = r'''using System;
public static class Program {
    private static long sum(long n) {
        if (n <= 0L) {
            return 0L;
        }
        return n + sum(n - 1L);
    }
    public static void Main(string[] args) {
        long value = sum(5L);
        bool positive = value > 0L && value < 100L;
        Console.WriteLine(value);
        if (positive) { Console.WriteLine(1L); }
    }
}
'''


def main():
    parsed = CSharpParser(SOURCE).program()
    assert parsed.lang == 'csharp'
    assert [f[0] for f in parsed.funcs] == ['sum']
    assert parsed.main is not None

    csharp = translate_csharp(SOURCE, 'csharp')
    assert 'public static class Program' in csharp
    assert 'private static long f_5_entry_sum(long v_n)' in csharp
    assert 'checked(a + b)' in csharp
    assert '&&' in csharp
    assert 'Console.WriteLine(v_value);' in csharp

    python = translate_csharp(SOURCE, 'python')
    assert 'def f_5_entry_sum(v_n):' in python
    assert 'print(v_value)' in python
    assert 'def main():' in python

    typed_source = '''using System;
public class Program {
    public static void Main() {
        string label = "ready";
        bool isReady = label == "ready";
        if (isReady) { Console.WriteLine(1L); }
        else { Console.WriteLine(0L); }
    }
}
'''
    typed_csharp = translate_csharp(typed_source, 'csharp')
    assert 'string v_label = string.Empty;' in typed_csharp
    assert 'bool v_isReady = false;' in typed_csharp
    typed_python = translate_csharp(typed_source, 'python')
    assert "v_isReady = seq(v_label, 'ready')" in typed_python
    namespace = {'__name__': 'csharp_translation_test'}
    stdout = io.StringIO()
    with contextlib.redirect_stdout(stdout):
        exec(compile(python, '<translated-csharp-fixture>', 'exec'), namespace)
        namespace['main']()
    assert stdout.getvalue() == '15\n1\n'

    # The C# lexer reports location-aware errors and rejects unterminated
    # comments instead of silently dropping the rest of the source.
    try:
        lex_csharp('class Program { /* never closed')
    except Unsupported as exc:
        assert 'unterminated C# block comment' in str(exc)
    else:
        raise AssertionError('unterminated C# block comment was accepted')

    for bad in (
        'using System; class Program { static void Main() { int x = "wrong type"; } }',
        'using System; class Program { static void Main() { Console.WriteLine(1, 2); } }',
        'class Program { static long f(long x) { return x; } }',
    ):
        try:
            translate_csharp(bad, 'csharp')
        except Unsupported:
            pass
        else:
            raise AssertionError('unsupported/invalid C# program was accepted')

    print('C# parser and emitter regressions passed')


import unittest as _unittest


class CSharpTests(_unittest.TestCase):
    def test_csharp_parser_and_emitter_regressions(self):
        main()


if __name__ == '__main__':
    main()

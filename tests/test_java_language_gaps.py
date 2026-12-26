"""Java grammar regressions for native else-if chains."""
import contextlib
import io

from compiler_pipeline.native.java_objects import JavaParser, translate_java_objects


SOURCE = '''public class Main {
    static long classify(long value) {
        if (value < 0L) { return -1L; }
        else if (value == 0L) { return 0L; }
        else if (value < 10L) { return 1L; }
        else { return 2L; }
    }
    public static void main(String[] args) {
        System.out.println(classify(-3L));
        System.out.println(classify(0L));
        System.out.println(classify(4L));
        System.out.println(classify(12L));
    }
}
'''


def main():
    parsed = JavaParser(SOURCE).program()
    branch = parsed.funcs[0][3][0]
    assert branch[0] == 'if' and branch[3][0][0] == 'if'
    generated = translate_java_objects(SOURCE, 'python')
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        exec(compile(generated, '<generated-python>', 'exec'), {'__name__': '__main__'})
    assert output.getvalue() == '-1\n0\n1\n2\n', output.getvalue()
    print('Java else-if regression passed')


import unittest as _unittest


class JavaLanguageGapTests(_unittest.TestCase):
    def test_java_else_if_regression(self):
        main()


if __name__ == '__main__':
    main()

"""Focused regressions for Java basic-for lowering."""
import contextlib
import io
import shutil
import subprocess
import tempfile
from pathlib import Path

from compiler_pipeline.managed_frontend import jdk_launcher
from universal_migrator.legacy.frontend import Unsupported
from compiler_pipeline.native.java_objects import JavaParser, translate_java_objects


SOURCE = '''public class Main {
    static long sum(long limit) {
        long total = 0L;
        for (long i = 0L; i < limit; i = i + 1L) {
            if (i == 2L) { continue; }
            total = total + i;
        }
        return total;
    }
    public static void main(String[] args) {
        System.out.println(sum(5L));
        long visited = 0L;
        for (long i = 0L; i < 10L; i = i + 1L) {
            if (i == 2L) { continue; }
            if (i == 5L) { break; }
            visited = visited + 1L;
        }
        System.out.println(visited);
        long pairs = 0L;
        for (long i = 0L; i < 2L; i = i + 1L) {
            for (long j = 0L; j < 3L; j = j + 1L) {
                pairs = pairs + 1L;
            }
        }
        System.out.println(pairs);
        for (long i = 0L; i < 1L; i = i + 1L) { }
        long i = 42L;
        System.out.println(i);
        long cursor = 0L;
        for (; cursor < 2L;) { cursor = cursor + 1L; }
        System.out.println(cursor);
        long ticks = 0L;
        for (long n = 0L; ; n = n + 1L) {
            ticks = ticks + 1L;
            if (ticks == 3L) { break; }
        }
        System.out.println(ticks);
    }
}
'''


def execute(source):
    generated = translate_java_objects(source, 'python')
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        exec(compile(generated, '<generated-python>', 'exec'), {'__name__': '__main__'})
    return output.getvalue()


def execute_java_target(source):
    """Compile and run the emitted Java when a JDK is available."""
    if not shutil.which('javac') or not shutil.which('java'):
        return None
    with tempfile.TemporaryDirectory() as td:
        path = Path(td) / 'Main.java'
        path.write_text(translate_java_objects(source, 'java'), encoding='utf-8')
        build = subprocess.run(
            ['javac', '--release', '8', path.name], cwd=td,
            capture_output=True, text=True, timeout=30,
        )
        if build.returncode:
            raise AssertionError('javac failed:\n' + build.stderr)
        run = subprocess.run(
            [jdk_launcher() or 'java', '-cp', td, 'Main'], cwd=td,
            capture_output=True, text=True, timeout=30,
        )
        if run.returncode:
            raise AssertionError('Java output failed:\n' + run.stderr)
        return run.stdout


def main():
    parsed = JavaParser(SOURCE).program()
    assert any(statement[0] == 'while' for statement in parsed.funcs[0][3])
    assert execute(SOURCE) == '8\n4\n6\n42\n2\n3\n'
    native_output = execute_java_target(SOURCE)
    if native_output is not None:
        assert native_output == '8\n4\n6\n42\n2\n3\n'

    for unsupported in (
        SOURCE.replace('i = i + 1L', 'i++', 1),
        SOURCE.replace('i < limit', 'i', 1),
    ):
        try:
            translate_java_objects(unsupported, 'python')
        except Unsupported:
            pass
        else:
            raise AssertionError('unsupported for-loop syntax was accepted')

    out_of_scope = '''public class Main {
        public static void main(String[] args) {
            for (long i = 0L; i < 1L; i = i + 1L) { }
            System.out.println(i);
        }
    }
    '''
    try:
        translate_java_objects(out_of_scope, 'python')
    except Unsupported:
        pass
    else:
        raise AssertionError('for initializer variable escaped its Java scope')
    print('Java basic-for regressions passed')


import unittest as _unittest


class JavaForTests(_unittest.TestCase):
    def test_java_basic_for_regressions(self):
        main()


if __name__ == '__main__':
    main()

"""The JUnit stand-in, the runner and the Python assertions that are written beside migrated tests."""
from __future__ import annotations

_ASSERTION_RUNTIME_NAMES = frozenset({
    "_jeq",
    "_invoke",
    "_jstr",
    "JObject",
    "JThrowable",
    "JException",
    "JRuntimeException",
    "JIllegalArgumentException",
    "JIllegalStateException",
    "JNumberFormatException",
    "JNullPointerException",
    "JArithmeticException",
    "JIndexOutOfBoundsException",
    "JArrayIndexOutOfBoundsException",
    "JStringIndexOutOfBoundsException",
    "JUnsupportedOperationException",
    "JNoSuchElementException",
    "JClassCastException",
    "JAssertionError",
    "JOutOfMemoryError",
    "JIOException",
})
_SHIM_ANNOTATIONS = {
    "org/junit/jupiter/api/Test.java": """\
package org.junit.jupiter.api;
import java.lang.annotation.*;
@Retention(RetentionPolicy.RUNTIME)
@Target(ElementType.METHOD)
public @interface Test {}
""",
    "org/junit/jupiter/api/BeforeEach.java": """\
package org.junit.jupiter.api;
import java.lang.annotation.*;
@Retention(RetentionPolicy.RUNTIME)
@Target(ElementType.METHOD)
public @interface BeforeEach {}
""",
    "org/junit/jupiter/api/AfterEach.java": """\
package org.junit.jupiter.api;
import java.lang.annotation.*;
@Retention(RetentionPolicy.RUNTIME)
@Target(ElementType.METHOD)
public @interface AfterEach {}
""",
    "org/junit/jupiter/api/Disabled.java": """\
package org.junit.jupiter.api;
import java.lang.annotation.*;
@Retention(RetentionPolicy.RUNTIME)
@Target({ElementType.TYPE, ElementType.METHOD})
public @interface Disabled {
    String value() default "";
}
""",
    "org/junit/jupiter/api/function/Executable.java": """\
package org.junit.jupiter.api.function;
@FunctionalInterface
public interface Executable {
    void execute() throws Throwable;
}
""",
    "org/junit/jupiter/params/ParameterizedTest.java": """\
package org.junit.jupiter.params;
import java.lang.annotation.*;
@Retention(RetentionPolicy.RUNTIME)
@Target(ElementType.METHOD)
public @interface ParameterizedTest {}
""",
    "org/junit/jupiter/params/provider/ValueSource.java": """\
package org.junit.jupiter.params.provider;
import java.lang.annotation.*;
@Retention(RetentionPolicy.RUNTIME)
@Target(ElementType.METHOD)
public @interface ValueSource {
    int[] ints() default {};
    long[] longs() default {};
    double[] doubles() default {};
    String[] strings() default {};
    boolean[] booleans() default {};
}
""",
}
_ASSERTIONS_STUB_JAVA = """\
package org.junit.jupiter.api;
import org.junit.jupiter.api.function.Executable;
public final class Assertions {
    private Assertions() {}
    public static void assertEquals(int expected, int actual) {}
    public static void assertEquals(int expected, int actual, String message) {}
    public static void assertEquals(long expected, long actual) {}
    public static void assertEquals(long expected, long actual, String message) {}
    public static void assertEquals(double expected, double actual) {}
    public static void assertEquals(double expected, double actual, String message) {}
    public static void assertEquals(double expected, double actual, double delta) {}
    public static void assertEquals(double expected, double actual, double delta, String message) {}
    public static void assertEquals(float expected, float actual) {}
    public static void assertEquals(float expected, float actual, String message) {}
    public static void assertEquals(float expected, float actual, float delta) {}
    public static void assertEquals(float expected, float actual, float delta, String message) {}
    public static void assertEquals(boolean expected, boolean actual) {}
    public static void assertEquals(boolean expected, boolean actual, String message) {}
    public static void assertEquals(char expected, char actual) {}
    public static void assertEquals(char expected, char actual, String message) {}
    public static void assertEquals(byte expected, byte actual) {}
    public static void assertEquals(byte expected, byte actual, String message) {}
    public static void assertEquals(short expected, short actual) {}
    public static void assertEquals(short expected, short actual, String message) {}
    public static void assertEquals(Object expected, Object actual) {}
    public static void assertEquals(Object expected, Object actual, String message) {}

    public static void assertNotEquals(int unexpected, int actual) {}
    public static void assertNotEquals(int unexpected, int actual, String message) {}
    public static void assertNotEquals(long unexpected, long actual) {}
    public static void assertNotEquals(long unexpected, long actual, String message) {}
    public static void assertNotEquals(double unexpected, double actual) {}
    public static void assertNotEquals(double unexpected, double actual, String message) {}
    public static void assertNotEquals(float unexpected, float actual) {}
    public static void assertNotEquals(float unexpected, float actual, String message) {}
    public static void assertNotEquals(boolean unexpected, boolean actual) {}
    public static void assertNotEquals(boolean unexpected, boolean actual, String message) {}
    public static void assertNotEquals(char unexpected, char actual) {}
    public static void assertNotEquals(char unexpected, char actual, String message) {}
    public static void assertNotEquals(byte unexpected, byte actual) {}
    public static void assertNotEquals(byte unexpected, byte actual, String message) {}
    public static void assertNotEquals(short unexpected, short actual) {}
    public static void assertNotEquals(short unexpected, short actual, String message) {}
    public static void assertNotEquals(Object unexpected, Object actual) {}
    public static void assertNotEquals(Object unexpected, Object actual, String message) {}

    public static void assertTrue(boolean condition) {}
    public static void assertTrue(boolean condition, String message) {}
    public static void assertFalse(boolean condition) {}
    public static void assertFalse(boolean condition, String message) {}
    public static void assertNull(Object actual) {}
    public static void assertNull(Object actual, String message) {}
    public static void assertNotNull(Object actual) {}
    public static void assertNotNull(Object actual, String message) {}

    public static void assertArrayEquals(int[] expected, int[] actual) {}
    public static void assertArrayEquals(int[] expected, int[] actual, String message) {}
    public static void assertArrayEquals(long[] expected, long[] actual) {}
    public static void assertArrayEquals(long[] expected, long[] actual, String message) {}
    public static void assertArrayEquals(double[] expected, double[] actual) {}
    public static void assertArrayEquals(double[] expected, double[] actual, String message) {}
    public static void assertArrayEquals(double[] expected, double[] actual, double delta) {}
    public static void assertArrayEquals(double[] expected, double[] actual, double delta, String message) {}
    public static void assertArrayEquals(float[] expected, float[] actual) {}
    public static void assertArrayEquals(float[] expected, float[] actual, String message) {}
    public static void assertArrayEquals(float[] expected, float[] actual, float delta) {}
    public static void assertArrayEquals(float[] expected, float[] actual, float delta, String message) {}
    public static void assertArrayEquals(boolean[] expected, boolean[] actual) {}
    public static void assertArrayEquals(boolean[] expected, boolean[] actual, String message) {}
    public static void assertArrayEquals(byte[] expected, byte[] actual) {}
    public static void assertArrayEquals(byte[] expected, byte[] actual, String message) {}
    public static void assertArrayEquals(short[] expected, short[] actual) {}
    public static void assertArrayEquals(short[] expected, short[] actual, String message) {}
    public static void assertArrayEquals(char[] expected, char[] actual) {}
    public static void assertArrayEquals(char[] expected, char[] actual, String message) {}
    public static void assertArrayEquals(Object[] expected, Object[] actual) {}
    public static void assertArrayEquals(Object[] expected, Object[] actual, String message) {}

    public static <T extends Throwable> T assertThrows(Class<T> expectedType, Executable executable) { return null; }
    public static <T extends Throwable> T assertThrows(Class<T> expectedType, Executable executable, String message) { return null; }
}
"""
_ASSERTIONS_JVM_JAVA = """\
package org.junit.jupiter.api;
import java.util.Arrays;
import java.util.Objects;
import org.junit.jupiter.api.function.Executable;

public final class Assertions {
    private Assertions() {}
    private static void fail(String msg) { throw new AssertionError(msg); }
    private static String prefix(String msg, String detail) {
        return (msg == null || msg.isEmpty()) ? detail : msg + " ==> " + detail;
    }

    public static void assertEquals(int expected, int actual) { assertEquals(expected, actual, null); }
    public static void assertEquals(int expected, int actual, String message) {
        if (expected != actual) fail(prefix(message, "expected: <" + expected + "> but was: <" + actual + ">"));
    }
    public static void assertEquals(long expected, long actual) { assertEquals(expected, actual, null); }
    public static void assertEquals(long expected, long actual, String message) {
        if (expected != actual) fail(prefix(message, "expected: <" + expected + "> but was: <" + actual + ">"));
    }
    public static void assertEquals(double expected, double actual) { assertEquals(expected, actual, (String) null); }
    public static void assertEquals(double expected, double actual, String message) {
        if (Double.compare(expected, actual) != 0) fail(prefix(message, "expected: <" + expected + "> but was: <" + actual + ">"));
    }
    public static void assertEquals(double expected, double actual, double delta) { assertEquals(expected, actual, delta, null); }
    public static void assertEquals(double expected, double actual, double delta, String message) {
        if (Double.isNaN(delta) || delta < 0.0) fail(prefix(message, "positive delta expected but was: <" + delta + ">"));
        if (Double.compare(expected, actual) == 0) return;
        if (!(Math.abs(expected - actual) <= delta)) fail(prefix(message, "expected: <" + expected + "> but was: <" + actual + ">"));
    }
    public static void assertEquals(float expected, float actual) { assertEquals(expected, actual, (String) null); }
    public static void assertEquals(float expected, float actual, String message) {
        if (Float.compare(expected, actual) != 0) fail(prefix(message, "expected: <" + expected + "> but was: <" + actual + ">"));
    }
    public static void assertEquals(float expected, float actual, float delta) { assertEquals(expected, actual, delta, null); }
    public static void assertEquals(float expected, float actual, float delta, String message) {
        if (Float.isNaN(delta) || delta < 0.0f) fail(prefix(message, "positive delta expected but was: <" + delta + ">"));
        if (Float.compare(expected, actual) == 0) return;
        if (!(Math.abs(expected - actual) <= delta)) fail(prefix(message, "expected: <" + expected + "> but was: <" + actual + ">"));
    }
    public static void assertEquals(boolean expected, boolean actual) { assertEquals(expected, actual, null); }
    public static void assertEquals(boolean expected, boolean actual, String message) {
        if (expected != actual) fail(prefix(message, "expected: <" + expected + "> but was: <" + actual + ">"));
    }
    public static void assertEquals(char expected, char actual) { assertEquals(expected, actual, null); }
    public static void assertEquals(char expected, char actual, String message) {
        if (expected != actual) fail(prefix(message, "expected: <" + expected + "> but was: <" + actual + ">"));
    }
    public static void assertEquals(byte expected, byte actual) { assertEquals(expected, actual, null); }
    public static void assertEquals(byte expected, byte actual, String message) {
        if (expected != actual) fail(prefix(message, "expected: <" + expected + "> but was: <" + actual + ">"));
    }
    public static void assertEquals(short expected, short actual) { assertEquals(expected, actual, null); }
    public static void assertEquals(short expected, short actual, String message) {
        if (expected != actual) fail(prefix(message, "expected: <" + expected + "> but was: <" + actual + ">"));
    }
    public static void assertEquals(Object expected, Object actual) { assertEquals(expected, actual, null); }
    public static void assertEquals(Object expected, Object actual, String message) {
        if (!Objects.equals(expected, actual)) fail(prefix(message, "expected: <" + expected + "> but was: <" + actual + ">"));
    }

    public static void assertNotEquals(int unexpected, int actual) { assertNotEquals(unexpected, actual, null); }
    public static void assertNotEquals(int unexpected, int actual, String message) {
        if (unexpected == actual) fail(prefix(message, "expected: not equal but was: <" + actual + ">"));
    }
    public static void assertNotEquals(long unexpected, long actual) { assertNotEquals(unexpected, actual, null); }
    public static void assertNotEquals(long unexpected, long actual, String message) {
        if (unexpected == actual) fail(prefix(message, "expected: not equal but was: <" + actual + ">"));
    }
    public static void assertNotEquals(double unexpected, double actual) { assertNotEquals(unexpected, actual, null); }
    public static void assertNotEquals(double unexpected, double actual, String message) {
        if (Double.compare(unexpected, actual) == 0) fail(prefix(message, "expected: not equal but was: <" + actual + ">"));
    }
    public static void assertNotEquals(float unexpected, float actual) { assertNotEquals(unexpected, actual, null); }
    public static void assertNotEquals(float unexpected, float actual, String message) {
        if (Float.compare(unexpected, actual) == 0) fail(prefix(message, "expected: not equal but was: <" + actual + ">"));
    }
    public static void assertNotEquals(boolean unexpected, boolean actual) { assertNotEquals(unexpected, actual, null); }
    public static void assertNotEquals(boolean unexpected, boolean actual, String message) {
        if (unexpected == actual) fail(prefix(message, "expected: not equal but was: <" + actual + ">"));
    }
    public static void assertNotEquals(char unexpected, char actual) { assertNotEquals(unexpected, actual, null); }
    public static void assertNotEquals(char unexpected, char actual, String message) {
        if (unexpected == actual) fail(prefix(message, "expected: not equal but was: <" + actual + ">"));
    }
    public static void assertNotEquals(byte unexpected, byte actual) { assertNotEquals(unexpected, actual, null); }
    public static void assertNotEquals(byte unexpected, byte actual, String message) {
        if (unexpected == actual) fail(prefix(message, "expected: not equal but was: <" + actual + ">"));
    }
    public static void assertNotEquals(short unexpected, short actual) { assertNotEquals(unexpected, actual, null); }
    public static void assertNotEquals(short unexpected, short actual, String message) {
        if (unexpected == actual) fail(prefix(message, "expected: not equal but was: <" + actual + ">"));
    }
    public static void assertNotEquals(Object unexpected, Object actual) { assertNotEquals(unexpected, actual, null); }
    public static void assertNotEquals(Object unexpected, Object actual, String message) {
        if (Objects.equals(unexpected, actual)) fail(prefix(message, "expected: not equal but was: <" + actual + ">"));
    }

    public static void assertTrue(boolean condition) { assertTrue(condition, null); }
    public static void assertTrue(boolean condition, String message) {
        if (!condition) fail(prefix(message, "expected: <true> but was: <false>"));
    }
    public static void assertFalse(boolean condition) { assertFalse(condition, null); }
    public static void assertFalse(boolean condition, String message) {
        if (condition) fail(prefix(message, "expected: <false> but was: <true>"));
    }
    public static void assertNull(Object actual) { assertNull(actual, null); }
    public static void assertNull(Object actual, String message) {
        if (actual != null) fail(prefix(message, "expected: <null> but was: <" + actual + ">"));
    }
    public static void assertNotNull(Object actual) { assertNotNull(actual, null); }
    public static void assertNotNull(Object actual, String message) {
        if (actual == null) fail(prefix(message, "expected: not <null>"));
    }

    public static void assertArrayEquals(int[] expected, int[] actual) { assertArrayEquals(expected, actual, null); }
    public static void assertArrayEquals(int[] expected, int[] actual, String message) {
        if (!Arrays.equals(expected, actual)) fail(prefix(message, "arrays differ: " + Arrays.toString(expected) + " != " + Arrays.toString(actual)));
    }
    public static void assertArrayEquals(long[] expected, long[] actual) { assertArrayEquals(expected, actual, null); }
    public static void assertArrayEquals(long[] expected, long[] actual, String message) {
        if (!Arrays.equals(expected, actual)) fail(prefix(message, "arrays differ: " + Arrays.toString(expected) + " != " + Arrays.toString(actual)));
    }
    public static void assertArrayEquals(double[] expected, double[] actual) { assertArrayEquals(expected, actual, (String) null); }
    public static void assertArrayEquals(double[] expected, double[] actual, String message) {
        if (!Arrays.equals(expected, actual)) fail(prefix(message, "arrays differ: " + Arrays.toString(expected) + " != " + Arrays.toString(actual)));
    }
    public static void assertArrayEquals(double[] expected, double[] actual, double delta) { assertArrayEquals(expected, actual, delta, null); }
    public static void assertArrayEquals(double[] expected, double[] actual, double delta, String message) {
        if (expected == null && actual == null) return;
        if (expected == null || actual == null || expected.length != actual.length) {
            fail(prefix(message, "array lengths or nullness differ"));
        }
        for (int i = 0; i < expected.length; i++) {
            assertEquals(expected[i], actual[i], delta, message);
        }
    }
    public static void assertArrayEquals(float[] expected, float[] actual) { assertArrayEquals(expected, actual, (String) null); }
    public static void assertArrayEquals(float[] expected, float[] actual, String message) {
        if (!Arrays.equals(expected, actual)) fail(prefix(message, "arrays differ: " + Arrays.toString(expected) + " != " + Arrays.toString(actual)));
    }
    public static void assertArrayEquals(float[] expected, float[] actual, float delta) { assertArrayEquals(expected, actual, delta, null); }
    public static void assertArrayEquals(float[] expected, float[] actual, float delta, String message) {
        if (expected == null && actual == null) return;
        if (expected == null || actual == null || expected.length != actual.length) {
            fail(prefix(message, "array lengths or nullness differ"));
        }
        for (int i = 0; i < expected.length; i++) {
            assertEquals(expected[i], actual[i], delta, message);
        }
    }
    public static void assertArrayEquals(boolean[] expected, boolean[] actual) { assertArrayEquals(expected, actual, null); }
    public static void assertArrayEquals(boolean[] expected, boolean[] actual, String message) {
        if (!Arrays.equals(expected, actual)) fail(prefix(message, "arrays differ: " + Arrays.toString(expected) + " != " + Arrays.toString(actual)));
    }
    public static void assertArrayEquals(byte[] expected, byte[] actual) { assertArrayEquals(expected, actual, null); }
    public static void assertArrayEquals(byte[] expected, byte[] actual, String message) {
        if (!Arrays.equals(expected, actual)) fail(prefix(message, "arrays differ: " + Arrays.toString(expected) + " != " + Arrays.toString(actual)));
    }
    public static void assertArrayEquals(short[] expected, short[] actual) { assertArrayEquals(expected, actual, null); }
    public static void assertArrayEquals(short[] expected, short[] actual, String message) {
        if (!Arrays.equals(expected, actual)) fail(prefix(message, "arrays differ: " + Arrays.toString(expected) + " != " + Arrays.toString(actual)));
    }
    public static void assertArrayEquals(char[] expected, char[] actual) { assertArrayEquals(expected, actual, null); }
    public static void assertArrayEquals(char[] expected, char[] actual, String message) {
        if (!Arrays.equals(expected, actual)) fail(prefix(message, "arrays differ: " + Arrays.toString(expected) + " != " + Arrays.toString(actual)));
    }
    public static void assertArrayEquals(Object[] expected, Object[] actual) { assertArrayEquals(expected, actual, null); }
    public static void assertArrayEquals(Object[] expected, Object[] actual, String message) {
        if (!Arrays.equals(expected, actual)) fail(prefix(message, "arrays differ: " + Arrays.toString(expected) + " != " + Arrays.toString(actual)));
    }

    @SuppressWarnings("unchecked")
    public static <T extends Throwable> T assertThrows(Class<T> expectedType, Executable executable) {
        return assertThrows(expectedType, executable, null);
    }

    @SuppressWarnings("unchecked")
    public static <T extends Throwable> T assertThrows(Class<T> expectedType, Executable executable, String message) {
        if (executable == null) fail(prefix(message, "executable must not be null"));
        try {
            executable.execute();
        } catch (Throwable actual) {
            if (expectedType.isInstance(actual)) {
                return (T) actual;
            }
            fail(prefix(message, "Unexpected exception type thrown: expected <" + expectedType.getName() + "> but was <" + actual.getClass().getName() + ">: " + actual.getMessage()));
        }
        fail(prefix(message, "Expected " + expectedType.getName() + " to be thrown, but nothing was thrown."));
        return null;
    }
}
"""
_UMIG_JUNIT_RUNNER_JAVA = """\
import java.io.*;
import java.lang.reflect.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import org.junit.jupiter.api.*;
import org.junit.jupiter.params.*;
import org.junit.jupiter.params.provider.*;

public final class UmigJunitRunner {
    private static String json(String s) {
        if (s == null) return "null";
        StringBuilder b = new StringBuilder("\\"");
        for (char c : s.toCharArray()) {
            if (c == '"' || c == '\\\\') b.append('\\\\').append(c);
            else if (c == '\\n') b.append("\\\\n");
            else if (c == '\\r') b.append("\\\\r");
            else if (c == '\\t') b.append("\\\\t");
            else if (c < 32) b.append(String.format("\\\\u%04x", (int) c));
            else b.append(c);
        }
        return b.append('"').toString();
    }

    private static void emit(BufferedWriter out, String id, String status, String error) throws IOException {
        out.write("{\\"id\\":" + json(id) + ",\\"status\\":" + json(status) + ",\\"error\\":" + json(error) + "}");
        out.newLine();
    }

    private static Object[] extractValues(ValueSource vs) {
        if (vs.ints().length > 0) {
            int[] arr = vs.ints();
            Object[] res = new Object[arr.length];
            for (int i = 0; i < arr.length; i++) res[i] = arr[i];
            return res;
        }
        if (vs.longs().length > 0) {
            long[] arr = vs.longs();
            Object[] res = new Object[arr.length];
            for (int i = 0; i < arr.length; i++) res[i] = arr[i];
            return res;
        }
        if (vs.doubles().length > 0) {
            double[] arr = vs.doubles();
            Object[] res = new Object[arr.length];
            for (int i = 0; i < arr.length; i++) res[i] = arr[i];
            return res;
        }
        if (vs.strings().length > 0) {
            return vs.strings();
        }
        if (vs.booleans().length > 0) {
            boolean[] arr = vs.booleans();
            Object[] res = new Object[arr.length];
            for (int i = 0; i < arr.length; i++) res[i] = arr[i];
            return res;
        }
        return new Object[0];
    }

    private static Object coerceArg(Object val, Class<?> paramType) {
        if (val == null) return null;
        if (paramType == long.class || paramType == Long.class) {
            if (val instanceof Number n) return n.longValue();
        }
        if (paramType == double.class || paramType == Double.class) {
            if (val instanceof Number n) return n.doubleValue();
        }
        return val;
    }

    private static void runOne(BufferedWriter out, String id, Class<?> cls, Method m,
                               List<Method> befores, List<Method> afters, Object[] args, String disabledReason) throws IOException {
        if (disabledReason != null) {
            emit(out, id, "skipped", disabledReason);
            return;
        }
        Throwable failure = null;
        try {
            Constructor<?> ctor = cls.getDeclaredConstructor();
            ctor.setAccessible(true);
            Object inst = ctor.newInstance();
            try {
                for (Method b : befores) {
                    b.setAccessible(true);
                    b.invoke(inst);
                }
                m.setAccessible(true);
                m.invoke(inst, args);
            } catch (InvocationTargetException ite) {
                failure = ite.getCause() != null ? ite.getCause() : ite;
            } catch (Throwable t) {
                failure = t;
            } finally {
                for (Method a : afters) {
                    try {
                        a.setAccessible(true);
                        a.invoke(inst);
                    } catch (InvocationTargetException ite) {
                        if (failure == null) failure = ite.getCause() != null ? ite.getCause() : ite;
                    } catch (Throwable t) {
                        if (failure == null) failure = t;
                    }
                }
            }
        } catch (InvocationTargetException ite) {
            failure = ite.getCause() != null ? ite.getCause() : ite;
        } catch (Throwable t) {
            failure = t;
        }
        if (failure == null) {
            emit(out, id, "passed", null);
        } else {
            emit(out, id, "failed", failure.getClass().getName() + (failure.getMessage() == null ? "" : ": " + failure.getMessage()));
        }
    }

    public static void main(String[] args) throws Exception {
        Path outPath = Path.of(args[0]);
        try (BufferedWriter out = Files.newBufferedWriter(outPath, StandardCharsets.UTF_8)) {
            for (int c = 1; c < args.length; c++) {
                Class<?> cls = Class.forName(args[c]);
                Disabled clsDisabled = cls.getAnnotation(Disabled.class);
                String clsReason = clsDisabled != null ? clsDisabled.value() : null;
                List<Method> befores = new ArrayList<>();
                List<Method> afters = new ArrayList<>();
                List<Method> methods = new ArrayList<>(Arrays.asList(cls.getDeclaredMethods()));
                methods.sort(Comparator.comparing(Method::getName));
                for (Method m : methods) {
                    if (m.isAnnotationPresent(BeforeEach.class)) befores.add(m);
                    if (m.isAnnotationPresent(AfterEach.class)) afters.add(m);
                }
                for (Method m : methods) {
                    Disabled md = m.getAnnotation(Disabled.class);
                    String reason = md != null ? md.value() : clsReason;
                    String baseId = args[c] + "." + m.getName();
                    if (m.isAnnotationPresent(Test.class)) {
                        runOne(out, baseId, cls, m, befores, afters, new Object[0], reason);
                    } else if (m.isAnnotationPresent(ParameterizedTest.class)) {
                        ValueSource vs = m.getAnnotation(ValueSource.class);
                        if (vs == null) {
                            emit(out, baseId, "failed", "missing @ValueSource");
                            continue;
                        }
                        Object[] vals = extractValues(vs);
                        Class<?> pt = m.getParameterTypes()[0];
                        for (int idx = 0; idx < vals.length; idx++) {
                            Object coerced = coerceArg(vals[idx], pt);
                            runOne(out, baseId + "[" + idx + "]", cls, m, befores, afters, new Object[]{coerced}, reason);
                        }
                    }
                }
            }
        }
    }
}
"""
_PY_ASSERTIONS_RUNTIME = """\
import math as _umig_math

_UMIG_STD_EXCS = {
    "java.lang.Throwable": JThrowable,
    "java.lang.Exception": JException,
    "java.lang.RuntimeException": JRuntimeException,
    "java.lang.IllegalArgumentException": JIllegalArgumentException,
    "java.lang.IllegalStateException": JIllegalStateException,
    "java.lang.NumberFormatException": JNumberFormatException,
    "java.lang.NullPointerException": JNullPointerException,
    "java.lang.ArithmeticException": JArithmeticException,
    "java.lang.IndexOutOfBoundsException": JIndexOutOfBoundsException,
    "java.lang.ArrayIndexOutOfBoundsException": JArrayIndexOutOfBoundsException,
    "java.lang.StringIndexOutOfBoundsException": JStringIndexOutOfBoundsException,
    "java.lang.UnsupportedOperationException": JUnsupportedOperationException,
    "java.util.NoSuchElementException": JNoSuchElementException,
    "java.lang.ClassCastException": JClassCastException,
    "java.lang.AssertionError": JAssertionError,
    "java.lang.OutOfMemoryError": JOutOfMemoryError,
    "java.io.IOException": JIOException,
}


def _umig_prefix(msg, detail):
    return detail if msg is None or msg == "" else f"{msg} ==> {detail}"


def _umig_float_eq(a, b):
    fa, fb = float(a), float(b)
    if _umig_math.isnan(fa) and _umig_math.isnan(fb):
        return True
    if fa == 0.0 and fb == 0.0:
        return _umig_math.copysign(1.0, fa) == _umig_math.copysign(1.0, fb)
    return fa == fb


def _umig_val_eq(a, b, is_float=False):
    if is_float:
        return _umig_float_eq(a, b)
    if a is None or b is None:
        return a is b
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    return bool(_jeq(a, b))


def _umig_resolve_exc(expected):
    cls = getattr(expected, "_cls", None)
    if cls is not None:
        return cls
    name = expected.getName() if hasattr(expected, "getName") else str(expected)
    mapped = _UMIG_STD_EXCS.get(name)
    if mapped is not None:
        return mapped
    raise AssertionError(f"cannot resolve expected exception type: {name}")


class org_junit_jupiter_api_function_Executable(JObject):
    pass


class _UmigAssertions:
    def _assert_equals(self, sig, *args):
        is_float = sig.startswith(("D_D_", "F_F_"))
        has_delta = sig.startswith(("D_D_D_", "F_F_F_"))
        if has_delta:
            exp, act, delta = args[0], args[1], args[2]
            msg = args[3] if len(args) > 3 else None
            if _umig_math.isnan(delta) or delta < 0.0:
                raise AssertionError(_umig_prefix(msg, f"positive delta expected but was: <{delta}>"))
            if _umig_float_eq(exp, act):
                return
            if not (abs(exp - act) <= delta):
                raise AssertionError(_umig_prefix(msg, f"expected: <{exp}> but was: <{act}>"))
            return
        exp, act = args[0], args[1]
        msg = args[2] if len(args) > 2 else None
        if not _umig_val_eq(exp, act, is_float=is_float):
            raise AssertionError(_umig_prefix(msg, f"expected: <{exp}> but was: <{act}>"))

    def _assert_not_equals(self, sig, *args):
        is_float = sig.startswith(("D_D_", "F_F_"))
        unexp, act = args[0], args[1]
        msg = args[2] if len(args) > 2 else None
        if _umig_val_eq(unexp, act, is_float=is_float):
            raise AssertionError(_umig_prefix(msg, f"expected: not equal but was: <{act}>"))

    def _assert_true(self, sig, *args):
        cond = args[0]
        msg = args[1] if len(args) > 1 else None
        if not cond:
            raise AssertionError(_umig_prefix(msg, "expected: <true> but was: <false>"))

    def _assert_false(self, sig, *args):
        cond = args[0]
        msg = args[1] if len(args) > 1 else None
        if cond:
            raise AssertionError(_umig_prefix(msg, "expected: <false> but was: <true>"))

    def _assert_null(self, sig, *args):
        act = args[0]
        msg = args[1] if len(args) > 1 else None
        if act is not None:
            raise AssertionError(_umig_prefix(msg, f"expected: <null> but was: <{act}>"))

    def _assert_not_null(self, sig, *args):
        act = args[0]
        msg = args[1] if len(args) > 1 else None
        if act is None:
            raise AssertionError(_umig_prefix(msg, "expected: not <null>"))

    def _assert_array_equals(self, sig, *args):
        is_float = sig.startswith(("AD_AD_", "AF_AF_"))
        has_delta = sig.startswith(("AD_AD_D_", "AF_AF_F_"))
        exp, act = args[0], args[1]
        delta = args[2] if has_delta else None
        msg = (args[3] if len(args) > 3 else None) if has_delta else (args[2] if len(args) > 2 else None)
        if exp is None and act is None:
            return
        if exp is None or act is None:
            raise AssertionError(_umig_prefix(msg, f"arrays differ: <{exp}> != <{act}>"))
        if len(exp) != len(act):
            raise AssertionError(_umig_prefix(msg, f"array lengths differ: expected <{len(exp)}> but was <{len(act)}>"))
        for i in range(len(exp)):
            a, b = exp[i], act[i]
            if has_delta:
                if _umig_math.isnan(delta) or delta < 0.0:
                    raise AssertionError(_umig_prefix(msg, f"positive delta expected but was: <{delta}>"))
                if not (_umig_float_eq(a, b) or abs(a - b) <= delta):
                    raise AssertionError(_umig_prefix(msg, f"array contents differ at index [{i}]: expected <{a}> but was <{b}>"))
            elif not _umig_val_eq(a, b, is_float=is_float):
                raise AssertionError(_umig_prefix(msg, f"array contents differ at index [{i}]: expected <{a}> but was <{b}>"))

    def _assert_throws(self, sig, *args):
        expected, executable = args[0], args[1]
        msg = args[2] if len(args) > 2 else None
        if executable is None:
            raise AssertionError(_umig_prefix(msg, "executable must not be null"))
        exc_cls = _umig_resolve_exc(expected)
        try:
            _invoke(executable, "execute")
        except JThrowable as actual:
            if isinstance(actual, exc_cls):
                return actual
            raise AssertionError(_umig_prefix(msg, f"Unexpected exception type thrown: expected <{expected.getName()}> but was <{type(actual).__name__}>: {actual}"))
        raise AssertionError(_umig_prefix(msg, f"Expected {expected.getName()} to be thrown, but nothing was thrown."))

    def __getattr__(self, name):
        base, _, sig = name.partition("__")
        dispatch = {
            "assertEquals": self._assert_equals,
            "assertNotEquals": self._assert_not_equals,
            "assertTrue": self._assert_true,
            "assertFalse": self._assert_false,
            "assertNull": self._assert_null,
            "assertNotNull": self._assert_not_null,
            "assertArrayEquals": self._assert_array_equals,
            "assertThrows": self._assert_throws,
        }
        handler = dispatch.get(base)
        if handler is None:
            raise AttributeError(f"unsupported JUnit assertion: {name}")
        return lambda *args: handler(sig, *args)


org_junit_jupiter_api_Assertions = _UmigAssertions()
"""
_PYTEST_HOOK_PY = """\
import json
import os

_RESULTS = []

def pytest_runtest_logreport(report):
    if report.when == "call":
        err = None
        if report.failed:
            err = str(report.longrepr)[-500:]
        _RESULTS.append({"nodeid": report.nodeid, "status": report.outcome, "error": err})
    elif report.when == "setup" and report.skipped:
        _RESULTS.append({"nodeid": report.nodeid, "status": "skipped", "error": None})
    elif report.when == "setup" and report.failed:
        _RESULTS.append({"nodeid": report.nodeid, "status": "failed", "error": str(report.longrepr)[-500:]})
    elif report.when == "teardown" and report.failed:
        _RESULTS.append({"nodeid": report.nodeid, "status": "failed", "error": str(report.longrepr)[-500:]})

def pytest_sessionfinish(session, exitstatus):
    out_path = os.environ.get("UMIG_PYTEST_RESULTS")
    if out_path:
        with open(out_path, "w", encoding="utf-8") as fh:
            json.dump(_RESULTS, fh, sort_keys=True)
"""

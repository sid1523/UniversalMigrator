// Java semantics the C# language does not give directly. Depends on nothing but the BCL.
using System;
using System.Collections.Generic;
using System.Runtime.CompilerServices;
using System.Threading;

[AttributeUsage(AttributeTargets.All)] public sealed class JavaNameAttribute : Attribute { public readonly string Name; public JavaNameAttribute(string n) { Name = n; } }

/// <summary>The Java fields of a class in source order: name, modifiers, C# name. Hidden when Java would also list fields that its compiler invents.</summary>
[AttributeUsage(AttributeTargets.Class | AttributeTargets.Interface)] public sealed class JavaInterfacesAttribute : Attribute { public readonly Type[] All; public JavaInterfacesAttribute(params Type[] all) { All = all; } }
[AttributeUsage(AttributeTargets.Class | AttributeTargets.Interface)] public sealed class JavaModifiersAttribute : Attribute { public readonly int Value; public JavaModifiersAttribute(int v) { Value = v; } }
[AttributeUsage(AttributeTargets.Class | AttributeTargets.Interface)] public sealed class JavaFieldsAttribute : Attribute { public readonly bool Hidden; public readonly string[] Fields; public JavaFieldsAttribute(bool hidden, params string[] fields) { Hidden = hidden; Fields = fields; } }
/// <summary>Generic types as a class file has them: the class's own, or nothing, then those of its fields and methods after their names.</summary>
[AttributeUsage(AttributeTargets.Class | AttributeTargets.Interface)] public sealed class JavaSignaturesAttribute : Attribute { public readonly string[] All; public JavaSignaturesAttribute(params string[] all) { All = all; } }
/// <summary>The Java methods of a class, bridges included. Hidden when javac adds methods of its own for lambdas.</summary>
[AttributeUsage(AttributeTargets.Class | AttributeTargets.Interface)] public sealed class JavaMethodsAttribute : Attribute { public readonly bool Hidden; public readonly string[] All; public JavaMethodsAttribute(bool hidden, params string[] all) { Hidden = hidden; All = all; } }
/// <summary>The Java constructors of a class: "p" if public, "r" if translated, then the parameter types. Hidden when Java would add parameters of its own.</summary>
[AttributeUsage(AttributeTargets.Class)] public sealed class JavaConstructorsAttribute : Attribute { public readonly bool Hidden; public readonly string[] All; public JavaConstructorsAttribute(bool hidden, params string[] all) { Hidden = hidden; All = all; } }
/// <summary>Marks "class C implements Comparable&lt;C&gt;", which hash tables use to order colliding keys.</summary>
[AttributeUsage(AttributeTargets.Class)] public sealed class JavaSelfComparableAttribute : Attribute { }

/// <summary>Root of translated classes: Java's identity toString and clone.</summary>
public class JavaObject {
    public override string ToString() => JRT.identityString(this);
    public virtual object clone() => MemberwiseClone();
}

/// <summary>Raised when execution enters a runtime member that was not translated. Never silent.</summary>
public sealed class UntranslatedException : Exception { public UntranslatedException(string m) : base("umig: not translated: " + m) { JRT.FirstTrap = JRT.FirstTrap ?? m; } }

public static class JRT {
    /// <summary>The language of Locale.getDefault(), which decides how text changes case.</summary>
    public static volatile string CaseLanguage = "en";
    public struct Tag { }
    /// <summary>The first untranslated member this process reached, even if the exception was swallowed later.</summary>
    public static volatile string FirstTrap;
    public static Exception Trap(string what) => new UntranslatedException(what);
    /// <summary>Follows a write to a volatile field, which no later read may pass in Java.</summary>
    public static T Fenced<T>(T written) { Thread.MemoryBarrier(); return written; }
    public static long Volatile(ref long field) => Interlocked.Read(ref field); public static double Volatile(ref double field) => System.Threading.Volatile.Read(ref field);
    public static T TrapValue<T>(string what) => throw new UntranslatedException(what);
    public static Exception unmatched() => new InvalidOperationException("switch expression did not match");
    public static void nop() { }
    /// <summary>Java evaluates and discards the instance through which a static member is reached.</summary>
    public static T Then<T>(object discarded, T value) => value;
    public static void Then(object discarded, Action run) => run();

    // integer division: MIN / -1 wraps in Java but faults in the CLR
    public static int div(int a, int b) => b == -1 ? unchecked(-a) : a / b;
    public static long div(long a, long b) => b == -1 ? unchecked(-a) : a / b;
    // the .NET Framework JIT folds an inlined "x % 0" to x, so zero is tested explicitly
    public static int rem(int a, int b) => b == -1 ? 0 : b == 0 ? throw new DivideByZeroException() : a % b;
    public static long rem(long a, long b) => b == -1 ? 0 : a % b;
    // floating to integral conversions saturate and map NaN to zero
    public static int d2i(double d) => d != d ? 0 : d >= 2147483647.0 ? int.MaxValue : d <= -2147483648.0 ? int.MinValue : (int)d;
    public static long d2l(double d) => d != d ? 0 : d >= 9223372036854775807.0 ? long.MaxValue : d <= -9223372036854775808.0 ? long.MinValue : (long)d;

    public static T Update<T>(ref T slot, Func<T, T> f) { T v = slot; return slot = f(v); }
    public static T PostUpdate<T>(ref T slot, Func<T, T> f) { T v = slot; slot = f(v); return v; }
    public static T Do<T>(Func<T> f) => f();
    public static R Let<T, R>(T v, Func<T, R> f) where T : class => f(nonNull(v));
    public static T nonNull<T>(T v) where T : class { if (v == null) throw new NullReferenceException(); return v; }
    public static T nonNullArg<T>(T v) where T : class => nonNull(v);

    public static string str(string s) => s ?? "null";
    public static string str(bool b) => b ? "true" : "false";
    public static string str(char c) => c.ToString();
    public static string str(int i) => i.ToString(System.Globalization.CultureInfo.InvariantCulture);
    public static string str(long i) => i.ToString(System.Globalization.CultureInfo.InvariantCulture);
    public static string str(object o) => o == null ? "null" : toString(o) ?? "null";

    public static string toString(object o) => o is string s ? s : o is Array ? identityString(o) : !(o is JavaObject) && !(o is Exception) && o.GetType() == typeof(object) ? identityString(o) : o.ToString();
    public static int hashCode(object o) => o is string s ? stringHash(s) : o is Array ? identityHash(o) : o.GetHashCode();
    public static int hashOrZero(object o) => o == null ? 0 : hashCode(o);
    public static bool equals(object a, object b) => nonNull(a).Equals(b);
    public static bool nullEquals(object a, object b) => a == null ? b == null : a.Equals(b);
    public static int stringHash(string s) { int h = 0; foreach (char c in s) h = unchecked(31 * h + c); return h; }
    public static int identityHash(object o) => o == null ? 0 : RuntimeHelpers.GetHashCode(o);
    /// <summary>A real Java byte[]: reinterpreting a CLR byte[] would keep its foreign runtime type.</summary>
    public static sbyte[] bytes(byte[] b) { var r = new sbyte[b.Length]; Buffer.BlockCopy(b, 0, r, 0, b.Length); return r; }
    public static string identityString(object o) => javaName(o.GetType()) + "@" + identityHash(o).ToString("x");

    // casts to interfaces that System.String or arrays implement in Java but not in C#
    public static object cast<T>(object o, bool stringOk) where T : class => o == null || o is T || stringOk && o is string || o is Array && arrayIs(typeof(T)) ? o : throw new InvalidCastException(javaName(o.GetType()) + " cannot be cast to " + javaName(typeof(T)));
    public static bool isA<T>(object o, bool stringOk) where T : class => o is T || stringOk && o is string || o is Array && arrayIs(typeof(T));
    static bool arrayIs(Type t) => t.FullName == "java.lang.Cloneable" || t.FullName == "java.io.Serializable";

    public static int negative() => throw new OverflowException();
    public static Array newArray(Type array, params int[] dims) => newArray(array, dims, 0);
    static Array newArray(Type array, int[] dims, int at) {
        Type e = array.GetElementType(); foreach (int d in dims) if (d < 0) throw new OverflowException();
        Array a = Array.CreateInstance(e, dims[at]);
        if (at + 1 < dims.Length) for (int i = 0; i < dims[at]; i++) a.SetValue(newArray(e, dims, at + 1), i);
        return a;
    }

    /// <summary>What to do with an exception that ends the main thread, once the program has said so.</summary>
    public static Action<Exception> Uncaught;
    public static void notify(object o) => Monitor.Pulse(o);
    public static void notifyAll(object o) => Monitor.PulseAll(o);
    /// <summary>Runs a wait that Thread.interrupt may end; java.lang.Thread sets it as soon as the program has threads.</summary>
    public static volatile Action<Action> Block = wait => wait();
    public static void wait_(object o) => wait_(o, 0L);
    public static void wait_(object o, long ms, int nanos) { if (ms < 0 || nanos < 0 || nanos > 999999) throw Trap("Object.wait with a time out of range"); wait_(o, nanos > 0 && ms < long.MaxValue ? ms + 1 : ms); }
    public static void wait_(object o, long ms) {
        if (ms < 0) throw Trap("Object.wait with a time out of range");
        if (!Monitor.IsEntered(nonNull(o))) throw new SynchronizationLockException();
        Block(() => { if (ms == 0) Monitor.Wait(o); else Monitor.Wait(o, TimeSpan.FromMilliseconds(Math.Min(ms, int.MaxValue))); });
    }

    static readonly Dictionary<Type, string> names = new Dictionary<Type, string> {
        [typeof(object)] = "java.lang.Object", [typeof(string)] = "java.lang.String", [typeof(int)] = "int", [typeof(long)] = "long", [typeof(short)] = "short", [typeof(sbyte)] = "byte",
        [typeof(char)] = "char", [typeof(bool)] = "boolean", [typeof(float)] = "float", [typeof(double)] = "double", [typeof(void)] = "void" };
    static string descriptor(Type t) => t == typeof(int) ? "I" : t == typeof(long) ? "J" : t == typeof(short) ? "S" : t == typeof(sbyte) ? "B" : t == typeof(char) ? "C" : t == typeof(bool) ? "Z" : t == typeof(float) ? "F" : t == typeof(double) ? "D"
        : t.IsArray ? "[" + descriptor(t.GetElementType()) : "L" + javaName(t) + ";";
    public static string javaName(Type t) {
        lock (names) {
            if (names.TryGetValue(t, out string n)) return n;
            if (t.IsArray) n = descriptor(t);
            else { var a = (JavaNameAttribute)Attribute.GetCustomAttribute(t, typeof(JavaNameAttribute), false); n = a != null ? a.Name : t.FullName.Replace('+', '$'); }
            return names[t] = n;
        }
    }
}

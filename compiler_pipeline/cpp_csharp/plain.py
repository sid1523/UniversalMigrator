"""The C# of the C++ route without ``ref`` accessors, for the step from C# to Java.

Java has no references to elements. Here an indexer gets and sets, and the few other forms of the runtime that Java lacks are
written out. Each rewrite keeps the meaning. A program that really needs a reference (a change to a field of a structure held in
a vector, a ``ref`` lambda) does not compile afterwards, so it is refused and never changed silently.
"""
from __future__ import annotations

import os
import re

_ARG = r"((?:[^(),]|\([^()]*\))*)"
_PLACE = r"[A-Za-z_][\w.]*(?:\[[\w.\s+*%()-]*\])+"

_WHOLE = (
    ("Array.Empty<T>()", "new T[0]"),
    # The standard streams as text. What is not UTF-8 stops the program: it would come out as other bytes.
    ("        readonly System.IO.Stream sink, source;\n", "        readonly int sink; bool source;\n"),
    ("public Stream(System.IO.Stream sink, System.IO.Stream source) {", "public Stream(int sink, bool source) {"),
    ("if (sink == null) return this;", "if (sink == 0) return this;"),
    ("if (sink != null &&", "if (sink != 0 &&"),
    ("            var bytes = new byte[text.Length];\n            string s = text.ToString();\n            for (int i = 0; i < bytes.Length; i++) bytes[i] = (byte)s[i];\n"
     "            text.Clear();\n            sink.Write(bytes, 0, bytes.Length);\n            sink.Flush();\n",
     "            string s = Cpp.Wide(text.ToString());\n            text.Clear();\n            if (sink == 1) Console.Write(s); else Console.Error.Write(s);\n"),
    ("new Stream(Console.OpenStandardOutput(), null)", "new Stream(1, false)"),
    ("new Stream(Console.OpenStandardError(), null)", "new Stream(2, false)"),
    ("new Stream(null, Console.OpenStandardInput())", "new Stream(0, true)"),
    ("            if (source == null) return -1;\n", "            if (!source) return -1;\n"),
    ("            var buffer = new byte[1 << 16];\n            int n = source.Read(buffer, 0, buffer.Length);\n            if (n <= 0) return -1;\n",
     "            source = false;\n            string all = Cpp.Narrow(Console.In.ReadToEnd());\n            if (all.Length == 0) return -1;\n"),
    ("for (int i = 0; i < n; i++) if (buffer[i] != '\\r' || Environment.NewLine == \"\\n\") text.Append((char)buffer[i]);",
     "for (int i = 0; i < all.Length; i++) if (all[i] != '\\r' || Environment.NewLine == \"\\n\") text.Append(all[i]);"),
    ("ref T Slot(ulong i) {", "int Slot(ulong i) {"),
    ('" is outside a container of " + n); return ref a[head + (int)i]; }', '" is outside a container of " + n); return head + (int)i; }'),
    ("public ref T At(ulong i, string kind)", "public T At(ulong i, string kind)"),
    ("return ref a[head + (int)i];", "return a[head + (int)i];"),
    ("public ref T Emplace(T x) { Add(x); return ref Back; }", "public T Emplace(T x) { Add(x); return x; }"),
    ("public ref T this[long k] => ref (this + k).V;", "public T this[long k] { get => (this + k).V; set { var at_ = this + k; at_.V = value; } }"),
    ("public ref V Get(K k, Func<V> make)", "public Pair<K, V> Get(K k, Func<V> make)"),
    ("return ref at.n.V.Second;\n", "return at.n.V;\n"),
    ("public ref V At(K k, string message)", "public V At(K k, string message)"),
    ("return ref at.n.V.Second; }", "return at.n.V.Second; }"),
    ("public delegate void RefAction<T>(ref T x);", "public delegate void RefAction<T>(T x);"),
    ("f(ref a[i]);", "f(a[i]);"),
    ("checked((int)n)", "Cpp.Small(n)"),
    ("size = checked(size * (ulong)radix + (ulong)Digit(s[i]));", "size = Cpp.Longer(size, (ulong)radix, (ulong)Digit(s[i]));"),
    ("so.Any(char.IsDigit)", "so.Any(q => char.IsDigit(q))"),
    ("double.TryParse(s, System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture, out v)", "double.TryParse(s, out v)"),
    ("Environment.OSVersion.Platform == PlatformID.Win32NT ? 3 : 134", "3" if os.name == "nt" else "134"),
    ("for (; a != b; a++) v.Add(each(a.V));", "for (; a != b; a = a.Next()) v.Add(each(a.V));"),
    ("for (; n > 0; n--) at++; for (; n < 0; n++) at--; return at;", "for (; n > 0; n--) at = at.Next(); for (; n < 0; n++) at = at.Before(); return at;"),
    ("public static TreeIt<T, K> operator ++(TreeIt<T, K> a) =>",
     "public TreeIt<T, K> Next() { var a = this; return ++a; }\n        public TreeIt<T, K> Before() { var a = this; return --a; }\n        public static TreeIt<T, K> operator ++(TreeIt<T, K> a) =>"),
    ("if (arg is ulong u) bits = u; else if (arg is int w && c != 'd' && c != 'i') bits = (uint)w; else { long n = Convert.ToInt64(arg); negative = n < 0; bits = (ulong)n; }",
     "if (arg is int w && c != 'd' && c != 'i') bits = (uint)w; else { long n = Convert.ToInt64(arg); negative = n < 0 && (c == 'd' || c == 'i'); bits = (ulong)n; }"),
    ("Convert.ToInt64(arg)", "Cpp.Integer(arg)"),
    ("Convert.ToDouble(arg)", "Cpp.Real(arg)"),
    ("Convert.ToInt32(args[k++])", "(int)Cpp.Integer(args[k++])"),
    ("new char[v.Size]", "new char[Cpp.Small(v.Size)]"),
    ("text[read]", "text.ToString(read, 1)[0]"),
    ("out var x)) n = (int)x;", "out var x)) n = int.Parse(x.ToString());"),
    ("out var x)) n = (uint)x;", "out var x)) n = uint.Parse(x.ToString());"),
    ("out var x)) n = (long)x;", "out var x)) n = long.Parse(x.ToString());"),
    ("out var x)) n = (ulong)x;", "out var x)) n = ulong.Parse(x.ToString());"),
    ("o is It<T> b && this == b", 'throw new Trap("a pointer compared as an object")'),
    ("o is TreeIt<T, K> b && this == b", 'throw new Trap("an iterator compared as an object")'),
    ("        public Walk GetEnumerator() => new Walk(this);", "        public Walk GetEnumerator() => new Walk(this);\n        public IEnumerable<T> Items() { foreach_ }"),
    ("        public static bool IsDigit(int c) =>",
     "        public static long Integer(object o) { if (o is long a) return a; if (o is int b) return b; if (o is sbyte c) return c; if (o is bool d) return d ? 1 : 0; throw new Trap(\"printf with an argument of another type\"); }\n"
     "        public static double Real(object o) { if (o is double a) return a; if (o is float b) return b; throw new Trap(\"printf with an argument of another type\"); }\n"
     "        public static IEnumerable<T> Items<T>(Vec<T> v) => v.Items();\n"
     "        public static IEnumerable<T> Items<T, K>(Tree<T, K> v) => v.Items();\n"
     "        public static string Items(string v) => v;\n"
     "        public static List<T> Items<T>(List<T> v) => v;\n"
     "        public static T[] Items<T>(T[] v) => v;\n"
     "        public static bool IsDigit(int c) =>"),
    ("        public static bool IsDigit(int c) =>",
     "        public static string Wide(string s) { bool plain = true; foreach (char c in s) if (c > 127) plain = false; if (plain) return s; var b = new byte[s.Length]; for (int i = 0; i < b.Length; i++) b[i] = (byte)s[i]; string t = System.Text.Encoding.UTF8.GetString(b); if (Narrow(t) != s) throw new Trap(\"output that is not UTF-8\"); return t; }\n"
     "        public static string Narrow(string t) { bool plain = true; foreach (char c in t) if (c > 127) plain = false; if (plain) return t; var b = System.Text.Encoding.UTF8.GetBytes(t); var r = new StringBuilder(); for (int i = 0; i < b.Length; i++) r.Append((char)b[i]); return r.ToString(); }\n"
     "        public static int Small(ulong n) { if (n > 2147483647UL) throw new OverflowException(); return (int)n; }\n"
     "        public static ulong Longer(ulong size, ulong radix, ulong digit) { if (size > (18446744073709551615UL - digit) / radix) throw new OverflowException(); return size * radix + digit; }\n"
     "        public static bool IsDigit(int c) =>"),
)


def _second_of_get(text: str) -> str:
    """``m.Get(k, () => v)`` is a place in the map: the second half of its pair, which is an object."""
    out, at = [], 0
    for found in re.finditer(r"\.Get\(", text):
        if found.start() < at:
            continue
        depth, end = 1, found.end()
        while depth and end < len(text):
            depth += {"(": 1, ")": -1}.get(text[end], 0)
            end += 1
        inner = text[found.end():end - 1]
        if ", () =>" in inner:
            out += [text[at:found.end()], _second_of_get(inner), ").Second"]
            at = end
    return "".join(out) + text[at:]


def plain(text: str) -> str:
    """``text`` without what Java cannot take."""
    text = text.replace("\r\n", "\n")
    for old, new in _WHOLE:
        text = text.replace(old, new)
    text = re.sub(r"public ref (\w+) (this\[[^\]]*\]|\w+) => ref (Slot\([^;]*\));", r"public \1 \2 { get => a[\3]; set => a[\3] = value; }", text)
    text = re.sub(r"public ref (\w+) (this\[[^\]]*\]|\w+) => ref (now\.V|n\.V|v\.a\[[^;]*\]);", r"public \1 \2 { get => \3; set => \3 = value; }", text)
    text = re.sub(r"public ref (\w+) (V|Value) \{ get \{ (if \([^;]*;) return ref (value|v\[i\]|n\.V); \} \}",
                  lambda m: "public {0} {1} {{ get {{ {2} return {3}; }} set {{ {2} {3} = value; }} }}".format(
                      m[1], m[2], m[3], "this.value" if m[4] == "value" else m[4]), text)
    text = re.sub(rf"\b(?:\w+\.)*Swap\(ref {_ARG}, ref {_ARG}\);", r"{ var swapped_ = \1; \1 = \2; \2 = swapped_; }", text)
    text = re.sub(r"var self = typeof\(object\)\.GetMethod\(\"MemberwiseClone\".*\n\s*return \(D\)Delegate[^\n]*", 'throw new Trap("a copy of a callable with captured values");', text)
    # the first class with an enumerator is Vec, the second is Tree
    text = text.replace("foreach_", "for (int i = 0; i < n; i++) yield return a[head + i];", 1)
    text = text.replace("foreach_", "for (var at = Begin; at != End; at = at.Next()) yield return at.V;", 1)
    text = re.sub(r"foreach \((?:ref )?([\w<>\[\], .]+? \w+) in ((?:[^()]|\((?:[^()]|\([^()]*\))*\))+)\)", r"foreach (\1 in Cpp.Items(\2))", text)
    text = _second_of_get(text)
    # Java's own library has a Map and a Set too
    text = re.sub(r"(?<![\w.\"])(Map|Set)(?=<|\()(?!\([^)]*\) =>)", r"Cpp\1", text)
    # a big stack for the program: Java's main thread stops with an error of its own when it is too deep
    text = text.replace("var thread = new System.Threading.Thread(() =>", "Action body = () =>").replace("}, 256 << 20);\n            thread.Start();\n            thread.Join();", "};\n            body();")
    # what a copy is checked against matters only for a class that others extend
    text = re.sub(r"Cpp\.Same\(this, typeof\((\w+)\)\)", lambda m: m[0] if re.search(rf"\b(?:class|struct) \w+[^{{\n]*[:,] *{m[1]}\b", text) else "this", text)
    if "Cpp.Same(this" not in text:
        text = re.sub(r"(?m)^ *public static T Same<T>\(T x, Type type\) =>[^\n]*\n", "", text)
    text = re.sub(rf"(?m)(^\s*|\{{ )({_PLACE}) (<<|>>|[-+*/%&|^])= ([^;=]*);", r"\1\2 = \2 \3 (\4);", text)
    return re.sub(rf"(?m)(^\s*|\{{ )({_PLACE})(\+|-)\3;", r"\1\2 = \2 \3 1;", text)


def own_type_parameters(java: str) -> str:
    """Java's static methods do not see the type parameters of their class; those that name one get their own."""
    head = re.search(r"(?m)^(?:public |final |abstract )*class \w+<([^>{]*)>", java)
    if not head:
        return java
    names = [part.split()[0] for part in head[1].split(",")]

    def declare(m: re.Match[str]) -> str:
        used = any(re.search(rf"\b{n}\b", m[2]) for n in names)
        return f"{m[1]}<{head[1]}> {m[2]}" if used else m[0]

    return re.sub(r"(?m)^(\s*(?:(?:public|private|protected|final) )*static (?:final )?)(?!<|class |interface |record )([^=;{}]*\([^{;=]*\)[^{;=]*\{)", declare, java)


__all__ = ["own_type_parameters", "plain"]

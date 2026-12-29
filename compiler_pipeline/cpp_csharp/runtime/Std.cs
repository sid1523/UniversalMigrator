namespace Std
{
    // What C++ guarantees and .NET does differently: values that copy, iterators that stay valid, stream formatting.
    public delegate bool Less<T>(T a, T b);
    public delegate void RefAction<T>(ref T x);

    /// <summary>Undefined behaviour in C++, noticed here: the program stops with exit code 70.</summary>
    public sealed class Trap : Exception { public Trap(string message) : base(message) { } }

    /// <summary>A C++ exception in flight. Any value can be thrown.</summary>
    public sealed class Thrown : Exception
    {
        public readonly object Value;
        public Thrown(object value) { Value = value; }
        public override string Message => Value is exception e ? e.what() : "exception of type " + Value.GetType().Name;
    }

    /// <summary>A thrown string literal, which only <c>catch (const char*)</c> takes.</summary>
    public sealed class Literal { public readonly string Text; public Literal(string text) { Text = text; } }

    public interface IValue<T> { T Shallow(); void Assign(T other); }

    public class exception
    {
        public virtual string what() => "std::exception";
        public exception Clone() => (exception)MemberwiseClone();
    }
    public class error_text : exception
    {
        protected string text;
        public error_text(string text) { this.text = text; }
        public override string what() => text;
    }
    public class runtime_error : error_text { public runtime_error(string text) : base(text) { } }
    public class logic_error : error_text { public logic_error(string text) : base(text) { } }
    public class invalid_argument : logic_error { public invalid_argument(string text) : base(text) { } }
    public class out_of_range : logic_error { public out_of_range(string text) : base(text) { } }
    public class domain_error : logic_error { public domain_error(string text) : base(text) { } }
    public class length_error : logic_error { public length_error(string text) : base(text) { } }
    public class range_error : runtime_error { public range_error(string text) : base(text) { } }
    public class overflow_error : runtime_error { public overflow_error(string text) : base(text) { } }
    public class underflow_error : runtime_error { public underflow_error(string text) : base(text) { } }
    public class bad_optional_access : exception { public override string what() => "bad optional access"; }
    public class bad_function_call : exception { public override string what() => "bad_function_call"; }

    /// <summary>vector, deque, array, stack and queue. Elements can be referred to with <c>ref</c>.</summary>
    public sealed class Vec<T> : IValue<Vec<T>>
    {
        internal T[] a;
        internal int head, n;

        public Vec() { a = Array.Empty<T>(); }
        public Vec(ulong count) { a = new T[Room(count)]; n = a.Length; }
        static int Room(ulong count) => count <= int.MaxValue / 2 ? (int)count : throw new Thrown(new length_error("cannot create std::vector larger than max_size()"));
        public static Vec<T> Of(params T[] items) => new Vec<T> { a = items, n = items.Length };
        public static Vec<T> Fill(ulong count, T value) { var v = new Vec<T>(count); for (int i = 0; i < v.n; i++) v.a[i] = value; return v; }
        public static Vec<T> Make(ulong count, Func<T> make) { var v = new Vec<T>(count); for (int i = 0; i < v.n; i++) v.a[i] = make(); return v; }
        /// <summary>A fixed array: the values given, then the default.</summary>
        public static Vec<T> Padded(ulong count, Func<T> make, params T[] items)
        {
            var v = new Vec<T>(count);
            for (int i = 0; i < v.n; i++) v.a[i] = i < items.Length ? items[i] : make();
            return v;
        }

        public ulong Size => (ulong)n;
        public bool Empty => n == 0;
        ref T Slot(ulong i) { if (i >= (ulong)n) throw new Trap("index " + (long)i + " is outside a container of " + n); return ref a[head + (int)i]; }
        public ref T this[int i] => ref Slot((ulong)i);
        public ref T this[uint i] => ref Slot(i);
        public ref T this[long i] => ref Slot((ulong)i);
        public ref T this[ulong i] => ref Slot(i);
        public ref T At(ulong i, string kind)
        {
            if (i >= (ulong)n) throw new Thrown(new out_of_range(kind + ": __n (which is " + i + ") >= " + (kind == "array::at" ? "_Nm (which is " : "this->size() (which is ") + n + ")"));
            return ref a[head + (int)i];
        }
        public ref T Front => ref Slot(0);
        public ref T Back => ref Slot((ulong)(n - 1));

        void Grow(int extra)
        {
            if (head + n + extra <= a.Length) return;
            var bigger = new T[Math.Max(4, Math.Max(2 * n, n + extra))];
            Array.Copy(a, head, bigger, 0, n);
            a = bigger; head = 0;
        }
        public void Add(T x) { Grow(1); a[head + n++] = x; }
        public ref T Emplace(T x) { Add(x); return ref Back; }
        public void AddFront(T x) { InsertAt(0, x); }
        void InsertAt(int at, T x) { Grow(1); Array.Copy(a, head + at, a, head + at + 1, n - at); a[head + at] = x; n++; }
        public void PopBack() { if (n == 0) throw new Trap("pop from an empty container"); a[head + --n] = default; }
        public void PopFront() { if (n == 0) throw new Trap("pop from an empty container"); a[head] = default; head++; n--; if (n == 0) head = 0; }
        public void Clear() { Array.Clear(a, head, n); head = n = 0; }
        public void Resize(ulong count, Func<T> make) { int want = Room(count); while (n > want) PopBack(); while (n < want) Add(make()); }
        public It<T> Begin => new It<T>(this, 0);
        public It<T> End => new It<T>(this, n);
        int Mine(It<T> at, int limit) => at.v == this && at.i >= 0 && at.i <= limit ? at.i : throw new Trap("iterator of another container or outside this one");
        public It<T> Insert(It<T> at, T x) { InsertAt(Mine(at, n), x); return at; }
        public It<T> Insert(It<T> at, Vec<T> items)
        {
            int i = Mine(at, n), k = items.n;
            var copy = items.ToArray();
            Grow(k);
            Array.Copy(a, head + i, a, head + i + k, n - i);
            Array.Copy(copy, 0, a, head + i, k);
            n += k;
            return at;
        }
        public It<T> Erase(It<T> at) => Erase(at, at + (Mine(at, n - 1) < n ? 1 : 0));
        public It<T> Erase(It<T> from, It<T> to)
        {
            int i = Mine(from, n), j = Mine(to, n);
            if (j < i) throw new Trap("reversed range");
            Array.Copy(a, head + j, a, head + i, n - j);
            Array.Clear(a, head + n - (j - i), j - i);
            n -= j - i;
            return from;
        }
        public T[] ToArray() { var copy = new T[n]; Array.Copy(a, head, copy, 0, n); return copy; }
        public Vec<T> Clone() => Of(ToArray());
        public Vec<T> Clone(Func<T, T> each) { var copy = ToArray(); for (int i = 0; i < copy.Length; i++) copy[i] = each(copy[i]); return Of(copy); }
        public Vec<T> Shallow() => new Vec<T> { a = a, head = head, n = n };
        public void Assign(Vec<T> other) { a = other.a; head = other.head; n = other.n; }
        public Vec<T> Take() { var moved = Shallow(); a = Array.Empty<T>(); head = n = 0; return moved; }

        public Walk GetEnumerator() => new Walk(this);
        public struct Walk
        {
            readonly Vec<T> v; int i;
            public Walk(Vec<T> v) { this.v = v; i = -1; }
            public bool MoveNext() => ++i < v.n;
            public ref T Current => ref v.a[v.head + i];
        }
    }

    /// <summary>A pointer or iterator into a <see cref="Vec{T}"/>. A variable that is pointed to is a Vec of one.</summary>
    public struct It<T>
    {
        internal readonly Vec<T> v; internal readonly int i;
        public It(Vec<T> v, long i) { this.v = v; this.i = checked((int)i); }
        public static It<T> Box(T x) => new It<T>(Vec<T>.Of(x), 0);
        public ref T V { get { if (v == null) throw new Trap("null pointer"); return ref v[i]; } }
        public ref T this[long k] => ref (this + k).V;
        public bool Null => v == null;
        static int Same(It<T> a, It<T> b) => a.v == b.v ? a.i - b.i : throw new Trap("pointers into different containers");
        public static It<T> operator +(It<T> a, long k) => new It<T>(a.v ?? throw new Trap("null pointer"), a.i + k);
        public static It<T> operator -(It<T> a, long k) => a + -k;
        public static long operator -(It<T> a, It<T> b) => Same(a, b);
        public static It<T> operator ++(It<T> a) => a + 1;
        public static It<T> operator --(It<T> a) => a + -1;
        public static bool operator <(It<T> a, It<T> b) => Same(a, b) < 0;
        public static bool operator >(It<T> a, It<T> b) => Same(a, b) > 0;
        public static bool operator <=(It<T> a, It<T> b) => Same(a, b) <= 0;
        public static bool operator >=(It<T> a, It<T> b) => Same(a, b) >= 0;
        public static bool operator ==(It<T> a, It<T> b) => a.v == b.v && a.i == b.i;
        public static bool operator !=(It<T> a, It<T> b) => !(a == b);
        public override bool Equals(object o) => o is It<T> b && this == b;
        public override int GetHashCode() => i;
    }

    public sealed class Pair<A, B> : IValue<Pair<A, B>>
    {
        public A First; public B Second;
        public Pair(A first, B second) { First = first; Second = second; }
        public Pair<A, B> Shallow() => new Pair<A, B>(First, Second);
        public void Assign(Pair<A, B> o) { First = o.First; Second = o.Second; }
    }

    public sealed class Tup3<A, B, C> : IValue<Tup3<A, B, C>>
    {
        public A I0; public B I1; public C I2;
        public Tup3(A a, B b, C c) { I0 = a; I1 = b; I2 = c; }
        public Tup3<A, B, C> Shallow() => new Tup3<A, B, C>(I0, I1, I2);
        public void Assign(Tup3<A, B, C> o) { I0 = o.I0; I1 = o.I1; I2 = o.I2; }
    }
    public sealed class Tup4<A, B, C, D> : IValue<Tup4<A, B, C, D>>
    {
        public A I0; public B I1; public C I2; public D I3;
        public Tup4(A a, B b, C c, D d) { I0 = a; I1 = b; I2 = c; I3 = d; }
        public Tup4<A, B, C, D> Shallow() => new Tup4<A, B, C, D>(I0, I1, I2, I3);
        public void Assign(Tup4<A, B, C, D> o) { I0 = o.I0; I1 = o.I1; I2 = o.I2; I3 = o.I3; }
    }

    public sealed class Opt<T> : IValue<Opt<T>>
    {
        public bool Has; T value;
        public Opt() { }
        public Opt(T value) { Has = true; this.value = value; }
        public ref T V { get { if (!Has) throw new Trap("value of an empty optional"); return ref value; } }
        public ref T Value { get { if (!Has) throw new Thrown(new bad_optional_access()); return ref value; } }
        public Opt<T> Shallow() => Has ? new Opt<T>(value) : new Opt<T>();
        public void Assign(Opt<T> o) { Has = o.Has; value = o.value; }
        public void Reset() { Has = false; value = default; }
    }

    public sealed class Node<T> { public T V; internal int hint; }

    /// <summary>map and set: nodes in order. An iterator holds its node, so inserting elsewhere does not disturb it.</summary>
    public class Tree<T, K>
    {
        internal List<Node<T>> items = new List<Node<T>>();
        internal readonly Func<T, K> key; internal readonly Less<K> less; internal readonly bool many;
        protected Tree(Func<T, K> key, Less<K> less, bool many) { this.key = key; this.less = less; this.many = many; }

        public ulong Size => (ulong)items.Count;
        public bool Empty => items.Count == 0;
        int Bound(K k, bool upper)
        {
            int lo = 0, hi = items.Count;
            while (lo < hi)
            {
                int mid = (lo + hi) / 2;
                if (upper ? !less(k, key(items[mid].V)) : less(key(items[mid].V), k)) lo = mid + 1; else hi = mid;
            }
            return lo;
        }
        internal int Place(Node<T> node)
        {
            if (node.hint < items.Count && items[node.hint] == node) return node.hint;
            for (int i = Bound(key(node.V), false); i < items.Count; i++) if (items[i] == node) return node.hint = i;
            throw new Trap("iterator of an erased element");
        }
        internal TreeIt<T, K> At(int i) { if (i >= items.Count) return End; items[i].hint = i; return new TreeIt<T, K>(this, items[i]); }
        public TreeIt<T, K> Begin => At(0);
        public TreeIt<T, K> End => new TreeIt<T, K>(this, null);
        public TreeIt<T, K> LowerBound(K k) => At(Bound(k, false));
        public TreeIt<T, K> UpperBound(K k) => At(Bound(k, true));
        public TreeIt<T, K> Find(K k) { int i = Bound(k, false); return i < items.Count && !less(k, key(items[i].V)) ? At(i) : End; }
        public bool Contains(K k) => Find(k).n != null;
        public ulong Count(K k) => (ulong)(Bound(k, true) - Bound(k, false));
        public Pair<TreeIt<T, K>, bool> Insert(T x)
        {
            K k = key(x);
            int i = Bound(k, many);
            if (!many && i < items.Count && !less(k, key(items[i].V))) return new Pair<TreeIt<T, K>, bool>(At(i), false);
            items.Insert(i, new Node<T> { V = x, hint = i });
            return new Pair<TreeIt<T, K>, bool>(At(i), true);
        }
        public ulong Erase(K k) { int i = Bound(k, false), j = Bound(k, true); items.RemoveRange(i, j - i); return (ulong)(j - i); }
        public TreeIt<T, K> Erase(TreeIt<T, K> at)
        {
            if (at.t != this || at.n == null) throw new Trap("erase of an iterator that has no element here");
            int i = Place(at.n);
            items.RemoveAt(i);
            return At(i);
        }
        public void Clear() { items.Clear(); }
        protected void CopyFrom(Tree<T, K> o, Func<T, T> each) { items = new List<Node<T>>(o.items.Count); foreach (var n in o.items) items.Add(new Node<T> { V = each(n.V), hint = items.Count }); }

        public Walk GetEnumerator() => new Walk(this);
        public struct Walk
        {
            readonly Tree<T, K> t; Node<T> now; bool started;
            public Walk(Tree<T, K> t) { this.t = t; now = null; started = false; }
            public bool MoveNext()
            {
                int i = started ? t.Place(now) + 1 : 0;
                started = true;
                if (i >= t.items.Count) return false;
                now = t.items[i]; now.hint = i;
                return true;
            }
            public ref T Current => ref now.V;
        }
    }

    public struct TreeIt<T, K>
    {
        internal readonly Tree<T, K> t; internal readonly Node<T> n;
        internal TreeIt(Tree<T, K> t, Node<T> n) { this.t = t; this.n = n; }
        public ref T V { get { if (n == null) throw new Trap("end iterator has no element"); return ref n.V; } }
        public static TreeIt<T, K> operator ++(TreeIt<T, K> a) => a.n == null ? throw new Trap("iterator past the end") : a.t.At(a.t.Place(a.n) + 1);
        public static TreeIt<T, K> operator --(TreeIt<T, K> a)
        {
            int i = a.n == null ? a.t.items.Count : a.t.Place(a.n);
            return i == 0 ? throw new Trap("iterator before the start") : a.t.At(i - 1);
        }
        public static bool operator ==(TreeIt<T, K> a, TreeIt<T, K> b) => a.n == b.n && a.t == b.t;
        public static bool operator !=(TreeIt<T, K> a, TreeIt<T, K> b) => !(a == b);
        public override bool Equals(object o) => o is TreeIt<T, K> b && this == b;
        public override int GetHashCode() => 0;
    }

    public sealed class Map<K, V> : Tree<Pair<K, V>, K>, IValue<Map<K, V>>
    {
        public Map(Less<K> less, bool many = false) : base(p => p.First, less, many) { }
        public ref V Get(K k, Func<V> make)
        {
            var at = Find(k);
            if (at.n == null) at = Insert(new Pair<K, V>(k, make())).First;
            return ref at.n.V.Second;
        }
        public ref V At(K k, string message) { var at = Find(k); if (at.n == null) throw new Thrown(new out_of_range(message)); return ref at.n.V.Second; }
        public Pair<TreeIt<Pair<K, V>, K>, bool> Put(K k, V v) { var r = Insert(new Pair<K, V>(k, v)); if (!r.Second) r.First.V.Second = v; return r; }
        public Map<K, V> With(params Pair<K, V>[] all) { foreach (var p in all) Insert(p); return this; }
        public Map<K, V> Clone(Func<Pair<K, V>, Pair<K, V>> each) { var m = new Map<K, V>(less, many); m.CopyFrom(this, each); return m; }
        public Map<K, V> Shallow() => new Map<K, V>(less, many) { items = items };
        public void Assign(Map<K, V> o) { items = o.items; }
        public Map<K, V> Take() { var moved = Shallow(); items = new List<Node<Pair<K, V>>>(); return moved; }
    }

    public sealed class Set<K> : Tree<K, K>, IValue<Set<K>>
    {
        public Set(Less<K> less, bool many = false) : base(k => k, less, many) { }
        public Set<K> With(params K[] all) { foreach (var k in all) Insert(k); return this; }
        public Set<K> Clone(Func<K, K> each) { var s = new Set<K>(less, many); s.CopyFrom(this, each); return s; }
        public Set<K> Shallow() => new Set<K>(less, many) { items = items };
        public void Assign(Set<K> o) { items = o.items; }
        public Set<K> Take() { var moved = Shallow(); items = new List<Node<K>>(); return moved; }
    }

    /// <summary>priority_queue, with the steps of libstdc++ so that equal elements leave in the same order.</summary>
    public sealed class Heap<T> : IValue<Heap<T>>
    {
        Vec<T> v = new Vec<T>(); readonly Less<T> less;
        public Heap(Less<T> less) { this.less = less; }
        public ulong Size => v.Size;
        public bool Empty => v.Empty;
        public T Top => v.Front;
        public void Push(T x) { v.Add(x); Cpp.Raise(v.Begin, v.n - 1, 0, x, less); }
        public void Pop() { Cpp.PopHeap(v.Begin, v.n, less); v.PopBack(); }
        public Heap<T> Clone(Func<T, T> each) => new Heap<T>(less) { v = v.Clone(each) };
        public Heap<T> Shallow() => new Heap<T>(less) { v = v.Shallow() };
        public void Assign(Heap<T> o) { v = o.v; }
    }

    public static class Str
    {
        public static bool Less(string a, string b) => string.CompareOrdinal(a, b) < 0;
        public static int Compare(string a, string b) => Math.Sign(string.CompareOrdinal(a, b));
        public static sbyte Get(string s, ulong i) => i < (ulong)s.Length ? (sbyte)s[(int)i] : i == (ulong)s.Length ? (sbyte)0 : throw new Trap("index " + (long)i + " is outside a string of " + s.Length);
        public static sbyte At(string s, ulong i) => i < (ulong)s.Length ? (sbyte)s[(int)i] : throw new Thrown(new out_of_range("basic_string::at: __n (which is " + i + ") >= this->size() (which is " + s.Length + ")"));
        public static sbyte Set(ref string s, ulong i, sbyte c)
        {
            if (i >= (ulong)s.Length) throw new Trap("index " + (long)i + " is outside a string of " + s.Length);
            var a = s.ToCharArray();
            a[(int)i] = (char)(byte)c;
            s = new string(a);
            return c;
        }
        public static string Of(sbyte c) => ((char)(byte)c).ToString();
        public static string Repeat(ulong n, sbyte c) => new string((char)(byte)c, checked((int)n));
        public static string Take(ref string s) { var moved = s; s = ""; return moved; }
        static int Start(string s, ulong pos, string what) => pos <= (ulong)s.Length ? (int)pos : throw new Thrown(new out_of_range("basic_string::" + what + ": __pos (which is " + pos + ") > this->size() (which is " + s.Length + ")"));
        static int Length(string s, int from, ulong n) => (int)Math.Min(n, (ulong)(s.Length - from));
        public static string Sub(string s, ulong pos, ulong n = ulong.MaxValue) { int i = Start(s, pos, "substr"); return s.Substring(i, Length(s, i, n)); }
        public static void Erase(ref string s, ulong pos, ulong n = ulong.MaxValue) { int i = Start(s, pos, "erase"); s = s.Remove(i, Length(s, i, n)); }
        public static void Insert(ref string s, ulong pos, string t) { s = s.Insert(Start(s, pos, "insert"), t); }
        public static void Replace(ref string s, ulong pos, ulong n, string t) { int i = Start(s, pos, "replace"); s = s.Remove(i, Length(s, i, n)).Insert(i, t); }
        public static void PopBack(ref string s) { if (s.Length == 0) throw new Trap("pop_back of an empty string"); s = s.Remove(s.Length - 1); }
        public static void Resize(ref string s, ulong n, sbyte c) { int want = checked((int)n); s = want <= s.Length ? s.Substring(0, want) : s.PadRight(want, (char)(byte)c); }
        static ulong Found(int i) => i < 0 ? ulong.MaxValue : (ulong)i;
        public static ulong Find(string s, string t, ulong from = 0) => from > (ulong)s.Length ? ulong.MaxValue : Found(s.IndexOf(t, (int)from, StringComparison.Ordinal));
        public static ulong FindLast(string s, string t, ulong from = ulong.MaxValue)
        {
            for (int i = (int)Math.Min(from, (ulong)Math.Max(0, s.Length - t.Length)); i >= 0; i--) if (string.CompareOrdinal(s, i, t, 0, t.Length) == 0 && i + t.Length <= s.Length) return (ulong)i;
            return ulong.MaxValue;
        }
        public static ulong FindAny(string s, string set, ulong from, bool wanted) { for (ulong i = from; i < (ulong)s.Length; i++) if ((set.IndexOf(s[(int)i]) >= 0) == wanted) return i; return ulong.MaxValue; }
        public static ulong FindLastAny(string s, string set, ulong from, bool wanted) { for (int i = (int)Math.Min(from, (ulong)s.Length - 1UL + (s.Length == 0 ? 1UL : 0UL)); i >= 0 && i < s.Length; i--) if ((set.IndexOf(s[i]) >= 0) == wanted) return (ulong)i; return ulong.MaxValue; }
        public static void Swap(ref string s, ulong i, ulong j) { sbyte a = Get(s, i); Set(ref s, i, Get(s, j)); Set(ref s, j, a); }
        public static string Reversed(string s) { var a = s.ToCharArray(); Array.Reverse(a); return new string(a); }
        public static string Change(string s, Action<Vec<sbyte>> f) { var v = Bytes(s); f(v); return From(v); }
        public static bool NextPermutation(ref string s) { var v = Bytes(s); bool more = Cpp.NextPermutation(v.Begin, v.End, (a, b) => a < b); s = From(v); return more; }
        public static Vec<sbyte> Bytes(string s) { var v = new Vec<sbyte>((ulong)s.Length); for (int i = 0; i < s.Length; i++) v[i] = (sbyte)s[i]; return v; }
        public static string From(Vec<sbyte> v) { var a = new char[v.Size]; for (int i = 0; i < a.Length; i++) a[i] = (char)(byte)v[i]; return new string(a); }

        static string Number(string s, string what, int radix, out ulong size, out bool negative)
        {
            int i = 0;
            while (i < s.Length && (s[i] == ' ' || (s[i] >= '\t' && s[i] <= '\r'))) i++;
            negative = i < s.Length && s[i] == '-';
            if (i < s.Length && (s[i] == '-' || s[i] == '+')) i++;
            int start = i;
            size = 0;
            while (i < s.Length && Digit(s[i]) < radix) { size = checked(size * (ulong)radix + (ulong)Digit(s[i])); i++; }
            if (i == start) throw new Thrown(new invalid_argument(what));
            return s;
        }
        static int Digit(char c) => c >= '0' && c <= '9' ? c - '0' : c >= 'a' && c <= 'z' ? c - 'a' + 10 : c >= 'A' && c <= 'Z' ? c - 'A' + 10 : 99;
        public static long ToLong(string s, string what, long min, long max, int radix = 10)
        {
            try
            {
                Number(s, what, radix, out ulong size, out bool negative);
                ulong limit = negative ? (ulong)-(min + 1) + 1 : (ulong)max;
                if (size > limit) throw new Thrown(new out_of_range(what));
                return negative ? -(long)(size - (size == 0 ? 0UL : 1UL)) - (size == 0 ? 0 : 1) : (long)size;
            }
            catch (OverflowException) { throw new Thrown(new out_of_range(what)); }
        }
        public static ulong ToULong(string s, string what, int radix = 10)
        {
            try { Number(s, what, radix, out ulong size, out bool negative); return negative ? 0UL - size : size; }
            catch (OverflowException) { throw new Thrown(new out_of_range(what)); }
        }
        public static double ToDouble(string s, string what)
        {
            var m = System.Text.RegularExpressions.Regex.Match(s, @"^[\t-\r ]*([+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?)");
            if (!m.Success) throw new Thrown(new invalid_argument(what));
            return double.Parse(m.Groups[1].Value, System.Globalization.CultureInfo.InvariantCulture);
        }
    }

    /// <summary>Doubles in decimal, rounded from their exact value as printf does.</summary>
    public static class Decimal
    {
        /// <summary>round(v * 10^power), ties to even, as text. v = m * 2^e is m * 5^k / 10^k when e = -k.</summary>
        static string Scaled(double v, int power)
        {
            long bits = BitConverter.DoubleToInt64Bits(v);
            int e = (int)((bits >> 52) & 0x7FF);
            ulong m = (ulong)(bits & 0xFFFFFFFFFFFFFL) | (e == 0 ? 0UL : 1UL << 52);
            e = (e == 0 ? 1 : e) - 1075;
            while (e < 0 && m != 0 && (m & 1) == 0) { m >>= 1; e++; }
            var parts = new List<uint>();   // base 10^9, lowest first
            for (; m != 0; m /= 1000000000) parts.Add((uint)(m % 1000000000));
            for (int i = Math.Abs(e); i > 0;)
            {
                int step = Math.Min(i, 9);
                ulong factor = 1, carry = 0;
                for (int j = 0; j < step; j++) factor *= e < 0 ? 5UL : 2UL;
                for (int j = 0; j < parts.Count; j++) { carry += parts[j] * factor; parts[j] = (uint)(carry % 1000000000); carry /= 1000000000; }
                if (carry != 0) parts.Add((uint)carry);
                i -= step;
            }
            var text = new StringBuilder();
            for (int j = parts.Count - 1; j >= 0; j--) text.Append(parts[j].ToString(text.Length == 0 ? "0" : "000000000"));
            string all = text.Length == 0 ? "0" : text.ToString();
            int cut = Math.Max(0, -e) - power;
            if (cut <= 0) return all == "0" ? all : all + new string('0', -cut);
            all = all.PadLeft(cut + 1, '0');
            string keep = all.Substring(0, all.Length - cut), tail = all.Substring(all.Length - cut);
            bool half = tail[0] == '5' && tail.TrimEnd('0').Length == 1;
            if (half ? (keep[keep.Length - 1] - '0') % 2 == 0 : tail[0] < '5') return keep;
            var up = keep.ToCharArray();
            int at = up.Length - 1;
            while (at >= 0 && up[at] == '9') up[at--] = '0';
            if (at >= 0) up[at]++;
            return (at < 0 ? "1" : "") + new string(up);
        }
        public static string Fixed(double v, int digits)
        {
            string s = Scaled(v, digits).PadLeft(digits + 1, '0');
            return digits == 0 ? s : s.Insert(s.Length - digits, ".");
        }
        static string Mantissa(double v, int digits, out int power)
        {
            power = 0;
            if (v == 0) return new string('0', digits);
            power = (int)Math.Floor(Math.Log10(v));
            while (true)
            {
                string s = Scaled(v, digits - 1 - power);
                if (s.Length == digits) return s;
                if (s.Length > digits)
                {
                    string next = Scaled(v, digits - 2 - power);
                    power++;
                    if (next.Length == digits) return next;
                }
                else power--;
            }
        }
        static string Exponent(int power) => "e" + (power < 0 ? "-" : "+") + Math.Abs(power).ToString("00");
        public static string Scientific(double v, int digits)
        {
            string m = Mantissa(v, digits + 1, out int power);
            return m.Substring(0, 1) + (digits > 0 ? "." + m.Substring(1) : "") + Exponent(power);
        }
        public static string General(double v, int digits, bool keepZeros)
        {
            digits = Math.Max(1, digits);
            string m = Mantissa(v, digits, out int power), text;
            string Trim(string s) => keepZeros || s.IndexOf('.') < 0 ? s : s.TrimEnd('0').TrimEnd('.');
            if (power < -4 || power >= digits) return Trim(m.Substring(0, 1) + "." + m.Substring(1)) + Exponent(power);
            if (power < 0) text = "0." + new string('0', -power - 1) + m;
            else text = m.Substring(0, power + 1) + "." + m.Substring(power + 1);
            return Trim(text);
        }
    }

    /// <summary>All iostream classes: text goes in with Put and comes out with Get.</summary>
    public sealed class Stream
    {
        readonly StringBuilder text = new StringBuilder();
        readonly System.IO.Stream sink, source;
        int read; bool failed, ended;
        int width, radix = 10; char fill = ' ', side = 'r', style = 'g';
        int precision = 6; bool words, plus, upper, prefix, point;

        public Stream(string start = "") { text.Append(start); }
        public Stream(System.IO.Stream sink, System.IO.Stream source) { this.sink = sink; this.source = source; }

        public string Text { get => text.ToString(); set { text.Clear().Append(value); read = 0; } }
        public Stream Flush()
        {
            if (sink == null) return this;
            var bytes = new byte[text.Length];
            string s = text.ToString();
            for (int i = 0; i < bytes.Length; i++) bytes[i] = (byte)s[i];
            text.Clear();
            sink.Write(bytes, 0, bytes.Length);
            sink.Flush();
            return this;
        }
        Stream Padded(string sign, string s)
        {
            int gap = Math.Max(0, width - sign.Length - s.Length);
            width = 0;
            if (side == 'r') text.Append(fill, gap);
            text.Append(sign);
            if (side == 'i') text.Append(fill, gap);
            text.Append(s);
            if (side == 'l') text.Append(fill, gap);
            if (sink != null && text.Length > 1 << 16) Flush();
            return this;
        }
        public Stream Put(string s) => Padded("", s ?? throw new Trap("null text"));
        public Stream PutChar(int c) => Padded("", ((char)(byte)c).ToString());
        public Stream Put(bool b) => words ? Put(b ? "true" : "false") : Put(b ? 1 : 0);
        Stream Whole(bool negative, ulong size, ulong bits)
        {
            if (radix == 10) return Padded(negative ? "-" : plus ? "+" : "", size.ToString());
            string s = radix == 16 ? bits.ToString(upper ? "X" : "x") : Convert.ToString((long)bits, 8);
            return Padded(prefix && bits != 0 ? radix == 16 ? upper ? "0X" : "0x" : "0" : "", s);
        }
        public Stream Put(short n) => Whole(n < 0, (ulong)Math.Abs((long)n), (ushort)n);
        public Stream Put(int n) => Whole(n < 0, (ulong)Math.Abs((long)n), (uint)n);
        public Stream Put(long n) => Whole(n < 0, n < 0 ? 0UL - (ulong)n : (ulong)n, (ulong)n);
        public Stream Put(uint n) => Put((ulong)n);
        public Stream Put(ulong n)
        {
            bool sign = plus;
            plus = false;
            Whole(false, n, n);
            plus = sign;
            return this;
        }
        public Stream Put(double v)
        {
            string sign = v < 0 || (v == 0 && 1 / v < 0) ? "-" : plus ? "+" : "", s;
            v = Math.Abs(v);
            if (double.IsNaN(v)) s = "nan";
            else if (double.IsInfinity(v)) s = "inf";
            else s = style == 'f' ? Decimal.Fixed(v, precision) : style == 'e' ? Decimal.Scientific(v, precision) : Decimal.General(v, precision, point);
            return Padded(sign, upper ? s.ToUpperInvariant() : s);
        }
        public Stream Endl() { width = 0; text.Append('\n'); return Flush(); }
        public Stream Radix(int r) { radix = r; return this; }
        public Stream Width(int w) { width = w; return this; }
        public Stream Precision(int p) { precision = p < 0 ? 6 : p; return this; }
        public Stream Fill(int c) { fill = (char)(byte)c; return this; }
        public Stream Side(char c) { side = c; return this; }
        public Stream Style(char c) { style = c; return this; }
        public Stream Flag(char c, bool on) { if (c == 'b') words = on; else if (c == '+') plus = on; else if (c == 'u') upper = on; else if (c == '.') point = on; else prefix = on; return this; }

        int Peek()
        {
            if (read < text.Length) return text[read];
            if (source == null) return -1;
            var buffer = new byte[1 << 16];
            int n = source.Read(buffer, 0, buffer.Length);
            if (n <= 0) return -1;
            text.Clear();
            read = 0;
            for (int i = 0; i < n; i++) if (buffer[i] != '\r' || Environment.NewLine == "\n") text.Append((char)buffer[i]);
            return Peek();
        }
        static bool Space(int c) => c == ' ' || (c >= '\t' && c <= '\r');
        bool Skip()
        {
            if (failed || ended) { failed = true; return false; }
            while (Space(Peek())) read++;
            if (Peek() < 0) { ended = failed = true; return false; }
            return true;
        }
        public bool Ok => !failed;
        public bool Good => !failed && !ended;
        public bool Eof => ended;
        public void Reset() { failed = ended = false; }
        public int Next() { if (!Good) { failed = true; return -1; } int c = Peek(); if (c < 0) ended = failed = true; else read++; return c; }
        public int Look() { if (!Good) return -1; int c = Peek(); if (c < 0) ended = true; return c; }
        public Stream NextChar(ref sbyte c) { int x = Next(); if (x >= 0) c = (sbyte)x; return this; }
        public Stream Ignore(ulong n, int stop) { while (n-- > 0) { int c = Peek(); if (c < 0) { ended = true; break; } read++; if (c == stop) break; } return this; }
        string Run(Func<int, string, bool> part)
        {
            var s = new StringBuilder();
            while (Peek() >= 0 && part(Peek(), s.ToString())) { s.Append((char)Peek()); read++; }
            if (Peek() < 0) ended = true;
            return s.ToString();
        }
        public Stream Get(ref string s) { if (Skip()) { var word = new StringBuilder(); while (Peek() >= 0 && !Space(Peek())) { word.Append((char)Peek()); read++; } if (Peek() < 0) ended = true; s = word.ToString(); } return this; }
        public Stream Get(ref sbyte c) { if (Skip()) { c = (sbyte)Peek(); read++; } return this; }
        static int Digit(int c) => c >= '0' && c <= '9' ? c - '0' : c >= 'a' && c <= 'f' ? c - 'a' + 10 : c >= 'A' && c <= 'F' ? c - 'A' + 10 : 99;
        /// <summary>Reads an integer in the current base. False when nothing was read and the variable keeps its value.</summary>
        bool Whole(decimal min, decimal max, out decimal n)
        {
            n = 0;
            if (!Skip()) return false;
            string s = Run((c, so) => Digit(c) < radix || (so == "" && (c == '-' || c == '+')) || (radix == 16 && (c == 'x' || c == 'X') && so.TrimStart('-', '+') == "0"));
            bool negative = s.StartsWith("-");
            string digits = s.TrimStart('-', '+');
            if (digits.Length > 1 && (digits[1] == 'x' || digits[1] == 'X')) digits = digits.Substring(2);
            if (digits == "") { failed = true; return true; }
            foreach (char c in digits) if (n < 1e26m) n = n * radix + Digit(c);
            if (min == 0)
            {
                // A minus sign before an unsigned number wraps around, as strtoull does.
                if (n > max) { failed = true; n = max; } else if (negative && n != 0) n = max + 1 - n;
                return true;
            }
            if (negative) n = -n;
            if (n < min || n > max) { failed = true; n = n < min ? min : max; }
            return true;
        }
        public Stream Get(ref int n) { if (Whole(int.MinValue, int.MaxValue, out var x)) n = (int)x; return this; }
        public Stream Get(ref uint n) { if (Whole(0, uint.MaxValue, out var x)) n = (uint)x; return this; }
        public Stream Get(ref long n) { if (Whole(long.MinValue, long.MaxValue, out var x)) n = (long)x; return this; }
        public Stream Get(ref ulong n) { if (Whole(0, ulong.MaxValue, out var x)) n = (ulong)x; return this; }
        public Stream Get(ref double v)
        {
            if (!Skip()) return this;
            string s = Run((c, so) => (c >= '0' && c <= '9') || (c == '.' && so.IndexOfAny(new[] { '.', 'e', 'E' }) < 0) || ((c == 'e' || c == 'E') && so.IndexOfAny(new[] { 'e', 'E' }) < 0 && so.Any(char.IsDigit)) || ((c == '-' || c == '+') && (so == "" || so.EndsWith("e") || so.EndsWith("E"))));
            if (!double.TryParse(s, System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture, out v)) { v = 0; failed = true; }
            return this;
        }
        public Stream Line(ref string s, int stop = '\n')
        {
            if (!Good) { failed = true; return this; }
            var line = new StringBuilder();
            bool any = false;
            while (true)
            {
                int c = Peek();
                if (c < 0) { ended = true; if (!any) failed = true; break; }
                read++;
                any = true;
                if (c == stop) break;
                line.Append((char)c);
            }
            s = line.ToString();
            return this;
        }
    }

    public static class Cpp
    {
        public static readonly Stream Cout = new Stream(Console.OpenStandardOutput(), null);
        public static readonly Stream Cerr = new Stream(Console.OpenStandardError(), null);
        public static readonly Stream Cin = new Stream(null, Console.OpenStandardInput());

        public static int Run(Func<int> main)
        {
            int code = 0;
            var thread = new System.Threading.Thread(() =>
            {
                // The filters run before any finally block, as terminate() runs no destructors.
                try { code = main(); }
                catch (Thrown t) when (Stop(Uncaught(t), Environment.OSVersion.Platform == PlatformID.Win32NT ? 3 : 134)) { }
                catch (Exception e) when (Stop("stopped: " + e.Message + "\n", 70)) { }
            }, 256 << 20);
            thread.Start();
            thread.Join();
            Cout.Flush();
            Cerr.Flush();
            return code;
        }
        static string Uncaught(Thrown t) => "terminate called after throwing an exception\n" + (t.Value is exception ? "  what():  " + t.Message + "\n" : "");
        static bool Stop(string message, int code) { Cerr.Put(message); Exit(code); return true; }
        public static void Exit(int code) { Cout.Flush(); Cerr.Flush(); Environment.Exit(code); }

        public static R With<A, R>(A a, Func<A, R> f) => f(a);
        public static R With<A, B, R>(A a, B b, Func<A, B, R> f) => f(a, b);
        public static R With<A, B, C, R>(A a, B b, C c, Func<A, B, C, R> f) => f(a, b, c);
        public static R With<A, B, C, D, R>(A a, B b, C c, D d, Func<A, B, C, D, R> f) => f(a, b, c, d);
        /// <summary>A copy of a callable has its own copy of what it captured by value.</summary>
        public static D Copy<D>(D f) where D : Delegate
        {
            if (f == null || f.Target == null) return f;
            var self = typeof(object).GetMethod("MemberwiseClone", System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Instance).Invoke(f.Target, null);
            return (D)Delegate.CreateDelegate(typeof(D), self, f.Method);
        }
        public static T Move<T>(ref T p) { T moved = p; p = default; return moved; }
        public static T Same<T>(T x, Type type) => x.GetType() == type ? x : throw new Trap("copying a " + x.GetType().Name + " into a " + type.Name + " would cut it down");
        public static void Swap<T>(ref T a, ref T b) { T t = a; a = b; b = t; }
        public static void SwapValues<T>(T a, T b) where T : class, IValue<T> { var t = a.Shallow(); a.Assign(b.Shallow()); b.Assign(t); }
        public static int Add(int a, int b) => checked(a + b);
        public static long Add(long a, long b) => checked(a + b);
        public static int Sub(int a, int b) => checked(a - b);
        public static long Sub(long a, long b) => checked(a - b);
        public static int Mul(int a, int b) => checked(a * b);
        public static long Mul(long a, long b) => checked(a * b);

        public static bool LessPair<A, B>(Pair<A, B> x, Pair<A, B> y, Less<A> a, Less<B> b) => a(x.First, y.First) || (!a(y.First, x.First) && b(x.Second, y.Second));
        public static bool LessAll<T>(Vec<T> x, Vec<T> y, Less<T> less)
        {
            for (int i = 0; i < x.n && i < y.n; i++) { if (less(x[i], y[i])) return true; if (less(y[i], x[i])) return false; }
            return x.n < y.n;
        }
        public static bool SameAll<T>(Vec<T> x, Vec<T> y, Less<T> same) { if (x.n != y.n) return false; for (int i = 0; i < x.n; i++) if (!same(x[i], y[i])) return false; return true; }
        public static bool SameTree<T, K>(Tree<T, K> x, Tree<T, K> y, Less<T> same) { if (x.Size != y.Size) return false; for (int i = 0; i < x.items.Count; i++) if (!same(x.items[i].V, y.items[i].V)) return false; return true; }

        public static string Text(ulong n) => n.ToString();
        public static string Text(uint n) => n.ToString();
        public static string Text(long n) => n < 0 ? "-" + (0UL - (ulong)n).ToString() : n.ToString();
        public static string Text(int n) => Text((long)n);
        public static string Text(double v) => Format("%f", v);
        public static double Hypot(double a, double b)
        {
            if (double.IsInfinity(a) || double.IsInfinity(b)) return double.PositiveInfinity;
            double big = Math.Max(Math.Abs(a), Math.Abs(b));
            // The squares of very large or very small numbers do not fit a double, so those are scaled first.
            double scale = big > 1e150 ? 1e-160 : big < 1e-140 ? 1e160 : 1;
            return Math.Sqrt(a * scale * (a * scale) + b * scale * (b * scale)) / scale;
        }
        public static double Cbrt(double a) => a < 0 ? -Math.Pow(-a, 1.0 / 3) : Math.Pow(a, 1.0 / 3);
        public static long Gcd(long a, long b) { while (b != 0) { long t = a % b; a = b; b = t; } return Math.Abs(a); }
        public static long Lcm(long a, long b) => a == 0 || b == 0 ? 0 : checked(Math.Abs(a / Gcd(a, b) * b));
        public static bool IsUpper(int c) => c >= 'A' && c <= 'Z';
        public static bool IsLower(int c) => c >= 'a' && c <= 'z';
        public static bool IsAlpha(int c) => IsUpper(c) || IsLower(c);
        public static bool IsDigit(int c) => c >= '0' && c <= '9';
        public static bool IsAlnum(int c) => IsAlpha(c) || IsDigit(c);
        public static bool IsSpace(int c) => c == ' ' || (c >= '\t' && c <= '\r');
        public static bool IsPrint(int c) => c >= 32 && c < 127;
        public static bool IsPunct(int c) => c > 32 && c < 127 && !IsAlnum(c);
        public static bool IsHex(int c) => IsDigit(c) || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F');
        public static int ToLower(int c) => IsUpper(c) ? c + 32 : c;
        public static int ToUpper(int c) => IsLower(c) ? c - 32 : c;
        public static T Exchange<T>(ref T x, T next) { T old = x; x = next; return old; }
        public static void Do<A>(A a, Action<A> f) => f(a);
        public static Func<T, bool> Not<T>(Func<T, bool> f) => x => !f(x);

        // ---- algorithms: a range is two iterators, as in C++

        static int Length<T>(It<T> a, It<T> b) { long n = b - a; return n >= 0 && a.i >= 0 && (b.v == null || b.i <= b.v.n) ? (int)n : throw new Trap("invalid range"); }
        public static Vec<T> Range<T>(It<T> a, It<T> b, Func<T, T> each) { var v = new Vec<T>(); for (int n = Length(a, b), i = 0; i < n; i++) v.Add(each(a[i])); return v; }
        public static Vec<T> Range<T, K>(TreeIt<T, K> a, TreeIt<T, K> b, Func<T, T> each) { var v = new Vec<T>(); for (; a != b; a++) v.Add(each(a.V)); return v; }
        public static Vec<R> Each<T, R>(Vec<T> v, Func<T, R> f) { var r = new Vec<R>(); foreach (var x in v) r.Add(f(x)); return r; }
        /// <summary>Elements that are objects keep their places: what moves is their contents, so references into the range stay right.</summary>
        public static void Keep<T>(It<T> a, It<T> b, Action change) where T : class, IValue<T>
        {
            int n = Length(a, b);
            var before = new T[n];
            for (int i = 0; i < n; i++) before[i] = a[i];
            change();
            var after = new T[n];
            for (int i = 0; i < n; i++) after[i] = a[i].Shallow();
            for (int i = 0; i < n; i++) { before[i].Assign(after[i]); a[i] = before[i]; }
        }
        public static R Fold<T, R>(It<T> a, It<T> b, R start, Func<R, T, R> f) { for (int n = Length(a, b), i = 0; i < n; i++) start = f(start, a[i]); return start; }
        public static R Fold2<T, U, R>(It<T> a, It<T> b, It<U> c, R start, Func<R, T, U, R> f) { for (int n = Length(a, b), i = 0; i < n; i++) start = f(start, a[i], c[i]); return start; }
        public static void ForEachObject<T>(It<T> a, It<T> b, Action<T> f) { for (int n = Length(a, b), i = 0; i < n; i++) f(a[i]); }
        public static void Fill<T>(It<T> a, It<T> b, Func<T> x) { for (int n = Length(a, b), i = 0; i < n; i++) a[i] = x(); }
        public static void Iota<T, U>(It<T> a, It<T> b, U start, Func<U, T> value, Func<U, U> next) { for (int n = Length(a, b), i = 0; i < n; i++) { a[i] = value(start); if (i + 1 < n) start = next(start); } }
        public static void TransformTo<T, R>(It<T> a, It<T> b, Vec<R> to, Func<T, R> f) { for (int n = Length(a, b), i = 0; i < n; i++) to.Add(f(a[i])); }
        public static It<R> Transform<T, R>(It<T> a, It<T> b, It<R> to, Func<T, R> f) { int n = Length(a, b); for (int i = 0; i < n; i++) { R x = f(a[i]); to[i] = x; } return to + n; }
        public static void CopyTo<T, R>(It<T> a, It<T> b, Vec<R> to, Func<T, R> each) { for (int n = Length(a, b), i = 0; i < n; i++) to.Add(each(a[i])); }
        public static void CopyTo<T, R>(It<T> a, It<T> b, Vec<R> to, Func<T, bool> test, Func<T, R> each) { for (int n = Length(a, b), i = 0; i < n; i++) if (test(a[i])) to.Add(each(a[i])); }
        public static void PartialSum<T>(It<T> a, It<T> b, It<T> to, Func<T, T, T> add) { int n = Length(a, b); T sum = default; for (int i = 0; i < n; i++) { sum = i == 0 ? a[i] : add(sum, a[i]); to[i] = sum; } }
        public static bool Equal<T>(It<T> a, It<T> b, It<T> c, Less<T> same) { for (int n = Length(a, b), i = 0; i < n; i++) if (!same(a[i], c[i])) return false; return true; }
        public static bool BinarySearch<T>(It<T> a, It<T> b, T x, Less<T> less) { var at = LowerBound(a, b, y => less(y, x)); return at != b && !less(x, at.V); }
        public static Vec<T> Reversed<T>(Vec<T> v) { Reverse(v.Begin, v.End); return v; }
        public static TreeIt<T, K> Step<T, K>(TreeIt<T, K> at, long n) { for (; n > 0; n--) at++; for (; n < 0; n++) at--; return at; }
        public static T Best<T>(Vec<T> v, Func<T, T, bool> better) => Best(v.Begin, v.End, better).V;
        public static It<T> BestBy<T>(It<T> a, It<T> b, Less<T> less, bool biggest) => Best(a, b, (x, y) => biggest ? less(y, x) : less(x, y));
        public static void ForEach<T>(It<T> a, It<T> b, RefAction<T> f) { for (int n = Length(a, b), i = 0; i < n; i++) f(ref a[i]); }
        public static It<T> FindIf<T>(It<T> a, It<T> b, Func<T, bool> f) { int n = Length(a, b), i = 0; while (i < n && !f(a[i])) i++; return a + i; }
        public static long CountIf<T>(It<T> a, It<T> b, Func<T, bool> f) { long c = 0; for (int n = Length(a, b), i = 0; i < n; i++) if (f(a[i])) c++; return c; }
        public static It<T> Best<T>(It<T> a, It<T> b, Func<T, T, bool> better) { int n = Length(a, b); if (n == 0) return b; int k = 0; for (int i = 1; i < n; i++) if (better(a[i], a[k])) k = i; return a + k; }
        public static void Reverse<T>(It<T> a, It<T> b) { for (int i = 0, j = Length(a, b) - 1; i < j; i++, j--) Swap(ref a[i], ref a[j]); }
        public static It<T> RemoveIf<T>(It<T> a, It<T> b, Func<T, bool> f) { int k = 0; for (int n = Length(a, b), i = 0; i < n; i++) if (!f(a[i])) { if (k != i) Swap(ref a[k], ref a[i]); k++; } return a + k; }
        public static It<T> Unique<T>(It<T> a, It<T> b, Less<T> same) { int n = Length(a, b), k = 0; if (n == 0) return b; for (int i = 1; i < n; i++) if (!same(a[k], a[i])) { k++; if (k != i) Swap(ref a[k], ref a[i]); } return a + (k + 1); }
        public static It<T> LowerBound<T>(It<T> a, It<T> b, Func<T, bool> before) { int lo = 0, hi = Length(a, b); while (lo < hi) { int mid = (lo + hi) / 2; if (before(a[mid])) lo = mid + 1; else hi = mid; } return a + lo; }
        public static void Rotate<T>(It<T> a, It<T> mid, It<T> b) { Reverse(a, mid); Reverse(mid, b); Reverse(a, b); }
        public static It<T> Copy<T>(It<T> a, It<T> b, It<T> to, Func<T, T> each) { int n = Length(a, b); for (int i = 0; i < n; i++) to[i] = each(a[i]); return to + n; }
        public static bool NextPermutation<T>(It<T> a, It<T> b, Less<T> less)
        {
            int n = Length(a, b), i = n - 2;
            while (i >= 0 && !less(a[i], a[i + 1])) i--;
            if (i < 0) { Reverse(a, b); return false; }
            int j = n - 1;
            while (!less(a[i], a[j])) j--;
            Swap(ref a[i], ref a[j]);
            Reverse(a + (i + 1), b);
            return true;
        }

        public static void Raise<T>(It<T> a, int hole, int top, T x, Less<T> less)
        {
            while (hole > top && less(a[(hole - 1) / 2], x)) { a[hole] = a[(hole - 1) / 2]; hole = (hole - 1) / 2; }
            a[hole] = x;
        }
        static void Adjust<T>(It<T> a, int hole, int n, T x, Less<T> less)
        {
            int top = hole, child = hole;
            while (child < (n - 1) / 2)
            {
                child = 2 * (child + 1);
                if (less(a[child], a[child - 1])) child--;
                a[hole] = a[child];
                hole = child;
            }
            if ((n & 1) == 0 && child == (n - 2) / 2) { child = 2 * (child + 1); a[hole] = a[child - 1]; hole = child - 1; }
            Raise(a, hole, top, x, less);
        }
        public static void PopHeap<T>(It<T> a, int n, Less<T> less)
        {
            if (n == 0) throw new Trap("pop from an empty container");
            T last = a[n - 1];
            a[n - 1] = a[0];
            if (n > 1) Adjust(a, 0, n - 1, last, less);
        }
        static void Insertion<T>(It<T> a, int from, int n, Less<T> less)
        {
            for (int i = from; i < n; i++) { T x = a[i]; int j = i; while (j > 0 && less(x, a[j - 1])) { a[j] = a[j - 1]; j--; } a[j] = x; }
        }
        public static void StableSort<T>(It<T> a, It<T> b, Less<T> less)
        {
            int n = Length(a, b);
            var items = new T[n];
            for (int i = 0; i < n; i++) items[i] = a[i];
            var sorted = items.Select((x, i) => (x, i)).ToList();
            sorted.Sort((p, q) => less(p.x, q.x) ? -1 : less(q.x, p.x) ? 1 : p.i.CompareTo(q.i));
            for (int i = 0; i < n; i++) a[i] = sorted[i].x;
        }
        /// <summary>The introsort of libstdc++, step by step: elements that compare equal end up in the same order.</summary>
        public static void Sort<T>(It<T> a, It<T> b, Less<T> less)
        {
            int n = Length(a, b), depth = 0;
            for (int k = n; k > 1; k >>= 1) depth += 2;
            Intro(a, 0, n, depth, less);
            Insertion(a, 1, n, less);
        }
        static void Intro<T>(It<T> a, int first, int last, int depth, Less<T> less)
        {
            while (last - first > 16)
            {
                if (depth-- == 0)
                {
                    var part = a + first;
                    int n = last - first;
                    for (int p = (n - 2) / 2; p >= 0; p--) Adjust(part, p, n, part[p], less);
                    for (; n > 1; n--) PopHeap(part, n, less);
                    return;
                }
                int x = first + 1, y = first + (last - first) / 2, z = last - 1, pick;
                if (less(a[x], a[y])) pick = less(a[y], a[z]) ? y : less(a[x], a[z]) ? z : x;
                else pick = less(a[x], a[z]) ? x : less(a[y], a[z]) ? z : y;
                Swap(ref a[first], ref a[pick]);
                int lo = first + 1, hi = last;
                while (true)
                {
                    while (less(a[lo], a[first])) lo++;
                    hi--;
                    while (less(a[first], a[hi])) hi--;
                    if (lo >= hi) break;
                    Swap(ref a[lo], ref a[hi]);
                    lo++;
                }
                Intro(a, lo, last, depth, less);
                last = lo;
            }
        }

        public static string Format(string f, params object[] args)
        {
            var o = new StringBuilder();
            int k = 0;
            for (int i = 0; i < f.Length; i++)
            {
                if (f[i] != '%') { o.Append(f[i]); continue; }
                if (f[++i] == '%') { o.Append('%'); continue; }
                string flags = "";
                while ("-+ 0#".IndexOf(f[i]) >= 0) flags += f[i++];
                int Number() { if (f[i] == '*') { i++; return Convert.ToInt32(args[k++]); } int n = 0; while (char.IsDigit(f[i])) n = n * 10 + f[i++] - '0'; return n; }
                int width = Number(), precision = -1;
                if (width < 0) { flags += "-"; width = -width; }
                if (f[i] == '.') { i++; precision = Number(); }
                string size = "";
                while ("hlzjt".IndexOf(f[i]) >= 0) size += f[i++];
                char c = f[i];
                object arg = args[k++];
                string sign = "", s;
                bool zero = flags.Contains("0");
                if (c == 's') { s = (string)arg; if (precision >= 0 && precision < s.Length) s = s.Substring(0, precision); zero = false; }
                else if (c == 'c') { s = ((char)(byte)Convert.ToInt64(arg)).ToString(); zero = false; }
                else if ("fFeEgG".IndexOf(c) >= 0)
                {
                    double v = Convert.ToDouble(arg);
                    sign = v < 0 || (v == 0 && 1 / v < 0) ? "-" : flags.Contains("+") ? "+" : flags.Contains(" ") ? " " : "";
                    v = Math.Abs(v);
                    int p = precision < 0 ? 6 : precision;
                    char low = char.ToLowerInvariant(c);
                    if (double.IsNaN(v) || double.IsInfinity(v)) { s = double.IsNaN(v) ? "nan" : "inf"; zero = false; }
                    else s = low == 'f' ? Decimal.Fixed(v, p) : low == 'e' ? Decimal.Scientific(v, p) : Decimal.General(v, p, flags.Contains("#"));
                    if (c != low) s = s.ToUpperInvariant();
                }
                else
                {
                    ulong bits; bool negative = false;
                    if (arg is ulong u) bits = u; else if (arg is int w && c != 'd' && c != 'i') bits = (uint)w; else { long n = Convert.ToInt64(arg); negative = n < 0; bits = (ulong)n; }
                    if (c == 'd' || c == 'i') { if (negative) bits = 0UL - bits; s = bits.ToString(); sign = negative ? "-" : flags.Contains("+") ? "+" : flags.Contains(" ") ? " " : ""; }
                    else s = c == 'x' ? bits.ToString("x") : c == 'X' ? bits.ToString("X") : c == 'o' ? Convert.ToString((long)bits, 8) : bits.ToString();
                    if (precision >= 0) { zero = false; s = precision == 0 && bits == 0 ? "" : s.PadLeft(precision, '0'); }
                    if (flags.Contains("#") && bits != 0) sign = c == 'x' ? "0x" : c == 'X' ? "0X" : c == 'o' ? "0" : sign;
                }
                int gap = Math.Max(0, width - sign.Length - s.Length);
                if (flags.Contains("-")) o.Append(sign).Append(s).Append(' ', gap);
                else if (zero) o.Append(sign).Append('0', gap).Append(s);
                else o.Append(' ', gap).Append(sign).Append(s);
            }
            return o.ToString();
        }
        public static int Printf(string f, params object[] args) { string s = Format(f, args); Cout.Text = Cout.Text + s; if (s.Length > 1 << 16) Cout.Flush(); return s.Length; }
    }
}

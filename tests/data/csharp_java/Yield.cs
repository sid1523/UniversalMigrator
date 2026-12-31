using System;
using System.Collections.Generic;
using System.Linq;

struct Cell { public int V; public Cell(int v) { V = v; } }
class Node<T>
{
    public T Value; public Node<T> Left, Right;
    public Node(T v, Node<T> l = null, Node<T> r = null) { Value = v; Left = l; Right = r; }
    public IEnumerable<T> InOrder()
    {
        if (Left != null) foreach (var x in Left.InOrder()) yield return x;
        yield return Value;
        if (Right != null) foreach (var x in Right.InOrder()) yield return x;
    }
}
static class Extra
{
    public static IEnumerable<List<T>> Chunks<T>(this IEnumerable<T> all, int size)
    {
        var part = new List<T>();
        foreach (var x in all) { part.Add(x); if (part.Count == size) { yield return part; part = new List<T>(); } }
        if (part.Count > 0) yield return part;
    }
    public static IEnumerable<(T, T)> Pairs<T>(this IEnumerable<T> all)
    {
        T last = default; bool any = false;
        foreach (var x in all) { if (any) yield return (last, x); last = x; any = true; }
    }
}
class Bag
{
    readonly List<int> items = new List<int> { 3, 1, 2 };
    int count = 10;
    public IEnumerable<int> Doubled { get { foreach (var i in items) yield return i * 2 + count; } }
    public IEnumerable<int> Counted(int count) { while (count-- > 0) { this.count++; yield return this.count + count; } }
}
static class Yield
{
    static IEnumerable<int> Fib() { int a = 0, b = 1; while (true) { yield return a; (a, b) = (b, a + b); } }
    static IEnumerable<int> Loud(int n)
    {
        Console.Write("[start]");
        for (int i = 0; i < n; i++) { Console.Write("[" + i + "]"); yield return i; Console.Write("[after " + i + "]"); }
        Console.Write("[end]");
    }
    static IEnumerable<string> Mixed(object[] all)
    {
        int n = 0;
        foreach (var o in all)
        {
            n++;
            if (o == null) continue;
            if (o is string s && s.Length > 1) { yield return "s:" + s; yield return s.ToUpper(); }
            else if (o is int i) { if (i < 0) yield break; yield return "i:" + (i + 1); }
            else { switch (n % 3) { case 0: yield return "zero"; break; case 1: yield return "one"; goto_end(); break; default: if (n > 5) break; yield return "more"; break; } }
        }
        yield return "end " + n;
        void goto_end() { n += 0; }
    }
    static IEnumerable<int> Primes(int max)
    {
        for (int c = 2; c <= max; c++)
        {
            bool prime = true;
            for (int d = 2; d * d <= c; d++) if (c % d == 0) { prime = false; break; }
            if (!prime) continue;
            yield return c;
        }
    }
    static IEnumerable<Func<int>> Kept() { foreach (var x in new[] { 1, 2, 3 }) { var y = x * 10; yield return () => x + y; } }
    static IEnumerable<int> Fails() { yield return 1; throw new InvalidOperationException("broken"); }
    static IEnumerable<int> Checked(int n)
    {
        if (n < 0) throw new ArgumentException("negative");
        return Go();
        IEnumerable<int> Go() { for (var i = n; i > 0; i--) yield return i; }
    }
    static IEnumerable<string> Parsed(string text)
    {
        foreach (var part in text.Split(','))
        {
            if (!int.TryParse(part, out var number)) { yield return "?" + part; continue; }
            yield return (number + 1).ToString();
        }
        foreach (var c in "ab") yield return c + "!";
        int[] more = { 7, 8 };
        do { foreach (var m in more) { if (m == 8) break; yield return "m" + m; } more = new int[0]; } while (more.Length > 0);
        var map = new Dictionary<string, int> { ["x"] = 1, ["y"] = 2 };
        foreach (var (k, v) in map) yield return k + v;
    }
    static IEnumerable<int> Within(IEnumerable<int> all, int[] limits) { foreach (var limit in limits) { yield return all.Where(x => x > limit).Count(); } }
    static IEnumerable<Cell> Cells(Cell c) { for (var i = 0; i < 2; i++) { c.V += 1; yield return c; } }
    static IEnumerable<int> None() { yield break; }
    static IEnumerable<int> Same() { { int i = 1; yield return i; } { var i = "ab"; yield return i.Length; } for (var i = 5L; i < 7; i++) yield return (int)i; }

    static void Main()
    {
        Console.WriteLine(string.Join(" ", Fib().Skip(5).Take(6)));
        var loud = Loud(3);
        Console.WriteLine("made");
        foreach (var x in loud) { Console.Write(x); if (x == 1) break; }
        Console.WriteLine();
        Console.WriteLine(loud.Sum() + " " + loud.First());
        Console.WriteLine(string.Join(",", Mixed(new object[] { "ab", null, 4, 2.5, "x", 'c', 1.5f, "yz", 2.5m })));
        Console.WriteLine(string.Join(",", Mixed(new object[] { "ab", -1, "zz" })));
        Console.WriteLine(string.Join(",", Primes(40)));
        Console.WriteLine(string.Join(",", Kept().ToList().Select(f => f())));
        try { foreach (var x in Fails()) Console.Write(x + " "); } catch (InvalidOperationException e) { Console.WriteLine(e.Message); }
        try { Checked(-1); } catch (ArgumentException e) { Console.WriteLine(e.Message); }
        Console.WriteLine(string.Join(",", Checked(4)));
        Console.WriteLine(string.Join(",", Parsed("1,x,41")));
        Console.WriteLine(string.Join(",", Within(new[] { 1, 5, 9 }, new[] { 0, 4, 10 })));
        var cell = new Cell(5);
        var cells = Cells(cell);
        Console.WriteLine(string.Join(",", cells.Select(c => c.V)) + " " + string.Join(",", cells.Select(c => c.V)) + " " + cell.V);
        Console.WriteLine(None().Any() + " " + string.Join(",", Same()));
        var tree = new Node<string>("m", new Node<string>("c", new Node<string>("a")), new Node<string>("z", new Node<string>("t")));
        Console.WriteLine(string.Join("", tree.InOrder()));
        foreach (var c in Primes(20).Chunks(3)) Console.Write("[" + string.Join(" ", c) + "]");
        foreach (var (a, b) in Primes(12).Pairs()) Console.Write(b - a);
        Console.WriteLine();
        var bag = new Bag();
        Console.WriteLine(string.Join(",", bag.Doubled) + " " + string.Join(",", bag.Counted(3)) + " " + string.Join(",", bag.Doubled));
        Console.WriteLine((from x in Fib().TakeWhile(f => f < 60) where x % 2 == 0 select x).Sum());
    }
}

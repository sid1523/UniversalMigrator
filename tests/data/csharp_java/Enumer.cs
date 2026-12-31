using System;
using System.Collections;
using System.Collections.Generic;
using System.Linq;

class Ring<T> : IEnumerable<T>
{
    readonly T[] items; int start, count;
    public Ring(int size) { items = new T[size]; }
    public int Count => count;
    public void Add(T x) { items[(start + count) % items.Length] = x; if (count < items.Length) count++; else start = (start + 1) % items.Length; }
    public IEnumerator<T> GetEnumerator() { for (int i = 0; i < count; i++) yield return items[(start + i) % items.Length]; }
    IEnumerator IEnumerable.GetEnumerator() => GetEnumerator();
}
class Team : IEnumerable<string>
{
    readonly List<string> names = new List<string>();
    public void Add(string n) => names.Add(n);
    public IEnumerator<string> GetEnumerator() => names.GetEnumerator();
    IEnumerator IEnumerable.GetEnumerator() { return GetEnumerator(); }
}
static class Enumer
{
    static int Sum(IEnumerable<int> all) { int s = 0; foreach (var x in all) s += x; return s; }
    static void Main()
    {
        var ring = new Ring<int>(3);
        for (int i = 1; i <= 5; i++) ring.Add(i * i);
        foreach (var x in ring) Console.Write(x + " ");
        Console.WriteLine(ring.Count + " " + ring.Count() + " " + ring.Max() + " " + Sum(ring) + " " + string.Join(",", ring.Where(x => x > 9)));
        IEnumerable<int> view = ring;
        ring.Add(36);
        Console.WriteLine(string.Join(",", view) + " " + ring.Contains(36) + " " + new List<int>(ring).Count + " " + ring.ToArray().Length);
        var team = new Team { "Ann", "Bob" };
        Console.WriteLine(string.Join("+", from t in team orderby t descending select t.ToLower()));
        IEnumerator<int> e = ring.GetEnumerator();
        int steps = 0;
        while (e.MoveNext()) { steps += e.Current; if (e.Current == 25) Console.Write("found "); }
        Console.WriteLine(steps + " " + e.MoveNext());
        using (var names = team.GetEnumerator()) { names.MoveNext(); Console.WriteLine(names.Current); }
        using var both = new List<int> { 4, 5 }.Select(x => x * 2).GetEnumerator();
        Console.WriteLine(both.MoveNext() + " " + both.Current + " " + both.Current + " " + both.MoveNext() + " " + both.MoveNext());
    }
}

using System;
using System.Collections.Generic;
using System.Linq;

class Person { public string Name; public int Age; public string City { get; set; } public int? Boss; public Person(string n, int a, string c, int? b) { Name = n; Age = a; City = c; Boss = b; } }
struct Point { public int X, Y; public Point(int x, int y) { X = x; Y = y; } }

static class Query
{
    static int calls;
    static int Seen(int x) { calls++; return x; }
    static IEnumerable<string> Titles(IEnumerable<Person> all, int limit) => from p in all where p.Age > limit orderby p.Age descending, p.Name select p.Name + "/" + p.Age;

    static void Main()
    {
        var people = new List<Person> { new Person("Ann", 31, "Oslo", null), new Person("Bob", 25, "Rome", 31), new Person("Cid", 47, "Oslo", 31), new Person("Dee", 25, "Bonn", 47), new Person("Eve", 31, null, 99) };
        Console.WriteLine(string.Join(" ", Titles(people, 20)));
        int[] numbers = { 5, 4, 1, 3, 9, 8, 6, 7, 2, 0 };
        string[] words = { "zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine" };

        // the clauses one by one
        foreach (var n in from n in numbers where n < 5 select n + 1) Console.Write(n + " ");
        Console.WriteLine();
        foreach (var x in from n in numbers let sq = n * n let odd = n % 2 == 1 where sq > 10 && odd select $"{n}:{sq}:{odd}") Console.Write(x + " ");
        Console.WriteLine();
        var pairs = from a in numbers from b in words where a < b.Length && a > 3 select new { a, b, sum = a + b.Length };
        foreach (var p in pairs) Console.Write(p.a + p.b + p.sum + " ");
        Console.WriteLine(pairs.Count());
        foreach (var c in from w in words from c in w where "aeiou".Contains(c) group c by c into g orderby g.Count() descending, g.Key select g.Key + "=" + g.Count()) Console.Write(c + " ");
        Console.WriteLine();
        foreach (var g in from p in people group p.Name by p.City) Console.WriteLine((g.Key ?? "nowhere") + ": " + string.Join(",", g));
        foreach (var g in from p in people group p by new { p.City, Old = p.Age > 30 } into g orderby g.Key.City, g.Key.Old select g) Console.WriteLine(g.Key + " " + g.Count() + " " + g.Sum(p => p.Age));

        // joins: a null key finds nobody
        foreach (var x in from p in people join q in people on p.Boss equals q.Age select p.Name + "<" + q.Name) Console.Write(x + " ");
        Console.WriteLine();
        foreach (var x in from p in people join q in people on p.City equals q.City into same select p.Name + same.Count()) Console.Write(x + " ");
        Console.WriteLine();
        foreach (var x in from p in people join q in people on new { p.City, p.Age } equals new { q.City, q.Age } into same from s in same.DefaultIfEmpty() orderby p.Name let who = s == null ? "-" : s.Name select new { p.Name, who }) Console.Write(x + " ");
        Console.WriteLine();
        foreach (var x in people.Join(numbers, p => p.Age % 10, n => n, (p, n) => p.Name + n)) Console.Write(x + " ");
        Console.WriteLine(people.SelectMany(p => p.Name.ToList(), (p, c) => c + p.Age.ToString()).Count());

        // lazy, and run anew each time
        var lazy = from n in numbers where Seen(n) > 6 select n;
        Console.WriteLine(calls);
        Console.WriteLine(lazy.First() + " " + calls);
        numbers[0] = 100;
        Console.WriteLine(lazy.First() + " " + calls + " " + lazy.Count() + " " + calls);
        int bar = 3;
        var over = from n in numbers where n > bar select n;
        bar = 8;
        Console.WriteLine(string.Join(",", over));

        // nested, continued, typed, shadowed by sibling scopes
        var nested = from w in words where (from c in w where c == 'e' select c).Count() > 1 select w;
        Console.WriteLine(string.Join(",", nested));
        var best = from g in (from w in words group w by w.Length) select new { g.Key, Longest = (from w in g orderby w select w).Last() };
        foreach (var b in best) Console.Write(b + " ");
        Console.WriteLine();
        object[] mixed = { "b", "a", "c" };
        Console.WriteLine(string.Join(",", from string s in mixed orderby s select s.ToUpper()));
        foreach (var r in from n in numbers select n / 2 into h where h > 1 group h by h % 2 into g select g.Key + ":" + string.Join("", g)) Console.Write(r + " ");
        Console.WriteLine();
        var grid = from x in Enumerable.Range(0, 3) from y in Enumerable.Range(x, 2) let p = new Point(x, y) where p.X != p.Y select p;
        foreach (var p in grid) Console.Write(p.X + "," + p.Y + " ");
        Console.WriteLine();
        var three = from x in Enumerable.Range(1, 20) from y in Enumerable.Range(x, 20 - x) from z in Enumerable.Range(y, 21 - y) where x * x + y * y == z * z select (x, y, z);
        Console.WriteLine(string.Join(" ", three));

        // anonymous objects
        var one = new { Name = "x", Size = 1.5, On = true, None = (string)null, When = (int?)null };
        Console.WriteLine(one + " " + one.Size * 2);
        var two = new { Name = "x", Size = 1.5, On = true, None = (string)null, When = (int?)null };
        Console.WriteLine(one.Equals(two) + " " + (one.GetHashCode() == two.GetHashCode()));
        var list = new[] { new { Id = 1000, Tag = 'a' }, new { Id = 1000, Tag = 'b' } }.ToList();
        Console.WriteLine((list[0].Id == list[1].Id) + " " + list.Max(x => x.Id) + " " + new { Inner = list[1], Count = list.Count });
        var byId = people.Select((p, i) => new { p, i }).ToDictionary(x => x.i, x => x.p.Name);
        Console.WriteLine(byId[2] + " " + people.Select(p => new { p.Name, p.Age }).OrderBy(x => x.Age).ThenByDescending(x => x.Name).First());
        Console.WriteLine((from p in people select new { p.City, p.Age }).Distinct().Count());
    }
}

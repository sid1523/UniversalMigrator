using System;
using System.Collections.Generic;
using System.Linq;

interface IShape { double Area(); string Name { get; } }

class Square : IShape {
    private readonly double side;
    public Square(double side) { this.side = side; }
    public double Area() => side * side;
    public string Name => "square";
}

class Circle : IShape {
    private readonly double r;
    public Circle(double r) { this.r = r; }
    public double Area() => 3 * r * r;
    public string Name => "circle";
}

class Program {
    static int Score(string s) {
        int total = 0;
        foreach (char c in s) total += char.IsUpper(c) ? 2 : 1;
        return total;
    }

    static void Main() {
        var shapes = new List<IShape> { new Square(2), new Circle(1.5), new Square(0.5) };
        foreach (var s in shapes) Console.WriteLine($"{s.Name}: {s.Area():F2}");
        double sum = shapes.Sum(s => s.Area());
        Console.WriteLine(sum.ToString("F3"));
        var seen = new SortedDictionary<string, int>();
        foreach (var w in "Ab cd Ab EF".Split(' ')) {
            if (!seen.ContainsKey(w)) seen[w] = 0;
            seen[w] += Score(w);
        }
        foreach (var kv in seen) Console.WriteLine(kv.Key + " " + kv.Value);
        int? none = null;
        Console.WriteLine(none ?? -1);
        var evens = Enumerable.Range(1, 10).Where(n => n % 2 == 0).Select(n => n * n).ToList();
        Console.WriteLine(string.Join(",", evens));
    }
}

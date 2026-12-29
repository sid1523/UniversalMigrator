using System; using System.Collections.Generic; using System.Linq;
interface IShape { double Area(); string Name { get; } }
record Circle(double R) : IShape { public double Area() => Math.PI * R * R; public string Name => "circle"; }
record Rect(double W, double H) : IShape { public double Area() => W * H; public string Name => W == H ? "square" : "rect"; }
class Ship { static string Size(IShape s) => s switch { Circle { R: > 10 } => "big circle", Circle c => $"circle {c.R}", Rect(var w, var h) when w == h => $"sq {w}", _ => "other" };
 static void Main() { var l = new List<IShape> { new Circle(2), new Rect(3, 3), new Rect(2, 5), new Circle(11) }; foreach (var s in l) Console.WriteLine($"{s.Name,-8}|{s.Area(),10:F3}|{Size(s)}"); Console.WriteLine(l.OfType<Rect>().Count()); Console.WriteLine(l.OrderBy(s => s.Area()).First()); Console.WriteLine(new Rect(1, 2) == new Rect(1, 2)); var by = l.GroupBy(s => s.Name).OrderBy(g => g.Key).Select(g => (g.Key, Total: g.Sum(x => x.Area()))); foreach (var (k, t) in by) Console.WriteLine($"{k} {t:0.00}"); } }

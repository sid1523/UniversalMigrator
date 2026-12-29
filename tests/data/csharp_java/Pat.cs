using System; using System.Collections.Generic;
abstract class Shape { } class Circle : Shape { public double R; } class Rect : Shape { public double W { get; set; } public double H { get; set; } } record Pt(int X, int Y);
class Pat { static int calls; static object Next() { calls++; return calls * 10; }
 static string Area(Shape s) => s switch { Circle c when c.R > 10 => "big", Circle { R: 0 } => "point", Circle c => "c" + c.R, Rect { W: > 5, H: var h } => "wide" + h, Rect r => (r.W * r.H).ToString(), null => "none", _ => "?" };
 static string Size(int n) => n switch { < 0 => "neg", 0 => "zero", > 0 and < 10 => "small", 10 or 20 => "round", _ => "large" };
 static string P(object o) => o switch { Pt(0, 0) => "origin", Pt(var x, 0) => "x" + x, Pt { X: 1 } p => "one" + p.Y, int i when i % 2 == 0 => "even" + i, string { Length: 3 } s => "three" + s, not null => o.GetType() == null ? "" : "other", null => "nil" };
 static void Main() { Console.WriteLine(Area(new Circle { R = 11 })); Console.WriteLine(Area(new Circle())); Console.WriteLine(Area(new Circle { R = 2.5 })); Console.WriteLine(Area(new Rect { W = 6, H = 2 })); Console.WriteLine(Area(new Rect { W = 2, H = 3 })); Console.WriteLine(Area(null));
 foreach (var n in new[] { -5, 0, 5, 10, 20, 99 }) Console.WriteLine(Size(n)); 
 Console.WriteLine(Next() is int k ? "k" + k : "no"); Console.WriteLine(calls); object t = "abc"; if (t is not string str) { return; } Console.WriteLine(str.Length); if (t is string { Length: > 2 } q && q[0] == 'a') Console.WriteLine(q); var tup = (1, "b"); Console.WriteLine(tup switch { (1, "a") => "1a", (1, _) => "1x", _ => "zz" }); } }

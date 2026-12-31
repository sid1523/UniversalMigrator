using System;
using System.Collections.Generic;

abstract class Shape {
    public string Name;
    protected Shape(string name) { Name = name; }
    public abstract int Area();
    public virtual string Tell() { return Name + ":" + Area(); }
}
class Box : Shape {
    int w, h;
    public Box(int w, int h) : base("box") { this.w = w; this.h = h; }
    public override int Area() { return w * h; }
}
class Cube : Shape {
    int s;
    public Cube(int s) : base("cube") { this.s = s; }
    public override int Area() { return 6 * s * s; }
    public override string Tell() { return "<" + base.Tell() + ">"; }
}
class App {
    static void Main() {
        List<Shape> all = new List<Shape>();
        all.Add(new Box(2, 3)); all.Add(new Cube(2)); all.Add(new Box(4, 1));
        int total = 0;
        foreach (Shape s in all) { Console.WriteLine(s.Tell()); total += s.Area(); }
        Console.WriteLine("total " + total);
        var count = new Dictionary<int, int>();
        foreach (Shape s in all) { if (count.ContainsKey(s.Area())) count[s.Area()]++; else count[s.Area()] = 1; }
        Console.WriteLine(count.Count + " " + count[6]);
    }
}

using System;
using System.Collections.Generic;

interface IShape
{
    string Name { get; }
    int Area();
}

class Rect : IShape
{
    protected readonly int w, h;
    public Rect(int w, int h) { this.w = w; this.h = h; }
    public virtual string Name => "rect";
    public int Area() => w * h;
}

class Square : Rect
{
    public Square(int side) : base(side, side) { }
    public override string Name => "square";
}

class Program
{
    static void Main()
    {
        var shapes = new List<IShape> { new Rect(3, 4), new Square(5), new Rect(1, 9) };
        var largest = 0;
        foreach (var shape in shapes)
        {
            Console.WriteLine($"{shape.Name} {shape.Area()}");
            largest = Math.Max(largest, shape.Area());
        }
        Console.WriteLine($"largest {largest}");
    }
}

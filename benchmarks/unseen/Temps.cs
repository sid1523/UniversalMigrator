using System;
using System.Collections.Generic;

class Temps {
    private readonly List<double> all = new List<double>();
    public void Add(double t) { all.Add(t); }
    public double Mean() { double s = 0; foreach (double t in all) s += t; return s / all.Count; }
    public int Above(double limit) { int n = 0; foreach (var t in all) if (t > limit) n++; return n; }
    public bool TryFirst(out double first) {
        first = 0;
        if (all.Count == 0) return false;
        first = all[0];
        return true;
    }
    static void Main() {
        var t = new Temps();
        double f;
        Console.WriteLine(t.TryFirst(out f) ? "some" : "none");
        double[] given = { 20.5, 22.0, 19.25, 30.0 };
        foreach (double g in given) t.Add(g);
        if (t.TryFirst(out f)) Console.WriteLine(f.ToString("F2"));
        Console.WriteLine(t.Mean().ToString("F3") + " " + t.Above(21));
        int[] marks = new int[5];
        for (int i = 0; i < 12; i++) marks[i % 5] += i;
        Console.WriteLine(string.Join(" ", marks));
        string word = "stressed"; string back = "";
        for (int i = word.Length - 1; i >= 0; i--) back += word[i];
        Console.WriteLine(back.ToUpper() + " " + back.Substring(0, 4) + " " + back.IndexOf("s"));
    }
}

using System; class Opt { static int F(int a, int b = 5, string s = "z") { Console.WriteLine(a + " " + b + s); return a; } static void Main() { F(1); F(1, 2); F(1, s: "q"); F(b: 3, a: 4); } }

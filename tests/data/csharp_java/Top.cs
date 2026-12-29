using System; using System.Collections.Generic;
var xs = new List<int> { 3, 1, 2 }; xs.Sort(); int sum = 0; foreach (var x in xs) sum += Twice(x); Console.WriteLine(sum); int Twice(int v) => v * 2; string? name = null; name ??= "dflt"; Console.WriteLine(name); Console.WriteLine(new Util().Hi());
class Util { public string Hi() { return "hi"; } }

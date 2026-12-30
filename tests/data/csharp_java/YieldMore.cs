using System; using System.Collections.Generic; using System.Linq;
class YieldMore {
  delegate int Op(int x);
  static IEnumerable<int> Nested(int n) {
    IEnumerable<int> Inner(int k) { for (int i = 0; i < k; i++) { if (i == 2) yield break; yield return i * k; } }
    for (int i = 0; i < n; i++) foreach (var x in Inner(i)) { if (x == 3) continue; yield return x; }
    var list = new List<int> { 1, 2, 3 };
    foreach (var v in list) yield return v;
    int total = 0; list.ForEach(v => total += v); yield return total;
    string s = null; yield return s?.Length ?? -1;
    int? q = 4; while (q > 0) { q = q - 1; if (q == 2) continue; yield return q.Value; }
    long big = int.MaxValue; big++; yield return (int)(big % 1000);
    char c = 'a'; c++; yield return c;
    byte bt = 255; bt++; yield return bt;
    double d = 1.5; d *= 3; yield return (int)d;
    var arr = new int[3]; arr[1]++; arr[2] += 5; foreach (var z in arr) yield return z;
    var (p, r) = (1, 2); (p, r) = (r, p); yield return p * 10 + r;
    try { arr[7] = 1; } catch (IndexOutOfRangeException) { total = 99; } finally { total++; } yield return total;
    for (int i = 0, j = 10; i < j; i += 3, j -= 2) { yield return i * 100 + j; }
    for (;;) { if (total++ > 101) break; yield return total; }
    var res = Try(out int o) ? o : 0; yield return res + o;
    switch (list.Count) { case 1: case 3: yield return 33; break; default: yield return 0; break; }
    string t = "k"; switch (t) { case "k": foreach (var w in list) { if (w == 2) break; yield return w; } break; }
    lock (list) { total = 5; } yield return total;
  }
  static bool Try(out int o) { o = 8; return true; }
  static IEnumerable<T> Lim<T>(IEnumerable<T> a, Func<T, bool> f) where T : class { foreach (var x in a) if (f(x)) yield return x; else yield return null; }
  static IEnumerable<int> Mod(List<int> l) { foreach (var x in l) { yield return x; } }
  static IEnumerable<int> Null(string s) { yield return s.Length; }
  static void Main() {
    Console.WriteLine(string.Join(",", Nested(5)));
    Console.WriteLine(string.Join(",", Lim(new[] { "a", "bb" }, x => x.Length > 1).Select(x => x ?? "null")));
    var l = new List<int> { 1, 2 };
    try { foreach (var x in Mod(l)) { Console.Write(x); l.Add(3); } } catch (InvalidOperationException e) { Console.WriteLine(e.Message); }
    var lazy = Null(null); try { foreach (var x in lazy) Console.WriteLine(x); } catch (NullReferenceException) { Console.WriteLine("nre"); }
    var it = Mod(new List<int> { 5 }).GetEnumerator(); Console.WriteLine(it.Current); it.MoveNext(); it.MoveNext(); Console.WriteLine(it.Current);
    Console.WriteLine(Nested(3).Reverse().First() + " " + Nested(3).Count() + " " + Nested(3).ElementAt(1) + " " + Nested(4).Skip(2).Take(2).Last());
    foreach (var (a, b) in Nested(3).Zip(Nested(4))) Console.Write(a - b + ";"); Console.WriteLine();
  }
}

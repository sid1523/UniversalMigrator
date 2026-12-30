using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;

// Several lowerings in one file, and small things that programs outside of these tests needed.
enum Sev { Info, Warn = 5, Error = 2 }
static class Mixed
{
    static IEnumerable<int> Nums() { yield return 2; yield return 3; }
    static async Task<int> Square(int x) { await Task.Yield(); return x * x; }
    static async Task Main()
    {
        var q = from x in Nums() let s = x * x where s > 1 select new { x, sq = s };
        foreach (var r in q) Console.Write(r.sq + r.ToString() + " ");
        var done = await Task.WhenAll(from r in q select Square(r.sq));
        Console.WriteLine(string.Join(",", done));
        Console.WriteLine(string.Join(",", "a", "b", "c") + string.Join("-", 1, 'x', 2.5, null, true) + string.Join("|", "only"));
        foreach (Sev s in Enum.GetValues<Sev>()) Console.Write(s + " ");
        Console.WriteLine(Enum.GetValues<Sev>().Length);
        var map = new Dictionary<string, int> { { "a", 1 } };
        var list = new List<int> { 5, 6 };
        map["a"]++; map["a"]++; list[1]--;
        Console.WriteLine(map["a"]++ + " " + map["a"] + " " + list[0]-- + " " + list[0] + " " + list[1]);
        try { map["none"]++; } catch (KeyNotFoundException e) { Console.WriteLine(e.Message); }
        var tcs = new TaskCompletionSource<string>();
        var w = tcs.Task.ContinueWith(t => "got:" + t.Result);
        tcs.SetResult("hello");
        Console.WriteLine(await w);
        await Task.Delay(1).ContinueWith(t => Console.WriteLine(t.IsCompleted));
    }
}

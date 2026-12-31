using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Linq;
using System.Threading;
using System.Threading.Tasks;

class AsyncMore
{
    static int n;
    static async Task<int> G(int n) { n++; await Task.Yield(); var f = 0; Action a = () => f += n; a(); a(); n = 5; a(); return f; }
    static async Task<int> Deep(int d) { if (d == 0) { await Task.Yield(); return 0; } return 1 + await Deep(d - 1); }
    static async ValueTask<int> V(bool w) { if (w) await Task.Delay(1); return 3; }
    static async ValueTask N() { await Task.Yield(); }
    static async Task Variables()
    {
        Console.WriteLine(await G(1));
        var ts = new Task<int>[3];
        for (int i = 0; i < 3; i++) { var k = i;
        ts[i] = G(k); } Console.WriteLine((await Task.WhenAll(ts)).Sum());
        Task[] u = { G(1), Task.CompletedTask };
        await Task.WhenAll(u);
        Task.WaitAll(u);
        Console.WriteLine(u.All(t => t.IsCompleted));
        Console.WriteLine((await Task.WhenAll(new List<Task<string>>())).Length);
    }
    static async Task Many()
    {
        Console.WriteLine(await Deep(400));
        for (int i = 0; i < 3000; i++) { await Task.Yield();
        n++; } Console.WriteLine(n);
        var many = Enumerable.Range(0, 300).Select(async i => { await Task.Delay(5);
        return i; }).ToList();
        Console.WriteLine((await Task.WhenAll(many)).Sum());
    }
    static async Task<int> Main()
    {
        await Variables();
        await Many();
        Console.WriteLine(await V(true) + await V(false));
        await N();
        var t = V(true).AsTask();
        Console.WriteLine(await t);
        string s = null;
        try { await Task.Run(() => Console.WriteLine(s.Length)); } catch (NullReferenceException e) { Console.WriteLine(e.GetType().Name); } var d = await Task.WhenAny(Task.Delay(500), Task.Delay(5));
        Console.WriteLine(d.IsCompleted);
        decimal m = await Task.FromResult(1.50m);
        Console.WriteLine(m);
        int? q = await Task.FromResult<int?>(null);
        Console.WriteLine(q.HasValue);
        byte b = await Task.FromResult((byte)200);
        b += 100;
        Console.WriteLine(b);
        var ok = await Task.WhenAll(Task.FromResult(true), Task.FromResult(false));
        Console.WriteLine(ok.Length + (ok[0] ? 1 : 0));
        ValueTask<int> made = new ValueTask<int>(4);
        Console.WriteLine(await made);
        Func<int, int, int> none = (_, _) => 1;
        Func<int, int> one = _ => 2;
        Console.WriteLine(none(1, 2) + one(3));
        var w = Stopwatch.StartNew();
        await Task.Delay(40);
        Console.WriteLine(w.ElapsedMilliseconds >= 30);
        Console.WriteLine((new[] { 1, 2 }).Sum());
        return 3;
    }
}

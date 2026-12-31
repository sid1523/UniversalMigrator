using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading;
using System.Threading.Tasks;

class Store
{
    readonly Dictionary<int, string> cache = new Dictionary<int, string>();
    public int Loads;
    public async Task<string> Get(int id, CancellationToken ct = default)
    {
        if (cache.TryGetValue(id, out var hit)) return hit;
        await Task.Delay(id == 99 ? 5000 : 5, ct);
        Loads++;
        return cache[id] = "item" + id;
    }
}
interface IStep { Task<int> Run(int x); }
class Twice : IStep { public async Task<int> Run(int x) { await Task.Yield(); return x * 2; } }
class Quick : IStep { public Task<int> Run(int x) => Task.FromResult(x + 1); }

static class Async
{
    static async Task<int> Add(int a, int b) { Console.Write("[add " + a + "]"); await Task.Delay(60); a += b; Console.Write("[added]"); return a; }
    static async Task Fail(string why, int wait) { if (wait > 0) await Task.Delay(wait); throw new InvalidOperationException(why); }
    static async Task<int> Fib(int n) => n < 2 ? n : await Fib(n - 1) + await Fib(n - 2);
    static async Task<string> Order()
    {
        var log = new List<string>();
        async Task Work(string name, Task gate) { log.Add(name + " in"); await gate; log.Add(name + " out"); }
        var gate = new TaskCompletionSource<bool>();
        var a = Work("a", gate.Task);
        var b = Work("b", a);
        log.Add("open");
        gate.SetResult(true);
        log.Add("opened");
        await Task.WhenAll(a, b);
        return string.Join(";", log);
    }
    static async Task<string> Around()
    {
        var log = "";
        for (int i = 0; i < 3; i++)
        {
            try
            {
                log += "t" + i;
                if (i == 1) await Fail("in " + i, 1);
                await Task.Delay(1);
                if (i == 2) return log + "!";
                log += "ok";
            }
            catch (InvalidOperationException e) when (e.Message.StartsWith("in")) { await Task.Delay(1); log += "(" + e.Message + ")"; }
            finally { await Task.Yield(); log += "f"; Console.Write("f" + i + " "); }
        }
        return log;
    }
    static async Task Main()
    {
        var sum = Add(1, 2);
        Console.Write("[back]");
        Console.WriteLine(await sum + await Add(3, 4));
        Console.WriteLine(await Fib(12));
        Console.WriteLine(await Order());
        Console.WriteLine(await Around());

        var store = new Store();
        Console.WriteLine(await store.Get(1) + await store.Get(1) + await store.Get(2) + " " + store.Loads);
        int[] squares = await Task.WhenAll(Enumerable.Range(1, 5).Select(async x => { await Task.Delay(60 - 10 * x); return x * x; }));
        Console.WriteLine(string.Join(",", squares));
        var names = await Task.WhenAll(store.Get(7), store.Get(8));
        Console.WriteLine(string.Join(",", names));

        var bad = Fail("early", 0);
        Console.WriteLine(bad.IsFaulted + " " + bad.IsCompleted + " " + bad.Exception.InnerException.Message);
        try { await bad; } catch (InvalidOperationException e) { Console.WriteLine("await: " + e.Message); }
        try { bad.Wait(); } catch (AggregateException e) { Console.WriteLine("wait: " + e.Message + " " + e.InnerExceptions.Count); }
        var both = Task.WhenAll(Fail("one", 120), Fail("two", 1));
        try { await both; } catch (Exception e) { Console.WriteLine(e.GetType().Name + " " + e.Message); }
        Console.WriteLine(both.Exception.Message);
        foreach (var e in both.Exception.InnerExceptions) Console.Write(e.Message + " ");
        Console.WriteLine();

        var fast = Task.Delay(1).ContinueName("fast");
        var slow = Task.Delay(400).ContinueName("slow");
        var first = await Task.WhenAny(slow, fast);
        Console.WriteLine(await first + " " + (first == fast));

        using (var cts = new CancellationTokenSource())
        {
            var waiting = store.Get(99, cts.Token);
            cts.Token.Register(() => Console.Write("<canceled>"));
            cts.Cancel();
            try { await waiting; } catch (OperationCanceledException e) { Console.WriteLine(e.GetType().Name + " " + e.Message + " " + waiting.IsCanceled + " " + waiting.IsFaulted); }
            try { cts.Token.ThrowIfCancellationRequested(); } catch (OperationCanceledException e) { Console.WriteLine(e.Message); }
        }
        var limited = new CancellationTokenSource(10);
        try { await Task.Delay(Timeout.Infinite, limited.Token); } catch (TaskCanceledException e) { Console.WriteLine(e.Message); }

        var gate = new SemaphoreSlim(2);
        int running = 0, most = 0, done = 0;
        await Task.WhenAll(Enumerable.Range(0, 8).Select(async i =>
        {
            await gate.WaitAsync();
            try { var now = Interlocked.Increment(ref running); lock (gate) most = Math.Max(most, now); await Task.Delay(3); Interlocked.Decrement(ref running); }
            finally { gate.Release(); }
            Interlocked.Add(ref done, 10);
        }));
        Console.WriteLine(most + " " + done + " " + running + " " + gate.CurrentCount);

        Console.WriteLine(await Task.Run(() => 6 * 7) + " " + await Task.Run(async () => { await Task.Delay(1); return "run"; }));
        IStep[] steps = { new Twice(), new Quick(), new Twice() };
        int value = 5;
        foreach (var s in steps) value = await s.Run(value);
        Console.WriteLine(value);
        Func<int, Task<int>> half = async x => { await Task.Yield(); x /= 2; return x; };
        Console.WriteLine(await half(9) + half(8).Result + half(6).GetAwaiter().GetResult());
        try { Console.WriteLine(Task.FromException<int>(new FormatException("odd")).Result); } catch (AggregateException e) { Console.WriteLine(e.InnerException.GetType().Name); }
        await Fail("last", 1);
    }
    static async Task<string> ContinueName(this Task t, string name) { await t.ConfigureAwait(false); return name; }
}

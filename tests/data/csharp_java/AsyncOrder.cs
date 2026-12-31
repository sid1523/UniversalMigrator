using System; using System.Collections.Generic; using System.Linq; using System.Threading; using System.Threading.Tasks;
// Which code goes on first when a task ends, and what the one that ended it does meanwhile.
class AsyncOrder {
  static object l = new object(); static List<string> log = new List<string>();
  static void L(string s) { lock (l) log.Add(s); }
  static async Task W(string n, Task g) { await g; if (n == "w1") Thread.Sleep(200); L(n); Thread.Sleep(n == "w1" ? 200 : 1000); L(n + "'"); }
  static void Show(string n) { Thread.Sleep(1300); Console.WriteLine(n + ": " + string.Join(" ", log)); log.Clear(); }
  static void Main() {
    
    foreach (var k in new[] { 1, 2 }) { var t = new TaskCompletionSource<int>(); for (int i = 0; i < k; i++) W("w" + i, t.Task); t.SetResult(1); L("set"); Show("tcs" + k); }
    { var t = new TaskCompletionSource<int>(); var all = Task.WhenAll(t.Task, Task.CompletedTask); W("all", all); W("x", t.Task); t.SetResult(1); L("set"); Show("whenall then waiter"); }
    { var t = new TaskCompletionSource<int>(); W("x", t.Task); var all = Task.WhenAll(t.Task, Task.CompletedTask); W("all", all); t.SetResult(1); L("set"); Show("waiter then whenall"); }
    { var c = new CancellationTokenSource(); var d = Task.Delay(-1, c.Token); async Task C() { try { await d; } catch (OperationCanceledException) { L("canceled"); } } C(); c.Token.Register(() => L("reg")); c.Cancel(); Thread.Sleep(50); L("cancel"); Show("cancel"); }
    { var s = new SemaphoreSlim(0); async Task C(string n) { await s.WaitAsync(); L(n); } C("a"); s.Release(2); Thread.Sleep(50); L("rel"); Show("sem"); }
    { async Task In() { await Task.Delay(20); L("in"); } async Task Out(string n, Task t) { await t; L(n); } var i = In(); Out("o1", i); Show("nested"); }
    { var t = new TaskCompletionSource<int>(); var any = Task.WhenAny(t.Task, Task.Delay(-1)); W("any", any); t.SetResult(1); L("set"); Show("any"); }
    { var t = new TaskCompletionSource<int>(); Task inner = null; async Task A() { await t.Task; L("a"); } var u = Task.Run(async () => { inner = A(); await inner; L("run"); }); Thread.Sleep(50); W("u", u); t.SetResult(1); L("set"); Show("unwrap"); }
  }
}

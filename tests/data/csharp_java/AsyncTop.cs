using System;
using System.Threading.Tasks;

int total = 0;
for (var i = 0; i < 3; i++) total += await Twice(i);
Console.WriteLine(total);
try { await Broken(); } catch (Exception e) { Console.WriteLine(e.Message); }

async Task<int> Twice(int x) { await Task.Yield(); return x * 2; }
async Task Broken() { await Task.Delay(1); throw new Exception("broken"); }

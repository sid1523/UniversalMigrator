const sleep = (ms, v) => new Promise(r => setTimeout(r, ms, v));
console.log("start"); setTimeout(() => console.log("t0"), 0); setTimeout(() => console.log("t5"), 5); setImmediate && Promise.resolve().then(() => console.log("micro")); process.nextTick(() => console.log("tick"));
(async () => { try { await Promise.reject(new TypeError("no")); } catch (e) { console.log(e.name); } finally { console.log("fin"); }
  console.log(await Promise.all([sleep(9, "a"), 1, sleep(2, "b")]), await Promise.race([sleep(20, "slow"), sleep(1, "fast")]), await Promise.allSettled([1, Promise.reject(2)]));
  for await (const x of (async function* () { yield 1; await sleep(1); yield 2; })()) console.log("av", x);
  try { await Promise.any([Promise.reject(1)]); } catch (e) { console.log(e.constructor.name, e.errors); }
  console.error("to stderr"); process.stdout.write("no newline"); process.stdout.write("\n"); process.exitCode = 3; })();
console.log("end");

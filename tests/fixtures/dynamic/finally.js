const log = [];
function a() { try { throw new Error("x"); } finally { return 1; } }
function b() { try { return "body"; } finally { if (log.length < 0) return "never"; log.push("b"); } }
function c() { for (let i = 0; i < 4; i++) { try { if (i === 1) continue; if (i === 3) return "ret" + i; log.push(i); } finally { if (i === 2) break; log.push("f" + i); } } return "out"; }
function d() { try { try { return "in"; } finally { if (log.length > 1000) return 0; log.push("d1"); } } finally { if (log.length > 1000) return 0; log.push("d2"); } }
function e() { try { try { throw new Error("deep"); } catch (z) { log.push(z.message); throw new Error("again"); } finally { if (!log) return 5; log.push("e"); } } catch (q) { return q.message; } }
function f() { o: for (;;) { try { try { break o; } finally { if (!log) return 1; log.push("inner"); } } finally { if (!log) return 2; log.push("outer"); } } return "f"; }
console.log(a(), b(), c(), d(), e(), f(), log.join());

class P { constructor() { this.v = 1; } get g() { return this.v; } set g(x) { this.v = x; } static get s() { return this.n; } m() { return "m" + this.v; } }
class Q extends P { get g() { return super.g + 10; } set g(x) { super.g = x * 2; } static get s() { return "Q" + super.s; } m() { var f = () => super.m() + super["g"] + (super.g += 5); return f(); } constructor() { super(); this.w = super.g; } async a() { return super.g; } plain() { return typeof super.m; } }
Q.n = 7; var q = new Q(); q.g = 4; console.log(q.g, q.v, q.w, Q.s, q.m(), q.v, q.plain(), Object.keys(q)); q.a().then(console.log);

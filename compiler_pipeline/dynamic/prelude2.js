
/* ---- RegExp: a backtracking matcher over a small instruction list ---- */
function Pattern(source, flags) {
  this.s = source; this.i = 0; this.icase = flags.indexOf("i") >= 0; this.multi = flags.indexOf("m") >= 0; this.dotAll = flags.indexOf("s") >= 0; this.uni = flags.indexOf("u") >= 0 || flags.indexOf("v") >= 0;
  this.code = []; this.caps = 1; this.regs = 0; this.names = []; this.back = false; this.source = source;
  this.total = countGroups(source, this.names);
  this.regBase = 2 * (this.total + 1);
  this.alt();
  if (this.i < source.length) this.bad(source.charAt(this.i) === ")" ? "Unmatched ')'" : "Unexpected character");
  this.code.push([0]); this.fail = this.code.length; this.code.push([99]);
  this.size = this.regBase + this.regs; this.turn = 0; this.last = undefined; this.starts = undefined; this.spare = []; this.blank = []; this.first = onlyFirst(this);
  for (var b = 0; b < this.size; b++) this.blank.push(undefined);
  for (var k = 0; k < this.code.length; k++) if (this.code[k][0] === 15) {
    var o = this.code[k], j = k + 1; while (this.code[j][0] === 6) j++;
    var free = apart(this, o[1], this.code[j]);
    if (o.length === 5) o.push(free, 0, 0, 0); else if (!free) o[5] = false; // a repeated group holds the same item several times
  }
}
function countGroups(s, names) { var n = 0, cls = false; for (var i = 0; i < s.length; i++) { var c = s.charAt(i); if (c === "\\") i++; else if (cls) { if (c === "]") cls = false; } else if (c === "[") cls = true; else if (c === "(") { if (s.charAt(i + 1) !== "?") n++; else if (s.charAt(i + 2) === "<" && s.charAt(i + 3) !== "=" && s.charAt(i + 3) !== "!") { n++; names.push([s.slice(i + 3, s.indexOf(">", i)), n]); } } } return n; }
// Instructions: 0 match, 1 char, 2 any, 3 set, 4 split(first, second), 5 jump, 6 save, 7 line start, 8 line end, 9 word edge(negated),
// 10 look(ahead?, negated, end), 11 back reference, 12 mark position, 13 fail when position unchanged, 14 clear groups, 15 repeat one item, 16 end of look
Pattern.prototype = {
  bad: function (m) { fail(SyntaxError, "Invalid regular expression: /" + this.source + "/: " + m); },
  more: function (c) { return this.s.charAt(this.i) === c && this.i < this.s.length; },
  alt: function () {
    var at = this.code.length; this.seq();
    if (this.more("|")) {
      this.i++;
      this.code.splice(at, 0, [4, 0, 0]); shift(this.code, at + 1, this.code.length, at, 1);
      var j = [5, 0]; this.code.push(j); this.code[at] = [4, at + 1, this.code.length];
      this.alt(); j[1] = this.code.length;
    }
  },
  seq: function () { while (this.i < this.s.length && !this.more("|") && !this.more(")")) this.term(); },
  term: function () {
    var c = this.s.charAt(this.i), at = this.code.length, capFrom = this.caps, start = this.i;
    this.i++;
    var quantifiable = true;
    if (c === "^") { this.code.push([7]); return; }
    if (c === "$") { this.code.push([8]); return; }
    if (c === "(") quantifiable = this.group();
    else if (c === ".") this.code.push([2]);
    else if (c === "[") this.code.push([3, this.cls()]);
    else if (c === "\\") { if (!this.escape()) return; }
    else if (c === "*" || c === "+" || c === "?") this.bad("Nothing to repeat");
    else if (c === "{" && this.uni) this.bad("Nothing to repeat");
    else { this.i--; this.lit(this.ch()); }
    if (quantifiable) this.quant(at, capFrom);
  },
  ch: function () { var c = this.uni ? codePoint(this.s, this.i) : __n.code(this.s, this.i); this.i += c > 65535 ? 2 : 1; return c; },
  lit: function (c) { this.code.push([1, this.icase ? foldChar(c) : c]); },
  group: function () {
    var s = this.s, cap = -1;
    if (this.more("?")) {
      var d = s.charAt(this.i + 1), e = s.charAt(this.i + 2);
      if (d === ":") this.i += 2;
      else if (d === "=" || d === "!" || (d === "<" && (e === "=" || e === "!"))) {
        var ahead = d !== "<", neg = ahead ? d === "!" : e === "!"; this.i += ahead ? 2 : 3;
        var look = [10, ahead, neg, 0, 0], base = this.code.length; this.code.push(look); this.alt(); this.close(); this.code.push([16]); look[3] = this.code.length;
        if (!ahead) look[4] = widths(this, base + 1, this.code.length - 1);
        return ahead;
      } else if (d === "<") { var end = s.indexOf(">", this.i); if (end < 0) this.bad("Invalid capture group name"); this.i = end + 1; cap = this.caps++; }
      else this.bad("Invalid group");
    } else cap = this.caps++;
    if (cap >= 0) this.code.push([6, 2 * cap]);
    this.alt(); this.close();
    if (cap >= 0) this.code.push([6, 2 * cap + 1]);
    return true;
  },
  close: function () { if (!this.more(")")) this.bad("Unterminated group"); this.i++; },
  quant: function (at, capFrom) {
    var c = this.s.charAt(this.i), lo, hi;
    if (c === "*") { lo = 0; hi = Infinity; this.i++; } else if (c === "+") { lo = 1; hi = Infinity; this.i++; } else if (c === "?") { lo = 0; hi = 1; this.i++; }
    else if (c === "{") {
      var j = this.i + 1, a = "", b = ""; while (isDigit(__n.code(this.s + " ", j))) a += this.s.charAt(j++);
      var comma = this.s.charAt(j) === ","; if (comma) { j++; while (isDigit(__n.code(this.s + " ", j))) b += this.s.charAt(j++); }
      if (!a || this.s.charAt(j) !== "}") { if (this.uni) this.bad("Incomplete quantifier"); return; }
      this.i = j + 1; lo = +a; hi = comma ? (b ? +b : Infinity) : lo; if (hi < lo) this.bad("numbers out of order in {} quantifier");
    } else return;
    var lazyQ = this.more("?"); if (lazyQ) this.i++;
    var body = this.code.splice(at, this.code.length - at), caps = this.caps > capFrom;
    if (body.length === 1 && body[0][0] >= 1 && body[0][0] <= 3) { this.code.push([15, body[0], lo, hi, lazyQ]); return; }
    if (body.length * Math.max(lo, hi === Infinity ? 1 : hi) > 200000) this.bad("Regular expression too large");
    var self = this;
    function put() { var to = self.code.length; if (caps) self.code.push([14, 2 * capFrom, 2 * self.caps]); var base = self.code.length; for (var q = 0; q < body.length; q++) self.code.push(moved(body[q], base - at)); }
    var n; for (n = 0; n < lo; n++) put();
    if (hi === Infinity) { var top = this.code.length, reg = this.regBase + this.regs++; var sp = [4, 0, 0]; this.code.push(sp); this.code.push([12, reg]); put(); this.code.push([13, reg]); this.code.push([5, top]); var out = this.code.length; if (lazyQ) { sp[1] = out; sp[2] = top + 1; } else { sp[1] = top + 1; sp[2] = out; } }
    else { var empty = hi > n && nullable(body, at), mark = empty ? this.regBase + this.regs++ : 0, sps = []; // an optional round that takes nothing does not count
      for (; n < hi; n++) { var s2 = [4, 0, 0]; this.code.push(s2); sps.push([s2, this.code.length]); if (empty) this.code.push([12, mark]); put(); if (empty) this.code.push([13, mark]); } var o2 = this.code.length; for (n = 0; n < sps.length; n++) { sps[n][0][lazyQ ? 1 : 2] = o2; sps[n][0][lazyQ ? 2 : 1] = sps[n][1]; } }
  },
  escape: function () { // false when the item cannot be repeated
    var c = this.s.charAt(this.i++);
    if (c === "") this.bad("\\ at end of pattern");
    if (c === "b" || c === "B") { this.code.push([9, c === "B"]); return false; }
    var set = this.shorthand(c); if (set) { this.code.push([3, set]); return true; }
    if (c === "k" && (this.uni || this.names.length)) { var end = this.s.indexOf(">", this.i), nm = this.s.slice(this.i + 1, end); this.i = end + 1; for (var q = 0; q < this.names.length; q++) if (this.names[q][0] === nm) { this.code.push([11, this.names[q][1]]); return true; } this.bad("Invalid named capture referenced"); }
    if (c >= "1" && c <= "9") { var j = this.i, d = c; while (isDigit(__n.code(this.s + " ", j))) d += this.s.charAt(j++); if (+d <= this.total) { this.i = j; this.code.push([11, +d]); return true; } }
    this.i--; this.lit(this.escaped(false)); return true;
  },
  shorthand: function (c) {
    if (c === "d") return { neg: false, r: [48, 57], sub: [] }; if (c === "D") return { neg: true, r: [48, 57], sub: [] };
    if (c === "w") return { neg: false, r: [48, 57, 65, 90, 95, 95, 97, 122], sub: [] }; if (c === "W") return { neg: true, r: [48, 57, 65, 90, 95, 95, 97, 122], sub: [] };
    var sp = [9, 13, 32, 32, 160, 160, 0x1680, 0x1680, 0x2000, 0x200a, 0x2028, 0x2029, 0x202f, 0x202f, 0x205f, 0x205f, 0x3000, 0x3000, 0xfeff, 0xfeff];
    if (c === "s") return { neg: false, r: sp, sub: [] }; if (c === "S") return { neg: true, r: sp, sub: [] };
    if ((c === "p" || c === "P") && this.uni) { var end = this.s.indexOf("}", this.i), nm = this.s.slice(this.i + 1, end); this.i = end + 1; __n.trap("regular expression property \\p{" + nm + "}"); }
    return null;
  },
  escaped: function (inClass) {
    var c = this.s.charAt(this.i++), k;
    if (c === "n") return 10; if (c === "r") return 13; if (c === "t") return 9; if (c === "v") return 11; if (c === "f") return 12;
    if (c === "b" && inClass) return 8;
    if (c === "0" && !isDigit(__n.code(this.s + " ", this.i))) return 0;
    if (c >= "0" && c <= "7") { k = digitOf(__n.code(c, 0)); while (this.i < this.s.length && k < 32 && this.s.charAt(this.i) >= "0" && this.s.charAt(this.i) <= "7") k = k * 8 + +this.s.charAt(this.i++); return k; }
    if (c === "x") { k = this.hex(2); if (k >= 0) return k; return 120; }
    if (c === "u") {
      if (this.more("{") && this.uni) { var end = this.s.indexOf("}", this.i); k = parseInt(this.s.slice(this.i + 1, end), 16); this.i = end + 1; return k; }
      k = this.hex(4); if (k < 0) return 117;
      if (this.uni && k >= 0xd800 && k < 0xdc00 && this.s.charAt(this.i) === "\\" && this.s.charAt(this.i + 1) === "u") { var save = this.i; this.i += 2; var lo = this.hex(4); if (lo >= 0xdc00 && lo < 0xe000) return (k - 0xd800) * 1024 + lo - 0xdc00 + 65536; this.i = save; }
      return k;
    }
    if (c === "c") { k = __n.code(this.s + " ", this.i); if ((k >= 65 && k <= 90) || (k >= 97 && k <= 122)) { this.i++; return k % 32; } this.i--; return 92; }
    this.i--; return this.ch();
  },
  hex: function (n) { var k = 0; for (var j = 0; j < n; j++) { var d = this.i + j < this.s.length ? digitOf(__n.code(this.s, this.i + j)) : 99; if (d > 15) return -1; k = k * 16 + d; } this.i += n; return k; },
  cls: function () {
    var set = { neg: false, r: [], sub: [] }; if (this.more("^")) { set.neg = true; this.i++; }
    while (!this.more("]")) {
      if (this.i >= this.s.length) this.bad("Unterminated character class");
      var a = this.clsAtom(set); 
      if (this.more("-") && this.s.charAt(this.i + 1) !== "]" && this.i + 1 < this.s.length) { this.i++; var b = this.clsAtom(set); if (a < 0 || b < 0) { set.r.push(45, 45); if (a >= 0) set.r.push(a, a); if (b >= 0) set.r.push(b, b); } else { if (b < a) this.bad("Range out of order in character class"); set.r.push(a, b); } }
      else if (a >= 0) set.r.push(a, a);
    }
    this.i++; return set;
  },
  clsAtom: function (set) { if (this.more("\\")) { this.i++; var sh = this.shorthand(this.s.charAt(this.i)); if (sh) { this.i++; if (this.s.charAt(this.i - 1) !== "p" || true) set.sub.push(sh); return -1; } return this.escaped(true); } return this.ch(); }
};
// Whether the instructions, which start at `at`, can be passed without taking a character.
function nullable(body, at) {
  var seen = [], todo = [0];
  while (todo.length) {
    var pc = todo.pop(); if (pc >= body.length) return true;
    if (seen[pc]) continue;
    seen[pc] = true;
    var op = body[pc], k = op[0];
    if ((k >= 1 && k <= 3) || k === 99) continue;
    if (k === 4) todo.push(op[1] - at, op[2] - at); else if (k === 5) todo.push(op[1] - at); else if (k === 10) todo.push(op[3] - at); else if (k !== 15 || op[2] === 0) todo.push(pc + 1);
  }
  return false;
}
function moved(op, by) { var c = op[0]; if (c === 4) return [4, op[1] + by, op[2] + by]; if (c === 5) return [5, op[1] + by]; if (c === 10) return [10, op[1], op[2], op[3] + by, op[4]]; return op; }
function shift(code, from, to, at, by) { for (var i = from; i < to; i++) { var o = code[i]; if (o[0] === 4) { o[1] += by; o[2] += by; } else if (o[0] === 5) o[1] += by; else if (o[0] === 10) o[3] += by; } }
// How many units a look-behind can cover: tried from the shortest.
function widths(p, a, b) { return [a, b]; }
function foldChar(c) { if (c < 128) return c >= 65 && c <= 90 ? c + 32 : c; if (c > 65535) return c; var u = __n.upper(__n.fromCodes([c])); if (u.length !== 1) return c; var k = __n.code(u, 0); if (k < 128) return c; var l = __n.lower(u); return l.length === 1 ? __n.code(l, 0) : k; }
function inRanges(r, c) { for (var i = 0; i < r.length; i += 2) if (c >= r[i] && c <= r[i + 1]) return true; return false; }
function inSet(set, c, icase) {
  if (c < 128 && !icase) { // the answer for each letter of ASCII is kept
    if (set.known === undefined) set.known = [];
    var was = set.known[c]; if (was === undefined) { was = inWide(set, c, false); set.known[c] = was; }
    return was;
  }
  return inWide(set, c, icase);
}
function inWide(set, c, icase) {
  var hit = inRanges(set.r, c);
  if (!hit && icase) { var f = foldChar(c); hit = inRanges(set.r, f); if (!hit) { var u = __n.upper(__n.fromCodes([f])); hit = u.length === 1 && inRanges(set.r, __n.code(u, 0)); } }
  for (var i = 0; !hit && i < set.sub.length; i++) hit = inSet(set.sub[i], c, false);
  return hit !== set.neg;
}
function isWord(s, i) { if (i < 0 || i >= s.length) return false; var c = __n.code(s, i); return (c >= 48 && c <= 57) || (c >= 65 && c <= 90) || c === 95 || (c >= 97 && c <= 122); }
function isLine(c) { return c === 10 || c === 13 || c === 0x2028 || c === 0x2029; }
// Whether no character fits both items. Then a greedy repeat of the first before the second never has to give anything back.
function apart(p, a, b) {
  if (p.uni || p.icase || b === undefined) return false;
  if (b[0] !== 1 && b[0] !== 3) return false;
  var x = rangesOf(a), y = rangesOf(b);
  if (x === null || y === null) return false;
  for (var i = 0; i < x.length; i += 2) for (var j = 0; j < y.length; j += 2) if (x[i] <= y[j + 1] && y[j] <= x[i + 1]) return false;
  return true;
}
function rangesOf(op) { // the ranges of an item, or null
  if (op[0] === 1) return [op[1], op[1]];
  if (op[0] !== 3 || op[1].neg) return null;
  var r = op[1].r;
  for (var i = 0; i < op[1].sub.length; i++) { if (op[1].sub[i].neg || op[1].sub[i].sub.length) return null; r = r.concat(op[1].sub[i].r); }
  return r;
}
function onlyFirst(p) { // whether a match can start only at the start of the text
  var seen = [], todo = [0];
  if (p.multi) return false;
  while (todo.length) {
    var pc = todo.pop(), op = p.code[pc], k = op[0];
    if (seen[pc] || k === 7) continue;
    seen[pc] = true;
    if (k === 4) todo.push(op[1], op[2]); else if (k === 5) todo.push(op[1]); else if (k === 6 || k === 12 || k === 14) todo.push(pc + 1); else return false;
  }
  return true;
}
// Which of the first 128 characters a match can start with; null when it can be empty or starts in another way.
function startsOf(p) {
  var items = [], seen = [], todo = [0], i;
  while (todo.length) {
    var pc = todo.pop(), op = p.code[pc], k = op[0];
    if (seen[pc]) continue;
    seen[pc] = true;
    if (k >= 1 && k <= 3) items.push(op);
    else if (k === 4) todo.push(op[1], op[2]);
    else if (k === 5) todo.push(op[1]);
    else if (k === 6 || k === 12 || k === 14 || k === 7 || k === 9) todo.push(pc + 1);
    else if (k === 15) { items.push(op[1]); if (op[2] === 0) todo.push(pc + 1); }
    else if (k !== 99) return null;
  }
  var table = [];
  for (var c = 0; c < 128; c++) { var s = __n.fromCodes([c]), hit = false; for (i = 0; !hit && i < items.length; i++) hit = one(p, items[i], s, 0) > 0; table[c] = hit; }
  return table;
}
// Where a run of the item from i ends, at most `most` further. The run is kept, so starting inside it costs nothing.
function reach(p, op, s, i, most) {
  if (op[6] !== p.turn || i < op[7] || i > op[8]) { op[6] = p.turn; op[7] = i; op[8] = i; }
  var to = op[8], end = i + most; if (end > s.length) end = s.length;
  if (to >= end) return end;
  while (to < end && one(p, op[1], s, to)) to++;
  op[8] = to;
  return to;
}
// The number of units that a one-character item takes at i, or 0.
function one(p, op, s, i) {
  if (i >= s.length) return 0;
  var c = p.uni ? codePoint(s, i) : __n.code(s, i), w = c > 65535 ? 2 : 1, k = op[0];
  if (k === 1) return (p.icase ? foldChar(c) : c) === op[1] ? w : 0;
  if (k === 2) return p.dotAll || !isLine(c) ? w : 0;
  return inSet(op[1], c, p.icase) ? w : 0;
}
function run(p, pc, s, i, caps, goal) {
  // `own`: nothing on the stack refers to this list of captures, so it can be changed in place
  var code = p.code, stack = pc === 0 ? p.spare : [], top = 0, own = pc === 0, quick = !p.uni && !p.icase, op, w, n, j;
  for (;;) {
    op = code[pc];
    var ok = true;
    switch (op[0]) {
      case 0: caps[1] = i; return caps;
      case 99: ok = false; break;
      case 16: if (goal < 0 || i === goal) return caps; ok = false; break;
      case 1: if (quick) { if (i < s.length && __n.code(s, i) === op[1]) { i++; pc++; } else ok = false; break; }
      case 2: case 3: w = one(p, op, s, i); if (w) { i += w; pc++; } else ok = false; break;
      case 4:
        if (quick) { n = code[op[1]]; if (n[0] === 1 && (i >= s.length || __n.code(s, i) !== n[1])) { pc = op[2]; break; } }
        stack[top] = op[2]; stack[top + 1] = i; stack[top + 2] = caps; stack[top + 3] = 0; top += 4; own = false; pc = op[1]; break;
      case 5: pc = op[1]; break;
      case 6: if (!own) { caps = __n.slice(caps, 0, caps.length); own = true; } caps[op[1]] = i; pc++; break;
      case 7: if (i === 0 || (p.multi && isLine(__n.code(s, i - 1)))) pc++; else ok = false; break;
      case 8: if (i === s.length || (p.multi && isLine(__n.code(s, i)))) pc++; else ok = false; break;
      case 9: if ((isWord(s, i - 1) !== isWord(s, i)) !== op[1]) pc++; else ok = false; break;
      case 10: {
        var r = null;
        if (op[1]) r = run(p, pc + 1, s, i, caps, -1);
        else for (j = i; j >= 0 && r === null; j--) r = run(p, pc + 1, s, j, caps, i);
        if ((r !== null) !== op[2]) { if (r !== null) { caps = r; own = false; } pc = op[3]; } else ok = false;
        break;
      }
      case 11: {
        var a = caps[2 * op[1]], b = caps[2 * op[1] + 1];
        if (a === undefined || b === undefined) { pc++; break; }
        var t = __n.sub(s, a, b), u = i + t.length <= s.length ? __n.sub(s, i, i + t.length) : null;
        if (u === t || (p.icase && u !== null && __n.lower(u) === __n.lower(t))) { i += t.length; pc++; } else ok = false;
        break;
      }
      case 12: if (!own) { caps = __n.slice(caps, 0, caps.length); own = true; } caps[op[1]] = i; pc++; break;
      case 13: if (caps[op[1]] === i) ok = false; else pc++; break;
      case 14: if (!own) { caps = __n.slice(caps, 0, caps.length); own = true; } for (j = op[1]; j < op[2]; j++) caps[j] = undefined; pc++; break;
      case 15: {
        if (!p.uni && !op[4] && op[3] > 8) {
          j = reach(p, op, s, i, op[3]);
          if (j - i < op[2]) { ok = false; break; }
          if (!op[5] && j > i + op[2]) { stack[top] = pc + 1; stack[top + 1] = j; stack[top + 2] = caps; stack[top + 3] = i + op[2] + 1; top += 4; own = false; }
          i = j; pc++; break;
        }
        n = 0; j = i;
        while (n < op[2]) { w = one(p, op[1], s, j); if (!w) break; j += w; n++; }
        if (n < op[2]) { ok = false; break; }
        if (op[4]) { if (n < op[3]) { stack[top] = -pc - 1; stack[top + 1] = j; stack[top + 2] = caps; stack[top + 3] = n; top += 4; own = false; } i = j; pc++; break; }
        var min = j;
        while (n < op[3]) { w = one(p, op[1], s, j); if (!w) break; j += w; n++; }
        if (j > min) { stack[top] = pc + 1; stack[top + 1] = j; stack[top + 2] = caps; stack[top + 3] = min + 1; top += 4; own = false; }
        i = j; pc++; break;
      }
    }
    if (ok) continue;
    if (!top) return null;
    pc = stack[top - 4]; i = stack[top - 3]; caps = stack[top - 2]; own = false; var extra = stack[top - 1];
    if (pc < 0) { // one more item of a lazy repeat
      op = code[-pc - 1]; w = one(p, op[1], s, i);
      if (!w) { top -= 4; pc = p.fail; }
      else { i += w; if (extra + 1 < op[3]) { stack[top - 3] = i; stack[top - 1] = extra + 1; } else top -= 4; pc = -pc; }
    } else if (extra > 0) { // one item less of a greedy repeat
      i--; if (p.uni && i > 0 && i >= extra) { var lo = __n.code(s, i), hi = __n.code(s, i - 1); if (lo >= 0xdc00 && lo < 0xe000 && hi >= 0xd800 && hi < 0xdc00) i--; }
      if (i > extra - 1) stack[top - 3] = i; else top -= 4;
    } else top -= 4;
  }
}
function unitsAt(p, s, i) { return p.uni && i < s.length && codePoint(s, i) > 65535 ? 2 : 1; }
function matchAt(p, s, from, sticky) {
  var first = p.code[0], i, starts = null;
  if (p.last !== s) p.turn++;
  p.last = s; // also when it is equal: comparing a text with itself is quick
  if (!sticky && s.length - from > 40) { if (p.starts === undefined) p.starts = startsOf(p); starts = p.starts; }
  if (p.first && from > 0) return null;
  for (i = from; i <= s.length; i++) {
    if (starts !== null) {
      while (i < s.length) { var c = __n.code(s, i); if (c > 127 || starts[c]) break; i++; }
      if (i >= s.length) return null;
    }
    if (!sticky && first[0] === 1 && !p.icase && first[1] < 65536) { i = __n.index(s, __n.fromCodes([first[1]]), i); if (i < 0) return null; }
    var caps = __n.slice(p.blank, 0, p.size); caps[0] = i;
    var r = run(p, 0, s, i, caps, -1);
    if (r !== null) return r;
    if (sticky || p.first) return null;
  }
  return null;
}
var compiled = __n.map();
function RegExp(p, f) {
  var isR = isObj(p) && __n.cls(p) === "RegExp";
  if (isR && f === undefined && !(this instanceof RegExp)) return p;
  var src = isR ? p.source : p === undefined ? "(?:)" : text(p), flags = f === undefined ? (isR ? p.flags : "") : text(f);
  if (src === "") src = "(?:)";
  for (var i = 0; i < flags.length; i++) if ("dgimsuvy".indexOf(flags.charAt(i)) < 0 || flags.indexOf(flags.charAt(i), i + 1) >= 0) fail(SyntaxError, "Invalid flags supplied to RegExp constructor '" + flags + "'");
  var k = flags + "/" + src, c = __n.mapGet(compiled, k);
  if (c === undefined) { c = new Pattern(src, flags); __n.mapSet(compiled, k, c); }
  var o = isObj(this) && this instanceof RegExp ? this : __n.objNew(RegExp.prototype);
  __n.setCls(o, "RegExp"); __n.setSlot(o, c);
  hidden(o, "__src", src); hidden(o, "__flags", flags); __n.define(o, "lastIndex", 0, 1);
  return o;
}
__n.intrinsic("regexp", function (s, f) { return new RegExp(s, f); });
getter(RegExp.prototype, "source", function () { return this === RegExp.prototype ? "(?:)" : escapeSlash(this.__src); });
function escapeSlash(s) { var r = "", c = false; for (var i = 0; i < s.length; i++) { var ch = s.charAt(i); if (ch === "\\") { r += ch + s.charAt(++i); continue; } if (ch === "[") c = true; else if (ch === "]") c = false; r += ch === "/" && !c ? "\\/" : ch === "\n" ? "\\n" : ch; } return r; }
getter(RegExp.prototype, "flags", function () { var r = "", a = "dgimsuvy"; for (var i = 0; i < a.length; i++) if (this.__flags.indexOf(a.charAt(i)) >= 0) r += a.charAt(i); return r; });
(function (t) { for (var k in t) (function (c, n) { getter(RegExp.prototype, n, function () { return this.__flags === undefined ? undefined : this.__flags.indexOf(c) >= 0; }); })(k, t[k]); })({ g: "global", i: "ignoreCase", m: "multiline", s: "dotAll", u: "unicode", y: "sticky", d: "hasIndices", v: "unicodeSets" });
function result(p, s, r, want) {
  var n = p.total + 1, m = __n.slice(p.blank, 0, n);
  for (var i = 0; i < n; i++) m[i] = r[2 * i] === undefined || r[2 * i + 1] === undefined ? undefined : __n.sub(s, r[2 * i], r[2 * i + 1]);
  m.index = r[0]; m.input = s; m.groups = undefined;
  if (p.names.length) { m.groups = __n.objNew(null); for (i = 0; i < p.names.length; i++) if (m[p.names[i][1]] !== undefined || !(p.names[i][0] in m.groups)) m.groups[p.names[i][0]] = m[p.names[i][1]]; }
  if (want) { m.indices = []; for (i = 0; i < n; i++) m.indices[i] = m[i] === undefined ? undefined : [r[2 * i], r[2 * i + 1]]; }
  return m;
}
function exec(re, s) {
  var g = re.__flags.indexOf("g") >= 0, y = re.__flags.indexOf("y") >= 0, from = g || y ? toInt(re.lastIndex) : 0;
  if (from < 0) from = 0;
  if (from > s.length) { re.lastIndex = 0; return null; }
  var p = __n.slot(re), r = matchAt(p, s, from, y);
  if (r === null) { if (g || y) re.lastIndex = 0; return null; }
  if (g || y) re.lastIndex = r[1];
  return result(p, s, r, re.__flags.indexOf("d") >= 0);
}
// After an empty match the search goes on one character further, which can be two units.
function stepOver(re, s) { var i = toInt(re.lastIndex), u = re.__flags.indexOf("u") >= 0 || re.__flags.indexOf("v") >= 0; re.lastIndex = i + (u && i < s.length && codePoint(s, i) > 65535 ? 2 : 1); }
function allMatches(re, s) { var r = [], m; re.lastIndex = 0; while ((m = exec(re, s)) !== null) { r.push(m); if (m[0] === "") stepOver(re, s); } return r; }
methods(RegExp.prototype, {
  exec: function (s) { return exec(this, text(s)); },
  test: function test(s) { return exec(this, text(s)) !== null; },
  toString: function toString() { return "/" + this.source + "/" + this.flags; },
  compile: function compile() { return this; }
});
method(RegExp, Symbol.match, function (s) { s = text(s); if (!this.global) return exec(this, s); var a = allMatches(this, s); if (!a.length) return null; for (var i = 0; i < a.length; i++) a[i] = a[i][0]; return a; });
var MatchIter = iterKind("RegExp String Iterator", function (f) { return f(); });
method(RegExp, Symbol.matchAll, function (s) { var re = new RegExp(this, this.flags), done = false; s = text(s); re.lastIndex = this.lastIndex; return newIter(MatchIter, function () { var m = done ? null : exec(re, s); if (m === null) { done = true; return { value: undefined, done: true }; } if (m[0] === "") stepOver(re, s); return { value: m, done: false }; }); });
method(RegExp, Symbol.replace, function (s, by) {
  s = text(s); var fn = typeof by === "function"; if (!fn) by = text(by);
  var ms = this.global ? allMatches(this, s) : [], out = [], at = 0;
  if (!this.global) { var m1 = exec(this, s); if (m1 !== null) ms.push(m1); }
  for (var i = 0; i < ms.length; i++) {
    var m = ms[i]; out.push(__n.sub(s, at, m.index));
    if (fn) { var args = __n.slice(m, 0, m.length); args.push(m.index, s); if (m.groups !== undefined) args.push(m.groups); out.push(text(__n.apply(by, undefined, args))); } else out.push(expand(by, s, m.index, m, m.groups));
    at = m.index + m[0].length;
  }
  out.push(__n.sub(s, at, s.length)); return __n.join(out, "");
});
method(RegExp, Symbol.split, function (s, limit) {
  s = text(s); var p = __n.slot(this), n = limit === undefined ? 4294967295 : limit >>> 0, r = [], at = 0, i = 0;
  if (!n) return r;
  if (s === "") return matchAt(p, s, 0, true) === null ? [s] : r;
  while (i < s.length) {
    var m = matchAt(p, s, i, false);
    if (m === null || m[0] >= s.length) break;
    if (m[1] === at || (m[1] === m[0] && m[0] === at)) { i = i > m[0] ? i : m[0]; i += unitsAt(p, s, i); continue; }
    r.push(__n.sub(s, at, m[0])); if (r.length === n) return r;
    var c = result(p, s, m, false); for (var j = 1; j < c.length; j++) { r.push(c[j]); if (r.length === n) return r; }
    at = m[1]; i = m[1] > m[0] ? m[1] : m[1] + unitsAt(p, s, m[1]);
  }
  r.push(__n.sub(s, at, s.length)); return r;
});
method(RegExp, Symbol.search, function (s) { var m = matchAt(__n.slot(this), text(s), 0, false); return m === null ? -1 : m[0]; });
hidden(RegExp, "escape", function (s) { return s.replace(/[\\^$.*+?()[\]{}|\/]/g, "\\$&"); });

/* ---- Map, Set and the weak ones (which keep their keys here) ---- */
function mapOf(o, name) { var m = isObj(o) ? __n.slot(o) : undefined; if (m === undefined) fail(TypeError, "Method " + name + " called on incompatible receiver " + show(o)); return m; }
function Map(it) { if (!(isObj(this) && this instanceof Map)) fail(TypeError, "Constructor Map requires 'new'"); __n.setCls(this, "Map"); __n.setSlot(this, __n.map()); if (it !== undefined && it !== null) { var self = this; each(it, function (e) { if (!isObj(e)) fail(TypeError, "Iterator value " + text(e) + " is not an entry object"); self.set(e[0], e[1]); }); } }
function Set(it) { if (!(isObj(this) && this instanceof Set)) fail(TypeError, "Constructor Set requires 'new'"); __n.setCls(this, "Set"); __n.setSlot(this, __n.map()); if (it !== undefined && it !== null) { var self = this; each(it, function (e) { self.add(e); }); } }
function WeakMap(it) { __n.setCls(this, "WeakMap"); __n.setSlot(this, __n.map()); if (it) { var self = this; each(it, function (e) { self.set(e[0], e[1]); }); } }
function WeakSet(it) { __n.setCls(this, "WeakSet"); __n.setSlot(this, __n.map()); if (it) { var self = this; each(it, function (e) { self.add(e); }); } }
function weakKey(k) { if (!isObj(k) && typeof k !== "symbol") fail(TypeError, "Invalid value used " + "as weak map key"); return k; }
function WeakRef(v) { __n.setSlot(this, v); }
hidden(WeakRef.prototype, "deref", function deref() { return __n.slot(this); }); tag(WeakRef, "WeakRef");
function FinalizationRegistry(f) {} methods(FinalizationRegistry.prototype, { register: function register() {}, unregister: function unregister() {} }); tag(FinalizationRegistry, "FinalizationRegistry");
var WalkIter = { Map: iterKind("Map Iterator", walkNext), Set: iterKind("Set Iterator", walkNext) };
function walkNext(s) { while (s.m !== undefined && s.i < __n.mapEnd(s.m)) { var i = s.i++; if (__n.mapLive(s.m, i)) { var k = __n.mapKey(s.m, i); return { value: s.k === 1 ? k : s.k === 0 ? __n.mapVal(s.m, i) : [k, __n.mapVal(s.m, i)], done: false }; } } s.m = undefined; return { value: undefined, done: true }; }
function walk(o, kind, name) { return newIter(WalkIter[name], { m: mapOf(o, name), i: 0, k: kind }); }
var mapEntries = function entries() { return walk(this, 2, "Map"); }, setValues = function values() { return walk(this, 1, "Set"); };
function forEachIn(f, self) { callable(f); var m = mapOf(this, "forEach"); for (var i = 0; i < __n.mapEnd(m); i++) if (__n.mapLive(m, i)) __n.apply(f, self, [__n.mapVal(m, i), __n.mapKey(m, i), this]); }
methods(Map.prototype, {
  get: function (k) { return __n.mapGet(mapOf(this, "Map.prototype.get"), k); }, set: function (k, v) { __n.mapSet(mapOf(this, "Map.prototype.set"), k, v); return this; },
  has: function (k) { return __n.mapIdx(mapOf(this, "Map.prototype.has"), k) >= 0; }, "delete": function (k) { return __n.mapDel(mapOf(this, "Map.prototype.delete"), k); }, clear: function clear() { __n.mapClear(mapOf(this, "Map.prototype.clear")); },
  forEach: forEachIn, entries: mapEntries, keys: function keys() { return walk(this, 1, "Map"); }, values: function values() { return walk(this, 0, "Map"); }
});
hidden(Map, "groupBy", function groupBy(it, f) { var r = new Map(), i = 0; each(it, function (v) { var k = f(v, i++); if (r.has(k)) r.get(k).push(v); else r.set(k, [v]); }); return r; });
methods(Set.prototype, {
  add: function (k) { __n.mapSet(mapOf(this, "Set.prototype.add"), k, k); return this; }, has: function (k) { return __n.mapIdx(mapOf(this, "Set.prototype.has"), k) >= 0; }, "delete": function (k) { return __n.mapDel(mapOf(this, "Set.prototype.delete"), k); }, clear: function clear() { __n.mapClear(mapOf(this, "Set.prototype.clear")); },
  forEach: forEachIn, entries: function entries() { return walk(this, 2, "Set"); }, keys: setValues, values: setValues,
  union: function union(o) { var r = new Set(this); o.forEach(function (v, k) { r.add(k); }); return r; }, intersection: function intersection(o) { var r = new Set(); this.forEach(function (v) { if (o.has(v)) r.add(v); }); return r; },
  difference: function difference(o) { var r = new Set(); this.forEach(function (v) { if (!o.has(v)) r.add(v); }); return r; }, symmetricDifference: function symmetricDifference(o) { var r = new Set(this); o.forEach(function (v, k) { if (r.has(k)) r["delete"](k); else r.add(k); }); return r; },
  isSubsetOf: function isSubsetOf(o) { var r = true; this.forEach(function (v) { if (!o.has(v)) r = false; }); return r; }, isSupersetOf: function isSupersetOf(o) { var r = true, s = this; o.forEach(function (v, k) { if (!s.has(k)) r = false; }); return r; }, isDisjointFrom: function isDisjointFrom(o) { var r = true; this.forEach(function (v) { if (o.has(v)) r = false; }); return r; }
});
[Map, Set].length; getter(Map.prototype, "size", function () { return __n.mapSize(mapOf(this, "get Map.prototype.size")); }); getter(Set.prototype, "size", function () { return __n.mapSize(mapOf(this, "get Set.prototype.size")); });
method(Map, ITER, mapEntries); method(Set, ITER, setValues); tag(Map, "Map"); tag(Set, "Set"); tag(WeakMap, "WeakMap"); tag(WeakSet, "WeakSet");
methods(WeakMap.prototype, { get: function (k) { return __n.mapGet(mapOf(this, "WeakMap.prototype.get"), k); }, set: function (k, v) { __n.mapSet(mapOf(this, "WeakMap.prototype.set"), weakKey(k), v); return this; }, has: function (k) { return __n.mapIdx(mapOf(this, "WeakMap.prototype.has"), k) >= 0; }, "delete": function (k) { return __n.mapDel(mapOf(this, "WeakMap.prototype.delete"), k); } });
methods(WeakSet.prototype, { add: function (k) { __n.mapSet(mapOf(this, "WeakSet.prototype.add"), weakKey(k), true); return this; }, has: function (k) { return __n.mapIdx(mapOf(this, "WeakSet.prototype.has"), k) >= 0; }, "delete": function (k) { return __n.mapDel(mapOf(this, "WeakSet.prototype.delete"), k); } });

/* ---- Promise, microtasks and timers ---- */
var micro = [], microAt = 0, timers = [], timerId = 0, clock = 0;
var ticks = []; // process.nextTick: all of them run before the next promise job
function queueMicrotask(f) { micro.push(callable(f)); }
function Promise(f) {
  if (!(isObj(this) && this instanceof Promise)) fail(TypeError, "Promise constructor cannot be invoked without 'new'");
  callable(f, "Promise resolver " + show(f));
  var p = this; __n.setCls(p, "Promise"); __n.setSlot(p, { s: 0, v: undefined, w: [], h: false });
  var r = settlers(p);
  try { f(r[0], r[1]); } catch (e) { r[1](e); }
}
function settlers(p) {
  var done = false;
  return [function (v) { if (!done) { done = true; resolveP(p, v); } }, function (e) { if (!done) { done = true; settle(p, 2, e); } }];
}
var rejected = [];
function settle(p, s, v) { var d = __n.slot(p); d.s = s; d.v = v; var w = d.w; d.w = undefined; if (s === 2 && !d.h) rejected.push(p); for (var i = 0; i < w.length; i++) schedule(w[i], s, v); }
function resolveP(p, v) {
  if (v === p) return settle(p, 2, new TypeError("Chaining cycle detected for promise #<Promise>"));
  if (!isObj(v)) return settle(p, 1, v);
  var then;
  try { then = v.then; } catch (e) { return settle(p, 2, e); }
  if (typeof then !== "function") return settle(p, 1, v);
  micro.push(function () { var r = settlers(p); try { __n.apply(then, v, [r[0], r[1]]); } catch (e) { r[1](e); } });
}
function schedule(w, s, v) {
  micro.push(function () {
    var f = s === 1 ? w[0] : w[1];
    if (typeof f !== "function") { if (w[2]) (s === 1 ? w[2][0] : w[2][1])(v); return; }
    var r; try { r = f(v); } catch (e) { if (w[2]) w[2][1](e); return; }
    if (w[2]) w[2][0](r);
  });
}
function thenP(p, a, b, next) { var d = __n.slot(p), w = [a, b, next]; d.h = true; if (d.s === 0) d.w.push(w); else schedule(w, d.s, d.v); }
function newPromise(C) { var r, j, p = new C(function (a, b) { r = a; j = b; }); return [p, r, j]; }
methods(Promise.prototype, {
  then: function then(a, b) { var C = this.constructor, c = newPromise(typeof C === "function" ? C : Promise); thenP(this, a, b, [c[1], c[2]]); return c[0]; },
  "catch": function (f) { return this.then(undefined, f); },
  "finally": function (f) { if (typeof f !== "function") return this.then(f, f); return this.then(function (v) { return Promise.resolve(f()).then(function () { return v; }); }, function (e) { return Promise.resolve(f()).then(function () { throw e; }); }); }
});
tag(Promise, "Promise");
function gather(it, C, onValue, onError, finish) {
  var c = newPromise(C), left = 1, i = 0;
  try {
    each(it, function (v) { var k = i++; left++; C.resolve(v).then(function (x) { if (onValue) onValue(k, x, c); if (--left === 0 && finish) finish(c); }, onError ? function (e) { onError(k, e, c); if (--left === 0 && finish) finish(c); } : c[2]); });
  } catch (e) { c[2](e); return c[0]; }
  if (--left === 0 && finish) finish(c);
  return c[0];
}
methods(Promise, {
  resolve: function (v) { if (isObj(v) && v instanceof Promise && v.constructor === this) return v; var c = newPromise(this === undefined ? Promise : this); c[1](v); return c[0]; },
  reject: function (e) { var c = newPromise(this === undefined ? Promise : this); c[2](e); return c[0]; },
  all: function all(it) { var r = []; return gather(it, this, function (k, v) { r[k] = v; }, null, function (c) { c[1](r); }); },
  allSettled: function allSettled(it) { var r = []; return gather(it, this, function (k, v) { r[k] = { status: "fulfilled", value: v }; }, function (k, e) { r[k] = { status: "rejected", reason: e }; }, function (c) { c[1](r); }); },
  any: function any(it) { var r = []; return gather(it, this, function (k, v, c) { c[1](v); }, function (k, e) { r[k] = e; }, function (c) { c[2](new AggregateError(r, "All promises were rejected")); }); },
  race: function race(it) { return gather(it, this, function (k, v, c) { c[1](v); }, function (k, e, c) { c[2](e); }, null); },
  withResolvers: function withResolvers() { var c = newPromise(this); return { promise: c[0], resolve: c[1], reject: c[2] }; }
});
__n.defineAcc(Promise, Symbol.species, getSelf, undefined, 4);
function Timeout(id) { hidden(this, "id", id); hidden(this, "ref_", true); }
methods(Timeout.prototype, { ref: function ref() { this.ref_ = true; return this; }, unref: function unref() { this.ref_ = false; return this; }, hasRef: function hasRef() { return this.ref_; }, refresh: function refresh() { return this; } });
__n.define(Timeout.prototype, Symbol.toPrimitive, function () { return this.id; }, 5);
function addTimer(f, ms, args, every) { callable(f, "The \"callback\" argument"); ms = +ms; if (!(ms >= 1)) ms = 1; var t = new Timeout(++timerId); timers.push({ at: __n.perf() + ms, n: timerId, f: f, a: args, every: every ? ms : 0, t: t }); return t; }
function setTimeout(f, ms) { return addTimer(f, ms, __n.slice(arguments, 2, arguments.length), false); }
function setInterval(f, ms) { return addTimer(f, ms, __n.slice(arguments, 2, arguments.length), true); }
function setImmediate(f) { var t = addTimer(f, 1, __n.slice(arguments, 1, arguments.length), false); timers[timers.length - 1].at = 0; return t; }
function clearTimer(t) { if (t === undefined || t === null) return; var id = +t; for (var i = 0; i < timers.length; i++) if (timers[i].n === id) { timers.splice(i, 1); return; } }
function drain() {
  while (ticks.length || microAt < micro.length) { while (ticks.length) ticks.shift()(); if (microAt >= micro.length) break; do { var f = micro[microAt++]; if (microAt > 1000) { micro.splice(0, microAt); microAt = 0; } f(); } while (microAt < micro.length); }
  for (var i = 0; i < rejected.length; i++) if (!__n.slot(rejected[i]).h) { var e = __n.slot(rejected[i]).v; rejected = []; throw e; }
  rejected = [];
}
var handlers = {};
function runLoop() {
  drain();
  for (;;) {
    var best = -1, live = false;
    for (var i = 0; i < timers.length; i++) { if (timers[i].t.ref_) live = true; if (best < 0 || timers[i].at < timers[best].at) best = i; }
    if (!live) break;
    var t = timers[best], wait = t.at - __n.perf();
    if (wait > 0) __n.sleep(wait);
    if (t.every) t.at = __n.perf() + t.every; else timers.splice(best, 1);
    __n.apply(t.f, t.t, t.a); drain();
  }
}

/* ---- JSON ---- */
function quoteJson(s) {
  var r = [], at = 0;
  for (var i = 0; i < s.length; i++) {
    var c = __n.code(s, i), e = null;
    if (c === 34) e = '\\"'; else if (c === 92) e = "\\\\"; else if (c < 32) e = c === 10 ? "\\n" : c === 13 ? "\\r" : c === 9 ? "\\t" : c === 8 ? "\\b" : c === 12 ? "\\f" : "\\u" + pad(radix(c, 16), 4, "0", true);
    else if (c >= 0xd800 && c < 0xe000) { if (codePoint(s, i) > 65535) i++; else e = "\\u" + radix(c, 16); }
    if (e !== null) { r.push(__n.sub(s, at, i), e); at = i + 1; }
  }
  if (!r.length) return '"' + s + '"';
  r.push(__n.sub(s, at, s.length)); return '"' + __n.join(r, "") + '"';
}
var JSON = {
  stringify: function stringify(v, f, sp) {
    var gap = "", allow = null, path = [];
    if (isObj(sp)) sp = __n.cls(sp) === "Number" ? +sp : text(sp);
    if (typeof sp === "number") gap = repeat(" ", Math.max(0, Math.min(10, toInt(sp)))); else if (typeof sp === "string") gap = sp.slice(0, 10);
    if (Array.isArray(f)) { allow = []; for (var i = 0; i < f.length; i++) if (typeof f[i] === "string" || typeof f[i] === "number") allow.push("" + f[i]); }
    function go(holder, k, v, ind) {
      if ((isObj(v) || typeof v === "bigint") && typeof v.toJSON === "function") v = v.toJSON(k);
      if (typeof f === "function") v = __n.apply(f, holder, [k, v]);
      if (isObj(v)) { var c = __n.cls(v); if (c === "Number") v = +v; else if (c === "String") v = text(v); else if (c === "Boolean") v = __n.slot(v); }
      if (v === null) return "null"; if (v === true) return "true"; if (v === false) return "false";
      if (typeof v === "string") return quoteJson(v);
      if (typeof v === "number") return finite(v) ? "" + v : "null";
      if (typeof v === "bigint") fail(TypeError, "Do not know how to serialize a BigInt");
      if (!isObj(v) || typeof v === "function") return undefined;
      for (var j = 0; j < path.length; j++) if (path[j] === v) fail(TypeError, "Converting circular structure to JSON\n    --> starting at object with constructor '" + ctorName(v) + "'\n    --- property '" + k + "' closes the circle");
      path.push(v);
      var deeper = ind + gap, parts = [], r;
      if (Array.isArray(v)) {
        for (j = 0; j < v.length; j++) { r = go(v, "" + j, v[j], deeper); parts.push(r === undefined ? "null" : r); }
        r = !parts.length ? "[]" : gap ? "[\n" + deeper + parts.join(",\n" + deeper) + "\n" + ind + "]" : "[" + __n.join(parts, ",") + "]";
      } else {
        var ks = allow || ownKeys(v, 0);
        for (j = 0; j < ks.length; j++) { r = go(v, ks[j], v[ks[j]], deeper); if (r !== undefined) parts.push(quoteJson(ks[j]) + (gap ? ": " : ":") + r); }
        r = !parts.length ? "{}" : gap ? "{\n" + deeper + parts.join(",\n" + deeper) + "\n" + ind + "}" : "{" + __n.join(parts, ",") + "}";
      }
      path.pop(); return r;
    }
    return go({ "": v }, "", v, "");
  },
  parse: function parse(s, f) {
    s = text(s); var i = 0, n = s.length;
    function bad() { if (i >= n) fail(SyntaxError, n === 0 ? "Unexpected end of JSON input" : "Unexpected end of JSON input"); var part = n > 40 ? (i > 10 ? "..." : "") + '"' + s.slice(Math.max(0, i - 10), i + 10) + '"' + (i + 10 < n ? "..." : "") : '"' + s + '"'; if (n > 40) part = (i > 10 ? "..." : "") + '"' + s.slice(Math.max(0, i - 10), i + 10) + '"' + (i + 10 < n ? "... " : " "); else part += " "; fail(SyntaxError, "Unexpected token '" + s.charAt(i) + "', " + part + "is not valid JSON"); }
    function ws() { while (i < n) { var c = __n.code(s, i); if (c === 32 || c === 10 || c === 13 || c === 9) i++; else break; } }
    function string() {
      var r = [], at = ++i;
      for (;;) {
        if (i >= n) fail(SyntaxError, "Unterminated string in JSON at position " + i + " (line 1 column " + (i + 1) + ")");
        var c = __n.code(s, i);
        if (c === 34) { r.push(__n.sub(s, at, i)); i++; return r.length === 1 ? r[0] : __n.join(r, ""); }
        if (c < 32) fail(SyntaxError, "Bad control character in string literal in JSON at position " + i + " (line 1 column " + (i + 1) + ")");
        if (c === 92) {
          r.push(__n.sub(s, at, i)); var d = s.charAt(i + 1), k = '"\\/bfnrt'.indexOf(d);
          if (d !== "" && k >= 0) { r.push('"\\/\b\f\n\r\t'.charAt(k)); i += 2; }
          else if (d === "u") { var h = 0; for (var q = 2; q < 6; q++) { var g = i + q < n ? digitOf(__n.code(s, i + q)) : 99; if (g > 15) fail(SyntaxError, "Bad Unicode escape in JSON at position " + (i + q)); h = h * 16 + g; } r.push(__n.fromCodes([h])); i += 6; }
          else fail(SyntaxError, "Bad escaped character in JSON at position " + (i + 1) + " (line 1 column " + (i + 2) + ")");
          at = i;
        } else i++;
      }
    }
    function value() {
      ws(); if (i >= n) bad();
      var c = s.charAt(i), r;
      if (c === '"') return string();
      if (c === "{") {
        r = {}; i++; ws(); if (s.charAt(i) === "}") { i++; return r; }
        for (;;) { ws(); if (s.charAt(i) !== '"') { if (i < n) fail(SyntaxError, "Expected " + (ownKeys(r, 0).length ? "double-quoted property name" : "property name or '}'") + " in JSON at position " + i + " (line 1 column " + (i + 1) + ")"); bad(); } var k = string(); ws(); if (s.charAt(i) !== ":") { if (i < n) fail(SyntaxError, "Expected ':' after property name in JSON at position " + i + " (line 1 column " + (i + 1) + ")"); bad(); } i++; __n.define(r, k, value(), 7); ws(); if (s.charAt(i) === ",") { i++; continue; } if (s.charAt(i) === "}") { i++; return r; } if (i < n) fail(SyntaxError, "Expected ',' or '}' after property value in JSON at position " + i + " (line 1 column " + (i + 1) + ")"); bad(); }
      }
      if (c === "[") { r = []; i++; ws(); if (s.charAt(i) === "]") { i++; return r; } for (;;) { r.push(value()); ws(); if (s.charAt(i) === ",") { i++; continue; } if (s.charAt(i) === "]") { i++; return r; } if (i < n) fail(SyntaxError, "Expected ',' or ']' after array element in JSON at position " + i + " (line 1 column " + (i + 1) + ")"); bad(); } }
      if (s.slice(i, i + 4) === "true") { i += 4; return true; } if (s.slice(i, i + 5) === "false") { i += 5; return false; } if (s.slice(i, i + 4) === "null") { i += 4; return null; }
      var a = i; if (c === "-") i++;
      if (!isDigit(__n.code(s + " ", i))) bad();
      if (s.charAt(i) === "0") i++; else while (i < n && isDigit(__n.code(s, i))) i++;
      if (s.charAt(i) === ".") { i++; if (!isDigit(__n.code(s + " ", i))) bad(); while (i < n && isDigit(__n.code(s, i))) i++; }
      if (s.charAt(i) === "e" || s.charAt(i) === "E") { i++; if (s.charAt(i) === "+" || s.charAt(i) === "-") i++; if (!isDigit(__n.code(s + " ", i))) bad(); while (i < n && isDigit(__n.code(s, i))) i++; }
      return +__n.sub(s, a, i);
    }
    var v = value(); ws(); if (i < n) fail(SyntaxError, "Unexpected non-whitespace character after JSON at position " + i + " (line 1 column " + (i + 1) + ")");
    if (typeof f !== "function") return v;
    function revive(h, k) { var v = h[k]; if (isObj(v)) { var ks = ownKeys(v, 0); for (var j = 0; j < ks.length; j++) { var x = revive(v, ks[j]); if (x === undefined) delete v[ks[j]]; else v[ks[j]] = x; } } return __n.apply(f, h, [k, v]); }
    return revive({ "": v }, "");
  }
};
__n.define(JSON, TAG, "JSON", 4);

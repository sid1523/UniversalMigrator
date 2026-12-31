"use strict";
/* ES5 JavaScript to a small statement tree that every backend can print.
 *
 * TypeScript lowers the source to ES5 first (classes, async, generators, destructuring, modules), so what arrives
 * here has functions, `var`, objects and structured control flow only. Expressions with an effect become temporaries
 * in evaluation order, functions are lifted to the top level, and a variable that an inner function uses is a cell. */

const undef = { k: "undef" }, nul = { k: "null" };
const num = (v) => ({ k: "num", v }), str = (v) => ({ k: "str", v }), bool = (v) => ({ k: "bool", v });
const op = (name, ...a) => ({ k: "op", op: name, a });

class LowerError extends Error {}

function createLowerer(ts, unit) {
  const K = ts.SyntaxKind;
  const isFn = (n) => ts.isFunctionLike(n) && n.kind !== K.CallSignature;
  const functions = [];
  const traps = unit.traps;
  let serial = 0;

  const assignCache = new Map();
  function assigns(n) {
    if (isFn(n)) return false;
    let r = assignCache.get(n);
    if (r !== undefined) return r;
    r = (ts.isBinaryExpression(n) && n.operatorToken.kind >= K.FirstAssignment && n.operatorToken.kind <= K.LastAssignment)
      || ((ts.isPrefixUnaryExpression(n) || ts.isPostfixUnaryExpression(n)) && (n.operator === K.PlusPlusToken || n.operator === K.MinusMinusToken))
      || !!ts.forEachChild(n, (c) => assigns(c) || undefined);
    assignCache.set(n, r);
    return r;
  }

  class Scope {
    constructor(node, parent, name) {
      this.node = node; this.parent = parent; this.name = name; this.vars = new Map(); this.env = [];
      this.usesThis = false; this.usesArgs = false; this.strict = parent ? parent.strict : unit.strict;
      this.fnDecls = []; this.catches = new Map(); this.id = serial++; this.params = [];
    }
    declare(name) {
      let v = this.vars.get(name);
      if (!v) { v = { name, scope: this, cell: false, id: this.vars.size }; this.vars.set(name, v); }
      return v;
    }
  }
  const scopes = new Map();

  function strictBody(body) {
    if (!body || !body.statements) return false;
    for (const s of body.statements) {
      if (!ts.isExpressionStatement(s) || !ts.isStringLiteral(s.expression)) return false;
      if (s.expression.text === "use strict") return true;
    }
    return false;
  }

  // Declarations first, so that a use before the declaration finds it.
  function declareAll(node, scope) {
    const visit = (n) => {
      if (isFn(n)) {
        if (ts.isFunctionDeclaration(n) && n.name) { scope.declare(n.name.text); scope.fnDecls.push(n); }
        return;
      }
      if (ts.isVariableDeclaration(n) && !ts.isCatchClause(n.parent)) {
        if (!ts.isIdentifier(n.name)) throw new LowerError("destructuring left after lowering");
        scope.declare(n.name.text);
      }
      ts.forEachChild(n, visit);
    };
    ts.forEachChild(node, visit);
  }

  function resolve(name, scope, at) {
    for (let p = at; p && !isFn(p) && p !== scope.node; p = p.parent) {
      if (ts.isCatchClause(p) && p.variableDeclaration && p.variableDeclaration.name.text === name) return catchVar(p, scope);
    }
    if (scope.vars.has(name)) return scope.vars.get(name);
    if (name === "arguments" && scope.parent) { scope.usesArgs = true; return scope.declare("arguments"); }
    if (scope.selfName === name) { scope.usesSelfName = true; return scope.declare(name); }
    if (!scope.parent) return null;
    const v = resolve(name, scope.parent, scope.node.parent);
    if (v) { v.cell = true; if (!scope.env.includes(v)) scope.env.push(v); }
    return v;
  }
  function catchVar(clause, scope) {
    let v = scope.catches.get(clause);
    if (!v) { v = { name: clause.variableDeclaration.name.text, scope, cell: false, id: scope.vars.size + 1000 + scope.catches.size }; scope.catches.set(clause, v); }
    return v;
  }

  function fnName(n) {
    if (n.name && (ts.isIdentifier(n.name) || ts.isStringLiteral(n.name))) return n.name.text;
    const p = n.parent;
    if (!p) return "";
    if (ts.isVariableDeclaration(p) && ts.isIdentifier(p.name)) return p.name.text;
    if (ts.isPropertyAssignment(p) && (ts.isIdentifier(p.name) || ts.isStringLiteral(p.name))) return p.name.text;
    if (ts.isBinaryExpression(p) && p.operatorToken.kind === K.EqualsToken && ts.isIdentifier(p.left)) return p.left.text;
    return "";
  }
  function hintName(n) {
    const own = fnName(n);
    if (own) return own;
    const p = n.parent;
    if (p && ts.isBinaryExpression(p) && ts.isPropertyAccessExpression(p.left)) return p.left.name.text;
    return "";
  }

  // Which variables each function takes from outside.
  function analyse(node, scope) {
    scopes.set(node, scope);
    declareAll(node, scope);
    const visit = (n) => {
      if (isFn(n)) {
        const inner = new Scope(n, scope, fnName(n));
        inner.strict = scope.strict || strictBody(n.body);
        if (ts.isFunctionExpression(n) && n.name) inner.selfName = n.name.text;
        for (const p of n.parameters) {
          if (!ts.isIdentifier(p.name) || p.dotDotDotToken || p.initializer) throw new LowerError("parameter form left after lowering");
          if (p.name.text !== "this") { inner.params.push(p.name.text); inner.declare(p.name.text); }
        }
        if (n.body) analyse(n.body, inner), scopes.set(n, inner);
        return;
      }
      if (n.kind === K.ThisKeyword) scope.usesThis = true;
      if (ts.isIdentifier(n) && isUse(n)) resolve(n.text, scope, n.parent);
      ts.forEachChild(n, visit);
    };
    ts.forEachChild(node, visit);
  }
  function isUse(n) {
    const p = n.parent;
    if (ts.isPropertyAccessExpression(p)) return p.expression === n;
    if (ts.isPropertyAssignment(p)) return p.initializer === n;
    if (ts.isShorthandPropertyAssignment(p)) return true;
    if (ts.isLabeledStatement(p) || ts.isBreakOrContinueStatement(p)) return false;
    if (ts.isAccessor(p) || ts.isFunctionLike(p)) return false;
    return true;
  }

  class Fn {
    constructor(scope) {
      this.scope = scope; this.out = []; this.nt = 0; this.slot = 0; this.maxSlot = 0; this.nb = 0; this.targets = []; this.uses = [];
    }
    emit(s) { this.out.push(s); }
    tmp(kind) {
      const slot = this.slot++;
      if (this.slot > this.maxSlot) this.maxSlot = this.slot;
      this.uses.push(0);
      return { k: "tmp", n: this.nt++, slot, multi: kind === "var" };
    }
    hold(e) {
      if (e.k !== "op") return e;
      const t = this.tmp();
      this.emit({ s: "let", t, e });
      return t;
    }
    copy(e) { const t = this.tmp(); this.emit({ s: "let", t, e }); return t; }
    block(f) { const save = this.out; this.out = []; f(); const r = this.out; this.out = save; return r; }
    varRef(v) { return v.cell ? op("cget", { k: "cell", v }) : { k: "loc", v }; }
    store(v, e) {
      if (v.cell) this.emit({ s: "cset", v, e }); else this.emit({ s: "set", v, e });
    }

    list(nodes) {
      const r = [];
      nodes.forEach((n, i) => {
        let e = this.ex(n);
        if (e.k === "loc" && nodes.slice(i + 1).some(assigns)) e = this.copy(e);
        r.push(e);
      });
      return r;
    }
    trap(what, why) { traps[what] = why; return this.hold(op("trap", str(what))); }

    ident(n, forTypeof) {
      const name = n.text;
      if (name === "undefined") return undef;
      const v = resolve(name, this.scope, n.parent);
      if (v) return this.hold(this.varRef(v));
      if (name === "NaN" ) return num(NaN);
      if (name === "Infinity") return num(Infinity);
      unit.globals.add(name);
      return this.hold(op(forTypeof ? "globalOr" : "global", str(name)));
    }
    assignTo(target, value) {
      target = strip(target);
      if (ts.isIdentifier(target)) {
        const v = resolve(target.text, this.scope, target.parent);
        if (v) {
          if (v.scope === this.scope && v.selfOnly) return;
          this.store(v, value);
        } else this.emit({ s: "do", e: op("setGlobal", str(target.text), value) });
        return;
      }
      throw new LowerError("assignment target " + K[target.kind]);
    }
    key(n) { return ts.isPropertyAccessExpression(n) ? str(n.name.text) : this.ex(n.argumentExpression); }

    ex(n) {
      switch (n.kind) {
        case K.ParenthesizedExpression: return this.ex(n.expression);
        case K.NumericLiteral: return num(Number(n.text));
        case K.StringLiteral: case K.NoSubstitutionTemplateLiteral: return str(n.text);
        case K.TrueKeyword: return bool(true);
        case K.FalseKeyword: return bool(false);
        case K.NullKeyword: return nul;
        case K.BigIntLiteral: return this.hold(op("bigint", str(String(BigInt(n.text.replace(/n$/, "").replace(/_/g, ""))))));
        case K.ThisKeyword: return { k: "self" };
        case K.Identifier: return this.ident(n);
        case K.RegularExpressionLiteral: {
          const cut = n.text.lastIndexOf("/");
          return this.hold(op("regex", str(n.text.slice(1, cut)), str(n.text.slice(cut + 1))));
        }
        case K.ArrayLiteralExpression: {
          if (n.elements.some((e) => ts.isSpreadElement(e))) throw new LowerError("spread left after lowering");
          if (n.elements.length > 200) {
            const t = this.copy(op("arr"));
            for (const e of n.elements) this.emit({ s: "do", e: op("push", t, ts.isOmittedExpression(e) ? { k: "hole" } : this.ex(e)) });
            return t;
          }
          const items = [];
          n.elements.forEach((e, i) => {
            let v = ts.isOmittedExpression(e) ? { k: "hole" } : this.ex(e);
            if (v.k === "loc" && n.elements.slice(i + 1).some(assigns)) v = this.copy(v);
            items.push(v);
          });
          return this.hold(op("arr", ...items));
        }
        case K.ObjectLiteralExpression: return this.object(n);
        case K.FunctionExpression: case K.ArrowFunction: return this.hold(this.closure(n));
        case K.PropertyAccessExpression: case K.ElementAccessExpression: {
          const o = this.ex(n.expression);
          const held = o.k === "loc" && ts.isElementAccessExpression(n) && assigns(n.argumentExpression) ? this.copy(o) : o;
          return this.hold(op("get", held, this.key(n)));
        }
        case K.CallExpression: return this.call(n);
        case K.NewExpression: {
          const [f, ...a] = this.list([n.expression, ...(n.arguments || [])]);
          return this.hold(op("new", f, ...a));
        }
        case K.TypeOfExpression: {
          const x = strip(n.expression);
          return this.hold(op("typeof", ts.isIdentifier(x) ? this.ident(x, true) : this.ex(x)));
        }
        case K.VoidExpression: {
          const e = this.ex(n.expression);
          return undef;
        }
        case K.DeleteExpression: {
          const x = strip(n.expression);
          if (ts.isPropertyAccessExpression(x) || ts.isElementAccessExpression(x)) {
            const o = this.ex(x.expression);
            return this.hold(op("del", o, this.key(x)));
          }
          this.ex(x);
          return bool(true);
        }
        case K.PrefixUnaryExpression: {
          if (n.operator === K.PlusPlusToken || n.operator === K.MinusMinusToken) return this.step(n, true);
          if (n.operator === K.MinusToken && ts.isNumericLiteral(n.operand)) return num(-Number(n.operand.text));
          const e = this.ex(n.operand);
          const name = { [K.MinusToken]: "neg", [K.PlusToken]: "num", [K.ExclamationToken]: "not", [K.TildeToken]: "bitnot" }[n.operator];
          return this.hold(op(name, e));
        }
        case K.PostfixUnaryExpression: return this.step(n, false);
        case K.ConditionalExpression: {
          const t = this.tmp("var");
          this.emit({ s: "var", t });
          const c = this.ex(n.condition);
          const a = this.block(() => this.emit({ s: "tset", t, e: this.ex(n.whenTrue) }));
          const b = this.block(() => this.emit({ s: "tset", t, e: this.ex(n.whenFalse) }));
          this.emit({ s: "if", c, a, b });
          return t;
        }
        case K.BinaryExpression: return this.binary(n);
        case K.MetaProperty: return this.trap("import.meta", "module metadata has no counterpart");
        case K.AwaitExpression: case K.YieldExpression: return this.trap("top-level await", "await outside an async function");
        case K.ClassExpression: throw new LowerError("class left after lowering");
        case K.AsExpression: case K.NonNullExpression: case K.TypeAssertionExpression: case K.SatisfiesExpression: case K.PartiallyEmittedExpression:
          return this.ex(n.expression);
        case K.OmittedExpression: return undef;
        case K.TemplateExpression: {
          let acc = str(n.head.text);
          for (const s of n.templateSpans) {
            acc = this.hold(op("add", acc, this.hold(op("str", this.ex(s.expression)))));
            if (s.literal.text) acc = this.hold(op("add", acc, str(s.literal.text)));
          }
          return acc;
        }
      }
      throw new LowerError("expression " + K[n.kind]);
    }

    closure(n) {
      const inner = scopes.get(n);
      const f = lowerFn(n, inner);
      return { k: "op", op: "fn", a: [], fn: f, cells: inner.env };
    }

    object(n) {
      if (!n.properties.length) return this.hold(op("obj"));
      const t = this.copy(op("obj"));
      for (const p of n.properties) {
        if (ts.isPropertyAssignment(p) || ts.isMethodDeclaration(p)) {
          const k = this.propName(p.name);
          const v = ts.isMethodDeclaration(p) ? this.hold(this.closure(p)) : this.ex(p.initializer);
          if (k.k === "str" && k.v === "__proto__" && ts.isPropertyAssignment(p)) this.emit({ s: "do", e: op("setProtoLit", t, v) });
          else this.emit({ s: "do", e: op("put", t, k, v) });
        } else if (ts.isShorthandPropertyAssignment(p)) this.emit({ s: "do", e: op("put", t, str(p.name.text), this.ident(p.name)) });
        else if (ts.isAccessor(p)) {
          const f = this.hold(this.closure(p));
          this.emit({ s: "do", e: op(ts.isGetAccessor(p) ? "defGet" : "defSet", t, this.propName(p.name), f) });
        } else throw new LowerError("object member " + K[p.kind]);
      }
      return t;
    }
    propName(n) {
      if (ts.isComputedPropertyName(n)) return this.ex(n.expression);
      if (ts.isNumericLiteral(n)) return str(String(Number(n.text)));
      return str(n.text);
    }

    call(n) {
      const f = strip(n.expression);
      if (f.kind === K.ImportKeyword) return this.trap("import()", "dynamic import");
      if (unit.natives && ts.isPropertyAccessExpression(f) && f.expression.kind === K.Identifier && f.expression.text === "__n") {
        return this.hold({ k: "op", op: "n_" + f.name.text, a: this.list(n.arguments) });
      }
      if (ts.isIdentifier(f) && f.text === "require" && n.arguments.length === 1 && ts.isStringLiteralLike(n.arguments[0])) {
        const v = resolve("require", this.scope, f.parent);
        if (v && !v.scope.parent) return this.require(n.arguments[0].text);
      }
      if (ts.isPropertyAccessExpression(f) || ts.isElementAccessExpression(f)) {
        let o = this.ex(f.expression);
        if (o.k === "loc" && (assigns(n) )) o = this.copy(o);
        let k = this.key(f);
        if (k.k === "loc" && n.arguments.some(assigns)) k = this.copy(k);
        return this.hold(op("callm", o, k, ...this.list(n.arguments)));
      }
      const [g, ...a] = this.list([n.expression, ...n.arguments]);
      return this.hold(op("call", g, undef, ...a));
    }
    require(spec) {
      const target = unit.resolve(spec);
      if (target !== null) return this.hold(op("require", str(target)));
      traps[`require(${spec})`] = "module that is not part of the sources";
      return this.hold(op("missing", str(spec)));
    }

    step(n, prefix) {
      const x = strip(n.operand);
      const which = n.operator === K.PlusPlusToken ? "inc" : "dec";
      const used = !(ts.isExpressionStatement(n.parent) || (ts.isForStatement(n.parent) && n.parent.incrementor === n));
      if (ts.isIdentifier(x)) {
        const old = this.ident(x);
        if (prefix || !used) {
          const r = this.hold(op(which, old));
          this.assignTo(x, r);
          return used ? r : undef;
        }
        const before = this.copy(op("num", old));
        this.assignTo(x, this.hold(op(which, before)));
        return before;
      }
      let o = this.ex(x.expression);
      if (o.k === "loc") o = this.copy(o);
      let k = this.key(x);
      if (k.k !== "str" && k.k !== "num") k = this.copy(op("propkey", k));
      const before = this.copy(op("num", this.hold(op("get", o, k))));
      const after = this.copy(op(which, before));
      this.emit({ s: "do", e: op("set", o, k, after) });
      return prefix ? after : before;
    }

    binary(n) {
      const o = n.operatorToken.kind;
      if (o === K.CommaToken) { this.effect(n.left); return this.ex(n.right); }
      if (o === K.AmpersandAmpersandToken || o === K.BarBarToken || o === K.QuestionQuestionToken) {
        const t = this.tmp("var");
        this.emit({ s: "var", t });
        this.emit({ s: "tset", t, e: this.ex(n.left) });
        const right = this.block(() => this.emit({ s: "tset", t, e: this.ex(n.right) }));
        const c = o === K.QuestionQuestionToken ? op("nullish", t) : t;
        this.emit({ s: "if", c, a: o === K.BarBarToken ? [] : right, b: o === K.BarBarToken ? right : [] });
        return t;
      }
      if (o >= K.FirstAssignment && o <= K.LastAssignment) return this.assign(n, o);
      const [a, b] = this.list([n.left, n.right]);
      const name = OPS[o];
      if (!name) throw new LowerError("operator " + K[o]);
      return this.hold(op(name, a, b));
    }

    assign(n, o) {
      const x = strip(n.left);
      const used = !ts.isExpressionStatement(n.parent);
      if (o === K.EqualsToken) {
        if (ts.isIdentifier(x)) {
          let v = this.ex(n.right);
          this.assignTo(x, v);
          return v;
        }
        let obj = this.ex(x.expression);
        if (obj.k === "loc" && (assigns(n.right) || (x.argumentExpression && assigns(x.argumentExpression)))) obj = this.copy(obj);
        let k = this.key(x);
        if (k.k === "loc" && assigns(n.right)) k = this.copy(k);
        const v = this.ex(n.right);
        this.emit({ s: "do", e: op("set", obj, k, v) });
        return v;
      }
      const name = OPS[COMPOUND[o]];
      if (!name) throw new LowerError("operator " + K[o]);
      if (ts.isIdentifier(x)) {
        let old = this.ident(x);
        if (old.k === "loc" && assigns(n.right)) old = this.copy(old);
        const r = this.hold(op(name, old, this.ex(n.right)));
        this.assignTo(x, r);
        return r;
      }
      let obj = this.ex(x.expression);
      if (obj.k === "loc") obj = this.copy(obj);
      let k = this.key(x);
      if (k.k !== "str" && k.k !== "num") k = this.copy(op("propkey", k));
      const old = this.hold(op("get", obj, k));
      const r = this.copy(op(name, old, this.ex(n.right)));
      this.emit({ s: "do", e: op("set", obj, k, r) });
      return r;
    }
    effect(n) { this.ex(n); }

    stmts(list) { for (const s of list) this.st(s); }
    st(n) {
      const slot = this.slot;
      this.statement(n);
      this.slot = slot;
    }
    breakable(labels, kinds, f) {
      const id = ++this.nb;
      const t = { id, labels, kinds, used: false };
      this.targets.push(t);
      const body = this.block(() => f(t));
      this.targets.pop();
      return { id, body, used: t.used };
    }
    jump(kind, label) {
      for (let i = this.targets.length - 1; i >= 0; i--) {
        const t = this.targets[i];
        if (t.kinds.includes(kind) && (label === null ? !t.onlyLabel : t.labels.includes(label))) { t.used = true; this.emit({ s: "break", id: t.id }); return; }
      }
      throw new LowerError("jump target " + label);
    }
    loop(labels, test, body, update, testLast) {
      const l = this.breakable(labels, ["break"], () => {
        const cond = () => {
          if (!test) return;
          const slot = this.slot;
          const c = this.ex(test);
          const t = this.targets[this.targets.length - 1];
          t.used = true;
          this.emit({ s: "if", c, a: [], b: [{ s: "break", id: t.id }] });
          this.slot = slot;
        };
        if (!testLast) cond();
        const c = this.breakable(labels, ["continue"], () => body());
        if (c.used) this.emit({ s: "block", id: c.id, body: c.body }); else c.body.forEach((s) => this.emit(s));
        if (update) { const slot = this.slot; this.effect(update); this.slot = slot; }
        if (testLast) cond();
      });
      this.emit({ s: "loop", id: l.id, body: l.body, used: l.used });
    }

    statement(n, labels = []) {
      switch (n.kind) {
        case K.EmptyStatement: case K.DebuggerStatement: case K.NotEmittedStatement: return;
        case K.FunctionDeclaration: return;
        case K.Block: return this.stmts(n.statements);
        case K.VariableStatement: return this.vars(n.declarationList);
        case K.ExpressionStatement: return this.effect(n.expression);
        case K.IfStatement: {
          const c = this.ex(n.expression);
          const a = this.block(() => this.st(n.thenStatement));
          const b = n.elseStatement ? this.block(() => this.st(n.elseStatement)) : [];
          return this.emit({ s: "if", c, a, b });
        }
        case K.ReturnStatement: return this.emit({ s: "ret", e: n.expression ? this.ex(n.expression) : undef });
        case K.ThrowStatement: return this.emit({ s: "throw", e: this.ex(n.expression) });
        case K.WhileStatement: return this.loop(labels, n.expression, () => this.st(n.statement));
        case K.DoStatement: return this.loop(labels, n.expression, () => this.st(n.statement), null, true);
        case K.ForStatement: {
          if (n.initializer) { if (ts.isVariableDeclarationList(n.initializer)) this.vars(n.initializer); else this.effect(n.initializer); }
          return this.loop(labels, n.condition, () => this.st(n.statement), n.incrementor);
        }
        case K.ForInStatement: {
          const o = this.ex(n.expression);
          const it = this.copy(op("forIn", o));
          const i = this.tmp("var");
          this.emit({ s: "var", t: i });
          this.emit({ s: "tset", t: i, e: num(-1) });
          const l = this.breakable(labels, ["break"], (t) => {
            this.emit({ s: "tset", t: i, e: op("inc", i) });
            const key = this.copy(op("forNext", it, i));
            t.used = true;
            this.emit({ s: "if", c: op("isUndef", key), a: [{ s: "break", id: t.id }], b: [] });
            const target = ts.isVariableDeclarationList(n.initializer) ? n.initializer.declarations[0].name : strip(n.initializer);
            if (ts.isIdentifier(target)) this.assignTo(target, key);
            else { const ob = this.ex(target.expression); this.emit({ s: "do", e: op("set", ob, this.key(target), key) }); }
            const c = this.breakable(labels, ["continue"], () => this.st(n.statement));
            if (c.used) this.emit({ s: "block", id: c.id, body: c.body }); else c.body.forEach((s) => this.emit(s));
          });
          return this.emit({ s: "loop", id: l.id, body: l.body, used: l.used });
        }
        case K.LabeledStatement: {
          const all = [...labels, n.label.text];
          if (ts.isIterationStatement(n.statement, false) || ts.isLabeledStatement(n.statement)) return this.statement(n.statement, all);
          const b = this.breakable(all, ["break"], (t) => { t.onlyLabel = true; this.statement(n.statement); });
          return this.emit({ s: "block", id: b.id, body: b.body });
        }
        case K.BreakStatement: return this.jump("break", n.label ? n.label.text : null);
        case K.ContinueStatement: return this.jump("continue", n.label ? n.label.text : null);
        case K.SwitchStatement: {
          const d = this.copy(this.ex(n.expression));
          const at = this.tmp("var");
          this.emit({ s: "var", t: at });
          const clauses = n.caseBlock.clauses;
          const fallback = clauses.findIndex((c) => ts.isDefaultClause(c));
          // The number of the clause to start at; a clause then runs when it is that one or a later one.
          const tests = clauses.map((c, i) => [c, i]).filter(([c]) => !ts.isDefaultClause(c));
          const pick = (j) => {
            if (j === tests.length) return this.emit({ s: "tset", t: at, e: num(fallback < 0 ? clauses.length : fallback) });
            const [c, i] = tests[j];
            const slot = this.slot;
            const hit = this.hold(op("seq", d, this.ex(c.expression)));
            const b = this.block(() => pick(j + 1));
            this.emit({ s: "if", c: hit, a: [{ s: "tset", t: at, e: num(i) }], b, chain: true });
            this.slot = slot;
          };
          if (tests.length <= 40) pick(0);
          else {
            this.emit({ s: "tset", t: at, e: num(fallback < 0 ? clauses.length : fallback) });
            const p = this.breakable([], ["pick"], (t) => {
              t.used = true;
              for (const [c, i] of tests) {
                const slot = this.slot;
                const hit = this.hold(op("seq", d, this.ex(c.expression)));
                this.emit({ s: "if", c: hit, a: [{ s: "tset", t: at, e: num(i) }, { s: "break", id: t.id }], b: [] });
                this.slot = slot;
              }
            });
            this.emit({ s: "block", id: p.id, body: p.body });
          }
          const b = this.breakable(labels, ["break"], () => {
            clauses.forEach((c, i) => {
              if (!c.statements.length) return;
              const body = this.block(() => this.stmts(c.statements));
              this.emit({ s: "if", c: { k: "upto", t: at, i }, a: body, b: [] });
            });
          });
          return this.emit({ s: "block", id: b.id, body: b.body });
        }
        case K.TryStatement: {
          const body = this.block(() => this.st(n.tryBlock));
          let caught = null, handler = null, fin = null;
          if (n.catchClause) {
            caught = this.tmp();
            handler = this.block(() => {
              if (n.catchClause.variableDeclaration) {
                const v = catchVar(n.catchClause, this.scope);
                this.emit({ s: "declare", v, e: caught });
              }
              this.st(n.catchClause.block);
            });
          }
          if (n.finallyBlock) fin = this.block(() => this.st(n.finallyBlock));
          return this.emit({ s: "try", id: ++this.nb, body, caught, handler, fin });
        }
        case K.WithStatement: return void this.trap("with", "the with statement");
      }
      throw new LowerError("statement " + K[n.kind]);
    }
    vars(list) {
      for (const d of list.declarations) if (d.initializer) this.assignTo(d.name, this.ex(d.initializer));
    }
  }

  function lowerFn(node, scope) {
    const f = new Fn(scope);
    const body = node.body || node;
    const ir = { id: functions.length, name: scope.name, hint: hintName(node), params: [], locals: [], env: scope.env, body: null, slots: 0, scope, unit };
    functions.push(ir);
    if (scope.usesArgs && !scope.params.includes("arguments")) f.store(scope.vars.get("arguments"), f.hold(op("arguments")));
    if (scope.usesSelfName) f.store(scope.vars.get(scope.selfName), f.hold(op("callee")));
    for (const d of scope.fnDecls) f.store(scope.vars.get(d.name.text), f.hold(f.closure(d)));
    f.stmts(body.statements);
    ir.body = f.out; ir.slots = f.maxSlot;
    ir.usesThis = scope.usesThis; ir.sloppyThis = scope.usesThis && !scope.strict && !!scope.parent;
    ir.params = scope.params.map((p) => scope.vars.get(p));
    ir.length = ir.params.length;
    // `if (b === void 0) { b = 2; }` is what a default value became: such a parameter does not count.
    for (const s of body.statements) {
      if (ts.isIfStatement(s) && ts.isPrefixUnaryExpression(s.expression)) continue; // the check for `new` of a class
      if (!ts.isIfStatement(s) || !ts.isBinaryExpression(s.expression) || !ts.isIdentifier(s.expression.left) || !ts.isVoidExpression(s.expression.right)) break;
      const i = scope.params.indexOf(s.expression.left.text);
      if (i >= 0 && i < ir.length) ir.length = i;
    }
    ir.locals = [...scope.vars.values()].filter((v) => !ir.params.includes(v));
    return ir;
  }

  function strip(n) {
    while (n.kind === K.ParenthesizedExpression || n.kind === K.AsExpression || n.kind === K.NonNullExpression || n.kind === K.PartiallyEmittedExpression) n = n.expression;
    return n;
  }
  const OPS = {
    [K.PlusToken]: "add", [K.MinusToken]: "sub", [K.AsteriskToken]: "mul", [K.SlashToken]: "div", [K.PercentToken]: "mod",
    [K.AsteriskAsteriskToken]: "pow", [K.AmpersandToken]: "band", [K.BarToken]: "bor", [K.CaretToken]: "bxor",
    [K.LessThanLessThanToken]: "shl", [K.GreaterThanGreaterThanToken]: "shr", [K.GreaterThanGreaterThanGreaterThanToken]: "ushr",
    [K.EqualsEqualsToken]: "eq", [K.ExclamationEqualsToken]: "ne", [K.EqualsEqualsEqualsToken]: "seq", [K.ExclamationEqualsEqualsToken]: "sne",
    [K.LessThanToken]: "lt", [K.LessThanEqualsToken]: "le", [K.GreaterThanToken]: "gt", [K.GreaterThanEqualsToken]: "ge",
    [K.InstanceOfKeyword]: "instanceOf", [K.InKeyword]: "hasProp",
  };
  const COMPOUND = {
    [K.PlusEqualsToken]: K.PlusToken, [K.MinusEqualsToken]: K.MinusToken, [K.AsteriskEqualsToken]: K.AsteriskToken,
    [K.SlashEqualsToken]: K.SlashToken, [K.PercentEqualsToken]: K.PercentToken, [K.AsteriskAsteriskEqualsToken]: K.AsteriskAsteriskToken,
    [K.AmpersandEqualsToken]: K.AmpersandToken, [K.BarEqualsToken]: K.BarToken, [K.CaretEqualsToken]: K.CaretToken,
    [K.LessThanLessThanEqualsToken]: K.LessThanLessThanToken, [K.GreaterThanGreaterThanEqualsToken]: K.GreaterThanGreaterThanToken,
    [K.GreaterThanGreaterThanGreaterThanEqualsToken]: K.GreaterThanGreaterThanGreaterThanToken,
  };

  return {
    module(sourceFile, params) {
      const scope = new Scope(sourceFile, null, "");
      scope.strict = unit.strict || strictBody(sourceFile);
      for (const p of params) { scope.params.push(p); scope.declare(p); }
      analyse(sourceFile, scope);
      return { root: lowerFn(sourceFile, scope), functions };
    },
  };
}

/** Put temporaries that are used once, next, and before any other effect back into the expression that uses them. */
function fold(body) {
  const uses = new Map();
  const count = (e) => { if (!e) return; if (e.k === "tmp") uses.set(e.n, (uses.get(e.n) || 0) + 1); else if (e.k === "upto") uses.set(e.t.n, 9); else if (e.a) e.a.forEach(count); };
  const walk = (list) => { for (const s of list) { count(s.e); count(s.c); for (const b of [s.a, s.b, s.body, s.handler, s.fin]) if (b) walk(b); } };
  walk(body);
  const depth = (e) => (e && e.a ? 1 + Math.max(0, ...e.a.map(depth)) : 0);
  const BLOCKED = {}, NONE = null;
  function sub(e, t, by) {
    if (!e) return NONE;
    if (e.k === "tmp" && e.n === t.n) return by;
    if (e.k !== "op") return NONE;
    for (let i = 0; i < e.a.length; i++) {
      const r = sub(e.a[i], t, by);
      if (r === BLOCKED) return BLOCKED;
      if (r !== NONE) { const a = e.a.slice(); a[i] = r; return { ...e, a }; }
    }
    return BLOCKED;
  }
  const run = (list) => {
    const out = [];
    for (const s0 of list) {
      let s = { ...s0 };
      for (const k of ["a", "b", "body", "handler", "fin"]) if (s[k]) s[k] = run(s[k]);
      const field = s.s === "if" ? "c" : "e";
      while (out.length && s[field] && s.s !== "try" && s.s !== "declare") {
        const p = out[out.length - 1];
        if (p.s !== "let" || p.t.multi || uses.get(p.t.n) !== 1 || depth(p.e) + depth(s[field]) > 14) break;
        const r = sub(s[field], p.t, p.e);
        if (r === NONE || r === BLOCKED) break;
        out.pop();
        s[field] = r;
      }
      if (s.s === "let" && !uses.get(s.t.n)) s = { s: "do", e: s.e };
      out.push(s);
    }
    return out;
  };
  return run(body);
}

module.exports = { createLowerer, fold, LowerError };

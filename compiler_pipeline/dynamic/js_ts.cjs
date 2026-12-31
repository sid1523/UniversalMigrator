"use strict";
/* TypeScript to JavaScript (types erased, modules kept) and JavaScript to TypeScript (types added until tsc accepts it).
 * usage: node js_ts.cjs config.json   { typescript, sources, entry, target, outDir } */
const fs = require("fs");
const path = require("path");

const CODE = /\.[cm]?[jt]sx?$/;
const posix = (p) => p.split(path.sep).join("/");
const exists = (p) => { try { return fs.statSync(p).isFile(); } catch (_) { return false; } };
function commonDir(files) {
  let common = path.dirname(files[0]);
  for (const f of files) while (!f.startsWith(common.endsWith(path.sep) ? common : common + path.sep)) common = path.dirname(common);
  return common;
}
const message = (ts, d) => {
  const at = d.file && d.start !== undefined ? `${path.basename(d.file.fileName)}:${d.file.getLineAndCharacterOfPosition(d.start).line + 1}: ` : "";
  return at + `TS${d.code} ` + ts.flattenDiagnosticMessageText(d.messageText, " ").slice(0, 300);
};

/* ---- TypeScript to JavaScript ---- */
function projectOptions(ts, file) {
  for (let dir = path.dirname(file), i = 0; i < 8; i++) {
    const p = path.join(dir, "tsconfig.json");
    if (exists(p)) {
      const read = ts.readConfigFile(p, ts.sys.readFile);
      if (read.config) return ts.parseJsonConfigFileContent({ ...read.config, files: [file], include: undefined }, ts.sys, dir).options;
    }
    if (fs.existsSync(path.join(dir, ".git"))) break;
    const up = path.dirname(dir);
    if (up === dir) break;
    dir = up;
  }
  return {};
}

function erase(ts, cfg) {
  const roots = cfg.sources.map((p) => path.resolve(p)).filter((p) => CODE.test(p) && !/\.d\.[cm]?ts$/.test(p));
  const given = projectOptions(ts, roots[0]);
  const target = given.target === undefined ? ts.ScriptTarget.ES2022 : given.target;
  const options = {
    target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext, moduleResolution: ts.ModuleResolutionKind.Bundler, allowJs: true, checkJs: false, noCheck: true, noLib: true, types: [],
    skipLibCheck: true, preserveConstEnums: true, resolveJsonModule: true, allowImportingTsExtensions: true, noEmitOnError: false, esModuleInterop: true,
    experimentalDecorators: given.experimentalDecorators, emitDecoratorMetadata: given.emitDecoratorMetadata,
    useDefineForClassFields: given.useDefineForClassFields === undefined ? target >= ts.ScriptTarget.ES2022 : given.useDefineForClassFields,
    jsx: given.jsx === undefined || given.jsx === ts.JsxEmit.Preserve || given.jsx === ts.JsxEmit.ReactNative ? ts.JsxEmit.React : given.jsx,
    jsxFactory: given.jsxFactory, jsxFragmentFactory: given.jsxFragmentFactory, jsxImportSource: given.jsxImportSource, paths: given.paths, baseUrl: given.baseUrl, pathsBasePath: given.pathsBasePath,
  };
  let program = ts.createProgram(roots, options);
  const mine = () => program.getSourceFiles().filter((f) => !f.isDeclarationFile && !/[\\/]node_modules[\\/]/.test(f.fileName));
  const errors = mine().flatMap((f) => program.getSyntacticDiagnostics(f)).map((d) => message(ts, d));
  if (errors.length) return { status: "source_error", errors };
  let commonjs = false, parameters = false;
  for (const f of mine()) (function walk(n) {
    if (ts.isExportAssignment(n) && n.isExportEquals) commonjs = true;
    if (ts.isImportEqualsDeclaration(n) && ts.isExternalModuleReference(n.moduleReference)) commonjs = true;
    if (ts.isParameter(n) && ts.canHaveDecorators(n) && (ts.getDecorators(n) || []).length) parameters = true;
    ts.forEachChild(n, walk);
  })(f);
  if (commonjs) { options.module = ts.ModuleKind.CommonJS; options.moduleResolution = ts.ModuleResolutionKind.Node10; delete options.allowImportingTsExtensions; }
  if (parameters) options.experimentalDecorators = true;
  if (commonjs || parameters) program = ts.createProgram(roots, options);
  const sources = mine();
  const common = commonDir(sources.map((f) => path.resolve(f.fileName)));
  const outName = (f) => posix(path.relative(common, path.resolve(f))).replace(/\.([cm]?)[jt]sx?$/, ".$1js");
  const files = {}, taken = new Map();
  for (const sf of sources) {
    const name = outName(sf.fileName), abs = path.resolve(sf.fileName);
    if (taken.has(name)) return { status: "rejected", errors: [`${name} would come from both ${path.basename(taken.get(name))} and ${path.basename(abs)}`] };
    taken.set(name, abs);
    if (/\.json$/.test(abs)) { files[name] = fs.readFileSync(abs, "utf8"); continue; }
    let text = "";
    program.emit(sf, (fn, t) => { if (/\.[cm]?js$/.test(fn)) text = t; });
    files[name] = relink(ts, text, name, (spec) => {
      const r = ts.resolveModuleName(spec, sf.fileName, options, ts.sys).resolvedModule;
      if (!r || r.isExternalLibraryImport || /\.d\.[cm]?ts$/.test(r.resolvedFileName)) return null;
      let rel = path.posix.relative(path.posix.dirname(name), /\.json$/.test(r.resolvedFileName) ? posix(path.relative(common, path.resolve(r.resolvedFileName))) : outName(r.resolvedFileName));
      if (!rel.startsWith(".")) rel = "./" + rel;
      return rel;
    });
  }
  files["package.json"] = JSON.stringify({ name: "migrated", private: true, type: commonjs ? "commonjs" : "module" }, null, 2) + "\n";
  return { status: "translated", errors: [], files, traps: {}, counts: { modules: sources.length } };
}

/** `text` with the module names that `link` knows replaced. */
function relink(ts, text, name, link) {
  const sf = ts.createSourceFile(name, text, ts.ScriptTarget.ES2022, true, ts.ScriptKind.JS), edits = [];
  const change = (lit, attrs) => {
    if (!lit || !ts.isStringLiteralLike(lit)) return;
    const to = link(lit.text);
    if (to) edits.push([lit.getStart(), lit.getEnd(), JSON.stringify(to) + (attrs && /\.json$/.test(to) ? ' with { type: "json" }' : "")]);
  };
  (function walk(n) {
    if (ts.isImportDeclaration(n) || ts.isExportDeclaration(n)) change(n.moduleSpecifier, !n.attributes);
    else if (ts.isCallExpression(n) && n.arguments.length && (n.expression.kind === ts.SyntaxKind.ImportKeyword || (ts.isIdentifier(n.expression) && n.expression.text === "require"))) change(n.arguments[0], false);
    ts.forEachChild(n, walk);
  })(sf);
  for (const [a, b, t] of edits.sort((x, y) => y[0] - x[0])) text = text.slice(0, a) + t + text.slice(b);
  return text;
}

/* ---- JavaScript to TypeScript ---- */
const NODE = "require module exports __filename __dirname process Buffer global setImmediate clearImmediate define".split(" ");

/** The octal escapes and numbers that JavaScript still takes, written the way TypeScript takes them. */
function noOctal(ts, file, text) {
  if (!/\\[0-7]|\b0[0-7]/.test(text)) return text;
  const sf = ts.createSourceFile(file, text, ts.ScriptTarget.ES2022, true, ts.ScriptKind.JSX), edits = [];
  (function visit(n) {
    if (ts.isStringLiteral(n) && !(n.parent && ts.isJsxAttribute(n.parent))) {
      const raw = n.getText(sf), to = raw.replace(/\\([0-3][0-7]{0,2}|[4-7][0-7]?|[^])/g, (all, c, at) =>
        !/^[0-7]/.test(c) || (c === "0" && !/[0-9]/.test(raw[at + 2] || "")) ? all : "\\x" + parseInt(c, 8).toString(16).padStart(2, "0"));
      if (to !== raw) edits.push([n.getStart(sf), n.end, to]);
    } else if (ts.isNumericLiteral(n) && /^0[0-7]+$/.test(n.getText(sf))) edits.push([n.getStart(sf), n.end, "0o" + n.getText(sf).slice(1)]);
    ts.forEachChild(n, visit);
  })(sf);
  for (const [a, b, t] of edits.sort((x, y) => y[0] - x[0])) text = text.slice(0, a) + t + text.slice(b);
  return text;
}

function annotate(ts, cfg) {
  const K = ts.SyntaxKind;
  const roots = cfg.sources.map((p) => path.resolve(p)).filter((p) => CODE.test(p) && !/\.d\.[cm]?ts$/.test(p));
  const resolveOptions = { allowJs: true, moduleResolution: ts.ModuleResolutionKind.Bundler, module: ts.ModuleKind.ESNext, resolveJsonModule: true };
  const units = new Map(), errors = [], links = new Map();
  const queue = [...roots];
  while (queue.length) {
    const f = queue.shift();
    if (units.has(f)) continue;
    if (/\.json$/.test(f)) { units.set(f, { json: fs.readFileSync(f, "utf8") }); continue; }
    let text = noOctal(ts, f, fs.readFileSync(f, "utf8").replace(/^\uFEFF/, "").replace(/\r\n/g, "\n"));
    const parse = (t, kind) => ts.createSourceFile(f, t, ts.ScriptTarget.ES2022, true, kind);
    let sf = parse(text, ts.ScriptKind.JSX);
    let bad = ts.transpileModule(text, { fileName: "a.jsx", reportDiagnostics: true, compilerOptions: { allowJs: true, jsx: ts.JsxEmit.Preserve, target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext } }).diagnostics.filter((d) => d.category === ts.DiagnosticCategory.Error);
    if (bad.length) { errors.push(message(ts, bad[0])); units.set(f, null); continue; }
    let jsx = false, esm = false;
    (function walk(n) {
      if (ts.isJsxElement(n) || ts.isJsxSelfClosingElement(n) || ts.isJsxFragment(n)) jsx = true;
      if (ts.isImportDeclaration(n) || ts.isExportDeclaration(n) || ts.isExportAssignment(n) || (ts.canHaveModifiers(n) && (ts.getModifiers(n) || []).some((m) => m.kind === K.ExportKeyword)) || (ts.isMetaProperty(n) && n.keywordToken === K.ImportKeyword)) esm = true;
      ts.forEachChild(n, walk);
    })(sf);
    if (jsx) text = ts.transpileModule(text, { fileName: "a.jsx", compilerOptions: { allowJs: true, jsx: ts.JsxEmit.React, target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext } }).outputText;
    units.set(f, { text, esm }); links.set(f, new Map());
    const visit = (lit) => {
      if (!lit || !ts.isStringLiteralLike(lit) || !/^\.\.?(\/|$)/.test(lit.text)) return;
      const r = ts.resolveModuleName(lit.text, f, resolveOptions, ts.sys).resolvedModule;
      const to = r && !/\.d\.[cm]?ts$/.test(r.resolvedFileName) ? path.resolve(r.resolvedFileName) : null;
      if (to) { links.get(f).set(lit.text, to); queue.push(to); }
    };
    (function walk(n) {
      if (ts.isImportDeclaration(n) || ts.isExportDeclaration(n)) visit(n.moduleSpecifier);
      if (ts.isCallExpression(n) && n.arguments.length && (n.expression.kind === K.ImportKeyword || (ts.isIdentifier(n.expression) && n.expression.text === "require"))) visit(n.arguments[0]);
      ts.forEachChild(n, walk);
    })(sf);
  }
  if (errors.length) return { status: "source_error", errors };
  const common = commonDir([...units.keys()]);
  const nameOf = (f) => { const u = units.get(f), rel = posix(path.relative(common, f)); return u.json !== undefined ? rel : rel.replace(CODE, u.esm ? ".mts" : ".cts"); };
  const docs = new Map(), plain = new Map();
  for (const [f, u] of units) {
    const name = nameOf(f);
    if (u.json !== undefined) { docs.set(name, u.json); continue; }
    if (docs.has(name)) return { status: "rejected", errors: [`two sources would become ${name}`] };
    const text = relink(ts, u.text, "a.js", (spec) => {
      const to = links.get(f).get(spec); if (!to) return null;
      const rel = path.posix.relative(path.posix.dirname(name), nameOf(to)).replace(/\.([cm])ts$/, ".$1js");
      return rel.startsWith(".") ? rel : "./" + rel;
    });
    plain.set(name, text);
    docs.set(name, declare(ts, name, text));
  }
  const root = "/umig/", globals = new Set(), modules = new Set();
  const ambient = () => "// Names that come from outside this program.\n" + [...globals].sort().map((g) => `declare var ${g}: any;\n`).join("") + [...modules].sort().map((m) => `declare module ${JSON.stringify(m)};\n`).join("");
  const AMBIENT = "umig-globals.d.ts";
  const options = { noEmit: true, skipLibCheck: true, target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext, moduleResolution: ts.ModuleResolutionKind.Bundler, types: [] };
  const base = ts.createCompilerHost(options), libs = new Map(), parsed = new Map();
  const has = (p) => p.startsWith(root) && (docs.has(p.slice(root.length)) || p === root + AMBIENT);
  const textOf = (p) => (p === root + AMBIENT ? ambient() : docs.get(p.slice(root.length)));
  const host = {
    ...base, getCurrentDirectory: () => root, fileExists: (p) => (p.startsWith(root) ? has(p) : base.fileExists(p)), readFile: (p) => (p.startsWith(root) ? textOf(p) : base.readFile(p)),
    directoryExists: () => true, getDirectories: () => [], realpath: (p) => p,
    getSourceFile: (p, v) => {
      if (!p.startsWith(root)) { if (!libs.has(p)) libs.set(p, base.getSourceFile(p, v)); return libs.get(p); }
      if (!has(p)) return undefined;
      const t = textOf(p), old = parsed.get(p);
      if (old && old.text === t) return old;
      const sf = ts.createSourceFile(p, t, v, true); parsed.set(p, sf); return sf;
    },
  };
  let program, count = { casts: 0, ignored: 0 };
  const seen = new Map();
  for (let round = 0; ; round++) {
    program = ts.createProgram([...docs.keys()].filter((n) => !/\.json$/.test(n)).map((n) => root + n).concat(root + AMBIENT), options, host, program);
    const left = [];
    for (const name of plain.keys()) {
      const sf = program.getSourceFile(root + name);
      const syntax = program.getSyntacticDiagnostics(sf);
      const found = syntax.length ? syntax : program.getSemanticDiagnostics(sf);
      if (!found.length) continue;
      if (round > 24) { left.push(...found); continue; }
      const edits = new Edits(), lines = new Set();
      for (const d of found) {
        const text = ts.flattenDiagnosticMessageText(d.messageText, " ");
        let m;
        if ([2304, 2580, 2582, 2591, 2592, 2593, 2503, 2584, 2552, 2581, 18004].includes(d.code) && (m = /'([^']+)'/.exec(text)) && /^[\w$]+$/.test(m[1]) && !globals.has(m[1])) { globals.add(m[1]); continue; }
        if ([2304, 2580, 2591, 2552].includes(d.code) && round < 3) continue;
        if ([2307, 7016, 2792, 2882].includes(d.code) && (m = /module '([^']+)'|import of '([^']+)'/.exec(text)) && !/^\.|^\//.test(m[1] || m[2]) && !modules.has(m[1] || m[2])) { modules.add(m[1] || m[2]); continue; }
        const key = name + ":" + d.code + ":" + sf.text.slice(d.start, d.start + d.length);
        const tries = syntax.length ? 9 : seen.get(key) || 0;
        if (tries < 40 && !syntax.length && soften(ts, program, sf, d, edits)) { seen.set(key, tries + 1); continue; }
        const line = sf.getLineAndCharacterOfPosition(d.start).line;
        if (lines.has(line)) continue;
        lines.add(line);
        const at = sf.getPositionOfLineAndCharacter(line, 0);
        const before = sf.text.slice(sf.getPositionOfLineAndCharacter(Math.max(0, line - 1), 0), at);
        if (/@ts-ignore/.test(before) || inText(ts, sf, at)) { left.push(d); continue; }
        edits.add(at, "// @ts-ignore\n", 0); count.ignored++;
      }
      docs.set(name, edits.apply(sf.text));
    }
    if (left.length) return { status: "rejected", errors: left.slice(0, 20).map((d) => message(ts, d)) };
    const bad = program.getSyntacticDiagnostics().length || program.getSemanticDiagnostics().length || program.getGlobalDiagnostics().length || program.getOptionsDiagnostics().length;
    if (!bad) break;
    if (round > 26) return { status: "rejected", errors: ts.getPreEmitDiagnostics(program).slice(0, 10).map((d) => message(ts, d)) };
  }
  // The types must leave no trace: without them it is the program that came in.
  for (const [name, text] of plain) {
    const js = (t, n) => ts.createSourceFile("a.js", ts.transpileModule(t, { fileName: n, compilerOptions: { target: ts.ScriptTarget.ESNext, module: ts.ModuleKind.ESNext, verbatimModuleSyntax: true, removeComments: true, allowJs: true, useDefineForClassFields: true } }).outputText, ts.ScriptTarget.ESNext, false, ts.ScriptKind.JS);
    const diff = differs(ts, js(docs.get(name), name.replace(/\.[cm]ts$/, ".ts")), js(text, "a.js"));
    if (diff) return { status: "rejected", errors: [`${name}: the typed program is not the same program: ${diff}`] };
  }
  const files = Object.fromEntries(docs);
  if (globals.size || modules.size) files[AMBIENT] = ambient();
  for (const t of Object.values(files)) count.casts += (t.match(/ as any\)/g) || []).length;
  return { status: "translated", errors: [], files, traps: {}, counts: { modules: plain.size, casts: count.casts, ignored_lines: count.ignored } };
}

class Edits {
  constructor() { this.list = []; this.wrapped = new Set(); }
  add(pos, text, rank) { this.list.push([pos, rank, text, this.list.length]); }
  apply(text) {
    this.list.sort((a, b) => a[0] - b[0] || a[1] - b[1] || a[3] - b[3]);
    let out = "", at = 0;
    for (const [p, , t] of this.list) { out += text.slice(at, p) + t; at = p; }
    return out + text.slice(at);
  }
}

function inText(ts, sf, pos) {
  let inside = false;
  (function walk(n) {
    if (pos <= n.getStart(sf) || pos >= n.getEnd()) { if (pos < n.pos || pos > n.end) return; }
    if ((n.kind === ts.SyntaxKind.NoSubstitutionTemplateLiteral || n.kind === ts.SyntaxKind.TemplateHead || n.kind === ts.SyntaxKind.TemplateMiddle || n.kind === ts.SyntaxKind.TemplateTail || ts.isStringLiteral(n)) && pos > n.getStart(sf) && pos < n.getEnd()) inside = true;
    n.forEachChild(walk);
  })(sf);
  return inside;
}

/** First pass: types for parameters, for objects that start empty and for the fields that a class sets on `this`. */
function declare(ts, name, text) {
  const sf = ts.createSourceFile(name, text, ts.ScriptTarget.ES2022, true, ts.ScriptKind.TS), e = new Edits();
  const K = ts.SyntaxKind;
  (function walk(n) {
    if (ts.isFunctionLike(n) && n.parameters) {
      const ps = n.parameters.filter((p) => !p.type);
      const last = n.parameters.reduce((r, p, i) => (!ts.isIdentifier(p.name) && !p.initializer && !p.dotDotDotToken ? i : r), -1);
      const bare = ts.isArrowFunction(n) && ps.length === 1 && !sf.text.slice(n.getStart(), ps[0].getEnd() + 1).includes("(") && sf.text.slice(n.getStart(), n.equalsGreaterThanToken.getStart()).indexOf("(") < 0;
      if (bare) e.add(ps[0].getStart(), "(", 1);
      n.parameters.forEach((p, i) => {
        if (p.type) return;
        const at = p.name.getEnd();
        if (p.dotDotDotToken) e.add(at, ": any[]", 0);
        else if (p.initializer || !ts.isIdentifier(p.name) || i < last || ts.isSetAccessor(n)) e.add(at, ": any", 0);
        else e.add(at, "?: any", 0);
      });
      if (bare) e.add(ps[0].getEnd(), ")", 0.5);
    }
    if (ts.isVariableDeclaration(n) && !n.type && ts.isIdentifier(n.name) && n.initializer && ts.isObjectLiteralExpression(n.initializer) && !n.initializer.properties.length) e.add(n.name.getEnd(), ": any", 0);
    if (ts.isClassLike(n)) {
      const own = new Set(n.members.filter((m) => m.name && !ts.isComputedPropertyName(m.name)).map((m) => m.name.text)), fresh = new Set();
      const scan = (m) => {
        if (ts.isClassLike(m) || ts.isFunctionDeclaration(m) || ts.isFunctionExpression(m)) return;
        if (ts.isBinaryExpression(m) && m.operatorToken.kind === K.EqualsToken && ts.isPropertyAccessExpression(m.left) && m.left.expression.kind === K.ThisKeyword && ts.isIdentifier(m.left.name)) { if (!own.has(m.left.name.text)) fresh.add(m.left.name.text); }
        ts.forEachChild(m, scan);
      };
      n.members.forEach((m) => { if (!(ts.getCombinedModifierFlags(m) & ts.ModifierFlags.Static)) ts.forEachChild(m, scan); });
      fresh.delete("constructor");
      if (fresh.size) e.add(n.members.pos, [...fresh].map((f) => `\n  declare ${f}: any;`).join("") + "\n", 0);
    }
    ts.forEachChild(n, walk);
  })(sf);
  return e.apply(text);
}

/** Adds the type that makes the complaint `d` go away; false when only the whole line can be excused. */
function soften(ts, program, sf, d, edits) {
  const K = ts.SyntaxKind, end = d.start + d.length;
  let node = sf;
  for (;;) { let next = null; ts.forEachChild(node, (c) => { if (!next && c.getStart(sf) <= d.start && c.getEnd() >= end) next = c; }); if (!next) break; node = next; }
  const cast = (x) => {
    while (ts.isParenthesizedExpression(x)) x = x.expression;
    if (ts.isAsExpression(x) || x.kind === K.SuperKeyword || !ts.isExpression(x) || ts.isSpreadElement(x) || ts.isOmittedExpression(x)) return false;
    if (x.parent && ts.isAsExpression(x.parent) && x.parent.type.kind === K.AnyKeyword) return false;
    const id = x.pos + ":" + x.end;
    if (edits.wrapped.has(id)) return true;
    edits.wrapped.add(id);
    const simple = ts.isLeftHandSideExpression(x);
    edits.add(x.getStart(sf), simple ? "(" : "((", 1); edits.add(x.getEnd(), simple ? " as any)" : ") as any)", 0);
    return true;
  };
  const loosen = (x) => { // the variable behind x becomes `any`, else this use of it
    if (ts.isIdentifier(x)) {
      const s = program.getTypeChecker().getSymbolAtLocation(x), v = s && s.valueDeclaration;
      if (v && ts.isVariableDeclaration(v) && v.getSourceFile() === sf && !v.type && ts.isIdentifier(v.name) && !ts.isForInStatement(v.parent.parent) && !ts.isForOfStatement(v.parent.parent)) {
        if (!edits.wrapped.has("v" + v.pos)) { edits.wrapped.add("v" + v.pos); edits.add(v.name.getEnd(), ": any", 0); }
        return true;
      }
    }
    return cast(x);
  };
  const p = node.parent;
  if (!p) return false;
  switch (d.code) {
    case 2339: case 2551: case 2550: case 2568: case 2576: case 2341: case 2445: case 2540: case 2729: case 18013:
      if (ts.isPropertyAccessExpression(p) && p.name === node) return loosen(p.expression);
      if (ts.isPropertyAccessExpression(node)) return loosen(node.expression);
      for (let b = node; b; b = b.parent) {
        if (ts.isVariableDeclaration(b) && b.initializer) return cast(b.initializer);
        if (ts.isBinaryExpression(b) && b.operatorToken.kind === K.EqualsToken) return cast(b.right);
        if (ts.isStatement(b)) break;
      }
      return false;
    case 7053: case 2538: case 7015: case 2537: case 4111: {
      const a = ts.isElementAccessExpression(node) ? node : ts.isElementAccessExpression(p) ? p : null;
      return a ? (d.code === 2538 ? cast(a.argumentExpression) : loosen(a.expression)) : false;
    }
    case 2554: case 2555: case 2556: case 2349: case 2351: case 2348: case 2769: case 2721: case 2722: case 2350: case 2674: case 2511: {
      for (let c = node; c && !ts.isStatement(c); c = c.parent) if (ts.isCallExpression(c) || ts.isNewExpression(c) || ts.isTaggedTemplateExpression(c)) return ts.isTaggedTemplateExpression(c) ? cast(c.tag) : cast(c.expression);
      return false;
    }
    case 2345: case 2362: case 2363: case 2356: case 2363: case 2461: case 2488: case 2495: case 2548: case 2549: case 2571: case 2531: case 2532: case 2533: case 18046: case 18047: case 18048: case 2698: case 2407: case 2406: case 2360: case 2361: case 2358: case 2359: case 2638: case 2872: case 2873: case 2869: case 2774: case 2801:
      return ts.isExpression(node) ? cast(node) : false;
    case 2365: case 2367: case 2447: case 2869: case 2678:
      return ts.isBinaryExpression(node) ? cast(node.left) : ts.isExpression(node) ? cast(node) : false;
    case 2322: case 2739: case 2740: case 2741: case 2559: case 2696: case 2353: case 2820: case 2872: case 2412: case 2719: case 2326: case 2416: case 2415:
      for (let b = node; b; b = b.parent) {
        if (ts.isBinaryExpression(b) && b.operatorToken.kind >= K.EqualsToken && b.operatorToken.kind <= K.CaretEqualsToken) return b.operatorToken.kind === K.EqualsToken ? cast(b.right) : loosen(b.left);
        if ((ts.isPropertyAssignment(b) || ts.isVariableDeclaration(b)) && b.initializer) return cast(b.initializer);
        if (ts.isPropertyDeclaration(b) && b.name && !b.type && !ts.isComputedPropertyName(b.name)) { edits.add(b.name.getEnd(), ": any", 0); return true; }
        if (ts.isPrefixUnaryExpression(b) || ts.isPostfixUnaryExpression(b)) return loosen(b.operand);
        if (ts.isReturnStatement(b) && b.expression) return cast(b.expression);
        if (ts.isStatement(b)) break;
      }
      return ts.isExpression(node) && !ts.isIdentifier(node) ? cast(node) : false;
  }
  return false;
}

/** Where the two programs differ, parentheses aside; empty when they do not. */
function differs(ts, a, b) {
  const kids = (n) => { const r = []; n.forEachChild((c) => { r.push(c); }); return r; };
  const bare = (n) => { while (ts.isParenthesizedExpression(n)) n = n.expression; return n; };
  const todo = [[a, b]];
  while (todo.length) {
    let [x, y] = todo.pop(); x = bare(x); y = bare(y);
    const l = kids(x), r = kids(y);
    if (x.kind !== y.kind || l.length !== r.length || ((ts.isIdentifier(x) || ts.isPrivateIdentifier(x) || ts.isLiteralExpression(x) || ts.isTemplateLiteralToken(x)) && x.text !== y.text) || (x.operator !== undefined && x.operator !== y.operator) || (ts.isVariableDeclarationList(x) && (x.flags & 7) !== (y.flags & 7))) return `${a.text.slice(x.pos, x.end).trim().slice(0, 80)} | ${b.text.slice(y.pos, y.end).trim().slice(0, 80)}`;
    for (let i = 0; i < l.length; i++) todo.push([l[i], r[i]]);
  }
  return "";
}

const cfg = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const ts = require(cfg.typescript);
let report;
try { report = (cfg.target === "javascript" ? erase : annotate)(ts, cfg); } catch (e) { report = { status: "rejected", errors: [String(e.stack || e)] }; }
fs.mkdirSync(cfg.outDir, { recursive: true });
const files = report.files || {};
for (const [rel, text] of Object.entries(files)) { const p = path.join(cfg.outDir, rel); fs.mkdirSync(path.dirname(p), { recursive: true }); fs.writeFileSync(p, text); }
fs.writeFileSync(path.join(cfg.outDir, "report.json"), JSON.stringify({ ...report, files: Object.keys(files).sort() }));
process.exit(report.status === "translated" ? 0 : 1);

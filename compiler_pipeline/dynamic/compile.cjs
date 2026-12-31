"use strict";
/* Whole programs of JavaScript or TypeScript to C, C++, Java, C#, Rust or Python, with JavaScript's own behaviour.
 * usage: node compile.cjs config.json   { typescript, sources, entry, target, outDir, library, cache } */
const fs = require("fs");
const path = require("path");
const crypto = require("crypto");
const { createLowerer, LowerError } = require("./lower.cjs");
const { print, ident, quote } = require("./backends.cjs");

const EXTS = [".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs", ".json"];
const BUILTIN = new Set(["path", "path/posix", "path/win32", "util", "util/types", "events", "assert", "assert/strict", "fs", "os", "querystring", "timers", "timers/promises", "process", "buffer", "console", "perf_hooks"]);
const PARTIAL = new Set(["fs", "os", "util"]);
const GLOBALS = new Set("globalThis global Object Function Array String Number Boolean Symbol BigInt Math JSON RegExp Date Map Set WeakMap WeakSet WeakRef FinalizationRegistry Promise Reflect Proxy Iterator Error TypeError RangeError SyntaxError ReferenceError EvalError URIError AggregateError ArrayBuffer Buffer TextEncoder TextDecoder btoa atob structuredClone performance parseInt parseFloat isNaN isFinite encodeURIComponent encodeURI decodeURIComponent decodeURI escape unescape setTimeout setInterval setImmediate clearTimeout clearInterval clearImmediate queueMicrotask console process undefined NaN Infinity Uint8Array Int8Array Uint8ClampedArray Int16Array Uint16Array Int32Array Uint32Array Float32Array Float64Array".split(" "));
// Names that Node.js has and the output does not: reaching one stops the program.
const UNMAPPED = new Set("fetch URL URLSearchParams Headers Request Response FormData Blob File AbortController AbortSignal Event EventTarget MessageChannel MessagePort MessageEvent BroadcastChannel WebSocket ReadableStream WritableStream TransformStream CompressionStream DecompressionStream TextDecoderStream TextEncoderStream Intl WebAssembly crypto Crypto CryptoKey SubtleCrypto DOMException DataView SharedArrayBuffer Atomics BigInt64Array BigUint64Array navigator Navigator CustomEvent Performance PerformanceObserver EventSource Storage".split(" "));

function existing(p) { try { return fs.statSync(p).isFile() ? p : null; } catch (_) { return null; } }
function resolveFile(from, spec) {
  const base = path.resolve(path.dirname(from), spec);
  const swaps = [base];
  if (/\.jsx?$/.test(base)) swaps.push(base.replace(/\.js(x?)$/, ".ts$1"), base.replace(/\.js$/, ".tsx"));
  if (/\.mjs$/.test(base)) swaps.push(base.replace(/\.mjs$/, ".mts"));
  if (/\.cjs$/.test(base)) swaps.push(base.replace(/\.cjs$/, ".cts"));
  for (const s of swaps) { const f = existing(s); if (f && EXTS.includes(path.extname(f).toLowerCase())) return f; }
  for (const e of EXTS) { const f = existing(base + e); if (f && !f.endsWith(".d.ts")) return f; }
  for (const e of EXTS) { const f = existing(path.join(base, "index" + e)); if (f) return f; }
  return null;
}

/**
 * `super.x` and `super.x = v` become calls of __superGet and __superSet: TypeScript's own ES5 looks x up on the parent's
 * prototype with that prototype as `this`, so accessors of the parent see the wrong object.
 */
const SUPER_HELPERS = "\nfunction __superGet(o, t, k) { return Reflect.get(o, k, t); }\nfunction __superSet(o, t, k, v) { Reflect.set(o, k, v, t); return v; }\n";
function superAccess(ts) {
  const K = ts.SyntaxKind, compound = { [K.PlusEqualsToken]: K.PlusToken, [K.MinusEqualsToken]: K.MinusToken, [K.AsteriskEqualsToken]: K.AsteriskToken, [K.SlashEqualsToken]: K.SlashToken };
  const isSuper = (n) => (ts.isPropertyAccessExpression(n) || ts.isElementAccessExpression(n)) && n.expression.kind === K.SuperKeyword;
  return (context) => (file) => {
    const f = context.factory;
    const call = (name, args) => f.createCallExpression(f.createPropertyAccessExpression(f.createSuper(), name), undefined, args);
    const key = (n) => ts.isPropertyAccessExpression(n) ? f.createStringLiteral(n.name.text) : ts.visitNode(n.argumentExpression, visit);
    const visit = (n) => {
      if (ts.isCallExpression(n) && isSuper(n.expression)) return f.updateCallExpression(n, n.expression, n.typeArguments, ts.visitNodes(n.arguments, visit));
      if (ts.isBinaryExpression(n) && isSuper(n.left)) {
        const op = n.operatorToken.kind, value = ts.visitNode(n.right, visit);
        if (op === K.EqualsToken) return call("__superSet", [key(n.left), value]);
        if (compound[op] && ts.isPropertyAccessExpression(n.left)) return call("__superSet", [key(n.left), f.createBinaryExpression(call("__superGet", [key(n.left)]), compound[op], value)]);
      }
      if (isSuper(n)) return call("__superGet", [key(n)]);
      return ts.visitEachChild(n, visit, context);
    };
    return ts.visitNode(file, visit);
  };
}

/** What ES5 loses: a function in a list, which is data that programs also print, keeps its source text; a class needs `new`. */
const TEXT_HELPER = "\nfunction __fnText(f, s) { return Object.defineProperty(f, \"__text\", { value: s }); }\n";
// A class without a name has that of what it is assigned to, or none; ES5 gives it one such as class_1.
const NAME_HELPER = "\nfunction __named(C, n) { return Object.defineProperty(C, \"name\", { value: n, configurable: true }); }\n";
function functionTexts(ts) {
  return (context) => (file) => {
    const f = context.factory, names = new Map();
    const named = (n, made) => !ts.isClassExpression(n) || n.name || n.members.some((m) => m.name && m.name.text === "name" && (m.modifiers || []).some((x) => x.kind === ts.SyntaxKind.StaticKeyword)) ? made
      : f.createCallExpression(f.createIdentifier("__named"), undefined, [made, f.createStringLiteral(names.get(n) || "")]);
    const visit = (n) => {
      const value = ts.isVariableDeclaration(n) || ts.isPropertyAssignment(n) || ts.isPropertyDeclaration(n) ? n.initializer : ts.isBinaryExpression(n) && n.operatorToken.kind === ts.SyntaxKind.EqualsToken ? n.right : undefined;
      const to = value && ts.isClassExpression(value) ? n.name || n.left : undefined;
      if (to && (ts.isIdentifier(to) || ts.isStringLiteral(to))) names.set(value, to.text);
      const seen = ts.visitEachChild(n, visit, context), mark = () => f.createExpressionStatement(f.createStringLiteral("use new"));
      if (ts.isConstructorDeclaration(n) && n.body) return f.updateConstructorDeclaration(seen, seen.modifiers, seen.parameters, f.updateBlock(seen.body, [mark(), ...seen.body.statements]));
      if (ts.isClassLike(n) && !n.members.some((m) => ts.isConstructorDeclaration(m) && m.body) && !(n.heritageClauses || []).some((h) => h.token === ts.SyntaxKind.ExtendsKeyword)) {
        const members = [f.createConstructorDeclaration(undefined, [], f.createBlock([mark()], true)), ...seen.members];
        return named(n, ts.isClassDeclaration(n) ? f.updateClassDeclaration(seen, seen.modifiers, seen.name, seen.typeParameters, seen.heritageClauses, members) : f.updateClassExpression(seen, seen.modifiers, seen.name, seen.typeParameters, seen.heritageClauses, members));
      }
      if (ts.isClassExpression(n)) return named(n, seen);
      if (!ts.isArrayLiteralExpression(n)) return seen;
      return f.updateArrayLiteralExpression(seen, seen.elements.map((x, i) => {
        const from = n.elements[i];
        return ts.isFunctionExpression(from) || ts.isArrowFunction(from) ? f.createCallExpression(f.createIdentifier("__fnText"), undefined, [x, f.createStringLiteral(from.getText(file))]) : x;
      }));
    };
    return ts.visitNode(file, visit);
  };
}

/** ES5 has only functions, which can be called without `new`: the constructor of a class checks it before anything else. */
function needsNew(text) {
  const check = (name) => `if (!(this instanceof ${name})) throw new TypeError("Class constructor " + ${name}.name + " cannot be invoked without 'new'");`;
  return text.replace(/(function ([\w$]+)\([^()]*\) \{\s*)"use new";/g, (_, head, name) => head + check(name))
    .replace(/(function ([\w$]+)\(\) \{\s*)(?=(?:return|var _this =) (?:_super !== null && _super\.apply\(this, arguments\)|_super\.apply\(this, __spreadArray\(\[\], __read\(arguments\), false\)\)) \|\| this;)/g, (_, head, name) => head + check(name) + " ");
}

function toEs5(ts, file, text, texts) {
  const ext = path.extname(file).toLowerCase();
  if (text.charCodeAt(0) === 0xfeff) text = text.slice(1);
  if (text.startsWith("#!")) text = "//" + text;
  if (ext === ".json") { // as text in pieces: a big literal would become a function that is too large for some targets
    const json = JSON.stringify(JSON.parse(text)), parts = [];
    for (let i = 0; i < json.length; i += 8000) parts.push(JSON.stringify(json.slice(i, i + 8000)).replace(/[\u2028\u2029]/g, (c) => "\\u" + c.charCodeAt(0).toString(16)));
    return `module.exports = JSON.parse([${parts.join(", ")}].join(""));`;
  }
  const options = {
    target: ts.ScriptTarget.ES5, module: ts.ModuleKind.CommonJS, downlevelIteration: true, esModuleInterop: true, allowJs: true, jsx: ts.JsxEmit.React,
    experimentalDecorators: true, removeComments: true, ignoreDeprecations: "5.0", useDefineForClassFields: true, newLine: ts.NewLineKind.LineFeed,
  };
  const attempt = (name) => ts.transpileModule(text, { compilerOptions: options, fileName: name, reportDiagnostics: true, transformers: { before: [...(texts ? [functionTexts(ts)] : []), ...(/\bsuper\s*[.[]/.test(text) ? [superAccess(ts)] : [])] } });
  let r = attempt(file.replace(/\.[cm]([jt]s)$/, ".$1")); // by their own names these would keep `export`
  // JavaScript allows octal escapes and literals where TypeScript does not; their values are the same.
  let bad = (r.diagnostics || []).filter((d) => d.category === ts.DiagnosticCategory.Error && !(/js/.test(ext) && [1121, 1487, 1488].includes(d.code)));
  if (bad.length && /\.[cm]?jsx?$/.test(ext)) { // JavaScript with type annotations
    const typed = attempt(file.replace(/\.[^.]+$/, ".tsx"));
    if (!(typed.diagnostics || []).some((d) => d.category === ts.DiagnosticCategory.Error)) { r = typed; bad = []; }
  }
  if (bad.length) {
    const d = bad[0], at = d.file && d.start !== undefined ? ":" + (d.file.getLineAndCharacterOfPosition(d.start).line + 1) : "";
    throw new LowerError(`${path.basename(file)}${at}: ${ts.flattenDiagnosticMessageText(d.messageText, " ")}`);
  }
  if (texts) r.outputText = needsNew(r.outputText);
  const out = r.outputText.replace(/([\w$.]+)\.__super(Get|Set)\.call\(/g, "__super$2($1, ");
  return out + (out === r.outputText ? "" : SUPER_HELPERS) + (/\b__fnText\(/.test(out) ? TEXT_HELPER : "") + (/\b__named\(/.test(out) ? NAME_HELPER : "");
}

function compileText(ts, title, text, unit, params) {
  const sf = ts.createSourceFile("m.js", text, ts.ScriptTarget.ES2022, true, ts.ScriptKind.JS);
  const bad = (sf.parseDiagnostics || []).filter((d) => ![1121, 1487, 1488].includes(d.code)); // octal, as in toEs5
  if (bad.length) throw new LowerError("lowered code does not parse: " + ts.flattenDiagnosticMessageText(bad[0].messageText, " "));
  const lowerer = createLowerer(ts, unit);
  const { functions } = lowerer.module(sf, params);
  return { title, cls: unit.cls, functions };
}

/** What `make` gives, kept in the cache directory by the text of everything it depends on: this engine, TypeScript and `parts`. */
let cacheDir = null, engine = null;
function cached(ts, parts, make) {
  if (!cacheDir) return make();
  if (engine === null) engine = ["compile.cjs", "lower.cjs", "backends.cjs"].map((f) => fs.readFileSync(path.join(__dirname, f), "utf8"));
  const hash = crypto.createHash("sha256");
  for (const p of [ts.version, ...engine, ...parts]) hash.update(`${p.length}:`).update(p);
  const file = path.join(cacheDir, hash.digest("hex") + ".json");
  try { return JSON.parse(fs.readFileSync(file, "utf8")); } catch (_) { /* not there yet */ }
  const value = make();
  try {
    fs.mkdirSync(cacheDir, { recursive: true });
    fs.writeFileSync(`${file}.${process.pid}`, JSON.stringify(value));
    fs.renameSync(`${file}.${process.pid}`, file);
  } catch (_) { /* the cache only saves time */ }
  return value;
}
const LARGE = 60000; // the runtimes of Python and Java, which are the same in every program

let preludeSource = null;
function prelude(ts, lang) {
  if (preludeSource === null) preludeSource = ["prelude.js", "prelude2.js", "prelude3.js"].map((f) => fs.readFileSync(path.join(__dirname, f), "utf8")).join("\n");
  return cached(ts, ["prelude", lang, preludeSource], () => preludeText(ts, lang));
}
function preludeText(ts, lang) {
  const unit = { cls: lang === "rust" || lang === "python" ? "prelude" : "Prelude", strict: true, natives: true, traps: {}, globals: new Set(), resolve: () => null };
  const mod = compileText(ts, "The JavaScript standard library, compiled from ES5.", preludeSource, unit, []);
  if (unit.globals.size) throw new Error("prelude uses undeclared names: " + [...unit.globals].join(", "));
  return print(lang, mod);
}

const SUFFIX = { java: ".java", csharp: ".cs", python: ".py", c: ".c", cpp: ".cpp", rust: ".rs" };

function translate(cfg, ts) {
  cacheDir = cfg.cache || null;
  const lang = cfg.target, outDir = cfg.outDir, errors = [], traps = {}, files = {};
  const roots = cfg.sources.map((p) => path.resolve(p)).filter((p) => EXTS.includes(path.extname(p).toLowerCase()) && !p.endsWith(".d.ts"));
  const own = !roots.some((p) => /^(py|j)rt\.js$/.test(path.basename(p))); // else the lists come from Python or Java
  const queue = [...roots], texts = new Map(), links = new Map();
  while (queue.length) {
    const f = queue.shift();
    if (texts.has(f)) continue;
    let text = "";
    try { const from = fs.readFileSync(f, "utf8"), lower = () => toEs5(ts, f, from, own); text = from.length < LARGE ? lower() : cached(ts, ["es5", String(own), path.basename(f), from], lower); } catch (e) { errors.push(e instanceof LowerError ? e.message : `${path.basename(f)}: ${e.message}`); }
    texts.set(f, text); links.set(f, new Map());
    const re = /\brequire\(\s*(?:"([^"]+)"|'([^']+)')\s*\)/g;
    for (let m; (m = re.exec(text));) {
      const spec = m[1] || m[2];
      if (!/^\.\.?(\/|$)/.test(spec)) continue;
      const t = resolveFile(f, spec);
      if (t) { links.get(f).set(spec, t); if (!texts.has(t)) queue.push(t); }
    }
  }
  if (errors.length) return { status: "source_error", errors, files: [], traps };
  const all = [...texts.keys()];
  let common = path.dirname(all[0]);
  for (const f of all) while (!(f + path.sep).startsWith(common.endsWith(path.sep) ? common : common + path.sep)) common = path.dirname(common);
  const ids = new Map(all.map((f) => [f, path.relative(common, f).split(path.sep).join("/")]));
  const taken = new Set(["js", "prelude", "main", "modules", "js_runtime", "js_math", "jsmath", "lib"]);
  const mods = [];
  for (const f of all) {
    const id = ids.get(f);
    let cls = ident(id.replace(/[^A-Za-z0-9]+/g, "_").replace(/^_+/, ""), lang).slice(0, 80), base = cls;
    if (lang === "rust" || lang === "python") base = cls = cls.toLowerCase();
    if (lang === "python" && /^test_|_test$/.test(cls)) base = cls = "m_" + cls + "_"; // pytest would collect it
    for (let i = 2; taken.has(cls.toLowerCase()); i++) cls = base + "_" + i;
    taken.add(cls.toLowerCase());
    const unit = {
      cls, strict: false, natives: false, traps: {}, globals: new Set(),
      resolve: (spec) => {
        const own = links.get(f).get(spec);
        if (own) return ids.get(own);
        const name = spec.replace(/^node:/, "");
        return BUILTIN.has(name) ? name : null;
      },
    };
    try {
      const make = () => {
        const mod = compileText(ts, id, texts.get(f), unit, ["exports", "require", "module", "__filename", "__dirname"]);
        return { text: print(lang, mod), traps: unit.traps, globals: [...unit.globals] };
      };
      const done = texts.get(f).length < LARGE || links.get(f).size ? make() : cached(ts, ["module", lang, cls, id, texts.get(f)], make);
      unit.traps = done.traps;
      unit.globals = done.globals;
      files[(lang === "rust" ? "src/" : "") + cls + SUFFIX[lang]] = done.text;
      mods.push({ id, cls });
    } catch (e) {
      errors.push(`${id}: unsupported ${e instanceof LowerError ? e.message : e.stack}`);
    }
    for (const g of unit.globals) if (UNMAPPED.has(g)) traps[g] = "global of Node.js without a counterpart";
    for (const [k, v] of Object.entries(unit.traps)) traps[k] = v;
  }
  if (errors.length) return { status: "rejected", errors, files: [], traps };
  const entry = ids.get(path.resolve(cfg.entry)) || mods[0].id;
  Object.assign(files, shell(ts, lang, mods, entry, cfg.library));
  fs.mkdirSync(outDir, { recursive: true });
  for (const [rel, text] of Object.entries(files)) { const p = path.join(outDir, rel); fs.mkdirSync(path.dirname(p), { recursive: true }); fs.writeFileSync(p, text); }
  return { status: "translated", errors: [], files: Object.keys(files).sort(), traps, counts: { modules: mods.length } };
}

/** The runtime, the standard library and the start of the program. */
function shell(ts, lang, mods, entry, library) {
  const rt = (f) => fs.readFileSync(path.join(__dirname, "runtime", f), "utf8");
  const un = JSON.stringify([...UNMAPPED].join(" "));
  // the C library computes the functions of math for a Python program, as for CPython; all others get those of V8
  const system = mods.some((m) => /(^|\/)pyrt\.js$/.test(m.id));
  const names = (s) => (system ? s.replace(/(SYSTEM_MATH(?:: bool)?(?: =)? )(false|False|0)\b/, (_, a, b) => a + { false: "true", False: "True", 0: "1" }[b]) : s).replace("@UNMAPPED@", un.slice(1, -1));
  const lib = prelude(ts, lang);
  if (lang === "java") {
    const load = mods.map((m) => `        Js.define(${quote(m.id)}, ${m.cls}::load);`).join("\n");
    const f = {
      "Js.java": names(rt("Js.java")), "JsMath.java": rt("JsMath.java"), "Prelude.java": lib,
      "Modules.java": `/** Every module of the program; \`require\` gives the exports of one. */\nfinal class Modules {\n    static {\n        Js.start(Prelude::load);\n${load}\n    }\n    static Object require(String id) {\n        return Js.require(id);\n    }\n    static void run(String id) {\n        Js.run(id);\n    }\n}\n`,
    };
    if (!library) f["Main.java"] = `final class Main {\n    public static void main(String[] args) {\n        Js.argv = args;\n        Js.guard(() -> Modules.run(${quote(entry)}));\n    }\n}\n`;
    return f;
  }
  if (lang === "csharp") {
    const load = mods.map((m) => `        Js.define(${quote(m.id)}, ${m.cls}.load);`).join("\n");
    const f = {
      "Js.cs": names(rt("Js.cs")), "JsMath.cs": rt("JsMath.cs"), "Prelude.cs": lib,
      "Modules.cs": `/// <summary>Every module of the program; require gives the exports of one.</summary>\npublic static class Modules {\n    static Modules() {\n        Js.start(Prelude.load);\n${load}\n    }\n    public static object require(string id) { return Js.require(id); }\n    public static void run(string id) { Js.run(id); }\n}\n`,
      "Migrated.csproj": `<Project Sdk="Microsoft.NET.Sdk">\n  <PropertyGroup>\n    <TargetFramework>net8.0</TargetFramework>\n    <RollForward>LatestMajor</RollForward>\n    <OutputType>${library ? "Library" : "Exe"}</OutputType>\n    <Nullable>disable</Nullable>\n    <ImplicitUsings>disable</ImplicitUsings>\n    <InvariantGlobalization>true</InvariantGlobalization>\n    <TreatWarningsAsErrors>false</TreatWarningsAsErrors>\n    <UseAppHost>false</UseAppHost>\n    <EnableDefaultItems>false</EnableDefaultItems>\n    <GenerateAssemblyInfo>false</GenerateAssemblyInfo>\n  </PropertyGroup>\n  <ItemGroup>\n    <Compile Include="*.cs" />\n  </ItemGroup>\n</Project>\n`,
    };
    if (!library) f["Main.cs"] = `internal static class Program {\n    private static void Main(string[] args) {\n        Js.argv = args;\n        Js.guard(() => Modules.run(${quote(entry)}));\n    }\n}\n`;
    return f;
  }
  if (lang === "python") {
    const load = mods.map((m) => `js.define(${quote(m.id)}, ${m.cls}.load)`).join("\n");
    const f = {
      "js_runtime.py": names(rt("js_runtime.py")), "js_math.py": rt("js_math.py"), "prelude.py": lib,
      "modules.py": `"""Every module of the program; \`require\` gives the exports of one."""\nimport js_runtime as js\nimport prelude\n${mods.map((m) => "import " + m.cls).join("\n")}\n\njs.start(prelude.load)\n${load}\n\n\ndef require(name):\n    return js.require(name)\n`,
    };
    if (!library) f["main.py"] = `import js_runtime as js\nimport modules\n\nif __name__ == "__main__":\n    js.guard(${quote(entry)})\n`;
    return f;
  }
  if (lang === "c" || lang === "cpp") {
    const x = SUFFIX[lang];
    const f = {
      "js_runtime.h": rt("js_runtime.h"), ["js_runtime" + x]: names(rt("js_runtime.c")), ["js_math" + x]: rt("js_math.c"), ["prelude" + x]: lib,
      ["modules" + x]: `/* Every module of the program; js_require gives the exports of one. */\n#include "js_runtime.h"\n\nVal js_module_Prelude(void);\n${mods.map((m) => `Val js_module_${m.cls}(void);`).join("\n")}\n\nvoid js_modules(void) {\n    js_init();\n    js_start(js_module_Prelude());\n${mods.map((m) => `    js_define(${quote(m.id)}, js_module_${m.cls}());`).join("\n")}\n}\n`,
    };
    if (!library) f["main" + x] = `#include "js_runtime.h"\n\nint main(int argc, char **argv) {\n    js_boot(argc, argv);\n    return js_main(js_modules, ${quote(entry)});\n}\n`;
    return f;
  }
  const load = mods.map((m) => `    js::module(${quote(m.id)}, ${m.cls}::module());`).join("\n");
  const list = ["prelude", ...mods.map((m) => m.cls)].map((m) => `mod ${m};`).join("\n");
  const head = `#![forbid(unsafe_code)]\n#![allow(warnings)]\n#[macro_use]\npub mod js;\nmod js_math;\n${list}\n\n/// Every module of the program; \`js::require\` gives the exports of one.\npub fn modules() {\n    js::start(prelude::module());\n${load}\n}\n`;
  return {
    "Cargo.toml": `[package]\nname = "migrated"\nversion = "0.1.0"\nedition = "2021"\n\n[dependencies]\n\n[profile.dev]\ndebug = 0\n\n[profile.release]\nopt-level = 0\n\n[workspace]\n`,
    "src/js.rs": names(rt("js.rs")), "src/js_math.rs": rt("js_math.rs"), "src/prelude.rs": lib,
    ...(library ? { "src/lib.rs": head } : { "src/main.rs": head + `\nfn main() {\n    std::thread::Builder::new().stack_size(1 << 30).spawn(|| {\n        modules();\n        js::run(${quote(entry)});\n    }).unwrap().join().unwrap_or_else(|_| std::process::exit(101));\n}\n` }),
  };
}

function runConfig(file) {
  const cfg = JSON.parse(fs.readFileSync(file, "utf8"));
  const ts = require(cfg.typescript);
  let report;
  try { report = translate(cfg, ts); } catch (e) { report = { status: "rejected", errors: [String(e.stack || e)], files: [], traps: {} }; }
  fs.mkdirSync(cfg.outDir, { recursive: true });
  fs.writeFileSync(path.join(cfg.outDir, "report.json"), JSON.stringify(report));
  return report.status === "translated" ? 0 : 1;
}

module.exports = { translate, prelude };
if (require.main === module) process.exit(runConfig(process.argv[2]));

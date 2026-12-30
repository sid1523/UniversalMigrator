"use strict";
const fs = require("fs");
const path = require("path");

const PY_KEYWORDS = new Set([
  "False", "None", "True", "and", "as", "assert", "async", "await", "break", "class",
  "continue", "def", "del", "elif", "else", "except", "finally", "for", "from", "global",
  "if", "import", "in", "is", "lambda", "nonlocal", "not", "or", "pass", "raise",
  "return", "try", "while", "with", "yield", "match", "case", "type", "self", "cls",
]);

function safeId(name) {
  const clean = String(name).replace(/\$/g, "_d_");
  return PY_KEYWORDS.has(clean) ? clean + "_" : clean;
}

function pyStr(s) {
  return JSON.stringify(String(s));
}

const libSourceFileCache = new Map();

function createCachedCompilerHost(ts, compilerOptions, tsPathHint) {
  const host = ts.createCompilerHost(compilerOptions);
  let libDirNorm = null;
  try {
    const defLibLoc = typeof host.getDefaultLibLocation === "function"
      ? host.getDefaultLibLocation()
      : path.dirname(ts.getDefaultLibFilePath(compilerOptions));
    if (defLibLoc) {
      libDirNorm = path.normalize(defLibLoc).toLowerCase();
      if (!libDirNorm.endsWith(path.sep)) libDirNorm += path.sep;
    }
  } catch (_) {
    libDirNorm = null;
  }
  if (!libDirNorm && tsPathHint) {
    libDirNorm = path.normalize(path.dirname(path.resolve(tsPathHint))).toLowerCase();
    if (!libDirNorm.endsWith(path.sep)) libDirNorm += path.sep;
  }
  const origGetSourceFile = host.getSourceFile.bind(host);
  host.getSourceFile = (fileName, languageVersionOrOptions, onError, shouldCreateNewSourceFile) => {
    if (!shouldCreateNewSourceFile && libDirNorm && fileName) {
      const norm = path.normalize(fileName).toLowerCase();
      if (norm.endsWith(".d.ts") && norm.startsWith(libDirNorm)) {
        const langVer = typeof languageVersionOrOptions === "object" && languageVersionOrOptions !== null
          ? languageVersionOrOptions.languageVersion
          : languageVersionOrOptions;
        const cacheKey = `${ts.version || ""}:${langVer}:${norm}`;
        let cached = libSourceFileCache.get(cacheKey);
        if (!cached) {
          cached = origGetSourceFile(fileName, languageVersionOrOptions, onError, shouldCreateNewSourceFile);
          if (cached) libSourceFileCache.set(cacheKey, cached);
        }
        return cached;
      }
    }
    return origGetSourceFile(fileName, languageVersionOrOptions, onError, shouldCreateNewSourceFile);
  };
  return host;
}

function translateConfig(cfg, ts) {
  const outDir = cfg.outDir;
  fs.mkdirSync(outDir, { recursive: true });

  const rawRoots = cfg.sources.map((p) => path.resolve(p));
  const entry = path.resolve(cfg.entry);
  const compilerOptions = {
    allowJs: true,
    checkJs: false,
    target: ts.ScriptTarget.ES2022,
    module: ts.ModuleKind.ESNext,
    moduleResolution: ts.ModuleResolutionKind.Node10,
    noEmit: true,
    skipLibCheck: true,
    types: [],
  };

  // Discover relative ESM and CommonJS dependencies transitively (cycle-safe, deterministic).
  const REL_EXTS = [".ts", ".tsx", ".mts", ".cts", ".js", ".cjs", ".mjs"];
  function resolveRelativeModule(specifier, fromFile) {
    if (!specifier || (!specifier.startsWith("./") && !specifier.startsWith("../") && specifier !== "." && specifier !== "..")) {
      return null;
    }
    const baseDir = path.dirname(fromFile);
    const candidate = path.resolve(baseDir, specifier);
    try {
      if (fs.existsSync(candidate) && fs.statSync(candidate).isFile()) {
        return path.normalize(candidate);
      }
    } catch (_) {}
    for (const ext of REL_EXTS) {
      const withExt = candidate + ext;
      try {
        if (fs.existsSync(withExt) && fs.statSync(withExt).isFile()) {
          return path.normalize(withExt);
        }
      } catch (_) {}
    }
    const tsRes = ts.resolveModuleName(specifier, fromFile, compilerOptions, ts.sys);
    if (tsRes.resolvedModule && !tsRes.resolvedModule.isExternalLibraryImport) {
      const rf = path.normalize(tsRes.resolvedModule.resolvedFileName);
      if (fs.existsSync(rf) && !rf.toLowerCase().endsWith(".d.ts")) {
        return rf;
      }
    }
    try {
      if (fs.existsSync(candidate) && fs.statSync(candidate).isDirectory()) {
        for (const ext of REL_EXTS) {
          const idxFile = path.join(candidate, "index" + ext);
          if (fs.existsSync(idxFile) && fs.statSync(idxFile).isFile()) {
            return path.normalize(idxFile);
          }
        }
      }
    } catch (_) {}
    return null;
  }

  function extractModuleSpecifiers(filePath) {
    const specs = [];
    let text;
    try {
      text = fs.readFileSync(filePath, "utf8");
    } catch (_) {
      return specs;
    }
    const sf = ts.createSourceFile(filePath, text, ts.ScriptTarget.ES2022, false);
    function scan(n) {
      if ((ts.isImportDeclaration(n) || ts.isExportDeclaration(n)) && n.moduleSpecifier && ts.isStringLiteral(n.moduleSpecifier)) {
        specs.push(n.moduleSpecifier.text);
      } else if (
        ts.isCallExpression(n) &&
        ts.isIdentifier(n.expression) &&
        n.expression.text === "require" &&
        n.arguments.length >= 1 &&
        (ts.isStringLiteral(n.arguments[0]) || ts.isNoSubstitutionTemplateLiteral(n.arguments[0]))
      ) {
        specs.push(n.arguments[0].text);
      }
      ts.forEachChild(n, scan);
    }
    scan(sf);
    return specs;
  }

  const discoveredByNorm = new Map();
  const discoveryQueue = [];
  for (const rf of [...rawRoots, entry]) {
    if (!fs.existsSync(rf)) continue;
    const norm = path.normalize(rf).toLowerCase();
    if (!discoveredByNorm.has(norm)) {
      discoveredByNorm.set(norm, path.normalize(rf));
      discoveryQueue.push(path.normalize(rf));
    }
  }
  while (discoveryQueue.length > 0) {
    const cur = discoveryQueue.shift();
    for (const spec of extractModuleSpecifiers(cur)) {
      const target = resolveRelativeModule(spec, cur);
      if (!target) continue;
      const tn = target.toLowerCase();
      if (!discoveredByNorm.has(tn)) {
        discoveredByNorm.set(tn, target);
        discoveryQueue.push(target);
      }
    }
  }
  const rootFiles = [...discoveredByNorm.values()].sort((a, b) => a.toLowerCase().localeCompare(b.toLowerCase()));

  const host = createCachedCompilerHost(ts, compilerOptions, cfg.typescript);
  const program = ts.createProgram(rootFiles, compilerOptions, host);
  const checker = program.getTypeChecker();

  // Check syntactic diagnostics on user files.
  const userSet = new Set(rootFiles.map((f) => path.normalize(f).toLowerCase()));
  const srcErrors = [];
  for (const sf of program.getSourceFiles()) {
    const norm = path.normalize(sf.fileName).toLowerCase();
    if (!userSet.has(norm) || sf.isDeclarationFile) continue;
    for (const d of program.getSyntacticDiagnostics(sf)) {
      const pos = d.start != null ? sf.getLineAndCharacterOfPosition(d.start) : { line: 0 };
      const msg = ts.flattenDiagnosticMessageText(d.messageText, "\n");
      srcErrors.push(`${sf.fileName}:${pos.line + 1}: ${msg}`);
    }
  }
  if (srcErrors.length > 0) {
    const report = {
      status: "source_error",
      errors: srcErrors,
      traps: {},
      files: [],
      counts: { files: 0, functions: 0, classes: 0 },
    };
    fs.writeFileSync(path.join(outDir, "report.json"), JSON.stringify(report, null, 2));
    return { ok: true, rc: 2, status: "source_error", errors: srcErrors };
  }

  // Order user source files deterministically and cycle-safely by relative ESM + CJS edges.
  const sfByNorm = new Map();
  for (const sf of program.getSourceFiles()) {
    const norm = path.normalize(sf.fileName).toLowerCase();
    if (userSet.has(norm) && !sf.isDeclarationFile) sfByNorm.set(norm, sf);
  }
  function commonDir(paths) {
    if (paths.length === 0) return "";
    if (paths.length === 1) return path.dirname(paths[0]);
    const split = paths.map((p) => path.dirname(p).split(path.sep));
    const first = split[0];
    let len = first.length;
    for (let i = 1; i < split.length; i++) {
      let j = 0;
      while (j < len && j < split[i].length && first[j].toLowerCase() === split[i][j].toLowerCase()) j++;
      len = j;
    }
    return len > 0 ? first.slice(0, len).join(path.sep) : path.dirname(paths[0]);
  }
  const projectRoot = commonDir([...sfByNorm.values()].map((sf) => path.normalize(sf.fileName)));
  const modIdByNorm = new Map();
  for (const [norm, sf] of sfByNorm.entries()) {
    const rel = projectRoot ? path.relative(projectRoot, sf.fileName) : path.basename(sf.fileName);
    modIdByNorm.set(norm, rel.replace(/\\/g, "/"));
  }
  const depsByNorm = new Map();
  for (const [norm, sf] of sfByNorm.entries()) {
    const deps = [];
    const seenDep = new Set();
    function collectDep(n) {
      if ((ts.isImportDeclaration(n) || ts.isExportDeclaration(n)) && n.moduleSpecifier && ts.isStringLiteral(n.moduleSpecifier)) {
        const res = resolveRelativeModule(n.moduleSpecifier.text, sf.fileName);
        if (res) {
          const tn = res.toLowerCase();
          if (sfByNorm.has(tn) && !seenDep.has(tn)) {
            seenDep.add(tn);
            deps.push(tn);
          }
        }
      } else if (
        ts.isCallExpression(n) &&
        ts.isIdentifier(n.expression) &&
        n.expression.text === "require" &&
        n.arguments.length >= 1 &&
        (ts.isStringLiteral(n.arguments[0]) || ts.isNoSubstitutionTemplateLiteral(n.arguments[0]))
      ) {
        const res = resolveRelativeModule(n.arguments[0].text, sf.fileName);
        if (res) {
          const tn = res.toLowerCase();
          if (sfByNorm.has(tn) && !seenDep.has(tn)) {
            seenDep.add(tn);
            deps.push(tn);
          }
        }
      }
      ts.forEachChild(n, collectDep);
    }
    collectDep(sf);
    depsByNorm.set(norm, deps);
  }

  const ordered = [];
  const visited = new Set();
  function visitFile(sf) {
    const norm = path.normalize(sf.fileName).toLowerCase();
    if (visited.has(norm)) return;
    visited.add(norm);
    for (const tn of depsByNorm.get(norm) || []) {
      if (sfByNorm.has(tn)) visitFile(sfByNorm.get(tn));
    }
    ordered.push(sf);
  }
  const entryNorm = path.normalize(entry).toLowerCase();
  const entrySf = sfByNorm.get(entryNorm);
  if (entrySf) visitFile(entrySf);
  const sortedNorms = [...sfByNorm.keys()].sort((a, b) => (modIdByNorm.get(a) || "").localeCompare(modIdByNorm.get(b) || ""));
  for (const n of sortedNorms) visitFile(sfByNorm.get(n));

  // Assign deterministic module function names sorted by canonical module ID.
  const modFnByNorm = new Map();
  sortedNorms.forEach((n, idx) => {
    modFnByNorm.set(n, `_mod_${idx}`);
  });

  // Detect module mode: CommonJS vs isolated relative ESM vs clean flat single-namespace.
  function detectModuleModes() {
    let cjs = false;
    let needsEsmIsolation = false;
    const topDecls = new Map(); // name -> Set<norm>
    const importedDecls = new Set();
    for (const sf of ordered) {
      const norm = path.normalize(sf.fileName).toLowerCase();
      for (const st of sf.statements) {
        if (ts.isImportDeclaration(st) && st.importClause) {
          if (st.importClause.name) {
            needsEsmIsolation = true;
            importedDecls.add(st.importClause.name.text);
          }
          if (st.importClause.namedBindings) {
            if (ts.isNamespaceImport(st.importClause.namedBindings)) {
              needsEsmIsolation = true;
            } else if (ts.isNamedImports(st.importClause.namedBindings)) {
              for (const el of st.importClause.namedBindings.elements) {
                importedDecls.add(el.name.text);
                if (el.propertyName) needsEsmIsolation = true;
              }
            }
          }
        } else if (ts.isExportAssignment(st)) {
          needsEsmIsolation = true;
        } else if (ts.isExportDeclaration(st)) {
          if (st.moduleSpecifier) needsEsmIsolation = true;
          if (st.exportClause && ts.isNamedExports(st.exportClause)) {
            for (const el of st.exportClause.elements) {
              if (el.propertyName) needsEsmIsolation = true;
            }
          }
        } else if (ts.isFunctionDeclaration(st) && st.name) {
          if (hasModifier(st, ts.SyntaxKind.DefaultKeyword)) needsEsmIsolation = true;
          const s = topDecls.get(st.name.text) || new Set();
          s.add(norm);
          topDecls.set(st.name.text, s);
        } else if (ts.isClassDeclaration(st) && st.name) {
          if (hasModifier(st, ts.SyntaxKind.DefaultKeyword)) needsEsmIsolation = true;
          const s = topDecls.get(st.name.text) || new Set();
          s.add(norm);
          topDecls.set(st.name.text, s);
        } else if (ts.isVariableStatement(st)) {
          for (const d of st.declarationList.declarations) {
            if (ts.isIdentifier(d.name)) {
              const s = topDecls.get(d.name.text) || new Set();
              s.add(norm);
              topDecls.set(d.name.text, s);
            }
          }
        }
      }
      function scanCjs(n) {
        if (cjs) return;
        if (ts.isPropertyAccessExpression(n)) {
          if (ts.isIdentifier(n.expression) && n.expression.text === "module" && n.name.text === "exports") cjs = true;
          if (ts.isIdentifier(n.expression) && n.expression.text === "exports") cjs = true;
        } else if (ts.isBinaryExpression(n) && n.operatorToken.kind === ts.SyntaxKind.EqualsToken && ts.isIdentifier(n.left) && n.left.text === "exports") {
          cjs = true;
        } else if (
          ts.isCallExpression(n) &&
          ts.isIdentifier(n.expression) &&
          n.expression.text === "require" &&
          n.arguments.length >= 1 &&
          (ts.isStringLiteral(n.arguments[0]) || ts.isNoSubstitutionTemplateLiteral(n.arguments[0]))
        ) {
          const res = resolveRelativeModule(n.arguments[0].text, sf.fileName);
          if (res && sfByNorm.has(res.toLowerCase())) cjs = true;
        }
        ts.forEachChild(n, scanCjs);
      }
      scanCjs(sf);
    }
    if (!cjs && ordered.length > 1) {
      for (const [, owners] of topDecls.entries()) {
        if (owners.size > 1) {
          needsEsmIsolation = true;
          break;
        }
      }
    }
    return { cjs, esmIsolated: !cjs && ordered.length > 1 && needsEsmIsolation };
  }
  const { cjs: isCjsMode, esmIsolated: isEsmIsolated } = detectModuleModes();
  const useModuleLoader = isCjsMode || isEsmIsolated;

  // User-supplied adapter rules from compiler_pipeline.routes.stdlib_bridge (Ticket 4.4).
  const adapterMap = new Map();
  const adapterImports = new Set();
  const adaptersApplied = [];
  if (Array.isArray(cfg.adapterRules)) {
    for (const rule of cfg.adapterRules) {
      if (!rule || !rule.target_template) continue;
      if (rule.source_symbol) adapterMap.set(rule.source_symbol, rule);
      if (rule.op_id && !adapterMap.has(rule.op_id)) adapterMap.set(rule.op_id, rule);
    }
  }

  function renderAdapterTemplate(rule, args) {
    const tpl = String(rule.target_template);
    const params = Array.isArray(rule.parameters) ? rule.parameters : [];
    const positional = Boolean(rule.positional);
    let rendered;
    if (positional) {
      rendered = tpl.replace(/\{(\d+)\}/g, (_m, idxStr) => {
        const idx = Number(idxStr);
        return idx < args.length ? args[idx] : "UNDEFINED";
      });
    } else if (params.length === 0) {
      rendered = tpl;
    } else {
      const binding = new Map();
      params.forEach((p, i) => {
        binding.set(p, i < args.length ? args[i] : "UNDEFINED");
      });
      rendered = tpl.replace(/\{([A-Za-z_][A-Za-z0-9_]*)\}/g, (m, name) => (binding.has(name) ? binding.get(name) : m));
    }
    if (Array.isArray(rule.imports)) {
      for (const imp of rule.imports) adapterImports.add(String(imp));
    }
    rendered = rendered.replace(/\{\{/g, "{").replace(/\}\}/g, "}");
    adaptersApplied.push({
      rule_id: rule.rule_id || null,
      source_symbol: rule.source_symbol,
      op_id: rule.op_id || null,
    });
    return rendered;
  }

  function tryAdapter(candidates, args = []) {
    if (adapterMap.size === 0) return null;
    for (const sym of candidates) {
      const rule = adapterMap.get(sym);
      if (!rule) continue;
      const expected = Array.isArray(rule.parameters) ? rule.parameters.length : 0;
      if (expected !== args.length && expected !== 0) continue;
      if (expected === 0 && args.length > 0 && rule.positional) continue;
      return renderAdapterTemplate(rule, args);
    }
    return null;
  }

  const traps = {};
  const errors = [];
  let fnCount = 0;
  let clsCount = 0;
  let tmp = 0;
  let usesAsync = false;
  let usesModule = false;
  let hoistedDefs = [];
  const importedNames = new Map(); // localName -> exportedName (same flat namespace)
  const modAliases = new Map(); // namespace alias -> object of module names

  function loc(sf, node) {
    if (!sf || !node) return "<input>";
    const lc = sf.getLineAndCharacterOfPosition(node.getStart(sf));
    return `${path.basename(sf.fileName)}:${lc.line + 1}`;
  }

  function isNumericType(node) {
    try {
      const t = checker.getTypeAtLocation(node);
      const flags = t.getFlags();
      return Boolean(flags & (ts.TypeFlags.Number | ts.TypeFlags.NumberLiteral | ts.TypeFlags.BigInt | ts.TypeFlags.BigIntLiteral));
    } catch (_) {
      return false;
    }
  }

  function isBigIntType(node) {
    if (!node) return false;
    if (ts.isBigIntLiteral(node)) return true;
    if (ts.isParenthesizedExpression(node) || ts.isAsExpression(node) || ts.isTypeAssertionExpression(node) || ts.isNonNullExpression(node) || ts.isSatisfiesExpression?.(node)) {
      return isBigIntType(node.expression);
    }
    if (ts.isPrefixUnaryExpression(node)) {
      if (node.operator === ts.SyntaxKind.MinusToken || node.operator === ts.SyntaxKind.PlusToken || node.operator === ts.SyntaxKind.TildeToken) {
        return isBigIntType(node.operand);
      }
      return false;
    }
    if (ts.isCallExpression(node) && ts.isIdentifier(node.expression) && node.expression.text === "BigInt") {
      return true;
    }
    if (ts.isBinaryExpression(node)) {
      const k = node.operatorToken.kind;
      const arith = [
        ts.SyntaxKind.PlusToken, ts.SyntaxKind.MinusToken, ts.SyntaxKind.AsteriskToken,
        ts.SyntaxKind.AsteriskAsteriskToken, ts.SyntaxKind.SlashToken, ts.SyntaxKind.PercentToken,
        ts.SyntaxKind.AmpersandToken, ts.SyntaxKind.BarToken, ts.SyntaxKind.CaretToken,
        ts.SyntaxKind.LessThanLessThanToken, ts.SyntaxKind.GreaterThanGreaterThanToken,
      ];
      if (arith.includes(k)) return isBigIntType(node.left) || isBigIntType(node.right);
    }
    try {
      const t = checker.getTypeAtLocation(node);
      if (t.isUnion && t.isUnion()) {
        return t.types.length > 0 && t.types.every((mt) => Boolean(mt.getFlags() & (ts.TypeFlags.BigInt | ts.TypeFlags.BigIntLiteral)));
      }
      const flags = t.getFlags();
      return Boolean(flags & (ts.TypeFlags.BigInt | ts.TypeFlags.BigIntLiteral));
    } catch (_) {
      return false;
    }
  }

  function isStringType(node) {
    try {
      const t = checker.getTypeAtLocation(node);
      const flags = t.getFlags();
      return Boolean(flags & (ts.TypeFlags.String | ts.TypeFlags.StringLiteral | ts.TypeFlags.TemplateLiteral));
    } catch (_) {
      return false;
    }
  }

  function hasAsyncFlag(node) {
    return Boolean(node.modifiers && node.modifiers.some((m) => m.kind === ts.SyntaxKind.AsyncKeyword));
  }

  function hasModifier(node, kind) {
    return Boolean(node.modifiers && node.modifiers.some((m) => m.kind === kind));
  }

  function collectImports(sf) {
    importedNames.clear();
    for (const stmt of sf.statements) {
      if (ts.isImportDeclaration(stmt) && stmt.importClause) {
        const modSpec = ts.isStringLiteral(stmt.moduleSpecifier) ? stmt.moduleSpecifier.text : "";
        const ic = stmt.importClause;
        if (modSpec === "crypto" || modSpec === "node:crypto") {
          if (ic.name) importedNames.set(ic.name.text, "JSNodeCrypto");
          if (ic.namedBindings && ts.isNamespaceImport(ic.namedBindings)) importedNames.set(ic.namedBindings.name.text, "JSNodeCrypto");
          if (ic.namedBindings && ts.isNamedImports(ic.namedBindings)) {
            for (const el of ic.namedBindings.elements) {
              importedNames.set(el.name.text, `JSNodeCrypto.${(el.propertyName || el.name).text}`);
            }
          }
          continue;
        }
        if (modSpec === "path" || modSpec === "node:path") {
          if (ic.name) importedNames.set(ic.name.text, "JSNodePath");
          if (ic.namedBindings && ts.isNamespaceImport(ic.namedBindings)) importedNames.set(ic.namedBindings.name.text, "JSNodePath");
          if (ic.namedBindings && ts.isNamedImports(ic.namedBindings)) {
            for (const el of ic.namedBindings.elements) {
              importedNames.set(el.name.text, `JSNodePath.${(el.propertyName || el.name).text}`);
            }
          }
          continue;
        }
        if (modSpec === "buffer" || modSpec === "node:buffer") {
          if (ic.namedBindings && ts.isNamedImports(ic.namedBindings)) {
            for (const el of ic.namedBindings.elements) {
              if ((el.propertyName || el.name).text === "Buffer") importedNames.set(el.name.text, "JSBuffer");
            }
          }
          continue;
        }
        if (ic.namedBindings && ts.isNamedImports(ic.namedBindings)) {
          for (const el of ic.namedBindings.elements) {
            if (el.propertyName) {
              importedNames.set(el.name.text, el.propertyName.text);
            }
          }
        }
      }
    }
  }

  // Lexical scope stack for alpha-renaming block-scoped let/const bindings
  // (Python function/module scopes are flat, so inner block shadowing must rename).
  let shadowCounter = 0;
  const scopeStack = [];

  function curFuncScope() {
    for (let i = scopeStack.length - 1; i >= 0; i--) {
      if (scopeStack[i].isFuncScope) return scopeStack[i];
    }
    return scopeStack[0];
  }

  function pushScope(isFuncScope) {
    const used = isFuncScope || scopeStack.length === 0 ? new Set() : curFuncScope().used;
    const mutatedNonlocal = isFuncScope ? new Set() : curFuncScope().mutatedNonlocal;
    const mutatedGlobal = isFuncScope ? new Set() : curFuncScope().mutatedGlobal;
    scopeStack.push({ bindings: new Map(), early: new Map(), predeclared: new Set(), isFuncScope, used, mutatedNonlocal, mutatedGlobal });
  }

  function predeclareVars(stmts) {
    const cur = scopeStack[scopeStack.length - 1];
    if (!cur || !stmts) return;
    for (const st of stmts) {
      if (ts.isVariableStatement(st)) {
        for (const d of st.declarationList.declarations) {
          if (ts.isIdentifier(d.name)) cur.predeclared.add(d.name.text);
        }
      }
    }
  }

  function popScope() {
    return scopeStack.pop();
  }

  function markWrite(rawName) {
    const fScope = curFuncScope();
    if (!fScope) return;
    const fIdx = scopeStack.indexOf(fScope);
    for (let i = scopeStack.length - 1; i >= 0; i--) {
      const sc = scopeStack[i];
      if (sc.bindings.has(rawName) || sc.predeclared.has(rawName)) {
        const pyName = sc.bindings.get(rawName) || safeId(rawName);
        if (i < fIdx) {
          if (i === 0 && !useModuleLoader) {
            fScope.mutatedGlobal.add(pyName);
          } else {
            fScope.mutatedNonlocal.add(pyName);
          }
        }
        return;
      }
    }
  }

  function formatScopeDecls(fScope, ind) {
    if (!fScope) return "";
    let out = "";
    if (fScope.mutatedGlobal.size > 0) {
      out += `${ind}global ${[...fScope.mutatedGlobal].sort().join(", ")}\n`;
    }
    if (fScope.mutatedNonlocal.size > 0) {
      out += `${ind}nonlocal ${[...fScope.mutatedNonlocal].sort().join(", ")}\n`;
    }
    return out;
  }

  function declareVar(rawName, isBlockScoped = true) {
    const target = isBlockScoped ? scopeStack[scopeStack.length - 1] : curFuncScope();
    if (!target) return safeId(rawName);
    if (isBlockScoped && target.early.has(rawName)) {
      const name = target.early.get(rawName);
      target.early.delete(rawName);
      return name;
    }
    if (!isBlockScoped && target.bindings.has(rawName)) {
      return target.bindings.get(rawName);
    }
    const base = safeId(rawName);
    let chosen = base;
    if (target.used.has(chosen)) {
      do {
        chosen = `${base}__${++shadowCounter}`;
      } while (target.used.has(chosen));
    }
    target.used.add(chosen);
    target.bindings.set(rawName, chosen);
    return chosen;
  }

  function resolveVar(rawName) {
    for (let i = scopeStack.length - 1; i >= 0; i--) {
      const b = scopeStack[i].bindings;
      if (b.has(rawName)) return b.get(rawName);
    }
    const mapped = importedNames.get(rawName);
    if (mapped && mapped.includes(".")) return mapped;
    return safeId(mapped || rawName);
  }

  const importNamespaces = new Map();
  function importNamespace(node) {
    if (!importNamespaces.has(node)) importNamespaces.set(node, `_modns_${++tmp}`);
    return importNamespaces.get(node);
  }
  /** An import is a view of the exporting module's variable, not a copy of it. */
  function bindLiveImports(stmts) {
    if (!isEsmIsolated) return;
    for (const st of stmts) {
      if (!ts.isImportDeclaration(st) || !st.importClause?.namedBindings || !ts.isNamedImports(st.importClause.namedBindings)) continue;
      const target = resolveRelativeModule(st.moduleSpecifier.text, curSf.fileName)?.toLowerCase();
      if (!target || !sfByNorm.has(target)) continue;
      for (const el of st.importClause.namedBindings.elements) {
        if (changesAfterImport(el, target)) scopeStack[scopeStack.length - 1].bindings.set(el.name.text, `js_get(${importNamespace(st)}, ${pyStr((el.propertyName || el.name).text)})`);
      }
    }
  }

  function hoistFunctions(stmts) {
    bindLiveImports(stmts);
    predeclareVars(stmts);
    for (const st of stmts) {
      if (ts.isFunctionDeclaration(st) && st.body && st.name) {
        const cur = scopeStack[scopeStack.length - 1];
        if (!cur.bindings.has(st.name.text)) {
          declareVar(st.name.text, false);
        }
      }
    }
    // functions come first in Python, so the variables they use need their final names now
    if (stmts.some((st) => ts.isFunctionDeclaration(st) && st.body)) for (const st of stmts) {
      if (!ts.isVariableStatement(st) || !(st.declarationList.flags & ts.NodeFlags.BlockScoped)) continue;
      for (const d of st.declarationList.declarations) if (ts.isIdentifier(d.name)) {
        const name = declareVar(d.name.text, true);
        scopeStack[scopeStack.length - 1].early.set(d.name.text, name);
      }
    }
  }

  function emitParamList(params, defaults, allowExtra = true) {
    const out = [];
    let hasRest = false;
    const owner = params.length ? params[0].parent : null;
    if (owner && owner.body && !ts.isArrowFunction(owner) && usesArguments(owner.body)) {
      const names = new Set(params.map((p) => p.name.getText()));
      // only sloppy mode with plain parameters ties `arguments` to them, and never its length
      let elements = false;
      const look = (n) => {
        if (ts.isIdentifier(n) && n.text === "arguments" && !(ts.isPropertyAccessExpression(n.parent) && n.parent.name.text === "length")) elements = true;
        ts.forEachChild(n, (c) => { if (!ts.isFunctionLike(c) || ts.isArrowFunction(c)) look(c); });
      };
      look(owner.body);
      const tied = elements && thisWrapper(owner) === "JSSloppyFunction" && params.every((p) => ts.isIdentifier(p.name) && !p.initializer && !p.dotDotDotToken);
      if (tied) eachWrite(owner.body, (id) => { if (names.has(id.text)) errors.push(`${loc(curSf, id)}: unsupported write of a parameter next to arguments`); });
      const inner = [];
      const listed = emitPlainParams(params, inner);
      listed.forEach((p, i) => {
        const name = p.replace(/=UNDEFINED$/, "");
        if (name.startsWith("*")) defaults.push(`${name.slice(1)} = _js_args[${i}:]`);
        else defaults.push(`${name} = _js_args[${i}] if len(_js_args) > ${i} else UNDEFINED`);
      });
      defaults.push(`${declareVar("arguments", true)} = JSArguments(_js_args)`, ...inner);
      return ["*_js_args"];
    }
    return emitPlainParams(params, defaults, allowExtra, out, hasRest);
  }
  /** The variable `arguments` of a function without parameters. */
  function bareArguments(fn, params, defaults) {
    if (fn.parameters.length || !fn.body || ts.isArrowFunction(fn) || !usesArguments(fn.body)) return params;
    defaults.push(`${declareVar("arguments", true)} = JSArguments(_js_args)`);
    return ["*_js_args"];
  }

  function emitPlainParams(params, defaults, allowExtra = false, out = [], hasRest = false) {
    for (const p of params) {
      if (ts.isIdentifier(p.name)) {
        const initExpr = p.initializer ? emitExpr(p.initializer) : null;
        const pn = declareVar(p.name.text, true);
        if (p.dotDotDotToken) {
          hasRest = true;
          out.push("*" + pn);
          defaults.push(`${pn} = JSArray(${pn})`);
        } else if (initExpr !== null) {
          // JavaScript evaluates a default on each call, and also for an explicit undefined
          out.push(`${pn}=UNDEFINED`);
          defaults.push(`${pn} = ${initExpr} if ${pn} is UNDEFINED else ${pn}`);
        } else {
          out.push(`${pn}=UNDEFINED`);
        }
      } else if (ts.isObjectBindingPattern(p.name) || ts.isArrayBindingPattern(p.name)) {
        const tn = `_p_${++tmp}`;
        out.push(`${tn}=UNDEFINED`);
        if (p.initializer) defaults.push(`${tn} = ${emitExpr(p.initializer)} if ${tn} is UNDEFINED else ${tn}`);
        defaults.push(...emitBindingPatternLines(p.name, tn, true));
      }
    }
    if (allowExtra && !hasRest) {
      out.push("*_js_extra");
    }
    return out;
  }

  function emitBindingPatternLines(pat, srcExpr, isBlockScoped = true) {
    const lines = [];
    if (ts.isArrayBindingPattern(pat)) {
      const rest = pat.elements.some((el) => el.dotDotDotToken);
      lines.push(`${srcExpr} = js_parts(${srcExpr}, ${rest ? "None" : pat.elements.length})`);
      pat.elements.forEach((el, idx) => {
        if (ts.isOmittedExpression(el)) return;
        if (el.dotDotDotToken) {
          lines.push(`${declareVar(el.name.text, isBlockScoped)} = JSArray(${srcExpr}[${idx}:])`);
        } else if (ts.isIdentifier(el.name)) {
          const get = `js_get(${srcExpr}, ${idx})`;
          if (el.initializer) {
            const tv = `_d_${++tmp}`;
            const initExpr = emitExpr(el.initializer);
            const nm = declareVar(el.name.text, isBlockScoped);
            lines.push(`${tv} = ${get}`);
            lines.push(`${nm} = (${initExpr} if ${tv} is UNDEFINED else ${tv})`);
          } else {
            const nm = declareVar(el.name.text, isBlockScoped);
            lines.push(`${nm} = ${get}`);
          }
        } else {
          const tv = `_d_${++tmp}`;
          lines.push(`${tv} = js_get(${srcExpr}, ${idx})`);
          lines.push(...emitBindingPatternLines(el.name, tv, isBlockScoped));
        }
      });
    } else if (ts.isObjectBindingPattern(pat)) {
      const restKeys = [];
      for (const el of pat.elements) {
        if (el.dotDotDotToken) {
          const rk = restKeys.map((k) => pyStr(k)).join(", ");
          lines.push(`${declareVar(el.name.text, isBlockScoped)} = JSObj({k: v for k, v in ${srcExpr}.items() if k not in {${rk}}})`);
          continue;
        }
        const key = el.propertyName
          ? (ts.isIdentifier(el.propertyName) || ts.isStringLiteral(el.propertyName) || ts.isNumericLiteral(el.propertyName)
              ? el.propertyName.text
              : emitExpr(el.propertyName))
          : el.name.text;
        restKeys.push(key);
        const keyLit = el.propertyName && ts.isComputedPropertyName(el.propertyName) ? emitExpr(el.propertyName.expression) : pyStr(key);
        const get = `js_get(${srcExpr}, ${keyLit})`;
        if (ts.isIdentifier(el.name)) {
          if (el.initializer) {
            const tv = `_d_${++tmp}`;
            const initExpr = emitExpr(el.initializer);
            const nm = declareVar(el.name.text, isBlockScoped);
            lines.push(`${tv} = ${get}`);
            lines.push(`${nm} = (${initExpr} if ${tv} is UNDEFINED else ${tv})`);
          } else {
            const nm = declareVar(el.name.text, isBlockScoped);
            lines.push(`${nm} = ${get}`);
          }
        } else {
          const tv = `_d_${++tmp}`;
          lines.push(`${tv} = ${get}`);
          lines.push(...emitBindingPatternLines(el.name, tv, isBlockScoped));
        }
      }
    }
    return lines;
  }

  function emitStmtList(stmts, ind) {
    const orderedStmts = [];
    for (const s of stmts) {
      if (ts.isFunctionDeclaration(s) && s.body) orderedStmts.push(s);
    }
    for (const s of stmts) {
      if (!(ts.isFunctionDeclaration(s) && s.body)) orderedStmts.push(s);
    }
    const out = [];
    for (const s of orderedStmts) {
      const prev = hoistedDefs;
      hoistedDefs = [];
      const code = emitStmt(s, ind);
      const mine = hoistedDefs;
      hoistedDefs = prev;
      for (const fn of mine) out.push(fn(ind));
      if (code) out.push(code);
    }
    return out.length ? out.join("") : ind + "pass\n";
  }

  function emitBlock(node, ind) {
    if (ts.isBlock(node)) {
      pushScope(false);
      hoistFunctions(node.statements);
      const body = emitStmtList(node.statements, ind);
      popScope();
      return body;
    }
    return emitStmt(node, ind) || (ind + "pass\n");
  }

  let curSf = null;
  let globalVars = new Set();
  let inFunc = false;
  let inCtorNew = false;
  let topAwait = false;
  // what `this` is called here: `self` in a class, a parameter of its own in any other function
  const FUNCTION_THIS = "_js_this";
  let thisName = null;

  function ctorHasReturnValue(body) {
    if (!body) return false;
    let found = false;
    function scan(n) {
      if (found) return;
      if (ts.isFunctionDeclaration(n) || ts.isFunctionExpression(n) || ts.isArrowFunction(n) || ts.isClassDeclaration(n) || ts.isClassExpression(n) || ts.isMethodDeclaration(n)) {
        return;
      }
      if (ts.isReturnStatement(n) && n.expression) {
        found = true;
        return;
      }
      ts.forEachChild(n, scan);
    }
    ts.forEachChild(body, scan);
    return found;
  }

  const farJumps = new Set();
  const jumpLabels = new Map();
  const loopSteps = new Map();

  function emitStmt(node, ind, label = "") {
    if (!node) return "";
    if (node.kind === ts.SyntaxKind.DebuggerStatement) return "";
    if (ts.isEmptyStatement(node)) return ind + "pass\n";
    if (ts.isTypeAliasDeclaration(node) || ts.isInterfaceDeclaration(node)) return "";
    if (hasModifier(node, ts.SyntaxKind.DeclareKeyword) || onlyTypes(node)) return "";
    if (ts.isImportDeclaration(node)) {
      if (!isEsmIsolated || !node.importClause || !ts.isStringLiteral(node.moduleSpecifier)) return "";
      const modSpec = node.moduleSpecifier.text;
      if (["crypto", "node:crypto", "path", "node:path", "buffer", "node:buffer"].includes(modSpec)) return "";
      const resolved = resolveRelativeModule(modSpec, curSf.fileName);
      if (!resolved || !sfByNorm.has(resolved.toLowerCase())) return "";
      const targetId = modIdByNorm.get(resolved.toLowerCase());
      const nsTmp = importNamespace(node);
      const ic = node.importClause;
      const lines = [`${ind}${nsTmp} = _esm_import(${pyStr(targetId)})\n`];
      if (ic.name) {
        const local = declareVar(ic.name.text, true);
        lines.push(`${ind}${local} = js_get(${nsTmp}, 'default')\n`);
      }
      if (ic.namedBindings) {
        if (ts.isNamespaceImport(ic.namedBindings)) {
          const local = declareVar(ic.namedBindings.name.text, true);
          lines.push(`${ind}${local} = ${nsTmp}\n`);
        } else if (ts.isNamedImports(ic.namedBindings)) {
          for (const el of ic.namedBindings.elements) {
            const exportedName = (el.propertyName || el.name).text;
            if (changesAfterImport(el, resolved.toLowerCase())) continue; // bound by bindLiveImports
            const local = declareVar(el.name.text, true);
            lines.push(`${ind}${local} = js_get(${nsTmp}, ${pyStr(exportedName)})\n`);
          }
        }
      }
      return lines.join("");
    }
    if (ts.isExportDeclaration(node)) {
      if (!isEsmIsolated) return "";
      const lines = [];
      let srcNs = null;
      if (node.moduleSpecifier && ts.isStringLiteral(node.moduleSpecifier)) {
        const resolved = resolveRelativeModule(node.moduleSpecifier.text, curSf.fileName);
        if (resolved && sfByNorm.has(resolved.toLowerCase())) {
          const targetId = modIdByNorm.get(resolved.toLowerCase());
          srcNs = `_reexp_${++tmp}`;
          lines.push(`${ind}${srcNs} = _esm_import(${pyStr(targetId)})\n`);
        }
      }
      if (!node.exportClause && srcNs) {
        lines.push(`${ind}_exports.live_all(${srcNs})\n`);
      } else if (node.exportClause && ts.isNamespaceExport(node.exportClause) && srcNs) {
        lines.push(`${ind}js_set(_exports, ${pyStr(node.exportClause.name.text)}, ${srcNs})\n`);
      } else if (node.exportClause && ts.isNamedExports(node.exportClause)) {
        for (const el of node.exportClause.elements) {
          const localName = (el.propertyName || el.name).text;
          const exportedName = el.name.text;
          if (srcNs) {
            lines.push(`${ind}_exports.live(${pyStr(exportedName)}, lambda: js_get(${srcNs}, ${pyStr(localName)}))\n`);
          } else {
            lines.push(`${ind}_exports.live(${pyStr(exportedName)}, lambda: ${resolveVar(localName)})\n`);
          }
        }
      }
      return lines.join("");
    }
    if (ts.isBlock(node)) return emitBlock(node, ind);

    if (ts.isVariableStatement(node)) {
      const lines = [];
      const isExported = isEsmIsolated && !inFunc && hasModifier(node, ts.SyntaxKind.ExportKeyword);
      const isBlockScoped = Boolean(node.declarationList.flags & (ts.NodeFlags.Let | ts.NodeFlags.Const));
      for (const d of node.declarationList.declarations) {
        if (ts.isIdentifier(d.name)) {
          const isFnInit = d.initializer && (ts.isArrowFunction(d.initializer) || ts.isFunctionExpression(d.initializer));
          let nm;
          let init;
          if (isFnInit) {
            nm = declareVar(d.name.text, isBlockScoped);
            init = emitExpr(d.initializer);
          } else {
            init = d.initializer ? emitExpr(d.initializer) : "UNDEFINED";
            nm = declareVar(d.name.text, isBlockScoped);
          }
          if (!inFunc) globalVars.add(nm);
          lines.push(`${ind}${nm} = ${init}\n`);
          if (isExported && node.declarationList.flags & ts.NodeFlags.Const) lines.push(`${ind}js_set(_exports, ${pyStr(d.name.text)}, ${nm})\n`);
          else if (isExported) lines.push(`${ind}_exports.live(${pyStr(d.name.text)}, lambda: ${nm})\n`);
        } else {
          const tv = `_tmp_${++tmp}`;
          lines.push(`${ind}${tv} = ${d.initializer ? emitExpr(d.initializer) : "UNDEFINED"}\n`);
          for (const bl of emitBindingPatternLines(d.name, tv, isBlockScoped)) {
            lines.push(`${ind}${bl}\n`);
          }
          if (isExported) {
            function exportPattern(pat) {
              if (ts.isArrayBindingPattern(pat)) {
                for (const el of pat.elements) {
                  if (ts.isOmittedExpression(el)) continue;
                  if (ts.isIdentifier(el.name)) lines.push(`${ind}js_set(_exports, ${pyStr(el.name.text)}, ${resolveVar(el.name.text)})\n`);
                  else exportPattern(el.name);
                }
              } else if (ts.isObjectBindingPattern(pat)) {
                for (const el of pat.elements) {
                  if (ts.isIdentifier(el.name)) lines.push(`${ind}js_set(_exports, ${pyStr(el.name.text)}, ${resolveVar(el.name.text)})\n`);
                  else exportPattern(el.name);
                }
              }
            }
            exportPattern(d.name);
          }
        }
      }
      return lines.join("");
    }

    if (ts.isFunctionDeclaration(node)) {
      if (!node.body) return "";
      fnCount++;
      const nm = node.name ? (scopeStack[scopeStack.length - 1].bindings.get(node.name.text) || declareVar(node.name.text, false)) : "_default_fn";
      const isAsync = hasAsyncFlag(node);
      if (isAsync) usesAsync = true;
      const captures = iterationCaptures(node);
      pushScope(true);
      const prelude = [];
      const ownThis = needsThis(node);
      const params = withCaptures(bareArguments(node, emitParamList(node.parameters, prelude), prelude), captures);
      if (ownThis) params.unshift(FUNCTION_THIS);
      const prevThis = thisName;
      thisName = ownThis ? FUNCTION_THIS : null;
      hoistFunctions(node.body.statements);
      const prevInFunc = inFunc;
      const prevInCtorNew = inCtorNew;
      inFunc = true;
      inCtorNew = false;
      const body = emitStmtList(node.body.statements, ind + "    ");
      inFunc = prevInFunc;
      inCtorNew = prevInCtorNew;
      thisName = prevThis;
      const fScope = popScope();
      const decls = formatScopeDecls(fScope, ind + "    ");
      let res = `${ownThis ? `${ind}@${thisWrapper(node)}\n` : ""}${generatorMark(node, ind)}${ind}${isAsync ? "async " : ""}def ${nm}(${params.join(", ")}):\n`;
      if (decls) res += decls;
      if (prelude.length) res += prelude.map((l) => `${ind}    ${l}\n`).join("");
      res += body;
      if (isEsmIsolated && !inFunc && hasModifier(node, ts.SyntaxKind.ExportKeyword)) {
        if (hasModifier(node, ts.SyntaxKind.DefaultKeyword)) {
          res += `${ind}js_set(_exports, 'default', ${nm})\n`;
        } else if (node.name) {
          res += `${ind}js_set(_exports, ${pyStr(node.name.text)}, ${nm})\n`;
        }
      }
      return res;
    }

    if (ts.isClassDeclaration(node)) {
      clsCount++;
      let res = emitClass(node, ind);
      if (isEsmIsolated && !inFunc && hasModifier(node, ts.SyntaxKind.ExportKeyword)) {
        const clsName = node.name ? resolveVar(node.name.text) : "_AnonClass";
        if (hasModifier(node, ts.SyntaxKind.DefaultKeyword)) {
          res += `${ind}js_set(_exports, 'default', ${clsName})\n`;
        } else if (node.name) {
          res += `${ind}js_set(_exports, ${pyStr(node.name.text)}, ${clsName})\n`;
        }
      }
      return res;
    }

    if (ts.isEnumDeclaration(node)) {
      const nm = declareVar(node.name.text, true);
      let nextVal = 0;
      const lines = [`${ind}class ${nm}:\n`];
      const rev = [];
      for (const mem of node.members) {
        const mn = mem.name.text;
        let v;
        if (mem.initializer) {
          v = emitExpr(mem.initializer);
          if (ts.isNumericLiteral(mem.initializer)) nextVal = Number(mem.initializer.text) + 1;
        } else {
          v = String(nextVal++);
        }
        lines.push(`${ind}    ${safeId(mn)} = ${v}\n`);
        if (typeof nextVal === "number" && !mem.initializer) {
          rev.push(`${v}: ${pyStr(mn)}`);
        }
      }
      if (rev.length) {
        lines.push(`${ind}    _names = {${rev.join(", ")}}\n`);
      }
      return lines.join("");
    }

    if (ts.isExportAssignment(node)) {
      if (isEsmIsolated) {
        return `${ind}js_set(_exports, 'default', ${emitExpr(node.expression)})\n`;
      }
      return `${ind}_default_export = ${emitExpr(node.expression)}\n`;
    }

    if (ts.isReturnStatement(node)) {
      const owner = functionAround(node);
      if (node.expression) return `${ind}return ${owner && !ts.isSourceFile(owner) && hasAsyncFlag(owner) ? settled(node.expression) : emitExpr(node.expression)}\n`;
      return inCtorNew ? `${ind}return self\n` : `${ind}return UNDEFINED\n`;
    }

    if (ts.isExpressionStatement(node)) {
      const e = node.expression;
      // Clean assignment emission (avoid walrus on attributes/subscripts)
      if (ts.isBinaryExpression(e) && e.operatorToken.kind === ts.SyntaxKind.EqualsToken) {
        return emitAssignStmt(e.left, e.right, ind);
      }
      if (ts.isBinaryExpression(e) && isCompoundAssign(e.operatorToken.kind)) {
        return emitCompoundAssignStmt(e.left, e.operatorToken.kind, e.right, ind);
      }
      if (ts.isPrefixUnaryExpression(e) || ts.isPostfixUnaryExpression(e)) {
        if (e.operator === ts.SyntaxKind.PlusPlusToken || e.operator === ts.SyntaxKind.MinusMinusToken) {
          const op = e.operator === ts.SyntaxKind.PlusPlusToken ? " + 1" : " - 1";
          return emitUpdateStmt(e.operand, op, ind);
        }
      }
      if (ts.isBinaryExpression(e) && e.operatorToken.kind === ts.SyntaxKind.CommaToken) {
        return [e.left, e.right].map((x) => emitStmtList([ts.factory.createExpressionStatement(x)], ind)).join("");
      }
      return `${ind}${emitExpr(e)}\n`;
    }

    if (ts.isIfStatement(node)) {
      let s = `${ind}if js_truthy(${emitExpr(node.expression)}):\n`;
      s += emitBlock(node.thenStatement, ind + "    ");
      if (node.elseStatement) {
        if (ts.isIfStatement(node.elseStatement)) {
          const prev = hoistedDefs;
          hoistedDefs = [];
          const elseCode = emitStmt(node.elseStatement, ind);
          const elseHoisted = hoistedDefs;
          hoistedDefs = prev;
          if (elseHoisted.length) {
            const inner = elseCode.split("\n").map((l) => (l ? "    " + l : "")).join("\n");
            s += `${ind}else:\n` + elseHoisted.map((fn) => fn(ind + "    ")).join("") + inner;
          } else {
            s += `${ind}el` + elseCode.slice(ind.length);
          }
        } else {
          s += `${ind}else:\n` + emitBlock(node.elseStatement, ind + "    ");
        }
      }
      return s;
    }

    if (ts.isWhileStatement(node)) {
      return emitLoop(node, `while js_truthy(${emitExpr(node.expression)}):\n`, "", ind);
    }

    if (ts.isDoStatement(node)) {
      return emitLoop(node, "while True:\n", `if not js_truthy(${emitExpr(node.expression)}): break\n`, ind);
    }

    if (ts.isForStatement(node)) {
      pushScope(false);
      let s = "";
      if (node.initializer) {
        if (ts.isVariableDeclarationList(node.initializer)) {
          const isBlockScoped = Boolean(node.initializer.flags & (ts.NodeFlags.Let | ts.NodeFlags.Const));
          for (const d of node.initializer.declarations) {
            if (ts.isIdentifier(d.name)) {
              const init = d.initializer ? emitExpr(d.initializer) : "UNDEFINED";
              const nm = declareVar(d.name.text, isBlockScoped);
              s += `${ind}${nm} = ${init}\n`;
            }
          }
        } else {
          s += emitStmt(ts.factory.createExpressionStatement(node.initializer), ind);
        }
      }
      const cond = node.condition ? `js_truthy(${emitExpr(node.condition)})` : "True";
      const step = node.incrementor ? emitStmt(ts.factory.createExpressionStatement(node.incrementor), "") : "";
      s += emitLoop(node, `while ${cond}:\n`, step, ind);
      popScope();
      return s;
    }

    if (ts.isForOfStatement(node)) {
      const iterExpr = emitExpr(node.expression);
      pushScope(false);
      let target = "_item";
      let prelude = "";
      if (ts.isVariableDeclarationList(node.initializer)) {
        const isBlockScoped = Boolean(node.initializer.flags & (ts.NodeFlags.Let | ts.NodeFlags.Const));
        const d = node.initializer.declarations[0];
        if (ts.isIdentifier(d.name)) target = declareVar(d.name.text, isBlockScoped);
        else {
          target = `_it_${++tmp}`;
          prelude = emitBindingPatternLines(d.name, target, isBlockScoped).map((l) => `${ind}    ${l}\n`).join("");
        }
      } else if (ts.isIdentifier(node.initializer)) {
        markWrite(node.initializer.text);
        target = resolveVar(node.initializer.text);
      }
      const loop = emitLoop(node, `for ${target} in ${iterExpr}:\n${prelude}`, "", ind);
      popScope();
      return loop;
    }

    if (ts.isForInStatement(node)) {
      const iterExpr = emitExpr(node.expression);
      pushScope(false);
      let target = "_key";
      if (ts.isVariableDeclarationList(node.initializer)) {
        const isBlockScoped = Boolean(node.initializer.flags & (ts.NodeFlags.Let | ts.NodeFlags.Const));
        const d = node.initializer.declarations[0];
        if (ts.isIdentifier(d.name)) target = declareVar(d.name.text, isBlockScoped);
      }
      const loop = emitLoop(node, `for ${target} in js_for_in(${iterExpr}):\n`, "", ind);
      popScope();
      return loop;
    }

    if (ts.isSwitchStatement(node)) return catchBreak(findJumps(node, false), ind, (bi) => emitSwitch(node, bi));

    if (ts.isTryStatement(node)) {
      let s = `${ind}try:\n` + emitBlock(node.tryBlock, ind + "    ");
      if (node.catchClause) {
        pushScope(false);
        const v = node.catchClause.variableDeclaration;
        const en = v && ts.isIdentifier(v.name) ? declareVar(v.name.text, true) : "_err";
        s += `${ind}except Exception as ${en}:\n`;
        s += emitStmtList(node.catchClause.block.statements, ind + "    ");
        popScope();
      }
      if (node.finallyBlock) {
        s += `${ind}finally:\n` + emitBlock(node.finallyBlock, ind + "    ");
      }
      return s;
    }

    if (ts.isThrowStatement(node)) {
      return `${ind}raise ${emitExpr(node.expression)}\n`;
    }
    if (ts.isBreakStatement(node)) {
      return farJumps.has(node) ? `${ind}raise _Break(${pyStr(jumpLabels.get(jumpTarget(node)))})\n` : `${ind}break\n`;
    }
    if (ts.isContinueStatement(node)) {
      const target = jumpTarget(node);
      if (farJumps.has(node)) return `${ind}raise _Continue(${pyStr(jumpLabels.get(target))})\n`;
      return indentLines(loopSteps.get(target) || "", ind) + `${ind}continue\n`;
    }
    if (ts.isLabeledStatement(node)) {
      const inner = unlabel(node);
      if (ts.isSwitchStatement(inner) || ts.isIterationStatement(inner, false)) return emitStmt(inner, ind);
      return catchBreak(findJumps(inner, false), ind, (bi) => emitBlock(inner, bi));
    }

    errors.push(`${loc(curSf, node)}: unsupported statement ${ts.SyntaxKind[node.kind]}`);
    return "";
  }

  // ---- jumps ------------------------------------------------------------------------------
  // Python's own break and continue cannot leave a nested loop, and a switch becomes a loop, so
  // the jumps they cannot make are raised as exceptions.
  const isLoop = (node) => ts.isIterationStatement(node, false);
  function unlabel(node) {
    while (ts.isLabeledStatement(node)) node = node.statement;
    return node;
  }
  /** The statement that a break ends or a continue continues. */
  function jumpTarget(jump) {
    for (let p = jump.parent; p; p = p.parent) {
      if (jump.label) {
        if (ts.isLabeledStatement(p) && p.label.text === jump.label.text) return unlabel(p);
      } else if (isLoop(p) || (ts.isBreakStatement(jump) && ts.isSwitchStatement(p))) return p;
    }
    return undefined;
  }
  /** Finds the jumps to `target` that have to be raised. */
  function findJumps(target, hasStep) {
    const pyLoop = isLoop(target) || ts.isSwitchStatement(target);
    const found = { target, farBreak: false, farContinue: false };
    const visit = (node, loops, tries) => {
      if (ts.isFunctionLike(node) || ts.isClassLike(node)) return;
      if (ts.isBreakStatement(node) && (loops > 0 || !pyLoop) && jumpTarget(node) === target) {
        farJumps.add(node);
        found.farBreak = true;
      }
      // inside a try, the step would run before the finally block and under the catch clause
      if (ts.isContinueStatement(node) && (loops > 0 || (hasStep && tries > 0)) && jumpTarget(node) === target) {
        farJumps.add(node);
        found.farContinue = true;
      }
      const inLoop = loops + (node !== target && (isLoop(node) || ts.isSwitchStatement(node)) ? 1 : 0);
      const inTry = tries + (ts.isTryStatement(node) ? 1 : 0);
      ts.forEachChild(node, (c) => visit(c, inLoop, inTry));
    };
    visit(target, 0, 0);
    if (found.farBreak || found.farContinue) jumpLabels.set(target, `_L${++tmp}`);
    return found;
  }
  function indentLines(lines, ind) {
    return lines.split("\n").map((l) => (l ? ind + l + "\n" : "")).join("");
  }
  function catchBreak(jumps, ind, body) {
    if (!jumps.farBreak) return body(ind);
    return `${ind}try:\n${body(ind + "    ")}${ind}except _Break as _b:\n${ind}    if _b.label != ${pyStr(jumpLabels.get(jumps.target))}: raise\n`;
  }
  /** Emits a loop; `step` runs after the body and before the next test, also after a continue. */
  function emitLoop(node, head, step, ind) {
    const jumps = findJumps(node, step !== "");
    loopSteps.set(node, step);
    return catchBreak(jumps, ind, (bi) => {
      const [first, ...prelude] = head.split("\n");
      // a prelude line comes with the indentation of the unwrapped loop
      let s = `${bi}${first}\n` + prelude.map((l) => (l ? bi + l.slice(ind.length) + "\n" : "")).join("");
      const inner = bi + "    ";
      if (jumps.farContinue) {
        s += `${inner}try:\n${emitBlock(node.statement, inner + "    ")}`;
        s += `${inner}except _Continue as _c:\n${inner}    if _c.label != ${pyStr(jumpLabels.get(node))}: raise\n`;
      } else {
        s += emitBlock(node.statement, inner);
      }
      return s + indentLines(step, inner);
    });
  }

  function emitSwitch(node, ind) {
    const sel = `_sw_${++tmp}`;
    const st = `_sws_${tmp}`;
    const clauses = node.caseBlock.clauses;
    let s = `${ind}${sel} = ${emitExpr(node.expression)}\n`;
    s += `${ind}${st} = -1\n`;
    pushScope(false);
    let defIdx = -1;
    let condIdx = 0;
    clauses.forEach((c, i) => {
      if (ts.isDefaultClause(c)) { defIdx = i; return; }
      const kw = condIdx++ === 0 ? "if" : "elif";
      s += `${ind}${kw} js_strict_eq(${sel}, ${emitExpr(c.expression)}): ${st} = ${i}\n`;
    });
    if (defIdx >= 0) s += `${ind}if ${st} == -1: ${st} = ${defIdx}\n`;
    s += `${ind}while ${st} != -1:\n`;
    clauses.forEach((c, i) => {
      s += `${ind}    if ${st} == ${i}:\n`;
      s += c.statements.length ? emitStmtList(c.statements, ind + "        ") : `${ind}        pass\n`;
      s += `${ind}        ${st} = ${i + 1 < clauses.length ? i + 1 : -1}\n`;
      s += `${ind}        continue\n`;
    });
    s += `${ind}    break\n`;
    popScope();
    return s;
  }

  /** Whether an imported name can get another value after the import statement has run. */
  function changesAfterImport(specifier, targetNorm) {
    const here = path.normalize(curSf.fileName).toLowerCase();
    const seen = new Set(), queue = [targetNorm];
    while (queue.length) {
      const n = queue.pop();
      if (n === here) return true;
      if (seen.has(n)) continue;
      seen.add(n);
      queue.push(...(depsByNorm.get(n) || []));
    }
    let sym = checker.getSymbolAtLocation(specifier.name);
    if (sym && sym.flags & ts.SymbolFlags.Alias) sym = checker.getAliasedSymbol(sym);
    const d = sym?.valueDeclaration;
    return Boolean(d) && (ts.isVariableDeclaration(d) || ts.isBindingElement(d)) && !(ts.getCombinedNodeFlags(d) & ts.NodeFlags.Const);
  }

  // ---- captured variables -----------------------------------------------------------------
  function functionAround(node) {
    let p = node.parent;
    while (p && !ts.isFunctionLike(p) && !ts.isSourceFile(p)) p = p.parent;
    return p;
  }
  const inside = (node, outer) => node.pos >= outer.pos && node.end <= outer.end && node.getSourceFile() === outer.getSourceFile();
  function symbolOf(id) {
    if (id.parent && ts.isShorthandPropertyAssignment(id.parent) && id.parent.name === id) return checker.getShorthandAssignmentValueSymbol(id.parent);
    return checker.getSymbolAtLocation(id);
  }
  function eachIdentifier(node, visit) {
    if (ts.isTypeNode(node)) return;
    if (ts.isIdentifier(node)) visit(node);
    ts.forEachChild(node, (c) => eachIdentifier(c, visit));
  }
  /** The identifiers that a statement or expression directly inside `node` assigns. */
  function eachWrite(node, visit) {
    const targets = (t) => {
      if (ts.isIdentifier(t)) visit(t);
      else if (ts.isParenthesizedExpression(t) || ts.isSpreadElement(t) || ts.isSpreadAssignment(t)) targets(t.expression);
      else if (ts.isArrayLiteralExpression(t)) t.elements.forEach(targets);
      else if (ts.isObjectLiteralExpression(t)) t.properties.forEach(targets);
      else if (ts.isShorthandPropertyAssignment(t)) targets(t.name);
      else if (ts.isPropertyAssignment(t)) targets(t.initializer);
      else if (ts.isBinaryExpression(t)) targets(t.left);
    };
    const walk = (n) => {
      if (ts.isBinaryExpression(n) && n.operatorToken.kind >= ts.SyntaxKind.FirstAssignment && n.operatorToken.kind <= ts.SyntaxKind.LastAssignment) targets(n.left);
      if ((ts.isPrefixUnaryExpression(n) || ts.isPostfixUnaryExpression(n)) && (n.operator === ts.SyntaxKind.PlusPlusToken || n.operator === ts.SyntaxKind.MinusMinusToken)) targets(n.operand);
      if ((ts.isForOfStatement(n) || ts.isForInStatement(n)) && !ts.isVariableDeclarationList(n.initializer)) targets(n.initializer);
      ts.forEachChild(n, walk);
    };
    walk(node);
  }
  const ARRAY_CALLBACKS = new Set(["forEach", "map", "filter", "reduce", "reduceRight", "some", "every", "find", "findIndex", "findLast", "findLastIndex", "flatMap", "sort", "toSorted", "replace", "replaceAll"]);
  /** Calls whose receiver has no static type: the output checks that it is a built-in that calls back at once. */
  const checkedReceivers = new Set();
  /** Whether `fn` can still be called after the loop iteration that made it. */
  function outlivesIteration(fn) {
    let nested = false;
    const look = (n) => { if (n !== fn && ts.isFunctionLike(n)) nested = true; else ts.forEachChild(n, look); };
    look(fn);
    if (nested || ts.isClassLike(fn)) return true;
    let use = fn;
    while (ts.isParenthesizedExpression(use.parent)) use = use.parent;
    const at = use.parent;
    if (ts.isCallExpression(at)) {
      if (at.expression === use) return false;
      if (!ts.isPropertyAccessExpression(at.expression) || !ARRAY_CALLBACKS.has(at.expression.name.text)) return true;
      const t = checker.getTypeAtLocation(at.expression.expression);
      if (t.flags & ts.TypeFlags.Any) { checkedReceivers.add(at); return false; }  // js_builtin checks it when it runs
      return !(isStringType(at.expression.expression) || ["Array", "ReadonlyArray", "Map", "Set"].includes(t.symbol?.name));
    }
    const named = ts.isFunctionDeclaration(fn) ? fn.name : ts.isVariableDeclaration(at) && ts.isIdentifier(at.name) && at.initializer === use ? at.name : null;
    if (!named) return true;
    const sym = symbolOf(named), home = functionAround(fn);
    let escapes = false;
    eachIdentifier(home, (id) => {
      if (id === named || id.text !== named.text || symbolOf(id) !== sym) return;
      const called = ts.isCallExpression(id.parent) && id.parent.expression === id;
      if (!called || (functionAround(id) !== home && !inside(id, fn))) escapes = true;
    });
    return escapes;
  }
  function loopOf(decl) {
    for (let p = decl.parent; p && !ts.isFunctionLike(p) && !ts.isSourceFile(p); p = p.parent) if (isLoop(p)) return p;
    return undefined;
  }
  /**
   * JavaScript makes a new variable for each loop iteration and Python does not. Returns the names that
   * a function made in a loop has to keep the current value of, and refuses the ones it cannot keep.
   */
  function iterationCaptures(fn) {
    const home = functionAround(fn), found = new Map();
    eachIdentifier(fn, (id) => {
      const sym = symbolOf(id), d = sym?.valueDeclaration;
      if (!d || found.has(sym) || inside(d, fn) || functionAround(d) !== home) return;
      const blockScoped = ts.isClassDeclaration(d) || ts.isFunctionDeclaration(d) || Boolean(ts.getCombinedNodeFlags(d) & ts.NodeFlags.BlockScoped) || ts.isCatchClause(d.parent);
      if (blockScoped && loopOf(d)) found.set(sym, { id, d });
    });
    if (!found.size || !outlivesIteration(fn)) return [];
    const names = new Set();
    for (const [sym, { id, d }] of found) {
      const loop = loopOf(d);
      let changes = false;
      eachWrite(home, (w) => {
        if (w.text === id.text && symbolOf(w) === sym && !(ts.isForStatement(loop) && loop.incrementor && inside(w, loop.incrementor))) changes = true;
      });
      const start = ts.isFunctionDeclaration(fn) ? fn.parent : fn;
      const statement = ts.findAncestor(d, (n) => ts.isStatement(n));
      const ready = d.end <= start.pos && (isLoop(statement) ? !loop.initializer || !inside(fn, loop.initializer) : !inside(fn, statement));
      if (changes || !ready || ts.isClassLike(fn)) {
        errors.push(`${loc(curSf, fn)}: unsupported function made in a loop: it keeps '${id.text}', which ${changes ? "changes" : "is not a plain earlier variable"}`);
      } else names.add(resolveVar(id.text));
    }
    return [...names].sort();
  }
  function withCaptures(params, captures) {
    if (!captures.length) return params;
    const star = params.some((p) => p.startsWith("*")) ? [] : ["*"];
    return [...params, ...star, ...captures.map((n) => `${n}=${n}`)];
  }

  /** The decorator that makes a Python generator act like a JavaScript one. */
  function generatorMark(node, ind) {
    if (!node.asteriskToken) return "";
    if (hasAsyncFlag(node)) errors.push(`${loc(curSf, node)}: unsupported async generator`);
    const visit = (n) => {
      if (n !== node && ts.isFunctionLike(n)) return;
      if (ts.isReturnStatement(n) && n.expression) errors.push(`${loc(curSf, n)}: unsupported return of a value from a generator`);
      ts.forEachChild(n, visit);
    };
    visit(node.body);
    return `${ind}@js_generator\n`;
  }

  function emitYield(node) {
    // Elsewhere the expression may end up inside a lambda, which would become the generator.
    let at = node;
    while (ts.isParenthesizedExpression(at.parent)) at = at.parent;
    const up = at.parent;
    const plain = ts.isExpressionStatement(up) || ts.isVariableDeclaration(up) && ts.isIdentifier(up.name)
      || ts.isBinaryExpression(up) && up.operatorToken.kind === ts.SyntaxKind.EqualsToken && up.right === at && ts.isIdentifier(up.left) && ts.isExpressionStatement(up.parent);
    if (!plain) errors.push(`${loc(curSf, node)}: unsupported yield inside a larger expression`);
    const value = node.expression ? emitExpr(node.expression) : "UNDEFINED";
    if (node.asteriskToken && !ts.isExpressionStatement(up)) errors.push(`${loc(curSf, node)}: unsupported value of yield*`);
    return node.asteriskToken ? `(yield from js_delegate(${value}))` : `(yield ${value})`;
  }

  function emitFunctionExpr(node) {
    const isAsync = hasAsyncFlag(node);
    if (isAsync) usesAsync = true;
    const captures = iterationCaptures(node);
    pushScope(true);
    const prelude = [];
    const ownThis = !ts.isArrowFunction(node) && needsThis(node);
    const prevThis = thisName;
    if (!ts.isArrowFunction(node)) thisName = ownThis ? FUNCTION_THIS : null;
    const ownName = ts.isFunctionExpression(node) && node.name ? `_fn_${++tmp}` : null;
    if (ownName) scopeStack[scopeStack.length - 1].bindings.set(node.name.text, ownName);
    const listed = withCaptures(bareArguments(node, emitParamList(node.parameters, prelude), prelude), captures);
    if (ownThis) listed.unshift(FUNCTION_THIS);
    const paramNames = listed.join(", ");
    const wrapped = (code) => (ownThis ? `${thisWrapper(node)}(${code})` : code);
    const block = ts.isBlock(node.body);
    const stmts = block ? node.body.statements : [];
    const plain = prelude.length === 0 && !isAsync && !ownName && !node.asteriskToken;
    const single = !block ? node.body : stmts.length === 1 && ts.isReturnStatement(stmts[0]) ? stmts[0].expression : undefined;
    const scopeDecls = () => formatScopeDecls(scopeStack[scopeStack.length - 1], "").split("\n").filter(Boolean);
    let exprOut;
    if (plain && block && stmts.length === 0) {
      exprOut = wrapped(`(lambda ${paramNames}: UNDEFINED)`);
    } else if (single || (plain && stmts.length === 1 && ts.isReturnStatement(stmts[0]))) {
      const prev = hoistedDefs;
      hoistedDefs = [];
      const retExpr = single ? (isAsync ? settled(single) : emitExpr(single)) : "UNDEFINED";
      const mine = hoistedDefs;
      hoistedDefs = prev;
      const decls = scopeDecls();
      if (plain && mine.length === 0 && !decls.length) {
        exprOut = wrapped(`(lambda ${paramNames}: ${retExpr})`);
      } else {
        const fnName = ownName || `_fn_${++tmp}`;
        hoistedDefs.push((targetInd) => {
          const head = [...decls, ...prelude].map((l) => `${targetInd}    ${l}\n`).join("");
          const nested = mine.map((fn) => fn(targetInd + "    ")).join("");
          return `${ownThis ? `${targetInd}@${thisWrapper(node)}\n` : ""}${targetInd}${isAsync ? "async " : ""}def ${fnName}(${paramNames}):\n${head}${nested}${targetInd}    return ${retExpr}\n`;
        });
        exprOut = fnName;
      }
    } else {
      const fnName = ownName || `_fn_${++tmp}`;
      hoistFunctions(stmts);
      const prevInFunc = inFunc;
      inFunc = true;
      const prevInCtorNew = inCtorNew;
      inCtorNew = false;
      const mark = generatorMark(node, "");
      const bodyRel = emitStmtList(stmts, "    ");
      inFunc = prevInFunc;
      inCtorNew = prevInCtorNew;
      const decls = scopeDecls();
      hoistedDefs.push((targetInd) => {
        const preLines = [...decls, ...prelude].map((l) => `${targetInd}    ${l}\n`).join("");
        const indentedBody = bodyRel.split("\n").map((l) => (l ? targetInd + l : "")).join("\n");
        return `${ownThis ? `${targetInd}@${thisWrapper(node)}\n` : ""}${mark ? targetInd + mark : ""}${targetInd}${isAsync ? "async " : ""}def ${fnName}(${paramNames}):\n${preLines}${indentedBody}`;
      });
      exprOut = fnName;
    }
    popScope();
    thisName = prevThis;
    return exprOut;
  }
  // a JavaScript object is a Python dict here, and these names already mean something on a dict
  const DICT_METHODS = new Set(["clear", "copy", "fromkeys", "get", "items", "keys", "pop", "popitem", "setdefault", "update", "values"]);
  // names that a browser or a module loader defines and Node does not
  const NOT_IN_NODE = new Set(["window", "document", "self", "define", "importScripts", "XMLHttpRequest", "HTMLElement", "localStorage", "Deno", "Bun", "chrome"]);
  /** A trap for a name that the output has no counterpart of, which also lists it in the report. */
  function missingName(id) {
    const name = id.text;
    if (scopeStack.some((sc) => sc.bindings.has(name) || sc.predeclared.has(name)) || importedNames.has(name)) return null;
    const d = symbolOf(id)?.declarations?.find((x) => !x.getSourceFile().isDeclarationFile && !hasModifier(x, ts.SyntaxKind.DeclareKeyword));
    if (d) {
      let up = d;
      while (up && !ts.isImportDeclaration(up) && !ts.isSourceFile(up)) up = up.parent;
      if (!up || !ts.isImportDeclaration(up)) return null;
      const spec = up.moduleSpecifier.text;
      const target = resolveRelativeModule(spec, curSf.fileName);
      if (target && sfByNorm.has(target.toLowerCase())) return null;
      traps[`import(${spec})`] = "unmapped ES module";
      return `_trap(${pyStr(`import(${spec})`)})`;
    }
    traps[name] = "unmapped global name";
    return `_trap(${pyStr(name)})`;
  }
  /** What an async function returns: a promise in its place is waited for, so that the caller gets its value. */
  function settled(node) {
    const type = checker.getTypeAtLocation(node);
    const maybe = (type.flags & (ts.TypeFlags.Any | ts.TypeFlags.Unknown)) || (type.types || [type]).some((t) => t.symbol?.name === "Promise" || t.symbol?.name === "PromiseLike");
    if (!maybe || ts.isAwaitExpression(node)) return emitExpr(node);
    usesAsync = true;
    return `(await js_await(${emitExpr(node)}))`;
  }
  function isClass(ctor) {
    let sym = symbolOf(ctor);
    if (sym && sym.flags & ts.SymbolFlags.Alias) sym = checker.getAliasedSymbol(sym);
    const d = sym?.valueDeclaration;
    return Boolean(d) && (ts.isClassLike(d) || d.getSourceFile().isDeclarationFile);
  }
  function fromLibrary(id) {
    const d = symbolOf(id)?.declarations?.[0];
    return Boolean(d) && d.getSourceFile().isDeclarationFile;
  }
  /** A namespace that holds nothing but types leaves no code behind. */
  function onlyTypes(node) {
    if (!ts.isModuleDeclaration(node)) return false;
    if (!node.body) return true;
    if (ts.isModuleDeclaration(node.body)) return onlyTypes(node.body);
    return node.body.statements.every((s) => ts.isInterfaceDeclaration(s) || ts.isTypeAliasDeclaration(s) || hasModifier(s, ts.SyntaxKind.DeclareKeyword) || onlyTypes(s));
  }
  /** Whether a plain function has a `this` of its own that matters: it reads it, or it is a constructor with a prototype. */
  function needsThis(fn) {
    if (ts.isArrowFunction(fn)) return false;
    if (fn.parameters.some((p) => usesThis(p)) || usesThis(fn.body)) return true;
    const named = fn.name && ts.isIdentifier(fn.name) ? fn.name : ts.isVariableDeclaration(fn.parent) && ts.isIdentifier(fn.parent.name) ? fn.parent.name : null;
    return Boolean(named) && prototypeNames(fn.getSourceFile()).has(named.text);
  }
  /** Outside strict mode a call without an object gets the global object as `this`, not undefined. */
  function thisWrapper(fn) {
    const says = (stmts) => stmts.some((st) => ts.isExpressionStatement(st) && ts.isStringLiteral(st.expression) && st.expression.text === "use strict");
    for (let n = fn; n; n = n.parent) {
      if (ts.isClassLike(n) || (ts.isFunctionLike(n) && n.body && ts.isBlock(n.body) && says(n.body.statements))) return "JSThisFunction";
      if (ts.isSourceFile(n)) return ts.isExternalModule(n) || /\.[mc]?tsx?$/i.test(n.fileName) || says(n.statements) ? "JSThisFunction" : "JSSloppyFunction";
    }
    return "JSThisFunction";
  }
  const prototypesOf = new Map();
  function prototypeNames(sf) {
    if (!prototypesOf.has(sf)) {
      const names = new Set();
      const scan = (n) => {
        if (ts.isPropertyAccessExpression(n) && n.name.text === "prototype" && ts.isIdentifier(n.expression)) names.add(n.expression.text);
        ts.forEachChild(n, scan);
      };
      scan(sf);
      prototypesOf.set(sf, names);
    }
    return prototypesOf.get(sf);
  }
  function usesArguments(node) {
    if (ts.isIdentifier(node) && node.text === "arguments" && !(ts.isPropertyAccessExpression(node.parent) && node.parent.name === node) && !(ts.isPropertyAssignment(node.parent) && node.parent.name === node)) return true;
    return Boolean(ts.forEachChild(node, (c) => (ts.isFunctionLike(c) && !ts.isArrowFunction(c) ? undefined : usesArguments(c) || undefined)));
  }
  function usesThis(node) {
    if (node.kind === ts.SyntaxKind.ThisKeyword) return true;
    return Boolean(ts.forEachChild(node, (c) => (ts.isClassLike(c) || (ts.isFunctionLike(c) && !ts.isArrowFunction(c)) ? undefined : usesThis(c) || undefined)));
  }
  /** Whether evaluating `node` twice could differ from evaluating it once. */
  function hasEffects(node) {
    if (ts.isCallExpression(node) || ts.isNewExpression(node) || ts.isAwaitExpression(node) || ts.isYieldExpression(node)) return true;
    let writes = false;
    eachWrite(node, () => { writes = true; });
    if (writes || ((ts.isPrefixUnaryExpression(node) || ts.isPostfixUnaryExpression(node)) && node.operator <= ts.SyntaxKind.MinusMinusToken && node.operator >= ts.SyntaxKind.PlusPlusToken)) return true;
    return Boolean(ts.forEachChild(node, (c) => hasEffects(c) || undefined));
  }

  function emitClass(node, ind) {
    const prevThis = thisName;
    thisName = "self";
    const code = emitClassBody(node, ind);
    thisName = prevThis;
    return code;
  }
  function emitClassBody(node, ind) {
    iterationCaptures(node);
    const nm = node.name ? declareVar(node.name.text, true) : "_AnonClass";
    let base = "";
    if (node.heritageClauses) {
      for (const hc of node.heritageClauses) {
        if (hc.token === ts.SyntaxKind.ExtendsKeyword && hc.types.length > 0) {
          base = emitExpr(hc.types[0].expression);
        }
      }
    }
    const lines = [`${ind}class ${nm}${base ? `(${base})` : ""}:\n`];
    const fieldInits = [];
    const staticInits = [];
    let ctorNode = null;
    const members = [];

    for (const m of node.members) {
      if (ts.isIndexSignatureDeclaration(m)) continue;
      if (ts.isPropertyDeclaration(m)) {
        const mn = ts.isPrivateIdentifier(m.name) ? "_priv_" + m.name.text.slice(1) : safeId(m.name.text);
        if (hasModifier(m, ts.SyntaxKind.StaticKeyword)) {
          staticInits.push(`${ind}${nm}.${mn} = ${m.initializer ? emitExpr(m.initializer) : "UNDEFINED"}\n`);
        } else {
          fieldInits.push(`self.${mn} = ${m.initializer ? emitExpr(m.initializer) : "UNDEFINED"}`);
        }
      } else if (ts.isConstructorDeclaration(m)) {
        ctorNode = m;
      } else if (ts.isMethodDeclaration(m) || ts.isGetAccessorDeclaration(m) || ts.isSetAccessorDeclaration(m)) {
        members.push(m);
      }
    }

    // Emit constructor (__new__ when constructor returns an object, otherwise __init__)
    const paramPropInits = [];
    const ctorPrelude = [];
    let ctorParams = [];
    const useNewCtor = Boolean(ctorNode && ctorNode.body && ctorHasReturnValue(ctorNode.body));
    pushScope(true);
    if (ctorNode) {
      for (const p of ctorNode.parameters) {
        if (p.modifiers && p.modifiers.some((mod) =>
          mod.kind === ts.SyntaxKind.PublicKeyword || mod.kind === ts.SyntaxKind.PrivateKeyword ||
          mod.kind === ts.SyntaxKind.ProtectedKeyword || mod.kind === ts.SyntaxKind.ReadonlyKeyword)) {
          if (ts.isIdentifier(p.name)) {
            const pn = safeId(p.name.text);
            paramPropInits.push(`self.${pn} = ${pn}`);
          }
        }
      }
      ctorParams = emitParamList(ctorNode.parameters, ctorPrelude);
    }
    const ctorBodyLines = [];
    if (ctorNode && ctorNode.body) {
      hoistFunctions(ctorNode.body.statements);
      let wroteFields = false;
      const bodyStmts = ctorNode.body.statements;
      const hasSuperCall = bodyStmts.some((st) =>
        ts.isExpressionStatement(st) && ts.isCallExpression(st.expression) && st.expression.expression.kind === ts.SyntaxKind.SuperKeyword
      );
      if (ctorPrelude.length) ctorBodyLines.push(...ctorPrelude.map((l) => `${ind}        ${l}\n`));
      if (!hasSuperCall) {
        for (const fi of [...fieldInits, ...paramPropInits]) ctorBodyLines.push(`${ind}        ${fi}\n`);
        wroteFields = true;
      }
      const prevInFuncCtor = inFunc;
      const prevInCtorNew = inCtorNew;
      inFunc = true;
      inCtorNew = useNewCtor;
      for (const st of bodyStmts) {
        ctorBodyLines.push(emitStmtList([st], ind + "        "));
        if (!wroteFields && ts.isExpressionStatement(st) && ts.isCallExpression(st.expression) && st.expression.expression.kind === ts.SyntaxKind.SuperKeyword) {
          for (const fi of [...fieldInits, ...paramPropInits]) ctorBodyLines.push(`${ind}        ${fi}\n`);
          wroteFields = true;
        }
      }
      inFunc = prevInFuncCtor;
      inCtorNew = prevInCtorNew;
      if (!bodyStmts.length && !fieldInits.length && !paramPropInits.length && !useNewCtor) ctorBodyLines.push(`${ind}        pass\n`);
    } else {
      for (const fi of [...fieldInits, ...paramPropInits]) ctorBodyLines.push(`${ind}        ${fi}\n`);
      if (!fieldInits.length && !paramPropInits.length) ctorBodyLines.push(`${ind}        pass\n`);
    }
    const ctorScope = popScope();
    const ctorDecls = formatScopeDecls(ctorScope, ind + "        ");
    if (useNewCtor) {
      lines.push(`${ind}    def __new__(cls${ctorParams.length ? ", " + ctorParams.join(", ") : ""}):\n`);
      if (ctorDecls) lines.push(ctorDecls);
      lines.push(`${ind}        self = super().__new__(cls)\n`);
      lines.push(...ctorBodyLines);
      lines.push(`${ind}        return self\n`);
      lines.push(`${ind}    def __init__(self, *args, **kwargs):\n`);
      lines.push(`${ind}        pass\n`);
    } else {
      lines.push(`${ind}    def __init__(self${ctorParams.length ? ", " + ctorParams.join(", ") : ""}):\n`);
      if (ctorDecls) lines.push(ctorDecls);
      lines.push(...ctorBodyLines);
    }

    // Emit methods / getters / setters
    const prevInFunc = inFunc;
    inFunc = true;
    for (const m of members) {
      if (!m.body) continue;
      const isStatic = hasModifier(m, ts.SyntaxKind.StaticKeyword);
      const isAsync = hasAsyncFlag(m);
      if (isAsync) usesAsync = true;
      const mn = ts.isPrivateIdentifier(m.name) ? "_priv_" + m.name.text.slice(1)
        : m.asteriskToken && ts.isComputedPropertyName(m.name) && m.name.expression.getText() === "Symbol.iterator" ? "__iter__" : safeId(m.name.text);
      if (ts.isComputedPropertyName(m.name) && mn !== "__iter__") errors.push(`${loc(curSf, m)}: unsupported computed name of a method`);
      pushScope(true);
      const prelude = [];
      const params = ts.isMethodDeclaration(m) ? bareArguments(m, emitParamList(m.parameters, prelude), prelude) : emitParamList(m.parameters, prelude, !ts.isSetAccessorDeclaration(m));
      hoistFunctions(m.body.statements);
      const mBody = emitStmtList(m.body.statements, ind + "        ");
      const mScope = popScope();
      const mDecls = formatScopeDecls(mScope, ind + "        ");
      if (ts.isGetAccessorDeclaration(m) && isStatic) {
        lines.push(`${ind}    @_StaticProperty\n`);
        lines.push(`${ind}    def ${mn}():\n`);
      } else if (ts.isGetAccessorDeclaration(m)) {
        lines.push(`${ind}    @property\n`);
        lines.push(`${ind}    def ${mn}(self):\n`);
      } else if (ts.isSetAccessorDeclaration(m)) {
        lines.push(`${ind}    @${mn}.setter\n`);
        lines.push(`${ind}    def ${mn}(self, ${params.join(", ")}):\n`);
      } else if (isStatic) {
        lines.push(`${ind}    @staticmethod\n`);
        lines.push(`${generatorMark(m, ind + "    ")}${ind}    ${isAsync ? "async " : ""}def ${mn}(${params.join(", ")}):\n`);
      } else {
        lines.push(`${generatorMark(m, ind + "    ")}${ind}    ${isAsync ? "async " : ""}def ${mn}(self${params.length ? ", " + params.join(", ") : ""}):\n`);
      }
      if (mDecls) lines.push(mDecls);
      if (prelude.length) lines.push(...prelude.map((l) => `${ind}        ${l}\n`));
      lines.push(mBody);
    }
    inFunc = prevInFunc;
    if (staticInits.length) lines.push(...staticInits);
    return lines.join("");
  }

  function isCompoundAssign(kind) {
    return [
      ts.SyntaxKind.PlusEqualsToken, ts.SyntaxKind.MinusEqualsToken,
      ts.SyntaxKind.AsteriskEqualsToken, ts.SyntaxKind.SlashEqualsToken,
      ts.SyntaxKind.PercentEqualsToken, ts.SyntaxKind.AmpersandEqualsToken,
      ts.SyntaxKind.BarEqualsToken, ts.SyntaxKind.CaretEqualsToken,
      ts.SyntaxKind.LessThanLessThanEqualsToken, ts.SyntaxKind.GreaterThanGreaterThanEqualsToken,
      ts.SyntaxKind.GreaterThanGreaterThanGreaterThanEqualsToken,
      ts.SyntaxKind.QuestionQuestionEqualsToken, ts.SyntaxKind.AsteriskAsteriskEqualsToken,
      ts.SyntaxKind.AmpersandAmpersandEqualsToken, ts.SyntaxKind.BarBarEqualsToken,
    ].includes(kind);
  }

  function emitAssignStmt(left, right, ind) {
    const rv = emitExpr(right);
    if (ts.isElementAccessExpression(left)) {
      return `${ind}js_set(${emitExpr(left.expression)}, ${emitExpr(left.argumentExpression)}, ${rv})\n`;
    }
    if (ts.isPropertyAccessExpression(left)) {
      const prop = ts.isPrivateIdentifier(left.name) ? "_priv_" + left.name.text.slice(1) : safeId(left.name.text);
      if (!ts.isPrivateIdentifier(left.name) && prop !== left.name.text) return `${ind}js_set(${emitExpr(left.expression)}, ${pyStr(left.name.text)}, ${rv})\n`;
      return `${ind}${emitExpr(left.expression)}.${prop} = ${rv}\n`;
    }
    if (ts.isIdentifier(left)) {
      markWrite(left.text);
      return `${ind}${resolveVar(left.text)} = ${rv}\n`;
    }
    if (ts.isObjectLiteralExpression(left) || ts.isArrayLiteralExpression(left)) {
      const tv = `_tmp_${++tmp}`;
      return `${ind}${tv} = ${rv}\n` + emitAssignDestructure(left, tv, ind);
    }
    return `${ind}${emitExpr(left)} = ${rv}\n`;
  }

  function emitAssignDestructure(left, src, ind) {
    const lines = [];
    if (ts.isArrayLiteralExpression(left)) {
      lines.push(`${ind}${src} = js_parts(${src}, ${left.elements.length})\n`);
      left.elements.forEach((el, i) => {
        if (ts.isOmittedExpression(el)) return;
        if (ts.isIdentifier(el)) {
          markWrite(el.text);
          lines.push(`${ind}${resolveVar(el.text)} = js_get(${src}, ${i})\n`);
        } else if (ts.isPropertyAccessExpression(el) && !ts.isPrivateIdentifier(el.name)) lines.push(`${ind}js_set(${emitExpr(el.expression)}, ${pyStr(el.name.text)}, js_get(${src}, ${i}))\n`);
        else if (ts.isElementAccessExpression(el)) lines.push(`${ind}js_set(${emitExpr(el.expression)}, ${emitExpr(el.argumentExpression)}, js_get(${src}, ${i}))\n`);
        else errors.push(`${loc(curSf, el)}: unsupported destructuring target ${ts.SyntaxKind[el.kind]}`);
      });
    } else {
      errors.push(`${loc(curSf, left)}: unsupported destructuring assignment to an object pattern`);
    }
    return lines.join("");
  }

  /** Emits the object and key of `left` once, before a statement that both reads and writes it. */
  function onceOnly(left, ind) {
    if (!(ts.isElementAccessExpression(left) || ts.isPropertyAccessExpression(left)) || !hasEffects(left)) return undefined;
    const obj = `_obj_${++tmp}`, key = `_key_${tmp}`;
    const prop = ts.isElementAccessExpression(left) ? emitExpr(left.argumentExpression)
      : pyStr(ts.isPrivateIdentifier(left.name) ? "_priv_" + left.name.text.slice(1) : left.name.text);
    return { lines: `${ind}${obj} = ${emitExpr(left.expression)}\n${ind}${key} = ${prop}\n`, obj, key, read: `js_get(${obj}, ${key})` };
  }

  function compoundValue(left, kind, right, lv) {
    const rv = emitExpr(right);
    const big = isBigIntType(left) || isBigIntType(right);
    let rhs;
    switch (kind) {
      case ts.SyntaxKind.PlusEqualsToken: rhs = big ? `(${lv} + ${rv})` : `js_add(${lv}, ${rv})`; break;
      case ts.SyntaxKind.MinusEqualsToken: rhs = big ? `(${lv} - ${rv})` : `(js_num(${lv}) - js_num(${rv}))`; break;
      case ts.SyntaxKind.AsteriskEqualsToken: rhs = big ? `(${lv} * ${rv})` : `(js_num(${lv}) * js_num(${rv}))`; break;
      case ts.SyntaxKind.SlashEqualsToken: rhs = big ? `js_bigint_div(${lv}, ${rv})` : `js_div(${lv}, ${rv})`; break;
      case ts.SyntaxKind.PercentEqualsToken: rhs = big ? `js_bigint_mod(${lv}, ${rv})` : `js_mod(${lv}, ${rv})`; break;
      case ts.SyntaxKind.AmpersandEqualsToken: rhs = big ? `(${lv} & ${rv})` : `(js_i32(${lv}) & js_i32(${rv}))`; break;
      case ts.SyntaxKind.BarEqualsToken: rhs = big ? `(${lv} | ${rv})` : `(js_i32(${lv}) | js_i32(${rv}))`; break;
      case ts.SyntaxKind.CaretEqualsToken: rhs = big ? `(${lv} ^ ${rv})` : `(js_i32(${lv}) ^ js_i32(${rv}))`; break;
      case ts.SyntaxKind.LessThanLessThanEqualsToken: rhs = big ? `js_bigint_shl(${lv}, ${rv})` : `js_i32(js_i32(${lv}) << (js_u32(${rv}) & 31))`; break;
      case ts.SyntaxKind.GreaterThanGreaterThanEqualsToken: rhs = big ? `js_bigint_shr(${lv}, ${rv})` : `js_i32(js_i32(${lv}) >> (js_u32(${rv}) & 31))`; break;
      case ts.SyntaxKind.GreaterThanGreaterThanGreaterThanEqualsToken: rhs = `(js_u32(${lv}) >> (js_u32(${rv}) & 31))`; break;
      case ts.SyntaxKind.QuestionQuestionEqualsToken: rhs = `(${rv} if (${lv} is None or ${lv} is UNDEFINED) else ${lv})`; break;
      case ts.SyntaxKind.AsteriskAsteriskEqualsToken: rhs = big ? `(${lv} ** ${rv})` : `(js_num(${lv}) ** js_num(${rv}))`; break;
      case ts.SyntaxKind.AmpersandAmpersandEqualsToken: rhs = `(${rv} if js_truthy(${lv}) else ${lv})`; break;
      case ts.SyntaxKind.BarBarEqualsToken: rhs = `(${lv} if js_truthy(${lv}) else ${rv})`; break;
      default:
        errors.push(`${loc(curSf, left)}: unsupported assignment ${ts.SyntaxKind[kind]}`);
        rhs = rv;
    }
    return rhs;
  }
  function emitCompoundAssignStmt(left, kind, right, ind) {
    const once = onceOnly(left, ind);
    const lv = once ? once.read : emitExpr(left);
    const rhs = compoundValue(left, kind, right, lv);
    if (once) return `${once.lines}${ind}js_set(${once.obj}, ${once.key}, ${rhs})\n`;
    if (ts.isElementAccessExpression(left)) {
      return `${ind}js_set(${emitExpr(left.expression)}, ${emitExpr(left.argumentExpression)}, ${rhs})\n`;
    }
    if (ts.isPropertyAccessExpression(left)) {
      const prop = ts.isPrivateIdentifier(left.name) ? "_priv_" + left.name.text.slice(1) : left.name.text;
      return `${ind}js_set(${emitExpr(left.expression)}, ${pyStr(prop)}, ${rhs})\n`;
    }
    if (ts.isIdentifier(left)) markWrite(left.text);
    return `${ind}${lv} = ${rhs}\n`;
  }

  function emitUpdateStmt(operand, delta, ind) {
    const once = onceOnly(operand, ind);
    if (once) return `${once.lines}${ind}js_set(${once.obj}, ${once.key}, (js_num(${once.read})${delta}))\n`;
    const lv = emitExpr(operand);
    if (ts.isElementAccessExpression(operand)) {
      return `${ind}js_set(${emitExpr(operand.expression)}, ${emitExpr(operand.argumentExpression)}, (js_num(${lv})${delta}))\n`;
    }
    if (ts.isPropertyAccessExpression(operand)) {
      const prop = ts.isPrivateIdentifier(operand.name) ? "_priv_" + operand.name.text.slice(1) : operand.name.text;
      return `${ind}js_set(${emitExpr(operand.expression)}, ${pyStr(prop)}, (js_num(${lv})${delta}))\n`;
    }
    if (ts.isIdentifier(operand)) markWrite(operand.text);
    return `${ind}${lv} = (js_num(${lv})${delta})\n`;
  }

  function emitExpr(node) {
    if (!node) return "UNDEFINED";
    if (ts.isParenthesizedExpression(node)) return `(${emitExpr(node.expression)})`;
    if (ts.isAsExpression(node) || ts.isTypeAssertionExpression(node) || ts.isNonNullExpression(node) || ts.isSatisfiesExpression?.(node)) {
      return emitExpr(node.expression);
    }
    if (node.kind === ts.SyntaxKind.NullKeyword) return "None";
    if (node.kind === ts.SyntaxKind.TrueKeyword) return "True";
    if (node.kind === ts.SyntaxKind.FalseKeyword) return "False";
    if (node.kind === ts.SyntaxKind.ThisKeyword) {
      if (thisName === null) {
        // at the top of a file `this` is the exports of a CommonJS module and undefined in an ES module
        let around = functionAround(node);
        while (around && ts.isArrowFunction(around)) around = functionAround(around);
        if (around && ts.isSourceFile(around)) {
          if (ts.isExternalModule(around)) return "UNDEFINED";
          if (isCjsMode) return "_js_exports";
        }
        errors.push(`${loc(curSf, node)}: unsupported this outside a function`);
        return "UNDEFINED";
      }
      return thisName;
    }
    if (node.kind === ts.SyntaxKind.SuperKeyword) return "super()";
    if (ts.isIdentifier(node)) {
      if (node.text === "undefined") return "UNDEFINED";
      if (node.text === "NaN") return "float('nan')";
      if (node.text === "Infinity") return "float('inf')";
      if (node.text === "Math") return "JSMath";
      if (node.text === "JSON") return "JSJSON";
      if (node.text === "Object") return "JSObject";
      if (node.text === "Number") return "JSNumber";
      if (node.text === "Promise") return "JSPromise";
      if (node.text === "Date") return "JSDate";
      if (node.text === "URL") return "JSURL";
      if (node.text === "URLSearchParams") return "JSURLSearchParams";
      if (node.text === "Buffer") return "JSBuffer";
      if (node.text === "TextEncoder") return "JSTextEncoder";
      if (node.text === "TextDecoder") return "JSTextDecoder";
      if (node.text === "Uint8Array") return "JSBuffer";
      if (node.text === "parseInt") return "js_parse_int";
      if (node.text === "parseFloat") return "js_parse_float";
      const uri = { encodeURIComponent: "js_encode_uri_component", encodeURI: "js_encode_uri", decodeURIComponent: "js_decode_uri_component", decodeURI: "js_decode_uri", URIError: "JSURIError" };
      if (Object.hasOwn(uri, node.text) && !scopeStack.some((sc) => sc.bindings.has(node.text))) return uri[node.text];
      if (node.text === "isNaN") return "(lambda _x: math.isnan(js_num(_x)))";
      if (node.text === "isFinite") return "(lambda _x: math.isfinite(js_num(_x)))";
      if (node.text === "module" && !scopeStack.some((sc) => sc.bindings.has("module"))) {
        usesModule = true;
        return "module";
      }
      if (node.text === "Error") return "JSError";
      if (node.text === "TypeError") return "JSTypeError";
      if (node.text === "RangeError") return "JSRangeError";
      if ((node.text === "SyntaxError" || node.text === "ReferenceError") && !scopeStack.some((sc) => sc.bindings.has(node.text))) return "JS" + node.text;
      return missingName(node) || resolveVar(node.text);
    }
    if (ts.isNumericLiteral(node)) {
      const txt = node.text.replace(/_/g, "");
      // above this Python's exact integers and JavaScript's doubles would part
      return /^\d+$/.test(txt) && Number(txt) >= 2 ** 40 ? `${BigInt(Number(txt))}.0` : txt;
    }
    if (ts.isBigIntLiteral(node)) {
      return node.text.replace(/n$/i, "").replace(/_/g, "");
    }
    if (ts.isStringLiteral(node) || ts.isNoSubstitutionTemplateLiteral(node)) {
      return pyStr(node.text);
    }
    if (ts.isTemplateExpression(node)) {
      const parts = [pyStr(node.head.text)];
      for (const span of node.templateSpans) {
        parts.push(`js_str(${emitExpr(span.expression)})`);
        if (span.literal.text) parts.push(pyStr(span.literal.text));
      }
      return "(" + parts.join(" + ") + ")";
    }
    if (ts.isRegularExpressionLiteral(node)) {
      const raw = node.text;
      const last = raw.lastIndexOf("/");
      const pat = raw.slice(1, last);
      const flags = raw.slice(last + 1);
      return `JSRegExp(${pyStr(pat)}, ${pyStr(flags)})`;
    }
    if (ts.isArrayLiteralExpression(node)) {
      const hasSpread = node.elements.some((el) => ts.isSpreadElement(el));
      if (!hasSpread) return `JSArray([${node.elements.map(emitExpr).join(", ")}])`;
      const parts = node.elements.map((el) => ts.isSpreadElement(el) ? `list(${emitExpr(el.expression)})` : `[${emitExpr(el)}]`);
      return `JSArray(${parts.join(" + ")})`;
    }
    if (ts.isObjectLiteralExpression(node)) {
      const hasSpread = node.properties.some((p) => ts.isSpreadAssignment(p));
      const entries = [];
      for (const p of node.properties) {
        if (ts.isSpreadAssignment(p)) {
          entries.push(`**${emitExpr(p.expression)}`);
        } else if (ts.isShorthandPropertyAssignment(p)) {
          entries.push(`${pyStr(p.name.text)}: ${emitExpr(p.name)}`);
        } else if (ts.isPropertyAssignment(p)) {
          const k = ts.isComputedPropertyName(p.name) ? emitExpr(p.name.expression) : (ts.isIdentifier(p.name) ? pyStr(p.name.text) : pyStr(p.name.text));
          entries.push(`${k}: ${emitExpr(p.initializer)}`);
        } else if (ts.isMethodDeclaration(p) && !ts.isPrivateIdentifier(p.name)) {
          const k = ts.isComputedPropertyName(p.name) ? emitExpr(p.name.expression) : pyStr(p.name.text);
          entries.push(`${k}: ${emitFunctionExpr(p)}`);
        } else {
          errors.push(`${loc(curSf, p)}: unsupported object literal member ${ts.SyntaxKind[p.kind]}`);
        }
      }
      return `JSObj({${entries.join(", ")}})`;
    }
    if (ts.isPropertyAccessExpression(node)) {
      const prop = ts.isPrivateIdentifier(node.name) ? "_priv_" + node.name.text.slice(1) : node.name.text;
      if (ts.isIdentifier(node.expression) && node.expression.text === "process") {
        if (prop === "env") return "js_process_env()";
        const adapted = tryAdapter([`process.${prop}`], []);
        if (adapted !== null) return adapted;
        traps[`process.${prop}`] = "unmapped Node.js global API";
        return `_trap(${pyStr(`process.${prop}`)})`;
      }
      if (node.questionDotToken) {
        const tv = `_opt_${++tmp}`;
        return `(UNDEFINED if ((${tv} := ${emitExpr(node.expression)}) is None or ${tv} is UNDEFINED) else js_get(${tv}, ${pyStr(prop)}))`;
      }
      const array = ts.isIdentifier(node.expression) && node.expression.text === "Array" && !scopeStack.some((sc) => sc.bindings.has("Array"));
      const obj = array ? "Array" : emitExpr(node.expression);
      if (prop === "prototype" && obj === "Array") return "JSArrayStatic.prototype";
      if (prop === "from" && obj === "Array") return "JSArrayStatic.from_";
      if (prop === "isArray" && obj === "Array") return "JSArrayStatic.isArray";
      if (prop === "length") return `js_get(${obj}, 'length')`;
      if (prop === "size") return `js_get(${obj}, 'size')`;
      return `js_get(${obj}, ${pyStr(prop)})`;
    }
    if (ts.isElementAccessExpression(node)) {
      const obj = emitExpr(node.expression);
      const idx = emitExpr(node.argumentExpression);
      if (node.questionDotToken) {
        const tv = `_opt_${++tmp}`;
        return `(UNDEFINED if ((${tv} := ${obj}) is None or ${tv} is UNDEFINED) else js_get(${tv}, ${idx}))`;
      }
      return `js_get(${obj}, ${idx})`;
    }
    if (ts.isNewExpression(node)) {
      const ctor = node.expression;
      const args = (node.arguments || []).map((a) => ts.isSpreadElement(a) ? "*" + emitExpr(a.expression) : emitExpr(a));
      if (ts.isIdentifier(ctor)) {
        if (ctor.text === "Map") return `JSMap(${args.join(", ")})`;
        if (ctor.text === "Set") return `JSSet(${args.join(", ")})`;
        if (ctor.text === "RegExp") return `JSRegExp(${args.join(", ")})`;
        if (ctor.text === "Date") return `JSDate(${args.join(", ")})`;
        if (ctor.text === "URL") return `JSURL(${args.join(", ")})`;
        if (ctor.text === "URLSearchParams") return `JSURLSearchParams(${args.join(", ")})`;
        if (ctor.text === "TextEncoder") return `JSTextEncoder(${args.join(", ")})`;
        if (ctor.text === "TextDecoder") return `JSTextDecoder(${args.join(", ")})`;
        if (ctor.text === "Uint8Array") return `JSBuffer(${args.join(", ")})`;
        if (ctor.text === "Array") return args.length === 1 ? `JSArray([UNDEFINED] * int(${args[0]}))` : `JSArray([${args.join(", ")}])`;
        if (ctor.text === "Error") return `JSError(${args.join(", ")})`;
        if (ctor.text === "TypeError") return `JSTypeError(${args.join(", ")})`;
        if (ctor.text === "RangeError") return `JSRangeError(${args.join(", ")})`;
        if (ctor.text === "SyntaxError" || ctor.text === "ReferenceError") return `${emitExpr(ctor)}(${args.join(", ")})`;
      }
      if (!isClass(ctor)) return `js_new(${[emitExpr(ctor), ...args].join(", ")})`;
      return `${emitExpr(ctor)}(${args.join(", ")})`;
    }
    if (ts.isCallExpression(node)) return emitCall(node);
    if (ts.isAwaitExpression(node)) {
      usesAsync = true;
      const around = functionAround(node);
      if (useModuleLoader && (!around || ts.isSourceFile(around))) errors.push(`${loc(curSf, node)}: unsupported await at the top of a module that is loaded by another`);
      if (!around || ts.isSourceFile(around)) topAwait = true;
      const promise = checker.getTypeAtLocation(node.expression).symbol?.name === "Promise";
      return promise ? `(await ${emitExpr(node.expression)})` : `(await js_await(${emitExpr(node.expression)}))`;
    }
    if (ts.isYieldExpression(node)) return emitYield(node);
    if (ts.isArrowFunction(node) || ts.isFunctionExpression(node)) return emitFunctionExpr(node);
    if (ts.isConditionalExpression(node)) {
      return `(${emitExpr(node.whenTrue)} if js_truthy(${emitExpr(node.condition)}) else ${emitExpr(node.whenFalse)})`;
    }
    if (ts.isPrefixUnaryExpression(node)) {
      const op = node.operator;
      if (op === ts.SyntaxKind.PlusPlusToken || op === ts.SyntaxKind.MinusMinusToken) {
        const delta = op === ts.SyntaxKind.PlusPlusToken ? "1" : "-1";
        if (ts.isPropertyAccessExpression(node.operand)) {
          return `js_update_prop(${emitExpr(node.operand.expression)}, ${pyStr(node.operand.name.text)}, ${delta}, False)`;
        }
        if (ts.isElementAccessExpression(node.operand)) {
          return `js_update_prop(${emitExpr(node.operand.expression)}, ${emitExpr(node.operand.argumentExpression)}, ${delta}, False)`;
        }
        if (!ts.isIdentifier(node.operand)) {
          errors.push(`${loc(curSf, node)}: the operand of ${op === ts.SyntaxKind.PlusPlusToken ? "++" : "--"} is not a variable`);
          return "UNDEFINED";
        }
        markWrite(node.operand.text);
        const a = emitExpr(node.operand);
        return `(${a} := js_num(${a}) + (${delta}))`;
      }
      const a = emitExpr(node.operand);
      const bigOp = isBigIntType(node.operand);
      switch (op) {
        case ts.SyntaxKind.PlusToken: return bigOp ? `(+${a})` : `js_num(${a})`;
        case ts.SyntaxKind.MinusToken: return bigOp ? `(-${a})` : `(-js_num(${a}))`;
        case ts.SyntaxKind.TildeToken: return bigOp ? `(~${a})` : `js_i32(~js_i32(${a}))`;
        case ts.SyntaxKind.ExclamationToken: return `(not js_truthy(${a}))`;
        default: break;
      }
    }
    if (ts.isPostfixUnaryExpression(node)) {
      const op = node.operator;
      if (op === ts.SyntaxKind.PlusPlusToken || op === ts.SyntaxKind.MinusMinusToken) {
        const delta = op === ts.SyntaxKind.PlusPlusToken ? "1" : "-1";
        if (ts.isPropertyAccessExpression(node.operand)) {
          return `js_update_prop(${emitExpr(node.operand.expression)}, ${pyStr(node.operand.name.text)}, ${delta}, True)`;
        }
        if (ts.isElementAccessExpression(node.operand)) {
          return `js_update_prop(${emitExpr(node.operand.expression)}, ${emitExpr(node.operand.argumentExpression)}, ${delta}, True)`;
        }
        if (ts.isIdentifier(node.operand)) markWrite(node.operand.text);
        const a = emitExpr(node.operand);
        return `[_o := ${a}, ${a} := js_num(_o) + (${delta})][0]`;
      }
    }
    if (ts.isTypeOfExpression(node)) {
      if (ts.isIdentifier(node.expression) && node.expression.text === "process" && !scopeStack.some((sc) => sc.bindings.has("process"))) {
        return pyStr("object");
      }
      if (ts.isIdentifier(node.expression) && NOT_IN_NODE.has(node.expression.text) && missingName(node.expression)) return pyStr("undefined");
      return `js_typeof(${emitExpr(node.expression)})`;
    }
    if (ts.isDeleteExpression(node)) return emitDelete(node);
    if (ts.isTaggedTemplateExpression(node)) return emitTaggedTemplate(node);
    if (ts.isMetaProperty(node)) {
      const name = node.getText();
      if (node.keywordToken === ts.SyntaxKind.NewKeyword) errors.push(`${loc(curSf, node)}: unsupported new.target`);
      traps[name] = "no counterpart of the module's own metadata";
      return `_trap(${pyStr(name)})`;
    }
    if (ts.isVoidExpression(node)) return `([${emitExpr(node.expression)}], UNDEFINED)[1]`;
    if (ts.isBinaryExpression(node)) return emitBinary(node);
    errors.push(`${loc(curSf, node)}: unsupported expression ${ts.SyntaxKind[node.kind]}`);
    return "UNDEFINED";
  }

  /** A literal too small for repeated additions of it to reach 2 ** 53. */
  function smallNumber(node) {
    while (ts.isParenthesizedExpression(node) || (ts.isPrefixUnaryExpression(node) && node.operator === ts.SyntaxKind.MinusToken)) node = node.expression || node.operand;
    return ts.isNumericLiteral(node) && Math.abs(Number(node.text)) < 2 ** 20;
  }
  function emitDelete(node) {
    let t = node.expression;
    while (ts.isParenthesizedExpression(t) || ts.isNonNullExpression(t) || ts.isAsExpression(t)) t = t.expression;
    const member = ts.isPropertyAccessExpression(t) && !ts.isPrivateIdentifier(t.name) ? pyStr(t.name.text)
      : ts.isElementAccessExpression(t) ? emitExpr(t.argumentExpression) : null;
    if (member === null) {
      errors.push(`${loc(curSf, node)}: unsupported delete of something other than a property`);
      return "UNDEFINED";
    }
    if (ts.isPropertyAccessExpression(t.expression) && t.expression.getText() === "process.env") {
      traps["delete process.env"] = "the environment is a snapshot here";
      return `_trap("delete process.env")`;
    }
    if (t.questionDotToken) {
      const tv = `_opt_${++tmp}`;
      return `(True if ((${tv} := ${emitExpr(t.expression)}) is None or ${tv} is UNDEFINED) else js_delete(${tv}, ${member}))`;
    }
    return `js_delete(${emitExpr(t.expression)}, ${member})`;
  }
  function emitTaggedTemplate(node) {
    const t = node.template;
    const pieces = ts.isNoSubstitutionTemplateLiteral(t) ? [t] : [t.head, ...t.templateSpans.map((x) => x.literal)];
    const raw = pieces.map((x) => x.getText().replace(/^[`}]/, "").replace(/(`|\$\{)$/, "").replace(/\r\n?/g, "\n"));
    const values = ts.isNoSubstitutionTemplateLiteral(t) ? [] : t.templateSpans.map((x) => emitExpr(x.expression));
    if (node.tag.getText() === "String.raw") return "(" + raw.map((x, i) => pyStr(x) + (i < values.length ? ` + js_str(${values[i]})` : "")).join(" + ") + ")";
    if (pieces.some((x) => x.text === undefined)) errors.push(`${loc(curSf, node)}: unsupported escape in a tagged template`);
    const args = [`js_template([${pieces.map((x) => pyStr(x.text)).join(", ")}], [${raw.map(pyStr).join(", ")}])`, ...values].join(", ");
    return `${emitCallee(node.tag)}(${args})`;
  }
  /** A function to call at once: a method keeps the object it was read from as its `this`. */
  function emitCallee(fn) {
    if (ts.isPropertyAccessExpression(fn) && !ts.isPrivateIdentifier(fn.name) && !fn.questionDotToken) return `js_bound(${emitExpr(fn.expression)}, ${pyStr(fn.name.text)})`;
    if (ts.isElementAccessExpression(fn) && !fn.questionDotToken) return `js_bound(${emitExpr(fn.expression)}, ${emitExpr(fn.argumentExpression)})`;
    return emitExpr(fn);
  }
  function emitCompoundAssignExpr(node) {
    const left = node.left, kind = node.operatorToken.kind;
    if (ts.isIdentifier(left)) {
      markWrite(left.text);
      const v = emitExpr(left);
      return `(${v} := ${compoundValue(left, kind, node.right, v)})`;
    }
    if (!ts.isPropertyAccessExpression(left) && !ts.isElementAccessExpression(left)) {
      errors.push(`${loc(curSf, node)}: unsupported assignment target ${ts.SyntaxKind[left.kind]}`);
      return "UNDEFINED";
    }
    const o = `_obj_${++tmp}`, key = `_key_${tmp}`;
    const prop = ts.isElementAccessExpression(left) ? emitExpr(left.argumentExpression)
      : pyStr(ts.isPrivateIdentifier(left.name) ? "_priv_" + left.name.text.slice(1) : left.name.text);
    return `js_set((${o} := ${emitExpr(left.expression)}), (${key} := ${prop}), ${compoundValue(left, kind, node.right, `js_get(${o}, ${key})`)})`;
  }
  function emitBinary(node) {
    const k = node.operatorToken.kind;
    if (isCompoundAssign(k)) return emitCompoundAssignExpr(node);
    const l = emitExpr(node.left), r = emitExpr(node.right);
    const big = isBigIntType(node.left) || isBigIntType(node.right);
    switch (k) {
      case ts.SyntaxKind.PlusToken:
        if (big && !isStringType(node.left) && !isStringType(node.right)) return `(${l} + ${r})`;
        if (isNumericType(node.left) && isNumericType(node.right)) return smallNumber(node.left) || smallNumber(node.right) ? `(${l} + ${r})` : `js_add(${l}, ${r})`;
        if (isStringType(node.left) || isStringType(node.right)) return `(js_str(${l}) + js_str(${r}))`;
        return `js_add(${l}, ${r})`;
      case ts.SyntaxKind.MinusToken: return big ? `(${l} - ${r})` : `(js_num(${l}) - js_num(${r}))`;
      case ts.SyntaxKind.AsteriskToken: return big ? `(${l} * ${r})` : `(js_num(${l}) * js_num(${r}))`;
      case ts.SyntaxKind.AsteriskAsteriskToken: return big ? `(${l} ** ${r})` : `(js_num(${l}) ** js_num(${r}))`;
      case ts.SyntaxKind.SlashToken: return big ? `js_bigint_div(${l}, ${r})` : `js_div(${l}, ${r})`;
      case ts.SyntaxKind.PercentToken: return big ? `js_bigint_mod(${l}, ${r})` : `js_mod(${l}, ${r})`;
      case ts.SyntaxKind.EqualsEqualsEqualsToken: return `js_strict_eq(${l}, ${r})`;
      case ts.SyntaxKind.ExclamationEqualsEqualsToken: return `(not js_strict_eq(${l}, ${r}))`;
      case ts.SyntaxKind.EqualsEqualsToken: return `js_eq(${l}, ${r})`;
      case ts.SyntaxKind.ExclamationEqualsToken: return `(not js_eq(${l}, ${r}))`;
      case ts.SyntaxKind.LessThanToken: return `(${l} < ${r})`;
      case ts.SyntaxKind.LessThanEqualsToken: return `(${l} <= ${r})`;
      case ts.SyntaxKind.GreaterThanToken: return `(${l} > ${r})`;
      case ts.SyntaxKind.GreaterThanEqualsToken: return `(${l} >= ${r})`;
      case ts.SyntaxKind.AmpersandToken: return big ? `(${l} & ${r})` : `js_i32(js_i32(${l}) & js_i32(${r}))`;
      case ts.SyntaxKind.BarToken: return big ? `(${l} | ${r})` : `js_i32(js_i32(${l}) | js_i32(${r}))`;
      case ts.SyntaxKind.CaretToken: return big ? `(${l} ^ ${r})` : `js_i32(js_i32(${l}) ^ js_i32(${r}))`;
      case ts.SyntaxKind.LessThanLessThanToken: return big ? `js_bigint_shl(${l}, ${r})` : `js_i32(js_i32(${l}) << (js_u32(${r}) & 31))`;
      case ts.SyntaxKind.GreaterThanGreaterThanToken: return big ? `js_bigint_shr(${l}, ${r})` : `js_i32(js_i32(${l}) >> (js_u32(${r}) & 31))`;
      case ts.SyntaxKind.GreaterThanGreaterThanGreaterThanToken: return `(js_u32(${l}) >> (js_u32(${r}) & 31))`;
      case ts.SyntaxKind.AmpersandAmpersandToken: {
        const tv = `_and_${++tmp}`;
        return `(${r} if js_truthy((${tv} := ${l})) else ${tv})`;
      }
      case ts.SyntaxKind.BarBarToken: {
        const tv = `_or_${++tmp}`;
        return `(${tv} if js_truthy((${tv} := ${l})) else ${r})`;
      }
      case ts.SyntaxKind.QuestionQuestionToken: {
        const tv = `_qq_${++tmp}`;
        return `(${r} if ((${tv} := ${l}) is None or ${tv} is UNDEFINED) else ${tv})`;
      }
      case ts.SyntaxKind.CommaToken: return `[${l}, ${r}][1]`;
      case ts.SyntaxKind.InKeyword: return `js_in(${l}, ${r})`;
      case ts.SyntaxKind.InstanceOfKeyword: {
        const builtin = ts.isIdentifier(node.right) && !scopeStack.some((sc) => sc.bindings.has(node.right.text)) ? node.right.text : "";
        if (builtin === "Object") errors.push(`${loc(curSf, node)}: unsupported instanceof Object`);
        return `isinstance(${l}, ${{ Array: "JSArray", Map: "JSMap", Set: "JSSet", RegExp: "JSRegExp" }[builtin] || r})`;
      }
      case ts.SyntaxKind.EqualsToken: {
        if (ts.isPropertyAccessExpression(node.left)) {
          return `js_set(${emitExpr(node.left.expression)}, ${pyStr(node.left.name.text)}, ${r})`;
        }
        if (ts.isElementAccessExpression(node.left)) {
          return `js_set(${emitExpr(node.left.expression)}, ${emitExpr(node.left.argumentExpression)}, ${r})`;
        }
        if (!ts.isIdentifier(node.left) || !/^[\p{L}_][\p{L}\p{N}_]*$/u.test(l)) {
          errors.push(`${loc(curSf, node)}: unsupported assignment to ${node.left.getText().slice(0, 40)} inside an expression`);
          return "UNDEFINED";
        }
        markWrite(node.left.text);
        return `(${l} := ${r})`;
      }
      default:
        errors.push(`${loc(curSf, node)}: unsupported binary op ${ts.SyntaxKind[k]}`);
        return "UNDEFINED";
    }
  }

  function emitCall(node) {
    const args = node.arguments.map((a) => ts.isSpreadElement(a) ? "*" + emitExpr(a.expression) : emitExpr(a));
    if (node.expression.kind === ts.SyntaxKind.SuperKeyword) {
      return `super().__init__(${args.join(", ")})`;
    }
    if (ts.isIdentifier(node.expression) && node.expression.text === "String") {
      return args.length ? `js_str(${args[0]})` : '""';
    }
    if (ts.isIdentifier(node.expression) && node.expression.text === "Number") {
      return args.length ? `js_num(${args[0]})` : "0";
    }
    if (ts.isIdentifier(node.expression) && node.expression.text === "Boolean") {
      return args.length ? `js_truthy(${args[0]})` : "False";
    }
    if (ts.isIdentifier(node.expression) && node.expression.text === "BigInt") {
      return args.length ? `int(${args[0]})` : "0";
    }
    if (ts.isIdentifier(node.expression) && node.expression.text === "Symbol" && !scopeStack.some((sc) => sc.bindings.has("Symbol"))) {
      return `JSSymbol(${args.join(", ")})`;
    }
    if (ts.isPropertyAccessExpression(node.expression)) {
      const objNode = node.expression.expression;
      const mn = node.expression.name.text;
      const obj = checkedReceivers.has(node) ? `js_builtin(${emitExpr(objNode)})` : emitExpr(objNode);

      if (ts.isIdentifier(objNode) && objNode.text === "console") {
        if (mn === "log") return `js_console_log(${args.join(", ")})`;
        if (mn === "error" || mn === "warn") return `js_console_error(${args.join(", ")})`;
      }
      if (ts.isIdentifier(objNode) && objNode.text === "process") {
        const adapted = tryAdapter([`process.${mn}`], args);
        if (adapted !== null) return adapted;
        traps[`process.${mn}`] = "unmapped Node.js global API";
        return `_trap(${pyStr(`process.${mn}`)})`;
      }
      if (adapterMap.size > 0 && ts.isIdentifier(objNode)) {
        const adapted = tryAdapter([`${objNode.text}.${mn}`], args);
        if (adapted !== null) return adapted;
      }
      if (ts.isIdentifier(objNode) && objNode.text === "Math") return `JSMath.${safeId(mn)}(${args.join(", ")})`;
      if (ts.isIdentifier(objNode) && objNode.text === "JSON") return `JSJSON.${safeId(mn)}(${args.join(", ")})`;
      if (ts.isIdentifier(objNode) && objNode.text === "Object") return `JSObject.${safeId(mn === "is" ? "is_" : mn)}(${args.join(", ")})`;
      if (ts.isIdentifier(objNode) && objNode.text === "Number") return `JSNumber.${safeId(mn)}(${args.join(", ")})`;
      if (ts.isIdentifier(objNode) && objNode.text === "Promise") return `JSPromise.${safeId(mn)}(${args.join(", ")})`;
      if (ts.isIdentifier(objNode) && objNode.text === "Date" && mn === "UTC") return `JSDate.UTC(${args.join(", ")})`;
      if (ts.isIdentifier(objNode) && objNode.text === "Buffer") {
        if (mn === "from") return `JSBuffer.from_(${args.join(", ")})`;
        return `JSBuffer.${mn}(${args.join(", ")})`;
      }
      if (ts.isIdentifier(objNode) && objNode.text === "String") {
        if (mn === "fromCharCode") return `js_str_from_char_code(${args.join(", ")})`;
        if (mn === "fromCodePoint") return `js_str_from_code_point(${args.join(", ")})`;
      }
      if (ts.isIdentifier(objNode) && objNode.text === "Array") {
        if (mn === "from") return `JSArrayStatic.from_(${args.join(", ")})`;
        if (mn === "isArray") return `JSArrayStatic.isArray(${args.join(", ")})`;
      }
      // String and number methods, unless the program declares a method of this name for this object
      const declared = symbolOf(node.expression.name)?.declarations?.[0];
      if (!declared || declared.getSourceFile().isDeclarationFile) {
      if (mn === "toFixed") return `js_to_fixed(${obj}, ${args.join(", ")})`;
      if (mn === "toUpperCase") return `js_str(${obj}).upper()`;
      if (mn === "toLowerCase") return `js_str(${obj}).lower()`;
      if (mn === "trim") return `js_str_trim(${obj})`;
      if (mn === "trimStart") return `js_str_trim(${obj}, end=False)`;
      if (mn === "trimEnd") return `js_str_trim(${obj}, start=False)`;
      if (mn === "startsWith") return `js_str_starts_with(${obj}, ${args.join(", ")})`;
      if (mn === "endsWith") return `js_str_ends_with(${obj}, ${args.join(", ")})`;
      if (mn === "split") return `js_str_split(${[obj, ...args].join(", ")})`;
      if (mn === "replace") return `js_str_replace(${obj}, ${args.join(", ")})`;
      if (mn === "replaceAll") return `js_str_replace_all(${obj}, ${args.join(", ")})`;
      if (mn === "substring") return `js_str_substring(${obj}, ${args.join(", ")})`;
      if (mn === "match") return `js_str_match(${obj}, ${args.join(", ")})`;
      if (mn === "charCodeAt") return `js_str_char_code_at(${obj}, ${args.join(", ")})`;
      if (mn === "charAt") return `js_str_char_at(${[obj, ...args].join(", ")})`;
      if (mn === "repeat") return `(js_str(${obj}) * int(${args[0]}))`;
      if (mn === "padStart") return `js_str_pad(${obj}, True, ${args.join(", ")})`;
      if (mn === "padEnd") return `js_str_pad(${obj}, False, ${args.join(", ")})`;
      if (mn === "slice") return `js_slice(${obj}${args.length ? ", " + args.join(", ") : ""})`;
      if (mn === "includes") return `js_includes(${obj}, ${args.join(", ")})`;
      if (mn === "indexOf") return `js_index_of(${obj}, ${args.join(", ")})`;
      if (mn === "lastIndexOf") return `js_str_last_index_of(${obj}, ${args.join(", ")})`;
      if (mn === "then" && args.length >= 1) return `js_promise_then(${obj}, ${args[0]})`;
      if (mn === "toPrecision") return `js_num_to_precision(${obj}, ${args.join(", ")})`;
      if (mn === "toExponential") return `js_num_to_exponential(${obj}, ${args.join(", ")})`;
      if (mn === "codePointAt") return `js_str_code_point_at(${obj}, ${args.join(", ")})`;
      if (mn === "normalize") return `js_str_normalize(${obj}, ${args.join(", ")})`;
      if (mn === "localeCompare") return `js_str_locale_compare(${obj}, ${args.join(", ")})`;
      if (mn === "at") return `js_at(${obj}, ${args.join(", ")})`;
      }
      if (mn === "toString" && args.length === 1 && isNumericType(objNode)) return `js_num_to_radix(${obj}, ${args[0]})`;
      if (mn === "toString" && args.length === 0) return `js_str(${obj})`;

      // General method call (supports optional chaining ?.)
      const meth = safeId(mn);
      if (!node.questionDotToken && !node.expression.questionDotToken && !ts.isPrivateIdentifier(node.expression.name) && meth !== mn) return `js_bound(${obj}, ${pyStr(mn)})(${args.join(", ")})`;
      if (DICT_METHODS.has(mn) && !node.questionDotToken && !fromLibrary(node.expression.name)) return `js_method(${obj}, ${pyStr(mn)})(${args.join(", ")})`;
      if (node.questionDotToken) {
        const tv = `_opt_${++tmp}`;
        return `(UNDEFINED if ((${tv} := ${obj}) is None or ${tv} is UNDEFINED) else ${tv}.${meth}(${args.join(", ")}))`;
      }
      return `${obj}.${meth}(${args.join(", ")})`;
    }
    if (ts.isIdentifier(node.expression) && node.expression.text === "require") {
      if (node.arguments.length >= 1 && (ts.isStringLiteral(node.arguments[0]) || ts.isNoSubstitutionTemplateLiteral(node.arguments[0]))) {
        const rawMod = node.arguments[0].text;
        const resolved = resolveRelativeModule(rawMod, curSf ? curSf.fileName : entry);
        if (resolved && sfByNorm.has(resolved.toLowerCase())) {
          const targetId = modIdByNorm.get(resolved.toLowerCase());
          return `_require(${pyStr(targetId)})`;
        }
        const adapted = tryAdapter([`require(${rawMod})`, `require('${rawMod}')`, `require("${rawMod}")`, rawMod], []);
        if (adapted !== null) return adapted;
        traps[`require(${rawMod})`] = "unmapped CommonJS module";
        return `_trap(${pyStr(`require(${rawMod})`)})`;
      }
      const mod = args[0] || "";
      const adapted = tryAdapter([`require(${mod})`, mod], args);
      if (adapted !== null) return adapted;
      traps[`require(${mod})`] = "unmapped CommonJS module";
      return `_trap(${pyStr(`require(${mod})`)})`;
    }
    if (adapterMap.size > 0 && ts.isIdentifier(node.expression)) {
      const adapted = tryAdapter([node.expression.text], args);
      if (adapted !== null) return adapted;
    }
    if (node.expression.kind === ts.SyntaxKind.ImportKeyword) {
      const a = node.arguments[0];
      const target = a && ts.isStringLiteralLike(a) ? resolveRelativeModule(a.text, curSf.fileName) : null;
      if (target && isEsmIsolated && modIdByNorm.has(target.toLowerCase())) return `JSPromise.resolve(_esm_import(${pyStr(modIdByNorm.get(target.toLowerCase()))}))`;
      const name = `import(${a && ts.isStringLiteralLike(a) ? a.text : "..."})`;
      traps[name] = "unmapped dynamic import";
      return `_trap(${pyStr(name)})`;
    }
    if (ts.isElementAccessExpression(node.expression) && !node.questionDotToken) return `${emitCallee(node.expression)}(${args.join(", ")})`;
    return `${emitExpr(node.expression)}(${args.join(", ")})`;
  }

  const chunks = [];
  if (isCjsMode) {
    chunks.push(
      "_CJS_CACHE = {}\n" +
      "_CJS_MODULES = {}\n\n" +
      "def _cjs_require(mod_id):\n" +
      "    if mod_id in _CJS_CACHE:\n" +
      "        return _CJS_CACHE[mod_id].exports\n" +
      "    mod = JSObj({'exports': JSObj()})\n" +
      "    _CJS_CACHE[mod_id] = mod\n" +
      "    _CJS_MODULES[mod_id](mod, mod.exports, _cjs_require)\n" +
      "    return mod.exports\n"
    );
    const prevInFuncTop = inFunc;
    inFunc = true;
    for (const norm of sortedNorms) {
      const sf = sfByNorm.get(norm);
      const modId = modIdByNorm.get(norm);
      const modFn = modFnByNorm.get(norm);
      curSf = sf;
      importedNames.clear();
      pushScope(true);
      declareVar("module", true);
      declareVar("exports", true);
      declareVar("_require", true);
      hoistFunctions(sf.statements);
      const modBody = emitStmtList(sf.statements, "    ");
      const mScope = popScope();
      const mDecls = formatScopeDecls(mScope, "    ");
      chunks.push(
        `# --- module: ${modId} ---\n` +
        `def ${modFn}(module, exports, _require):\n` +
        (modBody.includes("_js_exports") ? "    _js_exports = exports\n" : "") +
        (mDecls || "") +
        modBody +
        `_CJS_MODULES[${pyStr(modId)}] = ${modFn}\n`
      );
    }
    inFunc = prevInFuncTop;
    const entryModId = modIdByNorm.get(entryNorm) || modIdByNorm.get(sortedNorms[0]);
    chunks.push(`module_exports = _cjs_require(${pyStr(entryModId)})\n`);
  } else if (isEsmIsolated) {
    chunks.push(
      "_ESM_CACHE = {}\n" +
      "_ESM_MODULES = {}\n\n" +
      "def _esm_import(mod_id):\n" +
      "    if mod_id in _ESM_CACHE:\n" +
      "        return _ESM_CACHE[mod_id]\n" +
      "    ns = JSNamespace()\n" +
      "    _ESM_CACHE[mod_id] = ns\n" +
      "    _ESM_MODULES[mod_id](ns, _esm_import)\n" +
      "    return ns\n"
    );
    for (const norm of sortedNorms) {
      const sf = sfByNorm.get(norm);
      const modId = modIdByNorm.get(norm);
      const modFn = modFnByNorm.get(norm);
      curSf = sf;
      collectImports(sf);
      pushScope(true);
      declareVar("_exports", true);
      declareVar("_esm_import", true);
      hoistFunctions(sf.statements);
      const prevInFuncMod = inFunc;
      inFunc = false;
      const modBody = emitStmtList(sf.statements, "    ");
      inFunc = prevInFuncMod;
      const mScope = popScope();
      const mDecls = formatScopeDecls(mScope, "    ");
      chunks.push(
        `# --- module: ${modId} ---\n` +
        `def ${modFn}(_exports, _esm_import):\n` +
        (mDecls || "") +
        modBody +
        `_ESM_MODULES[${pyStr(modId)}] = ${modFn}\n`
      );
    }
    const entryModId = modIdByNorm.get(entryNorm) || modIdByNorm.get(sortedNorms[0]);
    chunks.push(`_esm_entry = _esm_import(${pyStr(entryModId)})\n`);
  } else {
    pushScope(true);
    for (const sf of ordered) {
      curSf = sf;
      collectImports(sf);
      hoistFunctions(sf.statements);
      chunks.push(`# --- module: ${path.basename(sf.fileName)} ---\n`);
      const orderedStmts = [];
      for (const stmt of sf.statements) {
        if (ts.isFunctionDeclaration(stmt) && stmt.body) orderedStmts.push(stmt);
      }
      for (const stmt of sf.statements) {
        if (!(ts.isFunctionDeclaration(stmt) && stmt.body)) orderedStmts.push(stmt);
      }
      for (const stmt of orderedStmts) {
        const prev = hoistedDefs;
        hoistedDefs = [];
        const code = emitStmt(stmt, "");
        const mine = hoistedDefs;
        hoistedDefs = prev;
        for (const fn of mine) chunks.push(fn(""));
        if (code) chunks.push(code);
      }
    }
    popScope();
  }

  let body = chunks.join("\n");
  // a name such as `console` is looked up before the call that knows it; only what is left in the output counts
  for (const [name, why] of Object.entries(traps)) if (why === "unmapped global name" && !body.includes(`_trap(${pyStr(name)})`)) delete traps[name];
  if (!isCjsMode && usesModule) {
    body = "module = JSObj({'exports': JSObj()})\n\n" + body;
  }
  if (usesAsync) {
    // Wrap top-level statements containing `await` inside `async def __main__():`
    if (topAwait) {
      body = "async def __umig_main__():\n" + body.split("\n").map((l) => l ? "    " + l.replace(/^( *)global /, "$1nonlocal ") : "").join("\n") + "\nasyncio.run(__umig_main__())\n";
    }
  }

  const extraImpLines = [...adapterImports].sort();
  const header = [
    "# Generated by umig ts-python (TypeScript ts.createProgram + TypeChecker)",
    "from __future__ import annotations",
    "import asyncio",
    "import math",
    ...extraImpLines,
    "from js_rt import (",
    "    UNDEFINED, _Break, _Continue, _trap, JSSymbol, _StaticProperty, js_process_env,",
    "    js_generator, js_delegate, js_parts, JSError, JSTypeError, JSRangeError, JSSyntaxError, JSReferenceError, JSURIError,",
    "    js_encode_uri_component, js_encode_uri, js_decode_uri_component, js_decode_uri,",
    "    js_str_trim, js_str_starts_with, js_str_char_at, js_str_last_index_of,",
    "    js_await, JSThisFunction, JSSloppyFunction, JSArguments, js_new, js_bound, js_delete, js_in, js_for_in, js_template,",
    "    JSObj, JSArray, JSArrayStatic, JSMap, JSSet, JSRegExp,",
    "    JSMath, JSObject, JSNumber, JSJSON, JSPromise,",
    "    js_i32, js_u32, js_num, js_str, js_console_log, js_console_error,",
    "    js_truthy, js_typeof, js_strict_eq, js_eq, js_add, js_div, js_mod,",
    "    js_bigint_div, js_bigint_mod, js_bigint_shl, js_bigint_shr,",
    "    js_to_fixed, js_parse_int, js_parse_float, js_get, js_set, js_update_prop,",
    "    js_str_split, js_str_replace, js_str_replace_all, js_str_slice, js_slice, js_includes, js_index_of, js_method, JSNamespace, js_at,",
    "    js_builtin, js_str_ends_with, js_str_pad, js_str_trim, js_str_starts_with, js_str_char_at, js_str_last_index_of,",
    "    js_str_substring, js_str_match, js_str_char_code_at, js_promise_then,",
    "    JSDate, JSURL, JSURLSearchParams, JSBuffer, JSTextEncoder, JSTextDecoder,",
    "    JSNodeCrypto, JSNodePath, JSNodePathPosix,",
    "    js_str_at, js_str_code_point_at, js_str_from_char_code, js_str_from_code_point,",
    "    js_str_normalize, js_str_locale_compare, js_num_to_radix, js_num_to_precision, js_num_to_exponential,",
    ")",
    "",
    "",
  ].join("\n");

  if (errors.length > 0) {
    const report = {
      status: "rejected",
      errors,
      traps,
      files: [],
      counts: { files: ordered.length, functions: fnCount, classes: clsCount },
    };
    fs.writeFileSync(path.join(outDir, "report.json"), JSON.stringify(report, null, 2));
    return { ok: true, rc: 1, status: "rejected", errors };
  }

  fs.writeFileSync(path.join(outDir, "migrated.py"), header + body, "utf8");

  let baselineEmitted = false;
  let baselineError = null;
  const entryExt = path.extname(entry).toLowerCase();
  if (cfg.emitBaselineDir && [".ts", ".tsx", ".mts", ".cts"].includes(entryExt)) {
    const emitDir = path.resolve(cfg.emitBaselineDir);
    fs.mkdirSync(emitDir, { recursive: true });
    const baselineOpts = {
      allowJs: true,
      target: ts.ScriptTarget.ES2022,
      module: ts.ModuleKind.CommonJS,
      moduleResolution: ts.ModuleResolutionKind.Node10,
      outDir: emitDir,
      rootDir: path.dirname(entry),
      esModuleInterop: true,
      skipLibCheck: true,
      noLib: true,
      types: [],
    };
    const baselineHost = createCachedCompilerHost(ts, baselineOpts, cfg.typescript);
    const baselineProg = ts.createProgram([entry], baselineOpts, baselineHost);
    const emitRes = baselineProg.emit();
    const emitErrs = (emitRes.diagnostics || [])
      .filter((d) => d.category === ts.DiagnosticCategory.Error)
      .map((d) => ts.flattenDiagnosticMessageText(d.messageText, "\n"));
    if (emitErrs.length > 0) {
      baselineError = emitErrs.join("\n");
    } else {
      baselineEmitted = true;
    }
  }

  const report = {
    status: "translated",
    errors: [],
    traps,
    files: ["migrated.py"],
    counts: { files: ordered.length, functions: fnCount, classes: clsCount },
    baseline_emitted: baselineEmitted,
    module_mode: isCjsMode ? "commonjs" : (isEsmIsolated ? "esm-isolated" : "flat"),
    adapters_applied: adaptersApplied,
  };
  if (baselineError !== null) {
    report.baseline_error = baselineError;
  }
  fs.writeFileSync(path.join(outDir, "report.json"), JSON.stringify(report, null, 2));
  return { ok: true, rc: 0, status: "translated", errors: [], baseline_emitted: baselineEmitted };
}

function runServer(tsPath) {
  const readline = require("readline");
  const ts = require(tsPath);
  const rl = readline.createInterface({ input: process.stdin, crlfDelay: Infinity });
  rl.on("line", (line) => {
    const trimmed = line.trim();
    if (!trimmed) return;
    let resp;
    try {
      const req = JSON.parse(trimmed);
      if (req && req.op === "ping") {
        resp = { ok: true, pid: process.pid };
      } else if (req && req.op === "shutdown") {
        process.stdout.write(JSON.stringify({ ok: true }) + "\n");
        rl.close();
        return;
      } else if (req && req.config) {
        const cfg = JSON.parse(fs.readFileSync(req.config, "utf8"));
        const activeTs = cfg.typescript && path.resolve(cfg.typescript) !== path.resolve(tsPath)
          ? require(cfg.typescript)
          : ts;
        resp = translateConfig(cfg, activeTs);
      } else if (req && req.outDir && Array.isArray(req.sources)) {
        const activeTs = req.typescript && path.resolve(req.typescript) !== path.resolve(tsPath)
          ? require(req.typescript)
          : ts;
        resp = translateConfig(req, activeTs);
      } else {
        resp = { ok: false, rc: 1, error: "invalid ts_compiler server request" };
      }
    } catch (err) {
      resp = { ok: false, rc: 1, error: String(err && err.stack ? err.stack : err) };
    }
    process.stdout.write(JSON.stringify(resp) + "\n");
  });
  rl.on("close", () => {
    process.exit(0);
  });
}

function run() {
  if (process.argv[2] === "--server") {
    const tsPath = process.argv[3];
    if (!tsPath) {
      process.stderr.write("ts_compiler.cjs --server requires <typescript.js>\n");
      process.exit(2);
    }
    runServer(tsPath);
    return;
  }
  const cfgPath = process.argv[2];
  const cfg = JSON.parse(fs.readFileSync(cfgPath, "utf8"));
  const ts = require(cfg.typescript);
  const res = translateConfig(cfg, ts);
  process.exit(res.rc);
}

run();

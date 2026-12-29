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
    scopeStack.push({ bindings: new Map(), predeclared: new Set(), isFuncScope, used, mutatedNonlocal, mutatedGlobal });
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

  function hoistFunctions(stmts) {
    predeclareVars(stmts);
    for (const st of stmts) {
      if (ts.isFunctionDeclaration(st) && st.body && st.name) {
        const cur = scopeStack[scopeStack.length - 1];
        if (!cur.bindings.has(st.name.text)) {
          declareVar(st.name.text, false);
        }
      }
    }
  }

  function emitParamList(params, defaults, allowExtra = true) {
    const out = [];
    let hasRest = false;
    for (const p of params) {
      if (ts.isIdentifier(p.name)) {
        const initExpr = p.initializer ? emitExpr(p.initializer) : null;
        const pn = declareVar(p.name.text, true);
        if (p.dotDotDotToken) {
          hasRest = true;
          out.push("*" + pn);
        } else if (initExpr !== null) {
          out.push(`${pn}=${initExpr}`);
        } else {
          out.push(`${pn}=UNDEFINED`);
        }
      } else if (ts.isObjectBindingPattern(p.name) || ts.isArrayBindingPattern(p.name)) {
        const tn = `_p_${++tmp}`;
        out.push(tn + (p.initializer ? `=${emitExpr(p.initializer)}` : "=UNDEFINED"));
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

  function isLoopStmt(n) {
    return ts.isForStatement(n) || ts.isForOfStatement(n) || ts.isForInStatement(n) || ts.isWhileStatement(n) || ts.isDoStatement(n);
  }

  function emitStmt(node, ind, label = "") {
    if (!node) return "";
    if (ts.isEmptyStatement(node)) return ind + "pass\n";
    if (ts.isTypeAliasDeclaration(node) || ts.isInterfaceDeclaration(node)) return "";
    if (ts.isImportDeclaration(node)) {
      if (!isEsmIsolated || !node.importClause || !ts.isStringLiteral(node.moduleSpecifier)) return "";
      const modSpec = node.moduleSpecifier.text;
      if (["crypto", "node:crypto", "path", "node:path", "buffer", "node:buffer"].includes(modSpec)) return "";
      const resolved = resolveRelativeModule(modSpec, curSf.fileName);
      if (!resolved || !sfByNorm.has(resolved.toLowerCase())) return "";
      const targetId = modIdByNorm.get(resolved.toLowerCase());
      const nsTmp = `_modns_${++tmp}`;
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
        lines.push(`${ind}_exports.update(${srcNs})\n`);
      } else if (node.exportClause && ts.isNamespaceExport(node.exportClause) && srcNs) {
        lines.push(`${ind}js_set(_exports, ${pyStr(node.exportClause.name.text)}, ${srcNs})\n`);
      } else if (node.exportClause && ts.isNamedExports(node.exportClause)) {
        for (const el of node.exportClause.elements) {
          const localName = (el.propertyName || el.name).text;
          const exportedName = el.name.text;
          if (srcNs) {
            lines.push(`${ind}js_set(_exports, ${pyStr(exportedName)}, js_get(${srcNs}, ${pyStr(localName)}))\n`);
          } else {
            lines.push(`${ind}js_set(_exports, ${pyStr(exportedName)}, ${resolveVar(localName)})\n`);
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
          if (isExported) lines.push(`${ind}js_set(_exports, ${pyStr(d.name.text)}, ${nm})\n`);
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
      pushScope(true);
      const prelude = [];
      const params = emitParamList(node.parameters, prelude);
      hoistFunctions(node.body.statements);
      const prevInFunc = inFunc;
      const prevInCtorNew = inCtorNew;
      inFunc = true;
      inCtorNew = false;
      const body = emitStmtList(node.body.statements, ind + "    ");
      inFunc = prevInFunc;
      inCtorNew = prevInCtorNew;
      const fScope = popScope();
      const decls = formatScopeDecls(fScope, ind + "    ");
      let res = `${ind}${isAsync ? "async " : ""}def ${nm}(${params.join(", ")}):\n`;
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
      if (node.expression) return `${ind}return ${emitExpr(node.expression)}\n`;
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

    function wrapLabelContinue(bodyStr, bodyInd) {
      if (!label) return bodyStr;
      const indented = bodyStr.split("\n").map((l) => (l ? "    " + l : "")).join("\n");
      return (
        `${bodyInd}try:\n` +
        indented +
        `${bodyInd}except _Continue as _c:\n` +
        `${bodyInd}    if _c.label != ${pyStr(label)}: raise\n` +
        `${bodyInd}    continue\n`
      );
    }

    if (ts.isWhileStatement(node)) {
      const inner = wrapLabelContinue(emitBlock(node.statement, ind + "    "), ind + "    ");
      return `${ind}while js_truthy(${emitExpr(node.expression)}):\n${inner}`;
    }

    if (ts.isDoStatement(node)) {
      const first = `_first_${++tmp}`;
      const cond = emitExpr(node.expression);
      const inner = wrapLabelContinue(emitBlock(node.statement, ind + "    "), ind + "    ");
      return (
        `${ind}${first} = True\n` +
        `${ind}while True:\n` +
        `${ind}    if not ${first}:\n` +
        `${ind}        if not js_truthy(${cond}): break\n` +
        `${ind}    ${first} = False\n` +
        inner
      );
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
      s += `${ind}while ${cond}:\n`;
      if (node.incrementor) {
        const brk = `_brk_${++tmp}`;
        s += `${ind}    ${brk} = False\n`;
        s += `${ind}    try:\n`;
        const bodyRaw = emitBlock(node.statement, ind + "        ").replaceAll(`${ind}        break\n`, `${ind}        ${brk} = True; break\n`);
        s += bodyRaw;
        if (label) {
          s += `${ind}    except _Continue as _c:\n`;
          s += `${ind}        if _c.label != ${pyStr(label)}: raise\n`;
        }
        s += `${ind}    finally:\n`;
        s += `${ind}        if not ${brk}:\n`;
        s += emitStmt(ts.factory.createExpressionStatement(node.incrementor), ind + "            ");
      } else {
        s += wrapLabelContinue(emitBlock(node.statement, ind + "    "), ind + "    ");
      }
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
        target = resolveVar(node.initializer.text);
      }
      const body = wrapLabelContinue(prelude + emitBlock(node.statement, ind + "    "), ind + "    ");
      popScope();
      return `${ind}for ${target} in ${iterExpr}:\n${body}`;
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
      const body = wrapLabelContinue(emitBlock(node.statement, ind + "    "), ind + "    ");
      popScope();
      return `${ind}for ${target} in JSObject.keys(${iterExpr}):\n${body}`;
    }

    if (ts.isSwitchStatement(node)) {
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
      return node.label ? `${ind}raise _Break(${pyStr(node.label.text)})\n` : `${ind}break\n`;
    }
    if (ts.isContinueStatement(node)) {
      return node.label ? `${ind}raise _Continue(${pyStr(node.label.text)})\n` : `${ind}continue\n`;
    }
    if (ts.isLabeledStatement(node)) {
      const lbl = node.label.text;
      let s = `${ind}try:\n`;
      s += emitStmt(node.statement, ind + "    ", lbl);
      s += `${ind}except _Break as _b:\n${ind}    if _b.label != ${pyStr(lbl)}: raise\n`;
      return s;
    }

    errors.push(`${loc(curSf, node)}: unsupported statement ${ts.SyntaxKind[node.kind]}`);
    return "";
  }

  function emitClass(node, ind) {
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
        ctorBodyLines.push(emitStmt(st, ind + "        "));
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
      const mn = ts.isPrivateIdentifier(m.name) ? "_priv_" + m.name.text.slice(1) : safeId(m.name.text);
      pushScope(true);
      const prelude = [];
      const params = emitParamList(m.parameters, prelude, !ts.isSetAccessorDeclaration(m));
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
        lines.push(`${ind}    ${isAsync ? "async " : ""}def ${mn}(${params.join(", ")}):\n`);
      } else {
        lines.push(`${ind}    ${isAsync ? "async " : ""}def ${mn}(self${params.length ? ", " + params.join(", ") : ""}):\n`);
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
      ts.SyntaxKind.QuestionQuestionEqualsToken,
    ].includes(kind);
  }

  function emitAssignStmt(left, right, ind) {
    const rv = emitExpr(right);
    if (ts.isElementAccessExpression(left)) {
      return `${ind}js_set(${emitExpr(left.expression)}, ${emitExpr(left.argumentExpression)}, ${rv})\n`;
    }
    if (ts.isPropertyAccessExpression(left)) {
      const prop = ts.isPrivateIdentifier(left.name) ? "_priv_" + left.name.text.slice(1) : safeId(left.name.text);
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
      left.elements.forEach((el, i) => {
        if (ts.isIdentifier(el)) {
          markWrite(el.text);
          lines.push(`${ind}${resolveVar(el.text)} = js_get(${src}, ${i})\n`);
        }
      });
    }
    return lines.join("");
  }

  function emitCompoundAssignStmt(left, kind, right, ind) {
    const lv = emitExpr(left);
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
      default: rhs = rv;
    }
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
    if (node.kind === ts.SyntaxKind.ThisKeyword) return "self";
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
      if (node.text === "isNaN") return "(lambda _x: math.isnan(js_num(_x)))";
      if (node.text === "isFinite") return "(lambda _x: math.isfinite(js_num(_x)))";
      if (node.text === "module" && !scopeStack.some((sc) => sc.bindings.has("module"))) {
        usesModule = true;
        return "module";
      }
      if (node.text === "Error") return "JSError";
      if (node.text === "TypeError") return "JSTypeError";
      if (node.text === "RangeError") return "JSRangeError";
      return resolveVar(node.text);
    }
    if (ts.isNumericLiteral(node)) {
      const txt = node.text.replace(/_/g, "");
      return txt;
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
          entries.push(`${pyStr(p.name.text)}: ${resolveVar(p.name.text)}`);
        } else if (ts.isPropertyAssignment(p)) {
          const k = ts.isComputedPropertyName(p.name) ? emitExpr(p.name.expression) : (ts.isIdentifier(p.name) ? pyStr(p.name.text) : pyStr(p.name.text));
          entries.push(`${k}: ${emitExpr(p.initializer)}`);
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
      const obj = emitExpr(node.expression);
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
      }
      return `${emitExpr(ctor)}(${args.join(", ")})`;
    }
    if (ts.isCallExpression(node)) return emitCall(node);
    if (ts.isAwaitExpression(node)) {
      usesAsync = true;
      return `(await ${emitExpr(node.expression)})`;
    }
    if (ts.isArrowFunction(node) || ts.isFunctionExpression(node)) {
      const isAsync = hasAsyncFlag(node);
      if (isAsync) usesAsync = true;
      pushScope(true);
      const prelude = [];
      const paramList = emitParamList(node.parameters, prelude);
      const paramNames = paramList.join(", ");
      let exprOut;
      if (ts.isBlock(node.body)) {
        const stmts = node.body.statements;
        if (stmts.length === 0 && prelude.length === 0 && !isAsync) {
          exprOut = `(lambda ${paramNames}: UNDEFINED)`;
        } else if (stmts.length === 1 && ts.isReturnStatement(stmts[0]) && prelude.length === 0 && !isAsync) {
          const prev = hoistedDefs;
          hoistedDefs = [];
          const retExpr = stmts[0].expression ? emitExpr(stmts[0].expression) : "UNDEFINED";
          const mine = hoistedDefs;
          hoistedDefs = prev;
          const curF = scopeStack[scopeStack.length - 1];
          const needsDecls = curF && (curF.mutatedGlobal.size > 0 || curF.mutatedNonlocal.size > 0);
          if (mine.length === 0 && !needsDecls) {
            exprOut = `(lambda ${paramNames}: ${retExpr})`;
          } else {
            const fnName = `_fn_${++tmp}`;
            const declsRel = formatScopeDecls(curF, "    ");
            hoistedDefs.push((targetInd) => {
              const dLines = declsRel ? declsRel.split("\n").map((l) => (l ? targetInd + l : "")).join("\n") : "";
              const nested = mine.map((fn) => fn(targetInd + "    ")).join("");
              return `${targetInd}def ${fnName}(${paramNames}):\n${dLines}${nested}${targetInd}    return ${retExpr}\n`;
            });
            exprOut = fnName;
          }
        } else {
          const fnName = `_fn_${++tmp}`;
          hoistFunctions(stmts);
          const prevInFunc = inFunc;
          const prevInCtorNew = inCtorNew;
          inFunc = true;
          inCtorNew = false;
          const bodyRel = emitStmtList(stmts, "    ");
          inFunc = prevInFunc;
          inCtorNew = prevInCtorNew;
          const curF = scopeStack[scopeStack.length - 1];
          const declsRel = formatScopeDecls(curF, "    ");
          hoistedDefs.push((targetInd) => {
            const dLines = declsRel ? declsRel.split("\n").map((l) => (l ? targetInd + l : "")).join("\n") : "";
            const preLines = prelude.map((l) => `${targetInd}    ${l}\n`).join("");
            const indentedBody = bodyRel.split("\n").map((l) => (l ? targetInd + l : "")).join("\n");
            return `${targetInd}${isAsync ? "async " : ""}def ${fnName}(${paramNames}):\n${dLines}${preLines}${indentedBody}`;
          });
          exprOut = fnName;
        }
      } else {
        const prev = hoistedDefs;
        hoistedDefs = [];
        const bodyExpr = emitExpr(node.body);
        const mine = hoistedDefs;
        hoistedDefs = prev;
        const curF = scopeStack[scopeStack.length - 1];
        const needsDecls = curF && (curF.mutatedGlobal.size > 0 || curF.mutatedNonlocal.size > 0);
        if (mine.length > 0 || needsDecls || prelude.length > 0) {
          const fnName = `_fn_${++tmp}`;
          const declsRel = formatScopeDecls(curF, "    ");
          hoistedDefs.push((targetInd) => {
            const dLines = declsRel ? declsRel.split("\n").map((l) => (l ? targetInd + l : "")).join("\n") : "";
            const preLines = prelude.map((l) => `${targetInd}    ${l}\n`).join("");
            const nested = mine.map((fn) => fn(targetInd + "    ")).join("");
            return `${targetInd}${isAsync ? "async " : ""}def ${fnName}(${paramNames}):\n${dLines}${preLines}${nested}${targetInd}    return ${bodyExpr}\n`;
          });
          exprOut = fnName;
        } else {
          exprOut = `(lambda ${paramNames}: ${bodyExpr})`;
        }
      }
      popScope();
      return exprOut;
    }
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
        if (ts.isIdentifier(node.operand)) markWrite(node.operand.text);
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
      return `js_typeof(${emitExpr(node.expression)})`;
    }
    if (ts.isVoidExpression(node)) return `([${emitExpr(node.expression)}], UNDEFINED)[1]`;
    if (ts.isBinaryExpression(node)) return emitBinary(node);
    errors.push(`${loc(curSf, node)}: unsupported expression ${ts.SyntaxKind[node.kind]}`);
    return "UNDEFINED";
  }

  function emitBinary(node) {
    const l = emitExpr(node.left), r = emitExpr(node.right);
    const k = node.operatorToken.kind;
    const big = isBigIntType(node.left) || isBigIntType(node.right);
    switch (k) {
      case ts.SyntaxKind.PlusToken:
        if (big && !isStringType(node.left) && !isStringType(node.right)) return `(${l} + ${r})`;
        if (isNumericType(node.left) && isNumericType(node.right)) return `(${l} + ${r})`;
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
      case ts.SyntaxKind.InKeyword: return `(${l} in ${r})`;
      case ts.SyntaxKind.InstanceOfKeyword: return `isinstance(${l}, ${r})`;
      case ts.SyntaxKind.EqualsToken: {
        if (ts.isPropertyAccessExpression(node.left)) {
          return `js_set(${emitExpr(node.left.expression)}, ${pyStr(node.left.name.text)}, ${r})`;
        }
        if (ts.isElementAccessExpression(node.left)) {
          return `js_set(${emitExpr(node.left.expression)}, ${emitExpr(node.left.argumentExpression)}, ${r})`;
        }
        if (ts.isIdentifier(node.left)) markWrite(node.left.text);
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
      const obj = emitExpr(objNode);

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
      // String methods
      if (mn === "toFixed") return `js_to_fixed(${obj}, ${args.join(", ")})`;
      if (mn === "toUpperCase") return `js_str(${obj}).upper()`;
      if (mn === "toLowerCase") return `js_str(${obj}).lower()`;
      if (mn === "trim") return `js_str(${obj}).strip()`;
      if (mn === "trimStart") return `js_str(${obj}).lstrip()`;
      if (mn === "trimEnd") return `js_str(${obj}).rstrip()`;
      if (mn === "startsWith") return `js_str(${obj}).startswith(${args.join(", ")})`;
      if (mn === "endsWith") return `js_str(${obj}).endswith(${args.join(", ")})`;
      if (mn === "split") return `js_str_split(${obj}, ${args.join(", ")})`;
      if (mn === "replace") return `js_str_replace(${obj}, ${args.join(", ")})`;
      if (mn === "replaceAll") return `js_str_replace_all(${obj}, ${args.join(", ")})`;
      if (mn === "substring") return `js_str_substring(${obj}, ${args.join(", ")})`;
      if (mn === "match") return `js_str_match(${obj}, ${args.join(", ")})`;
      if (mn === "charCodeAt") return `js_str_char_code_at(${obj}, ${args.join(", ")})`;
      if (mn === "charAt") return `(js_str(${obj})[int(${args[0]})] if 0 <= int(${args[0]}) < len(js_str(${obj})) else '')`;
      if (mn === "repeat") return `(js_str(${obj}) * int(${args[0]}))`;
      if (mn === "padStart") return `js_str(${obj}).rjust(int(${args[0]}), ${args[1] || "' '"})`;
      if (mn === "padEnd") return `js_str(${obj}).ljust(int(${args[0]}), ${args[1] || "' '"})`;
      if (mn === "slice") return `js_slice(${obj}${args.length ? ", " + args.join(", ") : ""})`;
      if (mn === "includes") return `js_includes(${obj}, ${args.join(", ")})`;
      if (mn === "indexOf") return `js_index_of(${obj}, ${args.join(", ")})`;
      if (mn === "then" && args.length >= 1) return `js_promise_then(${obj}, ${args[0]})`;
      if (mn === "toPrecision") return `js_num_to_precision(${obj}, ${args.join(", ")})`;
      if (mn === "toExponential") return `js_num_to_exponential(${obj}, ${args.join(", ")})`;
      if (mn === "codePointAt") return `js_str_code_point_at(${obj}, ${args.join(", ")})`;
      if (mn === "normalize") return `js_str_normalize(${obj}, ${args.join(", ")})`;
      if (mn === "localeCompare") return `js_str_locale_compare(${obj}, ${args.join(", ")})`;
      if (mn === "at") return `js_at(${obj}, ${args.join(", ")})`;
      if (mn === "toString" && args.length === 1 && isNumericType(objNode)) return `js_num_to_radix(${obj}, ${args[0]})`;
      if (mn === "toString" && args.length === 0) return `js_str(${obj})`;

      // General method call (supports optional chaining ?.)
      const meth = safeId(mn);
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
      "    ns = JSObj()\n" +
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
  if (!isCjsMode && usesModule) {
    body = "module = JSObj({'exports': JSObj()})\n\n" + body;
  }
  if (usesAsync) {
    // Wrap top-level statements containing `await` inside `async def __main__():`
    const hasTopAwait = /\(await /.test(body) && !/^\s*async def/m.test(body);
    if (hasTopAwait) {
      body = "async def __umig_main__():\n" + body.split("\n").map((l) => l ? "    " + l : "").join("\n") + "\nasyncio.run(__umig_main__())\n";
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
    "    JSError, JSTypeError, JSRangeError,",
    "    JSObj, JSArray, JSArrayStatic, JSMap, JSSet, JSRegExp,",
    "    JSMath, JSObject, JSNumber, JSJSON, JSPromise,",
    "    js_i32, js_u32, js_num, js_str, js_console_log, js_console_error,",
    "    js_truthy, js_typeof, js_strict_eq, js_eq, js_add, js_div, js_mod,",
    "    js_bigint_div, js_bigint_mod, js_bigint_shl, js_bigint_shr,",
    "    js_to_fixed, js_parse_int, js_parse_float, js_get, js_set, js_update_prop,",
    "    js_str_split, js_str_replace, js_str_replace_all, js_str_slice, js_slice, js_includes, js_index_of, js_at,",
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

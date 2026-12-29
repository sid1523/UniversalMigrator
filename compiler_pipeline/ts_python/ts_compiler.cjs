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

  const rootFiles = cfg.sources.map((p) => path.resolve(p));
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

  // Order user source files topologically by relative imports.
  const sfByNorm = new Map();
  for (const sf of program.getSourceFiles()) {
    const norm = path.normalize(sf.fileName).toLowerCase();
    if (userSet.has(norm) && !sf.isDeclarationFile) sfByNorm.set(norm, sf);
  }
  const ordered = [];
  const visited = new Set();
  function visitFile(sf) {
    const norm = path.normalize(sf.fileName).toLowerCase();
    if (visited.has(norm)) return;
    visited.add(norm);
    for (const stmt of sf.statements) {
      if ((ts.isImportDeclaration(stmt) || ts.isExportDeclaration(stmt)) && stmt.moduleSpecifier && ts.isStringLiteral(stmt.moduleSpecifier)) {
        const res = ts.resolveModuleName(stmt.moduleSpecifier.text, sf.fileName, compilerOptions, ts.sys);
        if (res.resolvedModule) {
          const tn = path.normalize(res.resolvedModule.resolvedFileName).toLowerCase();
          if (sfByNorm.has(tn)) visitFile(sfByNorm.get(tn));
        }
      }
    }
    ordered.push(sf);
  }
  const entrySf = sfByNorm.get(path.normalize(entry).toLowerCase());
  if (entrySf) visitFile(entrySf);
  for (const sf of sfByNorm.values()) visitFile(sf);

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
    scopeStack.push({ bindings: new Map(), early: new Map(), isFuncScope, used });
  }

  function popScope() {
    scopeStack.pop();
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

  function hoistFunctions(stmts) {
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

  function emitParamList(params, defaults) {
    const out = [];
    for (const p of params) {
      if (ts.isIdentifier(p.name)) {
        const initExpr = p.initializer ? emitExpr(p.initializer) : null;
        const pn = declareVar(p.name.text, true);
        if (p.dotDotDotToken) {
          out.push("*" + pn);
          defaults.push(`${pn} = JSArray(${pn})`);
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
        const key = el.propertyName ? (ts.isIdentifier(el.propertyName) ? el.propertyName.text : emitExpr(el.propertyName)) : el.name.text;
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

  const farJumps = new Set();
  const jumpLabels = new Map();
  const loopSteps = new Map();

  function emitStmt(node, ind, label = "") {
    if (!node) return "";
    if (ts.isEmptyStatement(node)) return ind + "pass\n";
    if (ts.isTypeAliasDeclaration(node) || ts.isInterfaceDeclaration(node)) return "";
    if (ts.isImportDeclaration(node) || ts.isExportDeclaration(node)) return "";
    if (ts.isBlock(node)) return emitBlock(node, ind);

    if (ts.isVariableStatement(node)) {
      const lines = [];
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
        } else {
          const tv = `_tmp_${++tmp}`;
          lines.push(`${ind}${tv} = ${d.initializer ? emitExpr(d.initializer) : "UNDEFINED"}\n`);
          for (const bl of emitBindingPatternLines(d.name, tv, isBlockScoped)) {
            lines.push(`${ind}${bl}\n`);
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
      const outer = outerWrites(node);
      const captures = iterationCaptures(node);
      pushScope(true);
      const prelude = [];
      const params = withCaptures(emitParamList(node.parameters, prelude), captures);
      hoistFunctions(node.body.statements);
      const prevInFunc = inFunc;
      inFunc = true;
      const body = emitStmtList(node.body.statements, ind + "    ");
      inFunc = prevInFunc;
      popScope();
      let res = `${ind}${isAsync ? "async " : ""}def ${nm}(${params.join(", ")}):\n`;
      res += [...outer, ...prelude].map((l) => `${ind}    ${l}\n`).join("");
      res += body;
      return res;
    }

    if (ts.isClassDeclaration(node)) {
      clsCount++;
      return emitClass(node, ind);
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
      return `${ind}_default_export = ${emitExpr(node.expression)}\n`;
    }

    if (ts.isReturnStatement(node)) {
      return node.expression ? `${ind}return ${emitExpr(node.expression)}\n` : `${ind}return UNDEFINED\n`;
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
      const loop = emitLoop(node, `for ${target} in JSObject.keys(${iterExpr}):\n`, "", ind);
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
  /** `global` and `nonlocal` lines for the outer variables that `fn` assigns. */
  function outerWrites(fn) {
    const globals = new Set(), nonlocals = new Set();
    eachWrite(fn, (id) => {
      const d = symbolOf(id)?.valueDeclaration;
      if (!d || inside(d, fn)) return;
      (ts.isSourceFile(functionAround(d)) ? globals : nonlocals).add(resolveVar(id.text));
    });
    const line = (word, names) => (names.size ? [`${word} ${[...names].sort().join(", ")}`] : []);
    return [...line("global", globals), ...line("nonlocal", nonlocals)];
  }
  const ARRAY_CALLBACKS = new Set(["forEach", "map", "filter", "reduce", "reduceRight", "some", "every", "find", "findIndex", "findLast", "findLastIndex", "flatMap", "sort", "toSorted", "replace", "replaceAll"]);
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

  function emitFunctionExpr(node) {
    const isAsync = hasAsyncFlag(node);
    if (isAsync) usesAsync = true;
    const outer = outerWrites(node);
    const captures = iterationCaptures(node);
    pushScope(true);
    const prelude = [];
    const paramNames = withCaptures(emitParamList(node.parameters, prelude), captures).join(", ");
    const block = ts.isBlock(node.body);
    const stmts = block ? node.body.statements : [];
    const plain = prelude.length === 0 && outer.length === 0 && !isAsync;
    const single = !block ? node.body : stmts.length === 1 && ts.isReturnStatement(stmts[0]) ? stmts[0].expression : undefined;
    let exprOut;
    if (plain && block && stmts.length === 0) {
      exprOut = `(lambda ${paramNames}: UNDEFINED)`;
    } else if (single || (plain && stmts.length === 1 && ts.isReturnStatement(stmts[0]))) {
      const prev = hoistedDefs;
      hoistedDefs = [];
      const retExpr = single ? emitExpr(single) : "UNDEFINED";
      const mine = hoistedDefs;
      hoistedDefs = prev;
      if (plain && mine.length === 0) {
        exprOut = `(lambda ${paramNames}: ${retExpr})`;
      } else {
        const fnName = `_fn_${++tmp}`;
        hoistedDefs.push((targetInd) => {
          const head = [...outer, ...prelude].map((l) => `${targetInd}    ${l}\n`).join("");
          const nested = mine.map((fn) => fn(targetInd + "    ")).join("");
          return `${targetInd}${isAsync ? "async " : ""}def ${fnName}(${paramNames}):\n${head}${nested}${targetInd}    return ${retExpr}\n`;
        });
        exprOut = fnName;
      }
    } else {
      const fnName = `_fn_${++tmp}`;
      hoistFunctions(stmts);
      const prevInFunc = inFunc;
      inFunc = true;
      const bodyRel = emitStmtList(stmts, "    ");
      inFunc = prevInFunc;
      hoistedDefs.push((targetInd) => {
        const preLines = [...outer, ...prelude].map((l) => `${targetInd}    ${l}\n`).join("");
        const indentedBody = bodyRel.split("\n").map((l) => (l ? targetInd + l : "")).join("\n");
        return `${targetInd}${isAsync ? "async " : ""}def ${fnName}(${paramNames}):\n${preLines}${indentedBody}`;
      });
      exprOut = fnName;
    }
    popScope();
    return exprOut;
  }
  // a JavaScript object is a Python dict here, and these names already mean something on a dict
  const DICT_METHODS = new Set(["clear", "copy", "fromkeys", "get", "items", "keys", "pop", "popitem", "setdefault", "update", "values"]);
  function fromLibrary(id) {
    const d = symbolOf(id)?.declarations?.[0];
    return Boolean(d) && d.getSourceFile().isDeclarationFile;
  }
  function usesThis(node) {
    if (node.kind === ts.SyntaxKind.ThisKeyword) return true;
    return Boolean(ts.forEachChild(node, (c) => (ts.isClassLike(c) || ts.isFunctionExpression(c) || ts.isFunctionDeclaration(c) ? undefined : usesThis(c) || undefined)));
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

    // Emit __init__
    const paramPropInits = [];
    const ctorPrelude = ctorNode ? outerWrites(ctorNode) : [];
    let ctorParams = [];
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
    lines.push(`${ind}    def __init__(self${ctorParams.length ? ", " + ctorParams.join(", ") : ""}):\n`);
    if (ctorNode && ctorNode.body) {
      hoistFunctions(ctorNode.body.statements);
      let wroteFields = false;
      const bodyStmts = ctorNode.body.statements;
      const hasSuperCall = bodyStmts.some((st) =>
        ts.isExpressionStatement(st) && ts.isCallExpression(st.expression) && st.expression.expression.kind === ts.SyntaxKind.SuperKeyword
      );
      if (ctorPrelude.length) lines.push(...ctorPrelude.map((l) => `${ind}        ${l}\n`));
      if (!hasSuperCall) {
        for (const fi of [...fieldInits, ...paramPropInits]) lines.push(`${ind}        ${fi}\n`);
        wroteFields = true;
      }
      for (const st of bodyStmts) {
        lines.push(emitStmt(st, ind + "        "));
        if (!wroteFields && ts.isExpressionStatement(st) && ts.isCallExpression(st.expression) && st.expression.expression.kind === ts.SyntaxKind.SuperKeyword) {
          for (const fi of [...fieldInits, ...paramPropInits]) lines.push(`${ind}        ${fi}\n`);
          wroteFields = true;
        }
      }
      if (!bodyStmts.length && !fieldInits.length && !paramPropInits.length) lines.push(`${ind}        pass\n`);
    } else {
      for (const fi of [...fieldInits, ...paramPropInits]) lines.push(`${ind}        ${fi}\n`);
      if (!fieldInits.length && !paramPropInits.length) lines.push(`${ind}        pass\n`);
    }
    popScope();

    // Emit methods / getters / setters
    const prevInFunc = inFunc;
    inFunc = true;
    for (const m of members) {
      if (!m.body) continue;
      const isStatic = hasModifier(m, ts.SyntaxKind.StaticKeyword);
      const isAsync = hasAsyncFlag(m);
      if (isAsync) usesAsync = true;
      const mn = ts.isPrivateIdentifier(m.name) ? "_priv_" + m.name.text.slice(1) : safeId(m.name.text);
      const prelude = outerWrites(m);
      pushScope(true);
      const params = emitParamList(m.parameters, prelude);
      hoistFunctions(m.body.statements);
      if (ts.isGetAccessorDeclaration(m)) {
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
      if (prelude.length) lines.push(...prelude.map((l) => `${ind}        ${l}\n`));
      lines.push(emitStmtList(m.body.statements, ind + "        "));
      popScope();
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
      return `${ind}${emitExpr(left.expression)}.${prop} = ${rv}\n`;
    }
    if (ts.isIdentifier(left)) {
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
        if (ts.isOmittedExpression(el)) return;
        if (ts.isIdentifier(el)) lines.push(`${ind}${resolveVar(el.text)} = js_get(${src}, ${i})\n`);
        else if (ts.isPropertyAccessExpression(el) && !ts.isPrivateIdentifier(el.name)) lines.push(`${ind}js_set(${emitExpr(el.expression)}, ${pyStr(el.name.text)}, js_get(${src}, ${i}))\n`);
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

  function emitCompoundAssignStmt(left, kind, right, ind) {
    const once = onceOnly(left, ind);
    const lv = once ? once.read : emitExpr(left);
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
    if (once) return `${once.lines}${ind}js_set(${once.obj}, ${once.key}, ${rhs})\n`;
    if (ts.isElementAccessExpression(left)) {
      return `${ind}js_set(${emitExpr(left.expression)}, ${emitExpr(left.argumentExpression)}, ${rhs})\n`;
    }
    if (ts.isPropertyAccessExpression(left)) {
      const prop = ts.isPrivateIdentifier(left.name) ? "_priv_" + left.name.text.slice(1) : left.name.text;
      return `${ind}js_set(${emitExpr(left.expression)}, ${pyStr(prop)}, ${rhs})\n`;
    }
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
          entries.push(`${pyStr(p.name.text)}: ${resolveVar(p.name.text)}`);
        } else if (ts.isPropertyAssignment(p)) {
          const k = ts.isComputedPropertyName(p.name) ? emitExpr(p.name.expression) : (ts.isIdentifier(p.name) ? pyStr(p.name.text) : pyStr(p.name.text));
          entries.push(`${k}: ${emitExpr(p.initializer)}`);
        } else if (ts.isMethodDeclaration(p) && (ts.isIdentifier(p.name) || ts.isStringLiteral(p.name)) && !p.asteriskToken && !usesThis(p.body)) {
          entries.push(`${pyStr(p.name.text)}: ${emitFunctionExpr(p)}`);
        } else {
          errors.push(`${loc(curSf, p)}: unsupported object literal member ${ts.SyntaxKind[p.kind]}`);
        }
      }
      return `JSObj({${entries.join(", ")}})`;
    }
    if (ts.isPropertyAccessExpression(node)) {
      const prop = ts.isPrivateIdentifier(node.name) ? "_priv_" + node.name.text.slice(1) : node.name.text;
      if (ts.isIdentifier(node.expression) && node.expression.text === "process") {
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
        const a = emitExpr(node.operand);
        return `[_o := ${a}, ${a} := js_num(_o) + (${delta})][0]`;
      }
    }
    if (ts.isTypeOfExpression(node)) return `js_typeof(${emitExpr(node.expression)})`;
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
  function emitBinary(node) {
    const l = emitExpr(node.left), r = emitExpr(node.right);
    const k = node.operatorToken.kind;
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
      case ts.SyntaxKind.InKeyword: return `(${l} in ${r})`;
      case ts.SyntaxKind.InstanceOfKeyword: return `isinstance(${l}, ${r})`;
      case ts.SyntaxKind.EqualsToken: {
        if (ts.isPropertyAccessExpression(node.left)) {
          return `js_set(${emitExpr(node.left.expression)}, ${pyStr(node.left.name.text)}, ${r})`;
        }
        if (ts.isElementAccessExpression(node.left)) {
          return `js_set(${emitExpr(node.left.expression)}, ${emitExpr(node.left.argumentExpression)}, ${r})`;
        }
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
    if (ts.isPropertyAccessExpression(node.expression)) {
      const objNode = node.expression.expression;
      const mn = node.expression.name.text;
      const obj = emitExpr(objNode);

      if (ts.isIdentifier(objNode) && objNode.text === "console") {
        if (mn === "log") return `js_console_log(${args.join(", ")})`;
        if (mn === "error" || mn === "warn") return `js_console_error(${args.join(", ")})`;
      }
      if (ts.isIdentifier(objNode) && objNode.text === "process") {
        traps[`process.${mn}`] = "unmapped Node.js global API";
        return `_trap(${pyStr(`process.${mn}`)})`;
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
      if (DICT_METHODS.has(mn) && !node.questionDotToken && !fromLibrary(node.expression.name)) return `js_method(${obj}, ${pyStr(mn)})(${args.join(", ")})`;
      if (node.questionDotToken) {
        const tv = `_opt_${++tmp}`;
        return `(UNDEFINED if ((${tv} := ${obj}) is None or ${tv} is UNDEFINED) else ${tv}.${meth}(${args.join(", ")}))`;
      }
      return `${obj}.${meth}(${args.join(", ")})`;
    }
    if (ts.isIdentifier(node.expression) && node.expression.text === "require") {
      const mod = args[0] || "";
      traps[`require(${mod})`] = "unmapped CommonJS module";
      return `_trap(${pyStr(`require(${mod})`)})`;
    }
    return `${emitExpr(node.expression)}(${args.join(", ")})`;
  }

  const chunks = [];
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

  let body = chunks.join("\n");
  if (usesModule) {
    body = "module = JSObj({'exports': JSObj()})\n\n" + body;
  }
  if (usesAsync) {
    // Wrap top-level statements containing `await` inside `async def __main__():`
    const hasTopAwait = /\(await /.test(body) && !/^async def/m.test(body);
    if (hasTopAwait) {
      body = "async def __umig_main__():\n" + body.split("\n").map((l) => l ? "    " + l.replace(/^( *)global /, "$1nonlocal ") : "").join("\n") + "\nasyncio.run(__umig_main__())\n";
    }
  }

  const header = [
    "# Generated by umig ts-python (TypeScript ts.createProgram + TypeChecker)",
    "from __future__ import annotations",
    "import asyncio",
    "import math",
    "from js_rt import (",
    "    UNDEFINED, _Break, _Continue, _trap,",
    "    JSError, JSTypeError, JSRangeError,",
    "    JSObj, JSArray, JSArrayStatic, JSMap, JSSet, JSRegExp,",
    "    JSMath, JSObject, JSNumber, JSJSON, JSPromise,",
    "    js_i32, js_u32, js_num, js_str, js_console_log, js_console_error,",
    "    js_truthy, js_typeof, js_strict_eq, js_eq, js_add, js_div, js_mod,",
    "    js_bigint_div, js_bigint_mod, js_bigint_shl, js_bigint_shr,",
    "    js_to_fixed, js_parse_int, js_parse_float, js_get, js_set, js_update_prop,",
    "    js_str_split, js_str_replace, js_str_replace_all, js_str_slice, js_slice, js_includes, js_index_of, js_method, js_at,",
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

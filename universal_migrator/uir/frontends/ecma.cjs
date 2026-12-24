// Parse source on stdin only. Never load a tsconfig, plugin or project module.
"use strict";
const ts = require(process.argv[2]);
const {name, source} = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
const file = ts.createSourceFile(name, source, ts.ScriptTarget.Latest, true);
const K = ts.SyntaxKind;
function reject(node, message) {
    const {line, character} = file.getLineAndCharacterOfPosition(node.getStart(file));
    throw new Error(name + ":" + (line+1) + ":" + (character+1) + ": " +
                    (message || "unsupported " + K[node.kind]));
}
function ident(node) {
    if (!node || !ts.isIdentifier(node)) reject(node || file, "expected a simple binding");
    return node.text;
}
const classes = new Set(file.statements.filter(ts.isClassDeclaration).map(c => c.name?.text));
const members = new Set(file.statements.filter(ts.isClassDeclaration).flatMap(c => c.members.map(m => m.name?.getText())));
function type(node) {
    if (!node) return "any";
    if (ts.isArrayTypeNode(node)) return [type(node.elementType)];
    if (ts.isTypeReferenceNode(node) && node.typeName.getText() === "Array" && node.typeArguments?.length === 1)
        return [type(node.typeArguments[0])];
    if (ts.isTypeReferenceNode(node) && node.typeName.getText() === "Map" && node.typeArguments?.length === 2)
        return node.typeArguments.map(type);
    if (ts.isTypeReferenceNode(node) && classes.has(node.typeName.getText()) && !node.typeArguments)
        return "struct:" + node.typeName.getText();
    switch (node.kind) {
        case K.NumberKeyword: return "i64";
        case K.StringKeyword: return "str";
        case K.BooleanKeyword: return "bool";
        case K.VoidKeyword: return "void";
        default: reject(node, "expected number, boolean, string, array, Map, a class of this file or void");
    }
}
const tag = (kind, ...args) => ({kind, args});
const lit = (val, ty = "i64") => tag("Lit", ty, val);
const intr = (name, args, ty = "any") => tag("Intrinsic", name, args, ty);
const operators = new Set(["+", "-", "*", "/", "%", "===", "!==", "<", "<=", ">", ">=", "&&", "||"]);
const math = new Map([["abs", 1], ["max", 2], ["min", 2]]);
const methods = new Map([["toUpperCase","str_upper"],["toLowerCase","str_lower"],["trim","str_strip"],
                         ["startsWith","str_starts"],["endsWith","str_ends"],["split","str_split"]]);
const property = n => ts.isPropertyAccessExpression(n) && !n.questionDotToken && ts.isIdentifier(n.name);
// (a, b) => a - b
function ascending(n) {
    if (!ts.isArrowFunction(n) || n.parameters.length !== 2 || !ts.isBinaryExpression(n.body)) return false;
    const [a, b] = n.parameters.map(p => p.name.getText());
    return a !== b && n.body.operatorToken.kind === K.MinusToken && n.body.left.getText() === a && n.body.right.getText() === b;
}
function expr(n) {
    if (n.questionDotToken) reject(n, "optional chaining");
    if (ts.isParenthesizedExpression(n)) return expr(n.expression);
    // "a" as string changes nothing when the program runs. Only plain types, so that nothing is claimed that is not so.
    if (ts.isAsExpression(n) && [K.StringKeyword, K.NumberKeyword, K.BooleanKeyword].includes(n.type.kind)) return expr(n.expression);
    if (n.kind === K.ThisKeyword) return tag("Var", "this");
    if (ts.isIdentifier(n)) return tag("Var", ident(n));
    if (ts.isNumericLiteral(n)) {
        const v = Number(n.text);
        if (!Number.isSafeInteger(v)) reject(n, "number must be a safe integer");
        return lit(v);
    }
    if (ts.isStringLiteralLike(n)) return lit(n.text, "str");
    if (n.kind === K.TrueKeyword || n.kind === K.FalseKeyword) return lit(n.kind === K.TrueKeyword, "bool");
    if (ts.isTemplateExpression(n)) {
        let value = lit(n.head.text, "str");
        for (const part of n.templateSpans) {
            value = intr("str_concat", [value, tag("Cast", expr(part.expression), "str")], "str");
            if (part.literal.text) value = intr("str_concat", [value, lit(part.literal.text, "str")], "str");
        }
        return value;
    }
    if (ts.isPrefixUnaryExpression(n) && [K.PlusToken, K.MinusToken, K.ExclamationToken].includes(n.operator))
        return tag("Unary", ts.tokenToString(n.operator), expr(n.operand));
    if (ts.isBinaryExpression(n)) {
        const op = n.operatorToken.getText();
        if (op === "??" && ts.isCallExpression(n.left) && property(n.left.expression) && n.left.expression.name.text === "get" &&
            n.left.arguments.length === 1 && !members.has("get"))
            return tag("MethodCall", expr(n.left.expression.expression), "get_or", [expr(n.left.arguments[0]), expr(n.right)]);
        if (!operators.has(op)) reject(n, "unsupported operator " + op);
        const mapped = {"===":"==", "!==":"!=", "&&":"and", "||":"or"};
        return tag("Binary", mapped[op] || op, expr(n.left), expr(n.right));
    }
    if (ts.isConditionalExpression(n)) return tag("Ternary", expr(n.condition), expr(n.whenTrue), expr(n.whenFalse));
    if (ts.isArrayLiteralExpression(n)) return tag("ListLit", "any", n.elements.map(expr));
    if (ts.isElementAccessExpression(n)) return tag("Index", expr(n.expression), expr(n.argumentExpression));
    if (ts.isPropertyAccessExpression(n) && n.name.text === "length" && !members.has("length"))
        return intr("auto_len", [expr(n.expression)], "i64");
    if (property(n)) return tag("FieldAccess", expr(n.expression), n.name.text);
    if (ts.isNewExpression(n) && ts.isIdentifier(n.expression)) {
        const name = n.expression.text, args = n.arguments || [];
        if (classes.has(name)) return tag("NewStruct", name, args.map(expr));
        if (name === "Map" && !args.length) return tag("DictLit", ...(n.typeArguments?.length === 2 ? n.typeArguments.map(type) : ["any", "any"]), []);
    }
    if (ts.isCallExpression(n)) {
        const fn = n.expression;
        if (property(fn) && fn.name.text === "sort" && !members.has("sort") && n.arguments.length === 1 && ascending(n.arguments[0]))
            return tag("MethodCall", expr(fn.expression), "sort_numbers", []);
        const args = n.arguments.map(expr);
        if (ts.isIdentifier(fn) && fn.text === "String" && args.length === 1) return tag("Cast", args[0], "str");
        if (ts.isIdentifier(fn)) return tag("Call", fn.text, args);
        if (ts.isPropertyAccessExpression(fn) && !fn.questionDotToken) {
            const key = fn.name.text;
            if (fn.expression.getText() === "Math" && math.get(key) === args.length) return intr(key, args);
            if (methods.has(key) && !members.has(key) && (key !== "split" || n.arguments[0]?.text) && args.length === (["trim","toUpperCase","toLowerCase"].includes(key) ? 0 : 1))
                return intr(methods.get(key), [expr(fn.expression), ...args]);
            if (property(fn)) return tag("MethodCall", expr(fn.expression), key, args);
        }
    }
    reject(n);
}

function body(n) { return ts.isBlock(n) ? n.statements.flatMap(stmt) : stmt(n); }
function stmt(n) {
    if (ts.isEmptyStatement(n)) return [];
    if (ts.isReturnStatement(n)) return [tag("Return", n.expression ? expr(n.expression) : null)];
    if (ts.isIfStatement(n)) return [tag("If", expr(n.expression), body(n.thenStatement), n.elseStatement ? body(n.elseStatement) : [])];
    if (ts.isWhileStatement(n)) return [tag("While", expr(n.expression), body(n.statement))];
    if (ts.isBreakStatement(n) && !n.label) return [tag("Break")];
    if (ts.isContinueStatement(n) && !n.label) return [tag("Continue")];
    if (ts.isForOfStatement(n) && !n.awaitModifier && ts.isVariableDeclarationList(n.initializer)) {
        if (!(n.initializer.flags & (ts.NodeFlags.Let | ts.NodeFlags.Const)) ||
            n.initializer.declarations.length !== 1 || n.initializer.declarations[0].initializer)
            reject(n, "expected a single block-scoped let or const loop binding");
        return [tag("ForEach", ident(n.initializer.declarations[0].name), "any", expr(n.expression), body(n.statement))];
    }
    if (ts.isForStatement(n)) {
        if (n.initializer && !(ts.isVariableDeclarationList(n.initializer) && n.initializer.flags & ts.NodeFlags.Let))
            reject(n.initializer, "expected a mutable let loop binding");
        return [tag("For", n.initializer ? declare(n.initializer) : [], n.condition ? expr(n.condition) : lit(true, "bool"),
                    n.incrementor ? action(n.incrementor) : [], body(n.statement))];
    }
    if (ts.isVariableStatement(n)) return declare(n.declarationList);
    if (ts.isExpressionStatement(n)) return action(n.expression);
    reject(n);
}
function declare(list) {
    if (!(list.flags & (ts.NodeFlags.Let | ts.NodeFlags.Const))) reject(list, "use block-scoped let or const");
    return list.declarations.map(d => {
        if (!d.initializer) reject(d, "uninitialized declaration");
        return tag("Decl", ident(d.name), type(d.type || ts.getJSDocType(d)), expr(d.initializer), !!(list.flags & ts.NodeFlags.Const));
    });
}
function action(e) {
    if (ts.isCallExpression(e) && !e.questionDotToken) {
        const fn = e.expression.getText();
        if (fn === "console.log" || fn === "console.error")
            return [tag("Print", e.arguments.map(expr), true, fn === "console.error")];
        return [tag("ExprStmt", expr(e))];
    }
    if ((ts.isPrefixUnaryExpression(e) || ts.isPostfixUnaryExpression(e)) && [K.PlusPlusToken, K.MinusMinusToken].includes(e.operator))
        return [tag("AugAssign", expr(e.operand), e.operator === K.PlusPlusToken ? "+" : "-", lit(1))];
    if (ts.isBinaryExpression(e)) {
        const op = e.operatorToken.getText();
        if (op === ",") return [...action(e.left), ...action(e.right)];
        if (op === "=") return [tag("Assign", expr(e.left), expr(e.right))];
        if (["+=", "-=", "*=", "%="].includes(op)) return [tag("AugAssign", expr(e.left), op[0], expr(e.right))];
    }
    reject(e);
}
const visibility = [K.PublicKeyword, K.PrivateKeyword, K.ProtectedKeyword, K.ReadonlyKeyword];
function parameters(n) {
    return n.parameters.map(p => {
        if (p.dotDotDotToken || p.questionToken || p.initializer || p.modifiers?.length) reject(p, "expected required parameters");
        return tag("UIRParam", ident(p.name), type(p.type || ts.getJSDocType(p)));
    });
}
function classOf(n, exported) {
    if (n.heritageClauses || n.typeParameters) reject(n, "a class that extends another or is generic");
    const fields = new Map(), starts = [], methods = [];
    let made = null;
    for (const m of n.members) {
        if (ts.isSemicolonClassElement(m)) continue;
        if (m.modifiers?.some(x => !visibility.includes(x.kind))) reject(m, "unsupported class member");
        if (ts.isPropertyDeclaration(m)) {
            fields.set(ident(m.name), type(m.type || ts.getJSDocType(m)));
            if (m.initializer) starts.push(tag("Assign", tag("FieldAccess", tag("Var", "this"), m.name.text), expr(m.initializer)));
        } else if (ts.isConstructorDeclaration(m) && m.body) {
            if (made) reject(m);
            made = m;
        } else if (ts.isMethodDeclaration(m) && m.body && !m.asteriskToken && !m.typeParameters && !m.questionToken)
            methods.push(tag("Method", ident(m.name), parameters(m), type(m.type || ts.getJSDocReturnType(m)), body(m.body), false));
        else reject(m, "unsupported class member");
    }
    // Assigning in the constructor is how plain JavaScript declares a field.
    for (const s of made?.body.statements || []) {
        const e = ts.isExpressionStatement(s) && s.expression;
        if (e && ts.isBinaryExpression(e) && e.operatorToken.kind === K.EqualsToken && property(e.left) &&
            e.left.expression.kind === K.ThisKeyword && !fields.has(e.left.name.text)) fields.set(e.left.name.text, "any");
    }
    if (made || starts.length)
        methods.unshift(tag("Method", ident(n.name), made ? parameters(made) : [], "void", [...starts, ...(made ? body(made.body) : [])], true));
    return tag("Class", ident(n.name), [...fields], methods, exported);
}
function parse() {
    if (file.parseDiagnostics.length) {
        const d = file.parseDiagnostics[0];
        reject({getStart: () => d.start}, ts.flattenDiagnosticMessageText(d.messageText, "\n"));
    }
    const shared = new Set();
    const names = m => { if (ts.isIdentifier(m)) shared.add(m.text); ts.forEachChild(m, names); };
    const arrow = m => ts.isVariableStatement(m) && m.declarationList.declarations.some(d => d.initializer && ts.isArrowFunction(d.initializer));
    const defines = m => ts.isFunctionDeclaration(m) || ts.isClassDeclaration(m) || arrow(m);
    file.statements.filter(defines).forEach(names);
    const runs = file.statements.some(m => !(defines(m) || ts.isVariableStatement(m) || ts.isImportDeclaration(m) ||
                                            ts.isInterfaceDeclaration(m) || ts.isTypeAliasDeclaration(m)));
    const result = {imports: [], functions: [], constants: [], structs: [], main: []};
    for (const n of file.statements) {
        if (ts.isInterfaceDeclaration(n) || ts.isTypeAliasDeclaration(n)) continue;
        if (ts.isImportDeclaration(n)) {
            if (n.importClause?.isTypeOnly) continue;
            const bindings = n.importClause?.namedBindings;
            if (!bindings || !ts.isNamedImports(bindings) || n.importClause.name) reject(n, "expected named local imports");
            result.imports.push([n.moduleSpecifier.text, bindings.elements.filter(i => !i.isTypeOnly).map(i =>
                [ident(i.propertyName || i.name), ident(i.name)])]);
            continue;
        }
        const exported = !!n.modifiers?.some(m => m.kind === K.ExportKeyword);
        if (n.modifiers?.some(m => m.kind !== K.ExportKeyword)) reject(n, "unsupported modifier");
        if (ts.isClassDeclaration(n)) { result.structs.push(classOf(n, exported)); continue; }
        let fn = n, key = n.name;
        if (ts.isVariableStatement(n) && n.declarationList.declarations.length === 1) {
            const d = n.declarationList.declarations[0];
            if (d.initializer && ts.isArrowFunction(d.initializer)) {
                fn = d.initializer;
                key = d.name;
            }
        }
        if (ts.isFunctionDeclaration(fn) || ts.isArrowFunction(fn)) {
            if (!fn.body || fn.asteriskToken || fn.typeParameters || fn.modifiers?.some(m => m.kind === K.AsyncKeyword))
                reject(fn, "expected a synchronous function with a body");
            const params = parameters(fn);
            const statements = ts.isBlock(fn.body) ? body(fn.body) : [tag("Return", expr(fn.body))];
            result.functions.push(tag("UIRFunc", ident(key), params, type(fn.type || ts.getJSDocReturnType(n)), statements, exported));
        } else if (ts.isVariableStatement(n) && (n.declarationList.flags & ts.NodeFlags.Const) &&
                   (exported || !runs || n.declarationList.declarations.some(d => shared.has(d.name.getText())))) {
            // It moves ahead of the statements before it, so its value must not depend on them or do anything.
            const acts = m => ts.isCallExpression(m) || ts.isNewExpression(m) && classes.has(m.expression.getText()) || !!ts.forEachChild(m, acts);
            if (result.main.length && acts(n)) reject(n, "a constant that functions use and that is set after other statements ran");
            for (const d of stmt(n)) result.constants.push(tag("UIRConst", ...d.args.slice(0,3), exported));
        } else {
            if (exported) reject(n);
            result.main.push(...stmt(n));
        }
    }
    return result;
}
try {
    process.stdout.write(JSON.stringify(parse()));
} catch (error) {
    console.error(error.message);
    process.exitCode = 2;
}

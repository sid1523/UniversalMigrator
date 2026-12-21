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
function type(node) {
    if (!node) return "any";
    if (ts.isArrayTypeNode(node)) return [type(node.elementType)];
    if (ts.isTypeReferenceNode(node) && node.typeName.getText() === "Array" && node.typeArguments?.length === 1)
        return [type(node.typeArguments[0])];
    switch (node.kind) {
        case K.NumberKeyword: return "i64";
        case K.StringKeyword: return "str";
        case K.BooleanKeyword: return "bool";
        case K.VoidKeyword: return "void";
        default: reject(node, "expected number, boolean, string, array or void");
    }
}
const tag = (kind, ...args) => ({kind, args});
const lit = (val, ty = "i64") => tag("Lit", ty, val);
const intr = (name, args, ty = "any") => tag("Intrinsic", name, args, ty);
const operators = new Set(["+", "-", "*", "/", "%", "===", "!==", "<", "<=", ">", ">=", "&&", "||"]);
const math = new Map([["abs", 1], ["max", 2], ["min", 2]]);
const methods = new Map([["toUpperCase","str_upper"],["toLowerCase","str_lower"],["trim","str_strip"],
                         ["startsWith","str_starts"],["endsWith","str_ends"],["split","str_split"],
                         ["includes","str_contains"],["indexOf","str_find"]]);
function expr(n) {
    if (n.questionDotToken) reject(n, "optional chaining");
    if (ts.isParenthesizedExpression(n)) return expr(n.expression);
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
        if (!operators.has(op)) reject(n, "unsupported operator " + op);
        const mapped = {"===":"==", "!==":"!=", "&&":"and", "||":"or"};
        return tag("Binary", mapped[op] || op, expr(n.left), expr(n.right));
    }
    if (ts.isConditionalExpression(n)) return tag("Ternary", expr(n.condition), expr(n.whenTrue), expr(n.whenFalse));
    if (ts.isArrayLiteralExpression(n)) return tag("ListLit", "any", n.elements.map(expr));
    if (ts.isElementAccessExpression(n)) return tag("Index", expr(n.expression), expr(n.argumentExpression));
    if (ts.isPropertyAccessExpression(n) && n.name.text === "length")
        return intr("auto_len", [expr(n.expression)], "i64");
    if (ts.isCallExpression(n)) {
        const args = n.arguments.map(expr);
        const fn = n.expression;
        if (ts.isIdentifier(fn)) return tag("Call", fn.text, args);
        if (ts.isPropertyAccessExpression(fn) && !fn.questionDotToken) {
            const key = fn.name.text;
            if (fn.expression.getText() === "Math" && math.get(key) === args.length) return intr(key, args);
            if (methods.has(key) && args.length === (["trim","toUpperCase","toLowerCase"].includes(key) ? 0 : 1))
                return intr(methods.get(key), [expr(fn.expression), ...args]);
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
    if (ts.isForStatement(n) && n.initializer && ts.isVariableDeclarationList(n.initializer) &&
        n.initializer.declarations.length === 1 && n.condition && ts.isBinaryExpression(n.condition) && n.incrementor) {
        if (!(n.initializer.flags & ts.NodeFlags.Let)) reject(n, "expected a mutable let loop binding");
        const decl = n.initializer.declarations[0], name = ident(decl.name);
        const op = n.condition.operatorToken.getText();
        const inc = n.incrementor;
        if (decl.initializer && n.condition.left.getText() === name && ["<","<="].includes(op) &&
            (ts.isPostfixUnaryExpression(inc) || ts.isPrefixUnaryExpression(inc)) &&
            inc.operator === K.PlusPlusToken && inc.operand.getText() === name &&
            (ts.isIdentifier(n.condition.right) || ts.isNumericLiteral(n.condition.right) ||
             ts.isPropertyAccessExpression(n.condition.right))) {
            return [tag("ForRange", name, "i64", expr(decl.initializer), expr(n.condition.right), null, body(n.statement), op === "<=")];
        }
    }
    if (ts.isVariableStatement(n)) {
        if (!(n.declarationList.flags & (ts.NodeFlags.Let | ts.NodeFlags.Const))) reject(n, "use block-scoped let or const");
        return n.declarationList.declarations.map(d => {
            if (!d.initializer) reject(d, "uninitialized declaration");
            return tag("Decl", ident(d.name), type(d.type), expr(d.initializer), !!(n.declarationList.flags & ts.NodeFlags.Const));
        });
    }
    if (ts.isExpressionStatement(n)) {
        const e = n.expression;
        if (ts.isCallExpression(e) && !e.questionDotToken) {
            const fn = e.expression.getText();
            if (fn === "console.log" || fn === "console.error")
                return [tag("Print", e.arguments.map(expr), true, fn === "console.error")];
            if (ts.isPropertyAccessExpression(e.expression) && e.expression.name.text === "push" && e.arguments.length === 1)
                return [tag("ExprStmt", intr("list_push", [expr(e.expression.expression), expr(e.arguments[0])], "void"))];
            return [tag("ExprStmt", expr(e))];
        }
        if ((ts.isPrefixUnaryExpression(e) || ts.isPostfixUnaryExpression(e)) && [K.PlusPlusToken,K.MinusMinusToken].includes(e.operator))
            return [tag("AugAssign", expr(e.operand), e.operator === K.PlusPlusToken ? "+" : "-", lit(1))];
        if (ts.isBinaryExpression(e)) {
            const op = e.operatorToken.getText();
            if (op === "=") return [tag("Assign", expr(e.left), expr(e.right))];
            if (["+=", "-=", "*=", "%="].includes(op)) return [tag("AugAssign", expr(e.left), op[0], expr(e.right))];
        }
    }
    reject(n);
}
function parse() {
    if (file.parseDiagnostics.length) {
        const d = file.parseDiagnostics[0];
        reject({getStart: () => d.start}, ts.flattenDiagnosticMessageText(d.messageText, "\n"));
    }
    const result = {imports: [], functions: [], constants: [], main: []};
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
            const params = fn.parameters.map(p => {
                if (p.dotDotDotToken || p.questionToken || p.initializer) reject(p, "expected required parameters");
                return tag("UIRParam", ident(p.name), type(p.type));
            });
            const statements = ts.isBlock(fn.body) ? body(fn.body) : [tag("Return", expr(fn.body))];
            result.functions.push(tag("UIRFunc", ident(key), params, type(fn.type), statements, exported));
        } else if (ts.isVariableStatement(n) && (n.declarationList.flags & ts.NodeFlags.Const)) {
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

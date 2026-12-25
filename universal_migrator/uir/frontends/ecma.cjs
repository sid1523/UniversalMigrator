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
const interfaces = new Set(file.statements.filter(ts.isInterfaceDeclaration).filter(i => i.members.some(ts.isMethodSignature)).map(i => i.name.text));
// interface P { x: number } and type P = { x: number }: a record.
const records = new Map();
for (const s of file.statements) {
    const parts = ts.isInterfaceDeclaration(s) && !s.heritageClauses ? s.members : ts.isTypeAliasDeclaration(s) && ts.isTypeLiteralNode(s.type) ? s.type.members : null;
    if (parts?.length && !s.typeParameters && parts.every(m => ts.isPropertySignature(m) && m.type && !m.questionToken && ts.isIdentifier(m.name))) {
        records.set(s.name.text, parts);
        parts.forEach(m => members.add(m.name.text));
    }
}
const errors = new Set(["Error", "RangeError", "TypeError", "SyntaxError", "ReferenceError", "EvalError", "URIError"]);
const defined = new Set();
(function names(n) { if (ts.isIdentifier(n.name || n)) { if (n.name) defined.add(n.name.text); } ts.forEachChild(n, names); })(file);
const caughtNames = [];
function type(node) {
    if (!node) return "any";
    if (ts.isArrayTypeNode(node)) return [type(node.elementType)];
    if (ts.isTypeReferenceNode(node) && node.typeName.getText() === "Array" && node.typeArguments?.length === 1)
        return [type(node.typeArguments[0])];
    if (ts.isTypeReferenceNode(node) && node.typeName.getText() === "Map" && node.typeArguments?.length === 2)
        return node.typeArguments.map(type);
    if (ts.isTypeReferenceNode(node) && interfaces.has(node.typeName.getText()) && !node.typeArguments)
        return "struct:" + node.typeName.getText();
    if (ts.isTypeReferenceNode(node) && records.has(node.typeName.getText()) && !node.typeArguments)
        return "struct:" + node.typeName.getText();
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
// The part of an arrow function that gives its result.
const result = f => !ts.isArrowFunction(f) || f.modifiers || f.typeParameters ? null : !ts.isBlock(f.body) ? f.body :
    f.body.statements.length === 1 && ts.isReturnStatement(f.body.statements[0]) ? f.body.statements[0].expression : null;
const lifted = [];
const globals = new Set();
// xs.map(x => ...) becomes a function of its own, which gets what the arrow function uses from around it.
function lift(given, f, build) {
    const inner = f ? f.parameters.map(p => ident(p.name)) : [], free = new Set();
    const collect = (n, own) => {
        if (n.kind === K.ThisKeyword) reject(n, "this in a function given to a method of a list");
        if (ts.isTypeNode(n)) return;
        if (ts.isPropertyAccessExpression(n)) return collect(n.expression, own);
        if (ts.isPropertyAssignment(n)) return collect(n.initializer, own);
        if (ts.isArrowFunction(n)) { own = new Set([...own, ...n.parameters.map(p => p.name.getText())]); return collect(n.body, own); }
        if (ts.isIdentifier(n) && !own.has(n.text) && !globals.has(n.text) && !["Math", "String", "Number", "undefined", "Array", "Map"].includes(n.text)) free.add(n.text);
        ts.forEachChild(n, c => collect(c, own));
    };
    if (f) {
        if (f.parameters.some(p => p.initializer || p.dotDotDotToken)) reject(f, "a parameter that is not a plain name");
        if (!result(f)) reject(f, "a function with more than a result given to a method of a list");
        collect(result(f), new Set(inner));
    }
    const name = "um_part_" + lifted.length, names = given.map((_, i) => "um_given_" + i);
    lifted.push(null);
    const at = lifted.length - 1;
    lifted[at] = tag("UIRFunc", name, [...names, ...free].map(p => tag("UIRParam", p, "any")), "any", build(names.map(p => tag("Var", p)), inner), false);
    return tag("Call", name, [...given, ...[...free].map(p => tag("Var", p))]);
}
const v = name => tag("Var", name);
const push = (list, item) => tag("ExprStmt", tag("MethodCall", v(list), "push", [item]));
function overList(n) {
    const fn = n.expression, key = fn.name.text, f = n.arguments[0];
    if (members.has(key) || !f || !ts.isArrowFunction(f)) return null;
    const from = expr(fn.expression);
    const each = (counter, body) => counter ?
        [tag("Decl", counter, "i64", lit(-1), false), tag("ForEach", "um_item", "any", v("um_given_0"), [tag("AugAssign", v(counter), "+", lit(1)), ...body])] :
        [tag("ForEach", "um_item", "any", v("um_given_0"), body)];
    const named = (name, value) => name ? [tag("Decl", name, "any", value, false)] : [];
    if (["map", "filter", "some", "every"].includes(key) && n.arguments.length === 1 && f.parameters.length <= 2)
        return lift([from], f, (given, [x, i]) => {
            const got = (key === "map" ? expr : cond)(result(f)), item = named(x, v("um_item"));
            if (key === "map") return [tag("Decl", "um_out", ["any"], tag("ListLit", "any", []), false), ...each(i, [...item, push("um_out", got)]), tag("Return", v("um_out"))];
            if (key === "filter") return [tag("Decl", "um_out", ["any"], tag("ListLit", "any", []), false),
                ...each(i, [...item, tag("If", got, [push("um_out", v("um_item"))], [])]), tag("Return", v("um_out"))];
            return [...each(i, [...item, tag("If", key === "some" ? got : tag("Unary", "!", got), [tag("Return", lit(key === "some", "bool"))], [])]), tag("Return", lit(key !== "some", "bool"))];
        });
    if (key === "reduce" && n.arguments.length === 2 && f.parameters.length >= 1 && f.parameters.length <= 3)
        return lift([from, expr(n.arguments[1])], f, (given, [sum, x, i]) =>
            [tag("Decl", sum, "any", v("um_given_1"), false), ...each(i, [...named(x, v("um_item")), tag("Assign", v(sum), expr(result(f)))]), tag("Return", v(sum))]);
    return null;
}
// What JavaScript takes for true: not "", 0 or false.
function cond(n) {
    if (ts.isParenthesizedExpression(n)) return cond(n.expression);
    if (ts.isPrefixUnaryExpression(n) && n.operator === K.ExclamationToken) return tag("Unary", "!", cond(n.operand));
    if (ts.isBinaryExpression(n) && [K.AmpersandAmpersandToken, K.BarBarToken].includes(n.operatorToken.kind))
        return tag("Binary", n.operatorToken.kind === K.BarBarToken ? "or" : "and", cond(n.left), cond(n.right));
    if (ts.isIdentifier(n) || ts.isPropertyAccessExpression(n) || ts.isElementAccessExpression(n) || ts.isCallExpression(n)) return intr("truthy", [expr(n)], "bool");
    return expr(n);
}
const plain = s => s.replace(/\\([.*+?^${}()|[\]\\/-])/g, "$1");
// /[.,!]/g and /abc/g look for plain text.
function searched(n) {
    if (!ts.isRegularExpressionLiteral(n)) return null;
    const [, text, flags] = /^\/(.*)\/([a-z]*)$/s.exec(n.text) || [];
    if (flags !== "g") reject(n, "a regular expression that is more than plain text");
    if (/^\[(?!\^)(\\[^A-Za-z0-9]|[^\\\]\-])+\]$/.test(text)) return [...plain(text.slice(1, -1))];
    if (/^(\\[^A-Za-z0-9]|[^\\^$.*+?()[\]{}|])+$/.test(text)) return [plain(text)];
    reject(n, "a regular expression that is more than plain text");
}
function expr(n) {
    if (ts.isNonNullExpression(n)) {
        const e = n.expression;
        if (ts.isCallExpression(e) && property(e.expression) && e.expression.name.text === "get" && e.arguments.length === 1 && !members.has("get"))
            return tag("MethodCall", expr(e.expression.expression), "get_there", [expr(e.arguments[0])]);
        if (ts.isCallExpression(e) && property(e.expression) && e.expression.name.text === "pop" && !e.arguments.length && !members.has("pop"))
            return tag("MethodCall", expr(e.expression.expression), "pop there", []);
        return expr(e);
    }
    if (ts.isArrayLiteralExpression(n) && n.elements.length === 1 && ts.isSpreadElement(n.elements[0])) {   // [...xs], [...m.keys()]
        const of = n.elements[0].expression;
        if (ts.isCallExpression(of) && property(of.expression) && ["keys", "values"].includes(of.expression.name.text) && !of.arguments.length)
            return tag("MethodCall", expr(of.expression.expression), of.expression.name.text + "_of", []);
        return tag("MethodCall", expr(of), "copy_of", []);
    }
    if (ts.isObjectLiteralExpression(n)) {   // the record with exactly these parts
        const given = new Map();
        for (const p of n.properties) {
            if (ts.isShorthandPropertyAssignment(p)) given.set(p.name.text, p.name);
            else if (ts.isPropertyAssignment(p) && ts.isIdentifier(p.name)) given.set(p.name.text, p.initializer);
            else reject(p, "a part of an object that is not a plain name with a value");
        }
        const fits = [...records].filter(([, parts]) => parts.length === given.size && parts.every(m => given.has(m.name.text)));
        if (fits.length !== 1) reject(n, "an object whose interface is not clear");
        const names = fits[0][1].map(m => m.name.text), quiet = e => ts.isIdentifier(e) || ts.isLiteralExpression(e) || property(e) && quiet(e.expression) || e.kind === K.ThisKeyword;
        if (names.join() !== [...given.keys()].join() && ![...given.values()].every(quiet)) reject(n, "the parts of an object in another order than in its interface");
        return tag("NewStruct", fits[0][0], names.map(k => expr(given.get(k))));
    }
    if (n.questionDotToken) reject(n, "optional chaining");
    if (ts.isParenthesizedExpression(n)) return expr(n.expression);
    // "a" as string changes nothing when the program runs. Only plain types, so that nothing is claimed that is not so.
    if (ts.isAsExpression(n) && [K.StringKeyword, K.NumberKeyword, K.BooleanKeyword].includes(n.type.kind)) return expr(n.expression);
    // (e as Error).message reads what every error has.
    if (ts.isAsExpression(n) && ts.isIdentifier(n.expression) && n.expression.text === caughtNames.at(-1) && n.type.getText() === "Error") return expr(n.expression);
    if (n.kind === K.ThisKeyword) return tag("Var", "this");
    if (n.kind === K.SuperKeyword) return tag("Var", "super");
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
        if (op === "||" && ts.isCallExpression(n.left) && property(n.left.expression) && n.left.expression.name.text === "get" && !members.has("get") &&
            n.left.arguments.length === 1 && (ts.isNumericLiteral(n.right) && Number(n.right.text) === 0 || ts.isStringLiteralLike(n.right) && !n.right.text))
            return tag("MethodCall", expr(n.left.expression.expression), "get_or", [expr(n.left.arguments[0]), expr(n.right)]);
        if (!operators.has(op)) reject(n, "unsupported operator " + op);
        const mapped = {"===":"==", "!==":"!=", "&&":"and", "||":"or"};
        return tag("Binary", mapped[op] || op, expr(n.left), expr(n.right));
    }
    if (ts.isConditionalExpression(n)) return tag("Ternary", cond(n.condition), expr(n.whenTrue), expr(n.whenFalse));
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
        if (property(fn) && !fn.questionDotToken) {
            const made = overList(n);
            if (made) return made;
            const key = fn.name.text, on = fn.expression;
            if (on.getText() === "Math" && !defined.has("Math") && ["max", "min"].includes(key) && n.arguments.length === 1 && ts.isSpreadElement(n.arguments[0]))
                return lift([expr(n.arguments[0].expression)], null, () => [
                    tag("If", tag("Binary", "==", intr("auto_len", [v("um_given_0")], "i64"), lit(0)), [tag("Print", [lit("the largest or smallest of nothing, which is not a whole number", "str")], true, true),
                        tag("ExprStmt", intr("cli_exit", [lit(70)], "void"))], []),
                    tag("Decl", "um_best", "any", tag("Index", v("um_given_0"), lit(0)), false),
                    tag("ForEach", "um_item", "any", v("um_given_0"), [tag("If", tag("Binary", key === "max" ? ">" : "<", v("um_item"), v("um_best")), [tag("Assign", v("um_best"), v("um_item"))], [])]),
                    tag("Return", v("um_best"))]);
            if (on.getText() === "Math" && !defined.has("Math") && ["trunc", "floor"].includes(key) && n.arguments.length === 1) {
                let of = n.arguments[0];
                while (ts.isParenthesizedExpression(of)) of = of.expression;
                if (ts.isBinaryExpression(of) && of.operatorToken.kind === K.SlashToken) return tag("Call", "_um_js_" + key, [expr(of.left), expr(of.right)]);
            }
            if (key === "replace" && n.arguments.length === 2 && !members.has("replace") && ts.isStringLiteralLike(n.arguments[1])) {
                const parts = searched(n.arguments[0]), by = n.arguments[1].text;
                if (parts && !by.includes("$") && (parts.length === 1 || !parts.some(p => by.includes(p))))
                    return parts.reduce((text, p) => tag("MethodCall", text, "replaceAll", [lit(p, "str"), lit(by, "str")]), expr(on));
            }
            if (key === "sort" && !n.arguments.length && !members.has("sort") && ts.isArrayLiteralExpression(on)) return tag("MethodCall", expr(on), "sort_text", []);
            if (key === "fill" && n.arguments.length === 1 && ts.isNewExpression(on) && on.expression.getText() === "Array" && on.arguments?.length === 1 && !defined.has("Array")) {
                const value = expr(n.arguments[0]);
                if (value.kind !== "Lit") reject(n, "a list filled with something else than a plain value");
                return lift([expr(on.arguments[0])], null, () => [
                    tag("If", tag("Binary", "<", v("um_given_0"), lit(0)), [tag("Print", [lit("a list of less than no elements", "str")], true, true), tag("ExprStmt", intr("cli_exit", [lit(70)], "void"))], []),
                    tag("Return", intr("list_fill", [v("um_given_0"), value], [value.args[0]]))]);
            }
        }
        if (fn.kind === K.SuperKeyword) return tag("Call", "super", n.arguments.map(expr));
        const args = n.arguments.map(expr);
        if (ts.isIdentifier(fn) && fn.text === "String" && args.length === 1) return tag("Cast", args[0], "str");
        if (ts.isIdentifier(fn) && fn.text === "Number" && args.length === 1) return tag("Call", "_um_js_number", args);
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
    if (ts.isIfStatement(n)) return [tag("If", cond(n.expression), body(n.thenStatement), n.elseStatement ? body(n.elseStatement) : [])];
    if (ts.isWhileStatement(n)) return [tag("While", cond(n.expression), body(n.statement))];
    if (ts.isThrowStatement(n)) return raise(n);
    if (ts.isTryStatement(n)) return [attempt(n)];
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
        return [tag("For", n.initializer ? declare(n.initializer) : [], n.condition ? cond(n.condition) : lit(true, "bool"),
                    n.incrementor ? action(n.incrementor) : [], body(n.statement))];
    }
    if (ts.isVariableStatement(n)) return declare(n.declarationList);
    if (ts.isExpressionStatement(n)) return action(n.expression);
    reject(n);
}
const isError = name => classes.has(name) || errors.has(name) && !defined.has(name);
function raise(n) {
    const e = n.expression;
    if (ts.isIdentifier(e) && e.text === caughtNames.at(-1)) return [tag("Throw", "rethrow", lit("", "str"))];
    if (!ts.isNewExpression(e) || !ts.isIdentifier(e.expression) || !isError(e.expression.text) || (e.arguments || []).length > 1)
        reject(n, "something else thrown than a new error with a text");
    return [tag("Throw", e.expression.text, e.arguments?.length ? expr(e.arguments[0]) : lit("", "str"))];
}
function attempt(n) {
    const tried = body(n.tryBlock), clauses = [];
    if (n.catchClause) {
        const name = n.catchClause.variableDeclaration ? ident(n.catchClause.variableDeclaration.name) : null;
        caughtNames.push(name);
        const list = n.catchClause.block.statements;
        // if (e instanceof X) ... else if (e instanceof Y) ... else throw e;
        let at = list.length === 1 ? list[0] : null;
        const test = s => s && ts.isIfStatement(s) && ts.isBinaryExpression(s.expression) && s.expression.operatorToken.kind === K.InstanceOfKeyword &&
            ts.isIdentifier(s.expression.left) && s.expression.left.text === name && ts.isIdentifier(s.expression.right) && isError(s.expression.right.text);
        if (test(at)) {
            while (test(at)) {
                clauses.push([[at.expression.right.text], name, body(at.thenStatement)]);
                at = at.elseStatement;
            }
            while (at && ts.isBlock(at) && at.statements.length === 1) at = at.statements[0];
            if (!at || !ts.isThrowStatement(at) || !ts.isIdentifier(at.expression) || at.expression.text !== name)
                clauses.push([["Error"], name, at ? body(at) : []]);
        } else clauses.push([["Error"], name, body(n.catchClause.block)]);
        caughtNames.pop();
    }
    return tag("Try", tried, clauses, n.finallyBlock ? body(n.finallyBlock) : []);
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
// constructor(private text: string) {} declares a field and fills it.
const declares = p => ts.isConstructorDeclaration(p.parent) && p.modifiers?.length && p.modifiers.every(x => visibility.includes(x.kind));
function parameters(n) {
    return n.parameters.map(p => {
        if (p.dotDotDotToken || p.questionToken || p.modifiers?.length && !declares(p)) reject(p, "expected required parameters");
        if (!p.initializer) return tag("UIRParam", ident(p.name), type(p.type || ts.getJSDocType(p)));
        const start = expr(p.initializer);
        if (start.kind !== "Lit") reject(p, "a default that is more than a plain value");
        return tag("UIRParam", ident(p.name), p.type ? type(p.type) : start.args[0], start);
    });
}
function classOf(n, exported) {
    if (n.typeParameters) reject(n, "a generic class");
    const bases = [], above = (n.heritageClauses || []).some(h => h.token === K.ExtendsKeyword);
    for (const h of n.heritageClauses || []) for (const t of h.types) {
        if (!ts.isIdentifier(t.expression) || t.typeArguments) reject(t, "a class built on something that is not a plain name");
        if (h.token === K.ExtendsKeyword ? !isError(t.expression.text) : !classes.has(t.expression.text) && !interfaces.has(t.expression.text)) {
            if (h.token === K.ExtendsKeyword) reject(t, "a class built on one of a library");
            continue;
        }
        bases.push(t.expression.text);
    }
    const fields = new Map(), starts = [], methods = [];
    let made = null;
    for (const m of n.members) {
        if (ts.isSemicolonClassElement(m)) continue;
        if (m.modifiers?.some(x => ![...visibility, K.AbstractKeyword, K.OverrideKeyword].includes(x.kind))) reject(m, "unsupported class member");
        if (ts.isPropertyDeclaration(m)) {
            const given = m.initializer && expr(m.initializer);
            fields.set(ident(m.name), m.type || ts.getJSDocType(m) ? type(m.type || ts.getJSDocType(m)) : given?.kind === "Lit" ? given.args[0] : "any");
            if (m.initializer) starts.push(tag("Assign", tag("FieldAccess", tag("Var", "this"), m.name.text), expr(m.initializer)));
        } else if (ts.isConstructorDeclaration(m) && m.body) {
            if (made) reject(m);
            made = m;
            for (const p of m.parameters.filter(declares)) fields.set(ident(p.name), type(p.type));
        } else if (ts.isMethodDeclaration(m) && m.body && !m.asteriskToken && !m.typeParameters && !m.questionToken)
            methods.push(tag("Method", ident(m.name), parameters(m), type(m.type || ts.getJSDocReturnType(m)), body(m.body), "method"));
        else if (ts.isMethodDeclaration(m) && !m.body && m.modifiers?.some(x => x.kind === K.AbstractKeyword) && !m.typeParameters && !m.questionToken)
            methods.push(tag("Method", ident(m.name), parameters(m), type(m.type), [], "abstract"));
        else if (ts.isGetAccessorDeclaration(m) && m.body)
            methods.push(tag("Method", ident(m.name), [], type(m.type || ts.getJSDocReturnType(m)), body(m.body), "getter"));
        else reject(m, "unsupported class member");
    }
    // Assigning in the constructor is how plain JavaScript declares a field.
    for (const s of made?.body.statements || []) {
        const e = ts.isExpressionStatement(s) && s.expression;
        if (e && ts.isBinaryExpression(e) && e.operatorToken.kind === K.EqualsToken && property(e.left) &&
            e.left.expression.kind === K.ThisKeyword && !fields.has(e.left.name.text)) fields.set(e.left.name.text, "any");
    }
    // TypeScript fills these before the fields that have a value of their own.
    if (made) starts.unshift(...made.parameters.filter(declares).map(p => tag("Assign", tag("FieldAccess", tag("Var", "this"), p.name.text), tag("Var", p.name.text))));
    const defaults = new Map();
    if (above && !made) for (const s of starts) defaults.set(s.args[0].args[1], s.args[1]);   // set after the class above is done
    else if (made || starts.length) {
        const code = made ? made.body.statements.map(stmt) : [];
        const first = above ? code.shift() : [];
        if (above && !(first?.length === 1 && first[0].kind === "ExprStmt" && first[0].args[0].kind === "Call" && first[0].args[0].args[0] === "super"))
            reject(made, "a constructor that does not start with super()");
        methods.unshift(tag("Method", ident(n.name), made ? parameters(made) : [], "void", [...first, ...starts, ...code.flat()], "constructor"));
    }
    return tag("Class", ident(n.name), [...fields].map(([k, ty]) => [k, ty, defaults.get(k) || null]), methods, exported, bases, false);
}
function interfaceOf(n) {
    if (n.typeParameters) reject(n, "a generic interface");
    const bases = (n.heritageClauses || []).flatMap(h => h.types.map(t => t.expression.getText())).filter(b => interfaces.has(b));
    const methods = n.members.filter(ts.isMethodSignature).map(m => tag("Method", ident(m.name), parameters(m), type(m.type), [], "abstract"));
    return tag("Class", n.name.text, [], methods, false, bases, true);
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
    for (const n of file.statements) {
        if (ts.isFunctionDeclaration(n) || ts.isClassDeclaration(n)) globals.add(n.name?.text);
        if (arrow(n)) n.declarationList.declarations.forEach(d => globals.add(d.name.getText()));
    }
    const result = {imports: [], functions: [], constants: [], structs: [], main: []};
    for (const n of file.statements) {
        if (ts.isInterfaceDeclaration(n) && interfaces.has(n.name.text)) result.structs.push(interfaceOf(n));
        if (records.has(n.name?.text) && (ts.isInterfaceDeclaration(n) || ts.isTypeAliasDeclaration(n)))
            result.structs.push(tag("Class", n.name.text, records.get(n.name.text).map(m => [m.name.text, type(m.type), null]), [], false, [], false));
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
        if (n.modifiers?.some(m => m.kind !== K.ExportKeyword && !(m.kind === K.AbstractKeyword && ts.isClassDeclaration(n)))) reject(n, "unsupported modifier");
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
    result.functions.push(...lifted);
    return result;
}
try {
    process.stdout.write(JSON.stringify(parse()));
} catch (error) {
    console.error(error.message);
    process.exitCode = 2;
}

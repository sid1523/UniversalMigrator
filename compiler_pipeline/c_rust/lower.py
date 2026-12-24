"""Structured control flow and byte-buffer provenance for C functions."""
from pycparser import c_ast as c

from .expressions import Expressions
from .types import Pointer, Value, arguments, function_name, kind, literal, magnitude, reject


def walk(node):
    yield node
    for child in node:
        yield from walk(child)


class Function(Expressions):
    def __init__(self, definition, signatures, tables, mutations):
        self.definition = definition
        self.signatures = signatures
        self.mutations = mutations
        self.tables = tables
        self.env = {}
        self.arrays = {}
        self.writable = set()
        self.written = set()
        self.output = []
        self.indent = 1
        self.labels = set()
        self.loops = []
        self.local_bytes = 0
        self.pointer_declarations = {}

    def line(self, text):
        self.output.append("    " * self.indent + text)

    def block(self, node):
        original = self.env.copy(), self.arrays.copy()
        self.indent += 1
        if isinstance(node, c.Compound):
            self.sequence(node.block_items or [])
        else:
            self.statement(node)
        self.indent -= 1
        self.restore(original)

    def restore(self, saved):
        # Assignments to outer pointer variables survive lexical scope exit.
        outer, self.arrays = saved
        self.env = {name: self.env[name] for name in outer}

    def sequence(self, statements):
        # A forward goto can leave nested loops by breaking a labeled
        # block. Keep declarations preceding the first jump in outer scope.
        for end, label in enumerate(statements):
            if not isinstance(label, c.Label):
                continue
            for start, stmt in enumerate(statements[:end]):
                if any(isinstance(n, c.Goto) and n.name == label.name for n in walk(stmt)):
                    self.sequence(statements[:start])
                    self.line(f"'jump_{label.name}: {{")
                    self.labels.add(label.name)
                    self.block(c.Compound(statements[start:end]))
                    self.labels.remove(label.name)
                    self.line("}")
                    self.statement(label.stmt)
                    self.sequence(statements[end + 1:])
                    return
            reject(label, "label requires a forward jump in this block")
        for stmt in statements:
            self.statement(stmt)

    def declare(self, node):
        name = node.name
        if not name or name in self.env or name in self.tables or node.storage:
            reject(node, "shadowed name or unsupported local storage")
        ty = kind(node.type)
        var = f"v_{name}"
        if isinstance(node.type, c.ArrayDecl):
            if node.type.dim is None and isinstance(node.init, c.Constant) and node.init.type == "string":
                size = len(literal(node.init)) + 1
            elif isinstance(node.type.dim, c.Constant):
                size = magnitude(node.type.dim)
            else:
                reject(node, "byte array needs a constant length")
            self.local_bytes += size
            if not 0 < size or self.local_bytes > 256 * 1024:
                reject(node, "local byte arrays exceed stack budget")
            init = f"[0u8; {size}]"
            if node.init:
                if isinstance(node.init, c.InitList):
                    items = [self.read(e).cast("u8") for e in node.init.exprs]
                else:
                    items = [str(b) for b in literal(node.init)]
                if len(items) > size:
                    reject(node, "excess array initializer")
                if items:
                    init = (f"{{ let mut data = [0u8; {size}]; data[..{len(items)}]"
                            f".copy_from_slice(&[{', '.join(items)}]); data }}")
            self.line(f"let mut {var} = {init};")
            self.env[name] = Pointer(var, "0isize", ty[:-1])
            self.arrays[name] = size
            self.writable.add(var)
        elif ty.endswith("*"):
            self.env[name] = Pointer("", var, ty[:-1])
            self.pointer_declarations[name] = len(self.output), self.indent
            self.line(f"let mut {var}: isize;")
            if node.init:
                self.set_pointer(name, self.expr(node.init), node)
        else:
            if ty == "()":
                reject(node, "void variable")
            init = " = " + self.read(node.init).cast(ty) if node.init else ""
            self.line(f"let mut {var}: {ty}{init};")
            self.env[name] = Value(var, ty)

    def set_pointer(self, name, value, node):
        old = self.env[name]
        if not isinstance(value, Pointer) or name in self.arrays:
            reject(node, "unsupported pointer assignment")
        base = value.base or old.base
        if base.startswith(("table_", "view_")) and base != old.base:
            if old.base and old.base != f"view_{name}":
                reject(node, "pointer reassigned across unrelated buffers")
            # Snapshot the slice as well as the cursor. An alias must survive a
            # later assignment of a different table entry to its source.
            if not old.base:
                index, depth = self.pointer_declarations[name]
                self.output[index] += "\n" + "    " * depth + f"let mut view_{name}: &[u8];"
            self.line(f"view_{name} = {base};")
            base = f"view_{name}"
        if old.base and base != old.base:
            reject(node, "pointer reassigned across unrelated buffers")
        self.env[name] = Pointer(base, old.offset, old.item)
        self.line(f"{old.offset} = {value.offset};")

    def assign(self, node, left, op, right):
        if isinstance(right, c.Assignment):
            if not isinstance(right.lvalue, c.ID):
                reject(node, "complex chained assignment")
            self.statement(right)
            right = right.lvalue
        value = self.expr(right)
        if isinstance(left, c.ID):
            current = self.expr(left)
            if op != "=":
                value = self.binary(node, op[:-1], current, value)
            if isinstance(current, Pointer):
                self.set_pointer(left.name, value, node)
            elif isinstance(value, Value):
                self.line(f"{current.code} = {value.cast(current.ty)};")
            else:
                reject(node, "pointer assigned to integer")
        else:
            dest = self.place(left, write=True)
            if op != "=":
                if any(isinstance(n, c.FuncCall) or isinstance(n, c.UnaryOp) and n.op.endswith(("++", "--"))
                       for n in walk(left)):
                    reject(node, "compound assignment with effectful index")
                value = self.binary(node, op[:-1], self.read(left), value)
            if not isinstance(value, Value):
                reject(node, "byte assignment needs a scalar")
            self.line(f"{dest.base}[{dest.index()}] = {value.cast('u8')};")

    def switch(self, node):
        if not isinstance(node.stmt, c.Compound):
            reject(node, "unstructured switch")
        test = self.read(node.cond)
        self.line(f"match {test.code} {{")
        self.indent += 1
        default = False
        for case in node.stmt.block_items or []:
            if default:
                reject(case, "default must be the last case")
            if isinstance(case, c.Case) and isinstance(case.expr, c.Constant) and case.expr.type != "char":
                pattern = str(magnitude(case.expr))
            elif isinstance(case, c.Default):
                pattern = "_"
                default = True
            else:
                reject(case, "switch requires constant integer cases")
            body = case.stmts or []
            if not body or not isinstance(body[-1], (c.Break, c.Return)):
                reject(case, "switch fallthrough")
            if isinstance(body[-1], c.Break):
                body = body[:-1]
            if any(isinstance(n, c.Break) for s in body for n in walk(s)):
                reject(case, "conditional switch break")
            self.line(pattern + " => {")
            self.block(c.Compound(body))
            self.line("},")
        if not default:
            self.line("_ => {},")
        self.indent -= 1
        self.line("}")

    def loop(self, node):
        init = getattr(node, "init", None)
        saved = self.env.copy(), self.arrays.copy()
        self.line("{")
        self.indent += 1
        if init:
            self.statement(init)
        test = "true" if node.cond is None or isinstance(node, c.DoWhile) else self.truth(node.cond)
        self.line(f"'loop_{len(self.loops)}: while {test} {{")
        self.indent += 1
        label = f"step_{len(self.loops)}"
        self.loops.append(label)
        self.line(f"'{label}: {{")
        self.block(node.stmt)
        self.line("}")
        self.loops.pop()
        if isinstance(node, c.For) and node.next:
            self.statement(node.next)
        if isinstance(node, c.DoWhile):
            self.line(f"if !{self.truth(node.cond)} {{ break; }}")
        self.indent -= 1
        self.line("}")
        self.indent -= 1
        self.line("}")
        self.restore(saved)

    def statement(self, node):
        if isinstance(node, c.Decl):
            self.declare(node)
        elif isinstance(node, (c.DeclList, c.ExprList)):
            self.sequence(node.decls if isinstance(node, c.DeclList) else node.exprs)
        elif isinstance(node, c.Assignment):
            self.assign(node, node.lvalue, node.op, node.rvalue)
        elif isinstance(node, c.UnaryOp) and node.op in ("++", "--", "p++", "p--"):
            self.assign(node, node.expr, node.op[-1] + "=", c.Constant("int", "1"))
        elif isinstance(node, c.FuncCall):
            self.line(self.expr(node).code + ";")
        elif isinstance(node, c.Return):
            if (self.ret == "()") != (node.expr is None):
                reject(node, "return type mismatch")
            result = " " + self.read(node.expr).cast(self.ret) if node.expr else ""
            self.line(f"return{result};")
        elif isinstance(node, c.Compound):
            self.line("{")
            self.block(node)
            self.line("}")
        elif isinstance(node, c.If):
            self.line(f"if {self.truth(node.cond)} {{")
            self.block(node.iftrue)
            if node.iffalse:
                self.line("} else {")
                self.block(node.iffalse)
            self.line("}")
        elif isinstance(node, (c.While, c.For, c.DoWhile)):
            self.loop(node)
        elif isinstance(node, c.Switch):
            self.switch(node)
        elif isinstance(node, c.Goto) and node.name in self.labels:
            self.line(f"break 'jump_{node.name};")
        elif isinstance(node, c.Break) and self.loops:
            self.line(f"break 'loop_{len(self.loops) - 1};")
        elif isinstance(node, c.Continue) and self.loops:
            self.line(f"break '{self.loops[-1]};")
        elif not isinstance(node, c.EmptyStatement):
            reject(node, f"unsupported statement {type(node).__name__}")

    def emit(self):
        decl = self.definition.decl
        self.ret, types = self.signatures[decl.name]
        params = arguments(decl)
        for arg, ty in zip(params, types):
            if not arg.name or arg.name in self.env or arg.name in self.tables:
                reject(arg, "expected distinct named parameters")
            var = "v_" + arg.name
            if ty.endswith("*"):
                base = "buf_" + arg.name
                self.env[arg.name] = Pointer(base, var, ty[:-1])
                if "const" not in arg.quals:
                    self.writable.add(base)
                self.line(f"let mut {var}: isize = 0;")
            else:
                self.env[arg.name] = Value(var, ty)
        self.sequence(self.definition.body.block_items or [])
        if decl.name == "main" and not isinstance((self.definition.body.block_items or [None])[-1], c.Return):
            self.line("0")
        signature = []
        changed = set()
        for index, (arg, ty) in enumerate(zip(params, types)):
            if ty.endswith("*"):
                base = "buf_" + arg.name
                if base in self.written:
                    changed.add(index)
                signature.append(f"{base}: &{'mut ' if index in changed else ''}[u8]")
            else:
                signature.append(f"mut v_{arg.name}: {ty}")
        self.mutations[decl.name] = changed
        public = "" if "static" in decl.storage or decl.name == "main" else "pub "
        name = function_name(decl.name)
        header = f"{public}fn {name}({', '.join(signature)}) -> {self.ret} {{"
        return "\n".join([header, *self.output, "}"])

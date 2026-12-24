"""Lower integer operations, byte cursors and a small set of C library functions."""
import json
import re

from pycparser import c_ast as c

from .types import Pointer, Value, byte_string, common, function_name, integer, kind, literal, promote, reject


class Expressions:
    def read(self, node):
        value = self.expr(node)
        if not isinstance(value, Value) or value.ty == "()":
            reject(node, "expected an integer")
        return value

    def pointer(self, node, *, write=False):
        ptr = self.expr(node)
        if not isinstance(ptr, Pointer) or not ptr.base:
            reject(node, "byte buffer has no known origin")
        if write:
            if ptr.base not in self.writable:
                reject(node, "write through read-only pointer")
            self.written.add(ptr.base)
        return ptr

    def place(self, node, *, write=False):
        if isinstance(node, c.ArrayRef):
            delta = self.read(node.subscript)
            return self.pointer(node.name, write=write).add("0isize" if delta.code == "0i32" else delta.cast("isize"))
        if isinstance(node, c.UnaryOp) and node.op == "*":
            inner = node.expr
            if isinstance(inner, c.UnaryOp) and inner.op in ("p++", "p--") and isinstance(inner.expr, c.ID):
                ptr = self.pointer(inner.expr, write=write)
                if inner.expr.name in self.arrays:
                    reject(node, "cannot increment an array")
                offset = f"{{ let pos = {ptr.offset}; {ptr.offset} {inner.op[-1]}= 1; pos }}"
                return Pointer(ptr.base, offset, ptr.item)
            return self.pointer(node.expr, write=write)
        reject(node, "unsupported lvalue")

    def truth(self, node):
        if isinstance(node, c.UnaryOp) and node.op == "!":
            return f"!({self.truth(node.expr)})"
        if isinstance(node, c.UnaryOp) and node.op in ("p++", "p--") and isinstance(node.expr, c.ID):
            val = self.read(node.expr)
            next_value = self.binary(node, node.op[-1], val, Value("1i32", "i32")).cast(val.ty)
            return f"({{ let old = {val.code}; {val.code} = {next_value}; old != 0 }})"
        if isinstance(node, c.BinaryOp):
            if node.op in ("&&", "||"):
                return f"({self.truth(node.left)} {node.op} {self.truth(node.right)})"
            if node.op in ("==", "!=", "<", "<=", ">", ">="):
                a, b = self.expr(node.left), self.expr(node.right)
                if isinstance(a, Value) and isinstance(b, Value):
                    ty = common(a.ty, b.ty)
                    return f"({a.cast(ty)} {node.op} {b.cast(ty)})"
        value = self.expr(node)
        if isinstance(value, Pointer):
            return f"({value.offset} >= 0)"
        if value.ty == "()":
            reject(node, "void condition")
        return f"({value.code} != 0)"

    def expr(self, node):
        if isinstance(node, c.ID):
            if node.name == "NULL":
                return Pointer("", "-1isize", "i8")
            if node.name not in self.env:
                reject(node, f"unknown identifier {node.name}")
            return self.env[node.name]
        if isinstance(node, c.Constant):
            if node.type == "string":
                return Pointer(byte_string(literal(node)), "0isize", "i8")
            return integer(node)
        if isinstance(node, c.Cast):
            ty = kind(node.to_type.type)
            if ty.endswith("*"):
                ptr = self.pointer(node.expr)
                return Pointer(ptr.base, ptr.offset, ty[:-1])
            return Value(self.read(node.expr).cast(ty), ty)
        if isinstance(node, c.ArrayRef) and isinstance(node.name, c.ID) and node.name.name in self.tables:
            table, item = self.tables[node.name.name]
            entry = f"{table}[{self.read(node.subscript).cast('usize')}]"
            return Pointer(entry, "0isize", item[:-1]) if item.endswith("*") else Value(entry, item)
        if isinstance(node, c.ArrayRef) or isinstance(node, c.UnaryOp) and node.op == "*":
            ptr = self.place(node)
            byte = f"{ptr.base}[{ptr.index()}]"
            return Value(byte if ptr.item == "u8" else f"({byte} as i8)", ptr.item)
        if isinstance(node, c.UnaryOp):
            if node.op == "&" and isinstance(node.expr, c.ArrayRef):
                return self.place(node.expr)
            if node.op == "!":
                return Value(f"(!{self.truth(node.expr)} as i32)", "i32")
            if node.op == "sizeof":
                if isinstance(node.expr, c.ID) and node.expr.name in self.arrays:
                    return Value(f"{self.arrays[node.expr.name]}u64", "u64")
                ty = kind(node.expr.type) if isinstance(node.expr, c.Typename) else self.read(node.expr).ty
                if ty == "()" or ty.endswith("*"):
                    reject(node, "unsupported sizeof")
                return Value(f"{int(ty[1:]) // 8}u64", "u64")
            val = self.read(node.expr)
            ty = promote(val.ty)
            arg = val.cast(ty)
            if node.op == "+":
                return Value(arg, ty)
            if node.op == "-":
                return Value(f"({arg}).wrapping_neg()" if ty.startswith("u") else f"(-{arg})", ty)
            if node.op == "~":
                return Value(f"(!{arg})", ty)
            reject(node, "increment or side effect inside an expression")
        if isinstance(node, c.BinaryOp):
            if node.op in ("&&", "||"):
                return Value(f"(({self.truth(node.left)} {node.op} {self.truth(node.right)}) as i32)", "i32")
            return self.binary(node, node.op, self.expr(node.left), self.expr(node.right))
        if isinstance(node, c.TernaryOp):
            a, b = self.read(node.iftrue), self.read(node.iffalse)
            ty = common(a.ty, b.ty)
            return Value(f"(if {self.truth(node.cond)} {{ {a.cast(ty)} }} else {{ {b.cast(ty)} }})", ty)
        if isinstance(node, c.FuncCall) and isinstance(node.name, c.ID):
            return self.call(node, node.name.name, node.args.exprs if node.args else [])
        reject(node, f"unsupported expression {type(node).__name__}")

    def binary(self, node, op, a, b):
        if isinstance(a, Pointer) and isinstance(b, Pointer):
            if op == "-" and a.base and a.base == b.base:
                return Value(f"(({a.offset} - {b.offset}) as i64)", "i64")
            if op in ("==", "!=") and (not a.base or not b.base or a.base == b.base):
                return Value(f"(({a.offset} {op} {b.offset}) as i32)", "i32")
            reject(node, "pointers with incompatible origins")
        if isinstance(a, Pointer) or isinstance(b, Pointer):
            if isinstance(a, Pointer) and a.base and op in ("+", "-") and isinstance(b, Value):
                delta = b.cast("isize")
                return a.add(delta if op == "+" else f"(-{delta})")
            reject(node, "unsupported pointer arithmetic")
        if op in ("<<", ">>"):
            ty = promote(a.ty)
            return Value(f"({a.cast(ty)} {op} {b.code})", ty)
        ty = common(a.ty, b.ty)
        left, right = a.cast(ty), b.cast(ty)
        if op in ("==", "!=", "<", "<=", ">", ">="):
            return Value(f"(({left} {op} {right}) as i32)", "i32")
        wrapping = {"+": "add", "-": "sub", "*": "mul"}
        if ty.startswith("u") and op in wrapping:
            return Value(f"({left}).wrapping_{wrapping[op]}({right})", ty)
        if op not in ("+", "-", "*", "/", "%", "^", "&", "|"):
            reject(node, f"unsupported operator {op}")
        return Value(f"({left} {op} {right})", ty)

    def call(self, node, name, args):
        if name == "assert" and len(args) == 1:
            return Value(f"assert!({self.truth(args[0])})", "()")
        if name in self.signatures:
            ret, kinds = self.signatures[name]
            if len(args) != len(kinds):
                reject(node, f"wrong argument count for {name}")
            values = []
            for index, (arg, ty) in enumerate(zip(args, kinds)):
                if ty.endswith("*"):
                    if name not in self.mutations:
                        reject(node, "recursive byte-buffer call")
                    mutable = index in self.mutations[name]
                    p = self.pointer(arg, write=mutable)
                    start = "" if p.offset == "0isize" else p.index()
                    values.append(f"&{'mut ' if mutable else ''}{p.base}[{start}..]")
                else:
                    values.append(self.read(arg).cast(ty))
            return Value(f"{function_name(name)}({', '.join(values)})", ret)
        if name == "strlen" and len(args) == 1:
            p = self.pointer(args[0])
            return Value(f'({p.base}[{p.index()}..].iter().position(|&b| b == 0).expect("missing NUL") as u64)', "u64")
        if name in ("memcpy", "memmove", "memcmp") and len(args) == 3:
            a = self.pointer(args[0], write=name != "memcmp")
            b = self.pointer(args[1])
            size = self.read(args[2]).cast("usize")
            start = f"{{ let dst = {a.index()}; let src = {b.index()}; let n = {size}; "
            left, right = f"{a.base}[dst..][..n]", f"{b.base}[src..][..n]"
            if name == "memcmp":
                return Value(start + f"{left}.cmp(&{right}) as i32 }}", "i32")
            copy = (f"{a.base}.copy_within(src..src+n, dst)" if a.base == b.base else
                    f"{left}.copy_from_slice(&{right})")
            return Value(start + copy + " }", "()")
        if name in ("printf", "puts") and args:
            text = literal(args[0]).decode("ascii").split("\0", 1)[0]
            if name == "puts":
                if len(args) != 1:
                    reject(node, "puts argument count")
                return Value(f'println!("{{}}", {json.dumps(text)})', "()")
            values = []
            def replace(m):
                spec = m[1]
                if spec == "%":
                    return "%"
                if len(values) + 1 >= len(args):
                    reject(node, "missing printf argument")
                arg = self.read(args[len(values) + 1])
                values.append(arg.cast("i32" if spec in "di" else "u32"))
                return "{:" + spec + "}" if spec in ("x", "X") else "{}"

            if re.search(r"%(?![diuxX%])", text.replace("%%", "")):
                reject(node, "unsupported printf format")
            fmt = re.sub(r"%([diuxX%])", replace, text.replace("{", "{{").replace("}", "}}"))
            if len(args) != len(values) + 1:
                reject(node, "extra printf arguments")
            return Value("print!(" + ", ".join([json.dumps(fmt), *values]) + ")", "()")
        reject(node, f"unsupported call {name}")

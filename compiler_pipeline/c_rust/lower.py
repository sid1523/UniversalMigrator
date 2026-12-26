"""Structured control flow, local arrays/structs, scoped Vec buffers and pointer provenance."""
from pycparser import c_ast as c

from .expressions import Expressions
from .types import (
    Pointer,
    Value,
    arguments,
    const_int,
    default_expr,
    function_name,
    is_struct,
    kind,
    literal,
    reject,
    rust_ident,
    rust_type,
    struct_name,
    type_size,
)


def walk(node):
    yield node
    for child in node:
        yield from walk(child)


def _unwrap_cast(node):
    while isinstance(node, c.Cast):
        node = node.expr
    return node


def _match_alloc_count(init, elem_ty, structs, enums, consts):
    """If ``init`` is malloc(...) or calloc(...), return Rust count expression, else None."""
    inner = _unwrap_cast(init)
    if not isinstance(inner, c.FuncCall) or not isinstance(inner.name, c.ID):
        return None
    elem_sz = type_size(elem_ty, structs) or 1
    args = inner.args.exprs if inner.args else []
    if inner.name.name == "calloc" and len(args) == 2:
        return ("calloc", args[0], args[1], elem_sz)
    if inner.name.name == "malloc" and len(args) == 1:
        return ("malloc", args[0], None, elem_sz)
    return None


class Function(Expressions):
    def __init__(self, definition, signatures, tables, mutations, *,
                 single_params=None, structs=None, typedefs=None, enums=None, enum_names=None, consts=None):
        self.definition = definition
        self.signatures = signatures
        self.mutations = mutations
        self.single_params = single_params or {}
        self.tables = tables
        self.structs = structs or {}
        self.typedefs = typedefs or {}
        self.enums = enums or {}
        self.enum_names = enum_names or set()
        self.consts = consts or {}
        self.env = {}
        self.arrays = {}
        self.writable = set()
        self.written = set()
        self.heap_buffers = {}
        self.freed = set()
        self.output = []
        self.indent = 1
        self.labels = set()
        self.loops = []
        self.local_bytes = 0
        self.pointer_declarations = {}
        self._seq_mutated = None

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
        outer, self.arrays = saved
        self.env = {name: self.env[name] for name in outer}

    def sequence(self, statements):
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

    def _emit_struct_init(self, init, ty):
        sdef = self._struct_def(init, ty)
        if not isinstance(init, c.InitList):
            val = self.expr(init)
            if isinstance(val, Value) and val.ty == ty:
                return val.code
            reject(init, f"cannot initialize struct {sdef.name} from expression")
        if len(init.exprs) == 1 and isinstance(init.exprs[0], c.Constant) and init.exprs[0].value == "0":
            return f"{rust_ident(sdef.name)}::default()"
        values = {}
        idx = 0
        for item in init.exprs:
            if isinstance(item, c.NamedInitializer):
                if len(item.name) != 1 or not isinstance(item.name[0], c.ID):
                    reject(item, "unsupported nested designated initializer")
                fname = item.name[0].name
                f = sdef.field(fname)
                if f is None:
                    reject(item, f"unknown field {fname} on {sdef.name}")
                expr = item.expr
            else:
                if idx >= len(sdef.fields):
                    reject(item, f"excess initializer for struct {sdef.name}")
                f = sdef.fields[idx]
                idx += 1
                expr = item
            if f.array_len is not None:
                rty = "u8" if f.ty in ("i8", "u8") else f.ty
                if isinstance(expr, c.Constant) and expr.type == "string" and f.ty in ("i8", "u8"):
                    raw = literal(expr)
                    if len(raw) > f.array_len:
                        reject(expr, "string initializer exceeds field length")
                    elems = [f"{b}u8" for b in raw]
                    if not elems:
                        values[f.name] = f"[0u8; {f.array_len}]"
                    else:
                        values[f.name] = (
                            f"{{ let mut data = [0u8; {f.array_len}]; "
                            f"data[..{len(elems)}].copy_from_slice(&[{', '.join(elems)}]); data }}"
                        )
                elif isinstance(expr, c.InitList):
                    elems = [self.read(e).cast(rty) for e in expr.exprs]
                    if len(elems) > f.array_len:
                        reject(expr, "excess array field initializer")
                    values[f.name] = (
                        f"{{ let mut data = [{default_expr(rty)}; {f.array_len}]; "
                        f"data[..{len(elems)}].copy_from_slice(&[{', '.join(elems)}]); data }}"
                        if elems else f"[{default_expr(rty)}; {f.array_len}]"
                    )
                else:
                    reject(expr, "array field requires brace or string initializer")
            elif is_struct(f.ty):
                values[f.name] = self._emit_struct_init(expr, f.ty)
            else:
                values[f.name] = self.read(expr).cast(f.ty)
        parts = []
        for f in sdef.fields:
            fallback = default_expr(f.ty) if f.array_len is None else f"[{default_expr('u8' if f.ty in ('i8', 'u8') else f.ty)}; {f.array_len}]"
            parts.append(f"{rust_ident(f.name)}: {values.get(f.name, fallback)}")
        return f"{rust_ident(sdef.name)} {{ " + ", ".join(parts) + " }"

    def _emit_alloc(self, node, name, var, elem_ty, alloc_info):
        alloc_kind, a0, a1, elem_sz = alloc_info
        if alloc_kind == "calloc":
            count_expr = self.read(a0).cast("usize")
            size_expr = self.read(a1).cast("usize")
            if elem_sz > 1:
                total_code = f"(({count_expr}) * ({size_expr})) / {elem_sz}"
            else:
                total_code = f"({count_expr}) * ({size_expr})"
        else:
            byte_expr = self.read(a0).cast("usize")
            if elem_sz > 1:
                total_code = f"({byte_expr}) / {elem_sz}"
            else:
                total_code = byte_expr
        buf_name = f"buf_{name}"
        r_elem = "u8" if elem_ty in ("i8", "u8") else rust_type(elem_ty)
        d_val = default_expr(r_elem)
        self.line(f"let mut {buf_name}: Vec<{r_elem}> = vec![{d_val}; {total_code}];")
        self.line(f"let mut {var}: isize = 0;")
        self.env[name] = Pointer(buf_name, var, elem_ty, r_elem)
        self.writable.add(buf_name)
        self.heap_buffers[name] = buf_name

    def declare(self, node):
        name = node.name
        if not name or name in self.env or name in self.tables or name in self.enums or node.storage:
            reject(node, "shadowed name or unsupported local storage")
        ty = kind(node.type, typedefs=self.typedefs, structs=self.structs, enums=self.enum_names)
        var = f"v_{name}"
        if isinstance(node.type, c.ArrayDecl):
            item_ty = ty[:-1]
            r_elem = "u8" if item_ty in ("i8", "u8") else rust_type(item_ty)
            if node.type.dim is None and isinstance(node.init, c.Constant) and node.init.type == "string":
                size = len(literal(node.init)) + 1
            elif node.type.dim is None and isinstance(node.init, c.InitList):
                size = len(node.init.exprs)
            elif node.type.dim is not None:
                size = const_int(node.type.dim, self.enums, self.consts)
            else:
                reject(node, "array needs a constant length")
            elem_bytes = type_size(item_ty, self.structs) or 1
            self.local_bytes += size * elem_bytes
            if not 0 < size or self.local_bytes > 256 * 1024:
                reject(node, "local arrays exceed stack budget")
            d_val = default_expr(r_elem)
            init = f"[{d_val}; {size}]"
            if node.init:
                if isinstance(node.init, c.InitList):
                    if is_struct(item_ty):
                        items = [self._emit_struct_init(e, item_ty) for e in node.init.exprs]
                    else:
                        items = [self.read(e).cast(r_elem) for e in node.init.exprs]
                elif isinstance(node.init, c.Constant) and node.init.type == "string":
                    if item_ty not in ("i8", "u8"):
                        reject(node, "string initializer requires char array")
                    items = [f"{b}u8" for b in literal(node.init)]
                else:
                    reject(node, "unsupported array initializer")
                if len(items) > size:
                    reject(node, "excess array initializer")
                if items:
                    init = (
                        f"{{ let mut data = [{d_val}; {size}]; data[..{len(items)}]"
                        f".copy_from_slice(&[{', '.join(items)}]); data }}"
                    )
            self.line(f"let mut {var} = {init};")
            self.env[name] = Pointer(var, "0isize", item_ty, r_elem)
            self.arrays[name] = size * elem_bytes
            self.writable.add(var)
        elif ty.endswith("*"):
            item_ty = ty[:-1]
            alloc_info = _match_alloc_count(node.init, item_ty, self.structs, self.enums, self.consts) if node.init else None
            if alloc_info is not None:
                self._emit_alloc(node, name, var, item_ty, alloc_info)
                return
            r_elem = "u8" if item_ty in ("i8", "u8") else rust_type(item_ty)
            self.env[name] = Pointer("", var, item_ty, r_elem)
            self.pointer_declarations[name] = len(self.output), self.indent
            self.line(f"let mut {var}: isize;")
            if node.init:
                self.set_pointer(name, self.expr(node.init), node)
        elif is_struct(ty):
            if node.init:
                init_code = self._emit_struct_init(node.init, ty)
            else:
                init_code = f"{rust_ident(struct_name(ty))}::default()"
            self.line(f"let mut {var}: {rust_type(ty)} = {init_code};")
            self.env[name] = Value(var, ty)
            self.writable.add(var)
        else:
            if ty == "()":
                reject(node, "void variable")
            init = " = " + self.read(node.init).cast(ty) if node.init else ""
            self.line(f"let mut {var}: {ty}{init};")
            self.env[name] = Value(var, ty)
            if "const" not in node.quals:
                self.writable.add(var)

    def set_pointer(self, name, value, node):
        old = self.env[name]
        if not isinstance(value, Pointer) or name in self.arrays:
            reject(node, "unsupported pointer assignment")
        if name in self.heap_buffers:
            reject(node, "cannot reassign heap-allocated buffer pointer")
        base = value.base or old.base
        if base.startswith(("table_", "view_")) and base != old.base:
            if old.base and old.base != f"view_{name}":
                reject(node, "pointer reassigned across unrelated buffers")
            if not old.base:
                index, depth = self.pointer_declarations[name]
                self.output[index] += "\n" + "    " * depth + f"let mut view_{name}: &[{old.elem_rust()}];"
            self.line(f"view_{name} = {base};")
            base = f"view_{name}"
        if old.base and base != old.base:
            reject(node, "pointer reassigned across unrelated buffers")
        self.env[name] = Pointer(base, old.offset, old.item, old.elem, value.single or old.single)
        self.line(f"{old.offset} = {value.offset};")

    def assign(self, node, left, op, right):
        if isinstance(right, c.Assignment):
            if not isinstance(right.lvalue, c.ID):
                reject(node, "complex chained assignment")
            self.statement(right)
            right = right.lvalue
        if isinstance(left, c.StructRef):
            owner, f, root_base = self._resolve_field(left)
            if f.array_len is not None:
                reject(node, "cannot assign directly to array field")
            if not self._is_writable(root_base):
                reject(node, "write through read-only pointer")
            self._mark_written(root_base)
            fld = f"{owner}.{rust_ident(f.name)}"
            val = self.expr(right)
            if is_struct(f.ty):
                if op != "=" or not isinstance(val, Value) or val.ty != f.ty:
                    reject(node, "invalid struct field assignment")
                self.line(f"{fld} = {val.code};")
                return
            if op != "=":
                val = self.binary(node, op[:-1], Value(fld, f.ty), val)
            self.line(f"{fld} = {val.cast(f.ty)};")
            return
        value = self.expr(right)
        if isinstance(left, c.ID):
            current = self.expr(left)
            if op != "=":
                value = self.binary(node, op[:-1], current, value)
            if isinstance(current, Pointer):
                self.set_pointer(left.name, value, node)
            elif isinstance(value, Value):
                if is_struct(current.ty):
                    if op != "=" or value.ty != current.ty:
                        reject(node, "invalid struct assignment")
                    self.line(f"{current.code} = {value.code};")
                else:
                    self.line(f"{current.code} = {value.cast(current.ty)};")
            else:
                reject(node, "pointer assigned to scalar")
        else:
            dest = self.place(left, write=True)
            if op != "=":
                if any(isinstance(n, c.FuncCall) or (isinstance(n, c.UnaryOp) and n.op.endswith(("++", "--")))
                       for n in walk(left)):
                    reject(node, "compound assignment with effectful index")
                value = self.binary(node, op[:-1], self.read(left), value)
            if not isinstance(value, Value):
                reject(node, "element assignment needs a value")
            target = (f"(*{dest.base})" if dest.base.startswith("buf_") else dest.base) if dest.single else f"{dest.base}[{dest.index()}]"
            if is_struct(dest.item):
                if value.ty != dest.item:
                    reject(node, "incompatible struct element assignment")
                self.line(f"{target} = {value.code};")
            else:
                self.line(f"{target} = {value.cast(dest.elem)};")

    def switch(self, node):
        if not isinstance(node.stmt, c.Compound):
            reject(node, "unstructured switch")
        test = self.read(node.cond)
        self.line(f"match {test.code} {{")
        self.indent += 1
        default = False
        pending_patterns = []
        items = node.stmt.block_items or []
        for case in items:
            if default:
                reject(case, "default must be the last case")
            if isinstance(case, c.Case):
                val = const_int(case.expr, self.enums, self.consts)
                pattern = str(val)
            elif isinstance(case, c.Default):
                pattern = "_"
                default = True
            else:
                reject(case, "switch requires constant integer, char or enum cases")
            # Collect nested Case/Default nodes produced by pycparser for grouped labels:
            # `case 'a': case 'e': stmt; break;` parses as Case('a', [Case('e', [stmt, break])])
            cur = case
            while True:
                body = cur.stmts or []
                if len(body) == 1 and isinstance(body[0], (c.Case, c.Default)):
                    if pattern != "_":
                        pending_patterns.append(pattern)
                    cur = body[0]
                    if isinstance(cur, c.Case):
                        pattern = str(const_int(cur.expr, self.enums, self.consts))
                    else:
                        pattern = "_"
                        default = True
                    continue
                break
            if not body:
                if pattern == "_":
                    default = True
                pending_patterns.append(pattern)
                continue
            while len(body) == 1 and isinstance(body[0], c.Compound):
                body = body[0].block_items or []
            if not isinstance(body[-1], (c.Break, c.Return)):
                reject(cur, "switch fallthrough")
            if isinstance(body[-1], c.Break):
                body = body[:-1]
            if any(isinstance(n, c.Break) for s in body for n in walk(s)):
                reject(cur, "conditional switch break")
            if default or "_" in pending_patterns:
                pat_str = "_"
                default = True
            else:
                pat_str = " | ".join([*pending_patterns, pattern])
            pending_patterns.clear()
            self.line(pat_str + " => {")
            self.block(c.Compound(body))
            self.line("},")
        if pending_patterns:
            pat_str = "_" if "_" in pending_patterns else " | ".join(pending_patterns)
            if pat_str == "_":
                default = True
            self.line(pat_str + " => {},")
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
        self._seq_mutated = set()
        try:
            self._statement_inner(node)
        finally:
            self._seq_mutated = None

    def _statement_inner(self, node):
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
            if node.expr is None:
                self.line("return;")
            elif is_struct(self.ret):
                val = self.expr(node.expr)
                if not isinstance(val, Value) or val.ty != self.ret:
                    reject(node, "return struct type mismatch")
                self.line(f"return {val.code};")
            else:
                result = " " + self.read(node.expr).cast(self.ret)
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
        params = arguments(decl, typedefs=self.typedefs, structs=self.structs, enums=self.enum_names)
        mut_set = self.mutations.get(decl.name, set())
        single_set = self.single_params.get(decl.name, set())
        signature = []
        for index, (arg, ty) in enumerate(zip(params, types)):
            if not arg.name or arg.name in self.env or arg.name in self.tables:
                reject(arg, "expected distinct named parameters")
            var = "v_" + arg.name
            if ty.endswith("*"):
                item_ty = ty[:-1]
                r_elem = "u8" if item_ty in ("i8", "u8") else rust_type(item_ty)
                base = "buf_" + arg.name
                is_single = index in single_set
                self.env[arg.name] = Pointer(base, var, item_ty, r_elem, is_single)
                if "const" not in arg.quals:
                    self.writable.add(base)
                mut_kw = "mut " if index in mut_set else ""
                if is_single:
                    signature.append(f"{base}: &{mut_kw}{r_elem}")
                else:
                    signature.append(f"{base}: &{mut_kw}[{r_elem}]")
                    self.line(f"let mut {var}: isize = 0;")
            else:
                self.env[arg.name] = Value(var, ty)
                if is_struct(ty):
                    self.writable.add(var)
                signature.append(f"mut v_{arg.name}: {rust_type(ty)}")
        self.sequence(self.definition.body.block_items or [])
        if decl.name == "main" and not isinstance((self.definition.body.block_items or [None])[-1], c.Return):
            self.line("0")
        public = "" if "static" in decl.storage or decl.name == "main" else "pub "
        name = function_name(decl.name)
        ret_rust = rust_type(self.ret)
        header = f"{public}fn {name}({', '.join(signature)}) -> {ret_rust} {{"
        return "\n".join([header, *self.output, "}"])

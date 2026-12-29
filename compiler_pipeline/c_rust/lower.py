"""Statements of one C function: control flow, declarations, ownership of blocks and pointer provenance."""
import re
from dataclasses import replace

from pycparser import c_ast as c

from .expressions import Expressions
from .program import ALLOCATORS, call_args, called, initializer, is_null, unwrap, walk
from .types import (
    Pointer,
    Value,
    cell,
    const_int,
    default_expr,
    function_name,
    is_handle,
    is_struct,
    kind,
    reject,
    row_dims,
    rust_type,
    struct_name,
    type_size,
)

_ANY_NULL = "\x02"  # a returned NULL, written before the kind of pointer is known


def _unwrap_outer_parens(expr):
    """Strip balanced outer ``(...)`` when safe for ``if``/``while``/``return``."""
    text = expr.strip()
    while len(text) >= 2 and text[0] == "(" and text[-1] == ")":
        depth = 0
        matches_end = True
        for i, ch in enumerate(text):
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0 and i < len(text) - 1:
                    matches_end = False
                    break
        if not matches_end or depth != 0:
            break
        inner = text[1:-1].strip()
        if not inner or inner.startswith("{"):
            break
        text = inner
    return text


def _may_be_read_uninitialized(body):
    """Forward definite-assignment analysis over a C function body.

    Returns the set of ``id(c.Decl)`` nodes for uninitialized local variables
    that may be read (or leave a branch uninitialized across ``rustc``'s control
    flow rules) before guaranteed initialization. Runs before lowering so
    ``c-rust`` emits deterministic initializers on the first pass with zero
    ``[E0381]`` compile retries.
    """
    may_uninit = set()
    scopes = [{}]
    label_in = {}
    break_stack = []
    continue_stack = []

    def join(a, b):
        if a is None:
            return b
        if b is None:
            return a
        return a & b

    def lookup(name):
        for scope in reversed(scopes):
            if name in scope:
                return scope[name]
        return None

    def mark_read(name, state):
        if state is None:
            return
        did = lookup(name)
        if did is not None and did not in state:
            may_uninit.add(did)

    def mark_write(name, state):
        if state is None:
            return None
        did = lookup(name)
        if did is not None:
            return state | {did}
        return state

    def is_truthy_const(node):
        return isinstance(node, c.Constant) and node.type == "int" and not is_null(node)

    def visit_expr(node, state):
        if node is None or state is None:
            return state
        if isinstance(node, c.ID):
            mark_read(node.name, state)
            return state
        if isinstance(node, c.Assignment):
            state = visit_expr(node.rvalue, state)
            if isinstance(node.lvalue, c.ID):
                if node.op != "=":
                    mark_read(node.lvalue.name, state)
                return mark_write(node.lvalue.name, state)
            return visit_expr(node.lvalue, state)
        if isinstance(node, c.UnaryOp):
            if node.op == "&" and isinstance(node.expr, c.ID):
                mark_read(node.expr.name, state)
                return mark_write(node.expr.name, state)
            state = visit_expr(node.expr, state)
            if node.op in ("++", "--", "p++", "p--") and isinstance(node.expr, c.ID):
                return mark_write(node.expr.name, state)
            return state
        if isinstance(node, c.BinaryOp):
            state = visit_expr(node.left, state)
            if node.op in ("&&", "||"):
                rhs = visit_expr(node.right, state)
                return join(state, rhs)
            return visit_expr(node.right, state)
        if isinstance(node, c.TernaryOp):
            state = visit_expr(node.cond, state)
            t = visit_expr(node.iftrue, state)
            f = visit_expr(node.iffalse, state)
            return join(t, f)
        if isinstance(node, c.ExprList):
            for e in node.exprs or []:
                state = visit_expr(e, state)
            return state
        if isinstance(node, c.FuncCall):
            state = visit_expr(node.name, state)
            for arg in call_args(node):
                state = visit_expr(arg, state)
            return state
        if isinstance(node, c.ArrayRef):
            state = visit_expr(node.name, state)
            return visit_expr(node.subscript, state)
        if isinstance(node, c.StructRef):
            return visit_expr(node.name, state)
        if isinstance(node, c.Cast):
            return visit_expr(node.expr, state)
        if isinstance(node, c.InitList):
            for e in node.exprs or []:
                state = visit_expr(e, state)
            return state
        if isinstance(node, c.NamedInitializer):
            return visit_expr(node.expr, state)
        if isinstance(node, c.CompoundLiteral):
            return visit_expr(node.init, state)
        return state

    def collect_switch_sections(stmts):
        sections = []

        def _walk_cases(items):
            for item in items:
                if isinstance(item, (c.Case, c.Default)):
                    is_def = isinstance(item, c.Default)
                    inner = list(item.stmts or [])
                    body = []
                    tail_idx = len(inner)
                    for k, sub in enumerate(inner):
                        if isinstance(sub, (c.Case, c.Default)):
                            tail_idx = k
                            break
                        body.append(sub)
                    sections.append((is_def, body))
                    if tail_idx < len(inner):
                        _walk_cases(inner[tail_idx:])
                elif sections:
                    sections[-1][1].append(item)

        _walk_cases(stmts)
        return sections

    def visit_stmt(node, state):
        if node is None:
            return state
        if isinstance(node, c.EmptyStatement):
            return state
        if isinstance(node, c.Decl):
            if node.init is not None:
                state = visit_expr(node.init, state)
                if node.name:
                    scopes[-1][node.name] = id(node)
                    if state is not None:
                        state = state | {id(node)}
            else:
                if node.name:
                    scopes[-1][node.name] = id(node)
            return state
        if isinstance(node, c.DeclList):
            for d in node.decls or []:
                state = visit_stmt(d, state)
            return state
        if isinstance(node, c.Compound):
            scopes.append({})
            for s in node.block_items or []:
                state = visit_stmt(s, state)
            scopes.pop()
            return state
        if isinstance(node, c.Label):
            if node.name in label_in:
                state = join(state, label_in[node.name])
            return visit_stmt(node.stmt, state)
        if isinstance(node, c.Goto):
            if state is not None:
                label_in[node.name] = join(label_in.get(node.name), state)
            return None
        if isinstance(node, c.Return):
            visit_expr(node.expr, state)
            return None
        if isinstance(node, c.Break):
            if break_stack and state is not None:
                break_stack[-1].append(state)
            return None
        if isinstance(node, c.Continue):
            if continue_stack and state is not None:
                continue_stack[-1].append(state)
            return None
        if isinstance(node, c.If):
            after_c = visit_expr(node.cond, state)
            s_then = visit_stmt(node.iftrue, after_c)
            s_else = visit_stmt(node.iffalse, after_c) if node.iffalse is not None else after_c
            return join(s_then, s_else)
        if isinstance(node, c.While):
            after_c = visit_expr(node.cond, state)
            breaks, conts = [], []
            break_stack.append(breaks)
            continue_stack.append(conts)
            visit_stmt(node.stmt, after_c)
            break_stack.pop()
            continue_stack.pop()
            out = None
            for b in breaks:
                out = join(out, b)
            return out if is_truthy_const(node.cond) else join(after_c, out)
        if isinstance(node, c.DoWhile):
            breaks, conts = [], []
            break_stack.append(breaks)
            continue_stack.append(conts)
            s_body = visit_stmt(node.stmt, state)
            break_stack.pop()
            continue_stack.pop()
            loop_end = s_body
            for ct in conts:
                loop_end = join(loop_end, ct)
            after_c = visit_expr(node.cond, loop_end)
            out = after_c
            for b in breaks:
                out = join(out, b)
            return out
        if isinstance(node, c.For):
            scopes.append({})
            s_init = visit_stmt(node.init, state) if node.init is not None else state
            after_c = visit_expr(node.cond, s_init) if node.cond is not None else s_init
            breaks, conts = [], []
            break_stack.append(breaks)
            continue_stack.append(conts)
            s_body = visit_stmt(node.stmt, after_c)
            break_stack.pop()
            continue_stack.pop()
            step_in = s_body
            for ct in conts:
                step_in = join(step_in, ct)
            if node.next is not None:
                visit_expr(node.next, step_in)
            scopes.pop()
            out = None
            for b in breaks:
                out = join(out, b)
            endless = node.cond is None or is_truthy_const(node.cond)
            return out if endless else join(after_c, out)
        if isinstance(node, c.Switch):
            after_c = visit_expr(node.cond, state)
            if not isinstance(node.stmt, c.Compound):
                return after_c
            sections = collect_switch_sections(node.stmt.block_items or [])
            has_default = any(is_def for is_def, _ in sections)
            simple = (
                (not has_default or sections[-1][0])
                and all(body and isinstance(body[-1], (c.Break, c.Return))
                        and not any(isinstance(n, c.Break) for s in body[:-1] for n in walk(s))
                        for _, body in sections)
            )
            breaks = []
            break_stack.append(breaks)
            fall = None
            for _, body in sections:
                sec_in = after_c if fall is None else join(fall, after_c)
                scopes.append({})
                cur = sec_in
                for s in body:
                    cur = visit_stmt(s, cur)
                scopes.pop()
                fall = cur
            break_stack.pop()
            if simple and has_default:
                out = None
                for b in breaks:
                    out = join(out, b)
                return join(out, fall)
            # Non-simple switches lower to state-dispatch `if` blocks where rustc cannot
            # prove exhaustiveness across cases; stay conservative at `after_c`.
            return after_c
        return visit_expr(node, state)

    visit_stmt(body, frozenset())
    return may_uninit


class NeedsView(Exception):
    def __init__(self, name):
        super().__init__(name)
        self.name = name


class Function(Expressions):
    def __init__(self, definition, program, shared=(), views=()):
        self.views, self.replaced = views, set()
        self.definition, self.program, self.shared = definition, program, dict(shared)
        self.key = definition.decl.name, tuple(shared)
        for name in ("signatures", "tables", "structs", "typedefs", "enums", "enum_names", "consts"):
            setattr(self, name, getattr(program, name))
        self.env, self.arrays, self.scopes = {}, {}, [{}]
        self.writable, self.owners, self.freed = set(), set(), set()
        self.output, self.indent = [], 1
        self.labels, self.loops, self.break_targets = set(), [], []
        self._switch_id = self._temporaries = self._tags = 0
        self.local_bytes = 0
        self.pointer_declarations = {}
        self._may_uninit = set()
        self.unset_variables = []
        self._seq_mutated = None
        self._hoist = False
        self.calls, self.used, self.mode, self.bases = set(), set(), None, {}
        for name, item in program.globals.items():
            if "." not in name:
                self._bind_global(name, item)

    def _bind_global(self, name, item):
        self.writable.add(item.name)
        size = type_size(item.ty, self.structs)
        if item.array_len is not None:
            self.arrays[name] = size * item.array_len
        if item.node:
            struct = struct_name(item.ty)
            self.env[name] = (Value(f"(*{item.name})", "h:" + struct) if item.array_len is not None
                              else Value(f"heap_{struct}[*{item.name}]", item.ty))
        elif item.array_len is not None:
            self.env[name] = Pointer(item.name, "0isize", item.ty, dims=item.dims)
        elif item.own:
            self.env[name] = Pointer(item.name, f"{item.name}.at()", item.ty)
        elif item.ty == "text":
            self.env[name] = self.text_pointer(f"(*{item.name})")
        else:
            self.env[name] = Value(f"(*{item.name})", item.ty)

    def line(self, text):
        self.output.append("    " * self.indent + text)

    def temporary(self, code, ty="isize"):
        self._temporaries += 1
        name = f"at_{self._temporaries}"
        self.line(f"let {name}: {ty} = {code};")
        return name

    def enter(self):
        self.scopes.append({})
        return self.env.copy(), self.arrays.copy(), self.freed.copy()

    def leave(self, saved):
        outer, self.arrays, self.freed = saved
        shadowed = self.scopes.pop()
        self.env = {name: outer[name] if name in shadowed else self.env[name] for name in outer}

    def block(self, node):
        saved = self.enter()
        self.indent += 1
        if isinstance(node, c.Compound):
            self.sequence(node.block_items or [])
        else:
            self.statement(node)
        self.indent -= 1
        self.leave(saved)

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

    # -- ownership -------------------------------------------------------------------------------------------------

    def _owners(self):
        """Local pointers that own a block: they receive one, or take over one that they free, return or store."""
        program, name = self.program, self.definition.decl.name
        sources, sinks = {}, set()
        for node in walk(self.definition.body):
            if isinstance(node, c.Decl) and isinstance(node.type, c.PtrDecl):
                sources.setdefault(node.name, [])
                if node.init is not None:
                    sources[node.name].append(unwrap(node.init))
            elif isinstance(node, c.Assignment) and node.op == "=":
                right = unwrap(node.rvalue)
                if isinstance(node.lvalue, c.ID):
                    sources.setdefault(node.lvalue.name, []).append(right)
                    target = program.globals.get(node.lvalue.name)
                    if target is not None and target.own and isinstance(right, c.ID):
                        sinks.add(right.name)
                elif isinstance(node.lvalue, c.StructRef) and isinstance(right, c.ID) and self._names_own_field(node.lvalue):
                    sinks.add(right.name)
            elif isinstance(node, c.Return) and node.expr is not None and isinstance(unwrap(node.expr), c.ID):
                sinks.add(unwrap(node.expr).name)
            elif isinstance(node, c.FuncCall):
                callee = called(node)
                for i, arg in enumerate(call_args(node)):
                    if isinstance(unwrap(arg), c.ID) and (callee in ("free", "realloc") and i == 0 or i in program.owned.get(callee, ())):
                        sinks.add(unwrap(arg).name)

        def gives(node):
            callee = called(node)
            if callee in ALLOCATORS:
                return True
            return callee in program.definitions and callee != name and program.signatures[callee][0].endswith("*") \
                and program.result_mode(node, callee) == "own"

        owned = {n for n, values in sources.items() if not n.startswith("*") and any(gives(v) for v in values)}
        owned |= {self.program.parameters[name][i].name for i in program.owned[name]}
        while True:
            sinks |= {v.name for n in owned for v in sources.get(n, ()) if isinstance(v, c.ID)}
            more = {n for n, values in sources.items() if n in sinks and n not in owned and not n.startswith("*") and any(
                (isinstance(v, c.ID) and (v.name in owned or getattr(program.globals.get(v.name), "own", False)))
                or (isinstance(v, c.StructRef) and self._names_own_field(v)) for v in values)}
            if not more:
                return owned
            owned |= more

    def _names_own_field(self, node):
        return any(f.name == node.field.name and f.own for s in self.structs.values() for f in s.fields)

    def _count(self, node, item):
        """Elements of a request in bytes."""
        size = type_size(item, self.structs) or 1
        if isinstance(node, c.BinaryOp) and node.op == "*":
            for factor, other in ((node.left, node.right), (node.right, node.left)):
                if isinstance(factor, c.UnaryOp) and factor.op == "sizeof" and self._sizeof_expr(factor).code == f"{size}u64":
                    return self.read(other).cast("usize")
        amount = self.read(node).cast("usize")
        return amount if size == 1 else f"({amount}) / {size}"

    def _requested(self, node, item):
        args = call_args(node)
        if called(node) == "calloc" and len(args) == 2:
            node = c.BinaryOp("*", args[0], args[1], node.coord)
            return self._count(node, item)
        if called(node) == "malloc" and len(args) == 1:
            return self._count(args[0], item)
        reject(node, "unsupported allocation")

    def owned(self, node, item):
        """Code for a block that changes hands."""
        whole, node = node, unwrap(node)
        while isinstance(whole, c.Cast):
            ty = kind(whole.to_type.type, typedefs=self.typedefs, structs=self.structs, enums=self.enum_names)
            if ty != item + "*" and not {ty[:-1], item} <= {"i8", "u8"}:
                reject(whole, f"incompatible pointer cast to {ty}")
            whole = whole.expr
        if is_null(node):
            return "c_rt::HeapBuf::null()"
        zero = f"|| {default_expr('u8' if item == 'i8' else item)}"
        callee = called(node)
        if callee == "realloc" and len(call_args(node)) == 2:
            old, size = call_args(node)
            return f"{self.owned(old, item)}.resized({self._count(size, item)}, {zero})"
        if callee == "strdup" and cell(item) == "u8":
            p = self.pointer(call_args(node)[0])
            return f"c_rt::copied(&{p.base}[{p.index()}..])"
        if callee in ("malloc", "calloc"):
            return f"c_rt::HeapBuf::alloc({self._requested(node, item)}, {zero})"
        if callee in self.program.definitions and callee not in self.env and self.program.signatures[callee][0].endswith("*"):
            if self.program.result_mode(node, callee) != "own" or cell(self.program.signatures[callee][0][:-1]) != cell(item):
                reject(node, f"{callee} does not hand over a block of this type")
            return self._direct_call(node, callee, call_args(node))[0]
        if isinstance(node, (c.ID, c.StructRef)):
            value = self.expr(node)
            if isinstance(value, Pointer) and self._owns(node, value) and cell(value.item) == cell(item):
                self._need_writable(node, value.base)
                if isinstance(node, c.ID) and node.name in self.moving:
                    return f"{{ assert!({value.offset} <= 0, \"only the start of a block has an owner\"); {value.base}.take() }}"
                return f"{value.base}.take()"
        reject(node, "a heap-allocated pointer needs a block it can own here")

    def _owns(self, node, value):
        return value.offset == f"{value.base}.at()" or (isinstance(node, c.ID) and node.name in self.owners and value.base == f"buf_{node.name}")

    # -- declarations ----------------------------------------------------------------------------------------------

    def _values(self):
        def convert(node, ty):
            return self.convert(node, ty)
        convert.enums, convert.consts = self.enums, self.consts
        return convert

    def _initial(self, node, ty, count=None, dims=(), own=None):
        if count is None and is_struct(ty) and node is not None and not isinstance(node, c.InitList):
            return self.convert(node, ty)
        return initializer(node, ty, count, dims, self.structs, self._values(), own=own)

    def declare(self, node):
        name = node.name
        if not name or name in self.scopes[-1] or name in self.enums or set(node.storage) - {"static", "register", "auto"}:
            reject(node, "duplicate name or unsupported local storage")
        self.scopes[-1][name] = True
        self.arrays.pop(name, None)
        self.freed.discard(name)
        key = f"{self.definition.decl.name}.{name}"
        if "static" in node.storage and key in self.program.globals:
            self._bind_global(name, self.program.globals[key])
            return
        var = f"v_{name}"
        ty = kind(node.type, typedefs=self.typedefs, structs=self.structs, enums=self.enum_names)
        if ty == "()" or ty.endswith("**"):
            reject(node, "void variable" if ty == "()" else "multi-level pointers are not supported")
        if isinstance(node.type, c.ArrayDecl):
            ty, count, dims, _ = self.program.shape(node)
            self.arrays[name] = count * type_size(ty, self.structs)
            self.local_bytes += self.arrays[name]
            if self.local_bytes > 256 * 1024:
                reject(node, "local arrays exceed stack budget")
            if is_struct(ty) and struct_name(ty) in self.structs.handles:
                self._declare_nodes(node, var, ty, count)
                return
            self.line(f"let mut {var}: [{cell(ty)}; {count}] = {self._initial(node.init, ty, count, dims)};")
            self.env[name] = Pointer(var, "0isize", ty, dims=dims)
            self.writable.add(var)
        elif ty.endswith("*") and name in self.owners:
            item, base = ty[:-1], f"buf_{name}"
            self.env[name] = Pointer(base, var, item)
            self.writable.add(base)
            code = self.owned(node.init, item) if node.init is not None else "c_rt::HeapBuf::null()"
            self.line(f"let mut {base}: c_rt::HeapBuf<{cell(item)}> = {code};")
            self.line(f"let mut {var}: isize = {base}.at();")
        elif ty.endswith("*"):
            self.env[name] = Pointer("", var, ty[:-1], dims=row_dims(node.type, self.enums, self.consts))
            self.pointer_declarations[name] = len(self.output), self.indent
            needs_default = node.init is None and (id(node) in self._may_uninit or name in self.addressed)
            if needs_default:
                self.unset_variables.append(name)
                self.line(f"let mut {var}: isize = -1isize;")
            else:
                self.line(f"let mut {var}: isize;")
            if node.init is not None:
                self.set_pointer(name, self.expr(node.init), node)
        elif is_struct(ty) and struct_name(ty) in self.structs.handles and name in self.addressed:
            self._declare_nodes(node, var, ty, None)
        else:
            self.env[name] = Value(var, ty)
            if node.init is not None or is_struct(ty) or name in self.addressed:
                init = f" = {self._initial(node.init, ty)}"
            elif id(node) in self._may_uninit:
                self.unset_variables.append(name)
                init = f" = {default_expr(ty)}"
            else:
                init = ""
            self.line(f"let mut {var}: {rust_type(ty)}{init};")
            if "const" not in node.quals or is_handle(ty):
                self.writable.add(var)

    def _declare_nodes(self, node, var, ty, count):
        struct = struct_name(ty)
        self.line(f"let {var}: isize = heap_{struct}.alloc({count or 1}, || {rust_type(ty)}::default());")
        self.env[node.name] = Value(var, "h:" + struct) if count else Value(f"heap_{struct}[{var}]", ty)
        items = [node.init] if count is None else node.init.exprs if node.init is not None else []
        if count and len(items) == 1 and is_null(items[0]):
            items = []
        for i, item in enumerate(items):
            if item is not None:
                self.line(f"let node = {self._initial(item, ty)};")
                self.line(f"heap_{struct}[{var} + {i}] = node;")

    # -- assignment ------------------------------------------------------------------------------------------------

    def set_pointer(self, name, value, node):
        old = self.env[name]
        if not isinstance(value, Pointer) or name in self.arrays:
            reject(node, "unsupported pointer assignment")
        if cell(value.item) != cell(old.item) and value.base:
            reject(node, f"incompatible pointer assignment from {value.item}*")
        if value.static:
            if "[" in value.base and not value.base.startswith('b"') and name not in self.views and not name.startswith("*"):
                raise NeedsView(name)
        else:
            value = self._pinned(name, value, node)
        base, view = value.base or old.base, f"view_{name.lstrip('*')}"
        if value.base and value.static and not name.startswith("*") and value.base != view:
            if name not in self.views and (old.base not in ("", value.base) or not value.base.startswith(('b"', "table_", "buf_"))):
                raise NeedsView(name)
        if name in self.views and value.base and value.base != view:
            if not value.static or old.base not in ("", view):
                reject(node, "pointer reassigned across unrelated buffers")
            if not old.base:
                index, depth = self.pointer_declarations[name]
                self.output[index] += "\n" + "    " * depth + f"let mut {view}: &'static [{old.elem_rust()}] = &[];"
            self.line(f"{view} = &{value.base}[..];")
            base = view
        if old.base and base != old.base:
            reject(node, "pointer reassigned across unrelated buffers")
        if value.base and value.dims != old.dims:
            reject(node, "pointer to rows of another length")
        self.env[name] = replace(old, base=base, single=value.single or old.single, static=value.static or old.static)
        offset = value.offset
        if base == view and offset == f"c_rt::text_at({value.base})":
            offset = f"c_rt::text_at({view})"
        self.line(f"{old.offset} = {offset};")

    def _pinned(self, name, value, node):
        """The pointer with every index inside its buffer's place fixed now: the variables in it may change later."""
        base, out, at, count = value.base, "", 0, 0
        while base.isidentifier() is False and not base.startswith(('b"', "c_rt::")) and (start := base.find("[", at)) >= 0:
            depth, end = 1, start + 1
            while depth:
                depth += {"[": 1, "]": -1}.get(base[end], 0)
                end += 1
            index = base[start + 1:end - 1]
            wrapped = index.endswith(" as usize)")
            inner = index[1:-len(" as usize)")] if wrapped else index
            out += base[at:start]
            at = end
            pin = f"pin_{name}_{count}"
            count += 1
            if inner.isdigit() or inner == pin:
                out += f"[{index}]"
                continue
            if name not in self.pointer_declarations:
                reject(node, "pointer into an element chosen by a changing index")
            if (name, pin) not in self.replaced:
                self.replaced.add((name, pin))
                position, depth = self.pointer_declarations[name]
                self.output[position] += "\n" + "    " * depth + f"let mut {pin}: isize = -1isize;"
            self.line(f"{pin} = {inner};")
            out += f"[({pin} as usize)]" if wrapped else f"[{pin}]"
        value = replace(value, base=out + base[at:]) if count else value
        if (name, value.base) in self.replaced:
            reject(node, "pointer into a block that the loop replaces")
        return value

    def block_replaced(self, node, base):
        """``base`` is about to name another block: no pointer into the old one may be in use."""
        for name, entry in self.env.items():
            if isinstance(entry, Pointer) and name not in self.arrays and entry.base != name and self._borrowed(name):
                if entry.base == base:
                    reject(node, f"{name} points into the block that is replaced here")
                if self.loops:
                    self.replaced.add((name, base))

    def assign(self, node, left, op, right):
        if isinstance(right, c.Assignment):
            self.assign(right, right.lvalue, right.op, right.rvalue)
            right = right.lvalue
            if any(isinstance(n, c.FuncCall) or (isinstance(n, c.UnaryOp) and n.op.endswith(("++", "--"))) for n in walk(right)):
                reject(node, "complex chained assignment")
        if isinstance(left, c.ID) and left.name in self.env and self._borrowed(left.name):
            value = self.expr(right)
            if op != "=":
                value = self.binary(node, op[:-1], self.env[left.name], value)
            self.set_pointer(left.name, value, node)
            return
        if isinstance(left, c.ID) and left.name in self.owners and op != "=":
            entry = self.expr(left)
            self.line(f"{entry.offset} = {self.binary(node, op[:-1], entry, self.expr(right)).offset};")
            return
        value = None if op == "=" else self.expr(right)
        code = None
        if value is None:
            ty, own = self.target_type(left)
            code = self.owned(right, ty) if own else self.convert(right, ty)
        self._hoist = True
        target, ty, own = self.lvalue(left)
        self._hoist = False
        if value is not None:
            if own or ty == "text":
                reject(node, "arithmetic on a stored pointer")
            code = self.binary(node, op[:-1], self.stored(target, ty, left), value).cast(ty)
        if own and not is_null(right) and called(right) != "realloc":
            self.block_replaced(node, target)
        self.line(f"{target} = {self.in_memory(code, ty, left)};")
        if own and isinstance(left, c.ID) and left.name in self.owners:
            self.freed.discard(left.name)
            self.line(f"v_{left.name} = {target}.at();")

    def _borrowed(self, name):
        """A pointer variable that owns nothing: a buffer known to the translator and an offset."""
        entry = self.env[name]
        return isinstance(entry, Pointer) and name not in self.owners and name not in self.arrays and bool(
            re.fullmatch(r"v_\w+|\(\*v_\w+\)|0isize", entry.offset))

    def switch(self, node):
        if not isinstance(node.stmt, c.Compound):
            reject(node, "unstructured switch")

        # Flatten pycparser's nested Case/Default chains (pycparser nests fallthrough
        # labels inside the preceding Case.stmts) into ordered (patterns, body, is_default) sections.
        sections = []

        def _collect_sections(stmts, cur_pats, cur_default):
            idx = 0
            while idx < len(stmts):
                item = stmts[idx]
                if isinstance(item, (c.Case, c.Default)):
                    if isinstance(item, c.Case):
                        pat = str(const_int(item.expr, self.enums, self.consts))
                        is_def = False
                    else:
                        pat = "_"
                        is_def = True
                    pats = [*cur_pats, pat] if not is_def else ["_"]
                    is_d = cur_default or is_def
                    inner = list(item.stmts or [])
                    # Separate leading non-case body statements from any chained Case/Default tail
                    body = []
                    tail_idx = len(inner)
                    for k, sub in enumerate(inner):
                        if isinstance(sub, (c.Case, c.Default)):
                            tail_idx = k
                            break
                        if any(isinstance(n, (c.Case, c.Default)) for n in walk(sub)):
                            reject(sub, "unstructured nested case inside switch")
                        body.append(sub)
                    if not body and tail_idx < len(inner):
                        _collect_sections(inner[tail_idx:], pats, is_d)
                    else:
                        sections.append((pats, body, is_d))
                        if tail_idx < len(inner):
                            _collect_sections(inner[tail_idx:], [], False)
                    cur_pats, cur_default = [], False
                else:
                    if not sections:
                        reject(item, "switch requires constant integer, char or enum cases")
                    if any(isinstance(n, (c.Case, c.Default)) for n in walk(item)):
                        reject(item, "unstructured nested case inside switch")
                    sections[-1][1].append(item)
                idx += 1

        _collect_sections(node.stmt.block_items or [], [], False)

        # Preserve whether each section body was originally braced `{ ... }` so local
        # variables declared inside a case block stay block-scoped in state-dispatch mode.
        norm_sections = []
        for pats, body, is_def in sections:
            was_braced = len(body) == 1 and isinstance(body[0], c.Compound)
            while len(body) == 1 and isinstance(body[0], c.Compound):
                body = body[0].block_items or []
            norm_sections.append((pats, body, is_def, was_braced))

        # Check if simple `match` emission applies (no fallthrough, no inner breaks, default last/absent)
        default_indices = [i for i, (_, _, d, _) in enumerate(norm_sections) if d]
        if len(default_indices) > 1:
            reject(node, "multiple default labels in switch")
        default_last = not default_indices or default_indices[0] == len(norm_sections) - 1
        simple = default_last
        for _, body, _, _ in norm_sections:
            if not body or not isinstance(body[-1], (c.Break, c.Return)):
                simple = False
                break
            if any(isinstance(n, c.Break) for s in body[:-1] for n in walk(s)):
                simple = False
                break

        test = self.read(node.cond)
        if simple:
            self.line(f"match {test.code} {{")
            self.indent += 1
            for pats, body, is_def, _ in norm_sections:
                if isinstance(body[-1], c.Break):
                    body = body[:-1]
                pat_str = "_" if is_def else " | ".join(pats)
                self.line(pat_str + " => {")
                self.block(c.Compound(body))
                self.line("},")
            if not default_indices:
                self.line("_ => {},")
            self.indent -= 1
            self.line("}")
            return

        # Structured state-dispatch lowering for fallthrough, conditional break, and
        # non-trailing default (inspired by c2rust CFG structuring, 100% safe Rust).
        sid = self._switch_id
        self._switch_id += 1
        sw_label = f"switch_{sid}"
        target_var = f"__target_{sid}"
        fall_var = f"__fall_{sid}"
        self.line(f"'{sw_label}: {{")
        self.indent += 1
        self.line(f"let {target_var}: i32 = match {test.code} {{")
        self.indent += 1
        for i, (pats, _, is_def, _) in enumerate(norm_sections):
            if not is_def:
                self.line(f"{' | '.join(pats)} => {i},")
        fallback = default_indices[0] if default_indices else -1
        self.line(f"_ => {fallback},")
        self.indent -= 1
        self.line("};")
        self.line(f"let mut {fall_var}: bool = false;")
        self.break_targets.append(sw_label)
        try:
            for i, (_, body, _, was_braced) in enumerate(norm_sections):
                self.line(f"if {fall_var} || {target_var} == {i} {{")
                self.indent += 1
                self.line(f"{fall_var} = true;")
                if body:
                    if was_braced:
                        self.line("{")
                        self.block(c.Compound(body))
                        self.line("}")
                    else:
                        self.sequence(body)
                self.indent -= 1
                self.line("}")
        finally:
            self.break_targets.pop()
        self.indent -= 1
        self.line("}")

    def loop(self, node):
        saved = self.enter()
        self.line("{")
        self.indent += 1
        if getattr(node, "init", None):
            self.statement(node.init)
        endless = node.cond is None or isinstance(node, c.DoWhile) or (
            isinstance(node.cond, c.Constant) and node.cond.type == "int" and not is_null(node.cond))
        loop_label, label = f"loop_{len(self.loops)}", f"step_{len(self.loops)}"
        self.line(f"'{loop_label}: " + ("loop {" if endless else f"while {_unwrap_outer_parens(self.truth(node.cond))} {{"))
        self.indent += 1
        self.loops.append(label)
        self.break_targets.append(loop_label)
        self.line(f"'{label}: {{")
        self.block(node.stmt)
        self.line("}")
        self.break_targets.pop()
        self.loops.pop()
        if isinstance(node, c.For) and node.next:
            self.statement(node.next)
        if isinstance(node, c.DoWhile):
            self.line(f"if !{self.truth(node.cond)} {{ break; }}")
        self.indent -= 1
        self.line("}")
        self.indent -= 1
        self.line("}")
        self.leave(saved)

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
        elif isinstance(node, c.Return):
            self.line(self._return(node))
        elif isinstance(node, c.Compound):
            self.line("{")
            self.block(node)
            self.line("}")
        elif isinstance(node, (c.If, c.TernaryOp)):
            self.line(f"if {_unwrap_outer_parens(self.truth(node.cond))} {{")
            self.block(node.iftrue or c.EmptyStatement())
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
        elif isinstance(node, c.Break) and self.break_targets:
            self.line(f"break '{self.break_targets[-1]};")
        elif isinstance(node, c.Continue) and self.loops:
            self.line(f"break '{self.loops[-1]};")
        elif isinstance(node, c.Cast) and isinstance(node.to_type.type, c.TypeDecl) and getattr(node.to_type.type.type, "names", None) == ["void"]:
            if not isinstance(unwrap(node), c.ID):
                self._statement_inner(unwrap(node))
        elif isinstance(node, (c.FuncCall, c.BinaryOp, c.ID, c.UnaryOp, c.Constant, c.ArrayRef, c.StructRef)):
            if called(node) == "printf" and isinstance(node, c.FuncCall) and call_args(node) and "printf" not in self.signatures:
                simple = self._format_printf(node, call_args(node), 0)[0]
                if simple:
                    self.line(f"print!({simple});")
                    return
            value = self.expr(node)
            code = value.offset if isinstance(value, Pointer) else value.code
            self.line(f"{code};" if isinstance(node, c.FuncCall) and isinstance(value, Value) else f"let _ = {code};")
        elif not isinstance(node, c.EmptyStatement):
            reject(node, f"unsupported statement {type(node).__name__}")

    def _return(self, node):
        if (self.ret == "()") != (node.expr is None):
            reject(node, "return type mismatch")
        if node.expr is None:
            return "return;"
        if not self.ret.endswith("*"):
            return f"return {_unwrap_outer_parens(self.convert(node.expr, self.ret, moving=True))};"
        if is_null(node.expr):
            return f"return {_ANY_NULL};"
        inner = unwrap(node.expr)
        callee = called(inner)
        item = self.ret[:-1]
        if callee in ALLOCATORS or (isinstance(inner, c.ID) and inner.name in self.owners) or (
                callee in self.program.definitions and callee != self.key[0] and self.program.signatures[callee][0].endswith("*")
                and self.program.result_mode(inner, callee) == "own"):
            mode, code = "own", self.owned(node.expr, item)
        else:
            value = self.expr(node.expr)
            if not isinstance(value, Pointer) or not value.base:
                reject(node, "returned pointer has no known buffer")
            if cell(value.item) != cell(item) or value.dims:
                reject(node, "return type mismatch")
            if value.static:
                mode, code = "text", self.static_slice(value)
            else:
                for index, base in self.bases.items():
                    path = value.base[len(base):]
                    if value.base.startswith(base) and re.fullmatch(r"(\.\w+)*", path) and not value.single:
                        mode, code = ("into", index, path), value.offset
                        break
                else:
                    root = self._root_name(value.base)
                    if root.startswith("g_") and "[" not in value.base and not value.single:
                        mode, code = ("global", value.base), value.offset
                    else:
                        reject(node, "returned pointer leaves the function that knows its buffer")
        if self.mode not in (None, mode):
            reject(node, "function returns pointers into different buffers")
        self.mode = mode
        return f"return {code};"

    # -- the whole function ----------------------------------------------------------------------------------------

    def _parameter(self, index, arg, ty):
        """Bind one parameter and return its Rust declarations."""
        program, name = self.program, self.key[0]
        var, base = "v_" + arg.name, "buf_" + arg.name
        self.scopes[0][arg.name] = True
        self.arrays.pop(arg.name, None)
        if not ty.endswith("*"):
            self.env[arg.name] = Value(var, ty)
            self.writable.add(var)
            return [f"mut {var}: {rust_type(ty)}"]
        mutable = "mut " if index in program.writes[name] else ""
        cursor = ty.endswith("**")
        item = ty.rstrip("*")
        dims = () if cursor or not isinstance(arg.type, (c.ArrayDecl, c.PtrDecl)) else row_dims(arg.type, self.enums, self.consts)
        if "const" not in arg.quals:
            self.writable.add(base)
        self.bases[index] = base
        if cursor:
            self.env["*" + arg.name] = Pointer(base, f"(*{var})", item)
            return [f"{base}: &{mutable}[{cell(item)}]", f"{var}: &mut isize"]
        if index in program.owned[name]:
            self.env[arg.name] = Pointer(base, var, item)
            self.line(f"let mut {var}: isize = {base}.at();")
            return [f"mut {base}: c_rt::HeapBuf<{cell(item)}>"]
        partner = self.shared.get(index)
        if isinstance(partner, str):
            place = self._global_place(partner)
            self.bases[index] = place
            whole = place != partner
            self.env[arg.name] = Pointer(place, "0isize" if whole else var, item, dims=dims, single=whole)
            return [] if whole else [f"mut {var}: isize"]
        if partner is not None:
            base = self.bases[index] = self.bases[partner]
            self.env[arg.name] = Pointer(base, var, item, dims=dims)
            return [f"mut {var}: isize"]
        if index in self.shared.values():
            self.env[arg.name] = Pointer(base, var, item, dims=dims)
            group = {index} | {i for i, r in self.shared.items() if r == index}
            return [f"{base}: &{'mut ' if group & program.writes[name] else ''}[{cell(item)}]", f"mut {var}: isize"]
        if index in program.single[name]:
            self.bases[index] = f"(*{base})"
            self.env[arg.name] = Pointer(base, "0isize", item, single=True)
            return [f"{base}: &{mutable}{cell(item)}"]
        static = index in program.static[name]
        self.env[arg.name] = Pointer(base, var, item, dims=dims, static=static)
        self.line(f"let mut {var}: isize = 0;")
        life = "'static " if static else ""
        return [f"{base}: &{life}{mutable}[{cell(item)}]"]

    def _global_place(self, name):
        item = next(g for g in self.program.globals.values() if g.name == name)
        return name if item.array_len is not None or item.own else f"(*{name})"

    def emit(self):
        decl = self.definition.decl
        self.ret, types = self.signatures[decl.name]
        body = self.definition.body
        self.addressed = {n.expr.name for n in walk(body) if isinstance(n, c.UnaryOp) and n.op == "&" and isinstance(n.expr, c.ID)}
        self.moving = {n.expr.name for n in walk(body) if isinstance(n, c.UnaryOp) and n.op.endswith(("++", "--")) and isinstance(n.expr, c.ID)}
        self.moving |= {n.lvalue.name for n in walk(body) if isinstance(n, c.Assignment) and n.op != "=" and isinstance(n.lvalue, c.ID)}
        signature = []
        params = self.program.parameters[decl.name]
        if len({p.name for p in params}) != len(params) or not all(p.name for p in params):
            reject(decl, "expected distinct named parameters")
        for index, (arg, ty) in enumerate(zip(params, types)):
            signature += self._parameter(index, arg, ty)
        self.owners = self._owners()
        self._may_uninit = _may_be_read_uninitialized(body)
        self.sequence(body.block_items or [])
        if decl.name == "main":
            self.line("0")
        elif self.ret != "()" and not isinstance((body.block_items or [None])[-1], c.Return):
            self.line('panic!("function ended without returning a value");')
        label = self.program.label(self.key)
        ret = rust_type(self.ret)
        if self.ret.endswith("*"):
            if self.mode is None:
                reject(decl, "function returns no pointer but NULL")
            own = f"c_rt::HeapBuf<{cell(self.ret[:-1])}>"
            ret, null = {"own": (own, "c_rt::HeapBuf::null()"), "text": ("&'static [u8]", "&[]")}.get(self.mode, ("isize", "-1isize"))
            if self.mode == "text" and cell(self.ret[:-1]) != "u8":
                ret = f"&'static [{cell(self.ret[:-1])}]"
            self.output = [text.replace(_ANY_NULL, null) for text in self.output]
        state = "" if decl.name == "main" else f"\x01P{label}\x01"
        public = "" if "static" in decl.storage or decl.name == "main" else "pub "
        name = function_name(decl.name) + label[len(decl.name):]
        text = "\n".join([f"{public}fn {name}({', '.join(signature)}{state}) -> {ret} {{",
                          *(["\x01Mmain\x01"] if decl.name == "main" else []), *self.output, "}"])
        tags = re.findall(r"~(\d+)\x01|\x03(\d+)\x03", text)
        if len(tags) != len(set(tags)):
            reject(decl, "an expression with a side effect would be evaluated twice")
        text = re.sub(r"~\d+(?=\x01)|\x03\d+\x03", "", text)
        state_names = {g.name: g for g in self.program.globals.values()}
        heaps = {"heap_" + s for s in self.structs.handles}
        for word in set(re.findall(r"\b(?:g|heap)_\w+", text)):
            if word in state_names or word in heaps:
                self.used.add(word)
                if word in state_names and state_names[word].node:
                    self.used.add("heap_" + struct_name(state_names[word].ty))
        return text

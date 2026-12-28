"""Whole-program facts for the C to Rust emitter: shared state, ownership of blocks, and functions emitted on demand."""
import re
from dataclasses import dataclass

from pycparser import c_ast as c

from .types import (
    arguments,
    byte_string,
    cell,
    const_int,
    default_expr,
    filled,
    floating,
    function_name,
    integer,
    is_fn,
    is_float,
    is_handle,
    is_struct,
    kind,
    literal,
    prod,
    reject,
    rust_ident,
    rust_type,
    struct_name,
)

ALLOCATORS = ("malloc", "calloc", "realloc", "strdup")
_WRITES = {
    **dict.fromkeys(("memcpy", "memmove", "memset", "strcpy", "strncpy", "strcat", "strncat", "snprintf", "sprintf",
                     "free", "realloc", "qsort"), 0),
}


def walk(node):
    yield node
    for child in node:
        yield from walk(child)


def unwrap(node):
    while isinstance(node, c.Cast):
        node = node.expr
    return node


def called(node):
    """Name of the function a call names directly, else None."""
    node = unwrap(node) if node is not None else None
    return node.name.name if isinstance(node, c.FuncCall) and isinstance(node.name, c.ID) else None


def call_args(node):
    node = unwrap(node)
    return node.args.exprs if node.args else []


def is_null(node):
    node = unwrap(node)
    return (isinstance(node, c.ID) and node.name == "NULL") or (isinstance(node, c.Constant) and node.type == "int" and node.value == "0")


def root_id(node):
    """The variable whose memory (or itself) an lvalue or pointer expression reaches."""
    if isinstance(node, c.ID):
        return node.name
    if isinstance(node, c.Cast):
        return root_id(node.expr)
    if isinstance(node, c.UnaryOp) and node.op in ("&", "*", "p++", "p--", "++", "--"):
        return root_id(node.expr)
    if isinstance(node, c.BinaryOp) and node.op in ("+", "-"):
        return root_id(node.left)
    if isinstance(node, (c.ArrayRef, c.StructRef)):
        return root_id(node.name)
    return None


def direct_id(node):
    """The pointer variable an expression is, or is an offset from."""
    node = unwrap(node)
    if isinstance(node, c.ID):
        return node.name
    if isinstance(node, c.BinaryOp) and node.op in ("+", "-"):
        return direct_id(node.left)
    if isinstance(node, c.UnaryOp) and node.op in ("p++", "p--", "++", "--"):
        return direct_id(node.expr)
    return None


def replace_nodes(node, change):
    """Rewrite a syntax tree in place, innermost nodes first."""
    for slot in node.__slots__:
        if slot in ("coord", "__weakref__"):
            continue
        value = getattr(node, slot)
        if isinstance(value, c.Node):
            setattr(node, slot, replace_nodes(value, change))
        elif isinstance(value, list):
            setattr(node, slot, [replace_nodes(v, change) if isinstance(v, c.Node) else v for v in value])
    return change(node)


def initializer(node, ty, array_len, dims, structs, scalar, *, constant=False, own=None):
    """Rust expression for a C initializer. ``scalar(node, ty)`` converts one value."""
    if array_len is None:
        if own:
            if node is not None and not is_null(node):
                reject(node, "a pointer that owns its block starts as NULL in an initializer")
            return "c_rt::HeapBuf::null()"
        if is_struct(ty) and isinstance(node, c.InitList):
            sdef = structs[struct_name(ty)]
            values, at = {}, 0
            if len(node.exprs) == 1 and is_null(node.exprs[0]) and not constant:
                return f"{rust_ident(sdef.name)}::default()"
            for item in node.exprs:
                if isinstance(item, c.NamedInitializer):
                    if len(item.name) != 1 or not isinstance(item.name[0], c.ID) or sdef.field(item.name[0].name) is None:
                        reject(item, "unsupported designated initializer")
                    at = [f.name for f in sdef.fields].index(item.name[0].name)
                    item = item.expr
                if at >= len(sdef.fields):
                    reject(item, f"excess initializer for struct {sdef.name}")
                f = sdef.fields[at]
                if is_struct(f.ty) and is_null(item):
                    item = c.InitList([item], item.coord)
                if f.array_len is not None and is_null(item):
                    item = c.InitList([item], item.coord)
                values[f.name] = initializer(item, f.ty, f.array_len, f.dims, structs, scalar, constant=constant, own=f.own)
                at += 1
            body = ", ".join(f"{rust_ident(f.name)}: {values.get(f.name, f.default)}" for f in sdef.fields)
            return f"{rust_ident(sdef.name)} {{ {body} }}"
        return default_expr(ty) if node is None else scalar(node, ty)
    rust = cell(ty)
    if node is None:
        return filled(rust, array_len, ty)
    items = {}

    def place(node, at, dims):
        """Put a row's values at their positions."""
        if (
            isinstance(node, c.InitList)
            and len(node.exprs) == 1
            and isinstance(node.exprs[0], c.Constant)
            and node.exprs[0].type == "string"
            and ty in ("i8", "u8")
        ):
            node = node.exprs[0]
        if isinstance(node, c.Constant) and node.type == "string" and ty in ("i8", "u8"):
            raw = literal(node)
            if len(raw) > prod(dims):
                reject(node, "string initializer exceeds field length" if own is None else "string too long")
            items.update({at + i: f"{b}u8" for i, b in enumerate(raw)})
            return
        if not isinstance(node, c.InitList):
            reject(node, "array requires a brace or string initializer")
        step, i = prod(dims[1:]), 0
        for item in node.exprs:
            if isinstance(item, c.NamedInitializer):
                if len(item.name) != 1:
                    reject(item, "unsupported designated initializer")
                i = const_int(item.name[0], scalar.enums, scalar.consts)
                item = item.expr
            if i >= dims[0]:
                reject(item, "excess array initializer")
            if len(dims) > 1:
                if not isinstance(item, (c.InitList, c.Constant)) or (isinstance(item, c.Constant) and item.type != "string"):
                    if is_null(item) and len(node.exprs) == 1:
                        return
                    reject(item, "rows of an array need their own braces")
                place(item, at + i * step, dims[1:])
            else:
                items[at + i] = initializer(item, ty, None, (), structs, scalar, constant=constant) if is_struct(ty) else scalar(item, "u8" if ty == "i8" else ty)
            i += 1

    if is_struct(ty) and isinstance(node, c.InitList) and len(node.exprs) == 1 and is_null(node.exprs[0]):
        return filled(rust, array_len, ty)
    place(node, 0, (array_len // max(1, prod(dims)), *dims))
    if not items:
        return filled(rust, array_len, ty)
    zero = default_expr(rust if rust == "u8" else ty)
    used = max(items) + 1
    if constant or used == array_len or not structs.copies(ty):
        return "[" + ", ".join(items.get(i, zero) for i in range(array_len)) + "]"
    values = ", ".join(items.get(i, zero) for i in range(used))
    return f"{{ let mut data = {filled(rust, array_len, ty)}; data[..{used}].copy_from_slice(&[{values}]); data }}"


@dataclass(slots=True)
class Global:
    """A variable that outlives the calls: file-scope or ``static`` in a function. Functions get it as a parameter."""

    name: str
    ty: str
    array_len: int | None
    dims: tuple
    own: bool
    init: str
    node: bool = False   # lives in the heap of its struct, because pointers to it exist

    @property
    def rust(self):
        if self.node:
            return "isize"
        if self.own:
            return f"c_rt::HeapBuf<{cell(self.ty)}>"
        return cell(self.ty) if self.array_len is not None else rust_type(self.ty)

    @property
    def parameter(self):
        return f"&mut [{self.rust}]" if self.array_len is not None and not self.node else f"&mut {self.rust}"


class Program:
    def __init__(self, structs, typedefs, enums, enum_names, consts):
        self.structs, self.typedefs, self.enums, self.enum_names, self.consts = structs, typedefs, enums, enum_names, consts
        self.names = {"typedefs": typedefs, "structs": structs, "enums": enum_names}
        self.definitions, self.signatures, self.tables, self.globals = {}, {}, {}, {}
        self.done, self.order = {}, []
        self.pending_checks = []

    # -- constants -------------------------------------------------------------------------------------------------

    def constant(self, node, ty):
        """A compile-time value of a file-scope or ``static`` variable."""
        if ty == "text":
            if is_null(node):
                return "&[]"
            node = unwrap(node)
            if isinstance(node, c.Constant) and node.type == "string":
                return byte_string(literal(node))
            reject(node, "expected a string literal")
        if is_handle(ty) or is_fn(ty):
            if is_null(node):
                return default_expr(ty)
            node = node.expr if isinstance(node, c.UnaryOp) and node.op == "&" else node
            if is_fn(ty) and isinstance(node, c.ID) and node.name in self.signatures:
                if self.function_type(node, node.name) != ty:
                    reject(node, f"{node.name} does not have the expected signature")
                return f"Some({function_name(node.name)})"
            reject(node, "unsupported pointer initializer")
        if is_struct(ty) or ty.endswith("*"):
            reject(node, "unsupported constant initializer")
        if isinstance(node, c.Constant) and node.type in ("float", "double"):
            return floating(node).cast(ty)
        if is_float(ty):
            if isinstance(node, c.UnaryOp) and node.op == "-" and isinstance(node.expr, c.Constant):
                inner = floating(node.expr) if node.expr.type in ("float", "double") else integer(node.expr)
                return f"(-{inner.cast(ty)})"
            return f"({const_int(node, self.enums, self.consts)} as {ty})"
        value = const_int(node, self.enums, self.consts)
        if ty == "bool":
            return "true" if value else "false"
        bits, signed = int(ty[1:]), ty[0] == "i"
        value &= (1 << bits) - 1
        if signed and value >> (bits - 1):
            value -= 1 << bits
        return f"{value}{ty}" if value >= 0 else f"({value}{ty})"

    def _constants(self):
        def convert(node, ty):
            return self.constant(node, ty)
        convert.enums, convert.consts = self.enums, self.consts
        return convert

    def shape(self, decl):
        """Type, length, row lengths and ownership of a declared variable that is not a parameter."""
        ty = kind(decl.type, **self.names)
        if ty.endswith("**") or ty == "()":
            reject(decl, "multi-level pointers are not supported" if ty != "()" else "void variable")
        if isinstance(decl.type, c.ArrayDecl):
            item, dims, init = ty[:-1], None, decl.init
            from .types import row_dims
            dims = row_dims(decl.type, self.enums, self.consts)
            if decl.type.dim is not None:
                count = const_int(decl.type.dim, self.enums, self.consts)
            elif isinstance(init, c.Constant) and init.type == "string":
                count = len(literal(init)) + 1
            elif (
                isinstance(init, c.InitList)
                and len(init.exprs) == 1
                and isinstance(init.exprs[0], c.Constant)
                and init.exprs[0].type == "string"
                and item in ("i8", "u8")
            ):
                count = len(literal(init.exprs[0])) + 1
            elif isinstance(init, c.InitList) and not any(isinstance(e, c.NamedInitializer) for e in init.exprs):
                count = len(init.exprs)
            else:
                reject(decl, "array needs a constant length")
            if count <= 0:
                reject(decl, "array needs a positive length")
            return item, count * prod(dims), dims, False
        if ty == "i8*" and "const" in decl.type.type.quals:
            return "text", None, (), False
        if ty.endswith("*"):
            return ty[:-1], None, (), True
        return ty, None, (), False

    def add_global(self, key, decl, rust_name):
        if set(decl.storage) - {"static"}:
            reject(decl, "unsupported storage of a variable")
        ty, count, dims, own = self.shape(decl)
        node = is_struct(ty) and struct_name(ty) in self.structs.handles and not own
        if node:
            if decl.init is not None:
                reject(decl, "initialized nodes of a linked structure are not supported at file scope")
            init = f"heap_{struct_name(ty)}.alloc({count or 1}, || {rust_type(ty)}::default())"
        else:
            init = initializer(decl.init, ty, count, dims, self.structs, self._constants(), own=ty if own else None)
        self.globals[key] = Global("g_" + rust_name, ty, count, dims, own, init, node)

    def function_type(self, node, name):
        ret, params = self.signatures[name]
        if ret.endswith("*") or any(p.endswith("**") for p in params):
            reject(node, f"pointers to {name} are not supported: it returns or takes a pointer to a buffer")
        return self.structs.fn_type(ret, tuple(params))

    # -- analysis --------------------------------------------------------------------------------------------------

    def _distinct_names(self, defn):
        """Give a local that hides another name its own name, so that a pointer to the hidden one stays right."""
        taken = {*self.globals, *self.tables, *self.consts, *self.signatures}

        def fresh(name):
            new, n = name, 2
            while new in taken:
                new, n = f"{name}_{n}", n + 1
            taken.add(new)
            return new

        def visit(node, scope):
            if isinstance(node, c.ID):
                node.name = scope.get(node.name, node.name)
            elif isinstance(node, c.Decl):
                if node.name and not isinstance(node.type, (c.FuncDecl, c.Struct, c.Enum, c.Union)):
                    visit(node.type, scope)
                    old, node.name = node.name, fresh(node.name)
                    scope[old] = node.name
                    if node.init is not None:
                        visit(node.init, scope)
            elif isinstance(node, c.StructRef):
                visit(node.name, scope)
            elif isinstance(node, c.NamedInitializer):
                visit(node.expr, scope)
            else:
                inner = dict(scope) if isinstance(node, (c.Compound, c.For, c.While, c.DoWhile, c.If, c.Switch)) else scope
                for child in node:
                    visit(child, inner)

        scope = {}
        for param in arguments(defn.decl, **self.names):
            if param.name:
                old, param.name = param.name, fresh(param.name) if param.name not in scope else param.name
                scope[old] = param.name
        for item in defn.body.block_items or []:  # parameters and the outermost block share a scope
            if isinstance(item, c.Decl) and item.name in scope.values() and item.name in {p.name for p in arguments(defn.decl, **self.names)}:
                reject(item, "duplicate name or unsupported local storage")
            visit(item, scope)

    def analyze(self):
        self.parameters = {}
        for defn in self.definitions.values():
            self._distinct_names(defn)
        for name, defn in self.definitions.items():
            ret, raw = self.signatures[name]
            kinds = []
            params = arguments(defn.decl, **self.names)
            for param, ty in zip(params, raw):
                if ty.endswith("**") and param.name:
                    if any(isinstance(n, c.ArrayRef) and direct_id(n.name) == param.name for n in walk(defn.body)):
                        if ty != "i8**":
                            reject(param, "multi-level pointers are not supported")
                        ty = "text*"
                    else:
                        def cursor(node, wanted=param.name):
                            if isinstance(node, c.UnaryOp) and node.op == "*" and isinstance(node.expr, c.ID) and node.expr.name == wanted:
                                return c.ID("*" + wanted, node.coord)
                            return node
                        defn.body = replace_nodes(defn.body, cursor)
                kinds.append(ty)
            self.signatures[name] = ret, kinds
            self.parameters[name] = params
            for node in walk(defn.body):
                if isinstance(node, c.Decl) and "static" in node.storage:
                    if "const" in node.quals and isinstance(node.type, c.ArrayDecl) and node.init is not None:
                        continue
                    self.add_global(f"{name}.{node.name}", node, f"{name}__{node.name}")
        self.taken = {}
        for name, defn in self.definitions.items():
            named = {id(n.name) for n in walk(defn.body) if isinstance(n, c.FuncCall)}
            for node in walk(defn.body):
                if isinstance(node, c.ID) and node.name in self.definitions and id(node) not in named:
                    self.taken[node.name] = self.function_type(node, node.name)
        for name in self.table_functions:
            if name in self.definitions:
                self.taken[name] = self.function_type(self.definitions[name], name)
        own_fields = {f.name for s in self.structs.values() for f in s.fields if f.own}
        text_fields = {f.name for s in self.structs.values() for f in s.fields if f.ty == "text"}
        names = list(self.definitions)
        self.writes = {n: set() for n in names}
        self.indexed = {n: set() for n in names}
        self.owned = {n: set() for n in names}
        self.static = {n: set() for n in names}
        self.nulls = {n: set() for n in names}    # parameters that are compared with NULL or kept
        self.related = {n: set() for n in names}  # parameters that are compared with each other share a buffer
        while True:
            before = [{n: set(s) for n, s in group.items()} for group in (self.writes, self.indexed, self.owned, self.static, self.nulls)]
            for name in names:
                self._parameter_facts(name, own_fields, text_fields)
            for cls in set(self.taken.values()):
                members = [n for n, t in self.taken.items() if t == cls]
                for group in (self.writes, self.indexed, self.nulls):
                    union = set().union(*(group[n] for n in members))
                    for n in members:
                        group[n] |= union
            if before == [self.writes, self.indexed, self.owned, self.static, self.nulls]:
                break
        for name in self.taken:
            if self.owned[name] or self.static[name]:
                reject(self.definitions[name], f"pointers to {name} are not supported: it keeps one of its arguments")
        self.single = {
            n: {i for i, ty in enumerate(self.signatures[n][1]) if ty.endswith("*") and is_struct(ty[:-1]) and i not in self.indexed[n]}
            for n in names
        }
        self.uses = {n: {x.name for x in walk(d.body) if isinstance(x, c.ID)} for n, d in self.definitions.items()}
        self.replaces = {n for n, d in self.definitions.items() if any(
            isinstance(x, c.Assignment) and self._replaces_block(x, own_fields) for x in walk(d.body))}
        while True:
            before = {n: set(u) for n, u in self.uses.items()}
            for n, used in self.uses.items():
                for callee in [u for u in used if u in self.uses]:
                    used |= self.uses[callee]
            if before == self.uses:
                break
        self.replaces = {n for n, used in self.uses.items() if n in self.replaces or used & self.replaces}

    def _replaces_block(self, node, own_fields):
        """An assignment after which a field or global names another block, while the old one may live on."""
        left = node.lvalue
        target = isinstance(left, c.StructRef) and left.field.name in own_fields or (
            isinstance(left, c.ID) and left.name in self.globals and self.globals[left.name].own)
        return target and not is_null(node.rvalue) and called(node.rvalue) != "realloc"

    def _parameter_facts(self, name, own_fields, text_fields):
        body, kinds = self.definitions[name].body, self.signatures[name][1]
        reach = {}   # variable -> parameters whose memory it can point into
        same = {}    # variable -> parameters it is, or is an offset from
        for i, (param, ty) in enumerate(zip(self.parameters[name], kinds)):
            if ty.endswith("*"):
                for alias in (param.name, "*" + param.name if ty.endswith("**") else param.name):
                    reach[alias] = {i}
                    same[alias] = {i}
        if not reach:
            return
        nodes = list(walk(body))
        declared = {p.name for p in self.parameters[name]} | {n.name for n in nodes if isinstance(n, c.Decl)}
        grown = True
        while grown:
            grown = False
            for node in nodes:
                if isinstance(node, c.Decl) and node.init is not None:
                    target, value = node.name, node.init
                elif isinstance(node, c.Assignment) and node.op == "=" and isinstance(node.lvalue, c.ID):
                    target, value = node.lvalue.name, node.rvalue
                else:
                    continue
                inner = unwrap(value)
                roots = self._returned_roots(inner) if isinstance(inner, c.FuncCall) else [root_id(inner)]
                if isinstance(inner, c.TernaryOp):
                    roots = [root_id(inner.iftrue), root_id(inner.iffalse)]
                new = set().union(*(reach.get(r, set()) for r in roots))
                if not new <= reach.get(target, set()):
                    reach[target] = reach.get(target, set()) | new
                    grown = True
                new = same.get(direct_id(inner), set())
                if not new <= same.get(target, set()):
                    same[target] = same.get(target, set()) | new
                    grown = True

        def reached(node):
            return reach.get(root_id(node), set())

        def itself(node):
            return same.get(direct_id(node), set())

        writes, indexed, nulls = self.writes[name], self.indexed[name], self.nulls[name]
        for node in nodes:
            asked = [node.cond] if isinstance(node, (c.If, c.While, c.DoWhile, c.For, c.TernaryOp)) and node.cond else []
            if isinstance(node, c.UnaryOp) and node.op == "!" or isinstance(node, c.Return) and node.expr is not None:
                asked = [node.expr]
            elif isinstance(node, c.BinaryOp) and node.op in ("&&", "||", "==", "!=", "-", "<", ">", "<=", ">="):
                asked = [node.left, node.right]
            elif isinstance(node, c.Assignment) and not (isinstance(node.lvalue, c.ID) and node.lvalue.name in declared - set(self.globals)):
                asked = [node.rvalue]
            for item in asked:
                nulls |= itself(unwrap(item))
            if isinstance(node, c.Assignment):
                left, right = node.lvalue, unwrap(node.rvalue)
                if not isinstance(left, c.ID):
                    writes |= reached(left)
                elif node.op != "=" or left.name in {p.name for p in self.parameters[name]}:
                    indexed |= same.get(left.name, set())
                if isinstance(right, c.StructRef) and right.field.name in own_fields:
                    writes |= reached(right)
                stored = isinstance(left, c.StructRef) and left.field.name
                in_global = isinstance(left, c.ID) and left.name in self.globals and left.name not in reach
                if isinstance(right, c.ID):
                    if stored in own_fields or (in_global and self.globals[left.name].own):
                        self.owned[name] |= itself(right)
                    if stored in text_fields or (in_global and self.globals[left.name].ty == "text") or (
                            isinstance(left, c.ArrayRef) and self._holds_text(left, text_fields)):
                        self.static[name] |= itself(right)
                if called(right) == "realloc" and isinstance(left, c.ID):
                    self.owned[name] |= {i for i in itself(call_args(right)[0]) if self.parameters[name][i].name == left.name}
            elif isinstance(node, c.Decl) and node.init is not None:
                right = unwrap(node.init)
                if isinstance(right, c.StructRef) and right.field.name in own_fields:
                    writes |= reached(right)
            elif isinstance(node, c.ArrayRef):
                indexed |= itself(node.name) if direct_id(node.name) else set()
            elif isinstance(node, c.UnaryOp) and node.op in ("++", "--", "p++", "p--"):
                if isinstance(node.expr, c.ID):
                    indexed |= same.get(node.expr.name, set())
                else:
                    writes |= reached(node.expr)
            elif isinstance(node, c.BinaryOp) and node.op in ("+", "-", "<", ">", "<=", ">="):
                indexed |= itself(node.left) | itself(node.right)
                if node.op != "+":
                    self.related[name] |= {(i, j) for i in itself(node.left) for j in itself(node.right) if i != j}
            elif isinstance(node, c.FuncCall):
                callee, args = called(node), call_args(node)
                if callee in _WRITES and args:
                    writes |= reached(args[0])
                    if callee == "qsort":
                        indexed |= itself(args[0])
                    if callee in ("memcpy", "memmove"):
                        indexed |= itself(args[0]) | itself(args[1])
                    if callee == "free" and isinstance(unwrap(args[0]), c.ID):
                        self.owned[name] |= itself(args[0])
                elif callee and callee.endswith("_overflow") and len(args) == 3:
                    writes |= reached(args[2])
                through_pointer = callee is None or callee in declared or callee in self.globals or callee in self.tables
                targets = [callee] if callee in self.definitions else list(self.taken) if through_pointer else []
                for target in targets:
                    for i, arg in enumerate(args):
                        if i in self.writes[target]:
                            writes |= reached(arg)
                        if i in self.indexed[target]:
                            indexed |= itself(arg)
                        if i in self.nulls[target]:
                            nulls |= itself(arg)
                        if callee in self.definitions and isinstance(unwrap(arg), c.ID):
                            if i in self.owned[target]:
                                self.owned[name] |= itself(arg)
                            if i in self.static[target]:
                                self.static[name] |= itself(arg)
        self.owned[name] = {i for i in self.owned[name] if not kinds[i].endswith("**")}

    def _returned_roots(self, node):
        """Variables a returned pointer may point into, going by the types of the parameters."""
        callee, args = called(node), call_args(node)
        if callee not in self.definitions:
            return [] if callee in ALLOCATORS else [root_id(a) for a in (args[:1] if callee else args)]
        ret, kinds = self.signatures[callee]
        if not ret.endswith("*"):  # a node lives in its heap, not in what an argument points to
            return []
        const = "const" in getattr(getattr(self.definitions[callee].decl.type.type, "type", None), "quals", [])
        found = []
        for arg, param, ty in zip(args, self.parameters.get(callee) or arguments(self.definitions[callee].decl, **self.names), kinds):
            if ty.endswith("*") and ret.endswith("*") and not is_struct(ty.rstrip("*")):
                if ty.rstrip("*") != ret[:-1] or ("const" in param.type.type.quals if isinstance(param.type.type, c.TypeDecl) else False) > const:
                    continue
            found.append(root_id(arg))
        return found

    def _holds_text(self, node, text_fields):
        if isinstance(node.name, c.StructRef):
            return node.name.field.name in text_fields
        name = root_id(node)
        return name in self.globals and self.globals[name].ty == "text"

    # -- emission --------------------------------------------------------------------------------------------------

    def function(self, name, shared=()):
        """The emitted function; ``shared`` lists parameters that point into the same buffer as another one or a global."""
        key = name, shared
        if key not in self.done:
            from .lower import Function, NeedsView
            views, checks = set(), len(self.pending_checks)
            while True:
                self.done[key] = made = Function(self.definitions[name], self, shared, views)
                try:
                    made.text = made.emit()
                    break
                except NeedsView as need:  # the variable moves between strings: start again with a slice variable for it
                    if need.name in views:
                        raise AssertionError(need.name) from None
                    views.add(need.name)
                    del self.pending_checks[checks:]
            self.order.append(key)
        return self.done[key]

    def result_mode(self, node, name):
        """How a returned pointer reaches the caller: ``own``, ``text``, ``("into", parameter, path)`` or ``("global", place)``."""
        made = self.function(name)
        if made.mode is None:
            reject(node, f"cannot tell which buffer the pointer returned by {name} belongs to")
        return made.mode

    def finish(self):
        """State every function needs, itself or for what it calls, then the finished texts."""
        needs = {self.label(k): set(f.used) for k, f in self.done.items()}
        self.needs = needs
        calls = {self.label(k): set(f.calls) for k, f in self.done.items()}
        for name, cls in self.taken.items():
            calls.setdefault(cls, set()).add(self.label((name, ())))
            calls[self.label((name, ()))].add(cls)
            needs.setdefault(cls, set())
        for group in calls.values():
            for target in group:
                needs.setdefault(target, set())
        changed = True
        while changed:
            changed = False
            for name, group in calls.items():
                new = set().union(needs[name], *(needs[t] for t in group))
                if new != needs[name]:
                    needs[name], changed = new, True
        for node, target, roots in self.pending_checks:
            if clash := roots & needs[target]:
                reject(node, f"argument points into {sorted(clash)[0]}, which the called function uses itself")
        self.needs = needs
        by_name = {g.name: g for g in self.globals.values()}

        def parameter(item):
            return f"{item}: " + (by_name[item].parameter if item in by_name else f"&mut c_rt::Heap<{rust_ident(item[5:])}>")

        def fill(match):
            how, label = match.groups()
            extra = sorted(needs[label])
            if how == "P":
                parts = [parameter(x) for x in extra]
            elif how == "T":
                parts = [parameter(x).split(": ", 1)[1] for x in extra]
            elif how == "M":  # main owns the state
                lines = [f"    let mut own_{x} = c_rt::Heap::new();\n    let {x} = &mut own_{x};" for x in extra if x not in by_name]
                for x in (x for x in extra if x in by_name):
                    lines.append(f"    let mut own_{x}: {self.storage(by_name[x])} = {by_name[x].init};\n    let {x} = &mut own_{x};")
                return "".join(line + "\n" for line in lines)
            else:
                parts = [f"&mut *{x}" for x in extra]
            text = ", ".join(parts)
            return text if not text or match.string[match.start() - 1] == "(" else ", " + text

        marker = re.compile("\x01(.)([^\x01]+)\x01")
        self.fill = lambda text: marker.sub(fill, text)

    @staticmethod
    def storage(item):
        return f"[{item.rust}; {item.array_len}]" if item.array_len is not None and not item.node else item.rust

    @staticmethod
    def label(key):
        name, shared = key
        return name + "".join(f"__shared_{i}_{r}" for i, r in shared)

    def fn_aliases(self):
        lines = []
        for i, (ret, params) in enumerate(self.structs.fns):
            cls = f"fn#{i}"
            member = next((n for n, t in self.taken.items() if t == cls), None)
            parts = []
            for at, ty in enumerate(params):
                if ty.endswith("*"):
                    mutable = "mut " if member and at in self.writes[member] else ""
                    single = member and at in self.single[member]
                    parts.append(f"&{mutable}{cell(ty[:-1])}" if single else f"&{mutable}[{cell(ty[:-1])}]")
                else:
                    parts.append(rust_type(ty))
            extra = self.fill(f"(\x01T{cls}\x01")[1:] if cls in self.needs else ""
            text = ", ".join(filter(None, [", ".join(parts), extra]))
            lines.append(f"pub type Fn{i} = Option<fn({text}) -> {rust_type(ret)}>;")
        return lines

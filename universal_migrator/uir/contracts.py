"""Shared target constraints that cannot be recovered by syntax checks."""
from collections import defaultdict

from .closure import walk_ir
from . import nodes as ir


def validate_lowering(mod, target):
    if mod.source_lang in ("java", "csharp", "c", "cpp", "javascript", "typescript"):   # ``steps`` took the others apart
        for node in walk_ir(mod):
            if isinstance(node, ir.Intrinsic) and node.name in ("c_char_next", "c_char_peek") and target != "python":
                raise ValueError(f"unsupported pointer increment or read for {target}")
            if isinstance(node, ir.Intrinsic) and node.name in ("post_inc", "post_dec", "pre_inc", "pre_dec"):
                raise ValueError(f"unsupported {'postfix' if node.name[1] == 'o' else 'prefix'} side effect for {target}")
    if mod.source_lang not in ("python", "cpp"):
        return
    owners = {d.name for d in (*mod.structs, *mod.enums)}
    for node in walk_ir(mod):
        if mod.source_lang == "cpp":
            if isinstance(node, ir.StaticCall) and node.owner not in owners:
                raise ValueError(f"unresolved C++ qualified call: {node.owner}::{node.method}")
            continue
        if isinstance(node, ir.TryCatch):
            if node.catch_type and not node.kind_var and target not in ("python", "cpp"):
                raise ValueError(f"unsupported typed exception handler for {target}")
            if node.finally_body and target == "cpp":
                raise ValueError("C++ lowering cannot guarantee Python finally semantics")
        if isinstance(node, ir.Intrinsic):
            if node.name == "int_from_bytes" and target not in ("python", "cpp"):
                raise ValueError(f"unsupported int.from_bytes for {target}")
            if node.name == "round" and target != "python" and (
                len(node.args) != 1 or target not in ("cpp", "javascript", "typescript")
            ):
                raise ValueError(f"Python round requires ties-to-even semantics for {target}")
            if node.name in ("fdiv", "fmod_py") and target not in ("python", "cpp", "javascript", "typescript") and any(
                a.ty == ir.T_F64 for a in node.args
            ):
                raise ValueError(f"unsupported floating floor division or remainder for {target}")
        if isinstance(node, ir.AugAssign) and node.op == "//" and target != "python":
            if ir.T_F64 in (node.target.ty, node.value.ty):
                raise ValueError("unsupported floating floor division assignment")
        if target in ("cpp", "c", "java", "csharp", "rust") and isinstance(node, ir.Binary):
            if node.op in ("+", "-", "*") and isinstance(node.left, ir.Lit) and isinstance(node.right, ir.Lit):
                a, b = node.left.value, node.right.value
                if type(a) is int and type(b) is int:
                    result = a + b if node.op == "+" else a - b if node.op == "-" else a * b
                    if not -(1 << 63) <= result < (1 << 63):
                        raise ValueError("integer overflow: Python expression exceeds signed 64-bit range")


_MUTATIONS = frozenset({
    "list_push", "list_pop", "list_extend", "list_clear", "list_set", "list_sort",
    "list_reverse", "list_fill", "dict_set", "dict_del", "bytes_set", "bytes_append",
    "bytes_push", "bytes_fill", "bytes_copy",
})


def mutable_parameters(mod):
    """Propagate writes through direct calls without changing shared IR types."""
    writes = set()
    rebound = set()
    callers = defaultdict(set)
    functions = [("", fn) for fn in mod.functions]
    for struct in mod.structs:
        functions.extend((struct.name, fn) for fn in (*struct.methods, *struct.static_methods))
    for owner, fn in functions:
        name = f"{owner}.{fn.name}" if owner else fn.name
        params = {p.name: (name, i) for i, p in enumerate(fn.params)
                  if p.ty.kind in ("dict", "list", "bytes")}
        if not params:
            continue
        for node in walk_ir(fn.body):
            receiver = None
            if isinstance(node, ir.Intrinsic) and node.name in _MUTATIONS:
                receiver = node.args[0]
            elif isinstance(node, ir.MethodCall) and node.method == "pop" and node.receiver.ty.kind in ("dict", "list", "bytes"):
                receiver = node.receiver
            elif isinstance(node, (ir.Assign, ir.AugAssign)):
                if isinstance(node.target, ir.Index):
                    receiver = node.target.receiver
                elif isinstance(node.target, ir.Var) and node.target.name in params:
                    rebound.add(params[node.target.name])
            elif isinstance(node, (ir.Call, ir.MethodCall, ir.StaticCall)):
                if isinstance(node, ir.Call):
                    called = node.callee
                elif isinstance(node, ir.StaticCall):
                    called = f"{node.owner}.{node.method}"
                else:
                    recv = node.receiver
                    cls = owner if isinstance(recv, ir.Var) and recv.name == "self" else recv.ty.name
                    called = f"{cls}.{node.method}"
                for i, arg in enumerate(node.args):
                    if isinstance(arg, ir.Var) and arg.name in params:
                        callers[called, i].add(params[arg.name])
            if isinstance(receiver, ir.Var) and receiver.name in params:
                writes.add(params[receiver.name])
    pending = list(writes)
    while pending:
        for caller in callers[pending.pop()] - writes:
            writes.add(caller)
            pending.append(caller)
    if writes & rebound:
        raise ValueError("cannot preserve mutation and rebinding of a mutable parameter")
    return writes

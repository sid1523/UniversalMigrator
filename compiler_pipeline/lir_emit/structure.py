"""Reconstruct structured module/statement/expression trees purely from umig-lir-v1 JSON dicts."""
from __future__ import annotations

import re
from copy import deepcopy
from dataclasses import fields
from itertools import count
from typing import Any

from compiler_pipeline.lir import validate_lir_module
from universal_migrator.graph import dominator_tree
from universal_migrator.uir import nodes as ir
from universal_migrator.uir.closed import walk

_BINOP_TO_UIR = {
    'add': '+', 'sub': '-', 'mul': '*', 'div': '/', 'fdiv': '//', 'rem': '%',
    'pow': '**', 'and': '&', 'or': '|', 'xor': '^',
    'shl': '<<', 'shr': '>>', 'ushr': '>>>',
    'land': '&&', 'lor': '||', 'in': 'in', 'not_in': 'not_in',
}
_CMP_TO_UIR = {'eq': '==', 'ne': '!=', 'lt': '<', 'le': '<=', 'gt': '>', 'ge': '>='}
_MUTATION_TO_INTRINSIC = {
    'push': 'list_push',
    'pop': 'list_pop',
    'set': 'list_set',
    'clear': 'list_clear',
    'extend': 'list_extend',
    'sort': 'list_sort',
    'reverse': 'list_reverse',
    'dict_set': 'dict_set',
    'dict_del': 'dict_del',
}
_VAR_SSA_RE = re.compile(r'^[^:]+:(?:v|phi):(.+?)(?::\d+)?$')
_VAR_PHI_RE = re.compile(r'^[^:]+:phi:(.+)$')
_VAR_DEF_RE = re.compile(r'^[^:]+:v:(.+):\d+$')

_CHANGEABLE = frozenset({'list', 'dict', 'bytes', 'struct', 'any', 'set'})
_NOOP_OPS = frozenset(('drop', 'free', 'overflow_check', 'null_check', 'bounds_check', 'assume_nonnull', 'assume_null', 'end_borrow', 'escape'))
_PURE_FOLDABLE_OPS = frozenset(('const', 'copy', 'unary', 'binop', 'cmp', 'cast', 'select', 'move', 'borrow'))


def _sanitize_ssa_name(sid: str) -> str:
    return '_ssa_' + re.sub(r'[^A-Za-z0-9_]', '_', sid)


def _lir_type_to_uir(spec: dict[str, Any]) -> ir.UIRType:
    kind = spec['kind']
    if kind in ('ptr', 'ref'):
        return _lir_type_to_uir(spec['elem'])
    if kind == 'i8' or kind == 'i16':
        return ir.T_I32
    if kind == 'i128':
        return ir.T_I64
    if kind == 'u128':
        return ir.T_U64
    if kind == 'f32':
        return ir.T_F64
    if kind == 'list':
        params = spec.get('params') or [{'kind': 'any'}]
        return ir.t_list(_lir_type_to_uir(params[0]))
    if kind == 'dict':
        params = spec.get('params') or [{'kind': 'any'}, {'kind': 'any'}]
        k = _lir_type_to_uir(params[0])
        v = _lir_type_to_uir(params[1] if len(params) > 1 else {'kind': 'any'})
        return ir.t_dict(k, v)
    if kind == 'tuple':
        return ir.t_tuple(*(_lir_type_to_uir(p) for p in spec.get('params', ())))
    if kind == 'opt':
        inner = spec.get('params') or [{'kind': 'any'}]
        return ir.t_opt(_lir_type_to_uir(inner[0]))
    if kind == 'struct':
        return ir.t_struct(spec.get('name', ''))
    if kind == 'enum':
        return ir.t_enum(spec.get('name', ''))
    prim = {
        'i32': ir.T_I32, 'i64': ir.T_I64,
        'u8': ir.T_U8, 'u16': ir.T_U16, 'u32': ir.T_U32, 'u64': ir.T_U64,
        'f64': ir.T_F64, 'bool': ir.T_BOOL, 'char': ir.T_CHAR,
        'str': ir.T_STR, 'bytes': ir.T_BYTES, 'void': ir.T_VOID, 'any': ir.T_ANY,
    }
    return prim.get(kind, ir.T_ANY)


def _var_name_for_ssa(sid: str, param_map: dict[str, str]) -> str | None:
    if sid in param_map:
        return param_map[sid]
    m = _VAR_DEF_RE.match(sid)
    if m:
        return m.group(1)
    m = _VAR_PHI_RE.match(sid)
    if m:
        return m.group(1)
    return None


def _is_temp_var_name(name: str) -> bool:
    return name.startswith(('sc_', 'ter_', 'idx_'))


def _always_exits(stmts: list[ir.UIRStmt]) -> bool:
    if not stmts:
        return False
    last = stmts[-1]
    if isinstance(last, (ir.Return, ir.Throw, ir.Break, ir.Continue)):
        return True
    if isinstance(last, ir.If) and last.then_body and last.else_body:
        return _always_exits(last.then_body) and _always_exits(last.else_body)
    return False


def _drop_last_continue(body: list[ir.UIRStmt]) -> None:
    """Remove every ``continue`` that is the last thing a loop body does."""
    while body and isinstance(body[-1], ir.Continue):
        body.pop()
    if body and isinstance(body[-1], ir.If):
        last = body[-1]
        _drop_last_continue(last.then_body)
        _drop_last_continue(last.else_body)
        if not last.then_body and last.else_body:
            last.cond, last.then_body, last.else_body = ir.Unary('!', last.cond, ir.T_BOOL), last.else_body, []


def _before_continue(stmts: list[ir.UIRStmt], step: list[ir.UIRStmt]) -> list[ir.UIRStmt]:
    """Run ``step`` before every ``continue`` of the enclosing loop (not those of inner loops)."""
    out: list[ir.UIRStmt] = []
    for st in stmts:
        if isinstance(st, ir.Continue):
            out.extend(step)
        elif isinstance(st, ir.If):
            st = ir.If(st.cond, _before_continue(st.then_body, step), _before_continue(st.else_body, step))
        elif isinstance(st, ir.TryCatch):
            st = ir.TryCatch(_before_continue(st.try_body, step), st.catch_var, st.catch_type,
                             _before_continue(st.catch_body, step), _before_continue(st.finally_body, step))
        out.append(st)
    return out


def _reconstruct_function(
    fn: dict[str, Any],
    *,
    is_main: bool = False,
    target: str = '',
    changing: dict[str, set[int]] | None = None,
) -> tuple[ir.UIRFunc, set[str]]:
    """Reconstruct a structured UIRFunc from a single umig-lir-v1 function dict."""
    blocks = fn['blocks']
    entry = fn['entry']
    param_map: dict[str, str] = {}
    params: list[ir.UIRParam] = []
    param_names: set[str] = set()
    ref_params: set[str] = set()
    for p in fn['parameters']:
        pname = p['name']
        param_map[p['id']] = pname
        param_names.add(pname)
        pt = _lir_type_to_uir(p['type'])
        is_ref = bool(p.get('is_ref'))
        if is_ref:
            ref_params.add(pname)
        dflt = ir.Lit(pt, p['default']) if 'default' in p else None
        params.append(ir.UIRParam(pname, pt, default=dflt, is_ref=is_ref))

    # Build type table for all SSA values
    ssa_types: dict[str, ir.UIRType] = {p['id']: _lir_type_to_uir(p['type']) for p in fn['parameters']}
    for blk in blocks.values():
        for phi in blk['phis']:
            ssa_types[phi['id']] = _lir_type_to_uir(phi['type'])
        for inst in blk['instructions']:
            if inst['id'] is not None:
                ssa_types[inst['id']] = (ir.t_struct(inst['attrs']['struct']) if 'struct' in inst['attrs'] and 'symbol' in inst['attrs']
                                         else _lir_type_to_uir(inst['type']))

    # Map every SSA value ID to its source variable name (if it came from a named local/param)
    ssa_to_var: dict[str, str] = {}
    for sid in ssa_types:
        vn = _var_name_for_ssa(sid, param_map)
        if vn is not None:
            ssa_to_var[sid] = vn

    # Compute global use counts & cross-block usage for non-variable SSA temporaries
    use_count: dict[str, int] = {}
    def_block: dict[str, str] = {}
    used_outside_def_block: set[str] = set()
    for bname, blk in blocks.items():
        for phi in blk['phis']:
            def_block[phi['id']] = bname
        for inst in blk['instructions']:
            if inst['id'] is not None:
                def_block[inst['id']] = bname
    for bname, blk in blocks.items():
        for phi in blk['phis']:
            for pv in phi['inputs'].values():
                use_count[pv] = use_count.get(pv, 0) + 1
                used_outside_def_block.add(pv)
        for inst in blk['instructions']:
            if inst['op'] in _NOOP_OPS:
                continue
            for a in inst['args']:
                use_count[a] = use_count.get(a, 0) + 1
                if def_block.get(a) != bname:
                    used_outside_def_block.add(a)
        tv = blk['terminator'].get('value')
        if tv is not None:
            use_count[tv] = use_count.get(tv, 0) + 1
            if def_block.get(tv) != bname:
                used_outside_def_block.add(tv)

    # Identify phi nodes that need explicit predecessor assignments (including var phis whose
    # incoming SSA value was copy/constant-propagated by optimize_lir to a different id!).
    phi_assigns: dict[str, list[tuple[str, ir.UIRType, str]]] = {}
    for bname, blk in blocks.items():
        for phi in blk['phis']:
            pid = phi['id']
            pt = _lir_type_to_uir(phi['type'])
            if pid in ssa_to_var and not _is_temp_var_name(ssa_to_var[pid]):
                vn = ssa_to_var[pid]
                for pred_b, src_id in phi['inputs'].items():
                    if ssa_to_var.get(src_id) != vn:
                        phi_assigns.setdefault(pred_b, []).append((vn, pt, src_id))
                continue
            if ssa_to_var.get(pid, '').startswith(('sc_', 'ter_')):
                continue  # the value of a conditional expression, rebuilt by _eval_branch_expr
            target_name = _sanitize_ssa_name(pid)
            ssa_to_var[pid] = target_name
            for pred_b, src_id in phi['inputs'].items():
                phi_assigns.setdefault(pred_b, []).append((target_name, pt, src_id))

    # Dominators & post-dominators
    def _succs(b: str) -> tuple[str, ...]:
        t = blocks[b]['terminator']
        exc = t.get('exceptional_targets', [])
        return (*t['targets'], *exc) if exc else tuple(t['targets'])

    rpo, idom, _, tin, tout, _ = dominator_tree(
        entry, _succs, lambda b: blocks[b]['predecessors'], compute_df=False
    )

    def _dominates(a: str, b: str) -> bool:
        return a in tin and b in tin and tin[a] <= tin[b] <= tout[a]

    # Build post-dominator tree using a virtual EXIT node
    v_exit = '__EXIT__'
    exits = [b for b in blocks if not _succs(b)]
    rev_preds: dict[str, list[str]] = {b: list(_succs(b)) for b in blocks}
    for ex in exits:
        rev_preds[ex].append(v_exit)
    rev_preds[v_exit] = []
    rev_succs: dict[str, list[str]] = {b: list(blocks[b]['predecessors']) for b in blocks}
    rev_succs[v_exit] = list(exits)
    if exits:
        _, ipdom, _, _, _, _ = dominator_tree(
            v_exit,
            lambda b: rev_succs.get(b, ()),
            lambda b: rev_preds.get(b, ()),
            compute_df=False,
        )
    else:
        ipdom = {}

    # Detect loop headers (targets of back-edges where target dominates source)
    loop_headers: set[str] = set()
    for b in blocks:
        for s in _succs(b):
            if _dominates(s, b):
                loop_headers.add(s)

    # Blocks of each natural loop, to tell a loop's own test from an ``if`` that opens its body
    loop_blocks: dict[str, set[str]] = {h: {h} for h in loop_headers}
    for head, members in loop_blocks.items():
        todo = [p for p in blocks[head]['predecessors'] if _dominates(head, p)]
        while todo:
            b = todo.pop()
            if b not in members:
                members.add(b)
                todo.extend(blocks[b]['predecessors'])
    do_while_bodies = {
        blk['terminator']['attrs']['body_block'] for blk in blocks.values()
        if blk['terminator'].get('attrs', {}).get('do_while_entry')
    }

    def _expression_end(b: str) -> str:
        """The block that uses the value of the conditional expressions starting in ``b``."""
        while blocks[b]['terminator'].get('attrs', {}).get('join_block') in blocks and (
                blocks[b]['terminator']['attrs'].get('short_circuit') or blocks[b]['terminator']['attrs'].get('ternary')):
            b = blocks[b]['terminator']['attrs']['join_block']
        return b

    def _is_loop_test(head: str) -> bool:
        term = blocks[_expression_end(head)]['terminator']
        if head in do_while_bodies or term['kind'] != 'branch':
            return False
        inside = [t in loop_blocks[head] for t in term['targets']]
        return term.get('attrs', {}).get('loop_kind') in ('for_range', 'for_each', 'while') or inside == [True, False]

    declared: set[str] = set(param_names)
    seeded_consts: set[str] = set()
    expr_cache: dict[str, ir.UIRExpr] = {}
    block_locals: dict[str, ir.UIRExpr] = {}

    def _var_expr(name: str, ty: ir.UIRType) -> ir.Var:
        return ir.Var(name, ty)

    def _resolve_arg(sid: str) -> ir.UIRExpr:
        if sid in block_locals:
            return block_locals[sid]
        if sid in expr_cache:
            return expr_cache[sid]
        vn = ssa_to_var.get(sid)
        if vn is not None:
            return _var_expr(vn, ssa_types.get(sid, ir.T_ANY))
        return _var_expr(_sanitize_ssa_name(sid), ssa_types.get(sid, ir.T_ANY))

    def _emit_bind(name: str, ty: ir.UIRType, value: ir.UIRExpr, *, is_decl: bool = False, is_const: bool = False, had_init: bool = True) -> ir.UIRStmt:
        if name not in declared:
            declared.add(name)
            return ir.Decl(name, ty, value if had_init else None, is_const=is_const)
        if is_decl and name not in param_names:
            return ir.Assign(ir.Var(name, ty), value)
        return ir.Assign(ir.Var(name, ty), value)

    def _inst_to_expr(inst: dict[str, Any]) -> ir.UIRExpr | None:
        op = inst['op']
        ty = _lir_type_to_uir(inst['type'])
        args = [_resolve_arg(a) for a in inst['args']]
        attrs = inst['attrs']
        if op == 'const':
            if 'symbol' in attrs:
                return ir.Var(attrs['symbol'], ir.t_struct(attrs['struct']) if 'struct' in attrs else ty)
            if attrs.get('encoding') == 'bytes_hex':
                return ir.Lit(ty, bytes.fromhex(attrs.get('value', '')))
            return ir.Lit(ty, attrs.get('value'))
        if op in ('copy', 'move', 'borrow'):
            return args[0] if args else ir.Lit(ty, None)
        if op == 'unary':
            return ir.Unary(attrs['operator'], args[0], ty)
        if op == 'binop':
            bop = _BINOP_TO_UIR.get(attrs['operator'], attrs['operator'])
            return ir.Binary(bop, args[0], args[1], ty)
        if op == 'cmp':
            cop = _CMP_TO_UIR.get(attrs['operator'], attrs['operator'])
            return ir.Binary(cop, args[0], args[1], ty)
        if op == 'select':
            return ir.Ternary(args[0], args[1], args[2], ty)
        if op == 'cast':
            return ir.Cast(args[0], ty)
        if op == 'call':
            ck = attrs.get('call_kind', '')
            callee = attrs.get('callee', '')
            if ck == 'method' or (not ck and callee.startswith('.')):
                mname = attrs.get('method') or callee.lstrip('.')
                return ir.MethodCall(args[0], mname, args[1:], ty)
            if ck == 'static':
                owner = attrs.get('owner') or callee.partition('.')[0]
                mname = attrs.get('method') or callee.partition('.')[2]
                return ir.StaticCall(owner, mname, args, ty)
            return ir.Call(callee, args, ty)
        if op == 'intrinsic':
            iname = attrs.get('name', '')
            if iname == 'tuple_make':
                return ir.TupleLit(args, ty)
            if iname == 'java_integer_api':
                return ir.Intrinsic(
                    'java_integer_api',
                    [ir.Lit(ir.T_STR, attrs.get('api', '')), ir.Lit(ir.T_I32, int(attrs.get('width', 32))), *args],
                    ty,
                )
            return ir.Intrinsic(iname, args, ty)
        if op == 'alloc':
            ak = attrs.get('alloc_kind') or ty.kind
            if ak == 'list':
                elem_ty = _lir_type_to_uir(attrs['elem_type']) if 'elem_type' in attrs else (ty.params[0] if ty.params else ir.T_ANY)
                return ir.ListLit(elem_ty, args)
            if ak == 'dict':
                key_ty = _lir_type_to_uir(attrs['key_type']) if 'key_type' in attrs else (ty.params[0] if ty.params else ir.T_ANY)
                val_ty = _lir_type_to_uir(attrs['elem_type']) if 'elem_type' in attrs else (ty.params[1] if len(ty.params) > 1 else ir.T_ANY)
                pairs = [(args[i], args[i + 1]) for i in range(0, len(args) - 1, 2)]
                return ir.DictLit(key_ty, val_ty, pairs)
            if ak == 'struct':
                sname = attrs.get('struct_name') or ty.name
                named_keys = attrs.get('named_arg_keys', [])
                if named_keys:
                    n_pos = len(args) - len(named_keys)
                    pos_args = args[:n_pos]
                    named_args = dict(zip(named_keys, args[n_pos:]))
                else:
                    pos_args = args
                    named_args = {}
                return ir.NewStruct(sname, pos_args, named_args)
            return ir.ListLit(ir.T_ANY, args)
        if op == 'clone':
            if attrs.get('slice'):
                idx = 1
                start_e = None
                stop_e = None
                step_e = None
                if attrs.get('has_start') and idx < len(args):
                    start_e = args[idx]
                    idx += 1
                if attrs.get('has_stop') and idx < len(args):
                    stop_e = args[idx]
                    idx += 1
                if attrs.get('has_step') and idx < len(args):
                    step_e = args[idx]
                return ir.Slice(args[0], start_e, stop_e, step_e, ty)
            return ir.Intrinsic('list_copy', args[:1], ty)
        if op == 'load':
            if 'field' in attrs:
                return ir.FieldAccess(args[0], attrs['field'], ty)
            if len(args) == 2:
                return ir.Index(args[0], args[1], ty)
            return args[0] if args else ir.Lit(ty, None)
        if op == 'mutate_container':
            mut = attrs.get('mutation', '')
            iname = _MUTATION_TO_INTRINSIC.get(mut, mut)
            return ir.Intrinsic(iname, args, ty)
        return None

    def _handed_on(iid: str, insts: list[dict[str, Any]]) -> bool:
        """Whether a function gets this as a variable that it changes."""
        return any(inst['op'] == 'call' and any(i < len(inst['args']) and inst['args'][i] == iid for i in (changing or {}).get(inst['attrs'].get('callee', ''), ())) for inst in insts)

    def _used_in_place(iid: str, expr: ir.UIRExpr, insts: list[dict[str, Any]], at: int) -> bool:
        """Whether a row or a field that holds other values can be named again where it is used.

        In a temporary, C, C++ and Rust would hold a copy of it, and a write to the copy would be lost. The others share it."""
        if target not in ('c', 'cpp', 'rust'):
            return False
        users = [(j, inst) for j, inst in enumerate(insts) if iid in inst['args']]
        def base(inst):
            return inst['op'] in ('load', 'store', 'mutate_container') and inst['args'][0] == iid and iid not in inst['args'][1:]

        path, names = [expr], set()
        while path:
            node = path.pop()
            if isinstance(node, ir.Var):
                names.add(node.name)
            path += [v for v in vars(node).values() if isinstance(v, ir.UIRExpr)]
        quiet = iid not in used_outside_def_block and all(base(inst) or inst['op'] == 'call' for _, inst in users)
        for inst in insts[at + 1:users[-1][0]] if quiet else ():
            if ssa_to_var.get(inst['id']) in names and inst['op'] != 'const':
                quiet = False
            elif inst['op'] == 'intrinsic' and inst['attrs'].get('name', '').startswith(('post_', 'pre_', 'file_', 'stdin_', 'cli_', 'c_char_')):
                quiet = False
            elif inst['op'] in ('store', 'mutate_container') and not base(inst):
                quiet = False
            elif inst['op'] == 'call' and inst['attrs'].get('callee', '').startswith('_um_') and not (changing or {}).get(inst['attrs']['callee']):
                pass   # a helper that changes nothing
            elif inst['op'] not in _NOOP_OPS and inst['op'] not in ('overflow_check', 'bounds_check', 'const', 'binop', 'cmp', 'unary', 'cast', 'load', 'copy', 'intrinsic', 'store', 'mutate_container', 'select', 'alloc'):
                quiet = False
        if not quiet and any(
                (inst['op'] in ('store', 'mutate_container') and inst['args'][0] == iid)
                or (inst['op'] == 'call' and any(i < len(inst['args']) and inst['args'][i] == iid for i in (changing or {}).get(inst['attrs'].get('callee', ''), ())))
                for b in blocks.values() for inst in b['instructions']):
            raise ValueError(f"source uses constructs this engine does not model: a value inside another one that is changed while something else runs, which {target} would copy")
        return quiet

    def _sees_state(node: Any) -> bool:
        """Whether this expression looks into something that a call or a write can change."""
        stack = [node]
        while stack:
            item = stack.pop()
            if isinstance(item, ir.Intrinsic) and any(isinstance(a, ir.UIRExpr) and a.ty.kind in _CHANGEABLE for a in item.args):
                return True
            if isinstance(item, (list, tuple)):
                stack.extend(item)
            elif isinstance(item, ir.UIRExpr):
                stack.extend(vars(item).values())
        return False

    def _may_change(inst: dict[str, Any]) -> bool:
        if inst['op'] == 'call':
            callee = inst['attrs'].get('callee', '')
            return not callee.startswith('_um_') or callee.startswith('_um_rs_') or bool((changing or {}).get(callee))
        return inst['op'] in ('store', 'mutate_container')

    def _emit_block_instructions(bname: str, *, skip_tail_copy: bool = False, in_loop: bool = False) -> list[ir.UIRStmt]:
        blk = blocks[bname]
        stmts: list[ir.UIRStmt] = []
        insts = blk['instructions']
        limit = len(insts)
        # Skip trailing copy to sc_/ter_ temp inside short-circuit or ternary branches
        if skip_tail_copy and limit > 0 and insts[-1]['op'] in ('copy', 'const'):
            last_id = insts[-1]['id']
            if last_id and last_id in ssa_to_var and _is_temp_var_name(ssa_to_var[last_id]):
                limit -= 1
        pending: dict[str, tuple[ir.UIRType, ir.UIRExpr]] = {}   # written where it is used, further down
        for i in range(limit):
            inst = insts[i]
            op = inst['op']
            iid = inst['id']
            for used in inst['args']:
                pending.pop(used, None)
            if pending and _may_change(inst):   # what was read before must not see the change
                for held, (held_ty, held_expr) in pending.items():
                    stmts.append(_emit_bind(_sanitize_ssa_name(held), held_ty, held_expr))
                    block_locals[held] = _var_expr(_sanitize_ssa_name(held), held_ty)
                pending.clear()
            ty = _lir_type_to_uir(inst['type'])
            attrs = inst['attrs']
            if op in _NOOP_OPS:
                continue
            if op == 'print':
                pargs = [_resolve_arg(a) for a in inst['args']]
                stmts.append(ir.Print(
                    args=pargs,
                    newline=bool(attrs.get('newline', True)),
                    stderr=bool(attrs.get('stderr', False)),
                    sep=str(attrs.get('sep', ' ')),
                ))
                continue
            if op == 'store':
                sargs = [_resolve_arg(a) for a in inst['args']]
                if 'field' in attrs and len(sargs) >= 2:
                    stmts.append(ir.Assign(ir.FieldAccess(sargs[0], attrs['field'], sargs[1].ty if hasattr(sargs[1], 'ty') else ir.T_ANY), sargs[1]))
                elif len(sargs) == 3:
                    stmts.append(ir.Assign(ir.Index(sargs[0], sargs[1], sargs[2].ty if hasattr(sargs[2], 'ty') else ir.T_ANY), sargs[2]))
                elif len(sargs) == 2:
                    stmts.append(ir.Assign(sargs[0], sargs[1]))
                continue
            if op == 'intrinsic' and attrs.get('name') == 'switch_break':
                if in_loop:
                    stmts.append(ir.Break())
                continue
            expr = _inst_to_expr(inst)
            if expr is None:
                continue
            if iid is None:
                stmts.append(ir.ExprStmt(expr))
                continue
            vn = ssa_to_var.get(iid)
            if vn is not None:
                if _is_temp_var_name(vn) and not attrs.get('decl'):
                    expr_cache[iid] = expr
                    continue
                if attrs.get('seeded_const'):
                    seeded_consts.add(vn)
                    continue
                if is_main and vn in seeded_consts:
                    continue
                # Skip synthetic self-symbol binding emitted for external names/classes
                if op == 'const' and 'symbol' in attrs and attrs['symbol'] == vn:
                    continue
                if op == 'const' and not attrs.get('decl') and vn in param_names:
                    stmts.append(_emit_bind(vn, ty, expr))
                else:
                    stmts.append(_emit_bind(
                        vn, ty, expr,
                        is_decl=bool(attrs.get('decl')),
                        is_const=bool(attrs.get('is_const')),
                        had_init=bool(attrs.get('had_init', True)),
                    ))
                continue
            # Immutable literal constants inline directly (including across blocks such as ForRange stop/step)
            if op == 'const' and 'symbol' not in attrs and attrs.get('encoding') != 'bytes_hex':
                expr_cache[iid] = expr
                continue
            # Anonymous SSA temporary: inline if single-use in same block (including alloc/clone/intrinsic directly into var decl!)
            uses = use_count.get(iid, 0)
            is_next_copy = (
                i + 1 < limit
                and insts[i + 1]['op'] == 'copy'
                and insts[i + 1]['args'] == [iid]
                and insts[i + 1]['id'] in ssa_to_var
            )
            is_side_effect = op in ('call', 'mutate_container', 'load')
            is_inline_alloc = op in ('alloc', 'clone') and uses == 1 and iid not in used_outside_def_block and is_next_copy
            is_inline_intrinsic = op == 'intrinsic' and uses == 1 and iid not in used_outside_def_block and not attrs.get('name', '').startswith(('file_', 'stdin_', 'cli_exit', 'error_'))
            is_inline_postfix_load = (
                op == 'load' and uses == 1 and iid not in used_outside_def_block
                and i + 1 < limit
                and insts[i + 1]['op'] == 'intrinsic'
                and insts[i + 1]['attrs'].get('name') in ('post_inc', 'post_dec', 'c_char_next', 'c_char_peek')
                and iid in insts[i + 1]['args']
            )
            if op == 'load' and uses and (ty.kind in ('list', 'dict', 'struct', 'bytes') or _handed_on(iid, insts)) and _used_in_place(iid, expr, insts, i):
                block_locals[iid] = expr
            elif is_inline_alloc or is_inline_intrinsic or is_inline_postfix_load or (uses == 1 and iid not in used_outside_def_block and not is_side_effect and op not in ('alloc', 'clone')):
                block_locals[iid] = expr
                if not is_inline_alloc and not is_inline_postfix_load and ty.kind != 'void' and _sees_state(expr):
                    pending[iid] = (ty, expr)
            elif uses == 0 and op in _PURE_FOLDABLE_OPS:
                continue
            elif uses == 0:
                stmts.append(ir.ExprStmt(expr))
            else:
                tmp_name = _sanitize_ssa_name(iid)
                stmts.append(_emit_bind(tmp_name, ty, expr))
                block_locals[iid] = _var_expr(tmp_name, ty)
        # Emit phi assignments targeted from this predecessor block
        for tgt_name, pt, src_id in phi_assigns.get(bname, ()):
            stmts.append(_emit_bind(tgt_name, pt, _resolve_arg(src_id)))
        return stmts

    def _has_call(node: Any) -> bool:
        """Whether evaluating this expression can be observed."""
        stack = [node]
        while stack:
            item = stack.pop()
            if isinstance(item, (ir.Call, ir.MethodCall, ir.StaticCall, ir.NewStruct, ir.Intrinsic)):
                return True
            if isinstance(item, (list, tuple)):
                stack.extend(item)
            elif isinstance(item, ir.UIRExpr):
                stack.extend(vars(item).values())
        return False

    def _inline_prelude(stmts: list[ir.UIRStmt], value: ir.UIRExpr) -> tuple[list[ir.UIRStmt], ir.UIRExpr]:
        """Turn ``t = f(x); t`` and ``t = f(x); t > 0`` back into one expression."""
        if len(stmts) != 1 or not isinstance(stmts[0], ir.Decl) or stmts[0].init is None:
            return stmts, value
        name, init = stmts[0].name, stmts[0].init
        if isinstance(value, ir.Var) and value.name == name:
            declared.discard(name)   # the code may be written a second time, and then it does need a declaration
            return [], init
        if isinstance(value, ir.Binary) and value.op not in ('&&', '||'):
            sides = [value.left, value.right]
            hit = [isinstance(e, ir.Var) and e.name == name for e in sides]
            if sum(hit) == 1 and isinstance(sides[1 - hit.index(True)], (ir.Var, ir.Lit)):
                sides[hit.index(True)] = init
                declared.discard(name)
                return [], ir.Binary(value.op, sides[0], sides[1], value.ty)
        return stmts, value

    def _arm(start: str, join_b: str, res_var: str) -> tuple[list[ir.UIRStmt], ir.UIRExpr]:
        """The statements and the value of one arm of a conditional expression.

        The arm may hold further conditional expressions, so it can span many blocks.
        """
        stmts, last = _chain(start, tail=True)
        by_id = {inst['id']: inst for inst in blocks[last]['instructions']}
        source = None
        for phi in blocks[join_b]['phis'] if join_b in blocks else ():
            if _var_name_for_ssa(phi['id'], param_map) == res_var:
                source = phi['inputs'].get(last)
        if source is None and blocks[last]['instructions']:
            source = blocks[last]['instructions'][-1]['id']
        if source is None:
            raise ValueError(f'conditional expression without a value in block {last}')
        inst = by_id.get(source)
        name = ssa_to_var.get(source)
        if inst is not None and name is not None and _is_temp_var_name(name):
            if inst['op'] == 'copy':
                return stmts, _resolve_arg(inst['args'][0])
            if inst['op'] == 'const':
                return stmts, ir.Lit(_lir_type_to_uir(inst['type']), inst['attrs'].get('value'))
        return stmts, _resolve_arg(source)

    def _chain(start: str, *, tail: bool = False, in_loop: bool = False) -> tuple[list[ir.UIRStmt], str]:
        """Emit ``start`` and every conditional expression that begins there.

        Returns the statements and the block where the value of the last one is used.
        """
        stmts: list[ir.UIRStmt] = []
        cur = start
        while True:
            attrs = blocks[cur]['terminator'].get('attrs', {})
            if not (attrs.get('short_circuit') or attrs.get('ternary')):
                stmts.extend(_emit_block_instructions(cur, skip_tail_copy=tail, in_loop=in_loop))
                return stmts, cur
            stmts.extend(_emit_block_instructions(cur, in_loop=in_loop))
            more, value, join_b = _eval_branch_expr(cur)
            stmts.extend(more)
            stmts.extend(_store_result(attrs, value, join_b))
            cur = join_b

    def _store_result(attrs: dict[str, Any], value: ir.UIRExpr, join_b: str) -> list[ir.UIRStmt]:
        """Let the join block see the value; keep calls where they happened."""
        res_var = attrs.get('result_var', '')
        out: list[ir.UIRStmt] = []
        used_at_once = not blocks[join_b]['instructions'] and blocks[join_b]['terminator'].get('value') is not None
        if _has_call(value) and not used_at_once:
            name = _sanitize_ssa_name(res_var)
            out.append(_emit_bind(name, value.ty, value))
            value = _var_expr(name, value.ty)
        for phi in blocks[join_b]['phis']:
            if _var_name_for_ssa(phi['id'], param_map) == res_var:
                expr_cache[phi['id']] = value
        return out

    def _eval_branch_expr(bname: str) -> tuple[list[ir.UIRStmt], ir.UIRExpr, str]:
        """The short-circuit or ternary expression that starts at the end of ``bname``.

        When an arm needs statements of its own the result goes through a variable.
        """
        term = blocks[bname]['terminator']
        attrs = term['attrs']
        join_b, res_var = attrs['join_block'], attrs.get('result_var', '')
        cond = _resolve_arg(term['value'])
        name = _sanitize_ssa_name(res_var)
        if attrs.get('short_circuit'):
            sc_op = attrs['short_circuit']
            pre, right = _inline_prelude(*_arm(attrs['rhs_block'], join_b, res_var))
            short = blocks[attrs['short_block']]['instructions']
            res_ty = _lir_type_to_uir(short[0]['type']) if short else ir.T_BOOL
            if not pre:
                return [], ir.Binary(sc_op, cond, right, res_ty), join_b
            result = _var_expr(name, res_ty)
            test = result if sc_op == '&&' else ir.Unary('!', result, ir.T_BOOL)
            return [_emit_bind(name, res_ty, cond), ir.If(test, [*pre, ir.Assign(result, right)])], result, join_b
        yes_b, no_b = term['targets']
        pre_yes, then_e = _inline_prelude(*_arm(yes_b, join_b, res_var))
        pre_no, else_e = _inline_prelude(*_arm(no_b, join_b, res_var))
        res_ty = next((_lir_type_to_uir(phi['type']) for phi in blocks[join_b]['phis']
                       if _var_name_for_ssa(phi['id'], param_map) == res_var), then_e.ty)
        if not pre_yes and not pre_no:
            return [], ir.Ternary(cond, then_e, else_e, res_ty), join_b
        result = _var_expr(name, res_ty)
        declared.add(name)
        return [ir.Decl(name, res_ty, None), ir.If(cond, [*pre_yes, ir.Assign(result, then_e)], [*pre_no, ir.Assign(result, else_e)])], result, join_b

    open_loops: set[str] = set()

    def _walk(
        bname: str,
        stop_block: str | None,
        loop_ctx: tuple[str, str] | None,
        visited: set[str],
        entering: bool = False,
    ) -> list[ir.UIRStmt]:
        out: list[ir.UIRStmt] = []
        cur: str | None = bname
        while cur is not None and cur != stop_block:
            if cur not in blocks:
                return out
            if loop_ctx is not None:
                if cur == loop_ctx[0]:
                    out.append(ir.Break())
                    return out
                if cur == loop_ctx[1] and not entering:
                    out.append(ir.Continue())
                    return out
            entering = False
            if cur in visited:
                return out
            blk = blocks[cur]
            term = blk['terminator']
            attrs = term.get('attrs', {})
            tkind = term['kind']

            if cur in loop_headers and cur not in do_while_bodies and not _is_loop_test(cur) and cur not in open_loops:
                # An endless loop left by break or return: its body starts right at the header.
                exits_to = {t for b in loop_blocks[cur] for t in blocks[b]['terminator']['targets'] if t not in loop_blocks[cur]}
                done_b = ipdom.get(cur)
                while done_b in loop_blocks[cur]:
                    done_b = ipdom.get(done_b)
                if done_b in (None, v_exit):
                    done_b = next((t for t in exits_to if blocks[t]['predecessors'] and len(exits_to) == 1), '')
                open_loops.add(cur)
                inner = _walk(cur, None, (done_b, cur), set(visited), entering=True)
                open_loops.discard(cur)
                _drop_last_continue(inner)
                out.append(ir.While(ir.Lit(ir.T_BOOL, True), inner))
                if not done_b:
                    return out
                cur = done_b
                continue

            # Handle short-circuit / ternary diamond embedded before cur's value is consumed
            if (attrs.get('short_circuit') or attrs.get('ternary')) and cur in loop_headers and _is_loop_test(cur):
                # The loop's test is itself a conditional expression, evaluated on every turn.
                header_stmts, test_b = _chain(cur, in_loop=True)
                test = blocks[test_b]['terminator']
                body_b, done_b = test['targets']
                cond_e = _resolve_arg(test['value'])
                visited.update((cur, test_b))
                inner = _walk(body_b, cur, (done_b, cur), set(visited))
                _drop_last_continue(inner)
                if header_stmts:
                    out.append(ir.While(ir.Lit(ir.T_BOOL, True), [
                        *header_stmts, ir.If(ir.Unary('!', cond_e, ir.T_BOOL), [ir.Break()]), *inner]))
                else:
                    out.append(ir.While(cond_e, inner))
                cur = done_b
                continue
            if attrs.get('short_circuit') or attrs.get('ternary'):
                out.extend(_emit_block_instructions(cur, in_loop=loop_ctx is not None))
                more, value, join_b = _eval_branch_expr(cur)
                out.extend(more)
                out.extend(_store_result(attrs, value, join_b))
                cur = join_b
                continue

            # Handle ForRange / ForEach / While loop header
            if cur in loop_headers and tkind == 'branch' and _is_loop_test(cur):
                lk = attrs.get('loop_kind')
                body_b, done_b = term['targets']
                visited.add(cur)
                if lk == 'for_range':
                    step_b = attrs.get('step_block')
                    vname = attrs.get('var', '_i')
                    cmp_inst = blk['instructions'][-1] if blk['instructions'] else None
                    vty = _lir_type_to_uir(cmp_inst['type']) if cmp_inst else ir.T_I64
                    # Pull variable type from param/init copy
                    stop_e = _resolve_arg(cmp_inst['args'][1]) if (cmp_inst and len(cmp_inst['args']) >= 2) else ir.Lit(ir.T_I64, 0)
                    # Determine start from previous binding in `out`
                    start_e: ir.UIRExpr = ir.Lit(ir.T_I64, 0)
                    if out and isinstance(out[-1], (ir.Decl, ir.Assign)):
                        prev = out[-1]
                        if (isinstance(prev, ir.Decl) and prev.name == vname) or (
                            isinstance(prev, ir.Assign) and isinstance(prev.target, ir.Var) and prev.target.name == vname
                        ):
                            start_e = prev.init if isinstance(prev, ir.Decl) else prev.value
                            vty = prev.ty if isinstance(prev, ir.Decl) else prev.value.ty
                            out.pop()
                    # Determine step from step_b
                    step_e: ir.UIRExpr | None = ir.Lit(vty, 1)
                    if step_b and step_b in blocks:
                        for si in blocks[step_b]['instructions']:
                            if si['op'] == 'binop' and si['attrs'].get('operator') == 'add' and len(si['args']) == 2:
                                step_e = _resolve_arg(si['args'][1])
                                break
                    declared.add(vname)
                    inner = _walk(body_b, step_b or cur, (done_b, step_b or cur), set(visited))
                    _drop_last_continue(inner)
                    out.append(ir.ForRange(vname, vty, start_e, stop_e, step_e, inner, inclusive=bool(attrs.get('inclusive'))))
                    cur = done_b
                    continue
                if lk == 'for_each':
                    step_b = attrs.get('step_block')
                    vname = attrs.get('var', '_item')
                    idx_var = attrs.get('index_var')
                    # Emit header instructions quietly so expressions resolve
                    out.extend(_emit_block_instructions(cur, in_loop=loop_ctx is not None))
                    cond_e = _resolve_arg(term['value'])
                    inner = _walk(body_b, step_b or cur, (done_b, step_b or cur), set(visited))
                    # Extract loop step instructions for index update
                    step_stmts = _emit_block_instructions(step_b, in_loop=True) if (step_b and step_b in blocks) else []
                    _drop_last_continue(inner)
                    again = [ir.Assign(ir.Var(ss.name, ss.ty), ss.init) if isinstance(ss, ir.Decl) else ss for ss in step_stmts]
                    inner = _before_continue(inner, again)
                    step_decls = [ir.Decl(ss.name, ss.ty, None) for ss in step_stmts if isinstance(ss, ir.Decl)]
                    step_assigns = [ir.Assign(ir.Var(ss.name, ss.ty), ss.init) if isinstance(ss, ir.Decl) else ss for ss in step_stmts]
                    out.extend(step_decls)
                    out.append(ir.While(cond_e, inner if _always_exits(inner) else inner + step_assigns))
                    if idx_var:
                        declared.add(idx_var)
                    cur = done_b
                    continue
                # Natural while loop
                header_stmts = _emit_block_instructions(cur, in_loop=loop_ctx is not None)
                cond_e = _resolve_arg(term['value'])
                inner = _walk(body_b, cur, (done_b, cur), set(visited))
                _drop_last_continue(inner)
                if header_stmts:
                    out.append(ir.While(ir.Lit(ir.T_BOOL, True), [
                        *header_stmts,
                        ir.If(ir.Unary('!', cond_e, ir.T_BOOL), [ir.Break()]),
                        *inner,
                    ]))
                else:
                    out.append(ir.While(cond_e, inner))
                cur = done_b
                continue

            # Regular block body
            visited.add(cur)
            out.extend(_emit_block_instructions(cur, in_loop=loop_ctx is not None))

            if attrs.get('do_while_entry') and tkind == 'jump':
                dw_body = attrs['body_block']
                dw_cond_b = attrs['cond_block']
                dw_done = attrs['done_block']
                inner = _walk(dw_body, dw_cond_b, (dw_done, dw_cond_b), set(visited))
                if dw_cond_b in blocks:
                    cond_stmts, test_b = _chain(dw_cond_b, in_loop=True)
                    _drop_last_continue(inner)
                    body_stmts = list(inner)
                    inner.extend(cond_stmts)
                    dw_cond_e = _resolve_arg(blocks[test_b]['terminator']['value'])
                else:
                    dw_cond_e = ir.Lit(ir.T_BOOL, False)
                    body_stmts, cond_stmts = inner, []
                if _before_continue(inner, [ir.Break()]) == inner:
                    out.append(ir.DoWhile(inner, dw_cond_e))
                else:  # ``continue`` must still reach the test, which not every target language does
                    test_stmts = [*cond_stmts, ir.If(ir.Unary('!', dw_cond_e, ir.T_BOOL), [ir.Break()])]
                    out.append(ir.While(ir.Lit(ir.T_BOOL, True), [*_before_continue(body_stmts, test_stmts), *test_stmts]))
                cur = dw_done
                continue

            if attrs.get('try_catch') and tkind == 'jump':
                try_b = term['targets'][0]
                catch_b = term['exceptional_targets'][0]
                join_b = attrs['join_block']
                catch_type = attrs.get('catch_type')
                catch_var = attrs.get('catch_var')
                try_body = _walk(try_b, join_b, loop_ctx, set(visited))
                catch_body = _walk(catch_b, join_b, loop_ctx, set(visited))
                marks = {catch_var, (catch_type or "")[3:]} if (catch_type or "").startswith("um:") else {catch_var}
                while catch_body and ((isinstance(first := catch_body[0], ir.Decl) and first.name in marks and isinstance(first.init, ir.Lit) and first.init.value == (catch_type or "Exception"))
                                      or (isinstance(first, ir.Assign) and isinstance(first.target, ir.Var) and first.target.name in marks
                                      and isinstance(first.value, ir.Lit) and first.value.value == (catch_type or "Exception"))):
                    marks.discard(first.name if isinstance(first, ir.Decl) else first.target.name)
                    catch_body = catch_body[1:]   # it only stood for what the handler receives
                out.append(ir.TryCatch(try_body, catch_var, catch_type, catch_body, []))
                cur = join_b
                continue

            if tkind == 'return':
                val = _resolve_arg(term['value']) if term.get('value') is not None else None
                out.append(ir.Return(val))
                return out
            if tkind == 'throw':
                msg = _resolve_arg(term['value']) if term.get('value') is not None else ir.Lit(ir.T_STR, '')
                out.append(ir.Throw(attrs.get('exc_type', 'ValueError'), msg))
                return out
            if tkind == 'unreachable':
                return out
            if tkind == 'jump':
                nxt = term['targets'][0]
                if attrs.get('latch_of'):
                    if loop_ctx is not None:
                        out.append(ir.Continue())
                    return out
                if loop_ctx is not None and nxt == loop_ctx[1]:
                    out.append(ir.Continue())
                    return out
                if loop_ctx is not None and nxt == loop_ctx[0]:
                    out.append(ir.Break())
                    return out
                cur = nxt
                continue
            if tkind == 'branch':
                yes_b, no_b = term['targets']
                if attrs.get('loop_kind') == 'do_while':
                    cond_e = _resolve_arg(term['value'])
                    out.append(ir.If(cond_e, [ir.Continue()], [ir.Break()]))
                    return out
                cond_e = _resolve_arg(term['value'])
                join_b = ipdom.get(cur)
                if join_b == v_exit or join_b is None:
                    join_b = stop_block
                then_body = _walk(yes_b, join_b, loop_ctx, set(visited))
                else_body = _walk(no_b, join_b, loop_ctx, set(visited))
                out.append(ir.If(cond_e, then_body, else_body))
                if _always_exits(then_body) and _always_exits(else_body):
                    return out
                cur = join_b
                continue
        return out

    body = _walk(entry, None, None, set())
    # Drop trailing bare `return` from void functions (keeps emitted code idiomatic)
    ret_ty = _lir_type_to_uir(fn['return_type'])
    # and what follows a loop without an end, where there is nothing to return
    if (is_main or ret_ty == ir.T_VOID or (len(body) > 1 and isinstance(body[-2], ir.While) and isinstance(body[-2].cond, ir.Lit))) and body and isinstance(body[-1], ir.Return) and body[-1].value is None:
        body = body[:-1]

    ufn = ir.UIRFunc(
        name=fn['name'],
        params=params,
        return_ty=ret_ty,
        body=body,
        is_public=bool(fn.get('is_public', True)),
        is_static=bool(fn.get('is_static', False)),
        is_ctor=bool(fn.get('is_ctor', False)),
    )
    return ufn, seeded_consts


def scope_declarations(body: list[ir.UIRStmt], outside: set[str], target: str, checked: bool = False) -> None:
    """Declare each variable in every block that sets it: one block's declaration is not seen by the next.

    ``checked`` says that the source language itself makes sure a variable is set before it is read. One that several blocks
    set and later code reads is then declared first, with a value nothing sees.
    """
    types: dict[str, ir.UIRType] = {}
    for node in walk(body):
        if isinstance(node, ir.Decl):
            types.setdefault(node.name, node.ty)
        elif isinstance(node, ir.ForRange):   # a later loop may use its name for another variable
            types.setdefault(node.var, node.var_ty)

    zeros = {"bool": False, "str": "", "f64": 0.0, **dict.fromkeys(("i32", "i64", "u8", "u16", "u32", "u64"), 0)}
    early: dict[str, None] = {}

    def reads(node: Any, seen: set[str]) -> None:
        for x in walk(node):
            if isinstance(x, ir.Var) and x.name in types and x.name not in seen and x.name not in outside:
                if checked and types[x.name].kind in zeros:
                    early.setdefault(x.name)
                    continue
                raise ValueError(f"{x.name} is read outside the block that sets it, which {target} does not allow")

    def block(stmts: list[ir.UIRStmt], seen: set[str]) -> None:
        seen = set(seen)
        for i, st in enumerate(stmts):
            if isinstance(st, ir.Assign) and isinstance(st.target, ir.Var):
                reads(st.value, seen)
                name = st.target.name
                if name in types and name not in seen and name not in outside:
                    stmts[i] = ir.Decl(name, types[name], st.value)
                    seen.add(name)
                continue
            own = seen | {n for f in ("var", "index_var", "catch_var", "kind_var") if (n := getattr(st, f, None))}
            for f in fields(st):
                part = getattr(st, f.name)
                if f.name.endswith("body"):
                    block(part, own)
                elif f.name == "cases":
                    for case in part:
                        reads(case.values, seen)
                        block(case.body, own)
                else:
                    reads(part, seen)
            if isinstance(st, ir.Decl):
                seen.add(st.name)

    before = deepcopy(body) if checked else []
    block(body, set())
    if early:
        body[:] = before
        for name in early:
            for stmts in [body, *(v for n in walk(body) for v in vars(n).values() if isinstance(v, list))]:
                stmts[:] = [ir.Assign(ir.Var(st.name, st.ty), st.init) if isinstance(st, ir.Decl) and st.name == name and st.init is not None else st for st in stmts]
            body.insert(0, ir.Decl(name, types[name], ir.Lit(types[name], zeros[types[name].kind])))
        block(body, set())
    if target == "csharp":   # C# refuses a loop variable whose name the block around the loop declares, even later
        def rename(stmts: list[ir.UIRStmt], around: set[str]) -> None:
            around = around | {st.name for st in stmts if isinstance(st, ir.Decl)}
            for st in stmts:
                if isinstance(st, ir.ForRange) and st.var in around:
                    old, st.var = st.var, f"_um_{st.var}_{next(numbers)}"
                    for x in walk(st.body):
                        if isinstance(x, ir.Var) and x.name == old:
                            x.name = st.var
                for f in fields(st):
                    part = getattr(st, f.name)
                    if f.name.endswith("body"):
                        rename(part, around)
                    elif f.name == "cases":
                        for case in part:
                            rename(case.body, around)
        numbers = count(1)
        rename(body, set())


def lir_to_structured(lir_mod: dict[str, Any]) -> ir.UIRModule:
    """Reconstruct a complete UIRModule purely from a validated umig-lir-v1 JSON dict."""
    validate_lir_module(lir_mod)
    flags = lir_mod.get('module_flags', {})
    source_lang = lir_mod['source_contract']['language']
    target = (lir_mod.get('target_contract') or {}).get('language', '')
    mod = ir.UIRModule(
        name=lir_mod['name'],
        source_lang=source_lang,
        uses_cli=bool(flags.get('uses_cli')),
        uses_files=bool(flags.get('uses_files')),
        uses_math=bool(flags.get('uses_math')),
        uses_regex=bool(flags.get('uses_regex')),
        uses_json=bool(flags.get('uses_json')),
        source_files=list(flags.get('source_files', ())),
        resolutions=[dict(r) for r in flags.get('resolutions', ())],
        dispositions=[dict(d) for d in flags.get('dispositions', ())],
    )

    for en in lir_mod.get('enums', ()):
        mod.enums.append(ir.UIREnum(
            name=en['name'],
            variants=[(v[0], int(v[1])) for v in en['variants']],
            is_public=bool(en.get('is_public', True)),
        ))

    funcs = lir_mod['functions']
    changing = {name: {i for i, p in enumerate(spec['parameters']) if p.get('is_ref')} for name, spec in funcs.items()}   # what a function writes for its caller
    struct_methods_owned: set[str] = set()
    for sname, sspec in lir_mod.get('structs', {}).items():
        fields = []
        for f in sspec.get('fields', ()):
            uf = ir.UIRField(
                name=f['name'],
                ty=_lir_type_to_uir(f['type']),
                default=(ir.Lit(_lir_type_to_uir(f['type']), f['default']) if 'default' in f else None),
            )
            if isinstance(f.get('length'), int) and f['length'] > 0:
                uf.length = f['length']
            fields.append(uf)
        s_consts = [
            ir.UIRConst(
                name=c['name'],
                ty=_lir_type_to_uir(c['type']),
                value=ir.Lit(_lir_type_to_uir(c['type']), c.get('value')),
                is_public=bool(c.get('is_public', True)),
            )
            for c in sspec.get('constants', ())
        ]
        methods: list[ir.UIRFunc] = []
        static_methods: list[ir.UIRFunc] = []
        for mname in sspec.get('static_method_names', ()):
            fkey = f'{sname}.{mname}'
            if fkey in funcs:
                ufn, _ = _reconstruct_function(funcs[fkey], target=target, changing=changing)
                ufn.name = mname
                ufn.is_static = True
                static_methods.append(ufn)
                struct_methods_owned.add(fkey)
        for mname in sspec.get('method_names', ()):
            fkey = f'{sname}.{mname}'
            if fkey in funcs:
                ufn, _ = _reconstruct_function(funcs[fkey], target=target, changing=changing)
                ufn.name = mname
                methods.append(ufn)
                struct_methods_owned.add(fkey)
        mod.structs.append(ir.UIRStruct(
            name=sname,
            fields=fields,
            methods=methods,
            static_methods=static_methods,
            constants=s_consts,
            is_public=bool(sspec.get('is_public', True)),
            base=sspec.get('base'),
        ))

    seeded_const_names: set[str] = set()
    for fname, fspec in funcs.items():
        if fname in struct_methods_owned:
            continue
        if fname == '__main__':
            ufn, _ = _reconstruct_function(fspec, is_main=True, target=target, changing=changing)
            mod.main_body = ufn.body
            continue
        ufn, seeded = _reconstruct_function(fspec, target=target, changing=changing)
        seeded_const_names.update(seeded)
        mod.functions.append(ufn)

    # Reconstruct top-level constants (skip mutable ones already initialized in __main__)
    for c in lir_mod.get('constants', ()):
        ct = _lir_type_to_uir(c['type'])
        if 'ref' in c:
            mod.constants.append(ir.UIRConst(
                name=c['name'], ty=ct, value=ir.Var(c['ref'], ct),
                is_public=bool(c.get('is_public', True)),
            ))
            continue
        if 'value' in c:
            if mod.main_body and any(
                isinstance(s, (ir.Decl, ir.Assign)) and (
                    (isinstance(s, ir.Decl) and s.name == c['name'])
                    or (isinstance(s, ir.Assign) and isinstance(s.target, ir.Var) and s.target.name == c['name'])
                )
                for s in mod.main_body
            ):
                continue
            mod.constants.append(ir.UIRConst(
                name=c['name'], ty=ct, value=ir.Lit(ct, c['value']),
                is_public=bool(c.get('is_public', True)),
            ))

    return mod

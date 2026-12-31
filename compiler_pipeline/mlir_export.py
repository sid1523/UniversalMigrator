"""Experimental standard-dialect MLIR export for total scalar CFGs.
No proof of equivalence; requires mlir-opt for real verification/conversion.
"""
import shutil
import subprocess

import compiler_pipeline.native.semantic_core as core
from compiler_pipeline.intervals import analyze as analyze_intervals
from compiler_pipeline.intervals import type_bounds
from compiler_pipeline.mir import summarize


def _eval_bounds(node, var_bounds):
    full = type_bounds(node['type'])
    op = node['op']
    if op == 'literal':
        return node['value'], node['value']
    if op == 'parameter':
        return var_bounds.get(node['value'], full)
    if op == 'let':
        init, body = node['args']
        ib = _eval_bounds(init, var_bounds)
        return _eval_bounds(body, {**var_bounds, node['value']: ib})
    args = [_eval_bounds(a, var_bounds) for a in node['args']]
    if op in ('add', 'sub', 'mul'):
        lo, hi = core._range(op, *args)
        return (lo, hi) if full[0] <= lo <= hi <= full[1] else full
    if op in ('div', 'rem'):
        x, y = args
        if y[0] <= 0 <= y[1] or (full[0] < 0 and x[0] == full[0] and y[0] <= -1 <= y[1]):
            return full
        if op == 'div':
            vals = [core._raw('div', a, b) for a in x for b in y]
            return min(vals), max(vals)
        mag = min(max(map(abs, x)), max(map(abs, y)) - 1)
        return (-mag if x[0] < 0 else 0, mag if x[1] > 0 else 0)
    if op in core.CMP:
        return (0, 1)
    if op == 'cast':
        return args[0] if full[0] <= args[0][0] <= args[0][1] <= full[1] else full
    if op == 'select':
        return min(args[1][0], args[2][0]), max(args[1][1], args[2][1])
    if op == 'sequence':
        return args[1]
    return full


def _may_trap(node, profile):
    k, t = node['op'], node['type']
    if k in ('div', 'rem') or k in core.SHIFTS:
        return True
    if k in ('add', 'sub', 'mul'):
        mode = node['semantics']
        if mode is None:
            if profile['language'] == 'rust':
                mode = 'checked' if profile['rust_overflow_checks'] else 'wrapping'
            else:
                mode = 'wrapping' if t.startswith('u') or profile['signed_wrap'] else 'undefined'
        if mode != 'wrapping':
            return True
    return any(_may_trap(a, profile) for a in node['args'])


_FLIP_CMP = {'lt': 'ge', 'le': 'gt', 'gt': 'le', 'ge': 'lt', 'eq': 'ne', 'ne': 'eq'}
_SWAP_CMP = {'lt': 'gt', 'le': 'ge', 'gt': 'lt', 'ge': 'le', 'eq': 'eq', 'ne': 'ne'}


def _refine_bounds(cond, var_bounds, truth):
    """Narrow var_bounds for simple comparison conditions on select branches."""
    if not var_bounds:
        return var_bounds
    op = cond['op']
    if op == 'parameter' and cond['value'] in var_bounds:
        name = cond['value']
        lo, hi = var_bounds[name]
        if not truth:
            return {**var_bounds, name: (0, 0)}
        if lo == 0 and hi > 0:
            return {**var_bounds, name: (1, hi)}
        if hi == 0 and lo < 0:
            return {**var_bounds, name: (lo, -1)}
        return var_bounds
    eff = op if truth else _FLIP_CMP.get(op)
    if eff is None:
        return var_bounds
    left, right = cond['args']
    if left['op'] == 'parameter' and right['op'] == 'literal':
        name, val = left['value'], right['value']
    elif right['op'] == 'parameter' and left['op'] == 'literal':
        name, val = right['value'], left['value']
        eff = _SWAP_CMP[eff]
    else:
        return var_bounds
    if name not in var_bounds:
        return var_bounds
    lo, hi = var_bounds[name]
    if eff == 'lt':
        hi = min(hi, val - 1)
    elif eff == 'le':
        hi = min(hi, val)
    elif eff == 'gt':
        lo = max(lo, val + 1)
    elif eff == 'ge':
        lo = max(lo, val)
    elif eff == 'eq':
        lo, hi = max(lo, val), min(hi, val)
    elif eff == 'ne':
        if lo == val:
            lo = val + 1
        elif hi == val:
            hi = val - 1
    if lo > hi:
        return var_bounds
    return {**var_bounds, name: (lo, hi)}


def check_operation(e, profile, var_bounds=None):
    k, t = e['op'], e['type']
    bounds = var_bounds or {}
    if k in ('add','sub','mul'):
        mode = e['semantics']
        if mode is None:
            if profile['language'] == 'rust':
                mode = 'checked' if profile['rust_overflow_checks'] else 'wrapping'
            else:
                mode = 'wrapping' if t.startswith('u') or profile['signed_wrap'] else 'undefined'
        if mode != 'wrapping':
            if var_bounds is not None:
                lb = _eval_bounds(e['args'][0], bounds)
                rb = _eval_bounds(e['args'][1], bounds)
                lo, hi = core._range(k, lb, rb)
                full = type_bounds(t)
                if full[0] <= lo <= hi <= full[1]:
                    return
            raise ValueError('non-total arithmetic not supported in IR preview')
    elif k in ('div','rem'):
        numerator, divisor = e['args']
        full = type_bounds(t)
        if var_bounds is not None:
            nb = _eval_bounds(numerator, bounds)
            db = _eval_bounds(divisor, bounds)
            nonzero = db[1] < 0 or db[0] > 0
            min_safe = (not t.startswith('i')) or nb[0] > full[0] or not (db[0] <= -1 <= db[1])
            if nonzero and min_safe:
                return
        if (divisor['op'] != 'literal' or divisor['value'] == 0 or
            (t.startswith('i') and divisor['value'] == -1 and
             (numerator['op'] != 'literal' or numerator['value'] == full[0]))):
            raise ValueError('division is not proven total in IR preview')
    elif k in core.SHIFTS:
        operand, shift = e['args']
        width = int(t[1:])
        full = type_bounds(t)
        if var_bounds is not None:
            ob = _eval_bounds(operand, bounds)
            sb = _eval_bounds(shift, bounds)
            if 0 <= sb[0] <= sb[1] < width:
                if not t.startswith('i') or profile['language'] == 'rust':
                    return
                if ob[0] >= 0 and (k != 'shl' or (ob[1] << sb[1]) <= full[1]):
                    return
        if shift['op'] != 'literal' or not 0 <= shift['value'] < width:
            raise ValueError('shift count is not proven total in IR preview')
        if t.startswith('i') and profile['language'] != 'rust' and (
            operand['op'] != 'literal' or operand['value'] < 0 or
            (k == 'shl' and operand['value'] << shift['value'] > full[1])):
            raise ValueError('signed shift is not proven portable in IR preview')
    elif k == 'cast':
        source = _eval_bounds(e['args'][0], bounds) if var_bounds is not None else type_bounds(e['args'][0]['type'])
        target = type_bounds(t)
        if profile['language']=='c' and t.startswith('i') and not (target[0] <= source[0] <= source[1] <= target[1]):
            raise ValueError('implementation-defined signed cast')


def export(program, *, use_intervals=True):
    report = summarize(program)
    lines = ['module {']
    for name, f in report['functions'].items():
        profile = f['profile']
        interval_info = analyze_intervals(f, _validate=False) if use_intervals else {}
        ssa_ranges = interval_info.get('ranges', {}) if interval_info.get('status') == 'FIXPOINT' else {}
        def typ(t): return 'i' + t[1:]
        symbols = {}
        counter = 0
        block_counter = 0
        def fresh():
            nonlocal counter
            counter += 1
            return '%v' + str(counter)
        def fresh_block(prefix):
            nonlocal block_counter
            block_counter += 1
            return f'{prefix}_{block_counter}'
        for p in f['parameters']: symbols[p] = fresh()
        for b in f['blocks'].values():
            for op in b['phis'] + b['operations']: symbols[op['id']] = fresh()
        args = ', '.join(f'{symbols[p]}: {typ(t)}' for p,t in f['parameters'].items())
        lines.append(f'  func.func @{name}({args}) -> {typ(f["return_type"])} {{')
        def put(line): lines.append('    ' + line)
        def expr(e, env, var_bounds, dest=None, *, profile=profile):
            check_operation(e, profile, var_bounds if use_intervals else None)
            k, t = e['op'], e['type']; mt = typ(t)
            if k == 'parameter':
                value = env[e['value']]
                if dest is None: return value
                # SSA copy expressed as add of zero for signless bitvectors.
                zero = fresh(); put(f'{zero} = arith.constant 0 : {mt}')
                put(f'{dest} = arith.addi {value}, {zero} : {mt}')
                return dest
            out = dest or fresh()
            if k == 'literal':
                # Print signed two's-complement literal for signless integer attributes.
                width = int(t[1:]); v = e['value'] % (1 << width)
                if v >= 1 << (width-1): v -= 1 << width
                put(f'{out} = arith.constant {v} : {mt}')
                return out
            if k == 'let':
                initializer,body=e['args']
                init_val = expr(initializer, env, var_bounds)
                init_b = _eval_bounds(initializer, var_bounds)
                return expr(body, {**env, e['value']: init_val}, {**var_bounds, e['value']: init_b}, dest)
            if k == 'select' and (_may_trap(e['args'][1], profile) or _may_trap(e['args'][2], profile)):
                cond_val = expr(e['args'][0], env, var_bounds)
                yes_bounds = _refine_bounds(e['args'][0], var_bounds, True)
                no_bounds = _refine_bounds(e['args'][0], var_bounds, False)
                at = typ(e['args'][0]['type']); zero, cond = fresh(), fresh()
                yes_lbl, no_lbl, join_lbl = fresh_block('sel_yes'), fresh_block('sel_no'), fresh_block('sel_join')
                put(f'{zero} = arith.constant 0 : {at}')
                put(f'{cond} = arith.cmpi ne, {cond_val}, {zero} : {at}')
                put(f'cf.cond_br {cond}, ^{yes_lbl}, ^{no_lbl}')
                lines.append(f'  ^{yes_lbl}:')
                yes_val = expr(e['args'][1], env, yes_bounds)
                put(f'cf.br ^{join_lbl}({yes_val} : {mt})')
                lines.append(f'  ^{no_lbl}:')
                no_val = expr(e['args'][2], env, no_bounds)
                put(f'cf.br ^{join_lbl}({no_val} : {mt})')
                lines.append(f'  ^{join_lbl}({out}: {mt}):')
                return out
            a = [expr(x, env, var_bounds) for x in e['args']]
            if k in ('add','sub','mul'):
                put(f'{out} = arith.{k}i {a[0]}, {a[1]} : {mt}')
            elif k in ('and','or','xor'):
                put(f'{out} = arith.{k}i {a[0]}, {a[1]} : {mt}')
            elif k in ('div','rem'):
                suffix = 'si' if t.startswith('i') else 'ui'
                put(f'{out} = arith.{k}{suffix} {a[0]}, {a[1]} : {mt}')
            elif k in core.SHIFTS:
                shift = e['args'][1]
                right = a[1]
                sw, w = int(shift['type'][1:]), int(t[1:])
                if sw != w:
                    if shift['op'] == 'literal':
                        right = fresh(); put(f'{right} = arith.constant {shift["value"]} : {mt}')
                    else:
                        inst = 'trunci' if sw > w else 'extui'
                        right = fresh(); put(f'{right} = arith.{inst} {a[1]} : {typ(shift["type"])} to {mt}')
                op = 'shli' if k == 'shl' else 'shrsi' if t.startswith('i') else 'shrui'
                put(f'{out} = arith.{op} {a[0]}, {right} : {mt}')
            elif k in core.CMP:
                at = e['args'][0]['type']; cmp = k if k in ('eq','ne') else ('s' if at.startswith('i') else 'u')+k
                condition = fresh(); put(f'{condition} = arith.cmpi {cmp}, {a[0]}, {a[1]} : {typ(at)}')
                put(f'{out} = arith.extui {condition} : i1 to {mt}')
            elif k == 'cast':
                at = e['args'][0]['type']; aw, w = int(at[1:]), int(t[1:])
                if aw == w:
                    zero = fresh(); put(f'{zero} = arith.constant 0 : {mt}')
                    put(f'{out} = arith.addi {a[0]}, {zero} : {mt}')
                else:
                    inst = 'trunci' if aw > w else 'extsi' if at.startswith('i') else 'extui'
                    put(f'{out} = arith.{inst} {a[0]} : {typ(at)} to {mt}')
            elif k == 'select':
                at = typ(e['args'][0]['type']); zero, cond = fresh(), fresh()
                put(f'{zero} = arith.constant 0 : {at}')
                put(f'{cond} = arith.cmpi ne, {a[0]}, {zero} : {at}')
                put(f'{out} = arith.select {cond}, {a[1]}, {a[2]} : {mt}')
            elif k == 'sequence':
                zero = fresh(); put(f'{zero} = arith.constant 0 : {mt}')
                put(f'{out} = arith.addi {a[1]}, {zero} : {mt}')
            else:
                raise ValueError('unsupported MLIR expression: ' + k)
            return out
        def value(v, env, var_bounds, dest=None):
            env = dict(env)
            var_bounds = dict(var_bounds)
            for call in v['calls']:
                callee = report['functions'].get(call['symbol'])
                types = [arg['core']['type'] for arg in call['args']]
                if (callee is None or call['type'] != callee['return_type']
                        or types != list(callee['parameters'].values())):
                    raise ValueError('unresolved MLIR call: ' + call['symbol'])
                args = ', '.join(value(arg, env, var_bounds) for arg in call['args'])
                operands = ', '.join(map(typ, types))
                result = fresh()
                put(f'{result} = func.call @{call["symbol"]}({args}) : ({operands}) -> {typ(call["type"])}')
                env[call['slot']] = result
                var_bounds[call['slot']] = type_bounds(call['type'])
            return expr(v['core'], env, var_bounds, dest)
        def operation(op, dest=None, *, symbols=symbols, ssa_ranges=ssa_ranges):
            env = {n: symbols[x] for n, x in op['uses'].items()}
            var_bounds = {n: tuple(ssa_ranges[x]) for n, x in op['uses'].items() if x in ssa_ranges}
            return value(op['expression'], env, var_bounds, dest)
        def successor(current, target, *, f=f, symbols=symbols):
            phis = f['blocks'][target]['phis']
            if not phis: return '^' + target
            vals = ', '.join(symbols[p['inputs'][current]] for p in phis)
            types = ', '.join(typ(p['type']) for p in phis)
            return f'^{target}({vals} : {types})'
        for label, b in f['blocks'].items():
            if label != f['entry']:
                params = ', '.join(f'{symbols[p["id"]]}: {typ(p["type"])}' for p in b['phis'])
                lines.append(f'  ^{label}' + (f'({params})' if params else '') + ':')
            for op in b['operations']: operation(op, symbols[op['id']])
            term = b['terminator']; kind = term['kind']
            if kind == 'return': put(f'func.return {operation(term)} : {typ(f["return_type"])}')
            elif kind == 'jump': put('cf.br ' + successor(label,term['targets'][0]))
            elif kind == 'branch':
                cond = operation(term); ct = typ(term['expression']['core']['type']); zero, bit = fresh(), fresh()
                put(f'{zero} = arith.constant 0 : {ct}')
                put(f'{bit} = arith.cmpi ne, {cond}, {zero} : {ct}')
                put(f'cf.cond_br {bit}, ' + ', '.join(successor(label,t) for t in term['targets']))
            else: raise ValueError('unterminated function')
        lines.append('  }')
    return '\n'.join(lines + ['}', ''])


def validate_and_convert(text, *, timeout=30):
    tool = shutil.which('mlir-opt')
    if not tool:
        return {'status':'UNAVAILABLE','reason':'mlir-opt absent','equivalence_proven':False}
    flags = ['--verify-each','--convert-arith-to-llvm','--convert-func-to-llvm',
             '--convert-cf-to-llvm','--reconcile-unrealized-casts']
    run = subprocess.run([tool, *flags], input=text.encode(), capture_output=True, timeout=timeout)
    if run.returncode:
        return {'status':'REJECTED','reason':run.stderr.decode(errors='replace')[:8000],'equivalence_proven':False}
    return {'status':'CONVERTED','llvm_dialect':run.stdout.decode(),'equivalence_proven':False}

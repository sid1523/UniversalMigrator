"""Experimental standard-dialect MLIR export for total scalar CFGs.
No proof of equivalence; requires mlir-opt for real verification/conversion.
"""
import shutil
import subprocess
import semantic_core as core
from compiler_pipeline.mir import summarize
from compiler_pipeline.intervals import type_bounds


def check_operation(e, profile):
    k, t = e['op'], e['type']
    if k in ('add','sub','mul'):
        mode = e['semantics']
        if mode is None:
            if profile['language'] == 'rust':
                mode = 'checked' if profile['rust_overflow_checks'] else 'wrapping'
            else:
                mode = 'wrapping' if t.startswith('u') or profile['signed_wrap'] else 'undefined'
        if mode != 'wrapping':
            raise ValueError('non-total arithmetic not supported in IR preview')
    elif k in ('div','rem'):
        numerator, divisor = e['args']
        if (divisor['op'] != 'literal' or divisor['value'] == 0 or
            (t.startswith('i') and divisor['value'] == -1 and
             (numerator['op'] != 'literal' or numerator['value'] == type_bounds(t)[0]))):
            raise ValueError('division is not proven total in IR preview')
    elif k in core.SHIFTS:
        operand, shift = e['args']
        width = int(t[1:])
        if shift['op'] != 'literal' or not 0 <= shift['value'] < width:
            raise ValueError('shift count is not proven total in IR preview')
        if t.startswith('i') and profile['language'] != 'rust' and (
            operand['op'] != 'literal' or operand['value'] < 0 or
            (k == 'shl' and operand['value'] << shift['value'] > type_bounds(t)[1])):
            raise ValueError('signed shift is not proven portable in IR preview')
    elif k == 'cast':
        source = type_bounds(e['args'][0]['type'])
        target = type_bounds(t)
        if profile['language']=='c' and t.startswith('i') and not (target[0] <= source[0] <= source[1] <= target[1]):
            raise ValueError('implementation-defined signed cast')


def export(program):
    report = summarize(program)
    lines = ['module {']
    for name, f in report['functions'].items():
        profile = f['profile']
        def typ(t): return 'i' + t[1:]
        symbols = {}
        counter = 0
        def fresh():
            nonlocal counter
            counter += 1
            return '%v' + str(counter)
        for p in f['parameters']: symbols[p] = fresh()
        for b in f['blocks'].values():
            for op in b['phis'] + b['operations']: symbols[op['id']] = fresh()
        args = ', '.join(f'{symbols[p]}: {typ(t)}' for p,t in f['parameters'].items())
        lines.append(f'  func.func @{name}({args}) -> {typ(f["return_type"])} {{')
        def put(line): lines.append('    ' + line)
        def expr(e, env, dest=None):
            check_operation(e, profile)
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
                return expr(body,{**env,e['value']:expr(initializer,env)},dest)
            a = [expr(x, env) for x in e['args']]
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
                if shift['type'][1:] != t[1:]:
                    right = fresh(); put(f'{right} = arith.constant {shift["value"]} : {mt}')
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
        def value(v, env, dest=None):
            env = dict(env)
            for call in v['calls']:
                callee = report['functions'].get(call['symbol'])
                types = [arg['core']['type'] for arg in call['args']]
                if (callee is None or call['type'] != callee['return_type']
                        or types != list(callee['parameters'].values())):
                    raise ValueError('unresolved MLIR call: ' + call['symbol'])
                args = ', '.join(value(arg, env) for arg in call['args'])
                operands = ', '.join(map(typ, types))
                result = fresh()
                put(f'{result} = func.call @{call["symbol"]}({args}) : ({operands}) -> {typ(call["type"])}')
                env[call['slot']] = result
            return expr(v['core'], env, dest)
        def operation(op, dest=None):
            return value(op['expression'], {n:symbols[x] for n,x in op['uses'].items()}, dest)
        def successor(current, target):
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

"""Experimental standard-dialect MLIR export for total scalar CFGs.
No proof of equivalence; requires mlir-opt for real verification/conversion.
"""
import shutil
import subprocess
import semantic_core as core
from compiler_pipeline.mir import summarize
from compiler_pipeline.intervals import type_bounds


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
            a = [expr(x, env) for x in e['args']]
            if k in ('add','sub','mul'):
                mode = e['semantics']
                if mode is None:
                    if profile['language'] == 'rust':
                        mode = 'checked' if profile['rust_overflow_checks'] else 'wrapping'
                    else:
                        mode = 'wrapping' if t.startswith('u') or profile['signed_wrap'] else 'undefined'
                if mode != 'wrapping': raise ValueError('non-total arithmetic not supported in MLIR preview')
                put(f'{out} = arith.{k}i {a[0]}, {a[1]} : {mt}')
            elif k in ('and','or','xor'):
                put(f'{out} = arith.{k}i {a[0]}, {a[1]} : {mt}')
            elif k in core.CMP:
                at = e['args'][0]['type']; cmp = k if k in ('eq','ne') else ('s' if at.startswith('i') else 'u')+k
                condition = fresh(); put(f'{condition} = arith.cmpi {cmp}, {a[0]}, {a[1]} : {typ(at)}')
                put(f'{out} = arith.extui {condition} : i1 to {mt}')
            elif k == 'cast':
                at = e['args'][0]['type']; aw, w = int(at[1:]), int(t[1:])
                source_bounds, target_bounds = type_bounds(at), type_bounds(t)
                if (profile['language']=='c' and t.startswith('i') and
                    not (target_bounds[0] <= source_bounds[0] <= source_bounds[1] <= target_bounds[1])):
                    raise ValueError('implementation-defined signed cast')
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
            else:
                raise ValueError('unsupported MLIR expression: ' + k)
            return out
        def value(op, dest=None):
            v = op['expression']
            if v['calls']: raise ValueError('MLIR preview does not model calls')
            return expr(v['core'], {n:symbols[x] for n,x in op['uses'].items()}, dest)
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
            for op in b['operations']: value(op, symbols[op['id']])
            term = b['terminator']; kind = term['kind']
            if kind == 'return': put(f'func.return {value(term)} : {typ(f["return_type"])}')
            elif kind == 'jump': put('cf.br ' + successor(label,term['targets'][0]))
            elif kind == 'branch':
                cond = value(term); ct = typ(term['expression']['core']['type']); zero, bit = fresh(), fresh()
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

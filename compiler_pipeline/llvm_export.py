"""Export validated scalar SSA to LLVM IR and run LLVM's verifier."""
import compiler_pipeline.native.semantic_core as core
from compiler_pipeline.intervals import analyze as analyze_intervals
from compiler_pipeline.intervals import type_bounds
from compiler_pipeline.mir import summarize
from compiler_pipeline.mlir_export import (
    _eval_bounds,
    _may_trap,
    _refine_bounds,
    check_operation,
)


def export(program, *, use_intervals=True):
    from llvmlite import binding as llvm
    from llvmlite import ir

    report = summarize(program)
    module = ir.Module(name='migration')
    module.triple = llvm.get_default_triple()

    def typ(name):
        return ir.IntType(int(name[1:]))

    functions = {name: ir.Function(module,ir.FunctionType(typ(fn['return_type']),
                 [typ(t) for t in fn['parameters'].values()]),name=name) for name,fn in report['functions'].items()}
    for name, fn in report['functions'].items():
        profile = fn['profile']
        interval_info = analyze_intervals(fn) if use_intervals else {}
        ssa_ranges = interval_info.get('ranges', {}) if interval_info.get('status') == 'FIXPOINT' else {}
        function = functions[name]
        blocks = {label:function.append_basic_block(label) for label in fn['blocks']}
        exit_blocks = dict(blocks)
        values = dict(zip(fn['parameters'],function.args))
        for label,block in fn['blocks'].items():
            builder = ir.IRBuilder(blocks[label])
            for phi in block['phis']:
                values[phi['id']] = builder.phi(typ(phi['type']))

        def truth(value, *, builder=builder):
            return builder.icmp_unsigned('!=',value,ir.Constant(value.type,0))

        def expression(node, env, var_bounds, *, builder=builder, profile=profile, function=function):
            check_operation(node, profile, var_bounds if use_intervals else None)
            kind, target = node['op'],typ(node['type'])
            if kind == 'literal':
                return ir.Constant(target,node['value'])
            if kind == 'parameter':
                return env[node['value']]
            if kind == 'let':
                initializer,body=node['args']
                init_val = expression(initializer, env, var_bounds)
                init_b = _eval_bounds(initializer, var_bounds)
                return expression(body, {**env, node['value']: init_val}, {**var_bounds, node['value']: init_b})
            if kind == 'select' and (_may_trap(node['args'][1], profile) or _may_trap(node['args'][2], profile)):
                cond = truth(expression(node['args'][0], env, var_bounds))
                yes_bounds = _refine_bounds(node['args'][0], var_bounds, True)
                no_bounds = _refine_bounds(node['args'][0], var_bounds, False)
                yes_bb = function.append_basic_block('sel_yes')
                no_bb = function.append_basic_block('sel_no')
                join_bb = function.append_basic_block('sel_join')
                builder.cbranch(cond, yes_bb, no_bb)
                builder.position_at_end(yes_bb)
                yes_val = expression(node['args'][1], env, yes_bounds)
                yes_end = builder.block
                builder.branch(join_bb)
                builder.position_at_end(no_bb)
                no_val = expression(node['args'][2], env, no_bounds)
                no_end = builder.block
                builder.branch(join_bb)
                builder.position_at_end(join_bb)
                phi = builder.phi(target)
                phi.add_incoming(yes_val, yes_end)
                phi.add_incoming(no_val, no_end)
                return phi
            args = [expression(child, env, var_bounds) for child in node['args']]
            if kind in ('add','sub','mul','xor'):
                return getattr(builder,kind)(*args)
            if kind in ('and','or'):
                return getattr(builder,kind+'_')(*args)
            if kind in ('div','rem'):
                return getattr(builder,('s' if node['type'].startswith('i') else 'u')+kind)(*args)
            if kind in core.SHIFTS:
                op = 'shl' if kind == 'shl' else 'ashr' if node['type'].startswith('i') else 'lshr'
                shift_val = args[1]
                if shift_val.type.width > target.width:
                    shift_val = builder.trunc(shift_val, target)
                elif shift_val.type.width < target.width:
                    shift_val = builder.zext(shift_val, target)
                return getattr(builder,op)(args[0], shift_val)
            if kind in core.CMP:
                cmp = builder.icmp_signed if node['args'][0]['type'].startswith('i') else builder.icmp_unsigned
                return builder.zext(cmp(core.CMP[kind],*args),target)
            if kind == 'cast':
                source = args[0]
                if source.type == target:
                    return source
                if source.type.width > target.width:
                    return builder.trunc(source,target)
                extend = builder.sext if node['args'][0]['type'].startswith('i') else builder.zext
                return extend(source,target)
            if kind == 'select':
                return builder.select(truth(args[0]),args[1],args[2])
            if kind == 'sequence':
                return args[1]
            raise ValueError('unsupported LLVM expression: '+kind)

        def value(data, env, var_bounds, *, builder=builder):
            env = dict(env)
            var_bounds = dict(var_bounds)
            for call in data['calls']:
                args = [value(arg, env, var_bounds) for arg in call['args']]
                env[call['slot']] = builder.call(functions[call['symbol']],args)
                var_bounds[call['slot']] = type_bounds(call['type'])
            return expression(data['core'], env, var_bounds)

        def operation(op, *, values=values, ssa_ranges=ssa_ranges):
            env = {k: values[v] for k, v in op['uses'].items()}
            var_bounds = {k: tuple(ssa_ranges[v]) for k, v in op['uses'].items() if v in ssa_ranges}
            return value(op['expression'], env, var_bounds)

        pending, seen = [fn['entry']], set()
        while pending:
            label = pending.pop()
            if label in seen:
                continue
            seen.add(label)
            block = fn['blocks'][label]
            builder.position_at_end(blocks[label])
            for op in block['operations']:
                values[op['id']] = operation(op)
            term = block['terminator']
            targets = term['targets']
            if term['kind'] == 'return':
                builder.ret(operation(term))
            elif term['kind'] == 'jump':
                builder.branch(blocks[targets[0]])
            elif term['kind'] == 'branch':
                builder.cbranch(truth(operation(term)),blocks[targets[0]],blocks[targets[1]])
            else:
                raise ValueError('unterminated LLVM block')
            exit_blocks[label] = builder.block
            pending.extend(reversed(targets))
        for block in fn['blocks'].values():
            for phi in block['phis']:
                for label,source in phi['inputs'].items():
                    values[phi['id']].add_incoming(values[source],exit_blocks[label])
    text = str(module)
    with llvm.parse_assembly(text) as generated:
        generated.verify()
    return text

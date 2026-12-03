"""Export validated scalar SSA to LLVM IR and run LLVM's verifier."""
from compiler_pipeline.mir import summarize
from compiler_pipeline.mlir_export import check_operation
import semantic_core as core


def export(program):
    from llvmlite import binding as llvm, ir

    report = summarize(program)
    module = ir.Module(name='migration')
    module.triple = llvm.get_default_triple()

    def typ(name):
        return ir.IntType(int(name[1:]))

    functions = {name: ir.Function(module,ir.FunctionType(typ(fn['return_type']),
                 [typ(t) for t in fn['parameters'].values()]),name=name) for name,fn in report['functions'].items()}
    for name, fn in report['functions'].items():
        profile = fn['profile']
        function = functions[name]
        blocks = {label:function.append_basic_block(label) for label in fn['blocks']}
        values = dict(zip(fn['parameters'],function.args))
        for label,block in fn['blocks'].items():
            builder = ir.IRBuilder(blocks[label])
            for phi in block['phis']:
                values[phi['id']] = builder.phi(typ(phi['type']))

        def truth(value):
            return builder.icmp_unsigned('!=',value,ir.Constant(value.type,0))

        def expression(node, env):
            check_operation(node,profile)
            kind, target = node['op'],typ(node['type'])
            if kind == 'literal':
                return ir.Constant(target,node['value'])
            if kind == 'parameter':
                return env[node['value']]
            if kind == 'let':
                initializer,body=node['args']
                return expression(body,{**env,node['value']:expression(initializer,env)})
            args = [expression(child,env) for child in node['args']]
            if kind in ('add','sub','mul','xor'):
                return getattr(builder,kind)(*args)
            if kind in ('and','or'):
                return getattr(builder,kind+'_')(*args)
            if kind in ('div','rem'):
                return getattr(builder,('s' if node['type'].startswith('i') else 'u')+kind)(*args)
            if kind in core.SHIFTS:
                op = 'shl' if kind == 'shl' else 'ashr' if node['type'].startswith('i') else 'lshr'
                return getattr(builder,op)(args[0],ir.Constant(target,node['args'][1]['value']))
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

        def value(data, env):
            env = dict(env)
            for call in data['calls']:
                args = [value(arg,env) for arg in call['args']]
                env[call['slot']] = builder.call(functions[call['symbol']],args)
            return expression(data['core'],env)

        def operation(op):
            return value(op['expression'],{k:values[v] for k,v in op['uses'].items()})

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
            pending.extend(reversed(targets))
        for block in fn['blocks'].values():
            for phi in block['phis']:
                for label,source in phi['inputs'].items():
                    values[phi['id']].add_incoming(values[source],blocks[label])
    text = str(module)
    with llvm.parse_assembly(text) as generated:
        generated.verify()
    return text

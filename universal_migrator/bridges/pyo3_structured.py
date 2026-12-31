"""Checked Rust lowering for Python integer and immutable byte-string kernels."""
import ast
from typing import NoReturn

SCALARS={'int':'i64','bool':'bool','bytes':'Vec<u8>','float':'f64','str':'String'}
ARITHMETIC={ast.Add:'checked_add',ast.Sub:'checked_sub',ast.Mult:'checked_mul'}
COMPARISONS={ast.Eq:'==',ast.NotEq:'!=',ast.Lt:'<',ast.LtE:'<=',ast.Gt:'>',ast.GtE:'>='}


class Kernel:
    def __init__(self, arguments, *, used):
        self.args = {}
        for index,arg in enumerate(arguments):
            kind = 'object' if arg.arg not in used else 'int'
            if kind!='object' and isinstance(arg.annotation,ast.Name) and arg.annotation.id in SCALARS:
                kind = arg.annotation.id
            self.args[arg.arg] = f'a{index}',kind
        self.builtins=set()
        self.uses_division=False
        self.uses_slice=False
        self.locals=0
        self.loop_count=0
        self.return_type=None
        self.math_import=False

    @staticmethod
    def reject(node) -> NoReturn:
        raise ValueError(f'unsupported native Python kernel operation at line {node.lineno}: {type(node).__name__}')

    def integer(self, node, env):
        value,kind=self.value(node,env)
        if kind=='bool': return f'({value}) as i64'
        if kind=='int': return value
        self.reject(node)

    def truth(self, node, env):
        if isinstance(node,ast.BoolOp):
            operator=' && ' if isinstance(node.op,ast.And) else ' || '
            return '('+operator.join(self.truth(value,env) for value in node.values)+')'
        value,kind=self.value(node,env)
        if kind=='bool': return value
        if kind in ('bytes','str'): return f'!({value}).is_empty()'
        return f'({value}) != 0.0' if kind=='float' else f'({value}) != 0'

    def arithmetic(self, left, operator, right, node):
        if method:=ARITHMETIC.get(type(operator)):
            return f'({left}).{method}({right})?'
        if isinstance(operator,(ast.FloorDiv,ast.Mod)):
            self.uses_division=True
            return f'floor_div({left}, {right})?.{int(isinstance(operator,ast.Mod))}'
        self.reject(node)

    def value(self,node,env):
        if isinstance(node,ast.Name) and node.id in env:
            variable,kind=env[node.id]
            return (f'{variable}.clone()' if kind in ('bytes','str') else variable),kind
        if isinstance(node,ast.Constant):
            if type(node.value) is bool: return str(node.value).lower(),'bool'
            if type(node.value) is int and -(1<<63)<=node.value<1<<63: return f'{node.value}i64','int'
            if isinstance(node.value,bytes) and len(node.value)<=4096:
                return ('Vec::<u8>::from(['+', '.join(map(str,node.value))+'])'),'bytes'
            if isinstance(node.value,str) and len(node.value)<=4096:
                return ('String::from_utf8(vec!['+', '.join(map(str,node.value.encode()))+']).ok()?'),'str'
        if isinstance(node,ast.UnaryOp):
            if isinstance(node.op,ast.Not): return f'!({self.truth(node.operand,env)})','bool'
            if isinstance(node.op,ast.USub):
                if isinstance(node.operand,ast.Constant) and type(node.operand.value) is int and node.operand.value==1<<63:
                    return 'i64::MIN','int'
                return f'({self.integer(node.operand,env)}).checked_neg()?','int'
        if isinstance(node,ast.Compare) and len(node.ops)==1 and type(node.ops[0]) in COMPARISONS:
            operands=(node.left,node.comparators[0])
            values=[self.value(value,env) for value in operands]
            if any(kind=='float' for _,kind in values):
                if any(kind!='float' and (not isinstance(operand,ast.Constant) or type(operand.value) is not int
                                          or abs(operand.value)>1<<53) for operand,(_,kind) in zip(operands,values)):
                    self.reject(node)
                left,right=(value if kind=='float' else f'({value}) as f64' for value,kind in values)
            else:
                converted=[]
                for operand,(value,kind) in zip(operands,values):
                    if kind=='bool': converted.append(f'({value}) as i64')
                    elif kind=='int': converted.append(value)
                    else: self.reject(operand)
                left,right=converted
            return f'({left}) {COMPARISONS[type(node.ops[0])]} ({right})','bool'
        if isinstance(node,ast.BinOp):
            left,left_kind=self.value(node.left,env)
            right,right_kind=self.value(node.right,env)
            if left_kind==right_kind=='bytes' and isinstance(node.op,ast.Add):
                return f'{{ let mut bytes = {left}; bytes.extend({right}); if bytes.len() > 4096 {{ return None; }} bytes }}','bytes'
            if left_kind in ('int','bool') and right_kind in ('int','bool'):
                if left_kind=='bool': left=f'({left}) as i64'
                if right_kind=='bool': right=f'({right}) as i64'
                return self.arithmetic(left,node.op,right,node),'int'
        if isinstance(node,ast.Subscript) and isinstance(node.slice,ast.Slice) and node.slice.step is None:
            value,kind=self.value(node.value,env)
            if kind=='bytes':
                self.uses_slice=True
                start=self.integer(node.slice.lower,env) if node.slice.lower else '0'
                stop=self.integer(node.slice.upper,env) if node.slice.upper else 'i64::MAX'
                return f'byte_slice({value}, {start}, {stop})','bytes'
        if isinstance(node,ast.Call) and isinstance(node.func,ast.Name) and not node.keywords and len(node.args)==1:
            fn=node.func.id
            if fn=='len':
                value,kind=self.value(node.args[0],env)
                if kind=='bytes':
                    self.builtins.add('len')
                    return f'({value}).len() as i64','int'
            if fn=='isqrt':
                self.builtins.add('isqrt')
                return f'u64::try_from({self.integer(node.args[0],env)}).ok()?.isqrt() as i64','int'
        if isinstance(node,ast.Call) and isinstance(node.func,ast.Attribute) and not node.keywords and len(node.args)==1:
            owner=node.func.value
            methods={'isinf':'is_infinite','isnan':'is_nan','isfinite':'is_finite'}
            if isinstance(owner,ast.Name) and owner.id=='math' and self.math_import and node.func.attr in methods:
                value,kind=self.value(node.args[0],env)
                if kind=='float':
                    self.builtins.add('math.'+node.func.attr)
                    return f'({value}).{methods[node.func.attr]}()','bool'
        self.reject(node)

    def assign(self,node,target,value,kind,env):
        if not isinstance(target,ast.Name): self.reject(node)
        if target.id in env:
            name,expected=env[target.id]
            if kind!=expected: self.reject(node)
            return f'{name} = {value};'
        self.locals+=1
        name=f'local{self.locals}'
        env[target.id]=(name,kind)
        return f'let mut {name}: {SCALARS[kind]} = {value};'

    def statements(self, nodes, env, depth=1):
        if depth>16:
            self.reject(nodes[0])
        pad='    '*depth
        lines=[]
        for node in nodes:
            if isinstance(node,ast.Return) and node.value is not None:
                value,kind=self.value(node.value,env)
                if self.return_type is not None and self.return_type!=kind:
                    self.reject(node)
                self.return_type=kind
                if kind=='bytes': value=f'PyBytes::new(py, &({value}))'
                lines.append(f'{pad}return Some({value});')
                continue
            if isinstance(node,ast.If):
                lines.append(f'{pad}if {self.truth(node.test,env)} {{')
                lines.extend(self.statements(node.body,dict(env),depth+1))
                if node.orelse:
                    lines.append(pad+'} else {')
                    lines.extend(self.statements(node.orelse,dict(env),depth+1))
                lines.append(pad+'}')
                continue
            if isinstance(node,ast.While) and not node.orelse:
                self.loop_count+=1
                lines.extend((f'{pad}while {self.truth(node.test,env)} {{',
                              f'{pad}    fuel = fuel.checked_sub(1)?;'))
                lines.extend(self.statements(node.body,dict(env),depth+1))
                lines.append(pad+'}')
                continue
            if isinstance(node,ast.Assign) and len(node.targets)==1:
                target=node.targets[0]
                call=node.value
                if isinstance(target,ast.Tuple) and len(target.elts)==2 and isinstance(call,ast.Call) and (
                        isinstance(call.func,ast.Name) and call.func.id=='divmod' and len(call.args)==2 and not call.keywords):
                    self.builtins.add('divmod')
                    self.uses_division=True
                    values=', '.join(self.integer(arg,env) for arg in call.args)
                    self.locals+=1
                    tmp=f'tuple{self.locals}'
                    lines.append(f'{pad}let {tmp}=floor_div({values})?;')
                    lines.extend(pad+self.assign(node,part,f'{tmp}.{i}','int',env) for i,part in enumerate(target.elts))
                else:
                    value,kind=self.value(call,env)
                    lines.append(pad+self.assign(node,target,value,kind,env))
                continue
            if isinstance(node,ast.AugAssign) and isinstance(node.target,ast.Name) and node.target.id in env:
                left,right=(self.integer(operand,env) for operand in (node.target,node.value))
                value=self.arithmetic(left,node.op,right,node)
                lines.append(pad+self.assign(node,node.target,value,'int',env))
                continue
            self.reject(node)
        return lines

    def render(self, name, body):
        if (isinstance(body[0],ast.Import) and len(body[0].names)==1 and
                body[0].names[0].name=='math' and body[0].names[0].asname is None):
            self.math_import=True
            self.builtins.add('__import__')
            body=body[1:]
            if not body:
                raise ValueError('math import requires a following kernel body')
        lines=self.statements(body,dict(self.args))
        if self.return_type is None:
            self.reject(body[0])
        declarations=[]
        preamble=['    let mut fuel=10000u32;'] if self.loop_count else []
        for variable,kind in self.args.values():
            if kind=='object':
                declarations.append(f"_{variable}: &Bound<'_, PyAny>")
            elif kind=='bytes':
                declarations.append(f'{variable}: &[u8]')
                preamble.append(f'    let mut {variable} = {variable}.to_vec();')
            elif kind=='str':
                declarations.append(f'{variable}: &str')
                preamble.append(f'    let mut {variable} = {variable}.to_owned();')
            else:
                declarations.append(f'mut {variable}: {SCALARS[kind]}')
        lifetime="<'py>" if self.return_type=='bytes' else ''
        if lifetime:
            signature=', '.join(["py: Python<'py>", *declarations])
        else:
            signature=', '.join(declarations)
        result="Bound<'py, PyBytes>" if lifetime else SCALARS[self.return_type]
        tail=[] if isinstance(body[-1],ast.Return) else ['    None']
        return '\n'.join(('#[pyfunction]', '#[allow(unused_mut)]',
                          f'fn {name}{lifetime}({signature}) -> Option<{result}> {{',*preamble,*lines,*tail,'}'))

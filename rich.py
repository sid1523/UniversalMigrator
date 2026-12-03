"""Compatibility API for callers of the original portable compiler module."""
import re

from backend import C_RUNTIME, CSHARP_RUNTIME, JAVA_RUNTIME, PY_RUNTIME, RUST_RUNTIME
from frontend import Unsupported
from universal_migrator.emit.portable import RichEmit
from universal_migrator.emit.runtime import C_EXTRA, C_TEXT_INT, CPP_EXTRA, CSHARP_EXTRA, JAVA_EXTRA, PY_EXTRA, RUST_EXTRA
from universal_migrator.frontends.python import (
    OPS, TYPES, RichParser, always_returns, falls_through, has_declaration, lex,
    lowercase_boolean, native_array_copy, native_array_fill, native_array_foreach,
    native_array_update, string, unshadowed_builtins, with_loop_update,
)
from universal_migrator.ir.portable import TypedIR

__all__ = [
    'C_EXTRA', 'C_RUNTIME', 'C_TEXT_INT', 'CPP_EXTRA', 'CSHARP_EXTRA', 'CSHARP_RUNTIME',
    'JAVA_EXTRA', 'JAVA_RUNTIME', 'OPS', 'PY_EXTRA', 'PY_RUNTIME', 'RUST_EXTRA', 'RUST_RUNTIME',
    'RichEmit', 'RichParser', 'TYPES', 'TypedIR', 'always_returns', 'falls_through',
    'has_declaration', 'lex', 'lowercase_boolean', 'native_array_copy', 'native_array_fill',
    'native_array_foreach', 'native_array_update', 'string', 'translate_modules',
    'unshadowed_builtins', 'with_loop_update',
]


def translate_modules(sources,entry,target,*,optimize_ir=True):
    if entry not in sources:raise Unsupported('entry module missing')
    if any(not re.fullmatch('[A-Za-z_][A-Za-z_0-9]*',n) for n in sources):raise Unsupported('invalid module name')
    programs={}
    for n,s in sorted(sources.items()):
        try:programs[n]=RichParser(s, program_name=n+'.py').program()
        except Unsupported as e:raise Unsupported(f"module {n}: {e}") from e
    if any(set(program.runtime_imports.values()) & programs.keys() for program in programs.values()):
        raise Unsupported('project module shadows a mapped runtime module')
    # Reject cycles: Python import execution depends on initialization order.
    seen=set();visiting=set()
    def visit(n):
        if n in visiting:raise Unsupported('cyclic imports unsupported')
        if n in seen:return
        if n not in programs:raise Unsupported('unresolved module import '+n)
        visiting.add(n)
        for m in sorted(getattr(programs[n],'module_dependencies',())):visit(m)
        for m,_ in programs[n].imports.values():visit(m)
        visiting.remove(n);seen.add(n)
    visit(entry)
    if seen!=set(programs):raise Unsupported('unreachable module(s) in explicit project')
    ir=TypedIR(programs,entry)
    if optimize_ir:
        from optimizer import optimize_typed
        optimize_typed(ir)
    return RichEmit(target).render(ir)

"""Multi-module portable Python translation entrypoint."""
import re

from universal_migrator.legacy.frontend import Unsupported
from universal_migrator.emit.portable import RichEmit
from universal_migrator.frontends.python import RichParser
from universal_migrator.ir.portable import TypedIR


def translate_modules(sources, entry, target, *, optimize_ir=True):
    import warnings
    warnings.warn("universal_migrator.portable is deprecated; use umig universal / LIR instead", DeprecationWarning, stacklevel=2)
    if entry not in sources:
        raise Unsupported('entry module missing')
    if any(not re.fullmatch('[A-Za-z_][A-Za-z_0-9]*', n) for n in sources):
        raise Unsupported('invalid module name')
    programs = {}
    for n, s in sorted(sources.items()):
        try:
            programs[n] = RichParser(s, program_name=n + '.py').program()
        except Unsupported as e:
            raise Unsupported(f'module {n}: {e}') from e
    if any(set(program.runtime_imports.values()) & programs.keys() for program in programs.values()):
        raise Unsupported('project module shadows a mapped runtime module')
    # Reject cycles: Python import execution depends on initialization order.
    seen = set()
    visiting = set()

    def visit(n):
        if n in visiting:
            raise Unsupported('cyclic imports unsupported')
        if n in seen:
            return
        if n not in programs:
            raise Unsupported('unresolved module import ' + n)
        visiting.add(n)
        for m in sorted(getattr(programs[n], 'module_dependencies', ())):
            visit(m)
        for m, _ in programs[n].imports.values():
            visit(m)
        visiting.remove(n)
        seen.add(n)

    visit(entry)
    if seen != set(programs):
        raise Unsupported('unreachable module(s) in explicit project')
    ir = TypedIR(programs, entry)
    if optimize_ir:
        from universal_migrator.legacy.optimizer import optimize_typed
        optimize_typed(ir)
    return RichEmit(target).render(ir)

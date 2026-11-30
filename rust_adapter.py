"""rust adapter: catalog compatibility API and strict systems IR entry points."""
from __future__ import annotations

try:
    from .adapter_runtime import Adapter, NativeAdapter, SCHEMA_VERSION
    from .adapter_catalogs.rust import (LANGUAGE, STANDARD, TYPES, TYPE_ALIASES,
        GENERIC_ALIASES, PROFILE_ALIASES, OPERATIONS, MODULES, SEMANTICS, KEYWORDS)
except ImportError:
    from adapter_runtime import Adapter, NativeAdapter, SCHEMA_VERSION
    from adapter_catalogs.rust import (LANGUAGE, STANDARD, TYPES, TYPE_ALIASES,
        GENERIC_ALIASES, PROFILE_ALIASES, OPERATIONS, MODULES, SEMANTICS, KEYWORDS)


class MigrationError(ValueError):
    """Unsupported, ambiguous or invalid fragment migration."""


_adapter = NativeAdapter(MigrationError, language=LANGUAGE, standard=STANDARD,
                   types=TYPES, type_aliases=TYPE_ALIASES, generic_aliases=GENERIC_ALIASES,
                   profile_aliases=PROFILE_ALIASES, operations=OPERATIONS, modules=MODULES,
                   semantics=SEMANTICS, keywords=KEYWORDS)

_fail = _adapter._fail
_result = _adapter._result
_combine = _adapter._combine
_checked = _adapter._checked
_normalize = _adapter._normalize
_ident = _adapter._ident
_expression = _adapter._expression
_split = _adapter._split
type_ref = _adapter.type_ref
_type = _adapter._type
_entry_type = _adapter._entry_type
parse_type = _adapter.parse_type
_render_type = _adapter._render_type
lower_type = _adapter.lower_type
migrate_type = _adapter.migrate_type
_target = _adapter._target
declare_variable = _adapter.declare_variable
declare_function = _adapter.declare_function
declare_record = _adapter.declare_record
declare_enum = _adapter.declare_enum
declare_alias = _adapter.declare_alias
catalog = _adapter.catalog
capabilities = _adapter.capabilities
lookup_symbol = _adapter.lookup_symbol
lookup_module = _adapter.lookup_module
emit_imports = _adapter.emit_imports
emit_operation = _adapter.emit_operation
validate_catalog = _adapter.validate_catalog


# Shared semantic IR v3. The legacy catalog remains schema-compatible; the new
# semantic contract is separate, so older clients can still use catalog APIs.
try:
    from . import semantic_core as semantic
except ImportError:
    import semantic_core as semantic

SEMANTIC_IR_VERSION = semantic.IR_VERSION

semantic_profile = _adapter.semantic_profile
extract_scalar_functions = _adapter.extract_scalar_functions
migrate_semantic_function = _adapter.migrate_semantic_function
discover_project = semantic.discover_project
migrate_operation = _adapter.migrate_operation
extract_flow_functions = _adapter.extract_flow_functions
migrate_flow_program = _adapter.migrate_flow_program


if __name__ == '__main__':
    import argparse, json
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--catalog',action='store_true',help='print full machine-readable inventory')
    cli.add_argument('--type',help='resolve and lower native type spelling')
    cli.add_argument('--profile',default='portable',choices=sorted(PROFILE_ALIASES))
    ns=cli.parse_args(); validate_catalog()
    result = catalog() if ns.catalog else lower_type(parse_type(ns.type,profile=ns.profile)) if ns.type else capabilities()
    print(json.dumps(result,indent=2,sort_keys=True))

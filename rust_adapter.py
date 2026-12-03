"""rust adapter: catalog compatibility API and strict systems IR entry points."""
from __future__ import annotations

try:
    from .adapter_runtime import Adapter as Adapter, NativeAdapter, SCHEMA_VERSION as SCHEMA_VERSION, _adapter_api, _adapter_cli, semantic
    from .adapter_catalogs.rust import (LANGUAGE, STANDARD, TYPES, TYPE_ALIASES,
        GENERIC_ALIASES, PROFILE_ALIASES, OPERATIONS, MODULES, SEMANTICS, KEYWORDS)
except ImportError:
    from adapter_runtime import Adapter as Adapter, NativeAdapter, SCHEMA_VERSION as SCHEMA_VERSION, _adapter_api, _adapter_cli, semantic
    from adapter_catalogs.rust import (LANGUAGE, STANDARD, TYPES, TYPE_ALIASES,
        GENERIC_ALIASES, PROFILE_ALIASES, OPERATIONS, MODULES, SEMANTICS, KEYWORDS)


class MigrationError(ValueError):
    """Unsupported, ambiguous or invalid fragment migration."""


_adapter = NativeAdapter(
    MigrationError, language=LANGUAGE, standard=STANDARD, types=TYPES,
    type_aliases=TYPE_ALIASES, generic_aliases=GENERIC_ALIASES,
    profile_aliases=PROFILE_ALIASES, operations=OPERATIONS, modules=MODULES,
    semantics=SEMANTICS, keywords=KEYWORDS,
)
SEMANTIC_IR_VERSION = semantic.IR_VERSION
discover_project = semantic.discover_project
globals().update(_adapter_api(_adapter))


if __name__ == '__main__':
    _adapter_cli(_adapter, __doc__)

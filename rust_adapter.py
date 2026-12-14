"""rust adapter: catalog compatibility API and strict systems IR entry points."""
from __future__ import annotations

try:
    from .adapter_runtime import Adapter as Adapter, SCHEMA_VERSION as SCHEMA_VERSION, _adapter_cli, bind_native_adapter, semantic as semantic
    from .adapter_catalogs import rust as _catalog
except ImportError:
    from adapter_runtime import Adapter as Adapter, SCHEMA_VERSION as SCHEMA_VERSION, _adapter_cli, bind_native_adapter, semantic as semantic
    from adapter_catalogs import rust as _catalog


class MigrationError(ValueError):
    """Unsupported, ambiguous or invalid fragment migration."""


_adapter = bind_native_adapter(globals(), _catalog, MigrationError)


if __name__ == '__main__':
    _adapter_cli(_adapter, __doc__)

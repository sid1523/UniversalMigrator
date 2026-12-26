"""rust adapter: catalog compatibility API and strict systems IR entry points."""
if __package__:
    from .runtime import install_native_adapter as _install
else:
    from adapter_catalogs.runtime import install_native_adapter as _install


class MigrationError(ValueError):
    """Unsupported, ambiguous or invalid fragment migration."""


_install(globals(), 'rust')

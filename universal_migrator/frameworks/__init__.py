"""Domain-organized framework dependency pins and project-manifest helpers."""
from .versions import (
    VERSIONS,
    csharp_project,
    java_project,
    native_project,
    rust_project,
)

__all__ = ['VERSIONS', 'csharp_project', 'java_project', 'native_project', 'rust_project']

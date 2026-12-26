"""Top-level CLI entry point and compatibility facade for Universal Migrator."""
from universal_migrator import cli as _cli
from universal_migrator.cli import (
    LANGS,
    UNIVERSAL_LANGS,
    Unsupported,
    _COMMAND_MODULES,
    _COMPAT_EXPORTS,
    _SUBCOMMANDS,
    __version__,
    main,
    translate,
    translate_legacy,
    translate_universal,
    write_new_file,
)
import argparse
from pathlib import Path
import sys

__all__ = [
    'LANGS', 'Path', 'UNIVERSAL_LANGS', 'Unsupported', '_COMMAND_MODULES',
    '_COMPAT_EXPORTS', '_SUBCOMMANDS', '__version__', 'argparse',
    'main', 'sys', 'translate', 'translate_legacy', 'translate_universal',
    'write_new_file', *_COMPAT_EXPORTS,
]


def __getattr__(name):
    return _cli.__getattr__(name)


def __dir__():
    return _cli.__dir__()


if __name__ == '__main__':
    raise SystemExit(main())

"""Reserve, stage and publish UIR artifacts as a group, with rollback on error."""
from __future__ import annotations

import os
from pathlib import Path
import sys
import tempfile
import unicodedata

from universal_migrator.io import is_linked


def _system_link(path: Path, info: os.stat_result) -> bool:
    """MacOS itself links /var, /tmp and /etc into /private."""
    return (sys.platform == "darwin" and info.st_uid == 0 and path.as_posix() in {"/var", "/tmp", "/etc"}  # noqa: S108
            and path.resolve() == Path("/private") / path.name)


def check_path(path: Path) -> Path:
    """Do not resolve away a symlink or junction before checking it."""
    path = path.absolute()
    for part in (*reversed(path.parents), path):
        try:
            info = part.lstat()
        except FileNotFoundError:
            continue
        if is_linked(info) and not _system_link(part, info):
            raise ValueError(f"linked path rejected: {part}")
    return path.resolve()


def _key(path: Path) -> str:
    return unicodedata.normalize("NFC", path.as_posix()).casefold()


def reserve(paths: list[Path], sources: list[Path], overwrite: bool) -> None:
    protected = {_key(p.resolve()) for p in sources}
    roots = {_key(p.resolve()) for p in sources if p.is_dir()}
    reserved: set[str] = set()
    parents: set[Path] = set()
    for path in paths:
        dest = check_path(path)
        key = _key(dest)
        if key in protected:
            raise ValueError(f"output overlaps source: {path}")
        if dest.parent not in parents:
            if any(_key(parent) in roots for parent in dest.parents):
                raise ValueError(f"output overlaps source: {path}")
            parents.add(dest.parent)
        if key in reserved:
            raise ValueError(f"output path collision: {path}")
        reserved.add(key)
        if dest.exists():
            if not dest.is_file():
                raise ValueError(f"non-regular output: {path}")
            if not overwrite:
                raise FileExistsError(f"output file already exists (use --force to overwrite): {path}")
    for folder in parents:
        if any(_key(parent) in reserved for parent in (folder, *folder.parents)):
            raise ValueError(f"output file/directory collision: {folder}")


def publish(artifacts: list[tuple[Path, bytes]], overwrite: bool) -> None:
    """Stage on each destination filesystem. Never truncate an existing file in place."""
    created: list[Path] = []
    staged: list[tuple[Path, Path]] = []
    backups: list[tuple[Path, Path | None]] = []
    try:
        for dest, payload in artifacts:
            check_path(dest)
            if not dest.parent.is_dir():
                for folder in reversed(dest.parents):
                    if not folder.exists():
                        folder.mkdir()
                        created.append(folder)
            with tempfile.NamedTemporaryFile(dir=dest.parent, prefix=".umig-", delete=False) as stream:
                staged.append((dest, Path(stream.name)))
                stream.write(payload)
        for dest, temp in staged:
            check_path(dest)
            if dest.exists():
                if not overwrite or not dest.is_file():
                    raise FileExistsError(f"cannot replace output: {dest}")
                with tempfile.NamedTemporaryFile(dir=dest.parent, prefix=".umig-old-", delete=False) as old:
                    backup = Path(old.name)
                try:
                    os.replace(dest, backup)
                except BaseException:
                    backup.unlink()
                    raise
                backups.append((dest, backup))
                os.replace(temp, dest)
            else:
                # Windows rename is exclusive. POSIX rename would silently replace dest.
                if os.name == "nt":
                    os.rename(temp, dest)
                else:
                    os.link(temp, dest)
                backups.append((dest, None))
    except BaseException:
        for dest, backup in reversed(backups):
            if backup is None:
                dest.unlink(missing_ok=True)
            else:
                os.replace(backup, dest)
        raise
    else:
        for _, backup in backups:
            if backup is not None:
                backup.unlink()
    finally:
        for _, temp in staged:
            temp.unlink(missing_ok=True)
        for folder in reversed(created):
            try:
                folder.rmdir()
            except OSError:
                pass

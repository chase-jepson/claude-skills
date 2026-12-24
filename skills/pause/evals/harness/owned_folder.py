"""Folders that this harness may delete and rebuild. It never deletes one that it did not make."""

from __future__ import annotations

import os
import pwd
import shutil
import stat
from pathlib import Path

MARKER = ".made-by-skill-evals"


def marker_text(folder: Path) -> bytes:
    """The marker names its own place, so a copied or moved marker proves nothing."""
    return b"Made by a skill test harness, which may delete and rebuild this exact folder:\n" + os.fsencode(folder.resolve()) + b"\n"


def is_ours(folder: Path) -> bool:
    marker = folder / MARKER
    return marker.is_file() and not marker.is_symlink() and marker.read_bytes() == marker_text(folder)


def is_protected(folder: Path) -> bool:
    """True for the home folder, the current folder, and every folder above them."""
    place = folder.resolve()
    keep = [Path.home().resolve(), Path(pwd.getpwuid(os.getuid()).pw_dir).resolve(), Path.cwd().resolve()]
    return any(place == path or place in path.parents for path in keep)


def refuse(folder: Path, reason: str) -> SystemExit:
    return SystemExit(f"{folder} {reason}. Nothing was changed. Choose a new folder.")


def unlock(folder: Path) -> None:
    """Make the harness's own read-only folders writable again. Links are left alone."""
    for path in [folder, *folder.rglob("*")]:
        if path.is_dir() and not path.is_symlink():
            path.chmod(stat.S_IRWXU)


def fresh_folder(folder: Path) -> Path:
    """Return an empty folder. Delete an earlier one only if this harness made it at this exact place."""
    if folder.is_symlink() or (folder.exists() and not folder.is_dir()):
        raise refuse(folder, "is a link or a file")
    if folder.exists():
        if not any(folder.iterdir()):
            return folder  # someone else made it: use it once, without a marker, so it is never deleted
        if not is_ours(folder):
            raise refuse(folder, "is not empty, and this harness did not make it")
        if is_protected(folder):
            raise refuse(folder, "is, or contains, your home folder or the current folder")
        unlock(folder)
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    (folder / MARKER).write_bytes(marker_text(folder))
    return folder

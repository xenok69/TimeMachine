"""Cleans up after interrupted operations."""

import datetime
import os
import re
import stat
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from . import trash
from .backups import ALL_FILES, _is_game_dir, _mode, _reason, _TEMP_PREFIX
from .config import Config
from .errors import BackupError

_PREVIOUS = ".tm-prev"
_STAGING = re.compile(re.escape(_TEMP_PREFIX) + "[0-9a-f]{8}")

#>> Call this as: log(message)
Log = Callable[[str], None]


@dataclass(frozen=True)
class Interrupted:
    folder: Path
    #>> (save file name, modified time of its .tm-prev copy)
    files: tuple[tuple[str, datetime.datetime], ...]

def pending(folder: Path) -> Interrupted | None:
    files = []
    for name in ALL_FILES:
        previous = folder / (name + _PREVIOUS)
        if stat.S_ISREG(_mode(previous)):
            modified = datetime.datetime.fromtimestamp(previous.stat().st_mtime)
            files.append((name, modified))
    return Interrupted(folder, tuple(files)) if files else None

def find_interrupted(config: Config, warn: Log | None = None) -> list[Interrupted]:
    folders = [config.game_dir]
    folders += sorted(
        path
        for path in _children(config.backup_dir, warn)
        if not path.name.startswith(_TEMP_PREFIX) and not _is_game_dir(config, path)
    )
    found = []
    for folder in folders:
        try:
            item = pending(folder)
        except OSError as error:
            if warn:
                warn(f"Could not check {folder} for interrupted files: {_reason(error)}")
            continue
        if item:
            found.append(item)
    return found

def restore_previous(item: Interrupted) -> None:
    for name, _ in item.files:
        current = item.folder / name
        previous = item.folder / (name + _PREVIOUS)
        try:
            if not stat.S_ISREG(_mode(previous)):
                continue
            if _mode(current):
                _set_aside(current, current, ".tm-replaced")
            os.rename(previous, current)
        except OSError as error:
            raise BackupError(
                f"Could not restore {name} in {item.folder}: {_reason(error)}. "
                f"Its previous version is still {previous.name}."
            ) from error

def keep_current(item: Interrupted) -> None:
    for name, _ in item.files:
        previous = item.folder / (name + _PREVIOUS)
        try:
            if stat.S_ISREG(_mode(previous)):
                _set_aside(previous, item.folder / name, ".tm-kept")
        except OSError as error:
            raise BackupError(
                f"Could not remove {previous.name} in {item.folder}: {_reason(error)}"
            ) from error

def clean_staging(config: Config, log: Log | None = None) -> list[Path]:
    recycled = []
    for parent in (config.game_dir, config.backup_dir):
        for folder in _children(parent, log):
            try:
                if not _is_leftover(folder):
                    continue
                if not trash.supports_recycle_bin(folder):
                    if log:
                        log(
                            f"Left the leftover folder {folder} where it is: "
                            "there is no Recycle Bin for it."
                        )
                    continue
                trash.to_trash(folder)
            except (BackupError, OSError) as error:
                if log:
                    reason = _reason(error) if isinstance(error, OSError) else error
                    log(f"Could not clean up {folder}: {reason}")
                continue
            recycled.append(folder)
    return recycled

def _children(folder: Path, warn: Log | None) -> list[Path]:
    try:
        paths = list(folder.iterdir())
    except (FileNotFoundError, NotADirectoryError):
        return []
    except OSError as error:
        if warn:
            warn(f"Could not read {folder}: {_reason(error)}")
        return []
    found = []
    for path in paths:
        try:
            if stat.S_ISDIR(_mode(path)):
                found.append(path)
        except OSError as error:
            if warn:
                warn(f"Could not read {path}: {_reason(error)}")
    return found

def _is_leftover(folder: Path) -> bool:
    if not _STAGING.fullmatch(folder.name):
        return False
    if folder.is_symlink() or folder.is_junction():
        return False
    ours = {name.casefold() for name in ALL_FILES}
    return all(
        path.name.casefold() in ours and stat.S_ISREG(path.lstat().st_mode)
        for path in folder.iterdir()
    )

def _set_aside(path: Path, save: Path, suffix: str) -> None:
    if trash.supports_recycle_bin(path):
        trash.to_trash(path)
        return
    target, number = save.with_name(save.name + suffix), 1
    while os.path.lexists(target):
        number += 1
        target = save.with_name(f"{save.name}{suffix} ({number})")
    os.rename(path, target)
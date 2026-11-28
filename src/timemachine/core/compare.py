"""Finds the backups that match the current game saves."""

import hashlib
import threading
from collections.abc import Callable
from pathlib import Path

from .backups import SAVE_FILES, Backup
from .config import Config

FILE_LOCK = threading.Lock()
_COMPARED = SAVE_FILES + ("CCPlatformerSave.dat",)
#>> One (size, mtime_ns) per compared file, None if the file is absent
_State = tuple[tuple[int, int] | None, ...]

#>> stop() returns True to cancel; the result holds backup names
def current_backups(
    config: Config,
    backups: list[Backup],
    stop: Callable[[], bool] = lambda: False,
) -> set[str]:
    candidates = [backup for backup in backups if backup.complete]
    if not candidates:
        return set()
    with FILE_LOCK:
        if stop():
            return set()
        try:
            game_state = _state(config.game_dir)
            game = [_digest(config.game_dir / name) for name in _COMPARED]
        except OSError:
            return set()
    if None in game[: len(SAVE_FILES)]:
        return set()

    matched: list[tuple[Backup, _State]] = []
    for backup in candidates:
        with FILE_LOCK:
            if stop():
                return set()
            try:
                state = _state(backup.path)
                if all(
                    _digest(backup.path / name) == digest
                    for name, digest in zip(_COMPARED, game)
                ):
                    matched.append((backup, state))
            except OSError:
                continue

    with FILE_LOCK:
        if stop() or not _unchanged(config.game_dir, game_state):
            return set()
        return {b.name for b, state in matched if _unchanged(b.path, state)}

def _digest(path: Path) -> bytes | None:
    try:
        with path.open("rb") as file:
            if not file.read(1):
                return None
            file.seek(0)
            return hashlib.file_digest(file, "sha256").digest()
    except FileNotFoundError:
        return None

def _state(folder: Path) -> _State:
    found = []
    for name in _COMPARED:
        try:
            info = (folder / name).stat()
        except FileNotFoundError:
            found.append(None)
        else:
            found.append((info.st_size, info.st_mtime_ns))
    return tuple(found)

def _unchanged(folder: Path, state: _State) -> bool:
    try:
        return _state(folder) == state
    except OSError:
        return False
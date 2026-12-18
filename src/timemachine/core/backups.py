"""Lists, creates, loads, edits and deletes backups."""

import datetime
import os
import shutil
import stat
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from pathlib import Path

from . import notes, trash
from .config import Config
from .errors import BackupError


SAVE_FILES = (
    "CCGameManager.dat",
    "CCGameManager2.dat",
    "CCLocalLevels.dat",
    "CCLocalLevels2.dat"
)
OPTIONAL_FILES = ("musiclibrary.dat", "CCPlatformerSave.dat")
ALL_FILES = SAVE_FILES + OPTIONAL_FILES
SAFETY_PREFIX = "pre-restore "


def check_game_files(game_dir: Path) -> tuple[list[str], list[str], list[str]]:
    found, required, optional = [], [], []
    for name in ALL_FILES:
        try:
            exists = (game_dir / name).is_file()
        except OSError:
            exists = False
        if exists:
            found.append(name)
        else:
            (required if name in SAVE_FILES else optional).append(name)
    return found, required, optional

_DROPPED_WHEN_GONE = ("CCPlatformerSave.dat",)
_TEMP_PREFIX = ".tm-"
_INVALID_CHARS = '<>:"/\\|?*'
_RESERVED = {"CON", "PRN", "AUX", "NUL"} | {
    f"{port}{number}" for port in ("COM", "LPT") for number in range(1, 10)
}

#>> Call this as: progress(done, total, message)
Progress = Callable[[int, int, str], None]

@dataclass(frozen=True)
class Backup:
    name: str
    path: Path
    modified: datetime.datetime
    size: int
    #>> File names: save files with content
    present: tuple[str, ...]
    #>> File names: save files that are 0 bytes
    empty: tuple[str, ...] = ()
    note: str = ""

    @property
    def missing(self)  -> tuple[str, ...]:
        return tuple(n for n in SAVE_FILES if n not in self.present)

    @property
    def complete(self) -> bool:
        return not self.missing

    @property
    def is_safety(self) -> bool:
        return _has_safety_prefix(self.name)

    @property
    def loadable(self) -> bool:
        return self.complete or (self.is_safety and bool(self.present))

def default_name(now: datetime.datetime | None = None) -> str:
    return (now or datetime.datetime.now()).strftime("%Y-%m-%d %H_%M")

def validate_name(name: str) -> str:
    name = name.strip()
    if not name:
        raise BackupError("Enter a Backup name.")
    if any(c in _INVALID_CHARS or ord(c) < 32 for c in name):
        raise BackupError(f"Names cannot contain {' '.join(_INVALID_CHARS)}")
    if name.endswith("."):
        raise BackupError("Names cannot end with a dot")
    if name.split(".")[0].strip().upper() in _RESERVED:
        raise BackupError(f"{name} is a name reserved by Windows")
    if name.lower().startswith(_TEMP_PREFIX):
        raise BackupError(f"Names cannot start with {_TEMP_PREFIX}")
    return name

def reject_safety_name(name: str) -> None:
    if _has_safety_prefix(name):
        raise BackupError(
            f"Names cannot start with '{SAFETY_PREFIX}', which marks safety backups"
        )

def backup_exists(config: Config, name: str) -> bool:
    return (config.backup_dir / validate_name(name)).exists()

#>> warn(message) reports folders and notes that could not be read
def list_backups(config: Config, warn: Callable[[str], None] | None = None) -> list[Backup]:
    try:
        if not stat.S_ISDIR(config.backup_dir.stat().st_mode):
            return []
        paths = list(config.backup_dir.iterdir())
    except FileNotFoundError:
        return []
    except OSError as error:
        raise BackupError(f"Could not read {config.backup_dir}: {_reason(error)}") from error
    found = []
    for path in paths:
        try:
            if _is_backup(config, path):
                found.append(replace(_describe(path), note=_note_of(path, warn)))
        except OSError as error:
            if warn:
                warn(f"Skipped {path.name}, it could not be read: {_reason(error)}")
    return sorted(found, key=lambda b: (b.modified, b.name), reverse=True)

def create_backup(
    config: Config,
    name: str,
    overwrite: bool = False,
    progress: Progress | None = None,
) -> Path:
    name = validate_name(name)
    reject_safety_name(name)
    _require_game_dir(config)
    names = _files_with_content(config.game_dir)
    missing = [n for n in SAVE_FILES if n not in names]
    if missing:
        raise BackupError(
            f"The game folder has missing or empty save files: {', '.join(missing)}"
        )

    target = config.backup_dir / name
    _refuse_if_interrupted(target)
    if target.exists():
        try:
            is_backup = _is_backup(config, target)
        except OSError as error:
            raise BackupError(f"Could not read {target}: {_reason(error)}") from error
        if not is_backup:
            raise BackupError(f"{target} exists and is not a backup. Pick another name.")
        if not overwrite:
            raise BackupError(f"{name} already exists.")

    _make_backup_dir(config)
    step = _stepper(progress, len(names))
    if not target.exists():
        _copy_to_new_folder(config.game_dir, target, names, step)
        return target

    staging = _temp_folder(config.backup_dir)
    try:
        _copy(config.game_dir, staging, names, step)
        stale = [n for n in _DROPPED_WHEN_GONE if n not in names]
        _swap_in(staging, target, names, remove=stale)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return target

def load_backup(config: Config, name: str, progress: Progress | None = None) -> str | None:
    backup = _find(config, name)
    if not backup.loadable:
        raise BackupError(f"{name} is incomplete. Missing: {', '.join(backup.missing)}")
    _require_game_dir(config)
    _refuse_if_interrupted(config.game_dir)

    current = _files_with_content(config.game_dir)
    step = _stepper(progress, len(current) + len(backup.present))
    safety = None
    if current:
        safety = _unused_safety_name(config)
        _copy_to_new_folder(config.game_dir, config.backup_dir / safety, current, step)

    staging = _temp_folder(config.game_dir)
    try:
        _copy(backup.path, staging, backup.present, step)
        _swap_in(staging, config.game_dir, backup.present)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return safety

def edit_backup(config: Config, name: str, new_name: str, note: str | None) -> str:
    backup = _find(config, name)
    if new_name != name:
        new_name = validate_name(new_name)
    if note is not None:
        note = notes.one_line(note)
    changed = note is not None and note != backup.note
    if changed:
        notes.clean_note(note)

    folder = backup.path
    if new_name != name:
        reject_safety_name(new_name)
        _refuse_if_interrupted(folder)
        folder = _rename(folder, new_name)
    if changed:
        try:
            notes.write_note(folder, note)
        except OSError as error:
            raise BackupError(
                f"Could not save the note of {new_name}: {_reason(error)}"
            ) from error
    return new_name

def delete_backup(config: Config, name: str, progress: Progress | None = None) -> int:
    backup = _find(config, name)
    step = _stepper(progress, len(backup.present + backup.empty))
    return _recycle(backup, step)

def delete_all_backups(config: Config, progress: Progress | None = None) -> int:
    found = list_backups(config)
    step = _stepper(progress, len(found))
    for backup in found:
        _recycle(backup, lambda message: None)
        step(f"Recycled {backup.name}")
    return len(found)

def _reason(error: OSError) -> str:
    reason = error.strerror or str(error)
    return f"{reason} ({error.filename})" if error.filename else reason

#>> Returns step(message), which counts one more file or backup done
def _stepper(progress: Progress | None, total: int) -> Callable[[str], None]:
    done = 0
    def step(message: str) -> None:
        nonlocal done
        done += 1
        if progress:
            progress(done, total, message)
    return step

def _mode(path: Path) -> int:
    try:
        return path.stat().st_mode
    except FileNotFoundError:
        return 0

def _files_in(folder: Path) -> list[str]:
    return [n for n in ALL_FILES if stat.S_ISREG(_mode(folder / n))]

def _files_with_content(folder: Path) -> list[str]:
    try:
        return [n for n in _files_in(folder) if (folder / n).stat().st_size > 0]
    except OSError as error:
        raise BackupError(f"Could not read {folder}: {_reason(error)}") from error

def _is_game_dir(config: Config, path: Path) -> bool:
    try:
        return path.samefile(config.game_dir)
    except OSError:
        return False

def _is_backup(config: Config, path: Path) -> bool:
    return (
        not path.name.startswith(_TEMP_PREFIX)
        and stat.S_ISDIR(_mode(path))
        and not _is_game_dir(config, path)
        and bool(_files_in(path))
    )

def _has_safety_prefix(name: str) -> bool:
    return name.casefold().startswith(SAFETY_PREFIX)

def _rename(folder: Path, name: str) -> Path:
    target = folder.with_name(name)
    if name.casefold() != folder.name.casefold() and os.path.lexists(target):
        raise BackupError(f"{name} already exists.")
    try:
        os.rename(folder, target)
    except OSError as error:
        raise BackupError(f"Could not rename {folder.name}: {_reason(error)}") from error
    return target

def _describe(path: Path) -> Backup:
    stats = {n: (path / n).stat() for n in _files_in(path)}
    return Backup(
        name=path.name,
        path=path,
        modified=datetime.datetime.fromtimestamp(max(s.st_mtime for s in stats.values())),
        size=sum(s.st_size for s in stats.values()),
        present=tuple(n for n, s in stats.items() if s.st_size > 0),
        empty=tuple(n for n, s in stats.items() if s.st_size == 0),
    )

def _note_of(path: Path, warn: Callable[[str], None] | None) -> str:
    try:
        return notes.read_note(path)
    except (OSError, ValueError) as error:
        if warn:
            reason = _reason(error) if isinstance(error, OSError) else error
            warn(f"Ignored the note of {path.name}, it could not be read: {reason}")
        return ""

def _find(config: Config, name: str) -> Backup:
    for backup in list_backups(config):
        if backup.name == name:
            return backup
    raise BackupError(f"There is no backup called {name!r} in {config.backup_dir}")

#>> step(message) is called after each recycled file
def _recycle(backup: Backup, step: Callable[[str], None]) -> bool:
    files = backup.present + backup.empty
    try:
        has_note = stat.S_ISREG(_mode(backup.path / notes.NOTE_FILE))
        extra = (notes.NOTE_FILE,) if has_note else ()
        ours = {file.casefold() for file in files + extra}
        linked = backup.path.is_symlink() or backup.path.is_junction()
        if not linked and all(p.name.casefold() in ours for p in backup.path.iterdir()):
            trash.to_trash(backup.path)
            for file in files:
                step(f"Recycled {backup.name}/{file}")
            return True
        for file in files:
            trash.to_trash(backup.path / file)
            step(f"Recycled {backup.name}/{file}")
        for file in extra:
            trash.to_trash(backup.path / file)
        if any(backup.path.iterdir()):
            return False
        trash.to_trash(backup.path)
    except OSError as error:
        raise BackupError(f"Could not delete {backup.name}: {_reason(error)}") from error
    return True

def _require_game_dir(config: Config) -> None:
    if not config.game_dir.is_dir():
        raise BackupError(f"Game folder not found: {config.game_dir}  (change it in Settings)")

def _refuse_if_interrupted(folder: Path) -> None:
    from .recovery import pending

    try:
        interrupted = pending(folder)
    except OSError as error:
        raise BackupError(f"Could not read {folder}: {_reason(error)}") from error
    if interrupted:
        raise BackupError(
            f"An interrupted operation left .tm-prev files in {folder}. "
            "Press Refresh in Backups (F2) to deal with them first."
        )

def _make_backup_dir(config: Config) -> None:
    try:
        config.backup_dir.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise BackupError(f"Could not create {config.backup_dir}: {_reason(error)}") from error

def _temp_folder(parent: Path) -> Path:
    folder = parent / f"{_TEMP_PREFIX}{uuid.uuid4().hex[:8]}"
    try:
        folder.mkdir()
    except OSError as error:
        raise BackupError(f"Could not write to {parent}: {_reason(error)}") from error
    return folder

#>> names: file names; step(message) is called after each copy
def _copy(source: Path, destination: Path, names: Iterable[str], step) -> None:
    for name in names:
        try:
            shutil.copyfile(source / name, destination / name)
        except OSError as error:
            raise BackupError(f"Could not copy {name}: {_reason(error)}") from error
        step(f"Copied {name}")

#>> names: file names; step(message) is called after each copy
def _copy_to_new_folder(source: Path, target: Path, names: Iterable[str], step) -> None:
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise BackupError(f"Could not create {target.parent}: {_reason(error)}") from error
    staging = _temp_folder(target.parent)
    try:
        _copy(source, staging, names, step)
        staging.rename(target)
    except OSError as error:
        raise BackupError(f"Could not create {target}: {_reason(error)}") from error
    finally:
        shutil.rmtree(staging, ignore_errors=True)

#>> names: file names to move in; remove: file names to take away
def _swap_in(
        staging: Path,
        destination: Path,
        names: Iterable[str],
        remove: Iterable[str] = ()
) -> None:
    set_aside: list[str] = []
    placed: list[str] = []
    try:
        for name in names:
            target = destination / name
            if target.exists():
                os.replace(target, destination / f"{name}.tm-prev")
                set_aside.append(name)
            os.replace(staging / name, target)
            placed.append(name)
        for name in remove:
            if (destination / name).exists():
                os.replace(destination / name, destination / f"{name}.tm-prev")
                set_aside.append(name)
    except OSError as error:
        try:
            for name in placed:
                if name not in set_aside:
                    (destination / name).unlink()
            for name in set_aside:
                os.replace(destination / f"{name}.tm-prev", destination / name)
        except OSError as second:
            raise BackupError(
                f"Replacing files failed and so did undoing it: {_reason(second)}. "
                f"The originals are the .tm-prev files in {destination}"
            ) from second
        raise BackupError(
            f"Replacing files failed, changes were rolled back: {_reason(error)}"
        ) from error
    for name in set_aside:
        try:
            (destination / f"{name}.tm-prev").unlink()
        except OSError:
            pass

def _unused_safety_name (config: Config) -> str:
    base = SAFETY_PREFIX + datetime.datetime.now().strftime("%Y-%m-%d %H_%M_%S")
    name, number = base, 1
    while (config.backup_dir / name).exists():
        number += 1
        name = f"{base} ({number})"
    return name
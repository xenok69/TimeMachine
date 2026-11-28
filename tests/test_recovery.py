"""Tests for recovery after interrupted operations."""

import _winapi
import datetime
import os
from pathlib import Path

import pytest

from conftest import read_saves, write_saves
from timemachine.core import recovery, trash
from timemachine.core.backups import BackupError, create_backup, load_backup
from timemachine.core.recovery import (
    clean_staging,
    find_interrupted,
    keep_current,
    pending,
    restore_previous,
)

MANAGER = "CCGameManager.dat"
LEVELS = "CCLocalLevels.dat"
STAGING = ".tm-0a1b2c3d"


def interrupt(folder: Path, names=(MANAGER, LEVELS), tag="before") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    for name in names:
        (folder / f"{name}.tm-prev").write_text(f"{tag}:{name}")
    return folder


def contents(folder: Path) -> dict[str, str]:
    return {p.name: p.read_text() for p in folder.iterdir() if p.is_file()}


def no_bin(monkeypatch):
    monkeypatch.setattr(trash, "supports_recycle_bin", lambda path: False)


def refuse_to_recycle(monkeypatch, name):
    working = trash.send2trash

    def flaky(path):
        if Path(path).name == name:
            raise PermissionError(13, "denied", path)
        working(path)

    monkeypatch.setattr(trash, "send2trash", flaky)


def test_find_interrupted_prevFiles_findsThemInAllFolders(config):
    #> Arrange
    interrupt(config.game_dir, (MANAGER,))
    write_saves(config.backup_dir / "half", "new")
    interrupt(config.backup_dir / "half", (LEVELS,))
    interrupt(config.backup_dir / "only prev")
    write_saves(config.backup_dir / "fine", "old")
    stamp = datetime.datetime(2026, 3, 4, 5, 6).timestamp()
    os.utime(config.game_dir / f"{MANAGER}.tm-prev", (stamp, stamp))

    #>> Act
    found = find_interrupted(config)

    #>>> Assert
    assert [item.folder for item in found] == [
        config.game_dir,
        config.backup_dir / "half",
        config.backup_dir / "only prev",
    ]
    assert found[0].files == ((MANAGER, datetime.datetime(2026, 3, 4, 5, 6)),)
    assert [name for name, _ in found[2].files] == [MANAGER, LEVELS]


def test_find_interrupted_noFolders_returnsEmpty(tmp_path, config):
    #>> Act
    found = find_interrupted(config)

    #>>> Assert
    assert found == []

    #>> Act
    item = pending(tmp_path / "nope")

    #>>> Assert
    assert item is None


def test_find_interrupted_unrelatedPrevFiles_returnsEmpty(config):
    #> Arrange
    (config.game_dir / "other.tm-prev").write_text("x")
    (config.game_dir / f"{MANAGER}.tm-prev").mkdir()
    interrupt(config.backup_dir / "one", ("notes.txt",))

    #>> Act
    found = find_interrupted(config)

    #>>> Assert
    assert found == []


def test_find_interrupted_gameInsideBackupFolder_reportsItOnce(tmp_path):
    #> Arrange
    from timemachine.core.config import Config

    game = interrupt(write_saves(tmp_path / "all" / "game", "live"))

    #>> Act
    found = find_interrupted(Config(game_dir=game, backup_dir=tmp_path / "all"))

    #>>> Assert
    assert [item.folder for item in found] == [game]


def test_find_interrupted_unreadableFolder_warnsAndFindsTheRest(config, monkeypatch):
    #> Arrange
    interrupt(config.backup_dir / "locked")
    interrupt(config.backup_dir / "open")
    real = recovery.pending

    def denied(folder):
        if folder.name == "locked":
            raise PermissionError(13, "denied", str(folder))
        return real(folder)

    monkeypatch.setattr(recovery, "pending", denied)
    warnings = []

    #>> Act
    found = find_interrupted(config, warn=warnings.append)

    #>>> Assert
    assert [item.folder.name for item in found] == ["open"]
    assert "locked" in warnings[0]


def test_restore_previous_interruptedFolder_restoresOldFiles(config, recycle_bin):
    #> Arrange
    game = interrupt(config.game_dir)
    (game / LEVELS).unlink()

    #>> Act
    restore_previous(pending(game))

    #>>> Assert
    assert (game / MANAGER).read_text() == f"before:{MANAGER}"
    assert (game / LEVELS).read_text() == f"before:{LEVELS}"
    assert contents(recycle_bin) == {MANAGER: f"live:{MANAGER}"}
    assert pending(game) is None


def test_keep_current_interruptedFolder_keepsCurrentFiles(config, recycle_bin):
    #> Arrange
    game = interrupt(config.game_dir)
    live = read_saves(game)

    #>> Act
    keep_current(pending(game))

    #>>> Assert
    assert read_saves(game) == live
    assert contents(recycle_bin) == {
        f"{name}.tm-prev": f"before:{name}" for name in (MANAGER, LEVELS)
    }
    assert pending(game) is None


def test_restore_previous_noRecycleBin_renamesCurrentFile(
    config, recycle_bin, monkeypatch
):
    #> Arrange
    no_bin(monkeypatch)
    game = interrupt(config.game_dir, (MANAGER,))
    (game / f"{MANAGER}.tm-replaced").write_text("older")

    #>> Act
    restore_previous(pending(game))

    #>>> Assert
    assert (game / MANAGER).read_text() == f"before:{MANAGER}"
    assert (game / f"{MANAGER}.tm-replaced").read_text() == "older"
    assert (game / f"{MANAGER}.tm-replaced (2)").read_text() == f"live:{MANAGER}"
    assert pending(game) is None
    assert not recycle_bin.exists()


def test_keep_current_noRecycleBin_renamesPreviousFile(
    config, recycle_bin, monkeypatch
):
    #> Arrange
    no_bin(monkeypatch)
    game = interrupt(config.game_dir, (MANAGER,))
    (game / f"{MANAGER}.tm-kept").write_text("older")

    #>> Act
    keep_current(pending(game))

    #>>> Assert
    assert (game / MANAGER).read_text() == f"live:{MANAGER}"
    assert (game / f"{MANAGER}.tm-kept").read_text() == "older"
    assert (game / f"{MANAGER}.tm-kept (2)").read_text() == f"before:{MANAGER}"
    assert pending(game) is None
    assert not recycle_bin.exists()


@pytest.mark.parametrize(
    "action, stuck", [(restore_previous, LEVELS), (keep_current, f"{LEVELS}.tm-prev")]
)
def test_restore_and_keep_failedRecycle_leavesFiles(config, recycle_bin, monkeypatch, action, stuck):
    #> Arrange
    game = interrupt(config.game_dir)
    refuse_to_recycle(monkeypatch, stuck)

    #>> Act #>>> Assert
    with pytest.raises(BackupError, match="Recycle Bin"):
        action(pending(game))

    assert (game / LEVELS).read_text() == f"live:{LEVELS}"
    assert (game / f"{LEVELS}.tm-prev").read_text() == f"before:{LEVELS}"
    everything = [*contents(game).values(), *contents(recycle_bin).values()]
    for name in (MANAGER, LEVELS):
        assert f"live:{name}" in everything
        assert f"before:{name}" in everything
    assert [name for name, _ in pending(game).files] == [LEVELS]


def test_restore_previous_failedRename_keepsBothVersions(config, recycle_bin, monkeypatch):
    #> Arrange
    game = interrupt(config.game_dir, (MANAGER,))

    real = os.rename

    def fail(source, target):
        if str(source).endswith(".tm-prev"):
            raise PermissionError(13, "denied", str(source))
        real(source, target)

    item = pending(game)
    monkeypatch.setattr(recovery.os, "rename", fail)

    #>> Act #>>> Assert
    with pytest.raises(BackupError, match=MANAGER):
        restore_previous(item)

    assert (game / f"{MANAGER}.tm-prev").read_text() == f"before:{MANAGER}"
    assert contents(recycle_bin) == {MANAGER: f"live:{MANAGER}"}


@pytest.mark.parametrize("action", [restore_previous, keep_current])
def test_restore_and_keep_staleReport_touchesNothing(config, recycle_bin, action):
    #> Arrange
    game = interrupt(config.game_dir, (MANAGER,))
    item = pending(game)
    (game / f"{MANAGER}.tm-prev").unlink()

    #>> Act
    action(item)

    #>>> Assert
    assert (game / MANAGER).read_text() == f"live:{MANAGER}"
    assert not recycle_bin.exists()


def test_load_backup_pendingRecovery_raises(config):
    #> Arrange
    write_saves(config.backup_dir / "one", "old")
    game = interrupt(config.game_dir, (MANAGER,))
    live = read_saves(game)

    #>> Act #>>> Assert
    with pytest.raises(BackupError, match="interrupted"):
        load_backup(config, "one")

    assert read_saves(game) == live
    assert (game / f"{MANAGER}.tm-prev").read_text() == f"before:{MANAGER}"
    assert [p.name for p in config.backup_dir.iterdir()] == ["one"]


@pytest.mark.parametrize("saves", [True, False])
@pytest.mark.parametrize("overwrite", [True, False])
def test_create_backup_pendingRecovery_raises(config, saves, overwrite):
    #> Arrange
    target = config.backup_dir / "one"
    if saves:
        write_saves(target, "old")
    interrupt(target, (MANAGER,))
    before = contents(target)

    #>> Act #>>> Assert
    with pytest.raises(BackupError, match="interrupted"):
        create_backup(config, "one", overwrite=overwrite)

    assert contents(target) == before


def test_clean_staging_mixedFolders_recyclesOnlyStagingFolders(config, recycle_bin):
    #> Arrange
    backups = config.backup_dir
    in_backups = write_saves(backups / STAGING, "staged")
    in_game = write_saves(config.game_dir / ".tm-ffffffff", "staged")
    kept = [
        write_saves(backups / ".tm-notes", "mine"),
        write_saves(backups / ".tm-0a1b2c3", "mine"),
        write_saves(backups / ".tm-0a1b2c3d4", "mine"),
        write_saves(backups / "one", "old"),
        write_saves(config.game_dir / ".tm-11111111", "mine", (MANAGER, "photo.png")),
    ]
    nested = write_saves(backups / ".tm-22222222", "mine")
    (nested / "CCLocalLevels2.dat").unlink()
    (nested / "CCLocalLevels2.dat").mkdir()
    (backups / ".tm-33333333").write_text("a file")

    #>> Act
    recycled = clean_staging(config)

    #>>> Assert
    assert sorted(recycled) == sorted([in_backups, in_game])
    assert not in_backups.exists() and not in_game.exists()
    assert (recycle_bin / STAGING).is_dir()
    assert all(folder.is_dir() for folder in [*kept, nested])
    assert (backups / ".tm-33333333").is_file()


def test_clean_staging_linkedFolder_leavesIt(tmp_path, config, recycle_bin):
    #> Arrange
    elsewhere = write_saves(tmp_path / "elsewhere", "mine")
    config.backup_dir.mkdir()
    _winapi.CreateJunction(str(elsewhere), str(config.backup_dir / STAGING))

    #>> Act
    recycled = clean_staging(config)

    #>>> Assert
    assert recycled == []
    assert (config.backup_dir / STAGING).exists()
    assert read_saves(elsewhere)


def test_clean_staging_noRecycleBin_skipsAndLogs(config, monkeypatch):
    #> Arrange
    no_bin(monkeypatch)
    folder = write_saves(config.backup_dir / STAGING, "staged")
    lines = []

    #>> Act
    recycled = clean_staging(config, log=lines.append)

    #>>> Assert
    assert recycled == []
    assert read_saves(folder)
    assert STAGING in lines[0]


def test_clean_staging_oneFailedRecycle_logsAndContinues(config, monkeypatch):
    #> Arrange
    stuck = write_saves(config.backup_dir / STAGING, "staged")
    other = write_saves(config.backup_dir / ".tm-ffffffff", "staged")
    refuse_to_recycle(monkeypatch, STAGING)
    lines = []

    #>> Act
    recycled = clean_staging(config, log=lines.append)

    #>>> Assert
    assert recycled == [other]
    assert read_saves(stuck)
    assert STAGING in lines[0]

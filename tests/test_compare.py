"""Tests for matching backups against the game saves."""

import hashlib
from pathlib import Path

import pytest

from conftest import USUAL_FILES, write_saves
from timemachine.core import compare
from timemachine.core.backups import SAVE_FILES, list_backups

PLATFORMER = "CCPlatformerSave.dat"


def copy_game(config, name, names=USUAL_FILES) -> Path:
    folder = config.backup_dir / name
    folder.mkdir(parents=True)
    for file in names:
        (folder / file).write_bytes((config.game_dir / file).read_bytes())
    return folder


def matching(config) -> set[str]:
    return compare.current_backups(config, list_backups(config))


# action(path) runs after each file the comparison hashes
def after_each_read(monkeypatch, action):
    real = hashlib.file_digest

    def digest(file, *args):
        result = real(file, *args)
        action(Path(file.name))
        return result

    monkeypatch.setattr(hashlib, "file_digest", digest)


def test_current_backups_identicalBackup_returnsIt(config):
    #> Arrange
    copy_game(config, "same")
    write_saves(config.backup_dir / "other", "old")

    #>> Act
    result = matching(config)

    #>>> Assert
    assert result == {"same"}


@pytest.mark.parametrize("changed", SAVE_FILES)
def test_current_backups_oneChangedSaveFile_excludesBackup(config, changed):
    #> Arrange
    folder = copy_game(config, "one")
    content = (folder / changed).read_bytes()
    (folder / changed).write_bytes(content[::-1])

    #>> Act
    result = matching(config)

    #>>> Assert
    assert result == set()


@pytest.mark.parametrize("music", ["different", None])
def test_current_backups_differentMusicLibrary_stillMatches(config, music):
    #> Arrange
    folder = copy_game(config, "one")
    if music is None:
        (folder / "musiclibrary.dat").unlink()
    else:
        (folder / "musiclibrary.dat").write_text(music)

    #>> Act
    result = matching(config)

    #>>> Assert
    assert result == {"one"}


@pytest.mark.parametrize("side", ["game", "backup"])
def test_current_backups_platformerSaveOnOneSide_excludesBackup(config, side):
    #> Arrange
    folder = copy_game(config, "one")
    where = config.game_dir if side == "game" else folder
    (where / PLATFORMER).write_text("platformer")

    #>> Act
    result = matching(config)

    #>>> Assert
    assert result == set()


def test_current_backups_samePlatformerSave_returnsBackup(config):
    #> Arrange
    (config.game_dir / PLATFORMER).write_text("platformer")
    copy_game(config, "one", USUAL_FILES + (PLATFORMER,))

    #>> Act
    result = matching(config)

    #>>> Assert
    assert result == {"one"}


def test_current_backups_emptyPlatformerSave_treatsAsAbsent(config):
    #> Arrange
    folder = copy_game(config, "one")
    (folder / PLATFORMER).touch()

    #>> Act
    result = matching(config)

    #>>> Assert
    assert result == {"one"}


def test_current_backups_incompleteBackup_excludesIt(config):
    #> Arrange
    copy_game(config, "pre-restore partial", SAVE_FILES[:3])
    (config.game_dir / SAVE_FILES[3]).unlink()

    #>> Act
    result = matching(config)

    #>>> Assert
    assert result == set()


def test_current_backups_backupEmptiedAfterListing_excludesIt(config):
    #> Arrange
    folder = copy_game(config, "one")
    (config.game_dir / SAVE_FILES[0]).write_bytes(b"")
    listed = list_backups(config)
    (folder / SAVE_FILES[0]).write_bytes(b"")

    #>> Act
    result = compare.current_backups(config, listed)

    #>>> Assert
    assert result == set()


def test_current_backups_unreadableBackup_excludesOnlyThatOne(config, monkeypatch):
    #> Arrange
    copy_game(config, "good")
    bad = copy_game(config, "bad")
    listed = list_backups(config)
    real = Path.open

    def refuse(path, *args, **kwargs):
        if path.parent == bad:
            raise PermissionError(13, "Access is denied", str(path))
        return real(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", refuse)

    #>> Act
    result = compare.current_backups(config, listed)

    #>>> Assert
    assert result == {"good"}


def test_current_backups_unreadableGameFile_returnsEmpty(config, monkeypatch):
    #> Arrange
    copy_game(config, "one")
    listed = list_backups(config)
    real = Path.open

    def refuse(path, *args, **kwargs):
        if path.parent == config.game_dir:
            raise PermissionError(13, "Access is denied", str(path))
        return real(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", refuse)

    #>> Act
    result = compare.current_backups(config, listed)

    #>>> Assert
    assert result == set()


def test_current_backups_removedBackup_returnsEmpty(config):
    #> Arrange
    folder = copy_game(config, "one")
    listed = list_backups(config)
    for path in folder.iterdir():
        path.unlink()
    folder.rmdir()

    #>> Act
    result = compare.current_backups(config, listed)

    #>>> Assert
    assert result == set()


def test_current_backups_severalBackups_hashesGameFilesOnce(config, monkeypatch):
    #> Arrange
    copy_game(config, "one")
    copy_game(config, "two")
    read = []

    def note(path):
        assert compare.FILE_LOCK.locked()
        read.append(path)

    after_each_read(monkeypatch, note)

    #>> Act
    result = matching(config)

    #>>> Assert
    assert result == {"one", "two"}
    assert len([p for p in read if p.parent == config.game_dir]) == len(SAVE_FILES)
    assert not compare.FILE_LOCK.locked()


def test_current_backups_gameSavedMidway_returnsEmpty(config, monkeypatch):
    #> Arrange
    copy_game(config, "one")

    def save(path):
        if path.parent != config.game_dir:
            (config.game_dir / SAVE_FILES[0]).write_text("newer progress")

    after_each_read(monkeypatch, save)

    #>> Act
    result = matching(config)

    #>>> Assert
    assert result == set()


def test_current_backups_backupChangedAfterRead_excludesIt(config, monkeypatch):
    #> Arrange
    first = copy_game(config, "one")
    second = copy_game(config, "two")
    seen = []

    def overwrite_the_other(path):
        if path.parent in (first, second) and path.parent not in seen:
            if seen:
                (seen[0] / SAVE_FILES[0]).write_text("overwritten since")
            seen.append(path.parent)

    after_each_read(monkeypatch, overwrite_the_other)

    #>> Act
    result = matching(config)

    #>>> Assert
    assert result == {seen[1].name}


def test_current_backups_stopRequested_readsNothing(config, monkeypatch):
    #> Arrange
    copy_game(config, "one")
    read = []
    after_each_read(monkeypatch, read.append)

    #>> Act
    result = compare.current_backups(config, list_backups(config), stop=lambda: True)

    #>>> Assert
    assert result == set()
    assert read == []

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


def test_identical_backup_matches(config):
    #> Arrange
    copy_game(config, "same")
    write_saves(config.backup_dir / "other", "old")

    #>> Act
    result = matching(config)

    #>>> Assert
    assert result == {"same"}


@pytest.mark.parametrize("changed", SAVE_FILES)
def test_one_changed_save_file_does_not_match(config, changed):
    #> Arrange
    folder = copy_game(config, "one")
    content = (folder / changed).read_bytes()
    (folder / changed).write_bytes(content[::-1])

    #>> Act
    result = matching(config)

    #>>> Assert
    assert result == set()


@pytest.mark.parametrize("music", ["different", None])
def test_music_library_is_ignored(config, music):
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
def test_platformer_save_on_one_side_only_does_not_match(config, side):
    #> Arrange
    folder = copy_game(config, "one")
    where = config.game_dir if side == "game" else folder
    (where / PLATFORMER).write_text("platformer")

    #>> Act
    result = matching(config)

    #>>> Assert
    assert result == set()


def test_same_platformer_save_matches(config):
    #> Arrange
    (config.game_dir / PLATFORMER).write_text("platformer")
    copy_game(config, "one", USUAL_FILES + (PLATFORMER,))

    #>> Act
    result = matching(config)

    #>>> Assert
    assert result == {"one"}


def test_empty_platformer_save_counts_as_absent(config):
    #> Arrange
    folder = copy_game(config, "one")
    (folder / PLATFORMER).touch()

    #>> Act
    result = matching(config)

    #>>> Assert
    assert result == {"one"}


def test_incomplete_never_matches(config):
    #> Arrange
    copy_game(config, "pre-restore partial", SAVE_FILES[:3])
    (config.game_dir / SAVE_FILES[3]).unlink()

    #>> Act
    result = matching(config)

    #>>> Assert
    assert result == set()


def test_backup_emptied_since_the_listing_does_not_match(config):
    #> Arrange
    folder = copy_game(config, "one")
    (config.game_dir / SAVE_FILES[0]).write_bytes(b"")
    listed = list_backups(config)
    (folder / SAVE_FILES[0]).write_bytes(b"")

    #>> Act
    result = compare.current_backups(config, listed)

    #>>> Assert
    assert result == set()


def test_read_error_excludes_only_that_backup(config, monkeypatch):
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


def test_unreadable_game_file_matches_nothing(config, monkeypatch):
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


def test_removed_backup_does_not_raise(config):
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


def test_game_files_are_hashed_once_under_the_lock(config, monkeypatch):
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


def test_game_saved_during_the_comparison_matches_nothing(config, monkeypatch):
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


def test_backup_changed_after_it_was_read_is_not_marked(config, monkeypatch):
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


def test_stop_ends_the_comparison_without_reading(config, monkeypatch):
    #> Arrange
    copy_game(config, "one")
    read = []
    after_each_read(monkeypatch, read.append)

    #>> Act
    result = compare.current_backups(config, list_backups(config), stop=lambda: True)

    #>>> Assert
    assert result == set()
    assert read == []

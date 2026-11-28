"""Tests for listing, creating, loading and deleting backups."""

import _winapi
import datetime
import os
import shutil
from pathlib import Path

import pytest

from conftest import USUAL_FILES, read_saves, write_saves
from timemachine.core import backups, trash
from timemachine.core.backups import (
    SAVE_FILES,
    BackupError,
    create_backup,
    default_name,
    delete_all_backups,
    delete_backup,
    list_backups,
    load_backup,
    validate_name,
)
from timemachine.core.config import Config

real_supports_recycle_bin = trash.supports_recycle_bin


def fail_on_copy(monkeypatch, number):
    real, calls = shutil.copyfile, []

    def flaky(src, dst):
        calls.append(src)
        if len(calls) == number:
            raise PermissionError(13, "denied", str(dst))
        return real(src, dst)

    monkeypatch.setattr(backups.shutil, "copyfile", flaky)


@pytest.mark.parametrize(
    "name",
    ["", "   ", ".", "..", "CON", "nul.txt", "a/b", "a\\b", "a:b", "x?", "dot.", ".tm-x", "a\x01"],
)
def test_bad_names_are_rejected(name):
    #>> Act #>>> Assert
    with pytest.raises(BackupError):
        validate_name(name)


def test_good_name_is_stripped():
    #>> Act
    result = validate_name("  my backup 1.0 ")

    #>>> Assert
    assert result == "my backup 1.0"


def test_default_name_uses_calendar_year():
    #>> Act
    result = default_name(datetime.datetime(2027, 1, 1, 9, 5))

    #>>> Assert
    assert result == "2027-01-01 09_05"


def test_create_copies_all_files_and_reports_progress(config):
    #> Arrange
    seen = []

    #>> Act
    target = create_backup(config, "one", progress=lambda d, t, m: seen.append((d, t)))

    #>>> Assert
    assert read_saves(target) == read_saves(config.game_dir)
    assert seen[-1] == (5, 5)


def test_create_with_missing_game_file_leaves_nothing(config):
    #> Arrange
    (config.game_dir / "CCLocalLevels2.dat").unlink()

    #>> Act #>>> Assert
    with pytest.raises(BackupError, match="CCLocalLevels2.dat"):
        create_backup(config, "one")
    assert not (config.backup_dir / "one").exists()


def test_music_library_is_optional(config):
    #> Arrange
    (config.game_dir / "musiclibrary.dat").unlink()

    #>> Act
    create_backup(config, "one")
    [backup] = list_backups(config)

    #>>> Assert
    assert backup.complete and backup.missing == ()


@pytest.mark.parametrize("gone", ["missing", "empty"])
def test_overwrite_keeps_a_music_library_the_game_cannot_supply(config, gone):
    #> Arrange
    write_saves(config.backup_dir / "one", "old")
    library = config.game_dir / "musiclibrary.dat"
    if gone == "missing":
        library.unlink()
    else:
        library.write_bytes(b"")

    #>> Act
    create_backup(config, "one", overwrite=True)

    #>>> Assert
    kept = config.backup_dir / "one" / "musiclibrary.dat"
    assert kept.read_text() == "old:musiclibrary.dat"


def test_create_without_game_folder_fails(tmp_path):
    #>> Act #>>> Assert
    with pytest.raises(BackupError, match="Game folder"):
        create_backup(Config(tmp_path / "nope", tmp_path / "b"), "one")


def test_create_existing_needs_overwrite(config):
    #> Arrange
    create_backup(config, "one")

    #>> Act #>>> Assert
    with pytest.raises(BackupError, match="already exists"):
        create_backup(config, "one")


def test_overwrite_replaces_contents(config):
    #> Arrange
    write_saves(config.backup_dir / "one", "old")

    #>> Act
    create_backup(config, "one", overwrite=True)

    #>>> Assert
    assert read_saves(config.backup_dir / "one") == read_saves(config.game_dir)
    assert [p.name for p in config.backup_dir.iterdir()] == ["one"]


def test_overwrite_keeps_unrelated_files_in_the_backup(config):
    #> Arrange
    write_saves(config.backup_dir / "one", "old")
    (config.backup_dir / "one" / "notes.txt").write_text("mine")

    #>> Act
    create_backup(config, "one", overwrite=True)

    #>>> Assert
    assert (config.backup_dir / "one" / "notes.txt").read_text() == "mine"


def test_failed_overwrite_keeps_old_backup(config, monkeypatch):
    #> Arrange
    old = write_saves(config.backup_dir / "one", "old")
    before = read_saves(old)
    fail_on_copy(monkeypatch, 3)

    #>> Act #>>> Assert
    with pytest.raises(BackupError):
        create_backup(config, "one", overwrite=True)
    assert read_saves(old) == before
    assert [p.name for p in config.backup_dir.iterdir()] == ["one"]


def test_folder_that_is_not_a_backup_is_never_overwritten(config):
    #> Arrange
    other = config.backup_dir / "Photos"
    other.mkdir(parents=True)
    (other / "cat.png").write_text("meow")

    #>> Act #>>> Assert
    with pytest.raises(BackupError, match="not a backup"):
        create_backup(config, "Photos", overwrite=True)
    assert (other / "cat.png").exists()


def test_game_folder_cannot_be_used_as_a_backup(config):
    #> Arrange
    inside = Config(config.game_dir, config.game_dir.parent)

    #>> Act #>>> Assert
    with pytest.raises(BackupError):
        create_backup(inside, "GeometryDash", overwrite=True)
    assert len(read_saves(config.game_dir)) == 5


def test_list_shows_only_backups_newest_first(config):
    #> Arrange
    import os

    old = write_saves(config.backup_dir / "old", "a")
    partial = write_saves(config.backup_dir / "partial", "b", SAVE_FILES[:2])
    (config.backup_dir / "Photos").mkdir()
    (config.backup_dir / "file.txt").write_text("x")
    for folder, stamp in ((old, 1_000_000), (partial, 2_000_000)):
        for file in folder.iterdir():
            os.utime(file, (stamp, stamp))

    #>> Act
    found = list_backups(config)

    #>>> Assert
    assert [b.name for b in found] == ["partial", "old"]
    assert found[0].complete is False
    assert found[0].missing == SAVE_FILES[2:]
    assert found[1].complete is True
    assert found[1].size > 0


def test_list_missing_directory_is_empty(config):
    #>> Act
    result = list_backups(config)

    #>>> Assert
    assert result == []


def test_list_never_includes_game_folder(config):
    #> Arrange
    inside = Config(config.game_dir, config.game_dir.parent)

    #>> Act
    result = list_backups(inside)

    #>>> Assert
    assert result == []


@pytest.mark.parametrize("check", ["_is_backup", "_describe"])
def test_unreadable_folder_is_skipped(config, monkeypatch, check):
    #> Arrange
    write_saves(config.backup_dir / "good", "a")
    write_saves(config.backup_dir / "bad", "b")
    real = getattr(backups, check)

    def locked(*args):
        if args[-1].name == "bad":
            raise PermissionError(13, "denied", str(args[-1]))
        return real(*args)

    monkeypatch.setattr(backups, check, locked)
    warnings = []

    #>> Act
    found = list_backups(config, warn=warnings.append)

    #>>> Assert
    assert [b.name for b in found] == ["good"]
    assert len(warnings) == 1
    assert "bad" in warnings[0]

    #>> Act
    found_without_warn = list_backups(config)

    #>>> Assert
    assert [b.name for b in found_without_warn] == ["good"]


def test_unreadable_backup_directory_still_fails(config, monkeypatch):
    #> Arrange
    config.backup_dir.mkdir()

    def locked(self):
        raise PermissionError(13, "denied", str(self))

    monkeypatch.setattr(backups.Path, "iterdir", locked)

    #>> Act #>>> Assert
    with pytest.raises(BackupError, match="Could not read"):
        list_backups(config, warn=pytest.fail)


# denied(path) returns True for the paths to lock
def deny(monkeypatch, denied):
    real_stat = Path.stat

    def locked_stat(self, **kwargs):
        if denied(self):
            raise PermissionError(13, "denied", str(self))
        return real_stat(self, **kwargs)

    monkeypatch.setattr(Path, "stat", locked_stat)
    for check in ("exists", "isdir", "isfile"):

        def quiet(path, real=getattr(os.path, check)):
            return not denied(Path(path)) and real(path)

        monkeypatch.setattr(os.path, check, quiet)


@pytest.mark.parametrize(
    "denied",
    [lambda p: p.parent.name == "bad", lambda p: p.name == "bad"],
    ids=["files", "folder"],
)
def test_denied_folder_is_reported(config, monkeypatch, denied):
    #> Arrange
    write_saves(config.backup_dir / "good", "a")
    write_saves(config.backup_dir / "bad", "b")
    deny(monkeypatch, denied)
    warnings = []

    #>> Act
    found = list_backups(config, warn=warnings.append)

    #>>> Assert
    assert [b.name for b in found] == ["good"]
    assert len(warnings) == 1
    assert "bad" in warnings[0]


def test_backup_directory_that_cannot_be_statted_fails(config, monkeypatch):
    #> Arrange
    config.backup_dir.mkdir()
    deny(monkeypatch, lambda p: p == config.backup_dir)

    #>> Act #>>> Assert
    with pytest.raises(BackupError, match="Could not read"):
        list_backups(config)


def test_backup_directory_that_is_a_file_lists_nothing(config):
    #> Arrange
    config.backup_dir.write_text("x")

    #>> Act
    result = list_backups(config)

    #>>> Assert
    assert result == []


@pytest.mark.parametrize("operation", ["create", "load"])
def test_denied_game_file_stops_the_operation(config, monkeypatch, operation):
    #> Arrange
    write_saves(config.backup_dir / "one", "old")
    live = read_saves(config.game_dir)
    with monkeypatch.context() as patch:
        deny(patch, lambda p: p == config.game_dir / SAVE_FILES[0])

        #>> Act #>>> Assert
        with pytest.raises(BackupError, match="Could not read"):
            if operation == "create":
                create_backup(config, "two")
            else:
                load_backup(config, "one")
    assert read_saves(config.game_dir) == live
    assert [p.name for p in config.backup_dir.iterdir()] == ["one"]


def test_overwriting_a_denied_backup_stops(config, monkeypatch):
    #> Arrange
    target = write_saves(config.backup_dir / "one", "old")
    kept = read_saves(target)
    with monkeypatch.context() as patch:
        deny(patch, lambda p: p.parent == target)

        #>> Act #>>> Assert
        with pytest.raises(BackupError, match="Could not read"):
            create_backup(config, "one", overwrite=True)
    assert read_saves(target) == kept


def test_load_replaces_saves_and_keeps_a_safety_copy(config):
    #> Arrange
    write_saves(config.backup_dir / "one", "old")
    live = read_saves(config.game_dir)

    #>> Act
    safety = load_backup(config, "one")

    #>>> Assert
    assert read_saves(config.game_dir) == read_saves(config.backup_dir / "one")
    assert safety.startswith("pre-restore ")
    assert read_saves(config.backup_dir / safety) == live
    assert next(b for b in list_backups(config) if b.name == safety).is_safety
    assert sorted(p.name for p in config.game_dir.iterdir()) == sorted(USUAL_FILES)


def test_two_loads_in_one_second_keep_both_safety_copies(config):
    #> Arrange
    write_saves(config.backup_dir / "one", "old")

    #>> Act
    first = load_backup(config, "one")
    second = load_backup(config, "one")

    #>>> Assert
    assert first != second


def test_load_into_empty_game_folder_needs_no_safety_copy(config):
    #> Arrange
    write_saves(config.backup_dir / "one", "old")
    for name in USUAL_FILES:
        (config.game_dir / name).unlink()

    #>> Act
    safety = load_backup(config, "one")

    #>>> Assert
    assert safety is None
    assert len(read_saves(config.game_dir)) == 5


def test_incomplete_backup_is_not_loaded(config):
    #> Arrange
    write_saves(config.backup_dir / "one", "old", SAVE_FILES[:3])
    live = read_saves(config.game_dir)

    #>> Act #>>> Assert
    with pytest.raises(BackupError, match="CCLocalLevels2.dat"):
        load_backup(config, "one")
    assert read_saves(config.game_dir) == live


@pytest.mark.parametrize("failing_copy", [3, 8])
def test_failed_copy_leaves_game_untouched(config, monkeypatch, failing_copy):
    #> Arrange
    write_saves(config.backup_dir / "one", "old")
    live = read_saves(config.game_dir)
    fail_on_copy(monkeypatch, failing_copy)

    #>> Act #>>> Assert
    with pytest.raises(BackupError):
        load_backup(config, "one")
    assert read_saves(config.game_dir) == live
    assert sorted(p.name for p in config.game_dir.iterdir()) == sorted(USUAL_FILES)


def test_failed_swap_rolls_back(config, monkeypatch):
    #> Arrange
    write_saves(config.backup_dir / "one", "old")
    (config.game_dir / "musiclibrary.dat").unlink()
    live = read_saves(config.game_dir)
    real, calls = backups.os.replace, []

    def flaky(src, dst):
        calls.append(src)
        if len(calls) == 6:
            raise PermissionError(13, "denied", str(dst))
        return real(src, dst)

    monkeypatch.setattr(backups.os, "replace", flaky)

    #>> Act #>>> Assert
    with pytest.raises(BackupError, match="rolled back"):
        load_backup(config, "one")
    assert read_saves(config.game_dir) == live
    assert sorted(p.name for p in config.game_dir.iterdir()) == sorted(live)


def test_delete_removes_backup(config):
    #> Arrange
    write_saves(config.backup_dir / "one", "old")

    #>> Act
    result = delete_backup(config, "one")

    #>>> Assert
    assert result is True
    assert not (config.backup_dir / "one").exists()
    assert config.backup_dir.exists()


def test_delete_keeps_unrelated_files(config):
    #> Arrange
    write_saves(config.backup_dir / "one", "old")
    (config.backup_dir / "one" / "notes.txt").write_text("mine")

    #>> Act
    result = delete_backup(config, "one")

    #>>> Assert
    assert result is False
    assert [p.name for p in (config.backup_dir / "one").iterdir()] == ["notes.txt"]


@pytest.mark.parametrize("name", [".", "..", "missing", "a/b"])
def test_delete_rejects_anything_but_a_backup(config, name):
    #> Arrange
    write_saves(config.backup_dir / "one", "old")

    #>> Act #>>> Assert
    with pytest.raises(BackupError):
        delete_backup(config, name)
    assert (config.backup_dir / "one").exists()


def test_delete_all_leaves_everything_else(config):
    #> Arrange
    write_saves(config.backup_dir / "one", "a")
    write_saves(config.backup_dir / "two", "b")
    (config.backup_dir / "Photos").mkdir()
    (config.backup_dir / "file.txt").write_text("x")

    #>> Act
    result = delete_all_backups(config)

    #>>> Assert
    assert result == 2
    assert sorted(p.name for p in config.backup_dir.iterdir()) == ["Photos", "file.txt"]


def test_delete_all_never_touches_game_folder(config):
    #> Arrange
    inside = Config(config.game_dir, config.game_dir.parent)

    #>> Act
    result = delete_all_backups(inside)

    #>>> Assert
    assert result == 0
    assert len(read_saves(config.game_dir)) == 5


def test_delete_sends_whole_folder_to_bin(config, recycle_bin):
    #> Arrange
    saved = read_saves(write_saves(config.backup_dir / "one", "old"))

    #>> Act
    result = delete_backup(config, "one")

    #>>> Assert
    assert result is True
    assert not (config.backup_dir / "one").exists()
    assert read_saves(recycle_bin / "one") == saved


def test_delete_ignores_the_case_of_file_names(config, recycle_bin):
    #> Arrange
    folder = write_saves(config.backup_dir / "one", "old")
    (folder / "CCGameManager.dat").rename(folder / "ccgamemanager.DAT")

    #>> Act
    result = delete_backup(config, "one")

    #>>> Assert
    assert result is True
    assert (recycle_bin / "one" / "CCGameManager.dat").exists()


def test_delete_recycles_only_our_files(config, recycle_bin):
    #> Arrange
    folder = write_saves(config.backup_dir / "one", "old")
    (folder / "notes.txt").write_text("mine")

    #>> Act
    result = delete_backup(config, "one")

    #>>> Assert
    assert result is False
    assert [p.name for p in folder.iterdir()] == ["notes.txt"]
    assert sorted(p.name for p in recycle_bin.iterdir()) == sorted(USUAL_FILES)


def test_delete_of_a_linked_folder_recycles_the_files_behind_it(config, recycle_bin, tmp_path):
    #> Arrange
    target = write_saves(tmp_path / "target", "old")
    config.backup_dir.mkdir()
    _winapi.CreateJunction(str(target), str(config.backup_dir / "one"))

    #>> Act
    result = delete_backup(config, "one")

    #>>> Assert
    assert result is True
    assert not os.path.lexists(config.backup_dir / "one")
    assert list(target.iterdir()) == []
    assert all((recycle_bin / name).is_file() for name in USUAL_FILES)


def fail_to_recycle(monkeypatch):
    def refuse(path):
        raise OSError(None, "the shell said no", path)

    monkeypatch.setattr(trash, "send2trash", refuse)


@pytest.mark.parametrize("extra", [False, True])
def test_failed_recycle_deletes_nothing(config, monkeypatch, extra):
    #> Arrange
    folder = write_saves(config.backup_dir / "one", "old")
    if extra:
        (folder / "notes.txt").write_text("mine")
    before = sorted(p.name for p in folder.iterdir())
    fail_to_recycle(monkeypatch)

    #>> Act #>>> Assert
    with pytest.raises(BackupError, match="the shell said no"):
        delete_backup(config, "one")

    #>> Act #>>> Assert
    with pytest.raises(BackupError, match="the shell said no"):
        delete_all_backups(config)
    assert sorted(p.name for p in folder.iterdir()) == before


def test_recycle_that_leaves_the_item_is_an_error(config, monkeypatch):
    #> Arrange
    write_saves(config.backup_dir / "one", "old")
    monkeypatch.setattr(trash, "send2trash", lambda path: None)

    #>> Act #>>> Assert
    with pytest.raises(BackupError, match="Recycle Bin"):
        delete_backup(config, "one")


def test_no_recycle_bin_refuses(config, monkeypatch):
    #> Arrange
    folder = write_saves(config.backup_dir / "one", "old")
    saved = read_saves(folder)
    monkeypatch.setattr(trash, "supports_recycle_bin", lambda path: False)

    #>> Act #>>> Assert
    with pytest.raises(BackupError, match="Recycle Bin"):
        delete_backup(config, "one")

    #>> Act #>>> Assert
    with pytest.raises(BackupError, match="Recycle Bin"):
        delete_all_backups(config)
    assert read_saves(folder) == saved


def test_unc_path_has_no_recycle_bin():
    #>> Act
    result = real_supports_recycle_bin(Path(r"\\server\share\x"))

    #>>> Assert
    assert result is False


def test_overwrite_recycles_nothing(config, recycle_bin):
    #> Arrange
    create_backup(config, "one")

    #>> Act
    create_backup(config, "one", overwrite=True)

    #>>> Assert
    assert not recycle_bin.exists()


EXTRA = "CCPlatformerSave.dat"


def test_create_includes_platformer_save(config):
    #> Arrange
    (config.game_dir / EXTRA).write_text("plat")
    seen = []

    #>> Act
    target = create_backup(config, "one", progress=lambda d, t, m: seen.append((d, t)))

    #>>> Assert
    assert (target / EXTRA).read_text() == "plat"
    assert seen[-1] == (6, 6)

    #>> Act
    [backup] = list_backups(config)

    #>>> Assert
    assert backup.complete and EXTRA in backup.present


def test_backup_without_platformer_save_is_complete(config):
    #> Arrange
    write_saves(config.backup_dir / "one", "old")

    #>> Act
    [backup] = list_backups(config)

    #>>> Assert
    assert backup.complete and backup.missing == ()


def test_overwrite_drops_a_platformer_save_the_game_no_longer_has(config):
    #> Arrange
    write_saves(config.backup_dir / "one", "old")
    (config.backup_dir / "one" / EXTRA).write_text("stale")

    #>> Act
    create_backup(config, "one", overwrite=True)

    #>>> Assert
    assert not (config.backup_dir / "one" / EXTRA).exists()


def test_failed_overwrite_keeps_old_platformer_save(config, monkeypatch):
    #> Arrange
    write_saves(config.backup_dir / "one", "old")
    (config.backup_dir / "one" / EXTRA).write_text("keep")
    real = backups.os.replace
    calls = []

    def flaky(src, dst):
        calls.append(src)
        if len(calls) == 11:
            raise PermissionError(13, "denied", str(dst))
        return real(src, dst)

    monkeypatch.setattr(backups.os, "replace", flaky)

    #>> Act #>>> Assert
    with pytest.raises(BackupError, match="rolled back"):
        create_backup(config, "one", overwrite=True)
    assert (config.backup_dir / "one" / EXTRA).read_text() == "keep"
    assert (config.backup_dir / "one" / "musiclibrary.dat").read_text().startswith("old")


def test_load_restores_platformer_save_and_keeps_safety_copy(config):
    #> Arrange
    (config.game_dir / EXTRA).write_text("live")
    write_saves(config.backup_dir / "one", "old")
    (config.backup_dir / "one" / EXTRA).write_text("old")

    #>> Act
    safety = load_backup(config, "one")

    #>>> Assert
    assert (config.game_dir / EXTRA).read_text() == "old"
    assert (config.backup_dir / safety / EXTRA).read_text() == "live"


def test_loading_an_old_backup_leaves_platformer_save_alone(config):
    #> Arrange
    (config.game_dir / EXTRA).write_text("live")
    write_saves(config.backup_dir / "one", "old")

    #>> Act
    load_backup(config, "one")

    #>>> Assert
    assert (config.game_dir / EXTRA).read_text() == "live"


def test_delete_removes_platformer_save(config):
    #> Arrange
    write_saves(config.backup_dir / "one", "old")
    (config.backup_dir / "one" / EXTRA).write_text("old")

    #>> Act
    result = delete_backup(config, "one")

    #>>> Assert
    assert result is True


def test_empty_required_file_blocks_create(config):
    #> Arrange
    (config.game_dir / "CCGameManager.dat").write_bytes(b"")

    #>> Act #>>> Assert
    with pytest.raises(BackupError, match="CCGameManager.dat"):
        create_backup(config, "one")
    assert not (config.backup_dir / "one").exists()


def test_backup_with_empty_file_is_incomplete_and_not_loaded(config):
    #> Arrange
    folder = write_saves(config.backup_dir / "one", "old")
    (folder / "CCGameManager.dat").write_bytes(b"")
    live = read_saves(config.game_dir)

    #>> Act
    [backup] = list_backups(config)

    #>>> Assert
    assert backup.missing == ("CCGameManager.dat",)
    assert backup.empty == ("CCGameManager.dat",)
    assert not backup.loadable

    #>> Act #>>> Assert
    with pytest.raises(BackupError, match="CCGameManager.dat"):
        load_backup(config, "one")
    assert read_saves(config.game_dir) == live


@pytest.mark.parametrize("name", ["one", "pre-restore x"])
def test_folder_of_only_empty_files_is_listed_and_deletable(config, name):
    #> Arrange
    folder = config.backup_dir / name
    folder.mkdir(parents=True)
    (folder / "CCGameManager.dat").write_bytes(b"")
    (folder / EXTRA).write_bytes(b"")

    #>> Act
    [backup] = list_backups(config)

    #>>> Assert
    assert backup.present == () and backup.size == 0
    assert not backup.loadable

    #>> Act #>>> Assert
    with pytest.raises(BackupError, match="incomplete"):
        load_backup(config, name)

    #>> Act
    seen = []
    result = delete_backup(config, name, progress=lambda d, t, m: seen.append((d, t)))

    #>>> Assert
    assert result is True
    assert seen[-1] == (2, 2)
    assert not folder.exists()


def test_safety_copy_skips_empty_files(config):
    #> Arrange
    write_saves(config.backup_dir / "one", "old")
    (config.game_dir / "CCGameManager.dat").write_bytes(b"")

    #>> Act
    safety = load_backup(config, "one")

    #>>> Assert
    assert not (config.backup_dir / safety / "CCGameManager.dat").exists()
    assert (config.backup_dir / safety / "musiclibrary.dat").exists()


def test_incomplete_safety_backup_loads_and_leaves_other_files(config):
    #> Arrange
    write_saves(config.backup_dir / "one", "old")
    (config.game_dir / "CCLocalLevels2.dat").unlink()
    live = read_saves(config.game_dir)
    safety = load_backup(config, "one")
    kept = (config.game_dir / "CCLocalLevels2.dat").read_text()

    #>> Act
    load_backup(config, safety)

    #>>> Assert
    assert read_saves(config.game_dir) == {**live, "CCLocalLevels2.dat": kept}


def test_safety_prefix_ignores_case(config):
    #> Arrange
    write_saves(config.backup_dir / "Pre-Restore x", "old", SAVE_FILES[:1])

    #>> Act
    [backup] = list_backups(config)

    #>>> Assert
    assert backup.is_safety and backup.loadable

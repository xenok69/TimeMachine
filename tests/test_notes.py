"""Tests for backup notes and editing."""

import pytest

from conftest import write_saves
from timemachine.core import notes
from timemachine.core.backups import (
    ALL_FILES,
    BackupError,
    create_backup,
    delete_backup,
    edit_backup,
    list_backups,
    load_backup,
)

SAFETY = "pre-restore 2026-01-01 10_00_00"


@pytest.fixture
def one(config):
    return write_saves(config.backup_dir / "one", "old")


def only(config):
    [backup] = list_backups(config)
    return backup


def folder_names(config):
    return sorted(p.name for p in config.backup_dir.iterdir())


def test_note_round_trip(config, one):
    #>> Act
    notes.write_note(one, "Überlauf 100% ✓ 日本")
    note = notes.read_note(one)

    #>>> Assert
    assert note == "Überlauf 100% ✓ 日本"
    assert only(config).note == "Überlauf 100% ✓ 日本"
    assert folder_names(config) == ["one"]
    assert sorted(p.name for p in one.iterdir() if p.name not in ALL_FILES) == [
        "backup.json"
    ]


def test_no_note_file_reads_as_empty(config, one):
    #>> Act
    note = notes.read_note(one)

    #>>> Assert
    assert note == ""
    assert only(config).note == ""


def test_empty_note_removes_the_file(one):
    #> Arrange
    notes.write_note(one, "x")

    #>> Act
    notes.write_note(one, "")

    #>>> Assert
    assert not (one / "backup.json").exists()

    #>> Act #>>> Assert
    notes.write_note(one, "")


def test_note_is_cleaned():
    #>> Act
    cleaned = notes.clean_note("  a\r\nb\nc  ")

    #>>> Assert
    assert cleaned == "a b c"

    #>> Act
    longest = notes.clean_note("x" * 200)

    #>>> Assert
    assert longest == "x" * 200

    #>> Act #>>> Assert
    with pytest.raises(BackupError, match="200"):
        notes.clean_note("x" * 201)


def test_too_long_note_is_not_written(one):
    #>> Act #>>> Assert
    with pytest.raises(BackupError):
        notes.write_note(one, "x" * 201)
    assert not (one / "backup.json").exists()


@pytest.mark.parametrize(
    "content", ["[]", '{"note": 5}', "not json", "{}", '{"note": "\\ud800"}']
)
def test_wrong_shape_note_is_ignored(config, one, content):
    #> Arrange
    (one / "backup.json").write_text(content)
    warnings = []

    #>> Act
    [backup] = list_backups(config, warn=warnings.append)

    #>>> Assert
    assert backup.note == ""
    assert len(warnings) == 1 and "one" in warnings[0]
    assert (one / "backup.json").read_text() == content


def test_note_that_cannot_be_opened_is_reported(config, one):
    #> Arrange
    (one / "backup.json").mkdir()
    warnings = []

    #>> Act
    [backup] = list_backups(config, warn=warnings.append)

    #>>> Assert
    assert backup.note == "" and len(warnings) == 1


def test_folder_with_only_a_note_is_not_a_backup(config):
    #> Arrange
    folder = config.backup_dir / "notes only"
    folder.mkdir(parents=True)
    notes.write_note(folder, "x")

    #>> Act
    backups = list_backups(config)

    #>>> Assert
    assert backups == []


def test_rename(config, one):
    #>> Act
    name = edit_backup(config, "one", " two ", "")

    #>>> Assert
    assert name == "two"
    assert folder_names(config) == ["two"]
    assert not (config.backup_dir / "two" / "backup.json").exists()


def test_rename_and_note_together(config, one):
    #>> Act
    edit_backup(config, "one", "two", " before the update ")

    #>>> Assert
    backup = only(config)
    assert (backup.name, backup.note) == ("two", "before the update")


def test_note_can_be_changed_and_cleared(config, one):
    #> Arrange
    edit_backup(config, "one", "one", "first")

    #>> Act
    edit_backup(config, "one", "one", "second")

    #>>> Assert
    assert only(config).note == "second"

    #>> Act
    edit_backup(config, "one", "one", "")

    #>>> Assert
    assert not (one / "backup.json").exists()


@pytest.mark.parametrize("make_backup", [True, False])
def test_rename_onto_an_existing_folder_raises(config, one, make_backup):
    #> Arrange
    other = config.backup_dir / "two"
    if make_backup:
        write_saves(other, "other")
    else:
        other.mkdir()

    #>> Act #>>> Assert
    with pytest.raises(BackupError, match="already exists"):
        edit_backup(config, "one", "two", "note")
    assert folder_names(config) == ["one", "two"]
    assert not (one / "backup.json").exists()


def test_case_only_rename(config, one):
    #>> Act
    edit_backup(config, "one", "ONE", "")

    #>>> Assert
    assert folder_names(config) == ["ONE"]


@pytest.mark.parametrize("bad", ["", "a/b", "..\\up", "CON", "dot.", ".tm-x"])
def test_rename_to_a_bad_name_raises(config, one, bad):
    #>> Act #>>> Assert
    with pytest.raises(BackupError):
        edit_backup(config, "one", bad, "note")
    assert folder_names(config) == ["one"]
    assert not (one / "backup.json").exists()


def test_too_long_note_stops_the_rename(config, one):
    #>> Act #>>> Assert
    with pytest.raises(BackupError, match="200"):
        edit_backup(config, "one", "two", "x" * 201)
    assert folder_names(config) == ["one"]


@pytest.mark.parametrize("new", ["pre-restore mine", "PRE-Restore mine"])
def test_rename_cannot_add_the_safety_prefix(config, one, new):
    #>> Act #>>> Assert
    with pytest.raises(BackupError, match="pre-restore"):
        edit_backup(config, "one", new, "")
    assert folder_names(config) == ["one"]


def test_renaming_a_safety_backup_makes_it_yours(config):
    #> Arrange
    write_saves(config.backup_dir / SAFETY, "old")

    #>> Act
    edit_backup(config, SAFETY, "kept", "")

    #>>> Assert
    assert not only(config).is_safety


def test_safety_backup_takes_a_note_without_a_rename(config):
    #> Arrange
    write_saves(config.backup_dir / SAFETY, "old")

    #>> Act
    edit_backup(config, SAFETY, SAFETY, "keep this")

    #>>> Assert
    backup = only(config)
    assert backup.is_safety and backup.note == "keep this"

    #>> Act
    loaded = load_backup(config, SAFETY)

    #>>> Assert
    assert loaded


def test_edit_without_note_change_keeps_unreadable_file(config, one):
    #> Arrange
    (one / "backup.json").write_text("not json")

    #>> Act
    edit_backup(config, "one", "two", "")

    #>>> Assert
    assert (config.backup_dir / "two" / "backup.json").read_text() == "not json"


def test_new_note_replaces_unreadable_file(config, one):
    #> Arrange
    (one / "backup.json").write_text("not json")

    #>> Act
    edit_backup(config, "one", "one", "fresh")

    #>>> Assert
    assert only(config).note == "fresh"


def test_rename_keeps_a_long_hand_written_note(config, one):
    #> Arrange
    content = '{"note": "' + "x" * 300 + '"}'
    (one / "backup.json").write_text(content)

    #>> Act
    edit_backup(config, "one", "two", "x" * 300)

    #>>> Assert
    assert (config.backup_dir / "two" / "backup.json").read_text() == content


def test_interrupted_backup_is_not_renamed(config, one):
    #> Arrange
    (one / "CCGameManager.dat.tm-prev").write_text("previous")

    #>> Act #>>> Assert
    with pytest.raises(BackupError, match="interrupted operation"):
        edit_backup(config, "one", "two", "")
    assert folder_names(config) == ["one"]


def test_note_that_cannot_be_saved_is_reported(config, one):
    #> Arrange
    (one / "backup.json").mkdir()

    #>> Act #>>> Assert
    with pytest.raises(BackupError, match="note"):
        edit_backup(config, "one", "two", "x")
    assert folder_names(config) == ["two"]
    renamed = config.backup_dir / "two"
    assert {p.name for p in renamed.iterdir()} - set(ALL_FILES) == {"backup.json"}


def test_edit_of_an_unknown_backup_raises(config, one):
    #>> Act #>>> Assert
    with pytest.raises(BackupError):
        edit_backup(config, "nope", "two", "")


@pytest.mark.parametrize("name", ["pre-restore mine", "  Pre-Restore mine"])
def test_create_rejects_safety_prefix(config, name):
    #>> Act #>>> Assert
    with pytest.raises(BackupError, match="pre-restore"):
        create_backup(config, name)
    assert not config.backup_dir.exists()


def test_overwrite_keeps_the_note(config, one):
    #> Arrange
    notes.write_note(one, "keep me")

    #>> Act
    create_backup(config, "one", overwrite=True)

    #>>> Assert
    assert only(config).note == "keep me"


def test_delete_removes_the_note_and_the_folder(config, one, recycle_bin):
    #> Arrange
    notes.write_note(one, "bye")

    #>> Act
    removed = delete_backup(config, "one")

    #>>> Assert
    assert removed is True
    assert not one.exists()
    assert (recycle_bin / "one" / "backup.json").exists()


def test_delete_recycles_the_note_when_the_folder_stays(config, one, recycle_bin):
    #> Arrange
    notes.write_note(one, "bye")
    (one / "mine.txt").write_text("x")
    seen = []

    #>> Act
    removed = delete_backup(config, "one", progress=lambda d, t, m: seen.append((d, t)))

    #>>> Assert
    assert removed is False
    assert [p.name for p in one.iterdir()] == ["mine.txt"]
    assert (recycle_bin / "backup.json").exists()
    assert seen[-1] == (5, 5)


def test_delete_leaves_a_folder_called_like_the_note(config, one):
    #> Arrange
    (one / "backup.json").mkdir()

    #>> Act
    removed = delete_backup(config, "one")

    #>>> Assert
    assert removed is False
    assert (one / "backup.json").is_dir()


def test_rename_without_a_note_leaves_the_file_alone(config, one):
    #> Arrange
    notes.write_note(one, "mine")

    #>> Act
    edit_backup(config, "one", "two", None)

    #>>> Assert
    assert only(config).note == "mine"

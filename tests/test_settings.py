"""Tests for the backup list filters and the default theme."""

import datetime
import json
from pathlib import Path

import pytest

from timemachine.core.backups import SAVE_FILES, Backup
from timemachine.core.settings import (
    Filters,
    kind_of,
    load_filters,
    load_theme,
    save_filters,
    save_theme,
)


def backup(name: str, present=SAVE_FILES) -> Backup:
    return Backup(name, Path(name), datetime.datetime(2026, 1, 1), 1, tuple(present))


@pytest.mark.parametrize(
    "item, kind",
    [
        (backup("one"), "yours"),
        (backup("one", SAVE_FILES[:1]), "incomplete"),
        (backup("pre-restore x"), "safety"),
        (backup("pre-restore x", SAVE_FILES[:1]), "safety"),
    ],
)
def test_kind_of_eachBackupType_matchesOneFilter(item, kind):
    #> Arrange
    nothing = {"yours": False, "safety": False, "incomplete": False}
    everything = {"yours": True, "safety": True, "incomplete": True}

    #>> Act
    found = kind_of(item)

    #>>> Assert
    assert found == kind

    #>> Act
    allowed_alone = Filters(**{**nothing, kind: True}).allows(item)

    #>>> Assert
    assert allowed_alone

    #>> Act
    allowed_without = Filters(**{**everything, kind: False}).allows(item)

    #>>> Assert
    assert not allowed_without


def test_filters_noArguments_hideOnlySafetyBackups():
    #>> Act
    filters = Filters()

    #>>> Assert
    assert filters == Filters(yours=True, safety=False, incomplete=True)


def test_save_filters_newFolder_loadsSameFilters(tmp_path):
    #> Arrange
    path = tmp_path / "new folder" / "settings.json"
    chosen = Filters(yours=False, safety=True, incomplete=False)

    #>> Act
    save_filters(path, chosen)
    loaded = load_filters(path)

    #>>> Assert
    assert loaded == chosen
    assert json.loads(path.read_text(encoding="utf-8")) == {
        "show": {"yours": False, "safety": True, "incomplete": False}
    }


def test_load_filters_byteOrderMark_readsFilters(tmp_path):
    #> Arrange
    path = tmp_path / "settings.json"
    text = '{"show": {"yours": false, "safety": true, "incomplete": true}}'
    path.write_text(text, encoding="utf-8-sig")

    #>> Act
    loaded = load_filters(path)

    #>>> Assert
    assert loaded == Filters(yours=False, safety=True)


def test_load_filters_missingFile_returnsDefaults(tmp_path):
    #>> Act
    loaded = load_filters(tmp_path / "settings.json")

    #>>> Assert
    assert loaded == Filters()


def test_load_filters_unreadableFile_returnsDefaults(tmp_path):
    #>> Act
    loaded = load_filters(tmp_path)

    #>>> Assert
    assert loaded == Filters()


@pytest.mark.parametrize(
    "content",
    [
        b"",
        b"not json",
        b"\xff\xfe\x00",
        b"[" * 100_000,
        b"[]",
        b"{}",
        b'{"show": []}',
        b'{"show": {"safety": true}}',
        b'{"show": {"yours": "no", "safety": true, "incomplete": true}}',
        b'{"show": {"yours": 0, "safety": 1, "incomplete": 1}}',
    ],
)
def test_load_filters_corruptContent_returnsDefaults(tmp_path, content):
    #> Arrange
    path = tmp_path / "settings.json"
    path.write_bytes(content)

    #>> Act
    loaded = load_filters(path)

    #>>> Assert
    assert loaded == Filters()


def test_save_theme_savedFilters_keepsBoth(tmp_path):
    #> Arrange
    path = tmp_path / "settings.json"
    chosen = Filters(safety=True)

    #>> Act
    save_filters(path, chosen)
    save_theme(path, "nord")

    #>>> Assert
    assert load_filters(path) == chosen
    assert load_theme(path) == "nord"

    #>> Act
    save_filters(path, Filters())

    #>>> Assert
    assert load_theme(path) == "nord"


@pytest.mark.parametrize("content", [b"not json", b"[]", b"{}", b'{"theme": 1}'])
def test_load_theme_unusableContent_returnsNone(tmp_path, content):
    #> Arrange
    path = tmp_path / "settings.json"
    path.write_bytes(content)

    #>> Act
    loaded = load_theme(path)

    #>>> Assert
    assert loaded is None


@pytest.mark.parametrize("content", [b"not json", b"[]"])
def test_save_theme_unusableFile_replacesIt(tmp_path, content):
    #> Arrange
    path = tmp_path / "settings.json"
    path.write_bytes(content)

    #>> Act
    save_theme(path, "onyx")

    #>>> Assert
    assert load_theme(path) == "onyx"

"""Tests for the user interface."""

import datetime
import hashlib
import os
import threading
from pathlib import Path

import pytest
from textual.color import Color
from textual.widgets import Button, Checkbox, DataTable, Input, Label, Select

from conftest import read_saves, write_saves
from timemachine.core import compare, trash
from timemachine.core.backups import ALL_FILES, SAVE_FILES, list_backups
from timemachine.core.config import Config, load_config, save_config
from timemachine.core.settings import Filters, save_filters
from timemachine.ui.app import TimeMachineApp
from timemachine.ui.modals import (
    ConfirmScreen,
    EditScreen,
    FiltersScreen,
    RecoveryScreen,
)
from timemachine.ui.panels import BackupsPanel, SettingsPanel


SIZES = [(80, 24), (110, 34)]

@pytest.fixture
def app(tmp_path, config):
    path = tmp_path / "config.ini"
    save_config(path, config)
    return TimeMachineApp(path, game_check=lambda: False)

@pytest.fixture
def show_safety(app):
    save_filters(app.config_path.with_name("settings.json"), Filters(safety=True))

# condition() returns True once the wait is over
async def until(pilot, condition):
    for _ in range(200):
        await pilot.pause(0.02)
        if condition():
            return
    raise AssertionError("condition was never met")

async def dialog(pilot):
    await until(pilot, lambda: isinstance(pilot.app.screen, ConfirmScreen))
    return pilot.app.screen

async def finished(pilot):
    def idle():
        asking = any(w.group == "ask" and not w.is_finished for w in pilot.app.workers)
        return not asking and not pilot.app.busy

    await pilot.pause()
    await until(pilot, idle)

def dialog_text(screen) -> str:
    return " ".join(str(label.render()) for label in screen.query(Label))

def log_text(app) -> str:
    return "\n".join(app.history)

def names(app):
    return [key.value for key in app.query_one("#backup-table", DataTable).rows]

@pytest.mark.parametrize("size", SIZES)
async def test_create_validName_savesBackup(app, config, size):
    async with app.run_test(size=size) as pilot:
        #> Arrange
        app.query_one("#name-input", Input).value = "first"

        #>> Act
        await pilot.click("#create-button")
        await finished(pilot)

        #>>> Assert
        assert read_saves(config.backup_dir / "first") == read_saves(config.game_dir)
        assert "created" in log_text(app)
        assert app.query_one("#progress").percentage == 1

async def test_create_blankName_usesDate(app, config):
    async with app.run_test(size=(110, 34)) as pilot:
        #> Arrange
        app.query_one("#name-input", Input).focus()

        #>> Act
        await pilot.press("enter")
        await finished(pilot)

        #>>> Assert
        [folder] = config.backup_dir.iterdir()
        assert folder.name[:2] == "20"

async def test_create_badName_reportsError(app, config):
    async with app.run_test(size=(110, 34)) as pilot:
        #> Arrange
        app.query_one("#name-input", Input).value = "."

        #>> Act
        await pilot.click("#create-button")
        await finished(pilot)

        #>>> Assert
        assert "dot" in log_text(app)
        assert not config.backup_dir.exists()

@pytest.mark.parametrize("button, tag", [("#cancel", "old"), ("#confirm", "live")])
async def test_create_existingName_asksBeforeOverwriting(app, config, button, tag):
    #> Arrange
    write_saves(config.backup_dir / "first", "old")
    async with app.run_test(size=(110, 34)) as pilot:
        app.query_one("#name-input", Input).value = "first"
        await pilot.click("#create-button")
        await dialog(pilot)

        #>> Act
        await pilot.click(button)
        await finished(pilot)

        #>>> Assert
        assert (config.backup_dir / "first" / "musiclibrary.dat").read_text().startswith(tag)

async def test_backups_view_markupInName_showsItLiterally(app, config):
    #> Arrange
    write_saves(config.backup_dir / "[red]odd[bold]", "old")
    async with app.run_test(size=(110, 34)) as pilot:
        #>> Act
        await pilot.press("f2")
        await pilot.pause()

        #>>> Assert
        assert names(app) == ["[red]odd[bold]"]
        table = app.query_one("#backup-table", DataTable)
        assert str(table.get_cell_at((0, 0))) == "[red]odd[bold]"

async def test_load_confirmDialog_requiresYes(app, config):
    #> Arrange
    write_saves(config.backup_dir / "one", "old")
    live = read_saves(config.game_dir)
    async with app.run_test(size=(110, 34)) as pilot:
        #>> Act
        await pilot.press("f2")
        await pilot.click("#load")
        screen = await dialog(pilot)

        #>>> Assert
        assert screen.query_one("#confirm", Button).disabled

        #>> Act
        screen.query_one("#phrase", Input).focus()
        await pilot.press("y", "enter")

        #>>> Assert
        assert app.screen is screen

        #>> Act
        await pilot.press("e", "s", "enter")
        await finished(pilot)

        #>>> Assert
        assert read_saves(config.game_dir) != live
        assert "pre-restore" in log_text(app)
        assert names(app) == ["one"]
        assert hidden(app) == "1 hidden by filters"

async def test_load_escapeKey_cancels(app, config):
    #> Arrange
    write_saves(config.backup_dir / "one", "old")
    live = read_saves(config.game_dir)
    async with app.run_test(size=(110, 34)) as pilot:
        await pilot.press("f2", "l")
        await dialog(pilot)

        #>> Act
        await pilot.press("escape")
        await finished(pilot)

        #>>> Assert
        assert read_saves(config.game_dir) == live
        assert names(app) == ["one"]

async def test_load_runningGame_warns(app, config):
    #> Arrange
    write_saves(config.backup_dir / "one", "old")
    app.game_check = lambda: True
    async with app.run_test(size=(110, 34)) as pilot:
        #>> Act
        await pilot.press("f2", "l")
        screen = await dialog(pilot)

        #>>> Assert
        assert "running" in screen.message

async def test_load_incompleteBackup_staysDisabled(app, config):
    #> Arrange
    write_saves(config.backup_dir / "one", "old", ("CCGameManager.dat",))
    async with app.run_test(size=(110, 34)) as pilot:
        #>> Act
        await pilot.press("f2")
        await pilot.pause()

        #>>> Assert
        assert app.query_one("#load", Button).disabled

        #>> Act
        await pilot.press("l")
        await pilot.pause()

        #>>> Assert
        assert not isinstance(app.screen, ConfirmScreen)

async def test_delete_selectedBackup_recyclesIt(app, config, recycle_bin):
    #> Arrange
    write_saves(config.backup_dir / "one", "old")
    async with app.run_test(size=(110, 34)) as pilot:
        #>> Act
        await pilot.press("f2", "delete")
        screen = await dialog(pilot)

        #>>> Assert
        assert "moved to the Recycle Bin" in dialog_text(screen)

        #>> Act
        await pilot.click("#confirm")
        await finished(pilot)

        #>>> Assert
        assert names(app) == []
        assert app.query_one("#delete", Button).disabled
        assert (recycle_bin / "one").is_dir()

async def test_delete_noRecycleBin_reportsAndKeepsBackup(app, config, monkeypatch):
    #> Arrange
    write_saves(config.backup_dir / "one", "old")
    monkeypatch.setattr(trash, "supports_recycle_bin", lambda path: False)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.press("f2", "delete")
        await dialog(pilot)

        #>> Act
        await pilot.click("#confirm")
        await finished(pilot)

        #>>> Assert
        assert names(app) == ["one"]
        assert "Recycle Bin" in app.history[-1]

@pytest.mark.parametrize("size", SIZES)
async def test_delete_all_confirmDialog_requiresYes(app, config, size):
    #> Arrange
    write_saves(config.backup_dir / "one", "a")
    write_saves(config.backup_dir / "two", "b")
    async with app.run_test(size=size) as pilot:
        #>> Act
        await pilot.press("f2")
        await pilot.click("#delete-all")
        screen = await dialog(pilot)

        #>>> Assert
        assert "moved to the Recycle Bin" in dialog_text(screen)

        #>> Act
        screen.query_one("#phrase", Input).value = "YES"
        await pilot.pause()
        await pilot.click("#confirm")
        await finished(pilot)

        #>>> Assert
        assert list(config.backup_dir.iterdir()) == []

@pytest.mark.parametrize("button, persisted", [("#apply", False), ("#save", True)])
async def test_change_directory_newBackupFolder_appliesAndMaybeSaves(app, config, tmp_path, button, persisted):
    #> Arrange
    new = tmp_path / "elsewhere"
    async with app.run_test(size=(110, 34)) as pilot:
        await pilot.press("f3")
        app.query_one("#backup-input", Input).value = f'"{new}"'

        #>> Act
        await pilot.click(button)
        await pilot.pause()

        #>>> Assert
        assert app.config == Config(config.game_dir, new)
        assert load_config(app.config_path)[0] == (app.config if persisted else config)

async def test_change_directory_relativePath_rejectsIt(app, config):
    async with app.run_test(size=(110, 34)) as pilot:
        #> Arrange
        await pilot.press("f3")
        app.query_one("#backup-input", Input).value = "saves"

        #>> Act
        await pilot.click("#save")
        await pilot.pause()

        #>>> Assert
        assert app.config == config

async def test_startup_missingGameFolder_reportsAndKeepsRunning(tmp_path):
    #> Arrange
    path = tmp_path / "config.ini"
    save_config(path, Config(tmp_path / "nope", tmp_path / "backups"))
    app = TimeMachineApp(path, game_check=lambda: False)

    #>> Act
    async with app.run_test(size=(110, 34)) as pilot:
        #>>> Assert
        assert "Settings" in log_text(app)

        #>> Act
        await pilot.click("#create-button")
        await finished(pilot)

        #>>> Assert
        assert "Game folder not found" in log_text(app)

async def test_quit_whileCopying_staysOpen(app, config, monkeypatch):
    #> Arrange
    from timemachine.ui import app as app_module

    release = threading.Event()
    monkeypatch.setattr(app_module, "create_backup", lambda *a, **k: release.wait(5))
    async with app.run_test(size=(110, 34)) as pilot:
        await pilot.click("#create-button")
        await until(pilot, lambda: app.busy)

        #>> Act
        await pilot.press("ctrl+q")
        await pilot.pause()

        #>>> Assert
        assert app.is_running
        release.set()
        await finished(pilot)

@pytest.mark.parametrize("key, view", [("f1", "create"), ("f2", "backups"), ("f3", "settings"), ("f4", "about")])
async def test_action_view_functionKey_switchesView(app, key, view):
    async with app.run_test(size=(80, 24)) as pilot:
        #>> Act
        await pilot.press(key)
        await pilot.pause()

        #>>> Assert
        assert app.query_one("#views").current == view

@pytest.mark.parametrize("size", SIZES)
async def test_backups_view_longName_fitsWindow(app, config, show_safety, size):
    #> Arrange
    long_name = "pre-restore 2026-11-25 23_03_58 and some more words"
    write_saves(config.backup_dir / long_name, "old")
    async with app.run_test(size=size) as pilot:
        #>> Act
        await pilot.press("f2")
        await pilot.pause(0.2)

        #>>> Assert
        table = app.query_one("#backup-table", DataTable)
        assert table.virtual_size.width <= table.size.width
        assert names(app) == [long_name]

async def test_startup_noSavedTheme_usesOnyx(app):
    async with app.run_test() as pilot:
        #>> Act
        await pilot.pause()

        #>>> Assert
        assert app.theme == "onyx"
        assert app.query_one("#theme-select", Select).value == "onyx"

async def test_theme_style_statusAndLog_usesThemeColours(app, config, show_safety):
    #> Arrange
    write_saves(config.backup_dir / "pre-restore x", "old")
    async with app.run_test(size=(110, 34)) as pilot:
        #>> Act
        await pilot.press("f2")
        await pilot.pause(0.2)

        #>>> Assert
        table = app.query_one("#backup-table", DataTable)
        colour = table.get_cell_at((0, 3)).style.color.name
        secondary = Color.parse(app.theme_variables["secondary"]).rich_color.name
        assert colour == secondary

        #>> Act
        app.write_log("fine", "success")
        await pilot.pause()

        #>>> Assert
        line = app.query_one("#log").lines[-1]
        colours = {s.style.color.name for s in line if s.style and s.style.color}
        success = Color.parse(app.theme_variables["success"]).rich_color.name
        assert success in colours

@pytest.mark.parametrize("size", [(80, 24), (100, 30)])
async def test_load_incompleteSafetyBackup_loadsIt(app, config, show_safety, size):
    #> Arrange
    saved = tuple(n for n in SAVE_FILES if n != "CCLocalLevels2.dat")
    write_saves(config.backup_dir / "pre-restore x", "old", saved)
    live = read_saves(config.game_dir)
    async with app.run_test(size=size) as pilot:
        #>> Act
        await pilot.press("f2")
        await pilot.pause()

        #>>> Assert
        assert not app.query_one("#load", Button).disabled
        details = str(app.query_one("#details").render())
        assert details == "Missing: CCLocalLevels2.dat"

        #>> Act
        await pilot.click("#load")
        screen = await dialog(pilot)

        #>>> Assert
        assert (
            "This safety copy lacks: CCLocalLevels2.dat. Those game files stay as they are."
            in screen.message
        )

        #>> Act
        screen.query_one("#phrase", Input).value = "YES"
        screen.query_one("#phrase", Input).focus()
        await pilot.press("enter")
        await finished(pilot)

        #>>> Assert
        loaded = read_saves(config.game_dir)
        assert loaded["CCLocalLevels2.dat"] == live["CCLocalLevels2.dat"]
        assert loaded["CCGameManager.dat"] == "old:CCGameManager.dat"

@pytest.mark.parametrize("size", [(80, 24), (100, 30)])
@pytest.mark.parametrize("button, tag", [("#cancel", "live"), ("#confirm", "old")])
async def test_load_gameStartedMidway_warnsAgain(app, config, size, button, tag):
    #> Arrange
    write_saves(config.backup_dir / "one", "old")
    live = read_saves(config.game_dir)
    answers = iter([False, True])
    app.game_check = lambda: next(answers)
    async with app.run_test(size=size) as pilot:
        #>> Act
        await pilot.press("f2", "l")
        first = await dialog(pilot)

        #>>> Assert
        assert "IS RUNNING" not in first.message

        #>> Act
        first.query_one("#phrase", Input).value = "YES"
        first.query_one("#phrase", Input).focus()
        await pilot.press("enter")
        await until(
            pilot,
            lambda: isinstance(app.screen, ConfirmScreen) and app.screen is not first,
        )

        #>>> Assert
        assert app.screen.confirm_label == "Load anyway"
        assert read_saves(config.game_dir) == live

        #>> Act
        await pilot.click(button)
        await finished(pilot)

        #>>> Assert
        assert read_saves(config.game_dir)["CCGameManager.dat"] == f"{tag}:CCGameManager.dat"
        assert names(app) == ["one"]
        assert hidden(app) == ("" if button == "#cancel" else "1 hidden by filters")

@pytest.mark.parametrize("size", [(80, 24), (100, 30)])
@pytest.mark.parametrize("button, made", [("#cancel", False), ("#confirm", True)])
async def test_create_runningGame_asksFirst(app, config, size, button, made):
    #> Arrange
    app.game_check = lambda: True
    async with app.run_test(size=size) as pilot:
        app.query_one("#name-input", Input).value = "first"

        #>> Act
        await pilot.click("#create-button")
        screen = await dialog(pilot)

        #>>> Assert
        assert "running" in screen.heading
        assert screen.confirm_label == "Create anyway"
        assert not config.backup_dir.exists()

        #>> Act
        await pilot.click(button)
        await finished(pilot)

        #>>> Assert
        assert (config.backup_dir / "first").exists() == made

async def test_create_overwriteWithRunningGame_asksBothQuestions(app, config):
    #> Arrange
    write_saves(config.backup_dir / "first", "old")
    app.game_check = lambda: True
    async with app.run_test(size=(80, 24)) as pilot:
        app.query_one("#name-input", Input).value = "first"

        #>> Act
        await pilot.click("#create-button")
        overwrite = await dialog(pilot)

        #>>> Assert
        assert overwrite.confirm_label == "Overwrite"

        #>> Act
        await pilot.click("#confirm")
        await until(
            pilot,
            lambda: isinstance(app.screen, ConfirmScreen) and app.screen is not overwrite,
        )

        #>>> Assert
        assert app.screen.confirm_label == "Create anyway"

        #>> Act
        await pilot.click("#cancel")
        await finished(pilot)

        #>>> Assert
        assert read_saves(config.backup_dir / "first")["CCGameManager.dat"].startswith("old:")

PREV = "CCGameManager.dat.tm-prev"
async def recovery_popup(pilot):
    await until(pilot, lambda: isinstance(pilot.app.screen, RecoveryScreen))
    return pilot.app.screen

async def resolved(pilot):
    def idle():
        checking = any(
            w.group == "recovery" and not w.is_finished for w in pilot.app.workers
        )
        return not checking and not pilot.app.busy

    await pilot.pause()
    await until(pilot, idle)

@pytest.mark.parametrize("size", [(80, 24), (100, 30)])
async def test_recovery_interruptedGameFolder_restoresAtStartup(app, config, size):
    #> Arrange
    for name in ALL_FILES:
        (config.game_dir / f"{name}.tm-prev").write_text(f"before:{name}")
    async with app.run_test(size=size) as pilot:
        #>> Act
        screen = await recovery_popup(pilot)
        text = dialog_text(screen)

        #>>> Assert
        assert str(config.game_dir) in text
        assert "CCGameManager.dat" in text
        assert f"{datetime.date.today():%Y-%m-%d}" in text
        assert "The interruption may have happened after copying finished." in text
        assert str(screen.query_one("#restore", Button).label) == "Restore previous files"
        assert str(screen.query_one("#keep", Button).label) == "Keep current files"

        #>> Act
        await pilot.press("enter")

        #>>> Assert
        assert app.screen is screen

        #>> Act
        await pilot.click("#restore")
        await resolved(pilot)

        #>>> Assert
        assert not isinstance(app.screen, RecoveryScreen)
        assert read_saves(config.game_dir)["CCGameManager.dat"] == "before:CCGameManager.dat"
        assert not (config.game_dir / PREV).exists()

@pytest.mark.parametrize("size", [(80, 24), (100, 30)])
async def test_recovery_severalFolders_asksForEachInTurn(app, config, recycle_bin, size):
    #> Arrange
    (config.game_dir / PREV).write_text("game")
    folder = write_saves(config.backup_dir / "one", "old")
    (folder / PREV).write_text("backup")
    live = read_saves(config.game_dir)
    async with app.run_test(size=size) as pilot:
        #>> Act
        first = await recovery_popup(pilot)
        await pilot.click("#keep")
        await until(
            pilot,
            lambda: isinstance(app.screen, RecoveryScreen) and app.screen is not first,
        )
        await pilot.click("#keep")
        await resolved(pilot)

        #>>> Assert
        assert read_saves(config.game_dir) == live
        assert not (config.game_dir / PREV).exists()
        assert not (folder / PREV).exists()
        assert len(list(recycle_bin.iterdir())) == 2

async def test_recovery_escapedPopup_refusesLoadUntilRefresh(app, config):
    #> Arrange
    write_saves(config.backup_dir / "one", "old")
    (config.game_dir / PREV).write_text("before")
    live = read_saves(config.game_dir)
    async with app.run_test(size=(80, 24)) as pilot:
        await recovery_popup(pilot)
        await pilot.press("escape")
        await resolved(pilot)
        await pilot.press("f2", "l")
        screen = await dialog(pilot)
        screen.query_one("#phrase", Input).value = "YES"
        screen.query_one("#phrase", Input).focus()

        #>> Act
        await pilot.press("enter")
        await finished(pilot)

        #>>> Assert
        assert "interrupted" in app.history[-1]
        assert read_saves(config.game_dir) == live
        assert (config.game_dir / PREV).read_text() == "before"

        #>> Act
        await pilot.click("#refresh")

        #>>> Assert
        await recovery_popup(pilot)


async def test_recovery_changedFolder_checksAgain(app, tmp_path):
    #> Arrange
    new = tmp_path / "elsewhere"
    write_saves(new / "one", "old")
    (new / "one" / PREV).write_text("before")
    async with app.run_test(size=(110, 34)) as pilot:
        await pilot.press("f3")
        app.query_one("#backup-input", Input).value = str(new)

        #>> Act
        await pilot.click("#apply")
        screen = await recovery_popup(pilot)

        #>>> Assert
        assert "one" in dialog_text(screen)


async def test_check_recovery_busyApp_doesNothing(app, config):
    async with app.run_test(size=(110, 34)) as pilot:
        #> Arrange
        await resolved(pilot)
        (config.game_dir / PREV).write_text("before")
        staging = write_saves(config.game_dir / ".tm-0a1b2c3d", "staged")
        app.busy = True

        #>> Act
        app.check_recovery()
        await resolved_checks(pilot)

        #>>> Assert
        assert not isinstance(app.screen, RecoveryScreen)
        assert staging.exists()
        app.busy = False


async def resolved_checks(pilot):
    await pilot.pause()
    await until(pilot, lambda: all(w.is_finished for w in pilot.app.workers))


async def test_startup_leftoverStagingFolder_recyclesIt(app, config, recycle_bin):
    #> Arrange
    write_saves(config.backup_dir / ".tm-0a1b2c3d", "staged")
    async with app.run_test(size=(110, 34)) as pilot:
        #>> Act
        await resolved(pilot)

        #>>> Assert
        assert (recycle_bin / ".tm-0a1b2c3d").is_dir()
        assert ".tm-0a1b2c3d" in log_text(app)


@pytest.mark.parametrize("button, tag", [("#cancel", "live"), ("#confirm", "before")])
async def test_recovery_runningGame_asksBeforeRestoring(app, config, button, tag):
    #> Arrange
    (config.game_dir / PREV).write_text("before:CCGameManager.dat")
    app.game_check = lambda: True
    async with app.run_test(size=(80, 24)) as pilot:
        await recovery_popup(pilot)

        #>> Act
        await pilot.click("#restore")
        screen = await dialog(pilot)

        #>>> Assert
        assert screen.confirm_label == "Restore anyway"

        #>> Act
        await pilot.click(button)
        await resolved(pilot)

        #>>> Assert
        loaded = read_saves(config.game_dir)["CCGameManager.dat"]
        assert loaded == f"{tag}:CCGameManager.dat"


async def edit_dialog(pilot):
    await until(pilot, lambda: isinstance(pilot.app.screen, EditScreen))
    return pilot.app.screen


def details(app) -> str:
    return str(app.query_one("#details").render())


@pytest.mark.parametrize("size", [(80, 24), (100, 30)])
async def test_edit_newNameAndNote_renamesAndShowsNote(app, config, size):
    #> Arrange
    write_saves(config.backup_dir / "one", "old")
    async with app.run_test(size=size) as pilot:
        #>> Act
        await pilot.press("f2")
        await pilot.press("e")
        screen = await edit_dialog(pilot)

        #>>> Assert
        assert "safety" not in dialog_text(screen)

        #>> Act
        screen.query_one("#edit-name", Input).value = "two"
        screen.query_one("#edit-note", Input).value = "[red]before the update"
        await pilot.click("#save")
        await finished(pilot)

        #>>> Assert
        assert names(app) == ["two"]
        table = app.query_one("#backup-table", DataTable)
        assert str(table.get_row("two")[4]) == "[red]before the update"


async def test_edit_escapeKey_cancels(app, config):
    #> Arrange
    write_saves(config.backup_dir / "one", "old")
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.press("f2")
        await pilot.click("#edit")
        screen = await edit_dialog(pilot)
        screen.query_one("#edit-name", Input).value = "two"

        #>> Act
        await pilot.press("escape")
        await finished(pilot)

        #>>> Assert
        assert names(app) == ["one"]


@pytest.mark.parametrize("size", [(80, 24), (100, 30)])
async def test_edit_safetyBackup_warns(app, config, show_safety, size):
    #> Arrange
    write_saves(config.backup_dir / "pre-restore x", "old")
    async with app.run_test(size=size) as pilot:
        #>> Act
        await pilot.press("f2")
        await pilot.press("e")
        screen = await edit_dialog(pilot)

        #>>> Assert
        assert "Renaming this safety backup makes it one of yours." in dialog_text(screen)
        for button in screen.query(Button):
            assert screen.query_one("#dialog").region.contains_region(button.region)

        #>> Act
        screen.query_one("#edit-name", Input).value = "mine"
        screen.query_one("#edit-name", Input).focus()
        await pilot.press("enter")
        await finished(pilot)

        #>>> Assert
        assert names(app) == ["mine"]


async def test_edit_badName_reportsError(app, config):
    #> Arrange
    write_saves(config.backup_dir / "one", "old")
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.press("f2")
        await pilot.press("e")
        screen = await edit_dialog(pilot)
        screen.query_one("#edit-name", Input).value = "a/b"

        #>> Act
        await pilot.click("#save")
        await finished(pilot)

        #>>> Assert
        assert "cannot contain" in log_text(app)
        assert names(app) == ["one"]


async def test_backups_view_unreadableNote_logsIt(app, config):
    #> Arrange
    write_saves(config.backup_dir / "one", "old")
    (config.backup_dir / "one" / "backup.json").write_text("not json")
    async with app.run_test(size=(80, 24)) as pilot:
        #>> Act
        await pilot.press("f2")
        await pilot.pause()

        #>>> Assert
        assert names(app) == ["one"]
        assert "note" in log_text(app)


async def test_create_safetyPrefix_rejectsWithoutAsking(app, config):
    #> Arrange
    write_saves(config.backup_dir / "pre-restore x", "old")
    async with app.run_test(size=(80, 24)) as pilot:
        app.query_one("#name-input", Input).value = "pre-restore x"

        #>> Act
        await pilot.click("#create-button")
        await finished(pilot)

        #>>> Assert
        assert "cannot start with" in log_text(app)
        assert (config.backup_dir / "pre-restore x" / "musiclibrary.dat").read_text().startswith("old")


@pytest.mark.parametrize("size", [(80, 24), (100, 30)])
async def test_backups_view_smallTerminal_fitsButtons(app, config, size):
    #> Arrange
    write_saves(config.backup_dir / "one", "old")
    async with app.run_test(size=size) as pilot:
        #>> Act
        await pilot.press("f2")
        await pilot.pause()

        #>>> Assert
        panel = app.query_one("#backups")
        buttons = list(panel.query(Button))
        assert {b.id for b in buttons} >= {"load", "edit", "delete", "delete-all", "refresh", "filters"}
        for button in buttons:
            assert button.region.area
            assert panel.region.contains_region(button.region)


@pytest.mark.parametrize(
    "listed", ["not json", '{"note": "old"}'], ids=["unreadable", "outdated"]
)
async def test_edit_noteChangedAfterListing_keepsIt(app, config, listed):
    #> Arrange
    note = config.backup_dir / "one" / "backup.json"
    write_saves(note.parent, "old")
    note.write_text(listed)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.press("f2")
        await pilot.pause()
        note.write_text('{"note": "by hand"}')
        await pilot.press("e")
        screen = await edit_dialog(pilot)
        screen.query_one("#edit-name", Input).value = "two"

        #>> Act
        await pilot.click("#save")
        await finished(pilot)

        #>>> Assert
        renamed = config.backup_dir / "two" / "backup.json"
        assert renamed.exists()
        assert renamed.read_text() == '{"note": "by hand"}'


def hidden(app) -> str:
    label = app.query_one("#hidden")
    return str(label.render()) if label.display else ""


async def filters_dialog(pilot):
    await until(pilot, lambda: isinstance(pilot.app.screen, FiltersScreen))
    return pilot.app.screen


async def test_filters_defaults_hideSafetyBackups(app, config):
    #> Arrange
    write_saves(config.backup_dir / "one", "old")
    write_saves(config.backup_dir / "pre-restore x", "old")
    async with app.run_test(size=(80, 24)) as pilot:
        #>> Act
        await pilot.press("f2")
        await pilot.pause()

        #>>> Assert
        assert names(app) == ["one"]
        assert hidden(app) == "1 hidden by filters"
        label = app.query_one("#hidden")
        assert app.query_one("#backups").region.contains_region(label.region)
        assert label.region.width >= len("1 hidden by filters")

        #>> Act
        await pilot.resize_terminal(100, 30)
        await pilot.pause(0.2)

        #>>> Assert
        assert hidden(app) == "1 hidden by filters"


async def test_filters_nothingHidden_showsNoCount(app, config):
    #> Arrange
    write_saves(config.backup_dir / "one", "old")
    async with app.run_test(size=(80, 24)) as pilot:
        #>> Act
        await pilot.press("f2")
        await pilot.pause()

        #>>> Assert
        assert hidden(app) == ""


async def test_filters_allHidden_doesNotCallListEmpty(app, config):
    #> Arrange
    write_saves(config.backup_dir / "pre-restore x", "old")
    async with app.run_test(size=(80, 24)) as pilot:
        #>> Act
        await pilot.press("f2")
        await pilot.pause()

        #>>> Assert
        assert names(app) == []
        assert "No backups here yet" not in details(app)
        assert "filtered out" in details(app)
        assert app.query_one("#details").region.width >= len(details(app))
        assert hidden(app) == "1 hidden by filters"
        for button in ("#load", "#edit", "#delete"):
            assert app.query_one(button, Button).disabled
        assert not app.query_one("#delete-all", Button).disabled


@pytest.mark.parametrize("size", [(80, 24), (100, 30)])
async def test_delete_all_hiddenBackups_includesThem(app, config, size):
    #> Arrange
    write_saves(config.backup_dir / "one", "old")
    write_saves(config.backup_dir / "pre-restore x", "old")
    async with app.run_test(size=size) as pilot:
        #>> Act
        await pilot.press("f2")
        await pilot.click("#delete-all")
        screen = await dialog(pilot)

        #>>> Assert
        assert "1 of them hidden" in dialog_text(screen)

        #>> Act
        screen.query_one("#phrase", Input).value = "YES"
        await pilot.pause()
        await pilot.click("#confirm")
        await finished(pilot)

        #>>> Assert
        assert list(config.backup_dir.iterdir()) == []
        assert hidden(app) == ""


async def test_delete_all_nothingHidden_omitsHiddenNote(app, config):
    #> Arrange
    write_saves(config.backup_dir / "one", "old")
    async with app.run_test(size=(80, 24)) as pilot:
        #>> Act
        await pilot.press("f2")
        await pilot.click("#delete-all")
        screen = await dialog(pilot)

        #>>> Assert
        assert "hidden" not in dialog_text(screen)


@pytest.mark.parametrize("size", [(80, 24), (100, 30)])
async def test_filters_savedChoice_persists(app, config, size):
    #> Arrange
    write_saves(config.backup_dir / "one", "old")
    write_saves(config.backup_dir / "pre-restore x", "old")
    async with app.run_test(size=size) as pilot:
        #>> Act
        await pilot.press("f2")
        await pilot.click("#filters")
        screen = await filters_dialog(pilot)

        #>>> Assert
        assert [(str(box.label), box.value) for box in screen.query(Checkbox)] == [
            ("Your backups", True),
            ("Safety backups", False),
            ("Incomplete backups", True),
        ]
        for widget in screen.query("Checkbox, Button"):
            assert widget.region.area
            assert screen.query_one("#dialog").region.contains_region(widget.region)

        #>> Act
        await pilot.click("#show-safety")
        await pilot.click("#show-yours")
        await pilot.click("#save")
        await finished(pilot)

        #>>> Assert
        assert names(app) == ["pre-restore x"]
        assert hidden(app) == "1 hidden by filters"

    #>> Act
    again = TimeMachineApp(app.config_path, game_check=lambda: False)
    async with again.run_test(size=size) as pilot:
        await pilot.press("f2")
        await pilot.pause()

        #>>> Assert
        assert names(again) == ["pre-restore x"]


@pytest.mark.parametrize("close", ["escape", "cancel"])
async def test_filters_cancelledDialog_changesNothing(app, config, close):
    #> Arrange
    write_saves(config.backup_dir / "pre-restore x", "old")
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.press("f2", "f")
        await filters_dialog(pilot)
        await pilot.click("#show-safety")

        #>> Act
        if close == "escape":
            await pilot.press("escape")
        else:
            await pilot.click("#cancel")
        await finished(pilot)

        #>>> Assert
        assert names(app) == []
        assert not app.config_path.with_name("settings.json").exists()


async def test_filters_failedSave_reportsAndStillApplies(app, config):
    #> Arrange
    write_saves(config.backup_dir / "pre-restore x", "old")
    path = app.config_path.with_name("settings.json")
    path.mkdir()
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.press("f2", "f")
        await filters_dialog(pilot)
        await pilot.click("#show-safety")

        #>> Act
        await pilot.click("#save")
        await finished(pilot)

        #>>> Assert
        assert "Could not save" in log_text(app)
        assert names(app) == ["pre-restore x"]
        assert app.query_one("#backup-table").has_focus


async def save_safety_filter(app):
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.press("f2", "f")
        await filters_dialog(pilot)
        await pilot.click("#show-safety")
        await pilot.click("#save")
        await finished(pilot)


@pytest.mark.parametrize("name", ["settings.json", "Settings.JSON"])
async def test_save_filters_configNamedSettings_keepsConfig(tmp_path, config, name):
    #> Arrange
    path = tmp_path / name
    save_config(path, config)
    before = path.read_bytes()

    #>> Act
    await save_safety_filter(TimeMachineApp(path, game_check=lambda: False))

    #>>> Assert
    assert path.read_bytes() == before
    assert load_config(path) == (config, None)

    #>> Act
    again = TimeMachineApp(path, game_check=lambda: False)
    async with again.run_test(size=(80, 24)) as pilot:
        await pilot.pause()

        #>>> Assert
        assert again.config == config
        assert again.filters == Filters(safety=True)


async def test_save_filters_configLinkedToSettings_keepsConfig(app, config):
    #> Arrange
    os.link(app.config_path, app.config_path.with_name("settings.json"))
    before = app.config_path.read_bytes()

    #>> Act
    await save_safety_filter(app)

    #>>> Assert
    assert app.config_path.read_bytes() == before
    assert load_config(app.config_path) == (config, None)


async def test_filters_hundredHidden_showsFullCount(app, config):
    #> Arrange
    for number in range(100):
        write_saves(config.backup_dir / f"pre-restore {number}", "old", SAVE_FILES[:1])
    async with app.run_test(size=(80, 24)) as pilot:
        #>> Act
        await pilot.press("f2")
        await pilot.pause(0.2)

        #>>> Assert
        assert hidden(app) == "100 hidden by filters"
        label = app.query_one("#hidden")
        panel = app.query_one("#backups")
        assert label.region.width >= len(hidden(app))
        assert panel.region.contains_region(label.region)
        assert hidden(app) in label.render_line(0).text
        for button in panel.query(Button):
            assert panel.region.contains_region(button.region)
            assert button.region.width >= len(str(button.label)) + 2


def copy_game(config, name):
    folder = config.backup_dir / name
    folder.mkdir(parents=True)
    for file in config.game_dir.glob("*.dat"):
        (folder / file.name).write_bytes(file.read_bytes())
    return folder


def statuses(app) -> dict[str, str]:
    table = app.query_one("#backup-table", DataTable)
    return {name: str(table.get_row(name)[3]) for name in names(app)}


async def compared(pilot):
    await pilot.pause()

    def idle():
        return not any(
            w.group == "compare" and not w.is_finished for w in pilot.app.workers
        )

    await until(pilot, idle)
    await pilot.pause()


class HeldRead:

    def __init__(self, monkeypatch, folder):
        self.reading = threading.Event()
        self.release = threading.Event()
        self.done = threading.Event()
        real = hashlib.file_digest

        def digest(file, *args):
            if Path(file.name).parent != folder or self.reading.is_set():
                return real(file, *args)
            self.reading.set()
            assert self.release.wait(10)
            try:
                return real(file, *args)
            finally:
                self.done.set()

        monkeypatch.setattr(hashlib, "file_digest", digest)


async def start_load(pilot):
    await pilot.press("l")
    screen = await dialog(pilot)
    screen.query_one("#phrase", Input).value = "YES"
    screen.query_one("#phrase", Input).focus()
    await pilot.press("enter")


def select(app, name):
    table = app.query_one("#backup-table", DataTable)
    table.move_cursor(row=table.get_row_index(name))


# Each set of backup names the table was told to mark, in order
@pytest.fixture
def marked(monkeypatch) -> list[set[str]]:
    calls = []
    real = BackupsPanel.mark_current

    def record(panel, found):
        calls.append(set(found))
        real(panel, found)

    monkeypatch.setattr(BackupsPanel, "mark_current", record)
    return calls


@pytest.mark.parametrize("size", [(80, 24), (100, 30)])
async def test_compare_matchingBackup_marksCurrent(app, config, size):
    #> Arrange
    long = "a long backup name that has to be cut short to fit the table"
    copy_game(config, long)
    write_saves(config.backup_dir / "other", "old")
    async with app.run_test(size=size) as pilot:
        #>> Act
        await pilot.press("f2")
        await compared(pilot)

        #>>> Assert
        assert statuses(app) == {long: "current", "other": "ok"}
        table = app.query_one("#backup-table", DataTable)
        assert table.virtual_size.width <= table.size.width


async def test_compare_resizeThenNewList_keepsThenClearsMark(app, config):
    #> Arrange
    copy_game(config, "same")
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.press("f2")
        await compared(pilot)

        #>> Act
        await pilot.resize_terminal(100, 30)
        await pilot.pause(0.1)

        #>>> Assert
        assert statuses(app) == {"same": "current"}

        #>> Act
        app.query_one(BackupsPanel).show(list_backups(config), app.filters)

        #>>> Assert
        assert statuses(app) == {"same": "ok"}


async def test_compare_loadedBackup_movesMark(app, config):
    #> Arrange
    write_saves(config.backup_dir / "old one", "old")
    copy_game(config, "was current")
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.press("f2")
        await compared(pilot)
        select(app, "old one")

        #>> Act
        await start_load(pilot)
        await finished(pilot)
        await compared(pilot)

        #>>> Assert
        assert statuses(app)["old one"] == "current"
        assert statuses(app)["was current"] == "ok"


async def test_load_runningComparison_waitsForIt(app, config):
    #> Arrange
    write_saves(config.backup_dir / "one", "old")
    live = read_saves(config.game_dir)
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.press("f2")
        await compared(pilot)
        with compare.FILE_LOCK:
            #>> Act
            await start_load(pilot)
            await until(pilot, lambda: app.busy)
            await pilot.pause(0.2)

            #>>> Assert
            assert read_saves(config.game_dir) == live
            assert app.busy

        #>> Act
        await finished(pilot)

        #>>> Assert
        assert read_saves(config.game_dir)["CCGameManager.dat"] == "old:CCGameManager.dat"


async def test_edit_fileOpenInComparison_waitsForIt(app, config, monkeypatch):
    #> Arrange
    folder = copy_game(config, "one")
    held = HeldRead(monkeypatch, folder)
    async with app.run_test(size=(80, 24)) as pilot:
        try:
            await pilot.press("f2")
            await until(pilot, held.reading.is_set)
            await pilot.press("e")
            screen = await edit_dialog(pilot)
            screen.query_one("#edit-name", Input).value = "two"

            #>> Act
            await pilot.click("#save")
            await until(pilot, lambda: app.busy)
            await pilot.pause(0.2)

            #>>> Assert
            assert app.busy and folder.exists()
        finally:
            held.release.set()

        #>> Act
        await finished(pilot)
        await compared(pilot)

        #>>> Assert
        assert "Renamed one to two." in log_text(app)
        assert statuses(app) == {"two": "current"}


async def test_cleanup_runningComparison_stillRuns(
    app, config, recycle_bin, monkeypatch
):
    #> Arrange
    held = HeldRead(monkeypatch, copy_game(config, "one"))
    async with app.run_test(size=(80, 24)) as pilot:
        try:
            await pilot.press("f2")
            await until(pilot, held.reading.is_set)
            write_saves(config.game_dir / ".tm-0123abcd", "left", SAVE_FILES[:1])

            #>> Act
            await pilot.press("r")

            #>>> Assert
            await until(pilot, lambda: (recycle_bin / ".tm-0123abcd").exists())
            assert compare.FILE_LOCK.locked()
        finally:
            held.release.set()
        await compared(pilot)


async def test_compare_openPopup_stillMarks(app, config, monkeypatch):
    #> Arrange
    held = HeldRead(monkeypatch, copy_game(config, "one"))
    async with app.run_test(size=(80, 24)) as pilot:
        try:
            await pilot.press("f2")
            await until(pilot, held.reading.is_set)

            #>> Act
            await pilot.press("delete")
            await dialog(pilot)
        finally:
            held.release.set()
        await compared(pilot)
        await pilot.press("escape")
        await finished(pilot)

        #>>> Assert
        assert statuses(app) == {"one": "current"}


async def test_compare_overtakenByOperation_marksNothing(
    app, config, monkeypatch, marked
):
    #> Arrange
    write_saves(config.backup_dir / "old one", "old")
    held = HeldRead(monkeypatch, copy_game(config, "was current"))
    async with app.run_test(size=(80, 24)) as pilot:
        try:
            await pilot.press("f2")
            await until(pilot, held.reading.is_set)
            select(app, "old one")

            #>> Act
            await start_load(pilot)
            await until(pilot, lambda: app.busy)
        finally:
            held.release.set()
        await finished(pilot)
        await until(pilot, held.done.is_set)
        await compared(pilot)
        await pilot.pause(0.2)

        #>>> Assert
        assert statuses(app)["was current"] == "ok"
        assert statuses(app)["old one"] == "current"
        assert all("was current" not in found for found in marked)


async def test_compare_oldFolder_ignoresResult(
    app, config, tmp_path, monkeypatch, marked
):
    #> Arrange
    held = HeldRead(monkeypatch, copy_game(config, "one"))
    other = Config(
        game_dir=write_saves(tmp_path / "other game", "else"),
        backup_dir=config.backup_dir,
    )
    async with app.run_test(size=(80, 24)) as pilot:
        try:
            await pilot.press("f2")
            await until(pilot, held.reading.is_set)

            #>> Act
            app.post_message(SettingsPanel.Changed(other, persist=False))
            await until(pilot, lambda: app.config == other)
        finally:
            held.release.set()
        await until(pilot, held.done.is_set)
        await compared(pilot)
        await pilot.pause(0.2)

        #>>> Assert
        assert statuses(app) == {"one": "ok"}
        assert all("one" not in found for found in marked)


@pytest.mark.parametrize("saved, used", [("nord", "nord"), ("no such theme", "onyx")])
async def test_startup_savedTheme_usesItOrDefault(app, config, saved, used):
    #> Arrange
    save_config(app.config_path, Config(config.game_dir, config.backup_dir, saved))

    async with app.run_test() as pilot:
        #>> Act
        await pilot.pause()

        #>>> Assert
        assert app.theme == used
        assert app.query_one("#theme-select", Select).value == used


async def test_theme_select_pickedTheme_changesNothingYet(app):
    #> Arrange
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.press("f3")
        before = app.config_path.read_bytes()

        #>> Act
        app.query_one("#theme-select", Select).value = "nord"
        await pilot.pause()

        #>>> Assert
        assert app.theme == "onyx"
        assert app.config_path.read_bytes() == before


@pytest.mark.parametrize("button, persisted", [("#apply", False), ("#save", True)])
async def test_change_theme_buttonPressed_appliesAndMaybeSaves(app, button, persisted):
    async with app.run_test(size=(110, 34)) as pilot:
        #> Arrange
        await pilot.press("f3")
        app.query_one("#theme-select", Select).value = "nord"

        #>> Act
        await pilot.click(button)
        await pilot.pause()

        #>>> Assert
        assert app.theme == "nord"
        assert load_config(app.config_path)[0].theme == ("nord" if persisted else "onyx")


async def test_change_theme_reset_restoresSelection(app):
    async with app.run_test(size=(110, 34)) as pilot:
        #> Arrange
        await pilot.press("f3")
        app.query_one("#theme-select", Select).value = "nord"

        #>> Act
        await pilot.click("#reset")
        await pilot.pause()

        #>>> Assert
        assert app.query_one("#theme-select", Select).value == "onyx"
        assert app.theme == "onyx"

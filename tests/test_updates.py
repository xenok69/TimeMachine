"""Tests for auto updates"""

import io
import json
from dataclasses import replace
from pathlib import Path

import pytest
from textual.widgets import Checkbox

from timemachine import __version__
from timemachine.core import updates
from timemachine.core.config import Config, load_config, save_config
from timemachine.ui.app import TimeMachineApp
from timemachine.ui.modals import UpdateScreen


def reply_with(monkeypatch, body: bytes) -> list[str]:
    asked = []

    def fake(url, timeout):
        asked.append(url)
        return io.BytesIO(body)

    monkeypatch.setattr(updates, "urlopen", fake)
    return asked


def release(title) -> bytes:
    return json.dumps({"name": title, "tag_name": "major"}).encode()


@pytest.fixture
def app(tmp_path, config):
    path = tmp_path / "config.ini"
    save_config(path, config)
    return TimeMachineApp(path, game_check=lambda: False)


async def until(pilot, condition):
    for _ in range(200):
        await pilot.pause(0.02)
        if condition():
            return
    raise AssertionError("condition was never met")


async def checked(pilot):
    await until(
        pilot,
        lambda: all(w.is_finished for w in pilot.app.workers if w.group == "update"),
    )


@pytest.mark.parametrize("title", ["v2.1.1", "v2.2", "V3.0.0", "10.0.0", " v2.1.1 "])
def test_different_release_higherTitle_returnsNewer(monkeypatch, title):
    #> Arrange
    reply_with(monkeypatch, release(title))

    #>> Act
    found = updates.different_release("2.1.0")

    #>>> Assert
    assert found == (title.strip(), True)


@pytest.mark.parametrize("title", ["v2.0.9", "v2.0", "v1.4"])
def test_different_release_lowerTitle_returnsOlder(monkeypatch, title):
    #> Arrange
    reply_with(monkeypatch, release(title))

    #>> Act
    found = updates.different_release("2.1.0")

    #>>> Assert
    assert found == (title, False)


@pytest.mark.parametrize("title", ["v2.1.0", "v2.1", "major", "", None])
def test_different_release_sameOrNotVersion_returnsNone(monkeypatch, title):
    #> Arrange
    reply_with(monkeypatch, release(title))

    #>> Act
    found = updates.different_release("2.1.0")

    #>>> Assert
    assert found is None


@pytest.mark.parametrize("body", [b"", b"not json", b"[]", b"{}", b"[" * 100_000])
def test_different_release_badReply_returnsNone(monkeypatch, body):
    #> Arrange
    reply_with(monkeypatch, body)

    #>> Act
    found = updates.different_release("2.1.0")

    #>>> Assert
    assert found is None


def test_different_release_offline_returnsNone():
    #> Arrange
    current = "2.1.0"

    #>> Act
    found = updates.different_release(current)

    #>>> Assert
    assert found is None


def test_different_release_unknownInstalledVersion_returnsNone(monkeypatch):
    #> Arrange
    reply_with(monkeypatch, release("v9.0.0"))

    #>> Act
    found = updates.different_release("failed to load version")

    #>>> Assert
    assert found is None


def test_save_config_checkTurnedOff_loadsIt(tmp_path, config):
    #> Arrange
    path = tmp_path / "config.ini"
    wanted = replace(config, check_updates=False)

    #>> Act
    save_config(path, wanted)
    loaded = load_config(path)

    #>>> Assert
    assert loaded == (wanted, None)


@pytest.mark.parametrize(
    "section", ["", "[updates]\n", "[updates]\ncheck_at_startup = maybe\n"]
)
def test_load_config_noValidCheckChoice_turnsCheckOn(tmp_path, section):
    #> Arrange
    path = tmp_path / "config.ini"
    text = "[directories]\nappdata = C:\\gd\nsave_to = D:\\saves\n" + section
    path.write_text(text, encoding="utf-8")

    #>> Act
    loaded = load_config(path)

    #>>> Assert
    assert loaded == (Config(Path("C:\\gd"), Path("D:\\saves")), None)


@pytest.mark.parametrize("size", [(80, 24), (110, 34)])
@pytest.mark.parametrize("button, opened", [("#download", [updates.LATEST_PAGE]), ("#later", [])])
async def test_check_update_newerRelease_offersDownload(app, monkeypatch, size, button, opened):
    #> Arrange
    reply_with(monkeypatch, release("v99.0.0"))
    pages = []
    monkeypatch.setattr("webbrowser.open", lambda url: pages.append(url) or True)

    async with app.run_test(size=size) as pilot:
        await until(pilot, lambda: isinstance(app.screen, UpdateScreen))

        #>> Act
        await pilot.click(button)
        await checked(pilot)

        #>>> Assert
        assert pages == opened
        assert not isinstance(app.screen, UpdateScreen)


@pytest.mark.parametrize("size", [(80, 24), (110, 34)])
@pytest.mark.parametrize("button, opened", [("#download", [updates.LATEST_PAGE]), ("#later", [])])
async def test_check_update_olderRelease_warnsUser(app, monkeypatch, size, button, opened):
    #> Arrange
    reply_with(monkeypatch, release("v0.0.1"))
    pages = []
    monkeypatch.setattr("webbrowser.open", lambda url: pages.append(url) or True)

    async with app.run_test(size=size) as pilot:
        await until(pilot, lambda: isinstance(app.screen, UpdateScreen))
        title = app.screen.query_one("#dialog").border_title

        #>> Act
        await pilot.click(button)
        await checked(pilot)

        #>>> Assert
        assert title == "Slow down buddy!"
        assert pages == opened
        assert not isinstance(app.screen, UpdateScreen)


async def test_check_update_sameVersion_showsNoPopup(app, monkeypatch):
    #> Arrange
    asked = reply_with(monkeypatch, release(f"v{__version__}"))

    async with app.run_test() as pilot:
        #>> Act
        await checked(pilot)

        #>>> Assert
        assert asked == [updates.LATEST_API]
        assert not isinstance(app.screen, UpdateScreen)


async def test_on_mount_checkTurnedOff_asksNothing(app, config, monkeypatch):
    #> Arrange
    asked = reply_with(monkeypatch, release("v99.0.0"))
    save_config(app.config_path, replace(config, check_updates=False))

    async with app.run_test() as pilot:
        #>> Act
        await checked(pilot)

        #>>> Assert
        assert asked == []
        assert app.query_one("#update-check", Checkbox).value is False


@pytest.mark.parametrize(
    "button, saved", [("#save", False), ("#apply", True), ("#reset", True), (None, True)]
)
async def test_on_settings_panel_changed_untickedCheck_savesOnlyOnSave(app, button, saved):
    #> Arrange
    async with app.run_test(size=(110, 50)) as pilot:
        app.action_view("settings")
        await pilot.pause()

        #>> Act
        app.query_one("#update-check", Checkbox).value = False
        if button:
            await pilot.click(button)
        await pilot.pause()

        #>>> Assert
        assert load_config(app.config_path)[0].check_updates is saved


async def test_on_button_pressed_resetAfterSave_restoresSavedCheck(app):
    #> Arrange
    async with app.run_test(size=(110, 50)) as pilot:
        app.action_view("settings")
        await pilot.pause()
        box = app.query_one("#update-check", Checkbox)
        box.value = False
        await pilot.click("#save")
        box.value = True

        #>> Act
        await pilot.click("#reset")
        await pilot.pause()

        #>>> Assert
        assert box.value is False

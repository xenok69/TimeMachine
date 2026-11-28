"""Settings view."""

from pathlib import Path

from textual.app import ComposeResult
from textual.containers import Horizontal, VerticalScroll
from textual.message import Message
from textual.widgets import Button, Input, Label, Select, Static

from ...core.config import Config


def parse_directory(text: str) -> Path | None:
    text = text.strip().strip('"').strip()
    path = Path(text)
    return path if text and path.is_absolute() else None

class SettingsPanel(VerticalScroll):
    class Changed(Message):
        def __init__(self, config: Config, persist: bool) -> None:
            super().__init__()
            self.config = config
            self.persist = persist

    class Rejected(Message):
        def __init__(self, reason: str) -> None:
            super().__init__()
            self.reason = reason

    class ThemeChosen(Message):
        def __init__(self, theme: str) -> None:
            super().__init__()
            self.theme = theme

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._current: Config | None = None
        self._theme: str | None = None

    def compose(self) -> ComposeResult:
        yield Label("Geometry Dash save folder")
        yield Input(id="game-input", compact=True, select_on_focus=False)
        yield Label("Backup folder", classes="spaced")
        yield Input(id="backup-input", compact=True, select_on_focus=False)
        with Horizontal(classes="buttons"):
            yield Button("Save to config.ini", id="save", variant="success", compact=True)
            yield Button("Use for this session", id="apply", compact=True)
            yield Button("Reset", id="reset", compact=True)
        yield Static(
            "Use full paths. A new backup folder is created with your first backup.",
            classes="hint",
        )
        self._theme = self.app.theme
        yield Label("Default theme  (saved when picked)", classes="spaced")
        yield Select.from_values(
            sorted(self.app.available_themes),
            value=self._theme,
            id="theme-select",
            allow_blank=False,
            compact=True,
        )

    def show_config(self, config: Config) -> None:
        self._current = config
        self.query_one("#game-input", Input).value = str(config.game_dir)
        self.query_one("#backup-input", Input).value = str(config.backup_dir)

    def _submit(self, persist: bool) -> None:
        game = parse_directory(self.query_one("#game-input", Input).value)
        backups = parse_directory(self.query_one("#backup-input", Input).value)
        if game is None or backups is None:
            self.post_message(
                self.Rejected(r"Enter full paths, for example D:\Backups\Geometry Dash")
            )
            return
        self.post_message(self.Changed(Config(game, backups), persist))

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        if event.button.id == "reset":
            self.show_config(self._current)
        else:
            self._submit(persist=event.button.id == "save")

    def on_select_changed(self, event: Select.Changed) -> None:
        event.stop()
        if event.value == self._theme:
            return
        self._theme = event.value
        self.post_message(self.ThemeChosen(event.value))

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        self._submit(persist=False)
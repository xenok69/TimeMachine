"""Settings view."""

from pathlib import Path

from textual.app import ComposeResult
from textual.containers import Horizontal, VerticalScroll
from textual.message import Message
from textual.widgets import Button, Checkbox, Input, Label, Select, Static

from ...core.config import DEFAULT_THEME, Config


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

    class GameFolderEdited(Message):
        def __init__(self, path: Path) -> None:
            super().__init__()
            self.path = path

    class Rejected(Message):
        def __init__(self, reason: str) -> None:
            super().__init__()
            self.reason = reason

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._current: Config | None = None
        self._checked: Path | None = None

    def compose(self) -> ComposeResult:
        yield Label("Geometry Dash save folder")
        yield Input(id="game-input", compact=True, select_on_focus=False)
        yield Label("Backup folder", classes="spaced")
        yield Input(id="backup-input", compact=True, select_on_focus=False)
        yield Static(
            "Use full paths. A new backup folder is created with your first backup.",
            classes="hint",
        )
        yield Label("Theme", classes="spaced")
        yield Select.from_values(
            sorted(self.app.available_themes),
            value=DEFAULT_THEME,
            id="theme-select",
            allow_blank=False,
            compact=True,
        )
        yield Label("Updates", classes="spaced")
        yield Checkbox("Check at startup", True, id="update-check", compact=True)
        with Horizontal(classes="buttons"):
            yield Button("Save to config.ini", id="save", variant="success", compact=True)
            yield Button("Use for this session", id="apply", compact=True)
            yield Button("Reset", id="reset", compact=True)

    def show_config(self, config: Config) -> None:
        self._current = config
        self._checked = config.game_dir
        self.query_one("#game-input", Input).value = str(config.game_dir)
        self.query_one("#backup-input", Input).value = str(config.backup_dir)
        self.query_one("#theme-select", Select).value = config.theme
        self.query_one("#update-check", Checkbox).value = config.check_updates

    def _submit(self, persist: bool) -> None:
        game = parse_directory(self.query_one("#game-input", Input).value)
        backups = parse_directory(self.query_one("#backup-input", Input).value)
        if game is None or backups is None:
            self.post_message(
                self.Rejected(r"Enter full paths, for example D:\Backups\Geometry Dash")
            )
            return
        theme = self.query_one("#theme-select", Select).value
        check_updates = self.query_one("#update-check", Checkbox).value
        self.post_message(self.Changed(Config(game, backups, theme, check_updates), persist))

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        if event.button.id == "reset":
            self.show_config(self._current)
        else:
            self._submit(persist=event.button.id == "save")

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        self._submit(persist=False)
    def on_descendant_blur(self, event) -> None:
        #>> Check the typed game folder once the text box is left
        if getattr(event.widget, "id", None) != "game-input":
            return
        path = parse_directory(event.widget.value)
        if path is not None and path != self._checked:
            self._checked = path
            self.post_message(self.GameFolderEdited(path))

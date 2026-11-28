"""Create backup view."""

from textual.app import ComposeResult
from textual.containers import Horizontal, VerticalScroll
from textual.message import Message
from textual.widgets import Button, Input, Label, Static

from ...core.backups import OPTIONAL_FILES, SAVE_FILES, default_name
from ...core.config import Config


class CreatePanel(VerticalScroll):
    class Requested(Message):
        def __init__(self, name: str) -> None:
            super().__init__()
            self.name = name

    def compose(self) -> ComposeResult:
        yield Label("Backup name  (blank = date and time)")
        with Horizontal(classes="field-row"):
            yield Input(id="name-input", compact=True)
            yield Button("Create", id="create-button", variant="success", compact=True)
        yield Static(id="paths", classes="hint", markup=False)
        yield Static(
            f"Copies {', '.join(SAVE_FILES)}, "
            f"plus {', '.join(OPTIONAL_FILES)} if present",
            classes="hint",
            markup=False,
        )

    def on_mount(self) -> None:
        self.refresh_name()
        self.set_interval(15, self.refresh_name)

    def refresh_name(self) -> None:
        self.query_one("#name-input", Input).placeholder = default_name()

    def show_config(self, config: Config) -> None:
        self.query_one("#paths", Static).update(
            f"From  {config.game_dir}\nTo    {config.backup_dir}"
        )

    def _request(self) -> None:
        typed = self.query_one("#name-input", Input).value.strip()
        self.post_message(self.Requested(typed or default_name()))

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self._request()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        self._request()
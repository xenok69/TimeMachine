"""Pop-up dialogs."""

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Checkbox, Input, Label

from ..core.notes import NOTE_LIMIT
from ..core.recovery import Interrupted
from ..core.settings import Filters


class ConfirmScreen(ModalScreen[bool]):
    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def __init__(
        self,
        title: str,
        message: str,
        confirm_label: str,
        phrase: str | None = None,
    ) -> None:
        super().__init__()
        self.heading = title
        self.message = message
        self.confirm_label = confirm_label
        self.phrase = phrase

    def compose(self) -> ComposeResult:
        with VerticalScroll(id="dialog") as dialog:
            dialog.border_title = self.heading
            yield Label(self.message, id="message", markup=False)
            if self.phrase:
                yield Input(
                    placeholder=f"Type {self.phrase} to confirm",
                    id="phrase",
                    compact=True,
                )
            with Horizontal(classes="buttons"):
                yield Button("Cancel", id="cancel", compact=True)
                yield Button(
                    self.confirm_label,
                    id="confirm",
                    variant="warning",
                    compact=True,
                    disabled=self.phrase is not None,
                )

    def on_mount(self) -> None:
        self.query_one("#phrase" if self.phrase else "#cancel").focus()

    def _typed(self, value: str) -> bool:
        return value.strip().casefold() == self.phrase.casefold()

    def on_input_changed(self, event: Input.Changed) -> None:
        self.query_one("#confirm", Button).disabled = not self._typed(event.value)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if self._typed(event.value):
            self.dismiss(True)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "confirm")

    def action_cancel(self) -> None:
        self.dismiss(False)

#>> Result: (new name, note), or None if cancelled
class EditScreen(ModalScreen[tuple[str, str] | None]):
    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def __init__(self, name: str, note: str, is_safety: bool) -> None:
        super().__init__()
        self.backup_name = name
        self.note = note
        self.is_safety = is_safety

    def compose(self) -> ComposeResult:
        with VerticalScroll(id="dialog") as dialog:
            dialog.border_title = "Edit backup"
            yield Label("Name")
            yield Input(self.backup_name, id="edit-name", compact=True)
            yield Label("Note", classes="spaced")
            yield Input(
                self.note,
                placeholder=f"Optional, up to {NOTE_LIMIT} characters",
                max_length=NOTE_LIMIT if len(self.note) <= NOTE_LIMIT else 0,
                id="edit-note",
                compact=True,
            )
            if self.is_safety:
                yield Label(
                    "Renaming this safety backup makes it one of yours.", classes="hint"
                )
            with Horizontal(classes="buttons"):
                yield Button("Cancel", id="cancel", compact=True)
                yield Button("Save", id="save", variant="success", compact=True)

    def on_mount(self) -> None:
        self.query_one("#edit-name").focus()

    def _save(self) -> None:
        name = self.query_one("#edit-name", Input).value
        self.dismiss((name, self.query_one("#edit-note", Input).value))

    def on_input_submitted(self) -> None:
        self._save()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "save":
            self._save()
        else:
            self.dismiss(None)

    def action_cancel(self) -> None:
        self.dismiss(None)

class FiltersScreen(ModalScreen[Filters | None]):
    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def __init__(self, filters: Filters) -> None:
        super().__init__()
        self.filters = filters

    def compose(self) -> ComposeResult:
        with VerticalScroll(id="dialog") as dialog:
            dialog.border_title = "Filters"
            for kind, label in (
                ("yours", "Your backups"),
                ("safety", "Safety backups"),
                ("incomplete", "Incomplete backups"),
            ):
                value = getattr(self.filters, kind)
                yield Checkbox(label, value, id=f"show-{kind}", compact=True)
            with Horizontal(classes="buttons"):
                yield Button("Cancel", id="cancel", compact=True)
                yield Button("Save", id="save", variant="success", compact=True)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id != "save":
            self.dismiss(None)
            return
        boxes = self.query(Checkbox)
        self.dismiss(Filters(**{b.id.removeprefix("show-"): b.value for b in boxes}))

    def action_cancel(self) -> None:
        self.dismiss(None)

#>> Result: True to open the download page
class UpdateScreen(ModalScreen[bool]):
    BINDINGS = [Binding("escape", "later", "Later")]

    def __init__(self, latest: str, current: str, newer: bool) -> None:
        super().__init__()
        self.latest = latest
        self.current = current
        self.newer = newer

    def compose(self) -> ComposeResult:
        if self.newer:
            title = "Update available"
            message = f"Time Machine {self.latest} is available. You have {self.current}."
            dismiss_label = "Later"
        else:
            title = "Slow down buddy!"
            message = (
                f"You have {self.current}, but the latest release is {self.latest}.\n"
                "Please make sure this copy came from the releases page."
            )
            dismiss_label = "OK"
        with VerticalScroll(id="dialog") as dialog:
            dialog.border_title = title
            yield Label(
                f"{message}\nYou can turn this check off in Settings (F3).",
                id="message",
                markup=False,
            )
            with Horizontal(classes="buttons"):
                yield Button(dismiss_label, id="later", compact=True)
                yield Button(
                    "Open download page",
                    id="download",
                    variant="success" if self.newer else "warning",
                    compact=True,
                )

    def on_mount(self) -> None:
        self.query_one("#later").focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "download")

    def action_later(self) -> None:
        self.dismiss(False)

#>> Result: "restore" or "keep" (the button id), or None to decide later
class RecoveryScreen(ModalScreen[str | None]):
    BINDINGS = [Binding("escape", "later", "Later")]
    AUTO_FOCUS = "#dialog"

    def __init__(self, item: Interrupted) -> None:
        super().__init__()
        self.item = item

    def compose(self) -> ComposeResult:
        files = "\n".join(
            f"  {name}  {modified:%Y-%m-%d %H:%M}" for name, modified in self.item.files
        )
        with VerticalScroll(id="dialog") as dialog:
            dialog.border_title = "Interrupted operation"
            yield Label(
                f"{self.item.folder}\n\n"
                f"Previous files left behind, with their dates:\n{files}\n\n"
                "The interruption may have happened after copying finished.\n"
                "Press Escape to decide later.",
                id="message",
                markup=False,
            )
            with Horizontal(classes="buttons"):
                yield Button("Restore previous files", id="restore", compact=True)
                yield Button("Keep current files", id="keep", compact=True)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id)

    def action_later(self) -> None:
        self.dismiss(None)
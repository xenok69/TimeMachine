"""Backups view: the table, details and action buttons."""

from rich.text import Text
from textual import events
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.message import Message
from textual.widgets import Button, DataTable, Static

from ...core.backups import SAVE_FILES, Backup
from ...core.settings import Filters
from ..styles import theme_style


_OTHER_COLUMNS = 39
_STATUS_WIDTH = 7
_NOTE_MIN = 4


def format_size(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    if size < 1024**2:
        return f"{size / 1024:.1f} KB"
    return f"{size / 1024**2:.1f} MB"


def status_of(app: App, backup: Backup, current: bool = False) -> Text:
    if not backup.complete:
        found = len(SAVE_FILES) - len(backup.missing)
        return Text(f"{found}/{len(SAVE_FILES)}", style=theme_style(app, "warning"))
    if current:
        return Text("current", style=theme_style(app, "primary", bold=True))
    if backup.is_safety:
        return Text("safety", style=theme_style(app, "secondary"))
    return Text("ok", style=theme_style(app, "success"))


class BackupsPanel(Vertical):
    BINDINGS = [
        Binding("l", "load", "Load"),
        Binding("e", "edit", "Edit"),
        Binding("delete", "delete", "Delete"),
        Binding("r", "refresh", "Refresh"),
        Binding("f", "filters", "Filters"),
    ]

    class LoadRequested(Message):
        #>> missing: save file names the backup lacks
        def __init__(self, name: str, missing: tuple[str, ...] = ()) -> None:
            super().__init__()
            self.name = name
            self.missing = missing

    class EditRequested(Message):
        def __init__(self, name: str) -> None:
            super().__init__()
            self.name = name

    class DeleteRequested(Message):
        def __init__(self, name: str) -> None:
            super().__init__()
            self.name = name

    class DeleteAllRequested(Message):
        pass

    class RefreshRequested(Message):
        pass

    class FiltersRequested(Message):
        pass

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        #>> Every backup, including the filtered out ones
        self._all: list[Backup] = []
        self._filters = Filters()
        #>> Visible backups by name
        self._backups: dict[str, Backup] = {}
        #>> Names of the backups that match the game saves
        self._current: set[str] = set()

    def compose(self) -> ComposeResult:
        yield DataTable(id="backup-table", cursor_type="row", zebra_stripes=True)
        yield Static(id="details", classes="hint", markup=False)
        with Horizontal(classes="buttons"):
            yield Button("Load", id="load", variant="success", compact=True)
            yield Button("Edit", id="edit", compact=True)
            yield Button("Delete", id="delete", variant="warning", compact=True)
        with Horizontal(classes="buttons narrow"):
            yield Button("Delete all", id="delete-all", variant="error", compact=True)
            yield Button("Refresh", id="refresh", compact=True)
            yield Button("Filters", id="filters", compact=True)
            yield Static(id="hidden", classes="hint")

    def on_mount(self) -> None:
        self._update_details()

    @property
    def selected(self) -> Backup | None:
        table = self.query_one(DataTable)
        if not table.row_count:
            return None
        key = table.coordinate_to_cell_key(table.cursor_coordinate).row_key
        return self._backups.get(key.value)

    def get(self, name: str) -> Backup | None:
        return self._backups.get(name)

    @property
    def hidden_count(self) -> int:
        return len(self._all) - len(self._backups)

    def show(self, backups: list[Backup], filters: Filters) -> None:
        table = self.query_one(DataTable)
        previous = self.selected.name if self.selected else None
        if backups is not self._all:
            self._all, self._current = list(backups), set()
        self._filters = filters
        visible = [b for b in backups if filters.allows(b)]
        self._backups = {b.name: b for b in visible}
        table.clear(columns=True)

        longest = max((Text(b.name).cell_len for b in visible), default=0)
        spare = table.size.width - _OTHER_COLUMNS - 2
        name_width = max(10, min(longest, spare - _NOTE_MIN))
        note_width = max(_NOTE_MIN, spare - name_width)
        table.add_column("Name", width=name_width)
        table.add_columns("Saved", "Size")
        table.add_column("Status", width=_STATUS_WIDTH, key="status")
        table.add_column("Note", width=note_width)
        for backup in visible:
            table.add_row(
                Text(backup.name, no_wrap=True, overflow="ellipsis"),
                backup.modified.strftime("%Y-%m-%d %H:%M"),
                format_size(backup.size),
                status_of(self.app, backup, backup.name in self._current),
                Text(backup.note, no_wrap=True, overflow="ellipsis"),
                key=backup.name,
            )
        if previous in self._backups:
            table.move_cursor(row=table.get_row_index(previous))
        self._update_details()

    #>> names: backups that match the game saves
    def mark_current(self, names: set[str]) -> None:
        self._current = set(names)
        table = self.query_one(DataTable)
        for name, backup in self._backups.items():
            status = status_of(self.app, backup, name in self._current)
            table.update_cell(name, "status", status)

    def _update_details(self) -> None:
        backup = self.selected
        if backup is None and self._all:
            text = "All backups are filtered out. Press F to change."
        elif backup is None:
            text = "No backups here yet. Create one with F1."
        elif backup.missing:
            text = f"Missing: {', '.join(backup.missing)}"
            if not backup.loadable:
                text = f"Cannot be loaded. {text}"
        else:
            text = ""
        self.query_one("#details", Static).update(text)
        hidden = self.query_one("#hidden", Static)
        hidden.update(f"{self.hidden_count} hidden by filters")
        hidden.display = bool(self.hidden_count)
        self.query_one("#load", Button).disabled = not (backup and backup.loadable)
        self.query_one("#edit", Button).disabled = backup is None
        self.query_one("#delete", Button).disabled = backup is None
        self.query_one("#delete-all", Button).disabled = not self._all

    def on_resize(self, event: events.Resize) -> None:
        self.call_after_refresh(lambda: self.show(self._all, self._filters))

    def on_data_table_row_highlighted(self) -> None:
        self._update_details()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        action = {
            "load": self.action_load,
            "edit": self.action_edit,
            "delete": self.action_delete,
            "delete-all": lambda: self.post_message(self.DeleteAllRequested()),
            "refresh": self.action_refresh,
            "filters": self.action_filters,
        }[event.button.id]
        action()

    def action_load(self) -> None:
        backup = self.selected
        if backup and backup.loadable:
            self.post_message(self.LoadRequested(backup.name, backup.missing))

    def action_edit(self) -> None:
        if self.selected:
            self.post_message(self.EditRequested(self.selected.name))

    def action_delete(self) -> None:
        if self.selected:
            self.post_message(self.DeleteRequested(self.selected.name))

    def action_refresh(self) -> None:
        self.post_message(self.RefreshRequested())

    def action_filters(self) -> None:
        self.post_message(self.FiltersRequested())
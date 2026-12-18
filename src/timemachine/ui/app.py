"""Main application: layout, navigation and running operations."""

import asyncio
import contextlib
import datetime
import threading
import webbrowser
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from rich.text import Text
from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.widgets import ContentSwitcher, Footer, Label, OptionList, ProgressBar, RichLog
from textual.widgets.option_list import Option
from textual.worker import Worker, get_current_worker

from .. import __version__
from ..core import compare, updates
from ..core.backups import (
    Backup,
    BackupError,
    Progress,
    backup_exists,
    check_game_files,
    create_backup,
    delete_all_backups,
    delete_backup,
    edit_backup,
    list_backups,
    load_backup,
    reject_safety_name,
    validate_name,
)
from ..core.config import (
    DEFAULT_THEME,
    Config,
    default_config,
    load_config,
    save_config,
)
from ..core.game import is_game_running
from ..core.notes import one_line
from ..core.recovery import (
    Interrupted,
    clean_staging,
    find_interrupted,
    keep_current,
    restore_previous,
)
from ..core.settings import (
    Filters,
    load_filters,
    save_filters,
    settings_path,
)
from .modals import (
    ConfirmScreen,
    EditScreen,
    FiltersScreen,
    RecoveryScreen,
    UpdateScreen,
)
from .panels import AboutPanel, BackupsPanel, CreatePanel, SettingsPanel
from .styles import theme_style
from .theme import THEME

VIEWS = {
    "create": "Create backup",
    "backups": "Backups",
    "settings": "Settings",
    "about": "About",
}

class TimeMachineApp(App):
    CSS_PATH = "app.tcss"
    TITLE = "Time Machine"
    BINDINGS = [
        Binding("f1", "view('create')", "Create"),
        Binding("f2", "view('backups')", "Backups"),
        Binding("f3", "view('settings')", "Settings"),
        Binding("f4", "view('about')", "About"),
        Binding("escape", "menu", "Menu", show=False),
        Binding("ctrl+q", "quit", "Quit", priority=True),
    ]

    def __init__(
            self,
            config_path: Path,
            #>> game_check() returns True while Geometry Dash is running
            game_check: Callable[[], bool] = is_game_running,
    ) -> None:
        super().__init__()
        self.register_theme(THEME)
        self.config_path = config_path
        self.filters = Filters()
        self.game_check = game_check
        self.config: Config = default_config()
        self.busy = False
        self.recovering = False
        #>> Every log message, oldest first
        self.history: list[str] = []

    def compose(self) -> ComposeResult:
        with Horizontal(id="topbar"):
            yield Label(f"[b]Time Machine[/b] [dim]{__version__}[/dim]", id="brand")
            yield ProgressBar(total=100, show_eta=False, id="progress")
            yield Label("Ready", id="status", markup=False)
        with Horizontal(id="body"):
            menu = OptionList(
                *(Option(label, id=view) for view, label in VIEWS.items()),
                Option("Quit", id="quit"),
                id="menu",
            )
            menu.border_title = "Actions"
            yield menu
            with Vertical(id="main"):
                with ContentSwitcher(initial="create", id="views"):
                    yield CreatePanel(id="create")
                    yield BackupsPanel(id="backups")
                    yield SettingsPanel(id="settings")
                    yield AboutPanel(id="about")
                log = RichLog(id="log", wrap=True, min_width=20)
                log.border_title = "Log"
                yield log
        yield Footer(compact=True)

    def on_mount(self) -> None:
        self.theme_changed_signal.subscribe(self, lambda _: self.refresh_backups())
        try:
            self.config, warning = load_config(self.config_path)
        except OSError as error:
            warning = f"Could not use {self.config_path}: {error}. Using default folders."
        if self.config.theme not in self.available_themes:
            warning = f"Unknown theme {self.config.theme!r}. Using {DEFAULT_THEME}."
            self.config = replace(self.config, theme=DEFAULT_THEME)
        self.theme = self.config.theme
        self.settings_path = settings_path(self.config_path)
        self.filters = load_filters(self.settings_path)
        self.write_log("Welcome to Time Machine! Save and load offline Geometry Dash backups.")
        if warning:
            self.write_log(warning, "warning")
        self._config_changed()
        self.action_view("create")
        self.query_one("#menu").focus()
        if self.config.check_updates:
            self.check_update()

    @work(group="update")
    async def check_update(self) -> None:
        loop = asyncio.get_running_loop()
        found = loop.create_future()

        def ask() -> None:
            release = updates.different_release(__version__)
            #>> RuntimeError: the app has closed in the meantime
            with contextlib.suppress(RuntimeError):
                loop.call_soon_threadsafe(lambda: found.done() or found.set_result(release))

        #>> A daemon thread, so a slow network never delays quitting
        threading.Thread(target=ask, daemon=True).start()
        release = await found
        if release is None:
            return
        latest, newer = release
        if newer:
            self.write_log(f"Time Machine {latest} is available: {updates.LATEST_PAGE}")
        else:
            self.write_log(
                f"This version ({__version__}) is ahead of the latest release ({latest}).",
                "warning",
            )
        #>> Never cover another dialog or a running operation
        while self.busy or self.recovering or len(self.screen_stack) > 1:
            await asyncio.sleep(0.2)
        if await self.push_screen_wait(UpdateScreen(latest, __version__, newer)):
            if not webbrowser.open(updates.LATEST_PAGE):
                self.report(f"Could not open a browser. Visit {updates.LATEST_PAGE}")

    def write_log(self, message: str, level: str = "info") -> None:
        self.history.append(message)
        line = Text(datetime.datetime.now().strftime("%H:%M:%S  "), style="dim")
        style = ""
        if level != "info":
            style = theme_style(self, level, bold=level != "warning")
        line.append(message, style=style)
        self.query_one("#log", RichLog).write(line)

    def report(self, message: str, level: str = "error") -> None:
        self.write_log(message, level)
        self.notify(message, severity=level, markup=False)

    def _config_changed(self) -> None:
        self.theme = self.config.theme
        self.query_one(CreatePanel).show_config(self.config)
        self.query_one(SettingsPanel).show_config(self.config)
        self.write_log(f"Game folder:   {self.config.game_dir}")
        self.write_log(f"Backup folder: {self.config.backup_dir}")
        if not self.config.game_dir.is_dir():
            self.report(
                "Game folder not found. Is Geometry Dash installed? "
                "You can change the folder in Settings (F3).",
                "warning",
            )
        else:
            self.log_game_files(self.config.game_dir)
        self.refresh_backups()
        self.check_recovery()

    def log_game_files(self, folder: Path) -> None:
        found, required, optional = check_game_files(folder)
        if found:
            self.write_log(f"Found game files: {', '.join(found)}")
        if required:
            self.write_log(f"Game files not found in {folder}: {', '.join(required)}", "warning")
        if optional:
            self.write_log(
                f"Newer game files not found (platformer saves / music library): "
                f"{', '.join(optional)}",
                "warning",
            )

    def on_settings_panel_game_folder_edited(self, event: SettingsPanel.GameFolderEdited) -> None:
        if not event.path.is_dir():
            self.write_log(f"Game folder not found: {event.path}", "warning")
        else:
            self.write_log(f"Checking game folder: {event.path}")
            self.log_game_files(event.path)

    def refresh_backups(self) -> None:
        try:
            found = list_backups(
                self.config, warn=lambda message: self.write_log(message, "warning")
            )
        except BackupError as error:
            found = []
            self.report(str(error))
        self.query_one(BackupsPanel).show(found, self.filters)
        if not self.busy:
            self._compare(self.config, found)

    @work(thread=True, group="compare", exclusive=True)
    def _compare(self, config: Config, backups: list[Backup]) -> None:
        worker = get_current_worker()
        names = compare.current_backups(config, backups, stop=lambda: worker.is_cancelled)
        if not worker.is_cancelled:
            self.call_from_thread(self._compared, worker, config, names)

    #>> names: backups that match the game saves
    def _compared(self, worker: Worker, config: Config, names: set[str]) -> None:
        if not worker.is_cancelled and config == self.config:
            self.query_one(BackupsPanel).mark_current(names)

    @work(group="recovery")
    async def check_recovery(self) -> None:
        if self.busy or self.recovering:
            return
        self.recovering = True
        try:
            config = self.config

            def warn(message: str) -> None:
                self.write_log(message, "warning")
            for folder in clean_staging(config, log=warn):
                self.write_log(f"Moved the leftover folder {folder} to the Recycle Bin.")
            for item in find_interrupted(config, warn=warn):
                await self._recover(item)
        finally:
            self.recovering = False

    async def _recover(self, item: Interrupted) -> None:
        choice = await self.push_screen_wait(RecoveryScreen(item))
        if (
            choice == "restore"
            and item.folder == self.config.game_dir
            and await asyncio.to_thread(self.game_check)
            and not await self.push_screen_wait(
                ConfirmScreen(
                    "Geometry Dash is running",
                    "Close it first, or it may overwrite the restored files when it exits.",
                    "Restore anyway",
                )
            )
        ):
            choice = None
        if choice is None:
            self.write_log(
                f"Left {item.folder} as it is. Loading into it or overwriting it is "
                "refused until you press Refresh in Backups (F2) and choose.",
                "warning",
            )
            return
        if choice == "restore":
            operation, title = restore_previous, "Restoring previous files"
            message = f"Restored the previous files in {item.folder}."
        else:
            operation, title = keep_current, "Keeping current files"
            message = f"Kept the current files in {item.folder}."
        worker = self.run_operation(title, lambda _: operation(item), lambda _: message)
        if worker:
            await worker.wait()

    def action_view(self, view: str) -> None:
        if len(self.screen_stack) > 1:
            return
        menu = self.query_one("#menu", OptionList)
        menu.highlighted = menu.get_option_index(view)
        self._show(view)
        target = {
            "create": "#name-input",
            "backups": "#backup-table",
            "settings": "#game-input",
            "about": "#about",
        }[view]
        if not self.busy:
            self.query_one(target).focus()

    def _show(self, view: str) -> None:
        switcher = self.query_one("#views", ContentSwitcher)
        changed = switcher.current != view
        switcher.current = view
        switcher.border_title = VIEWS[view]
        if view == "backups" and changed:
            self.refresh_backups()

    def on_option_list_option_highlighted(self, event: OptionList.OptionHighlighted) -> None:
        if event.option_id in VIEWS:
            self._show(event.option_id)

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        if event.option_id == "quit":
            self.run_worker(self.action_quit())
        else:
            self.action_view(event.option_id)

    def action_menu(self) -> None:
        self.query_one("#menu").focus()

    async def action_quit(self) -> None:
        if self.busy:
            self.report("Files are being copied. Wait for it to finish.", "warning")
            return
        self.exit()

    @work(exclusive=True, group="ask")
    async def on_create_panel_requested(self, message: CreatePanel.Requested) -> None:
        config = self.config
        try:
            name = validate_name(message.name)
            reject_safety_name(name)
            exists = backup_exists(config, name)
        except (BackupError, OSError) as error:
            self.report(str(error))
            return
        if exists and not await self.push_screen_wait(
                ConfirmScreen(
                    "Overwrite backup?",
                    f"{name} already exists in {config.backup_dir}.\n"
                    "Its save files will be replaced with your current ones.",
                    "Overwrite",
                )
        ):
            self.write_log("No changes were made.")
            return
        if await asyncio.to_thread(self.game_check) and not await self.push_screen_wait(
                ConfirmScreen(
                    "Geometry Dash is running",
                    "It may save while the files are copied, and progress it has not "
                    "saved yet will be missing. Close it first to be safe.",
                    "Create anyway",
                )
        ):
            self.write_log("No changes were made.")
            return
        self.run_operation(
            "Creating backup",
            lambda progress: create_backup(config, name, overwrite=exists, progress=progress),
            lambda target: f"Backup created: {target}",
        )

    @work(exclusive=True, group="ask")
    async def on_backups_panel_load_requested(
            self, message: BackupsPanel.LoadRequested
    ) -> None:
        config, name = self.config, message.name
        warning = ""
        if await asyncio.to_thread(self.game_check):
            warning = (
                "GEOMETRY DASH IS RUNNING. Close it first, or it may overwrite "
                "the loaded files when it exits.\n\n"
            )
        lacking = ""
        if message.missing:
            lacking = (
                f"\nThis safety copy lacks: {', '.join(message.missing)}. "
                "Those game files stay as they are."
            )
        if not await self.push_screen_wait(
                ConfirmScreen(
                    "Load backup",
                    f"{warning}{name} will replace the save files in {config.game_dir}.\n"
                    "Your current files are saved as a 'pre-restore' backup first."
                    f"{lacking}",
                    "Load",
                    phrase="YES",
                )
        ):
            self.write_log("No changes were made.")
            return
        if await asyncio.to_thread(self.game_check) and not await self.push_screen_wait(
                ConfirmScreen(
                    "Geometry Dash is running",
                    "Close it first, or it may overwrite the loaded files when it exits.",
                    "Load anyway",
                )
        ):
            self.write_log("No changes were made.")
            return

        def done(safety: str | None) -> str:
            kept = f" Your previous files are in '{safety}'." if safety else ""
            return f"Loaded {name} into Geometry Dash.{kept}"

        self.run_operation(
            "Loading backup",
            lambda progress: load_backup(config, name, progress=progress),
            done,
        )

    @work(exclusive=True, group="ask")
    async def on_backups_panel_edit_requested(
            self, message: BackupsPanel.EditRequested
    ) -> None:
        config, name = self.config, message.name
        backup = self.query_one(BackupsPanel).get(name)
        if backup is None:
            return
        answer = await self.push_screen_wait(
            EditScreen(name, backup.note, backup.is_safety)
        )
        if answer is None or answer == (name, backup.note):
            self.write_log("No changes were made.")
            return
        new_name, note = answer
        changed_note = None if one_line(note) == backup.note else note
        self.run_operation(
            "Saving changes",
            lambda _: edit_backup(config, name, new_name, changed_note),
            lambda saved: f"Saved the note of {name}."
            if saved == name
            else f"Renamed {name} to {saved}.",
        )

    @work(exclusive=True, group="ask")
    async def on_backups_panel_delete_requested(
            self, message: BackupsPanel.DeleteRequested
    ) -> None:
        config, name = self.config, message.name
        if not await self.push_screen_wait(
                ConfirmScreen(
                    "Delete backup?",
                    f"The save files in {name} will be moved to the Recycle Bin.",
                    "Delete",
                )
        ):
            self.write_log("No changes were made.")
            return
        self.run_operation(
            "Deleting backup",
            lambda progress: delete_backup(config, name, progress=progress),
            lambda removed: f"Moved {name} to the Recycle Bin."
            if removed
            else f"Moved the save files in {name} to the Recycle Bin. "
                 "The folder holds other files and was kept.",
        )

    @work(exclusive=True, group="ask")
    async def on_backups_panel_delete_all_requested(self) -> None:
        config = self.config
        hidden = self.query_one(BackupsPanel).hidden_count
        unseen = f"\n{hidden} of them hidden by the filters." if hidden else ""
        if not await self.push_screen_wait(
                ConfirmScreen(
                    "Delete ALL backups?",
                    f"Every backup in {config.backup_dir} will be moved to the Recycle Bin, "
                    f"including safety copies. Other files there are left alone.{unseen}",
                    "Delete all",
                    phrase="YES",
                )
        ):
            self.write_log("No changes were made.")
            return
        self.run_operation(
            "Deleting backups",
            lambda progress: delete_all_backups(config, progress=progress),
            lambda count: f"Moved {count} backup(s) to the Recycle Bin.",
        )

    @work(exclusive=True, group="ask")
    async def on_backups_panel_filters_requested(self) -> None:
        chosen = await self.push_screen_wait(FiltersScreen(self.filters))
        if chosen is None or chosen == self.filters:
            return
        self.filters = chosen
        try:
            save_filters(self.settings_path, chosen)
        except OSError as error:
            self.report(
                f"Could not save {self.settings_path}: {error}. "
                "The filters apply until you close the app."
            )
        self.refresh_backups()
        self.action_view("backups")

    def on_backups_panel_refresh_requested(self) -> None:
        self.refresh_backups()
        self.write_log("Backup list refreshed.")
        self.check_recovery()

    def on_settings_panel_changed(self, message: SettingsPanel.Changed) -> None:
        if self.busy:
            self.report("Wait for the current operation to finish.", "warning")
            return
        self.config = message.config
        if message.persist:
            try:
                save_config(self.config_path, self.config)
            except OSError as error:
                self.report(f"Could not save {self.config_path}: {error}")
            else:
                self.write_log(f"Saved to {self.config_path}", "success")
        else:
            self.write_log("Settings changed for this session only.", "success")
        self._config_changed()

    def on_settings_panel_rejected(self, message: SettingsPanel.Rejected) -> None:
        self.report(message.reason)

    #>> operation(progress) does the work; success(its result) returns the log message
    def run_operation(
        self,
        title: str,
        operation: Callable[[Progress], object],
        success: Callable[[object], str],
    ) -> Worker | None:
        if self.busy:
            self.report("Wait for the current operation to finish.", "warning")
            return None
        self.busy = True
        self.workers.cancel_group(self, "compare")
        self.query_one(BackupsPanel).mark_current(set())
        self.query_one("#views").disabled = True
        self.query_one("#topbar").remove_class("failed")
        self.query_one("#progress", ProgressBar).update(total=100, progress=0)
        self.query_one("#status", Label).update(title)
        self.write_log(f"{title}...")
        return self._operate(operation, success)

    #>> Same callables as in run_operation
    @work(thread=True, group="operation")
    def _operate(self, operation, success) -> None:
        def progress(done: int, total: int, message: str) -> None:
            self.call_from_thread(self._progress, done, total, message)

        try:
            with compare.FILE_LOCK:
                message = success(operation(progress))
        except BackupError as error:
            self.call_from_thread(self._finished, str(error), False)
        except Exception as error:
            self.call_from_thread(self._finished, f"Unexpected error: {error!r}", False)
        else:
            self.call_from_thread(self._finished, message, True)

    def _progress(self, done: int, total: int, message: str) -> None:
        self.query_one("#progress", ProgressBar).update(total=total, progress=done)
        self.query_one("#status", Label).update(f"{done}/{total}  {message}")
        self.write_log(message)

    def _finished(self, message: str, succeeded: bool) -> None:
        self.busy = False
        self.query_one("#views").disabled = False
        if succeeded:
            self.query_one("#progress", ProgressBar).update(total=100, progress=100)
            self.query_one("#status", Label).update("Done")
            self.write_log(message, "success")
            self.notify(message, markup=False)
        else:
            self.query_one("#topbar").add_class("failed")
            self.query_one("#status", Label).update("Failed")
            self.report(message)
        self.refresh_backups()
        self.action_view(self.query_one("#views", ContentSwitcher).current)
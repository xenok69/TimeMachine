import asyncio
import datetime
from collections.abc import Callable
from pathlib import Path

from rich.text import Text
from textual import work
from textual.app import App, ComposeResult

from .. import __version__
from ..core.game import is_game_running
from ..core.settings import Filters
from ..core.config import default_config

class TimeMachineApp(App):
    def __init__(
            self,
            config_path: Path,
            game_check: Callable[[], bool] = is_game_running,
    ) -> None:
        super().__init__()
        self.config_path = config_path
        self.filters = Filters()
        self.game_check = game_check
        self.config: Config = default_config()
        self.busy = False
        self.recovering = False
        self.history: list[str] = []
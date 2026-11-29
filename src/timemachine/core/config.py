"""Loads and saves the settings in config.ini."""

import configparser
import locale
import os
from dataclasses import dataclass
from pathlib import Path

SECTION = "directories"
APPEARANCE = "appearance"
UPDATES = "updates"
DEFAULT_THEME = "onyx"

@dataclass(frozen=True)
class Config:
    game_dir: Path
    backup_dir: Path
    theme: str = DEFAULT_THEME
    check_updates: bool = True

def default_config() -> Config:
    local = os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local"
    return Config(
        game_dir=Path(local) / "GeometryDash",
        backup_dir=Path.home() / "Documents" / "Local GD Backups",
    )

def save_config(path: Path, config: Config) -> None:
    parser = configparser.ConfigParser(interpolation=None)
    parser[SECTION] = {
        "appdata": str(config.game_dir),
        "save_to": str(config.backup_dir),
    }
    parser[APPEARANCE] = {"theme": config.theme}
    parser[UPDATES] = {"check_at_startup": str(config.check_updates).lower()}
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as file:
        parser.write(file)

#>> Returns (config, warning message or None)
def load_config(path: Path) -> tuple[Config, str | None]:
    if not path.exists():
        config = default_config()
        save_config(path, config)
        return config, None
    try:
        return _parse(path.read_bytes()), None
    except (configparser.Error, ValueError, KeyError):
        broken = path.with_name(path.name + ".bak")
        path.replace(broken)
        config = default_config()
        save_config(path, config)
        return config, (
            f"{path.name} was invalid. It was renamed to {broken.name} "
            "and rewritten with defaults."
        )

def _parse(raw: bytes) -> Config:
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode(locale.getencoding())
    parser = configparser.ConfigParser(interpolation=None)
    parser.read_string(text)
    game = parser[SECTION]["appdata"].strip()
    backups = parser[SECTION]["save_to"].strip()
    if not game or not backups:
        raise ValueError("empty directory")
    theme = parser.get(APPEARANCE, "theme", fallback="").strip()
    check = parser.get(UPDATES, "check_at_startup", fallback="").strip().lower()
    return Config(
        Path(game), Path(backups), theme or DEFAULT_THEME, check_updates=check != "false"
    )
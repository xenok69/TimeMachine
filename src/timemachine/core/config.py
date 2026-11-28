import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Config:
    game_dir: Path
    backup_dir: Path

def default_config() -> Config:
    local = os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local"
    return Config(
        game_dir=Path(local) / "GeometryDash",
        backup_dir=Path.home() / "Documents" / "Local GD Backups"
    )
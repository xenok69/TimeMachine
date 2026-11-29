"""Loads and saves the backup list filters."""

import json
from dataclasses import dataclass, fields, asdict
from pathlib import Path

from .backups import Backup


def settings_path(config_path: Path) -> Path:
    path = config_path.with_name("settings.json")
    same = path.name.casefold() == config_path.name.casefold()
    if not same:
        try:
            same = path.samefile(config_path)
        except OSError:
            pass
    return config_path.with_name("view-settings.json") if same else path

def kind_of(backup: Backup) -> str:
    if backup.is_safety:
        return "safety"
    return "yours" if backup.complete else "incomplete"

@dataclass(frozen=True)
class Filters:
    yours: bool = True
    safety: bool = False
    incomplete: bool = True

    def allows(self, backup: Backup) -> bool:
        return getattr(self, kind_of(backup))

def load_filters(path: Path) -> Filters:
    try:
        show = json.loads(path.read_text(encoding="utf-8-sig"))["show"]
        values = {field.name: show[field.name] for field in fields(Filters)}
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return Filters()
    if not all(isinstance(value, bool) for value in values.values()):
        return Filters()
    return Filters(**values)

def save_filters(path: Path, filters: Filters) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"show": asdict(filters)}, indent=2), encoding="utf-8")

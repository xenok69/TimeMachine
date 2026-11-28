import datetime
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Backup:
    name: str
    path: Path
    modified: datetime.datetime
    size: int
    present: tuple[str, ...]
    empty: tuple[str, ...] = ()
    note: str = ""
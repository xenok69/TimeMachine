"""Shared fixtures and helpers for the tests."""

from pathlib import Path

import pytest

from timemachine.core import trash, updates
from timemachine.core.backups import SAVE_FILES
from timemachine.core.config import Config


USUAL_FILES = SAVE_FILES + ("musiclibrary.dat",)


def write_saves(folder: Path, tag: str, names=USUAL_FILES) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    for name in names:
        (folder / name).write_text(f"{tag}:{name}")
    return folder


def read_saves(folder: Path) -> dict[str, str]:
    return {n: (folder / n).read_text() for n in USUAL_FILES if (folder / n).exists()}

@pytest.fixture(autouse=True)
def no_network(monkeypatch) -> None:
    def offline(*args, **kwargs):
        raise OSError("offline")

    monkeypatch.setattr(updates, "urlopen", offline)

@pytest.fixture(autouse=True)
def recycle_bin(tmp_path: Path, monkeypatch) -> Path:
    bin_dir = tmp_path / "bin"

    def fake(path):
        bin_dir.mkdir(exist_ok=True)
        name = Path(path).name
        target, number = bin_dir / name, 1
        while target.exists():
            number += 1
            target = bin_dir / f"{name} ({number})"
        Path(path).rename(target)

    monkeypatch.setattr(trash, "send2trash", fake)
    monkeypatch.setattr(trash, "supports_recycle_bin", lambda path: True)
    return bin_dir

@pytest.fixture
def config(tmp_path: Path) -> Config:
    game = write_saves(tmp_path / "GeometryDash", "live")
    return Config(game_dir=game, backup_dir=tmp_path / "backups")
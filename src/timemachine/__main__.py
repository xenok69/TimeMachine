"""Command line entry point."""

import argparse
from pathlib import Path

from . import __version__
from .ui.app import TimeMachineApp

def default_config_path() -> Path:
    project = Path(__file__).resolve().parents[2]
    if (project / "pyproject.toml").is_file():
        return project / "config.ini"
    return Path.home() / ".timemachine" / "config.ini"

def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="timemachine",
        description="Offline Geometry Dash backups."
    )

    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--config", type=Path, default=default_config_path(), help="Path to config.ini")

    TimeMachineApp(parser.parse_args(argv).config).run()

if __name__ == '__main__':
    main()
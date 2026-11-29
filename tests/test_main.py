"""Tests for the entry points."""

import os
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest
import textual

from timemachine.__main__ import default_config_path, main


ROOT = Path(__file__).resolve().parents[1]
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8-sig"))["project"]["version"]


def test_main_versionFlag_printsVersion(capsys):
    #>> Act #>>> Assert
    with pytest.raises(SystemExit) as stop:
        main(["--version"])
    assert stop.value.code == 0
    assert VERSION in capsys.readouterr().out


def test_default_config_path_sourceCheckout_returnsProjectFolder():
    #>> Act
    config_path = default_config_path()

    #>>> Assert
    assert (config_path.parent / "pyproject.toml").is_file()


def run_main(tmp_path, packages: str):
    return subprocess.run(
        [sys.executable, "-S", str(ROOT / "main.py"), "--version"],
        cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": packages},
        capture_output=True,
        text=True,
    )


def test_main_py_plainPython_runs(tmp_path):
    #> Arrange
    packages = Path(textual.__file__).parents[1]
    folders = [packages, packages / "win32", packages / "win32" / "lib"]

    #>> Act
    result = run_main(tmp_path, os.pathsep.join(map(str, folders)))

    #>>> Assert
    assert result.returncode == 0, result.stderr
    assert VERSION in result.stdout


def test_main_py_missingDependency_explainsHowToStart(tmp_path):
    #>> Act
    result = run_main(tmp_path, "")

    #>>> Assert
    assert result.returncode == 1
    assert "uv run timemachine" in result.stderr
    assert "Traceback" not in result.stderr

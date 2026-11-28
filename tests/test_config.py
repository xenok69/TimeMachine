import codecs
import locale
import subprocess
import sys
from pathlib import Path

import pytest

from timemachine.core.config import Config, default_config, load_config, save_config


def test_missing_file_is_created_with_defaults(tmp_path):
    path = tmp_path / "config.ini"
    config, warning = load_config(path)
    assert config == default_config()
    assert warning is None
    assert path.exists()

def test_reads_v14_format(tmp_path):
    path = tmp_path / "config.ini"
    path.write_text("[directories]\nappdata = C:\\gd\nsave_to = D:\\saves\n\n")
    config, warning = load_config(path)
    assert config == Config(Path("C:\\gd"), Path("D:\\saves"))
    assert warning is None

def test_percent_and_non_ascii_paths_round_trip(tmp_path):
    path = tmp_path / "config.ini"
    wanted = Config(tmp_path / "100% gämë", tmp_path / "%(x)s ü")
    save_config(path, wanted)
    assert load_config(path) == (wanted, None)

def test_corrupt_file_is_kept_as_bak_and_rewritten(tmp_path):
    path = tmp_path / "config.ini"
    path.write_text("not an ini file")
    config, warning = load_config(path)
    assert config == default_config()
    assert "config.ini.bak" in warning
    assert (tmp_path / "config.ini.bak").read_text() == "not an ini file"
    assert load_config(path)[1] is None

def test_missing_or_empty_option_counts_as_corrupt(tmp_path):
    path = tmp_path / "config.ini"
    path.write_text("[directories]\nappdata = C:\\gd\nsave_to =\n")
    assert load_config(path)[1] is not None

@pytest.mark.skipif(
    codecs.lookup(locale.getencoding()).name == "utf-8",
    reason="the system code page is already UTF-8",
)
def test_v14_config_loads_in_utf8_mode(tmp_path):
    path = tmp_path / "config.ini"
    text = "[directories]\nappdata = C:\\José\nsave_to = D:\\saves\n"
    path.write_bytes(text.encode("cp1252"))
    code = (
        "import sys; from pathlib import Path; "
        "from timemachine.core.config import load_config; "
        "print(load_config(Path(sys.argv[1]))[1])"
    )
    result = subprocess.run(
        [sys.executable, "-X", "utf8=1", "-c", code, str(path)],
        capture_output=True,
        encoding="utf-8",
        check=True,
    )
    assert result.stdout.strip() == "None"
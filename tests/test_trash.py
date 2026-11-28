"""Tests for the Recycle Bin safeguards."""

import pytest
import pythoncom
from win32com.server.exception import COMException
from win32com.shell import shell, shellcon

from timemachine.core import trash

real_send2trash = trash.send2trash
real_supports_recycle_bin = trash.supports_recycle_bin

GUID = "{00000000-0000-0000-0000-000000000000}"


# Returns a dict to fill in: {(key ending, value name): value}
@pytest.fixture
def registry(monkeypatch):
    values = {}

    def value(root, key, name):
        return next(
            (v for (end, n), v in values.items() if n == name and key.endswith(end)), None
        )

    monkeypatch.setattr(trash, "_volume", lambda path: (3, GUID))
    monkeypatch.setattr(trash, "_registry_value", value)
    return values


def test_supports_recycle_bin_defaultFixedDrive_returnsTrue(registry, tmp_path):
    #>> Act
    supported = real_supports_recycle_bin(tmp_path)

    #>>> Assert
    assert supported is True


@pytest.mark.parametrize("drive_type", [0, 1, 2, 4, 5, 6])
def test_supports_recycle_bin_otherDriveType_returnsFalse(registry, monkeypatch, tmp_path, drive_type):
    #> Arrange
    monkeypatch.setattr(trash, "_volume", lambda path: (drive_type, GUID))

    #>> Act
    supported = real_supports_recycle_bin(tmp_path)

    #>>> Assert
    assert supported is False


def test_supports_recycle_bin_pathLeadingToShare_returnsFalse(registry, monkeypatch, tmp_path):
    #> Arrange
    monkeypatch.setattr(trash.os.path, "realpath", lambda path: r"\\server\share\x")

    #>> Act
    supported = real_supports_recycle_bin(tmp_path)

    #>>> Assert
    assert supported is False


@pytest.mark.parametrize("function", ["_volume", "_registry_value"])
def test_supports_recycle_bin_failedCheck_returnsFalse(registry, monkeypatch, tmp_path, function):
    #> Arrange
    def broken(*args):
        raise OSError("denied")

    monkeypatch.setattr(trash, function, broken)

    #>> Act
    supported = real_supports_recycle_bin(tmp_path)

    #>>> Assert
    assert supported is False


def test_supports_recycle_bin_turnedOffForDrive_returnsFalse(registry, tmp_path):
    #> Arrange
    registry[GUID, "NukeOnDelete"] = 1

    #>> Act
    supported = real_supports_recycle_bin(tmp_path)

    #>>> Assert
    assert supported is False


def test_supports_recycle_bin_turnedOffByPolicy_returnsFalse(registry, tmp_path):
    #> Arrange
    registry[r"Policies\Explorer", "NoRecycleFiles"] = 1

    #>> Act
    supported = real_supports_recycle_bin(tmp_path)

    #>>> Assert
    assert supported is False


@pytest.mark.parametrize("extra, fits", [(0, True), (1, False)])
def test_supports_recycle_bin_itemNearSizeLimit_checksItFits(registry, tmp_path, extra, fits):
    #> Arrange
    registry[GUID, "MaxCapacity"] = 1
    folder = tmp_path / "item"
    (folder / "sub").mkdir(parents=True)
    (folder / "a").write_bytes(bytes(1024 * 1024))
    (folder / "sub" / "b").write_bytes(bytes(extra))

    #>> Act
    supported = real_supports_recycle_bin(folder)

    #>>> Assert
    assert supported is fits


def test_volume_realPath_returnsDriveTypeAndGuid(tmp_path):
    #>> Act
    drive_type, guid = trash._volume(str(tmp_path))

    #>>> Assert
    assert drive_type == 3
    assert guid.startswith("{") and guid.endswith("}")


def test_registry_value_missingValue_returnsNone():
    #> Arrange
    import winreg

    missing = r"Software\TimeMachine-test-no-such-key"

    #>> Act
    value = trash._registry_value(winreg.HKEY_CURRENT_USER, missing, "x")

    #>>> Assert
    assert value is None


def test_send2trash_windows_usesOurSink():
    #>> Act
    module = real_send2trash.__module__

    #>>> Assert
    assert module == "send2trash.win.modern"

    #>> Act
    create_sink = trash.modern.create_sink

    #>>> Assert
    assert create_sink is trash.recycle_only_sink


@pytest.mark.parametrize("flags, allowed", [(0x282, True), (0x202, False), (0x2, False)])
def test_PreDeleteItem_deleteFlags_allowsOnlyRecycling(flags, allowed):
    #> Arrange
    sink = trash.RecycleOnlySink()
    if allowed:
        #>> Act
        result = sink.PreDeleteItem(flags, None)

        #>>> Assert
        assert result == 0
    else:
        #>> Act #>>> Assert
        with pytest.raises(COMException):
            sink.PreDeleteItem(flags, None)


@pytest.mark.parametrize("is_folder", [False, True])
def test_PerformOperations_permanentDelete_keepsFile(tmp_path, is_folder):
    #> Arrange
    target = tmp_path / "doomed"
    if is_folder:
        target.mkdir()
    kept = target / "inside" if is_folder else target
    kept.write_text("keep me")

    pythoncom.CoInitialize()
    try:
        operation = pythoncom.CoCreateInstance(
            shell.CLSID_FileOperation, None, pythoncom.CLSCTX_ALL, shell.IID_IFileOperation
        )
        operation.SetOperationFlags(
            shellcon.FOF_NOCONFIRMATION
            | shellcon.FOF_NOERRORUI
            | shellcon.FOF_SILENT
            | shellcon.FOFX_EARLYFAILURE
        )
        item = shell.SHCreateItemFromParsingName(str(target), None, shell.IID_IShellItem)
        operation.DeleteItem(item, trash.recycle_only_sink())

        #>> Act #>>> Assert
        with pytest.raises(pythoncom.com_error):
            operation.PerformOperations()
    finally:
        pythoncom.CoUninitialize()
    assert kept.read_text() == "keep me"

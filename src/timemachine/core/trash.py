"""Moves files to the Recycle Bin without ever deleting them for good."""

import os
import sys
from pathlib import Path

from .errors import BackupError

if sys.platform == "win32":
    import ctypes
    import winreg

    import pythoncom
    import winerror
    from win32com.server.exception import COMException
    from win32com.shell import shell, shellcon

    from send2trash.win import modern
    from send2trash.win.IFileOperationProgressSink import FileOperationProgressSink

    class RecycleOnlySink(FileOperationProgressSink):
        def PreDeleteItem(self, flags, item):
            if not flags & shellcon.TSF_DELETE_RECYCLE_IF_POSSIBLE:
                raise COMException(scode=winerror.E_FAIL)
            return 0

    def recycle_only_sink():
        return pythoncom.WrapObject(RecycleOnlySink(), shell.IID_IFileOperationProgressSink)

    modern.create_sink = recycle_only_sink
    send2trash = modern.send2trash
else:
    from send2trash import send2trash

_DRIVE_FIXED = 3
_POLICIES = r"Software\Microsoft\Windows\CurrentVersion\Policies\Explorer"
_BIN_SETTINGS = r"Software\Microsoft\Windows\CurrentVersion\Explorer\BitBucket\Volume"


def to_trash(path: Path) -> None:
    if not supports_recycle_bin(path):
        raise BackupError(
            f"{path} cannot go to the Recycle Bin (network or removable drive,"
            "or the Recycle Bin is turned off or too small), so it was not deleted."
        )
    try:
        send2trash(str(path))
    except OSError as error:
        raise BackupError(
            f"Could not move {path} to the Recycle Bin: {error.strerror or error}. "
            "It was not permanently deleted."
        ) from error
    if os.path.lexists(path):
        raise BackupError(f"{path} was not moved to the Recycle Bin")

def supports_recycle_bin(path: Path) -> bool:
    if sys.platform != "win32":
        return True
    if str(path).startswith("\\\\"):
        return False
    try:
        real = os.path.realpath(path)
        if real.startswith("\\\\"):
            return False
        drive_type, volume = _volume(real)
        if drive_type != _DRIVE_FIXED:
            return False
        for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            if _registry_value(root, _POLICIES, "NoRecycleFiles"):
                return False
        settings = rf"{_BIN_SETTINGS}\{volume}"
        if _registry_value(winreg.HKEY_CURRENT_USER, settings, "NukeOnDelete"):
            return False
        capacity = _registry_value(winreg.HKEY_CURRENT_USER, settings, "MaxCapacity")
        return capacity is None or _size(real) <= capacity * 1024 * 1024
    except OSError:
        return False

#>> Returns (Windows drive type, volume GUID)
def _volume(path: str) -> tuple[int, str]:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    mount = ctypes.create_unicode_buffer(len(path) + 2)
    if not kernel32.GetVolumePathNameW(path, mount, len(mount)):
        raise ctypes.WinError(ctypes.get_last_error())
    name = ctypes.create_unicode_buffer(50)
    drive_type = kernel32.GetDriveTypeW(mount.value)
    if not kernel32.GetVolumeNameForVolumeMountPointW(mount.value, name, len(name)):
        raise ctypes.WinError(ctypes.get_last_error())
    return drive_type, name.value[name.value.index("{") : name.value.index("}") + 1]

#>> Returns the stored value (int or str), or None if it is missing
def _registry_value(root: int, key: str, name: str):
    try:
        with winreg.OpenKey(root, key) as handle:
            return winreg.QueryValueEx(handle, name)[0]
    except FileNotFoundError:
        return None

def _size(path: str) -> int:
    if not os.path.isdir(path):
        return os.path.getsize(path)

    def fail(error: OSError) -> None:
        raise error

    return sum(
        os.path.getsize(os.path.join(folder, name))
        for folder, _, names in os.walk(path, onerror=fail)
        for name in names
    )
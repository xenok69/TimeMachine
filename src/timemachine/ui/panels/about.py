"""About view."""

from textual.app import ComposeResult
from textual.containers import VerticalScroll
from textual.widgets import Markdown

from ...core.backups import ALL_FILES

_MEANING = {
    "CCGameManager.dat": "game stats, settings and icons",
    "CCGameManager2.dat": "game stats, settings and icons",
    "CCLocalLevels.dat": "levels you created or copied",
    "CCLocalLevels2.dat": "levels you created or copied",
    "musiclibrary.dat": "the music library (backed up if present)",
    "CCPlatformerSave.dat": "platformer save data (backed up if present)"
}

ABOUT = f"""\
## Time Machine

Manage your Geometry Dash backups offline!

Geometry Dash keeps your stats in a few files in its AppData folder,
not tied to your account. Cloud saves are meant to protect them,
but have been unreliable for many players since >2.2.

Time Machine keeps local copies of your data
which you can load at any given time.

## File Information

| File | Holds |
| ---- | ----- |
{chr(10).join(f"| {name} | {_MEANING[name]} |" for name in ALL_FILES)}

## Credits

The original Time Machine was build and managed by Lazlo Orpington (**358lazlo**)
who wrote all versions up to <1.4 by hand.

Version >2.0.0 is a complete revamp of <1.4 build and managed by **xenok1**.

A fan project, not affiliated with RobTop Games.
https://timemachine4gd.straw.page

## Changelog

### What's new in 2.1.0
- Auto updating

### What's new in 2.0.0
- UI Revamp
- Browse, load and delete individual backups
- CCPlatformerSave.dat is backed up too
- A safety copy is made before every load, with rollback if it fails
- Deleted backups go to the Recycle Bin; other files are left alone
- Folder changes can be saved to config.ini
"""

class AboutPanel(VerticalScroll):
    def compose(self) -> ComposeResult:
        yield Markdown(ABOUT)
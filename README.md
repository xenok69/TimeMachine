<p align="center">
    <img src="assets/TimeMachine.png" alt="Time Machine Logo" width="250"/>
</p>

<p align="center">
    <a href="https://github.com/xenok69/TimeMachine/commits">
        <img src="https://img.shields.io/github/last-commit/xenok69/TimeMachine?style=for-the-badge&labelColor=8FD99A&color=8FD99A&logo=git&logoColor=1E1E1E&label=commit&v=2" alt="Last commit"/>
    </a>
    <a href="https://github.com/xenok69/TimeMachine/commits">
        <img src="https://img.shields.io/github/commit-activity/t/xenok69/TimeMachine?style=for-the-badge&labelColor=8FD99A&color=8FD99A&logo=github&logoColor=1E1E1E&label=commits&v=2" alt="Total commits"/>
    </a>
    <a href="https://github.com/xenok69/TimeMachine/releases">
        <img src="https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fapi.github.com%2Frepos%2Fxenok69%2FTimeMachine%2Freleases%3Fper_page%3D100&query=%24.length&label=releases&style=for-the-badge&labelColor=8FD99A&color=8FD99A&logo=wakatime&logoColor=1E1E1E" alt="Release count"/>
    </a>
</p>

# Time Machine

Manage your Geometry Dash backups offline!

Geometry Dash keeps your stats in a few files in its AppData folder,
not tied to your account. Cloud saves are meant to protect them,
but have been unreliable for many players since >2.2.

Time Machine keeps local copies of your data
which you can load at any given time.

## Updates

At startup, Time Machine asks GitHub whether a newer release exists and offers
to open the download page. Nothing is downloaded or installed for you.
It also warns you if your version is ahead of the latest release.
This is its only network request, and you can turn it off in Settings (F3).

## Credits

The original Time Machine was build and managed by Lazlo Orpington (**358lazlo**)
who wrote all versions up to <1.4 by hand.

Version >2.0.0 is a complete revamp of <1.4 build and managed by **xenok1**.

A fan project, not affiliated with RobTop Games.

**Original [home page](https://timemachine4gd.straw.page) of the old project.**

## Installing

>[!Important]
> This project was mainly built on win11 and not tested on Linux or any other devices.
> Bugs may occur or something may not work.

### .exe Installment

1. Download the latest .exe version from [releases](https://github.com/xenok69/TimeMachine/releases/).
2. Open it and enjoy <3

---

### From source

#### Using 'uv'

1. To build the main project from source, download the entire repo
2. Make sure [uv](https://docs.astral.sh/uv/getting-started/installation/) is installed.
3. Open the repo in a terminal and run `uv run timemachine`.

#### Normal Python

1. To build the main project from source, download the entire repo
2. Open the repo in a terminal and run `python main.py`.

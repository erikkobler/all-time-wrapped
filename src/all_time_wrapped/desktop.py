"""Desktop shortcut "super-wrapped" (with icon) that starts the web app with a double-click.

* Windows: ``super-wrapped.lnk`` on the desktop (also when the desktop is in OneDrive)
* macOS:   ``super-wrapped.app`` on the desktop – a tiny app that opens a Terminal window
           running the web app (close that window to stop it)
* Linux:   ``super-wrapped.desktop`` on the desktop

The shortcut calls this installation's own Python with ``-m all_time_wrapped.cli web``,
so it keeps working regardless of PATH settings. Shortcuts from older versions
("all-time-wrapped") are removed.
"""

from __future__ import annotations

import plistlib
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

from . import __version__, config

NAME = config.APP_NAME
OLD_NAMES = ["all-time-wrapped"]
ASSETS = Path(__file__).parent / "assets"


def launch_command() -> list[str]:
    return [sys.executable, "-m", "all_time_wrapped.cli", "web"]


def _windows_desktop() -> Path:
    out = subprocess.run(
        ["powershell", "-NoProfile", "-Command", "[Environment]::GetFolderPath('Desktop')"],
        capture_output=True, text=True, check=True,
    )
    return Path(out.stdout.strip())


def _ps_quote(text: str) -> str:
    return "'" + text.replace("'", "''") + "'"


def _remove_old(desktop: Path, suffixes: list[str]) -> None:
    for old in OLD_NAMES:
        for suffix in suffixes:
            p = desktop / f"{old}{suffix}"
            if p.is_dir():
                shutil.rmtree(p, ignore_errors=True)
            elif p.exists():
                p.unlink()


def _windows(desktop: Path, cmd: list[str]) -> Path:
    _remove_old(desktop, [".lnk"])
    path = desktop / f"{NAME}.lnk"
    script = (
        "$s = (New-Object -ComObject WScript.Shell).CreateShortcut(" + _ps_quote(str(path)) + "); "
        "$s.TargetPath = " + _ps_quote(cmd[0]) + "; "
        "$s.Arguments = " + _ps_quote(" ".join(cmd[1:])) + "; "
        "$s.WorkingDirectory = " + _ps_quote(str(Path.home())) + "; "
        "$s.IconLocation = " + _ps_quote(str(ASSETS / "icon.ico") + ",0") + "; "
        "$s.Description = " + _ps_quote(f"Start {NAME} {config.APP_SUBTITLE}") + "; "
        "$s.Save()"
    )
    subprocess.run(["powershell", "-NoProfile", "-Command", script], check=True)
    return path


def _macos(desktop: Path, cmd: list[str]) -> Path:
    _remove_old(desktop, [".command", ".app"])
    app = desktop / f"{NAME}.app"
    if app.exists():
        shutil.rmtree(app)
    macos_dir = app / "Contents" / "MacOS"
    res = app / "Contents" / "Resources"
    macos_dir.mkdir(parents=True)
    res.mkdir(parents=True)
    line = " ".join(shlex.quote(c) for c in cmd)
    start = res / "start.command"
    start.write_text(f"#!/bin/bash\n# Starts {NAME}. Close this window to stop it.\nclear\n{line}\n", encoding="utf-8")
    launcher = macos_dir / NAME
    # 'open -a Terminal' needs no extra permission and shows the running app in a window
    launcher.write_text('#!/bin/bash\nopen -a Terminal "$(dirname "$0")/../Resources/start.command"\n', encoding="utf-8")
    for f in (start, launcher):
        f.chmod(0o755)
    shutil.copy(ASSETS / "icon.icns", res / "icon.icns")
    with (app / "Contents" / "Info.plist").open("wb") as fh:
        plistlib.dump(
            {
                "CFBundleName": NAME,
                "CFBundleDisplayName": NAME,
                "CFBundleExecutable": NAME,
                "CFBundleIconFile": "icon",
                "CFBundleIdentifier": "at.erk.super-wrapped",
                "CFBundlePackageType": "APPL",
                "CFBundleShortVersionString": __version__,
                "LSMinimumSystemVersion": "10.13",
            },
            fh,
        )
    app.touch()  # lets Finder pick up the icon
    return app


def _linux(desktop: Path, cmd: list[str]) -> Path:
    _remove_old(desktop, [".desktop"])
    path = desktop / f"{NAME}.desktop"
    line = " ".join(shlex.quote(c) for c in cmd)
    path.write_text(
        "[Desktop Entry]\nType=Application\n"
        f"Name={NAME}\nComment={config.APP_SUBTITLE}\nExec={line}\nIcon={ASSETS / 'icon.png'}\nTerminal=true\n",
        encoding="utf-8",
    )
    path.chmod(path.stat().st_mode | 0o111)
    return path


def create_shortcut(desktop: Path | None = None, platform: str | None = None) -> Path:
    platform = platform or sys.platform
    cmd = launch_command()
    if platform == "win32":
        return _windows(desktop or _windows_desktop(), cmd)
    desktop = desktop or Path.home() / "Desktop"
    desktop.mkdir(parents=True, exist_ok=True)
    if platform == "darwin":
        return _macos(desktop, cmd)
    return _linux(desktop, cmd)

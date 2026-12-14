"""Desktop shortcut that starts the web app with a double-click.

* Windows: ``all-time-wrapped.lnk`` on the desktop (also works when the desktop is in OneDrive)
* macOS:   ``all-time-wrapped.command`` on the desktop (opens a Terminal window that runs the app)
* Linux:   ``all-time-wrapped.desktop`` on the desktop

The shortcut calls this installation's own Python with ``-m all_time_wrapped.cli web``,
so it keeps working regardless of PATH settings. Closing the window stops the app.
"""

from __future__ import annotations

import shlex
import subprocess
import sys
from pathlib import Path

NAME = "all-time-wrapped"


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


def create_shortcut(desktop: Path | None = None) -> Path:
    cmd = launch_command()
    if sys.platform == "win32":
        desktop = desktop or _windows_desktop()
        path = desktop / f"{NAME}.lnk"
        script = (
            "$s = (New-Object -ComObject WScript.Shell).CreateShortcut(" + _ps_quote(str(path)) + "); "
            "$s.TargetPath = " + _ps_quote(cmd[0]) + "; "
            "$s.Arguments = " + _ps_quote(" ".join(cmd[1:])) + "; "
            "$s.WorkingDirectory = " + _ps_quote(str(Path.home())) + "; "
            "$s.Description = 'Start all-time-wrapped'; "
            "$s.Save()"
        )
        subprocess.run(["powershell", "-NoProfile", "-Command", script], check=True)
        return path

    desktop = desktop or Path.home() / "Desktop"
    desktop.mkdir(parents=True, exist_ok=True)
    line = " ".join(shlex.quote(c) for c in cmd)
    if sys.platform == "darwin":
        path = desktop / f"{NAME}.command"
        path.write_text(f"#!/bin/bash\n# Starts all-time-wrapped. Close this window to stop it.\n{line}\n", encoding="utf-8")
    else:
        path = desktop / f"{NAME}.desktop"
        path.write_text(
            "[Desktop Entry]\nType=Application\nName=all-time-wrapped\n"
            f"Exec={line}\nTerminal=true\nComment=Start all-time-wrapped\n",
            encoding="utf-8",
        )
    path.chmod(path.stat().st_mode | 0o111)
    return path

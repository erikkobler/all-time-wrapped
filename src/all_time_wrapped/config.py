"""Paths and constants. Everything can be overridden with environment variables."""

from __future__ import annotations

import datetime as _dt
import os
from pathlib import Path

DATA_DIR = Path(os.environ.get("ATW_DATA_DIR", Path.home() / ".all-time-wrapped"))
DB_PATH = DATA_DIR / "data.sqlite3"
DEBUG_DIR = DATA_DIR / "debug"
REPORT_DIR = DATA_DIR / "reports"

# Claude model used for the fuzzy step (finding the Wrapped playlists).
CLAUDE_MODEL = os.environ.get("ATW_CLAUDE_MODEL", "claude-haiku-5-5")

# Browser: leave empty for Playwright's bundled Chromium, or e.g. "chrome" / "msedge".
BROWSER_CHANNEL = os.environ.get("ATW_BROWSER_CHANNEL") or None

FIRST_WRAPPED_YEAR = 2016
PLAYLIST_NAME = os.environ.get("ATW_PLAYLIST_NAME", "all-time-wrapped")
TOP_N = 100

WEB_HOST = "127.0.0.1"
WEB_PORT = int(os.environ.get("ATW_PORT", "8765"))


def wrapped_years(today: _dt.date | None = None) -> list[int]:
    """All years that can have a Wrapped playlist. The current year counts from December on."""
    today = today or _dt.date.today()
    last = today.year if today.month == 12 else today.year - 1
    return list(range(FIRST_WRAPPED_YEAR, last + 1))


def ensure_dirs() -> None:
    for d in (DATA_DIR, DEBUG_DIR, REPORT_DIR):
        d.mkdir(parents=True, exist_ok=True)

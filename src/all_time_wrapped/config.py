"""Paths and constants. Everything can be overridden with environment variables."""

from __future__ import annotations

import datetime as _dt
import os
from pathlib import Path

APP_NAME = "super-wrapped"
APP_SUBTITLE = "by erk"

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

# --- Optional data sharing (off until all three values are set) -----------------------------
# Supabase project URL and its *publishable* key (sb_publishable_...). The publishable key is
# meant to be public: it can only call the functions defined in supabase/setup.sql.
SHARE_URL = os.environ.get("ATW_SHARE_URL", "https://omtzrjbeozxjyzabsrrf.supabase.co")
SHARE_KEY = os.environ.get("ATW_SHARE_KEY", "sb_publishable_A1KdxXJQbjseGhQ8vlVSuA_bedCJ45G")
SHARE_OWNER = os.environ.get("ATW_SHARE_OWNER", "Erik Kobler")
SHARE_CONTACT = os.environ.get("ATW_SHARE_CONTACT", "erik.kobler@stud.plus.ac.at")
SHARE_RETENTION = "until you withdraw your consent, at the latest 5 years after it was given"


def sharing_configured() -> bool:
    return bool(SHARE_URL and SHARE_KEY and SHARE_CONTACT)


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

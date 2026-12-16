"""Long-term local storage (SQLite). One file, one or more local profiles.

Only listening data and settings are stored. Spotify passwords never pass through
this program, and the Anthropic API key is never written to disk.
"""

from __future__ import annotations

import datetime as _dt
import json
import sqlite3
import threading
from pathlib import Path

from . import config
from .models import Entry, WrappedPlaylist

_SCHEMA = """
CREATE TABLE IF NOT EXISTS profiles (
    name TEXT PRIMARY KEY,
    display_name TEXT,
    likert TEXT,
    params TEXT,
    updated_at TEXT
);
CREATE TABLE IF NOT EXISTS playlists (
    profile TEXT NOT NULL,
    year INTEGER NOT NULL,
    playlist_id TEXT NOT NULL,
    title TEXT,
    expected_count INTEGER,
    scraped_count INTEGER,
    scraped_at TEXT,
    PRIMARY KEY (profile, year)
);
CREATE TABLE IF NOT EXISTS entries (
    profile TEXT NOT NULL,
    year INTEGER NOT NULL,
    rank INTEGER NOT NULL,
    title TEXT,
    artists TEXT,
    album TEXT,
    track_id TEXT,
    PRIMARY KEY (profile, year, rank)
);
CREATE TABLE IF NOT EXISTS sharing (
    profile TEXT PRIMARY KEY,
    participant_id TEXT NOT NULL,
    token TEXT NOT NULL,
    consent_version TEXT,
    consented_at TEXT,
    withdrawn_at TEXT
);
CREATE TABLE IF NOT EXISTS share_uploads (
    profile TEXT NOT NULL,
    year INTEGER NOT NULL,
    state TEXT NOT NULL,
    updated_at TEXT,
    PRIMARY KEY (profile, year)
);
CREATE TABLE IF NOT EXISTS created_playlists (
    profile TEXT NOT NULL,
    playlist_id TEXT NOT NULL,
    created_at TEXT,
    n_tracks INTEGER,
    name TEXT,
    PRIMARY KEY (profile, playlist_id)
);
"""


def _now() -> str:
    return _dt.datetime.now().isoformat(timespec="seconds")


class Storage:
    def __init__(self, path: Path | str | None = None):
        path = Path(path) if path else config.DB_PATH
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self._lock = threading.Lock()
        self._con = sqlite3.connect(str(path), check_same_thread=False)
        self._con.row_factory = sqlite3.Row
        with self._lock:
            self._con.executescript(_SCHEMA)
            cols = {r["name"] for r in self._con.execute("PRAGMA table_info(created_playlists)")}
            if "name" not in cols:  # databases from version 0.2
                self._con.execute("ALTER TABLE created_playlists ADD COLUMN name TEXT")
            self._con.commit()

    # ------------------------------------------------------------------ profiles
    def ensure_profile(self, name: str) -> None:
        with self._lock:
            self._con.execute(
                "INSERT OR IGNORE INTO profiles(name, updated_at) VALUES (?, ?)", (name, _now())
            )
            self._con.commit()

    def list_profiles(self) -> list[str]:
        with self._lock:
            rows = self._con.execute("SELECT name FROM profiles ORDER BY name").fetchall()
        return [r["name"] for r in rows]

    def set_display_name(self, profile: str, display_name: str | None) -> None:
        if not display_name:
            return
        self.ensure_profile(profile)
        with self._lock:
            self._con.execute(
                "UPDATE profiles SET display_name=?, updated_at=? WHERE name=?",
                (display_name, _now(), profile),
            )
            self._con.commit()

    def save_settings(self, profile: str, likert: dict, params: dict) -> None:
        self.ensure_profile(profile)
        with self._lock:
            self._con.execute(
                "UPDATE profiles SET likert=?, params=?, updated_at=? WHERE name=?",
                (json.dumps(likert), json.dumps(params), _now(), profile),
            )
            self._con.commit()

    def load_settings(self, profile: str) -> tuple[dict | None, dict | None]:
        with self._lock:
            row = self._con.execute(
                "SELECT likert, params FROM profiles WHERE name=?", (profile,)
            ).fetchone()
        if not row:
            return None, None
        return (
            json.loads(row["likert"]) if row["likert"] else None,
            json.loads(row["params"]) if row["params"] else None,
        )

    # ------------------------------------------------------------- listening data
    def save_playlist(self, profile: str, playlist: WrappedPlaylist) -> None:
        """Replaces whatever was stored for that year."""
        self.ensure_profile(profile)
        with self._lock:
            cur = self._con.cursor()
            cur.execute("DELETE FROM entries WHERE profile=? AND year=?", (profile, playlist.year))
            cur.execute(
                "INSERT OR REPLACE INTO playlists VALUES (?,?,?,?,?,?,?)",
                (
                    profile,
                    playlist.year,
                    playlist.playlist_id,
                    playlist.title,
                    playlist.expected_count,
                    len(playlist.entries),
                    _now(),
                ),
            )
            cur.executemany(
                "INSERT INTO entries VALUES (?,?,?,?,?,?,?)",
                [
                    (
                        profile,
                        e.year,
                        e.rank,
                        e.title,
                        json.dumps(e.artists, ensure_ascii=False),
                        e.album,
                        e.track_id,
                    )
                    for e in playlist.entries
                ],
            )
            self._con.commit()

    def load_playlists(self, profile: str) -> list[dict]:
        with self._lock:
            rows = self._con.execute(
                "SELECT * FROM playlists WHERE profile=? ORDER BY year", (profile,)
            ).fetchall()
        return [dict(r) for r in rows]

    def load_entries(self, profile: str) -> list[Entry]:
        with self._lock:
            rows = self._con.execute(
                "SELECT * FROM entries WHERE profile=? ORDER BY year, rank", (profile,)
            ).fetchall()
        return [
            Entry(
                year=r["year"],
                rank=r["rank"],
                title=r["title"] or "",
                artists=json.loads(r["artists"] or "[]"),
                album=r["album"] or "",
                track_id=r["track_id"] or "",
            )
            for r in rows
        ]

    def delete_year(self, profile: str, year: int) -> None:
        with self._lock:
            self._con.execute("DELETE FROM entries WHERE profile=? AND year=?", (profile, year))
            self._con.execute("DELETE FROM playlists WHERE profile=? AND year=?", (profile, year))
            self._con.commit()

    # ---------------------------------------------------------- created playlists
    def record_created_playlist(self, profile: str, playlist_id: str, n_tracks: int, name: str | None = None) -> None:
        with self._lock:
            self._con.execute(
                "INSERT OR REPLACE INTO created_playlists (profile, playlist_id, created_at, n_tracks, name) VALUES (?,?,?,?,?)",
                (profile, playlist_id, _now(), n_tracks, name),
            )
            self._con.commit()

    def created_playlists(self, profile: str) -> list[dict]:
        with self._lock:
            rows = self._con.execute(
                "SELECT * FROM created_playlists WHERE profile=? ORDER BY created_at DESC",
                (profile,),
            ).fetchall()
        return [dict(r) for r in rows]

    def forget_created_playlist(self, profile: str, playlist_id: str) -> None:
        with self._lock:
            self._con.execute(
                "DELETE FROM created_playlists WHERE profile=? AND playlist_id=?",
                (profile, playlist_id),
            )
            self._con.commit()

    def load_playlist(self, profile: str, year: int) -> WrappedPlaylist | None:
        meta = next((p for p in self.load_playlists(profile) if p["year"] == year), None)
        if meta is None:
            return None
        entries = [e for e in self.load_entries(profile) if e.year == year]
        return WrappedPlaylist(year, meta["playlist_id"], meta["title"] or "", meta["expected_count"], entries)

    # ------------------------------------------------------------------ sharing
    def get_sharing(self, profile: str) -> dict | None:
        with self._lock:
            row = self._con.execute("SELECT * FROM sharing WHERE profile=?", (profile,)).fetchone()
        return dict(row) if row else None

    def set_sharing(self, profile: str, participant_id: str, token: str, consent_version: str) -> None:
        with self._lock:
            self._con.execute(
                "INSERT OR REPLACE INTO sharing VALUES (?,?,?,?,?,NULL)",
                (profile, participant_id, token, consent_version, _now()),
            )
            self._con.commit()

    def mark_withdrawn(self, profile: str) -> None:
        with self._lock:
            self._con.execute("UPDATE sharing SET withdrawn_at=? WHERE profile=?", (_now(), profile))
            self._con.execute("DELETE FROM share_uploads WHERE profile=?", (profile,))
            self._con.commit()

    def set_upload_state(self, profile: str, year: int, state: str) -> None:
        with self._lock:
            self._con.execute("INSERT OR REPLACE INTO share_uploads VALUES (?,?,?,?)", (profile, year, state, _now()))
            self._con.commit()

    def upload_states(self, profile: str) -> dict[int, str]:
        with self._lock:
            rows = self._con.execute("SELECT year, state FROM share_uploads WHERE profile=? ORDER BY year", (profile,)).fetchall()
        return {r["year"]: r["state"] for r in rows}

    def close(self) -> None:
        with self._lock:
            self._con.close()

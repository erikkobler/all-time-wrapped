"""Plain data objects shared by scraping, storage and analysis."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_ID_RE = re.compile(r"(?:playlist[/:])([A-Za-z0-9]{22})")
_BARE_ID_RE = re.compile(r"^[A-Za-z0-9]{22}$")


@dataclass
class Entry:
    """One row of one Wrapped playlist."""

    year: int
    rank: int
    title: str
    artists: list[str]
    album: str = ""
    track_id: str = ""

    @property
    def available(self) -> bool:
        """Spotify shows removed tracks as empty rows; they keep their rank but are not scored."""
        return bool(self.title)


@dataclass
class WrappedPlaylist:
    year: int
    playlist_id: str
    title: str = ""
    expected_count: int | None = None
    entries: list[Entry] = field(default_factory=list)

    @property
    def url(self) -> str:
        return f"https://open.spotify.com/playlist/{self.playlist_id}"


def parse_playlist_id(text: str) -> str | None:
    """Accepts a share link, a spotify:playlist: URI or a bare 22-character id."""
    text = (text or "").strip()
    m = _ID_RE.search(text)
    if m:
        return m.group(1)
    if _BARE_ID_RE.match(text):
        return text
    return None


def year_from_text(text: str) -> int | None:
    m = re.search(r"\b(20[1-9]\d)\b", text or "")
    return int(m.group(1)) if m else None

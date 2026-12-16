"""The process, step by step. Used by both the command-line script and the web app."""

from __future__ import annotations

import asyncio
import datetime as _dt
import logging
from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING, Callable

from . import config
from .models import WrappedPlaylist, year_from_text
from . import __version__
from .params import Likert, ScoreParams
from .scoring import AGGREGATIONS, ARTIST_YEAR_FORMULAS, SONG_YEAR_FORMULAS, Analysis, analyze
from .spotify.discover import pick_wrapped, search_candidates
from .spotify.playlist import PlaylistResult, create_playlist_with_tracks, delete_playlist, find_playlists_by_name
from .spotify.scrape import read_header, scrape_playlist
from .spotify.session import SpotifySession
from .storage import Storage

if TYPE_CHECKING:
    from .sharing import Sharer

log = logging.getLogger(__name__)

Progress = Callable[[int, int, str], None]


def _noop(done: int, total: int, msg: str) -> None:  # noqa: ARG001
    pass


@dataclass
class Discovery:
    year: int
    playlist_id: str | None
    title: str = ""
    expected: int | None = None
    reason: str = ""
    by: str = ""
    verified: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


async def discover_wrappeds(
    session: SpotifySession,
    years: list[int] | None = None,
    progress: Progress = _noop,
) -> list[Discovery]:
    """Search → pick one playlist per year by rules → open each pick to confirm it."""
    years = years or config.wrapped_years()
    pool = await search_candidates(session, years, progress)
    picks = pick_wrapped(pool)

    found: list[Discovery] = []
    for i, y in enumerate(years, start=1):
        pick = picks.get(y)
        if not pick:
            found.append(Discovery(year=y, playlist_id=None, reason="not found"))
            continue
        progress(i, len(years), f"Checking the playlist for {y}")
        try:
            header = await read_header(session, pick["id"])
        except Exception as exc:  # noqa: BLE001
            header = {"title": "", "expected": None, "header": str(exc)}
        found.append(
            Discovery(
                year=y,
                playlist_id=pick["id"],
                title=header.get("title", ""),
                expected=header.get("expected"),
                reason=pick.get("reason", ""),
                by=pick.get("by", ""),
                verified=year_from_text(header.get("title", "")) == y,
            )
        )
    return found


async def scrape_and_store(
    session: SpotifySession,
    storage: Storage,
    profile: str,
    selections: list[tuple[int | None, str]],
    progress: Progress = _noop,
    sharer: "Sharer | None" = None,
) -> list[WrappedPlaylist]:
    """Reads each selected playlist and saves it permanently (replacing that year).

    With ``sharer`` (the user agreed to share), every playlist is uploaded right after it
    has been read, so what has been read is shared even if the app is closed half-way.
    """
    done: list[WrappedPlaylist] = []
    messages: list[str] = []
    for i, (year, pid) in enumerate(selections, start=1):
        progress(i - 1, len(selections), f"Reading {year or pid}")
        pl = await scrape_playlist(session, pid, year, log_fn=messages.append)
        storage.save_playlist(profile, pl)
        msg = messages[-1] if messages else f"{pl.year} done"
        if sharer is not None:
            progress(i - 1, len(selections), f"{msg} · sharing…")
            ok = await asyncio.to_thread(sharer.upload, pl)
            msg += " · shared" if ok else " · sharing failed, will retry"
        done.append(pl)
        progress(i, len(selections), msg)
    return done


def compute(storage: Storage, profile: str, params: ScoreParams) -> Analysis:
    return analyze(storage.load_entries(profile), params)


def track_links(analysis: Analysis, n: int = config.TOP_N) -> list[str]:
    return [f"https://open.spotify.com/track/{t}" for t in analysis.top_tracks(n)["track_id"]]


def clean_playlist_name(name: str | None) -> str:
    name = " ".join((name or "").split())
    if not name:
        return config.PLAYLIST_NAME
    if len(name) > 100:
        raise ValueError("The playlist name can have at most 100 characters.")
    return name


async def find_existing(session: SpotifySession, storage: Storage, profile: str, name: str) -> list[str]:
    """The user's playlists with this name: from the library search, plus those this app created."""
    ids = await find_playlists_by_name(session, name)
    for p in storage.created_playlists(profile):
        if (p.get("name") or "").strip().lower() == name.strip().lower() and p["playlist_id"] not in ids:
            ids.append(p["playlist_id"])
    return ids


def settings_snapshot(analysis: Analysis, likert: Likert) -> dict:
    """Weights and formulas behind a playlist, as sent to the project database (with consent)."""
    p = analysis.params
    return {
        "created_at": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
        "app_version": __version__,
        "positions": {"time": likert.recency, "top": likert.top_focus, "artist": likert.spread},
        "params": p.to_dict(),
        "formulas": {
            "song_year": SONG_YEAR_FORMULAS[p.song_year_formula].label,
            "song_aggregation": AGGREGATIONS[p.song_agg_formula].label,
            "artist_year": ARTIST_YEAR_FORMULAS[p.artist_year_formula].label,
            "artist_aggregation": AGGREGATIONS[p.artist_agg_formula].label,
        },
        "years": analysis.years,
    }


async def publish_playlist(
    session: SpotifySession,
    storage: Storage,
    profile: str,
    analysis: Analysis,
    name: str = config.PLAYLIST_NAME,
    replace: list[str] | None = None,
    n: int = config.TOP_N,
    progress: Progress = _noop,
    sharer: "Sharer | None" = None,
    likert: Likert | None = None,
) -> PlaylistResult:
    """Deletes the playlists in ``replace`` (the user agreed to overwrite them), then creates the new one."""
    for old in replace or []:
        progress(0, n, f"Replacing the old playlist “{name}”")
        await delete_playlist(session, old)
        storage.forget_created_playlist(profile, old)
    ids = list(analysis.top_tracks(n)["track_id"])
    result = await create_playlist_with_tracks(session, name, ids, progress)
    storage.record_created_playlist(profile, result.playlist_id, result.added, name)
    if sharer is not None and likert is not None:
        result.settings_shared = await asyncio.to_thread(sharer.share_settings, settings_snapshot(analysis, likert))
    return result

"""The process, step by step. Used by both the command-line script and the web app."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING, Callable

from . import config
from .llm import ClaudeHelper, heuristic_pick
from .models import WrappedPlaylist, year_from_text
from .params import ScoreParams
from .scoring import Analysis, analyze
from .spotify.discover import search_candidates
from .spotify.playlist import PlaylistResult, create_playlist_with_tracks, delete_playlist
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
    claude: ClaudeHelper | None,
    years: list[int] | None = None,
    progress: Progress = _noop,
) -> list[Discovery]:
    """Search → Claude picks one playlist per year → open each pick to confirm it."""
    years = years or config.wrapped_years()
    pool = await search_candidates(session, years, progress)
    picks: dict[int, dict] = {}
    if claude is not None:
        progress(0, 1, "Asking Claude which playlists are your Wrappeds")
        try:
            picks = await asyncio.to_thread(claude.pick_wrapped, pool)
        except Exception as exc:  # noqa: BLE001 - fall back to rules
            log.warning("Claude failed, using rules instead: %s", exc)
    for y, pick in heuristic_pick(pool).items():
        picks.setdefault(y, pick)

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


async def publish_playlist(
    session: SpotifySession,
    storage: Storage,
    profile: str,
    analysis: Analysis,
    delete_previous: list[str] | None = None,
    name: str = config.PLAYLIST_NAME,
    n: int = config.TOP_N,
    progress: Progress = _noop,
) -> PlaylistResult:
    for old in delete_previous or []:
        progress(0, n, "Deleting the previous all-time-wrapped playlist")
        if await delete_playlist(session, old):
            storage.forget_created_playlist(profile, old)
    ids = list(analysis.top_tracks(n)["track_id"])
    result = await create_playlist_with_tracks(session, name, ids, progress)
    storage.record_created_playlist(profile, result.playlist_id, result.added)
    return result

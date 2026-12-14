"""Reads all rows of a playlist from the web player.

The web player renders only the visible rows, so the page is scrolled step by step and
rows are collected by their ``aria-rowindex``. Removed tracks show up as empty rows; they
are kept so that every other song keeps its correct rank.
"""

from __future__ import annotations

import logging
from typing import Callable

from ..models import Entry, WrappedPlaylist, year_from_text
from .session import SpotifySession

log = logging.getLogger(__name__)

HEADER_JS = r"""
() => {
  const main = document.querySelector('main');
  const text = main ? main.innerText : '';
  const m = text.match(/(\d[\d.,]*)\s+(songs?|titel|canciones|chansons|brani|músicas|nummers)\b/i);
  const title = (document.title || '').split(' | ')[0].trim();
  return {title, header: text.slice(0, 500), expected: m ? parseInt(m[1].replace(/[.,]/g, ''), 10) : null};
}
"""

SCRAPE_JS = r"""
async () => {
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  for (let i = 0; i < 40 && !document.querySelector('[data-testid="tracklist-row"]'); i++) await sleep(500);
  const first = document.querySelector('[data-testid="tracklist-row"]');
  if (!first) return {rows: [], error: 'no rows'};
  let sc = first.parentElement;
  while (sc && !(sc.scrollHeight > sc.clientHeight + 10 && ['auto', 'scroll'].includes(getComputedStyle(sc).overflowY))) sc = sc.parentElement;
  if (!sc) sc = document.scrollingElement;
  const grid = first.closest('[role="grid"]') || document;
  const out = {};
  sc.scrollTop = 0; await sleep(800);
  let stable = 0, last = -1;
  for (let k = 0; k < 600; k++) {
    grid.querySelectorAll('[role="row"][aria-rowindex]').forEach(r => {
      const row = r.querySelector('[data-testid="tracklist-row"]'); if (!row) return;
      const idx = +r.getAttribute('aria-rowindex');
      const t = row.querySelector('[data-testid="internal-track-link"]');
      const artists = [...row.querySelectorAll('a[href*="/artist/"]')].map(a => a.textContent.trim()).filter(Boolean);
      const album = row.querySelector('a[href*="/album/"]');
      out[idx] = {
        title: t ? t.textContent.trim() : '',
        artists: [...new Set(artists)],
        album: album ? album.textContent.trim() : '',
        url: t ? t.getAttribute('href') : ''
      };
    });
    const n = Object.keys(out).length;
    if (sc.scrollTop + sc.clientHeight >= sc.scrollHeight - 5) {
      if (n === last) { stable++; if (stable > 3) break; } else stable = 0;
    }
    last = n;
    sc.scrollTop += sc.clientHeight * 0.6;
    await sleep(350);
  }
  const rows = Object.keys(out).map(Number).sort((a, b) => a - b).map(i => out[i]);
  return {rows};
}
"""


async def read_header(session: SpotifySession, playlist_id: str) -> dict:
    page = session.page
    assert page is not None
    await page.goto(f"https://open.spotify.com/playlist/{playlist_id}", wait_until="domcontentloaded")
    try:
        await page.wait_for_selector('[data-testid="tracklist-row"], main h1', timeout=20_000)
    except Exception:  # noqa: BLE001
        pass
    await page.wait_for_timeout(1500)
    await session.dismiss_cookie_banner()
    return await page.evaluate(HEADER_JS)


async def scrape_playlist(
    session: SpotifySession,
    playlist_id: str,
    year: int | None = None,
    log_fn: Callable[[str], None] | None = None,
) -> WrappedPlaylist:
    header = await read_header(session, playlist_id)
    year = year or year_from_text(header.get("title", "")) or year_from_text(header.get("header", ""))
    if year is None:
        raise ValueError(f"Could not tell which year playlist {playlist_id} belongs to.")
    result = await session.page.evaluate(SCRAPE_JS)  # type: ignore[union-attr]
    rows = result.get("rows", [])
    if not rows:
        await session.screenshot(f"no-rows-{playlist_id}")
        raise RuntimeError(
            f"No tracks found in playlist {playlist_id}. Is the right account signed in?"
        )
    entries = []
    for i, r in enumerate(rows, start=1):
        url = r.get("url") or ""
        track_id = url.rstrip("/").split("/track/")[-1].split("?")[0] if "/track/" in url else ""
        entries.append(
            Entry(year=year, rank=i, title=r.get("title", ""), artists=r.get("artists", []), album=r.get("album", ""), track_id=track_id)
        )
    pl = WrappedPlaylist(year=year, playlist_id=playlist_id, title=header.get("title", ""), expected_count=header.get("expected"), entries=entries)
    if log_fn:
        msg = f"{year}: {len(entries)} songs"
        if pl.expected_count and pl.expected_count != len(entries):
            msg += f" (Spotify shows {pl.expected_count}!)"
        log_fn(msg)
    return pl

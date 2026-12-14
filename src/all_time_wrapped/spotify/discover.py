"""Collects candidate playlists for each year from Spotify's search.

Searching "Your Top Songs 2019" in the web player lists the user's personal Wrapped
playlist among public look-alikes. Which candidate is the real one is decided afterwards
by Claude (``llm.py``), with a rule-based fallback.
"""

from __future__ import annotations

import logging
from typing import Callable
from urllib.parse import quote

from .session import SpotifySession

log = logging.getLogger(__name__)

SEARCH_TEMPLATES = ["Your Top Songs {year}", "Deine Top-Songs {year}"]
SEARCH_URL = "https://open.spotify.com/search/{q}/playlists"

CARDS_JS = r"""
() => {
  const out = [], seen = new Set();
  document.querySelectorAll('main a[href*="/playlist/"]').forEach(a => {
    const m = (a.getAttribute('href') || '').match(/playlist\/([A-Za-z0-9]{22})/);
    if (!m || seen.has(m[1])) return;
    seen.add(m[1]);
    let el = a;
    for (let i = 0; i < 6 && el.parentElement; i++) {
      el = el.parentElement;
      if ((el.innerText || '').split('\n').filter(s => s.trim()).length >= 2) break;
    }
    out.push({id: m[1], text: (el.innerText || a.innerText || '').replace(/\s+\n/g, '\n').trim().slice(0, 200)});
  });
  return out.slice(0, 15);
}
"""


async def search_candidates(
    session: SpotifySession,
    years: list[int],
    progress: Callable[[int, int, str], None] | None = None,
) -> dict[int, list[dict]]:
    page = session.page
    assert page is not None
    pool: dict[int, list[dict]] = {}
    total = len(years) * len(SEARCH_TEMPLATES)
    step = 0
    for year in years:
        seen: set[str] = set()
        pool[year] = []
        for tmpl in SEARCH_TEMPLATES:
            step += 1
            q = tmpl.format(year=year)
            if progress:
                progress(step, total, f"Searching “{q}”")
            try:
                await page.goto(SEARCH_URL.format(q=quote(q)), wait_until="domcontentloaded")
                await page.wait_for_selector('main a[href*="/playlist/"]', timeout=12_000)
                await page.wait_for_timeout(800)
                cards = await page.evaluate(CARDS_JS)
            except Exception as exc:  # noqa: BLE001 - one failed search is not fatal
                log.warning("Search %r failed: %s", q, exc)
                continue
            for pos, c in enumerate(cards):
                if c["id"] in seen:
                    continue
                seen.add(c["id"])
                pool[year].append({"id": c["id"], "text": c["text"], "query": q, "position": pos})
    return pool

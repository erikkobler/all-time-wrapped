"""Finds the user's Wrapped playlists through Spotify's search.

Searching "Your Top Songs 2019" in the web player lists the user's personal Wrapped
playlist among public look-alikes. ``pick_wrapped`` then picks the right one per year by
rules that cover the English and German names:

    Your Top Songs 2019 · Your Top Songs 2016 · Deine Top-Songs 2019 · Deine Top Tracks aus 2016
"""

from __future__ import annotations

import logging
import re
from typing import Callable
from urllib.parse import quote

from .session import SpotifySession

log = logging.getLogger(__name__)

SEARCH_TEMPLATES = ["Your Top Songs {year}", "Deine Top-Songs {year}"]
EARLY_TEMPLATES = ["Deine Top Tracks aus {year}"]  # German name in 2016 and 2017
EARLY_YEARS = (2016, 2017)


def search_queries(year: int) -> list[str]:
    templates = SEARCH_TEMPLATES + (EARLY_TEMPLATES if year in EARLY_YEARS else [])
    return [t.format(year=year) for t in templates]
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
    total = sum(len(search_queries(y)) for y in years)
    step = 0
    for year in years:
        seen: set[str] = set()
        pool[year] = []
        for q in search_queries(year):
            step += 1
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


# personal Wrapped titles in English and German
_PERSONAL = re.compile(r"\b(your|deine)\s+top[\s-]*(songs|tracks)\b", re.I)
_GENERIC = re.compile(r"\btop[\s-]*(songs|tracks)\b", re.I)
_MADE_FOR = re.compile(r"\b(made for|for|für|erstellt für)\b", re.I)
_NOT_WRAPPED = re.compile(r"(global|chart|hits|top artists|top-künstler|missed hits|österreich|deutschland|schweiz|usa|weltweit)", re.I)


def score_candidate(year: int, card: dict) -> float:
    text = card.get("text", "")
    score = 0.0
    if card["id"].startswith("37i9dQZ"):  # owned by Spotify (Wrapped playlists are)
        score += 3
    if not re.search(rf"\b{year}\b", text):
        return float("-inf")  # every Wrapped title contains its year
    score += 2
    if _PERSONAL.search(text):
        score += 3
    elif _GENERIC.search(text):
        score += 1
    if _MADE_FOR.search(text):
        score += 0.5
    if _NOT_WRAPPED.search(text):
        score -= 4
    return score - 0.1 * card.get("position", 0)


def pick_wrapped(candidates: dict[int, list[dict]], threshold: float = 6.0) -> dict[int, dict]:
    """One playlist per year: Spotify-owned, personal Wrapped title, right year, found early."""
    out: dict[int, dict] = {}
    for year, cards in candidates.items():
        scored = sorted(((score_candidate(year, c), c) for c in cards), key=lambda t: -t[0])
        if scored and scored[0][0] >= threshold:
            out[year] = {"id": scored[0][1]["id"], "reason": "", "by": "search"}
    return out

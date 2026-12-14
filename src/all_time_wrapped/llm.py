"""Claude does the fuzzy part: picking the user's own Wrapped playlist for each year.

Playlist names differ by year and language ("Your Top Songs 2019", "Deine Top Tracks aus
2016", ...), and search results also contain public look-alikes. Claude gets the list of
candidates (id + the text shown on the search card) and returns one id per year.
A rule-based fallback is used when no API key is available.
"""

from __future__ import annotations

import json
import re

from . import config

SYSTEM_PROMPT = """You identify a Spotify user's personal year-end "Wrapped" playlists.
Each year Spotify creates one playlist per user with their most played songs of that year,
titled e.g. "Your Top Songs 2019", "Your Top Songs 2016", "Deine Top-Songs 2019" or
"Deine Top Tracks aus 2016" (other languages are possible). It is owned by Spotify (its id
starts with "37i9dQZ") and is personal ("Made for <user>", "For <user>", or simply
"By Spotify"). Do NOT pick: global or country charts ("Top Songs 2019 - Global",
"Top Hits of 2019"), playlists made by other users (their ids do not start with "37i9dQZ"),
"Your Top Artists", "Missed Hits" or any other playlist. If no candidate fits a year,
use null for that year.
Answer with JSON only, in this form:
{"picks": {"2019": "<playlist id or null>", ...}, "reasons": {"2019": "<short reason>", ...}}"""


class ClaudeHelper:
    def __init__(self, api_key: str, model: str = config.CLAUDE_MODEL):
        import anthropic

        self.model = model
        self.client = anthropic.Anthropic(api_key=api_key)

    def verify(self) -> None:
        """Cheap call that fails fast on an invalid key."""
        self.client.messages.create(
            model=self.model, max_tokens=5, messages=[{"role": "user", "content": "Reply with OK."}]
        )

    def pick_wrapped(self, candidates: dict[int, list[dict]]) -> dict[int, dict]:
        payload = {
            str(y): [{"id": c["id"], "card_text": c["text"], "search_position": c.get("position")} for c in cs]
            for y, cs in candidates.items()
        }
        msg = self.client.messages.create(
            model=self.model,
            max_tokens=2000,
            system=SYSTEM_PROMPT,
            messages=[
                {
                    "role": "user",
                    "content": "Search results per year (candidates):\n" + json.dumps(payload, ensure_ascii=False, indent=1),
                }
            ],
        )
        text = "".join(getattr(b, "text", "") for b in msg.content)
        data = _parse_json(text)
        picks = data.get("picks", {}) if isinstance(data, dict) else {}
        reasons = data.get("reasons", {}) if isinstance(data, dict) else {}
        out: dict[int, dict] = {}
        for y, cs in candidates.items():
            pid = picks.get(str(y))
            valid = {c["id"] for c in cs}
            if pid in valid:
                out[y] = {"id": pid, "reason": str(reasons.get(str(y), "")), "by": "claude"}
        return out


def _parse_json(text: str) -> dict:
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return {}
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return {}


_TITLE_RE = re.compile(r"(your top songs|your top tracks|deine top[- ]songs|deine top tracks|top songs|top tracks)", re.I)
_BAD_RE = re.compile(r"(global|chart|hits of|top artists|missed hits|österreich|deutschland|usa)", re.I)


def heuristic_pick(candidates: dict[int, list[dict]]) -> dict[int, dict]:
    """Fallback without Claude: Spotify-owned id + matching title + year, earliest search position."""
    out: dict[int, dict] = {}
    for y, cs in candidates.items():
        best, best_score = None, 0.0
        for c in cs:
            text = c.get("text", "")
            score = 0.0
            if c["id"].startswith("37i9dQZ"):
                score += 3
            if str(y) in text:
                score += 2
            if _TITLE_RE.search(text):
                score += 2
            if _BAD_RE.search(text):
                score -= 4
            score -= 0.1 * c.get("position", 0)
            if score > best_score:
                best, best_score = c, score
        if best is not None and best_score >= 5:
            out[y] = {"id": best["id"], "reason": "rule-based match", "by": "rules"}
    return out

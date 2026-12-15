"""Score parameters and how the three taste questions (11-point Likert, -5..+5) set them.

The formulas themselves live in ``scoring.py``. Here we only decide *which* formula is
used (defaults = the selection from the original Excel workbook) and the numbers that
go into it.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, fields, replace


@dataclass
class ScoreParams:
    # --- songs -------------------------------------------------------------
    song_year_formula: int = 4  # 4: 1H x (base - rank)^p
    song_agg_formula: int = 2  # 2: K = K_prev x decay + S
    base: float = 101.0
    exponent_p: float = 1.5
    decay: float = 0.9
    # --- artists -----------------------------------------------------------
    artist_year_formula: int = 2  # 2: I = T x n^q
    artist_exp_q: float = 0.5
    artist_agg_formula: int = 2  # 2: K = K_prev x decay + I
    artist_decay: float = 0.9

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict | None) -> "ScoreParams":
        if not data:
            return cls()
        known = {f.name for f in fields(cls)}
        clean = {}
        for k, v in data.items():
            if k in known and v is not None and v != "":
                clean[k] = int(v) if k.endswith("_formula") else float(v)
        return cls(**clean)


@dataclass
class Likert:
    # Defaults (2, 0, 0) give the standard numbers d = 0.9, p = 1.5, q = 0.5.
    # Any value from -5 to +5 (the web app's 2D field and slider give one decimal).
    recency: float = 2.0  # x of the song field: older (-5) ... recent (+5) years better catch my taste
    top_focus: float = 0.0  # y of the song field: all songs important (-5) ... top songs much more important (+5)
    spread: float = 0.0  # artist slider: favourite songs matter (-5) ... consistent artists matter (+5)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict | None) -> "Likert":
        if not data:
            return cls()
        out = cls()
        for f in fields(cls):
            if f.name in data and data[f.name] is not None:
                setattr(out, f.name, round(max(-5.0, min(5.0, float(data[f.name]))), 1))
        return out


QUESTIONS = [
    {
        "key": "recency",
        "text": "What is more applicable to you?",
        "left": "Older years better catch my taste of music",
        "right": "Recent years better catch my taste of music",
        "low": "older years are much more important",
        "mid": "equally important",
        "high": "recent years are much more important",
    },
    {
        "key": "top_focus",
        "text": "What is more important to your all-time-wrapped?",
        "left": "Lower-ranked songs from each year should also be considered",
        "right": "All the highest-ranked songs of a yearly Wrapped must appear in my all-time-wrapped",
        "low": "all songs are important",
        "mid": "top songs are a little more important",
        "high": "top songs are much more important",
    },
    {
        "key": "spread",
        "text": "Which artists do you consider more important for your music taste?",
        "left": "Artists that released one or two absolute favourite songs",
        "right": "Artists that repeatedly release good songs",
        "low": "favourite songs matter most",
        "mid": "both equally important",
        "high": "consistent artists matter most",
    },
]


def _between(x: float, low: float, mid: float, high: float) -> float:
    """Uniform steps from -5 (low) to 0 (mid) and from 0 to +5 (high)."""
    x = max(-5.0, min(5.0, float(x)))
    value = mid + (mid - low) * x / 5 if x <= 0 else mid + (high - mid) * x / 5
    return round(value, 6)


def decay_from_recency(x: float) -> float:
    """Decay factor d for songs and artists.

    -5 -> 1.75 (older Wrappeds count much more), 0 -> 1.0 (plain sum),
    +2 -> 0.9 (default), +5 -> 0.75 (newer Wrappeds count much more).
    Steps of 0.15 on the 'older' side and 0.05 on the 'newer' side.
    """
    return _between(x, 1.75, 1.0, 0.75)


def exponent_from_top_focus(x: float) -> float:
    """Rank exponent p: -5 -> 1.0, 0 -> 1.5 (default), +5 -> 2.0 (steps of 0.1)."""
    return _between(x, 1.0, 1.5, 2.0)


def q_from_spread(x: float) -> float:
    """Artist exponent q in I = T x n^q: -5 -> 0.0, 0 -> 0.5 (default), +5 -> 1.0 (steps of 0.1)."""
    return _between(x, 0.0, 0.5, 1.0)


def likert_to_params(likert: Likert, base: ScoreParams | None = None) -> ScoreParams:
    """Sets the numbers from the answers and keeps the chosen formulas from ``base``."""
    p = replace(base or ScoreParams())
    p.decay = decay_from_recency(likert.recency)
    p.artist_decay = p.decay
    p.exponent_p = exponent_from_top_focus(likert.top_focus)
    p.artist_exp_q = q_from_spread(likert.spread)
    return p


def describe_mapping(likert: Likert) -> list[str]:
    p = likert_to_params(likert)
    return [
        f"time   = {likert.recency:+.1f}  ->  decay factor d = {p.decay:.3f} (songs and artists)",
        f"top    = {likert.top_focus:+.1f}  ->  rank exponent p = {p.exponent_p:.2f}",
        f"artist = {likert.spread:+.1f}  ->  artist exponent q = {p.artist_exp_q:.2f}",
    ]

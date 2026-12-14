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
    recency: int = 1  # Q1: older (-5) ... newer (+5) Wrappeds define my taste
    top_focus: int = 1  # Q2: all ranks equal (-5) ... top songs much more important (+5)
    spread: int = 2  # Q3: artists = top-top songs (-5) ... spread over many songs (+5)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict | None) -> "Likert":
        if not data:
            return cls()
        out = cls()
        for f in fields(cls):
            if f.name in data and data[f.name] is not None:
                setattr(out, f.name, max(-5, min(5, int(round(float(data[f.name]))))))
        return out


QUESTIONS = [
    {
        "key": "recency",
        "text": "Do older or newer Spotify Wrappeds define your general taste of music more accurately?",
        "low": "older much more important",
        "mid": "neutral",
        "high": "newer much more important",
    },
    {
        "key": "top_focus",
        "text": "Are your yearly top favourites (top 5 to top 10) much more important than your lower-ranked songs (top 80-100)?",
        "low": "all songs equally important",
        "mid": "top songs a little more important",
        "high": "top songs much more important",
    },
    {
        "key": "spread",
        "text": "Are your top artists rather defined by your top-top songs or by having multiple songs spread across your yearly Wrappeds?",
        "low": "only top-top songs matter",
        "mid": "both equally important",
        "high": "spread is much more important",
    },
]


def decay_from_recency(x: int) -> float:
    """Each step towards 'newer' multiplies the yearly carry-over by 0.9.

    0 -> 1.0 (plain sum), +1 -> 0.9 (default), +5 -> 0.59, -5 -> 1.69 (older years grow).
    """
    return round(0.9**x, 6)


def exponent_from_top_focus(x: int) -> float:
    """-5 -> 0 (every rank worth the same), 0 -> 1 (linear), +1 -> 1.5 (default), +5 -> 3.5."""
    return round(1 + x / 5, 6) if x <= 0 else round(1 + 0.5 * x, 6)


def q_from_spread(x: int) -> float:
    """Exponent q in I = T x n^q.

    -5 -> -1 (I = T / n: only the average song quality counts),
     0 ->  0 (I = T: plain sum),
    +2 -> 0.5 (default), +5 -> 1.25 (many songs in a year count strongly).
    """
    return round(x / 5, 6) if x <= 0 else round(0.25 * x, 6)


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
        f"Q1 = {likert.recency:+d}  ->  decay factor {p.decay:.3f} (songs and artists)",
        f"Q2 = {likert.top_focus:+d}  ->  rank exponent p = {p.exponent_p:g}",
        f"Q3 = {likert.spread:+d}  ->  artist exponent q = {p.artist_exp_q:g}",
    ]

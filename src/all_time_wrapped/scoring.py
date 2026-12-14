"""All-time scores for songs and artists.

The computation has two exchangeable steps, for songs and for artists alike:

1. a **yearly score** per year (``SONG_YEAR_FORMULAS`` / ``ARTIST_YEAR_FORMULAS``),
2. an **aggregation** that walks through the years in order and carries a cumulative
   score from one year to the next (``AGGREGATIONS``).

Each formula is a small function in a registry, keyed by the number shown in the UI.
Adding another formula means adding one entry; nothing else has to change.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import numpy as np
import pandas as pd

from .models import Entry
from .params import ScoreParams
from .stats import frequency_distribution


@dataclass(frozen=True)
class Formula:
    label: str
    description: str
    fn: Callable


def _pos(x: np.ndarray) -> np.ndarray:
    return np.clip(x, 0, None)


# S(year) for one song. R = rank matrix (only cells where the song appeared are used).
SONG_YEAR_FORMULAS: dict[int, Formula] = {
    1: Formula("1H × (base − rank)", "Rank 1 = 100 points … rank 100 = 1 point", lambda R, p: _pos(p.base - R)),
    2: Formula("1H", "Only the appearance counts (score = number of years)", lambda R, p: np.ones_like(R)),
    3: Formula("1H × 100 / rank^p", "Top ranks count disproportionately; larger p = steeper", lambda R, p: 100.0 / np.power(R, p.exponent_p)),
    4: Formula("1H × (base − rank)^p", "Like 1, but high ranks weighted more (p = 1 equals formula 1)", lambda R, p: np.power(_pos(p.base - R), p.exponent_p)),
}

# K(year) from K(previous year) and S(year). K before the first year = 0.
AGGREGATIONS: dict[int, Formula] = {
    1: Formula("K = K_prev + S", "Sum over all years", lambda K, S, d: K + S),
    2: Formula("K = K_prev × d + S", "d < 1: older years fade · d > 1: older years count more", lambda K, S, d: K * d + S),
    3: Formula("K = max(K_prev, S)", "Best single year", lambda K, S, d: np.maximum(K, S)),
}

# I(year) for one artist. T = sum of the yearly scores of the artist's songs, n = number of those songs.
ARTIST_YEAR_FORMULAS: dict[int, Formula] = {
    1: Formula("I = T", "Sum of the song scores", lambda T, n, q: T),
    2: Formula("I = T × n^q", "Sum, additionally weighted by the number of songs in that year", lambda T, n, q: T * np.power(n, q)),
    3: Formula("I = (T / n) × n^q", "Average × number of songs^q (q = 1: sum, q = 0: pure average)", lambda T, n, q: T / n * np.power(n, q)),
}


def song_key(title: str, artists: list[str]) -> tuple:
    """Same grouping as the Excel workbook: title + artists, case-insensitive."""
    return (title.strip().lower(), tuple(a.strip().lower() for a in artists))


def song_label(title: str, artists: list[str]) -> str:
    return f"{title} — {', '.join(artists)}"


@dataclass
class Analysis:
    years: list[int]
    params: ScoreParams
    songs: pd.DataFrame  # one row per song, sorted by total score
    song_year: pd.DataFrame  # yearly score S, index = song_id, columns = years
    song_cum: pd.DataFrame  # cumulative score K
    artists: pd.DataFrame  # one row per artist, sorted by total score
    artist_year: pd.DataFrame
    artist_cum: pd.DataFrame
    artist_n: pd.DataFrame  # number of the artist's songs per year
    frequency: pd.DataFrame
    frequency_info: dict

    def top_tracks(self, n: int = 100) -> pd.DataFrame:
        with_id = self.songs[self.songs["track_id"].astype(bool)]
        return with_id.head(n)

    def matrix(self) -> pd.DataFrame:
        """One-hot + rank per year, like the 'Jahresmatrix' sheet."""
        out = self.songs[["song_id", "title", "artist_str"]].copy()
        for y in self.years:
            ranks = self.songs["ranks_by_year"].map(lambda d, y=y: d.get(y))
            out[str(y)] = ranks.notna().astype(int)
            out[f"rank {y}"] = ranks.astype("Int64")
        return out


def _aggregate(year_scores: np.ndarray, formula: int, decay: float) -> np.ndarray:
    agg = AGGREGATIONS[formula].fn
    cum = np.zeros_like(year_scores)
    k = np.zeros(year_scores.shape[0])
    for j in range(year_scores.shape[1]):
        k = agg(k, year_scores[:, j], decay)
        cum[:, j] = k
    return cum


def analyze(entries: list[Entry], params: ScoreParams | None = None) -> Analysis:
    params = params or ScoreParams()
    if params.song_year_formula not in SONG_YEAR_FORMULAS:
        raise ValueError(f"Unknown song year formula {params.song_year_formula}")
    if params.artist_year_formula not in ARTIST_YEAR_FORMULAS:
        raise ValueError(f"Unknown artist year formula {params.artist_year_formula}")
    for f in (params.song_agg_formula, params.artist_agg_formula):
        if f not in AGGREGATIONS:
            raise ValueError(f"Unknown aggregation {f}")

    data_years = sorted({e.year for e in entries})
    if not data_years:
        raise ValueError("No listening data yet.")
    # contiguous range: a missing Wrapped year still counts as a (zero) step in the aggregation
    years = list(range(data_years[0], data_years[-1] + 1))
    col = {y: j for j, y in enumerate(years)}

    # ---------------------------------------------------------------- songs
    index: dict[tuple, int] = {}
    songs: list[dict] = []
    for e in sorted(entries, key=lambda e: (e.year, e.rank)):
        if not e.available:
            continue
        k = song_key(e.title, e.artists)
        if k not in index:
            index[k] = len(songs)
            songs.append({"title": e.title, "artists": list(e.artists), "track_id": e.track_id, "ranks_by_year": {}})
        s = songs[index[k]]
        prev = s["ranks_by_year"].get(e.year)
        s["ranks_by_year"][e.year] = e.rank if prev is None else min(prev, e.rank)
        if e.track_id:
            s["track_id"] = e.track_id  # keep the most recent id: the version Spotify currently plays

    n_songs, n_years = len(songs), len(years)
    R = np.ones((n_songs, n_years))
    onehot = np.zeros((n_songs, n_years), dtype=bool)
    for i, s in enumerate(songs):
        for y, r in s["ranks_by_year"].items():
            R[i, col[y]] = r
            onehot[i, col[y]] = True

    with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
        S = np.where(onehot, SONG_YEAR_FORMULAS[params.song_year_formula].fn(R, params), 0.0)
    S = np.nan_to_num(S)
    K = _aggregate(S, params.song_agg_formula, params.decay)

    sdf = pd.DataFrame(
        {
            "song_id": np.arange(n_songs),
            "title": [s["title"] for s in songs],
            "artists": [s["artists"] for s in songs],
            "artist_str": [", ".join(s["artists"]) for s in songs],
            "track_id": [s["track_id"] for s in songs],
            "ranks_by_year": [dict(sorted(s["ranks_by_year"].items())) for s in songs],
            "n_years": onehot.sum(axis=1),
            "total": K[:, -1] if n_years else 0.0,
        }
    )
    sdf["years"] = sdf["ranks_by_year"].map(lambda d: ", ".join(str(y) for y in d))
    sdf["ranks"] = sdf["ranks_by_year"].map(lambda d: ", ".join(str(r) for r in d.values()))
    sdf["best_rank"] = sdf["ranks_by_year"].map(lambda d: min(d.values()))
    sdf["label"] = [song_label(t, a) for t, a in zip(sdf["title"], sdf["artists"])]
    sdf["rank"] = sdf["total"].rank(method="min", ascending=False).astype(int)
    order = sdf.sort_values(["total", "n_years", "best_rank", "title"], ascending=[False, False, True, True]).index
    song_year = pd.DataFrame(S, columns=years)
    song_cum = pd.DataFrame(K, columns=years)
    sdf = sdf.loc[order].reset_index(drop=True)
    song_year = song_year.loc[sdf["song_id"]].set_index(sdf["song_id"])
    song_cum = song_cum.loc[sdf["song_id"]].set_index(sdf["song_id"])

    # -------------------------------------------------------------- artists
    artist_names: list[str] = []
    a_index: dict[str, int] = {}
    for s in songs:
        for a in dict.fromkeys(s["artists"]):
            if a not in a_index:
                a_index[a] = len(artist_names)
                artist_names.append(a)
    M = np.zeros((len(artist_names), n_songs))
    for i, s in enumerate(songs):
        for a in dict.fromkeys(s["artists"]):
            M[a_index[a], i] = 1.0
    T = M @ S
    N = M @ onehot.astype(float)
    with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
        n_safe = np.where(N > 0, N, 1.0)
        Iy = np.where(N > 0, ARTIST_YEAR_FORMULAS[params.artist_year_formula].fn(T, n_safe, params.artist_exp_q), 0.0)
    Iy = np.nan_to_num(Iy)
    KA = _aggregate(Iy, params.artist_agg_formula, params.artist_decay)

    adf = pd.DataFrame(
        {
            "artist": artist_names,
            "total": KA[:, -1] if n_years else 0.0,
            "n_songs": M.sum(axis=1).astype(int),
            "n_entries": (M @ onehot.sum(axis=1)).astype(int),
        }
    )
    adf["rank"] = adf["total"].rank(method="min", ascending=False).astype(int)
    a_order = adf.sort_values(["total", "n_entries", "artist"], ascending=[False, False, True]).index
    artist_year = pd.DataFrame(Iy, index=artist_names, columns=years).loc[adf.loc[a_order, "artist"]]
    artist_cum = pd.DataFrame(KA, index=artist_names, columns=years).loc[adf.loc[a_order, "artist"]]
    artist_n = pd.DataFrame(N.astype(int), index=artist_names, columns=years).loc[adf.loc[a_order, "artist"]]
    adf = adf.loc[a_order].reset_index(drop=True)

    freq, info = frequency_distribution(sdf["n_years"], k_max=n_years)
    return Analysis(
        years=years,
        params=params,
        songs=sdf,
        song_year=song_year,
        song_cum=song_cum,
        artists=adf,
        artist_year=artist_year,
        artist_cum=artist_cum,
        artist_n=artist_n,
        frequency=freq,
        frequency_info=info,
    )

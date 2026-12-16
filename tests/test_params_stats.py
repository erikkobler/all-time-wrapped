import datetime as dt

import pandas as pd
import pytest

from all_time_wrapped import config
from all_time_wrapped.models import parse_playlist_id, year_from_text
from all_time_wrapped.params import Likert, ScoreParams, likert_to_params
from all_time_wrapped.stats import frequency_distribution, zero_truncated_lambda


def test_default_answers_give_default_numbers():
    p = likert_to_params(Likert())
    assert (p.decay, p.artist_decay, p.exponent_p, p.artist_exp_q) == (0.9, 0.9, 1.5, 0.5)
    assert (p.song_year_formula, p.song_agg_formula, p.artist_year_formula, p.artist_agg_formula) == (4, 2, 2, 2)


@pytest.mark.parametrize(
    "likert, expected",
    [
        (Likert(0, 0, 0), (1.0, 1.5, 0.5)),
        (Likert(5, 5, 5), (0.1, 3.0, 1.5)),
        (Likert(-5, -5, -5), (1.9, 1.0, 0.0)),
        (Likert(-2, 3, -1), (1.36, 2.4, 0.4)),
    ],
)
def test_likert_extremes(likert, expected):
    p = likert_to_params(likert)
    assert (p.decay, p.exponent_p, p.artist_exp_q) == pytest.approx(expected)


def test_likert_keeps_formulas_and_clamps():
    base = ScoreParams(song_year_formula=3, artist_agg_formula=1)
    p = likert_to_params(Likert.from_dict({"recency": 9, "top_focus": -2.4, "spread": None}), base)
    assert p.song_year_formula == 3 and p.artist_agg_formula == 1
    assert p.decay == pytest.approx(0.1)  # 9 is clamped to +5


def test_params_roundtrip():
    p = ScoreParams(exponent_p=2.25, song_year_formula=3)
    assert ScoreParams.from_dict(p.to_dict()) == p
    assert ScoreParams.from_dict({"exponent_p": "1.7", "unknown": 1}).exponent_p == 1.7


def test_zero_truncated_poisson_matches_excel():
    lam = zero_truncated_lambda(1.484480431848853)
    assert lam == pytest.approx(0.8499762768, rel=1e-8)
    assert lam / (1 - 2.718281828459045**-lam) == pytest.approx(1.484480431848853)


def test_frequency_distribution_sums_to_n():
    counts = pd.Series([1] * 50 + [2] * 20 + [3] * 5)
    df, info = frequency_distribution(counts, k_max=11)
    assert df["observed"].sum() == 75
    assert df["zt_poisson"].sum() == pytest.approx(75, rel=1e-4)
    assert info["n_songs"] == 75


def test_parse_ids_and_years():
    pid = "37i9dQZF1CyLMmUyAqmIBU"
    assert parse_playlist_id(f"https://open.spotify.com/playlist/{pid}?si=259f657cb9dc4489") == pid
    assert parse_playlist_id(f"spotify:playlist:{pid}") == pid
    assert parse_playlist_id(pid) == pid
    assert parse_playlist_id("nonsense") is None
    assert year_from_text("Deine Top Tracks aus 2016 | Spotify Playlist") == 2016


def test_wrapped_years():
    assert config.wrapped_years(dt.date(2026, 12, 14))[-1] == 2026
    assert config.wrapped_years(dt.date(2026, 6, 1))[-1] == 2025
    assert config.wrapped_years(dt.date(2026, 12, 14))[0] == 2016


def test_frequency_with_no_repeats_is_json_safe():
    import json

    df, info = frequency_distribution(pd.Series([1, 1, 1]), k_max=2)
    assert info["dispersion_ratio"] is None
    json.dumps(info, allow_nan=False)


def test_continuous_positions_from_the_2d_field():
    likert = Likert.from_dict({"recency": 2.37, "top_focus": -2.5, "spread": 1.5})
    assert (likert.recency, likert.top_focus, likert.spread) == (2.37, -2.5, 1.5)
    p = likert_to_params(likert)
    assert p.decay == pytest.approx(round(1 - 0.18 * 2.37, 3))
    assert p.exponent_p == pytest.approx(1.25)
    assert p.artist_exp_q == pytest.approx(0.8)
    assert Likert.from_dict({"recency": -9.3}).recency == -5.0

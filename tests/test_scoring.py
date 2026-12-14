import math
import os

import pytest

from all_time_wrapped.params import ScoreParams
from all_time_wrapped.scoring import analyze


def totals(a):
    return dict(zip(a.songs["title"], a.songs["total"]))


def artist_totals(a):
    return dict(zip(a.artists["artist"], a.artists["total"]))


def test_linear_sum(tiny_entries):
    p = ScoreParams(song_year_formula=1, song_agg_formula=1, artist_year_formula=1, artist_agg_formula=1)
    a = analyze(tiny_entries, p)
    assert totals(a) == {"B": 199, "A": 100, "C": 99}
    assert artist_totals(a) == {"X": 299, "Y": 199, "Z": 99}
    assert list(a.songs["title"]) == ["B", "A", "C"]
    assert dict(zip(a.songs["title"], a.songs["n_years"])) == {"B": 2, "A": 1, "C": 1}
    assert a.songs.loc[a.songs["title"] == "B", "ranks"].item() == "2, 1"


def test_decay_and_power(tiny_entries):
    p = ScoreParams(song_year_formula=4, exponent_p=2, song_agg_formula=2, decay=0.5)
    a = analyze(tiny_entries, p)
    t = totals(a)
    assert t["A"] == pytest.approx(100**2 * 0.5)
    assert t["B"] == pytest.approx(99**2 * 0.5 + 100**2)


def test_inverse_rank_and_max(tiny_entries):
    p = ScoreParams(song_year_formula=3, exponent_p=1, song_agg_formula=3)
    t = totals(analyze(tiny_entries, p))
    assert t["B"] == pytest.approx(100)  # max(100/2, 100/1)
    assert t["C"] == pytest.approx(50)


def test_artist_formulas(tiny_entries):
    base = dict(song_year_formula=1, song_agg_formula=1, artist_agg_formula=1)
    # I = T x n^q with q = 1: X has 2 songs in 2020 (T = 199) and 1 in 2021 (T = 100)
    a = analyze(tiny_entries, ScoreParams(**base, artist_year_formula=2, artist_exp_q=1))
    assert artist_totals(a)["X"] == pytest.approx(199 * 2 + 100)
    # I = (T / n) x n^q with q = 0: pure average
    a = analyze(tiny_entries, ScoreParams(**base, artist_year_formula=3, artist_exp_q=0))
    assert artist_totals(a)["X"] == pytest.approx(99.5 + 100)
    assert dict(zip(a.artists["artist"], a.artists["n_songs"]))["X"] == 2
    assert dict(zip(a.artists["artist"], a.artists["n_entries"]))["X"] == 3


def test_cumulative_columns_end_in_total(tiny_entries):
    a = analyze(tiny_entries, ScoreParams())
    last = a.years[-1]
    for sid, total in zip(a.songs["song_id"], a.songs["total"]):
        assert a.song_cum.loc[sid, last] == pytest.approx(total)
    # default decay 0.9: C (2021, rank 2) beats A (2020, rank 1, faded once)
    assert a.top_tracks(2)["track_id"].tolist() == ["b" * 22, "c" * 22]


def test_matrix_has_one_hot_and_ranks(tiny_entries):
    m = analyze(tiny_entries).matrix()
    row = m[m["title"] == "B"].iloc[0]
    assert (row["2020"], row["rank 2020"], row["2021"], row["rank 2021"]) == (1, 2, 1, 1)


@pytest.mark.skipif(not os.environ.get("ATW_EXCEL_FIXTURE"), reason="set ATW_EXCEL_FIXTURE to the original workbook")
def test_matches_original_excel_workbook():
    """Cross-check against the Excel workbook the formulas were designed in."""
    from openpyxl import load_workbook

    from all_time_wrapped.excel_import import read_excel

    path = os.environ["ATW_EXCEL_FIXTURE"]
    entries = [e for p in read_excel(path, "Wrapped 2016-2026") for e in p.entries]
    wb = load_workbook(path, data_only=True)

    def named(name):
        sheet, ref = wb.defined_names[name].attr_text.split("!")
        return wb[sheet.strip("'")][ref.replace("$", "")].value

    p = ScoreParams(
        song_year_formula=named("YS_Mode"), song_agg_formula=named("AGG_Mode"), base=named("Base"),
        exponent_p=named("Exponent"), decay=named("Decay"),
        artist_year_formula=named("I_YS_Mode"), artist_exp_q=named("I_AppExp"),
        artist_agg_formula=named("I_AGG_Mode"), artist_decay=named("I_Decay"),
    )
    a = analyze(entries, p)
    excel_songs = {(r[0].strip().lower(), r[1].strip().lower()): r[2] for r in wb["Score"].iter_rows(min_row=2, values_only=True)}
    for r in a.songs.itertuples():
        assert math.isclose(r.total, excel_songs[(r.title.strip().lower(), r.artist_str.lower())], rel_tol=1e-9)
    excel_artists = {r[0]: r[1] for r in wb["Interpreten-Score"].iter_rows(min_row=2, values_only=True)}
    for r in a.artists.itertuples():
        assert math.isclose(r.total, excel_artists[r.artist], rel_tol=1e-9)

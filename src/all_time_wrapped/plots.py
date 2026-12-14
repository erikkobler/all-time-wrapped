"""Plotly figures: frequency distribution and yearly / cumulative score lines."""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go

from .scoring import Analysis

GREEN = "#1DB954"
_LAYOUT = dict(template="plotly_white", margin=dict(l=60, r=20, t=60, b=50), legend=dict(orientation="v"))


def distribution_figure(a: Analysis) -> go.Figure:
    f = a.frequency
    info = a.frequency_info
    fig = go.Figure()
    fig.add_bar(x=f["k"], y=f["observed"], name="observed", marker_color=GREEN)
    fig.add_scatter(
        x=f["k"], y=f["poisson"], name=f"Poisson (λ = {info['lambda_poisson']:.2f}), k ≥ 1",
        mode="lines+markers", line=dict(color="#999999", dash="dash"),
    )
    fig.add_scatter(
        x=f["k"], y=f["zt_poisson"], name=f"zero-truncated Poisson (λ = {info['lambda_zt_poisson']:.2f})",
        mode="lines+markers", line=dict(color="#C00000"),
    )
    fig.update_layout(
        title="How often does each frequency occur?",
        xaxis_title="Number of years in Wrapped (k)",
        yaxis_title="Number of songs",
        xaxis=dict(dtick=1),
        **_LAYOUT,
    )
    return fig


def lines_figure(data: pd.DataFrame, labels: list[str], title: str) -> go.Figure:
    """``data``: one row per song/artist (already selected), columns = years."""
    fig = go.Figure()
    years = [str(y) for y in data.columns]
    for label, (_, row) in zip(labels, data.iterrows()):
        fig.add_scatter(x=years, y=row.values, name=label, mode="lines+markers")
    fig.update_layout(title=title, xaxis_title="Year", yaxis_title="Score", **_LAYOUT)
    return fig


def song_line_figures(a: Analysis, song_ids: list[int] | None = None) -> tuple[go.Figure, go.Figure]:
    ids = song_ids if song_ids else list(a.songs["song_id"].head(10))
    ids = ids[:10]
    lab = a.songs.set_index("song_id").loc[ids, "label"].tolist()
    return (
        lines_figure(a.song_year.loc[ids], lab, "Songs: yearly score"),
        lines_figure(a.song_cum.loc[ids], lab, "Songs: cumulative score"),
    )


def artist_line_figures(a: Analysis, artists: list[str] | None = None) -> tuple[go.Figure, go.Figure]:
    names = (artists if artists else list(a.artists["artist"].head(10)))[:10]
    return (
        lines_figure(a.artist_year.loc[names], names, "Artists: yearly score"),
        lines_figure(a.artist_cum.loc[names], names, "Artists: cumulative score"),
    )

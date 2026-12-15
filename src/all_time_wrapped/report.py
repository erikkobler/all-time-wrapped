"""Static HTML report for the command-line script (opens in the default browser)."""

from __future__ import annotations

import datetime as _dt
import html
from pathlib import Path

from . import config
from .params import Likert, describe_mapping
from .plots import artist_line_figures, distribution_figure, song_line_figures
from .scoring import AGGREGATIONS, ARTIST_YEAR_FORMULAS, SONG_YEAR_FORMULAS, Analysis

_CSS = """
body{font-family:-apple-system,Segoe UI,Arial,sans-serif;margin:24px auto;max-width:1200px;color:#191414}
h1{color:#1DB954} h2{margin-top:36px;border-bottom:2px solid #1DB954;padding-bottom:4px}
table{border-collapse:collapse;font-size:13px;width:100%} th,td{padding:4px 8px;border-bottom:1px solid #eee;text-align:left}
th{background:#1DB954;color:#fff;position:sticky;top:0} td.num{text-align:right;font-variant-numeric:tabular-nums}
.scroll{max-height:520px;overflow:auto} .muted{color:#666;font-size:13px} code{background:#f4f4f4;padding:1px 4px}
"""


def _dispersion_text(info: dict) -> str:
    base = f"Mean {info['mean']:.3f}, variance {info['variance']:.3f}."
    if info["dispersion_ratio"] is None:
        return base + " Too few songs appear in more than one year to compare with a Poisson distribution."
    return base + (
        f" A zero-truncated Poisson with the same mean would have variance {info['zt_poisson_variance']:.3f}"
        f" (ratio {info['dispersion_ratio']:.2f}; &gt; 1 = over-dispersed)."
    )


def _table(rows: list[list], headers: list[str], num_cols: set[int]) -> str:
    head = "".join(f"<th>{html.escape(h)}</th>" for h in headers)
    body = []
    for r in rows:
        cells = []
        for j, v in enumerate(r):
            txt = f"{v:,.1f}" if isinstance(v, float) else str(v)
            cls = ' class="num"' if j in num_cols else ""
            cells.append(f"<td{cls}>{html.escape(txt)}</td>")
        body.append("<tr>" + "".join(cells) + "</tr>")
    return f'<div class="scroll"><table><thead><tr>{head}</tr></thead><tbody>{"".join(body)}</tbody></table></div>'


def build_report(a: Analysis, likert: Likert, profile: str, song_ids=None, artists=None, path: Path | None = None) -> Path:
    config.ensure_dirs()
    path = path or config.REPORT_DIR / f"report-{profile}.html"
    p = a.params
    figs = [distribution_figure(a), *song_line_figures(a, song_ids), *artist_line_figures(a, artists)]
    fig_html = [f.to_html(full_html=False, include_plotlyjs=(True if i == 0 else False)) for i, f in enumerate(figs)]

    songs = a.songs.head(200)
    song_rows = [[r.rank, r.title, r.artist_str, round(float(r.total), 1), r.n_years, r.years, r.ranks] for r in songs.itertuples()]
    art = a.artists.head(100)
    art_rows = [[r.rank, r.artist, round(float(r.total), 1), r.n_songs, r.n_entries] for r in art.itertuples()]
    settings = f"""
    <ul>
      <li>Songs, yearly score: <code>{SONG_YEAR_FORMULAS[p.song_year_formula].label}</code> with base = {p.base:g}, p = {p.exponent_p:g}</li>
      <li>Songs, aggregation: <code>{AGGREGATIONS[p.song_agg_formula].label}</code> with d = {p.decay:.3f}</li>
      <li>Artists, yearly score: <code>{ARTIST_YEAR_FORMULAS[p.artist_year_formula].label}</code> with q = {p.artist_exp_q:g}</li>
      <li>Artists, aggregation: <code>{AGGREGATIONS[p.artist_agg_formula].label}</code> with d = {p.artist_decay:.3f}</li>
    </ul>
    <p class="muted">{'<br>'.join(html.escape(s) for s in describe_mapping(likert))}</p>"""
    info = a.frequency_info
    doc = f"""<!doctype html><html><head><meta charset="utf-8"><title>super-wrapped · {html.escape(profile)}</title>
<style>{_CSS}</style></head><body>
<h1>super-wrapped <small style="color:#888;font-size:15px">by erk</small></h1>
<p class="muted">Profile <b>{html.escape(profile)}</b> · {len(a.years)} years ({a.years[0]}–{a.years[-1]}) ·
{len(a.songs)} songs · {len(a.artists)} artists · created {_dt.datetime.now():%Y-%m-%d %H:%M}</p>
<h2>Settings</h2>{settings}
<h2>Top songs</h2>{_table(song_rows, ["Rank", "Title", "Artists", "Score", "Years", "In years", "Ranks"], {0, 3, 4})}
<h2>Top artists</h2>{_table(art_rows, ["Rank", "Artist", "Score", "Songs", "Entries"], {0, 2, 3, 4})}
<h2>Frequency distribution</h2>
<p class="muted">{_dispersion_text(info)}</p>
{fig_html[0]}
<h2>Songs over the years</h2>{fig_html[1]}{fig_html[2]}
<h2>Artists over the years</h2>{fig_html[3]}{fig_html[4]}
</body></html>"""
    path.write_text(doc, encoding="utf-8")
    return path

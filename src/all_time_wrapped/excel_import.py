"""Import listening data from the original Excel workbook (sheet 'Wrapped 2016-2026').

Expected columns: Jahr | Rang | Titel | Interpret(en) | Album | Spotify-Link.
Artists in that sheet are joined with ', ', so they are split on ', ' here.
"""

from __future__ import annotations

import warnings
from collections import defaultdict
from pathlib import Path

from openpyxl import load_workbook

from .models import Entry, WrappedPlaylist

UNAVAILABLE = "(nicht mehr verfügbar)"


def read_excel(path: str | Path, sheet: str | None = None) -> list[WrappedPlaylist]:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)  # data-validation extensions are irrelevant here
        wb = load_workbook(path, read_only=True, data_only=True)
    ws = wb[sheet] if sheet else wb.worksheets[0]
    by_year: dict[int, list[Entry]] = defaultdict(list)
    for row in ws.iter_rows(min_row=2, values_only=True):
        if not row or row[0] is None:
            continue
        year, rank, title, artists, album, link = (list(row) + [None] * 6)[:6]
        title = "" if (title is None or title == UNAVAILABLE) else str(title)
        track_id = str(link).rstrip("/").split("/")[-1] if link else ""
        by_year[int(year)].append(
            Entry(
                year=int(year),
                rank=int(rank),
                title=title,
                artists=[a for a in str(artists or "").split(", ") if a],
                album=str(album or ""),
                track_id=track_id,
            )
        )
    wb.close()
    return [
        WrappedPlaylist(year=y, playlist_id="excel-import", title=f"Wrapped {y} (Excel import)", expected_count=len(es), entries=es)
        for y, es in sorted(by_year.items())
    ]

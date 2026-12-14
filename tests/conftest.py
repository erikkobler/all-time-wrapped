import pytest

from all_time_wrapped.models import Entry


@pytest.fixture
def tiny_entries():
    """Two small Wrappeds. Song B (artists X and Y) appears in both years."""
    return [
        Entry(2020, 1, "A", ["X"], track_id="a" * 22),
        Entry(2020, 2, "B", ["X", "Y"], track_id="b" * 22),
        Entry(2021, 1, "B", ["X", "Y"], track_id="b" * 22),
        Entry(2021, 2, "C", ["Z"], track_id="c" * 22),
        Entry(2021, 3, "", [], track_id=""),  # removed from Spotify: keeps its rank, not scored
    ]

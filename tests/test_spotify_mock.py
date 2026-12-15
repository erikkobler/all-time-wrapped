"""End-to-end browser automation against the fake web player in ``mock_spotify.py``."""

import asyncio
import os

import pytest

from all_time_wrapped.pipeline import discover_wrappeds, publish_playlist, scrape_and_store
from all_time_wrapped.scoring import analyze
from all_time_wrapped.spotify import SpotifySession
from all_time_wrapped.storage import Storage

from mock_spotify import NEW_ID, WRAPPED, MockSpotify

CHANNEL = os.environ.get("ATW_TEST_BROWSER_CHANNEL") or None


async def _flow(tmp_path):
    mock = MockSpotify()
    session = SpotifySession(headless=True, channel=CHANNEL)
    try:
        await session.start()
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"no browser available: {exc}")
    await mock.install(session.context)
    storage = Storage(tmp_path / "t.sqlite3")
    try:
        await session.login(timeout_s=30)
        assert session.logged_in and session.display_name == "erk"

        found = await discover_wrappeds(session, None, years=[2019, 2020, 2021])
        by_year = {d.year: d for d in found}
        assert by_year[2019].playlist_id == WRAPPED[2019] and by_year[2019].verified
        assert by_year[2020].playlist_id == WRAPPED[2020]
        assert by_year[2021].playlist_id is None  # only a global chart exists

        pls = await scrape_and_store(session, storage, "me", [(d.year, d.playlist_id) for d in found if d.playlist_id])
        assert [len(p.entries) for p in pls] == [5, 5]
        assert pls[0].expected_count == 5
        entries = storage.load_entries("me")
        assert entries[0].title == "Song 2019-1" and entries[0].track_id.startswith("T2019")

        a = analyze(entries)
        result = await publish_playlist(session, storage, "me", a, delete_previous=["0OldPlaylistBBBBBBBBBBB"], n=4)
        assert result.playlist_id == NEW_ID
        assert mock.playlist_name == "all-time-wrapped"
        assert mock.private is True and result.private is True
        assert mock.added == list(a.top_tracks(4)["track_id"])
        assert mock.deleted == ["0OldPlaylistBBBBBBBBBBB"]
        assert storage.created_playlists("me")[0]["playlist_id"] == NEW_ID
    finally:
        await session.logout()
    assert mock.logged_out and not session.is_open


def test_full_flow_against_mock(tmp_path):
    asyncio.run(_flow(tmp_path))


def test_web_app_jobs_against_mock(tmp_path, monkeypatch):
    """The GUI's background jobs: login → discover → scrape → playlist (+ automatic sign-out)."""
    import time

    from fastapi.testclient import TestClient

    from all_time_wrapped.web import app as webapp

    from all_time_wrapped import config
    from all_time_wrapped.sharing import ShareClient

    from fake_supabase import FakeSupabase

    monkeypatch.setattr(config, "SHARE_URL", "https://proj.supabase.co")
    monkeypatch.setattr(config, "SHARE_KEY", "sb_publishable_abc")
    monkeypatch.setattr(config, "SHARE_CONTACT", "x@example.org")
    fake = FakeSupabase()
    st = webapp.AppState(Storage(tmp_path / "w.sqlite3"))
    st.share_client = lambda: ShareClient(config.SHARE_URL, config.SHARE_KEY, transport=fake.transport())
    st.session = SpotifySession(headless=True, channel=CHANNEL)
    mock = MockSpotify()

    async def prepare():
        await st.session.start()
        await mock.install(st.session.context)

    try:
        st.worker.run_sync(prepare(), timeout=60)
    except Exception as exc:  # noqa: BLE001
        st.worker.stop()
        pytest.skip(f"no browser available: {exc}")
    webapp.STATE = st

    def wait(c):
        for _ in range(240):
            job = c.get("/api/state").json()["job"]
            if job["status"] != "running":
                assert job["status"] == "done", job
                return
            time.sleep(0.5)
        raise AssertionError("job did not finish")

    try:
        with TestClient(webapp.app) as c:
            assert c.post("/api/spotify/login").status_code == 200
            wait(c)
            assert c.get("/api/state").json()["spotify"]["logged_in"] is True
            c.post("/api/discover")
            wait(c)
            disc = c.get("/api/state").json()["discovery"]
            sel = [{"year": d["year"], "playlist": d["playlist_id"]} for d in disc if d["playlist_id"]]
            assert len(sel) == 2
            assert c.post("/api/scrape", json={"selections": sel}).status_code == 400  # sharing question unanswered
            c.post("/api/scrape", json={"selections": sel, "share": True})
            wait(c)
            state_now = c.get("/api/state").json()
            assert len(state_now["stored"]) == 2
            assert state_now["sharing"]["uploaded"] == [2019, 2020]
            assert sorted(year for _, year in fake.entries) == [2019, 2020]
            assert "Shared with the project" in state_now["job"]["message"]
            assert c.post("/api/analysis", json={"source": "likert"}).json()["playlist_count"] == 10
            c.post("/api/playlist", json={"delete_previous": False})
            wait(c)
            s = c.get("/api/state").json()
            assert s["last_playlist"]["added"] == 10
            assert s["spotify"]["open"] is False  # signed out after creating the playlist
            assert mock.logged_out and mock.private and len(mock.added) == 10
    finally:
        st.worker.stop()
        webapp.STATE = None

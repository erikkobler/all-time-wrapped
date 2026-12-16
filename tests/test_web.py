"""Web app without Spotify: state, analysis, links, CSV."""

import pytest
from fastapi.testclient import TestClient

from all_time_wrapped.models import WrappedPlaylist
from all_time_wrapped.storage import Storage
from all_time_wrapped.web import app as webapp


@pytest.fixture
def client(tmp_path, tiny_entries):
    storage = Storage(tmp_path / "test.sqlite3")
    for y in (2020, 2021):
        storage.save_playlist("me", WrappedPlaylist(y, "p" * 22, f"Your Top Songs {y}", entries=[e for e in tiny_entries if e.year == y]))
    webapp.STATE = webapp.AppState(storage)
    with TestClient(webapp.app) as c:
        yield c
    webapp.STATE.worker.stop()
    webapp.STATE = None


def test_state(client):
    s = client.get("/api/state").json()
    assert s["profile"] == "me"
    assert [p["year"] for p in s["stored"]] == [2020, 2021]
    assert s["spotify"]["logged_in"] is False
    assert len(s["questions"]) == 3


def test_analysis_from_likert_and_params(client):
    r = client.post("/api/analysis", json={"likert": {"recency": 0, "top_focus": 0, "spread": 0}, "source": "likert"}).json()
    assert r["params"]["decay"] == 1.0 and r["params"]["exponent_p"] == 1.5 and r["params"]["artist_exp_q"] == 0.5
    assert r["songs"][0]["title"] == "B" and r["songs"][0]["total"] == pytest.approx(99**1.5 + 100**1.5)
    assert set(r["song_cum"]) == {str(s["id"]) for s in r["songs"]}
    # settings are saved and used as given with source=params
    r2 = client.post("/api/analysis", json={"params": {**r["params"], "song_year_formula": 2}, "source": "params"}).json()
    assert r2["songs"][0]["total"] == 2
    s = client.get("/api/state").json()
    assert s["params"]["song_year_formula"] == 2 and s["likert"]["recency"] == 0


def test_links_and_csv(client):
    links = client.get("/api/links.txt").text.split()
    assert links[0] == "https://open.spotify.com/track/" + "b" * 22
    csv_text = client.get("/api/data.csv").text
    assert csv_text.startswith("\ufeff")  # BOM for Excel on Windows
    assert csv_text.lstrip("\ufeff").splitlines()[0] == "year,rank,title,artists,album,track_url"


def test_spotify_actions_need_login(client):
    assert client.post("/api/discover").status_code == 400
    assert client.post("/api/playlist", json={}).status_code == 400
    assert client.get("/").status_code == 200


def test_params_source_is_remembered(client):
    client.post("/api/analysis", json={"likert": {"recency": 2, "top_focus": 0, "spread": 0}, "source": "likert"})
    assert client.get("/api/state").json()["params_source"] == "likert"
    p = client.get("/api/state").json()["params"]
    client.post("/api/analysis", json={"params": {**p, "decay": 0.5}, "source": "params"})
    s = client.get("/api/state").json()
    assert s["params_source"] == "params" and s["params"]["decay"] == 0.5


def test_sharing_state_and_withdraw(client, monkeypatch):
    from all_time_wrapped import config
    from all_time_wrapped.sharing import ShareClient, Sharer
    from all_time_wrapped.web import app as webapp

    from fake_supabase import FakeSupabase

    assert client.get("/api/state").json()["sharing"]["configured"] is False
    monkeypatch.setattr(config, "SHARE_URL", "https://proj.supabase.co")
    monkeypatch.setattr(config, "SHARE_KEY", "sb_publishable_abc")
    monkeypatch.setattr(config, "SHARE_CONTACT", "x@example.org")
    fake = FakeSupabase()
    webapp.STATE.share_client = lambda: ShareClient(config.SHARE_URL, config.SHARE_KEY, transport=fake.transport())
    s = client.get("/api/state").json()["sharing"]
    assert s["configured"] and not s["active"] and "x@example.org" in " ".join(s["consent"]["points"])
    assert client.post("/api/share/withdraw").status_code == 400
    st = webapp.STATE
    sharer = Sharer.consent(st.storage, "me", st.share_client())
    sharer.upload(st.storage.load_playlist("me", 2020))
    assert client.get("/api/state").json()["sharing"]["uploaded"] == [2020]
    fake.online = False
    assert client.post("/api/share/withdraw").status_code == 502  # nothing changed while offline
    assert client.get("/api/state").json()["sharing"]["active"] is True
    fake.online = True
    assert client.post("/api/share/withdraw").json()["ok"] is True
    assert fake.entries == {} and client.get("/api/state").json()["sharing"]["withdrawn_at"]


def test_pages_are_never_served_stale(client):
    from all_time_wrapped import __version__

    r = client.get("/")
    assert r.headers["cache-control"] == "no-cache"
    assert f'/static/app.js?v={__version__}' in r.text and f'/static/style.css?v={__version__}' in r.text
    assert client.get(f"/static/app.js?v={__version__}").headers["cache-control"] == "no-cache"
    assert client.get("/api/state").json()["version"] == __version__


def test_second_start_detects_older_running_version(monkeypatch, capsys):
    from all_time_wrapped import __version__
    from all_time_wrapped.web import app as webapp

    opened = []
    monkeypatch.setattr(webapp, "_port_in_use", lambda port: True)
    monkeypatch.setattr(webapp.webbrowser, "open", opened.append)
    monkeypatch.setattr(webapp, "_running_version", lambda url: None)  # 0.1.0/0.2.0 report no version
    assert webapp.serve(port=9999) == 1 and not opened
    assert "older version" in capsys.readouterr().out
    monkeypatch.setattr(webapp, "_running_version", lambda url: __version__)
    assert webapp.serve(port=9999) == 0 and opened == ["http://127.0.0.1:9999/"]

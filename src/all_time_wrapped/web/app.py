"""Local web app (GUI). Runs only on 127.0.0.1 — it is meant for the person at this computer.

The Spotify sign-in happens in a separate, visible browser window on Spotify's own page;
the web app only waits for it.
"""

from __future__ import annotations

import asyncio
import datetime as _dt
import io
import csv
import logging
import threading
import time
import webbrowser
from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .. import __version__, config
from ..models import parse_playlist_id
from ..params import QUESTIONS, Likert, ScoreParams, describe_mapping, likert_to_params
from ..pipeline import clean_playlist_name, compute, discover_wrappeds, find_existing, publish_playlist, scrape_and_store, track_links
from ..scoring import AGGREGATIONS, ARTIST_YEAR_FORMULAS, SONG_YEAR_FORMULAS, Analysis
from ..sharing import ShareClient, Sharer, consent_text
from ..sharing import status as share_status
from ..spotify import SpotifySession
from ..storage import Storage
from .worker import BrowserWorker

log = logging.getLogger(__name__)
STATIC = Path(__file__).parent / "static"
IDLE_LOGOUT_S = 30 * 60


@dataclass
class Job:
    name: str = ""
    status: str = "idle"  # idle | running | done | error
    done: int = 0
    total: int = 0
    message: str = ""
    error: str = ""
    started: float = 0.0
    log: list[str] = field(default_factory=list)


class AppState:
    def __init__(self, storage: Storage | None = None):
        self.storage = storage or Storage()
        self.worker = BrowserWorker()
        self.session = SpotifySession()
        profiles = self.storage.list_profiles()
        self.profile = profiles[0] if profiles else "me"
        self.storage.ensure_profile(self.profile)
        self.job = Job()
        self.discovery: list[dict] = []
        self.last_playlist: dict | None = None
        self.playlist_conflict: dict | None = None
        self.last_spotify_use = time.time()
        self.share_client: Callable[[], ShareClient] = ShareClient  # replaced in tests
        self._lock = threading.Lock()
        self.worker.submit(self._idle_watch())
        threading.Thread(target=self.retry_uploads, daemon=True).start()

    def retry_uploads(self) -> None:
        """Uploads that failed earlier (e.g. offline) are sent again in the background."""
        for profile in self.storage.list_profiles():
            if not config.sharing_configured():
                return
            sharer = Sharer.active(self.storage, profile, self.share_client())
            if sharer:
                try:
                    sharer.retry_pending()
                except Exception:  # noqa: BLE001
                    log.warning("Retrying uploads failed", exc_info=True)

    # ------------------------------------------------------------------ jobs
    def progress(self, done: int, total: int, msg: str) -> None:
        with self._lock:
            self.job.done, self.job.total, self.job.message = done, total, msg
            if msg and (not self.job.log or self.job.log[-1] != msg):
                self.job.log.append(msg)
                self.job.log = self.job.log[-50:]

    def start_job(self, name: str, factory: Callable[[], Awaitable[Any]], spotify: bool = True) -> None:
        with self._lock:
            if self.job.status == "running":
                raise HTTPException(409, f"'{self.job.name}' is still running.")
            self.job = Job(name=name, status="running", started=time.time(), message="Starting…")

        async def runner() -> None:
            try:
                await factory()
                with self._lock:
                    self.job.status = "done"
                    if not self.job.message or self.job.message == "Starting…":
                        self.job.message = "Done."
            except Exception as exc:  # noqa: BLE001 - report to the UI
                log.exception("Job %s failed", name)
                with self._lock:
                    self.job.status = "error"
                    self.job.error = str(exc) or exc.__class__.__name__
            finally:
                if spotify:
                    self.last_spotify_use = time.time()

        self.worker.submit(runner())

    async def _idle_watch(self) -> None:
        """Signs out of Spotify automatically when the session has not been used for a while."""
        while True:
            await asyncio.sleep(60)
            if self.session.is_open and self.job.status != "running" and time.time() - self.last_spotify_use > IDLE_LOGOUT_S:
                await self.session.logout()

    # -------------------------------------------------------------- analysis
    def settings(self) -> tuple[Likert, ScoreParams]:
        likert_d, params_d = self.storage.load_settings(self.profile)
        return Likert.from_dict(likert_d), ScoreParams.from_dict(params_d)


STATE: AppState | None = None


def state() -> AppState:
    assert STATE is not None
    return STATE


@asynccontextmanager
async def lifespan(app: FastAPI):  # noqa: ARG001
    global STATE
    if STATE is None:
        STATE = AppState()
    yield
    st = STATE
    if st and st.session.is_open:
        try:
            st.worker.run_sync(st.session.logout(), timeout=30)
        except Exception:  # noqa: BLE001
            pass


app = FastAPI(title=config.APP_NAME, lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC), name="static")
app.mount("/assets", StaticFiles(directory=Path(__file__).parent.parent / "assets"), name="assets")


# ---------------------------------------------------------------------- models
class ProfileIn(BaseModel):
    name: str


class Selection(BaseModel):
    year: int | None = None
    playlist: str


class ScrapeIn(BaseModel):
    selections: list[Selection]
    share: bool | None = None  # answer to the sharing request (required when sharing is set up)


class AnalysisIn(BaseModel):
    likert: dict | None = None
    params: dict | None = None
    source: str = "likert"  # "likert": numbers follow the answers · "params": use params as given


class PlaylistIn(BaseModel):
    name: str | None = None
    overwrite: bool = False  # True only after the user confirmed replacing a playlist with that name


# ---------------------------------------------------------------------- routes
NO_CACHE = {"Cache-Control": "no-cache"}  # always ask the app for the current version of the page


@app.middleware("http")
async def no_stale_pages(request, call_next):
    """After an update the browser must not keep showing the old page from its cache."""
    response = await call_next(request)
    if request.url.path == "/" or request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


@app.get("/")
def index() -> HTMLResponse:
    page = (STATIC / "index.html").read_text(encoding="utf-8")
    for asset in ("/static/app.js", "/static/style.css"):
        page = page.replace(f'"{asset}"', f'"{asset}?v={__version__}"')
    return HTMLResponse(page, headers=NO_CACHE)


@app.get("/plotly.min.js")
def plotly_js() -> PlainTextResponse:
    """Served from the installed plotly package, so the app also works offline."""
    from plotly.offline import get_plotlyjs

    return PlainTextResponse(get_plotlyjs(), media_type="application/javascript", headers={"Cache-Control": "max-age=86400"})


@app.get("/api/state")
def get_state() -> dict:
    st = state()
    pls = st.storage.load_playlists(st.profile)
    likert, params = st.settings()
    params_source = (st.storage.load_settings(st.profile)[1] or {}).get("source", "likert")
    with st._lock:
        job = asdict(st.job)
    return {
        "version": __version__,
        "profile": st.profile,
        "profiles": st.storage.list_profiles(),
        "spotify": {"open": st.session.is_open, "logged_in": st.session.logged_in and st.session.is_open, "display_name": st.session.display_name},
        "stored": pls,
        "created_playlists": st.storage.created_playlists(st.profile),
        "discovery": st.discovery,
        "job": job,
        "last_playlist": st.last_playlist,
        "playlist_conflict": st.playlist_conflict,
        "likert": likert.to_dict(),
        "params": params.to_dict(),
        "params_source": params_source,
        "questions": QUESTIONS,
        "years_expected": config.wrapped_years(),
        "playlist_name": config.PLAYLIST_NAME,
        "top_n": config.TOP_N,
        "data_path": str(st.storage.path),
        "sharing": {**share_status(st.storage, st.profile), "consent": consent_text() if config.sharing_configured() else None},
    }


@app.post("/api/profile")
def set_profile(body: ProfileIn) -> dict:
    name = body.name.strip()
    if not name:
        raise HTTPException(400, "Empty profile name.")
    st = state()
    st.profile = name
    st.storage.ensure_profile(name)
    st.discovery = []
    return {"ok": True}


@app.post("/api/spotify/login")
def spotify_login() -> dict:
    st = state()

    async def job() -> None:
        st.progress(0, 1, "Sign in to Spotify in the browser window that just opened…")
        await st.session.login()
        st.storage.set_display_name(st.profile, st.session.display_name)
        st.progress(1, 1, "Signed in to Spotify.")

    st.start_job("login", job)
    return {"ok": True}


@app.post("/api/spotify/logout")
def spotify_logout() -> dict:
    st = state()

    async def job() -> None:
        await st.session.logout()
        st.progress(1, 1, "Signed out of Spotify.")

    st.start_job("logout", job)
    return {"ok": True}


def _require_spotify(st: AppState) -> None:
    if not (st.session.is_open and st.session.logged_in):
        raise HTTPException(400, "Please sign in to Spotify first.")


@app.post("/api/discover")
def discover() -> dict:
    st = state()
    _require_spotify(st)

    async def job() -> None:
        found = await discover_wrappeds(st.session, progress=st.progress)
        st.discovery = [d.to_dict() for d in found]
        n = sum(1 for d in found if d.playlist_id)
        st.progress(1, 1, f"Found {n} of {len(found)} years. Check the list below.")

    st.start_job("discover", job)
    return {"ok": True}


@app.post("/api/scrape")
def scrape(body: ScrapeIn) -> dict:
    st = state()
    _require_spotify(st)
    selections: list[tuple[int | None, str]] = []
    for s in body.selections:
        pid = parse_playlist_id(s.playlist)
        if not pid:
            raise HTTPException(400, f"Not a playlist link: {s.playlist}")
        selections.append((s.year, pid))
    if not selections:
        raise HTTPException(400, "Nothing selected.")
    if config.sharing_configured() and body.share is None:
        raise HTTPException(400, "Please answer the sharing request first.")
    share = bool(body.share) and config.sharing_configured()

    async def job() -> None:
        sharer = await asyncio.to_thread(Sharer.consent, st.storage, st.profile, st.share_client()) if share else None
        pls = await scrape_and_store(st.session, st.storage, st.profile, selections, progress=st.progress, sharer=sharer)
        note = ""
        if sharer:
            pending = share_status(st.storage, st.profile)["pending"]
            note = " Shared with the project." if not pending else f" Sharing of {', '.join(map(str, pending))} failed and will be retried."
        st.progress(len(pls), len(pls), f"Saved {sum(len(p.entries) for p in pls)} songs from {len(pls)} Wrappeds.{note}")

    st.start_job("scrape", job)
    return {"ok": True}


def _analysis_json(a: Analysis, likert: Likert) -> dict:
    songs = a.songs
    return {
        "years": a.years,
        "params": a.params.to_dict(),
        "likert": likert.to_dict(),
        "mapping": describe_mapping(likert),
        "formulas": {
            "song_year": {k: f"{f.label} — {f.description}" for k, f in SONG_YEAR_FORMULAS.items()},
            "aggregation": {k: f"{f.label} — {f.description}" for k, f in AGGREGATIONS.items()},
            "artist_year": {k: f"{f.label} — {f.description}" for k, f in ARTIST_YEAR_FORMULAS.items()},
        },
        "songs": [
            {
                "id": int(r.song_id), "rank": int(r.rank), "title": r.title, "artists": r.artist_str,
                "total": round(float(r.total), 3), "n_years": int(r.n_years), "years": r.years, "ranks": r.ranks,
                "label": r.label, "track_id": r.track_id,
            }
            for r in songs.itertuples()
        ],
        "artists": [
            {"name": r.artist, "rank": int(r.rank), "total": round(float(r.total), 3), "n_songs": int(r.n_songs), "n_entries": int(r.n_entries)}
            for r in a.artists.itertuples()
        ],
        "song_year": {int(i): [round(float(v), 3) for v in row] for i, row in zip(a.song_year.index, a.song_year.values)},
        "song_cum": {int(i): [round(float(v), 3) for v in row] for i, row in zip(a.song_cum.index, a.song_cum.values)},
        "artist_year": {str(i): [round(float(v), 3) for v in row] for i, row in zip(a.artist_year.index, a.artist_year.values)},
        "artist_cum": {str(i): [round(float(v), 3) for v in row] for i, row in zip(a.artist_cum.index, a.artist_cum.values)},
        "frequency": {c: a.frequency[c].round(4).tolist() for c in a.frequency.columns},
        "frequency_info": a.frequency_info,
        "playlist_count": int(len(a.top_tracks(config.TOP_N))),
    }


@app.post("/api/analysis")
def analysis(body: AnalysisIn) -> JSONResponse:
    st = state()
    saved_likert, saved_params = st.settings()
    likert = Likert.from_dict(body.likert) if body.likert else saved_likert
    params = ScoreParams.from_dict(body.params) if body.params else saved_params
    if body.source == "likert":
        params = likert_to_params(likert, params)
    try:
        a = compute(st.storage, st.profile, params)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    # remember whether d, p, q came from the answers or were set by hand ("advanced")
    st.storage.save_settings(st.profile, likert.to_dict(), {**params.to_dict(), "source": body.source})
    return JSONResponse(_analysis_json(a, likert))


@app.post("/api/playlist")
def create_playlist(body: PlaylistIn) -> dict:
    st = state()
    _require_spotify(st)
    try:
        name = clean_playlist_name(body.name)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    likert, params = st.settings()
    a = compute(st.storage, st.profile, params)
    st.playlist_conflict = None

    async def job() -> None:
        created = False
        try:
            st.progress(0, 1, f"Checking whether you already have a playlist called “{name}”")
            existing = await find_existing(st.session, st.storage, st.profile, name)
            if existing and not body.overwrite:
                st.playlist_conflict = {"name": name, "count": len(existing)}
                st.progress(1, 1, f"You already have a playlist called “{name}”.")
                return  # stay signed in: the user decides whether to overwrite
            sharer = Sharer.active(st.storage, st.profile, st.share_client()) if config.sharing_configured() else None
            result = await publish_playlist(
                st.session, st.storage, st.profile, a, name=name, replace=existing,
                progress=st.progress, sharer=sharer, likert=likert,
            )
            created = True
            st.last_playlist = {
                "url": result.url, "name": name, "added": result.added, "failed": len(result.failed),
                "private": result.private, "cover": result.cover, "replaced": len(existing),
                "settings_shared": result.settings_shared, "at": _dt.datetime.now().isoformat(timespec="seconds"),
            }
            st.progress(result.added, result.added, f"Playlist “{name}” ready with {result.added} songs.")
        finally:
            if created or st.playlist_conflict is None:
                await st.session.logout()  # done with Spotify: sign out right away

    st.start_job("playlist", job)
    return {"ok": True}


@app.post("/api/share/withdraw")
def share_withdraw() -> dict:
    st = state()
    sharer = Sharer.active(st.storage, st.profile, st.share_client()) if config.sharing_configured() else None
    if sharer is None:
        raise HTTPException(400, "Nothing is shared for this profile.")
    try:
        sharer.withdraw()
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(502, f"Could not reach the project database, nothing was changed. Please try again later. ({exc})") from exc
    return {"ok": True}


@app.get("/api/links.txt")
def links() -> PlainTextResponse:
    st = state()
    _, params = st.settings()
    a = compute(st.storage, st.profile, params)
    return PlainTextResponse("\n".join(track_links(a)) + "\n")


@app.get("/api/data.csv")
def data_csv() -> PlainTextResponse:
    st = state()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["year", "rank", "title", "artists", "album", "track_url"])
    for e in st.storage.load_entries(st.profile):
        w.writerow([e.year, e.rank, e.title, ", ".join(e.artists), e.album, f"https://open.spotify.com/track/{e.track_id}" if e.track_id else ""])
    return PlainTextResponse("\ufeff" + buf.getvalue(), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="all-time-wrapped-{st.profile}.csv"'})


def _port_in_use(port: int) -> bool:
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        return sock.connect_ex((config.WEB_HOST, port)) == 0


def _running_version(url: str) -> str | None:
    import json
    import urllib.request

    try:
        with urllib.request.urlopen(url + "api/state", timeout=3) as r:
            return json.load(r).get("version")
    except Exception:  # noqa: BLE001
        return None


def serve(port: int = config.WEB_PORT, open_browser: bool = True) -> int:
    import uvicorn

    url = f"http://{config.WEB_HOST}:{port}/"
    if _port_in_use(port):
        running = _running_version(url)
        if running != __version__:
            print(
                f"An older version of {config.APP_NAME} ({running or 'before 0.2.1'}) is still running.\n"
                "Close the window in which it runs (or restart the computer), then start it again."
            )
            return 1
        # already running (e.g. the desktop shortcut was double-clicked twice): just show it
        print(f"{config.APP_NAME} is already running at {url}")
        if open_browser:
            webbrowser.open(url)
        return 0
    if open_browser:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    print(f"{config.APP_NAME} {config.APP_SUBTITLE} is running at {url}")
    print("Keep this window open while you use the app. Close it (or press Ctrl+C) to stop.")
    uvicorn.run(app, host=config.WEB_HOST, port=port, log_level="warning")
    return 0

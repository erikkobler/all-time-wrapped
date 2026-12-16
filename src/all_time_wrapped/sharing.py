"""Optional sharing of Wrapped data with the project database (Supabase).

* Asked every time the user reads Wrapped playlists; declining changes nothing else.
* With consent, each playlist is uploaded right after it has been read – during the reading,
  not afterwards – and failed uploads are retried later.
* The upload is pseudonymous: a random participant id and a secret token created on this
  computer. Nothing that identifies the person (Spotify login, name, e-mail) is sent.
* Withdrawing deletes everything sent under that id (``withdraw``).

The server side is ``supabase/setup.sql``.
"""

from __future__ import annotations

import logging
import secrets
import uuid
from dataclasses import dataclass

import httpx

from . import __version__, config
from .models import WrappedPlaylist
from .storage import Storage

log = logging.getLogger(__name__)

CONSENT_VERSION = "2026-12-16"  # changing the text below needs a new version: everyone is asked again


def consent_text() -> dict:
    """The consent request shown before reading (web app and command line)."""
    owner, contact = config.SHARE_OWNER, config.SHARE_CONTACT
    return {
        "version": CONSENT_VERSION,
        "title": "Share your Wrapped data for research?",
        "intro": (
            f"{config.APP_NAME} is a private, non-commercial project by {owner}. If you agree, the Wrapped playlists "
            "you are about to read are also sent to the project's database while they are being read. They are used "
            f"only for {owner}'s research projects, for example on how music taste develops over the years."
        ),
        "points": [
            "What is sent: for each year, the rank, title, artists, album and Spotify track ID of each song; "
            f"when you create a playlist with {config.APP_NAME}, the weights and formulas you chose, with date and time; "
            "and the date of your consent.",
            "Pseudonymised: everything is stored only under a random ID created on this computer – never with your name, "
            "e-mail address or Spotify account. Nobody in the project can tell from the data who you are. Your Spotify "
            "login and anything else from your computer are never sent.",
            f"Where: a database run for the project by the service provider Supabase on servers in the EU (Frankfurt). "
            f"It is not public; only {owner} can see the data. Results are only ever published in summarised form that "
            "does not show individual lists.",
            f"How long: {config.SHARE_RETENTION}.",
            f"Sharing is voluntary: {config.APP_NAME} works exactly the same if you do not share. You can withdraw at any "
            "time with the button “Withdraw and delete my shared data” – everything sent under your random ID is then deleted.",
            f"Legal basis: your consent (Art. 6(1)(a) GDPR). You have the right to access and delete your data and to "
            f"lodge a complaint with a data protection authority (in Austria: the Datenschutzbehörde). Contact: {contact}.",
        ],
        "accept": "Share and read",
        "decline": "Read without sharing",
    }


class ShareClient:
    """Calls the three functions of supabase/setup.sql through Supabase's REST interface."""

    def __init__(self, url: str = "", key: str = "", transport: httpx.BaseTransport | None = None):
        url = (url or config.SHARE_URL).rstrip("/")
        if url.endswith("/rest/v1"):  # accept the REST endpoint as well as the project URL
            url = url[: -len("/rest/v1")]
        key = key or config.SHARE_KEY
        headers = {"apikey": key, "Content-Type": "application/json"}
        if not key.startswith("sb_"):  # legacy anon JWT keys also go into Authorization
            headers["Authorization"] = f"Bearer {key}"
        self._http = httpx.Client(base_url=url.rstrip("/") + "/rest/v1", headers=headers, timeout=30, transport=transport)

    def _rpc(self, name: str, payload: dict):
        r = self._http.post(f"/rpc/{name}", json=payload)
        r.raise_for_status()
        return r.json() if r.content else None

    def register(self, participant_id: str, token: str) -> bool:
        return bool(self._rpc("register_participant", {
            "p_id": participant_id, "p_token": token, "p_consent_version": CONSENT_VERSION, "p_app_version": __version__,
        }))

    def submit(self, participant_id: str, token: str, playlist: WrappedPlaylist) -> int:
        entries = [
            {"rank": e.rank, "title": e.title, "artists": e.artists, "album": e.album, "track_id": e.track_id}
            for e in playlist.entries
        ]
        return int(self._rpc("submit_playlist", {"p_id": participant_id, "p_token": token, "p_year": playlist.year, "p_entries": entries}))

    def submit_settings(self, participant_id: str, token: str, settings: dict) -> bool:
        return bool(self._rpc("submit_settings", {"p_id": participant_id, "p_token": token, "p_settings": settings}))

    def withdraw(self, participant_id: str, token: str) -> bool:
        return bool(self._rpc("withdraw_participant", {"p_id": participant_id, "p_token": token}))

    def check(self) -> list[tuple[bool, str]]:
        """Checks the project without writing anything: reachable, key valid, setup.sql run, tables closed."""
        out: list[tuple[bool, str]] = []
        try:
            r = self._http.post("/rpc/submit_playlist", json={
                "p_id": "00000000-0000-4000-8000-000000000000", "p_token": "check", "p_year": 2020, "p_entries": [],
            })
        except httpx.HTTPError as exc:
            return [(False, f"Project not reachable: {exc}")]
        body = r.text
        if r.status_code == 400 and "unknown participant" in body:
            out.append((True, "Project reachable, key accepted, functions from setup.sql installed"))
        elif r.status_code in (401, 403) and "function" not in body:
            out.append((False, f"Key not accepted (HTTP {r.status_code}): {body[:200]}"))
        elif r.status_code == 404 or "Could not find the function" in body:
            out.append((False, "Functions missing: run supabase/setup.sql in the SQL Editor"))
        else:
            out.append((False, f"Unexpected answer (HTTP {r.status_code}): {body[:200]}"))
        r = self._http.post("/rpc/submit_settings", json={
            "p_id": "00000000-0000-4000-8000-000000000000", "p_token": "check", "p_settings": {},
        })
        if r.status_code == 400 and "unknown participant" in r.text:
            out.append((True, "Function for weights and formulas installed (0.3)"))
        else:
            out.append((False, "Function submit_settings missing: run the current supabase/setup.sql again"))
        r = self._http.get("/wrapped_entries", params={"select": "*", "limit": "1"})
        if r.status_code == 200:
            out.append((False, "DANGER: the table can be read with the public key – run supabase/setup.sql again"))
        elif r.status_code in (401, 403) or "permission denied" in r.text:
            out.append((True, "Tables closed: the public key cannot read any data"))
        elif r.status_code == 404:
            out.append((False, "Table wrapped_entries missing: run supabase/setup.sql in the SQL Editor"))
        else:
            out.append((False, f"Unexpected answer when reading the table (HTTP {r.status_code}): {r.text[:200]}"))
        return out


@dataclass
class Sharer:
    """Sharing for one local profile, bound to the consent just given."""

    storage: Storage
    profile: str
    client: ShareClient

    @classmethod
    def consent(cls, storage: Storage, profile: str, client: ShareClient | None = None) -> "Sharer":
        """Records the consent (reusing the profile's random id unless it was withdrawn) and registers it."""
        current = storage.get_sharing(profile)
        if current and not current["withdrawn_at"]:
            pid, token = current["participant_id"], current["token"]
        else:
            pid, token = str(uuid.uuid4()), secrets.token_urlsafe(32)
        storage.set_sharing(profile, pid, token, CONSENT_VERSION)
        sharer = cls(storage, profile, client or ShareClient())
        try:
            sharer.client.register(pid, token)
        except Exception as exc:  # noqa: BLE001 - offline: registered again before the next upload
            log.warning("Registering for sharing failed (will retry): %s", exc)
        return sharer

    @classmethod
    def active(cls, storage: Storage, profile: str, client: ShareClient | None = None) -> "Sharer | None":
        current = storage.get_sharing(profile)
        if not (config.sharing_configured() or client) or not current or current["withdrawn_at"]:
            return None
        return cls(storage, profile, client or ShareClient())

    @property
    def _ids(self) -> tuple[str, str]:
        s = self.storage.get_sharing(self.profile)
        assert s is not None
        return s["participant_id"], s["token"]

    def upload(self, playlist: WrappedPlaylist) -> bool:
        """Sends one year right away; on failure it stays 'pending' and is retried later."""
        self.storage.set_upload_state(self.profile, playlist.year, "pending")
        pid, token = self._ids
        try:
            try:
                self.client.submit(pid, token, playlist)
            except httpx.HTTPStatusError:
                self.client.register(pid, token)  # e.g. registration failed earlier while offline
                self.client.submit(pid, token, playlist)
        except Exception as exc:  # noqa: BLE001
            log.warning("Upload of %s failed (will retry): %s", playlist.year, exc)
            return False
        self.storage.set_upload_state(self.profile, playlist.year, "done")
        return True

    def retry_pending(self) -> int:
        done = 0
        for year, state in self.storage.upload_states(self.profile).items():
            if state == "pending":
                pl = self.storage.load_playlist(self.profile, year)
                if pl and self.upload(pl):
                    done += 1
        return done

    def share_settings(self, settings: dict) -> bool:
        """Sends the weights and formulas used for a playlist – only under the current consent text."""
        current = self.storage.get_sharing(self.profile)
        if not current or current["withdrawn_at"] or current["consent_version"] != CONSENT_VERSION:
            return False
        pid, token = self._ids
        try:
            return self.client.submit_settings(pid, token, settings)
        except Exception as exc:  # noqa: BLE001 - e.g. setup.sql of 0.3 not run yet
            log.warning("Sharing the settings failed: %s", exc)
            return False

    def withdraw(self) -> bool:
        pid, token = self._ids
        ok = self.client.withdraw(pid, token)
        self.storage.mark_withdrawn(self.profile)
        return ok


def status(storage: Storage, profile: str) -> dict:
    s = storage.get_sharing(profile)
    states = storage.upload_states(profile)
    return {
        "configured": config.sharing_configured(),
        "active": bool(s and not s["withdrawn_at"]),
        "participant_id": s["participant_id"] if s and not s["withdrawn_at"] else None,
        "consented_at": s["consented_at"] if s else None,
        "withdrawn_at": s["withdrawn_at"] if s else None,
        "uploaded": sorted(y for y, st in states.items() if st == "done"),
        "pending": sorted(y for y, st in states.items() if st == "pending"),
    }

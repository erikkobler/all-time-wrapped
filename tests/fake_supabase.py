"""In-memory stand-in for the three Supabase functions of supabase/setup.sql (same rules)."""

import hashlib
import json

import httpx


class FakeSupabase:
    def __init__(self) -> None:
        self.participants: dict[str, dict] = {}
        self.entries: dict[tuple[str, int], list[dict]] = {}
        self.settings: list[tuple[str, dict]] = []
        self.online = True
        self.calls: list[tuple[str, dict, dict]] = []

    @staticmethod
    def _hash(token: str) -> str:
        return hashlib.sha256(token.encode()).hexdigest()

    def _ok(self, pid: str, token: str) -> bool:
        p = self.participants.get(pid)
        return bool(p) and p["token_hash"] == self._hash(token)

    def handler(self, request: httpx.Request) -> httpx.Response:
        if not self.online:
            raise httpx.ConnectError("offline", request=request)
        name = request.url.path.rsplit("/", 1)[-1]
        body = json.loads(request.content or b"{}")
        self.calls.append((name, body, dict(request.headers)))
        if name == "register_participant":
            pid, tok = body["p_id"], body["p_token"]
            if pid not in self.participants:
                self.participants[pid] = {"token_hash": self._hash(tok), "consent_version": body["p_consent_version"]}
            return httpx.Response(200, json=self._ok(pid, tok))
        if name == "submit_playlist":
            if not self._ok(body["p_id"], body["p_token"]):
                return httpx.Response(400, json={"message": "unknown participant"})
            self.entries[(body["p_id"], body["p_year"])] = body["p_entries"]
            return httpx.Response(200, json=len(body["p_entries"]))
        if name == "submit_settings":
            if not self._ok(body["p_id"], body["p_token"]):
                return httpx.Response(400, json={"message": "unknown participant"})
            self.settings.append((body["p_id"], body["p_settings"]))
            return httpx.Response(200, json=True)
        if name == "withdraw_participant":
            pid = body["p_id"]
            if not self._ok(pid, body["p_token"]):
                return httpx.Response(200, json=False)
            del self.participants[pid]
            self.settings = [x for x in self.settings if x[0] != pid]
            for k in [k for k in self.entries if k[0] == pid]:
                del self.entries[k]
            return httpx.Response(200, json=True)
        return httpx.Response(404)

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handler)

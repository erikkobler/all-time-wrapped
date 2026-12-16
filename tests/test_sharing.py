import pytest

from all_time_wrapped import config
from all_time_wrapped.models import Entry, WrappedPlaylist
from all_time_wrapped.sharing import CONSENT_VERSION, ShareClient, Sharer, consent_text, status
from all_time_wrapped.storage import Storage

from fake_supabase import FakeSupabase


def _pl(year, n=3):
    return WrappedPlaylist(year, "p" * 22, f"Your Top Songs {year}", n, [Entry(year, i, f"S{i}", ["A", "B"], "Al", "t" * 22) for i in range(1, n + 1)])


@pytest.fixture
def env(tmp_path):
    fake = FakeSupabase()
    storage = Storage(tmp_path / "s.sqlite3")
    client = ShareClient("https://proj.supabase.co", "sb_publishable_abc", transport=fake.transport())
    return fake, storage, client


def test_publishable_key_goes_only_into_apikey_header(env):
    fake, storage, client = env
    Sharer.consent(storage, "me", client)
    headers = fake.calls[0][2]
    assert headers["apikey"] == "sb_publishable_abc" and "authorization" not in headers
    legacy = ShareClient("https://proj.supabase.co", "eyJhbGciOi.legacy", transport=fake.transport())
    legacy.register("00000000-0000-0000-0000-000000000001", "x" * 43)
    assert fake.calls[-1][2]["authorization"] == "Bearer eyJhbGciOi.legacy"


def test_consent_upload_and_status(env):
    fake, storage, client = env
    for pl in (_pl(2019), _pl(2020)):
        storage.save_playlist("me", pl)
    sharer = Sharer.consent(storage, "me", client)
    assert sharer.upload(_pl(2019)) and sharer.upload(_pl(2020))
    pid = storage.get_sharing("me")["participant_id"]
    assert fake.participants[pid]["consent_version"] == CONSENT_VERSION
    assert [e["title"] for e in fake.entries[(pid, 2019)]] == ["S1", "S2", "S3"]
    assert fake.entries[(pid, 2019)][0]["artists"] == ["A", "B"]
    st = status(storage, "me")
    assert st["active"] and st["uploaded"] == [2019, 2020] and st["pending"] == []
    # nothing identifying is sent
    sent = str(fake.calls)
    assert "Your Top Songs" not in sent and "p" * 22 not in sent


def test_offline_upload_is_retried(env):
    fake, storage, client = env
    pl = _pl(2021)
    storage.save_playlist("me", pl)
    fake.online = False
    sharer = Sharer.consent(storage, "me", client)  # registration fails quietly while offline
    assert sharer.upload(pl) is False
    assert status(storage, "me")["pending"] == [2021]
    fake.online = True
    assert sharer.retry_pending() == 1  # re-registers, then uploads
    assert status(storage, "me")["uploaded"] == [2021]


def test_withdraw_deletes_everything_and_next_consent_gets_new_id(env):
    fake, storage, client = env
    storage.save_playlist("me", _pl(2022))
    sharer = Sharer.consent(storage, "me", client)
    sharer.upload(_pl(2022))
    old = storage.get_sharing("me")["participant_id"]
    assert sharer.withdraw()
    assert fake.participants == {} and fake.entries == {}
    st = status(storage, "me")
    assert not st["active"] and st["withdrawn_at"] and st["uploaded"] == []
    assert Sharer.active(storage, "me", client) is None
    Sharer.consent(storage, "me", client)
    assert storage.get_sharing("me")["participant_id"] != old


def test_withdraw_keeps_local_state_when_server_unreachable(env):
    fake, storage, client = env
    sharer = Sharer.consent(storage, "me", client)
    fake.online = False
    with pytest.raises(Exception):
        sharer.withdraw()
    assert status(storage, "me")["active"]  # not marked as withdrawn: the data is still on the server


def test_consent_text_names_owner_contact_and_rights(monkeypatch):
    monkeypatch.setattr(config, "SHARE_CONTACT", "someone@example.org")
    text = " ".join(consent_text()["points"])
    assert "someone@example.org" in text and "Erik Kobler" in text
    assert "voluntary" in text and "Art. 6(1)(a) GDPR" in text and "Datenschutzbehörde" in text
    assert "Pseudonymised" in text and "weights and formulas" in text
    assert "research projects" in consent_text()["intro"]


def test_sharing_is_off_until_configured(monkeypatch):
    monkeypatch.setattr(config, "SHARE_URL", "")
    assert not config.sharing_configured()
    monkeypatch.setattr(config, "SHARE_URL", "https://proj.supabase.co")
    monkeypatch.setattr(config, "SHARE_KEY", "sb_publishable_abc")
    monkeypatch.setattr(config, "SHARE_CONTACT", "x@example.org")
    assert config.sharing_configured()


def _client_answering(status_rpc, body_rpc, status_table, body_table):
    import httpx

    def handler(request):
        if "/rpc/" in request.url.path:
            return httpx.Response(status_rpc, text=body_rpc)
        return httpx.Response(status_table, text=body_table)

    return ShareClient("https://proj.supabase.co/rest/v1/", "sb_publishable_abc", transport=httpx.MockTransport(handler))


def test_check_reports_a_correct_setup():
    ok = _client_answering(400, '{"code":"P0001","message":"unknown participant"}', 401, '{"message":"permission denied for table wrapped_entries"}')
    results = ok.check()
    assert len(results) == 3 and all(flag for flag, _ in results)


def test_check_finds_missing_setup_and_open_tables():
    missing = _client_answering(404, '{"message":"Could not find the function public.submit_playlist"}', 404, "")
    assert [flag for flag, _ in missing.check()] == [False, False, False]
    open_table = _client_answering(400, "unknown participant", 200, "[]")
    assert "DANGER" in open_table.check()[2][1]


def test_rest_endpoint_url_is_accepted():
    client = ShareClient("https://proj.supabase.co/rest/v1/", "sb_publishable_abc")
    assert str(client._http.base_url).rstrip("/") == "https://proj.supabase.co/rest/v1"


def test_settings_are_shared_only_under_the_current_consent(env):
    from all_time_wrapped import sharing as sh

    fake, storage, client = env
    sharer = Sharer.consent(storage, "me", client)
    assert sharer.share_settings({"params": {"decay": 0.9}}) is True
    assert fake.settings[-1][1] == {"params": {"decay": 0.9}}
    # someone who agreed to an older text is not covered for this
    pid = storage.get_sharing("me")["participant_id"]
    storage.set_sharing("me", pid, storage.get_sharing("me")["token"], "2026-12-15")
    assert sharer.share_settings({"x": 1}) is False and len(fake.settings) == 1
    assert sh.CONSENT_VERSION != "2026-12-15"
    # withdrawal deletes them too
    storage.set_sharing("me", pid, storage.get_sharing("me")["token"], sh.CONSENT_VERSION)
    sharer.withdraw()
    assert fake.settings == []

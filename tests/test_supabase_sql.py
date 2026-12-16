"""Runs supabase/setup.sql in a real (embedded) Postgres with Supabase-like roles."""

import json
import uuid
from pathlib import Path

import pytest

pgserver = pytest.importorskip("pgserver")
psycopg = pytest.importorskip("psycopg")

SQL = (Path(__file__).parent.parent / "supabase" / "setup.sql").read_text()


@pytest.fixture(scope="module")
def conn(tmp_path_factory):
    try:
        srv = pgserver.get_server(str(tmp_path_factory.mktemp("pg")), cleanup_mode="stop")
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"embedded Postgres not available: {exc}")
    c = psycopg.connect(srv.get_uri(), autocommit=True)
    for role in ("anon", "authenticated"):
        c.execute(f"do $$ begin create role {role} nologin; exception when duplicate_object then null; end $$")
    c.execute("grant usage, create on schema public to anon, authenticated")  # like Supabase's defaults
    c.execute(SQL)
    c.execute("set role anon")
    yield c
    c.close()


def test_public_role_cannot_touch_tables(conn):
    for sql in ("select * from wrapped_entries", "select * from participants"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute(sql)


def test_register_submit_replace_withdraw(conn):
    pid, tok = str(uuid.uuid4()), "t" * 43
    assert conn.execute("select register_participant(%s,%s,%s,%s)", (pid, tok, "v", "0.2.0")).fetchone()[0]
    rows = [{"rank": i, "title": f"S{i}", "artists": ["A"], "album": "X", "track_id": "id"} for i in range(1, 101)]
    assert conn.execute("select submit_playlist(%s,%s,2019,%s::jsonb)", (pid, tok, json.dumps(rows))).fetchone()[0] == 100
    assert conn.execute("select submit_playlist(%s,%s,2019,%s::jsonb)", (pid, tok, json.dumps(rows[:10]))).fetchone()[0] == 10
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute("select submit_playlist(%s,%s,2020,%s::jsonb)", (pid, "w" * 43, json.dumps(rows)))
    assert conn.execute("select register_participant(%s,%s,%s,%s)", (pid, "w" * 43, "v", "x")).fetchone()[0] is False
    assert conn.execute("select withdraw_participant(%s,%s)", (pid, "w" * 43)).fetchone()[0] is False
    assert conn.execute("select withdraw_participant(%s,%s)", (pid, tok)).fetchone()[0] is True
    conn.execute("reset role")
    assert conn.execute("select count(*) from wrapped_entries").fetchone()[0] == 0
    conn.execute("set role anon")


def test_settings_snapshots(conn):
    pid, tok = str(uuid.uuid4()), "s" * 43
    conn.execute("select register_participant(%s,%s,%s,%s)", (pid, tok, "v", "0.3.0"))
    settings = {"params": {"decay": 0.9, "exponent_p": 1.5}, "positions": {"time": 0.55}}
    assert conn.execute("select submit_settings(%s,%s,%s::jsonb)", (pid, tok, json.dumps(settings))).fetchone()[0] is True
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute("select submit_settings(%s,%s,%s::jsonb)", (pid, "w" * 43, json.dumps(settings)))
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute("select * from settings_snapshots")
    conn.execute("reset role")
    assert conn.execute("select count(*) from settings_snapshots where participant_id = %s", (pid,)).fetchone()[0] == 1
    conn.execute("set role anon")
    conn.execute("select withdraw_participant(%s,%s)", (pid, tok))
    conn.execute("reset role")
    assert conn.execute("select count(*) from settings_snapshots where participant_id = %s", (pid,)).fetchone()[0] == 0
    conn.execute("set role anon")


def test_setup_can_be_run_again(conn):
    conn.execute("reset role")
    conn.execute(SQL)  # e.g. after an update – must not fail and must keep data
    conn.execute("set role anon")

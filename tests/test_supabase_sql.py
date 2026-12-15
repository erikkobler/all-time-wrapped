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

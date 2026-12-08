"""prep.check's course_struct checks, against a fixture loaded by prep.load_struct.

    DATABASE_URL=postgresql://...  uv run python -m tests.test_check

Writes only the `course_struct` schema of DATABASE_URL; point it at a scratch database.
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

from tests.fixtures import make_struct_db, scratch_database


def _loaded_conn():
    import psycopg2

    from prep.contract import database_url
    from prep.load_struct import load

    conn = psycopg2.connect(database_url())
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "course_struct.db"
        make_struct_db(path)
        load(conn, path)
    return conn


def test_verify_struct() -> str | None:
    if not scratch_database():
        return "skipped: DATABASE_URL not set"
    from prep.check import verify_struct

    conn = _loaded_conn()
    try:
        cur = conn.cursor()
        assert verify_struct(cur) == []
        cur.execute("UPDATE course_struct.meta SET value = '000-0' WHERE key = 'semester'")
        assert any("semester" in p for p in verify_struct(cur))
        conn.rollback()
        cur.execute("DROP INDEX course_struct.doc_bm25")
        assert any("bm25" in p for p in verify_struct(cur))
        conn.rollback()
        cur.execute("DROP SCHEMA course_struct CASCADE")
        assert any("no course_struct schema" in p for p in verify_struct(cur))
        conn.rollback()
    finally:
        conn.close()
    return None


def test_smoke_struct() -> str | None:
    if not scratch_database():
        return "skipped: DATABASE_URL not set"
    from prep.check import SMOKE, smoke_struct

    conn = _loaded_conn()
    try:
        cur = conn.cursor()
        # the fixture has 大學英文 on Wednesday 13-15, no 統計 and no alias table
        got = smoke_struct(cur)
        assert any("主題：統計" in p and "no courses" in p for p in got), got
        assert not any("週三下午" in p for p in got), got
        assert any("指名：個經" in p and "query failed" in p for p in got), got
        cur.execute("SELECT 1")        # a failed smoke query does not abort the transaction
        topic = {"主題：自然語言": ("SELECT count(*) FROM course_struct.doc WHERE toks ||| %s", ("自然 語言",)),
                 "條件：週三下午": SMOKE["條件：週三下午"]}
        assert smoke_struct(cur, topic) == []
    finally:
        conn.close()
    return None


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            result = fn()
            print(f"  {result or 'ok'}  {name}")
    print("all passed")

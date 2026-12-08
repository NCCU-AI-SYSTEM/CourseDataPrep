"""Unit table, the SQLite reader and assessment profiles of prep.struct.

    uv run python -m tests.test_struct_store
    STRUCT_DB=releases/<build>/course_struct.db uv run python -m tests.test_struct_store   # also a real build

From scheduling_test v5.0（2dd2834） tests/test_v4_identity.py (the unit table part),
test_v4_struct_store.py (minus the query-side expand_aliases) and test_v4_assessment.py
(profile_from). The tests that need a built course_struct.db skip when it is missing or empty;
scheduling_test's checkout carries a 0-byte placeholder that used to fail them.
"""
from __future__ import annotations

import os
from pathlib import Path

from prep.struct.assessment import profile_from
from prep.struct.offering import Dept
from prep.struct.struct_store import _targets
from prep.struct.units import UnitTable

UNITS = UnitTable.load()


def _built_db() -> Path | None:
    p = os.environ.get("STRUCT_DB")
    return Path(p) if p and Path(p).exists() and Path(p).stat().st_size > 0 else None


def test_unit_tree_level_decides_code():
    assert UNITS.code_for("資訊科學系", "學士") == "703"
    assert UNITS.code_for("資訊科學系", "碩士") == "753"
    assert UNITS.code_for("資訊科學系碩士班", "碩士") == "753"
    assert UNITS.code_for("企業管理學系(305)", "學士") == "305"     # 全人 doubleMajor carries the code
    assert UNITS.code_for("704", "學士") == "704"                   # codes pass through
    assert UNITS.dept("753", "碩士") == Dept("753", "資訊", "碩士")


def test_unit_table_round_trips_through_rows():
    again = UnitTable.from_rows(UNITS.rows())
    for name, level in [("資訊科學系", "學士"), ("資訊科學系", "碩士"), ("企業管理學系", "學士"), ("法律學系", "碩士")]:
        assert again.code_for(name, level) == UNITS.code_for(name, level)
    assert again.names == UNITS.names
    assert again.code_for("資訊科學系碩士在職專班", "碩士") == "971"


def test_targets():
    assert _targets('["學士3", "學士4"]') == {("學士", 3), ("學士", 4)}
    assert _targets(None) == frozenset()


def test_profile_items():
    p = profile_from(["期中考", "期末考", "作業"], "期中考:30%期末考:40%作業:30%")
    assert {"期中考", "期末考", "作業"} <= p.items and not p.generic_exam


def test_load_struct_matches_search_needs() -> str | None:
    db = _built_db()
    if db is None:
        return "skipped: STRUCT_DB not set to a built course_struct.db"
    import sqlite3

    from prep.struct.struct_store import load_struct

    b = load_struct(db)
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    (n_doc,) = con.execute("SELECT count(*) FROM search_doc").fetchone()
    con.close()
    assert len(b.catalog) == n_doc and not any(c.cancelled for c in b.catalog)
    assert "個經" in b.aliases
    assert b.units is not None and b.units.code_for("資訊科學系", "碩士") == "753"
    keys = {k for c in b.catalog for k in c.grading["by_cat"]}
    assert keys <= {"exam", "report", "presentation", "homework", "project", "participation", "group"}
    return None


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            result = fn()
            print(f"  {result or 'ok'}  {name}")
    print("all passed")

"""Contract 10: one embedding model, the course_struct schema, and a build that makes only what is read.

    uv run python -m tests.test_contract      # no database needed
"""
from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path

import yaml

from prep import check, load_struct, migrate, release
from prep.contract import CONTRACT_PATH, INIT_SCRIPTS_DIR, SCHEMA_META, SEMESTER_LABEL, STRUCT_SCHEMA


def test_contract_names_one_embedding_model() -> None:
    contract = yaml.safe_load(Path(CONTRACT_PATH).read_text(encoding="utf-8"))
    assert set(contract) == {"schema_version", "embed_model", "embed_dim", "bm25_tokens",
                             "course_year", "course_semester"}
    assert contract["schema_version"] == 10
    assert (contract["embed_model"], contract["embed_dim"]) == ("intfloat/multilingual-e5-large-instruct", 1024)
    assert contract["bm25_tokens"] == "char12"
    assert SCHEMA_META == {k: str(v) for k, v in contract.items()}     # the database records exactly the contract


def test_release_steps_and_dumped_schemas() -> None:
    assert release.STEPS == ("struct", "reset", "pgloader", "narrow", "migrate", "load_struct", "check", "dump",
                             "manifest")
    assert set(release.STEP_FN) == set(release.STEPS) - {"manifest"}
    assert STRUCT_SCHEMA == "course_struct"
    assert release.DUMP_SCHEMAS == ("-n", "public", "-n", "course_struct")


def test_ddl_adds_nothing_for_the_removed_search() -> None:
    assert migrate.DDL_SCRIPTS == ("02-extensions.sql", "03-course.sql")
    assert sorted(os.listdir(INIT_SCRIPTS_DIR)) == list(migrate.DDL_SCRIPTS)
    ddl = "".join((Path(INIT_SCRIPTS_DIR) / n).read_text(encoding="utf-8") for n in migrate.DDL_SCRIPTS)
    for gone in ("content_text", "course_chunk", "USING bm25", "has_morning", "sessions", "bigserial"):
        assert gone not in ddl, gone
    # what the app still reads from public.course
    assert 'RENAME COLUMN "time" TO time_raw' in ddl and "idx_course_semester" in ddl


class _Answers:
    """A cursor that records SQL and answers verify_struct's questions as a healthy database would."""

    def __init__(self, sent: list[str]):
        self.sent = sent
        self.rows = iter([("doc", "meta"), (SEMESTER_LABEL,), (10, 0), ("public.course",), (10,), (1,), ("a b c",), (1,)])

    def execute(self, sql: str, params=None) -> None:
        self.sent.append(sql + repr(params))

    def fetchone(self):
        return next(self.rows)


def test_every_statement_uses_the_course_struct_schema() -> None:
    sent: list[str] = []
    original_sql, original_owner = release._sql, release.db_owner_path
    with tempfile.TemporaryDirectory() as d:
        release._sql = lambda statement, params=(): sent.append(statement) or []
        release.db_owner_path = lambda base: Path(d) / "owner"
        try:
            release.step_reset(release.Build(Path(d) / "b", Path(d) / "s.db", "off", True, None))
            release._counts()
        finally:
            release._sql, release.db_owner_path = original_sql, original_owner
    assert check.verify_struct(_Answers(sent)) == []
    sent += [sql for sql, _ in check.SMOKE.values()] + [load_struct.SEARCH_DDL]
    assert load_struct.SCHEMA == STRUCT_SCHEMA
    for sql in sent:
        assert not re.search(r"\bv4\b", sql), sql
        assert "course_chunk" not in sql, sql
    assert any("DROP SCHEMA IF EXISTS course_struct CASCADE" in s for s in sent)
    assert any("course_struct.doc" in s for s in sent)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            result = fn()
            print(f"  {result or 'ok'}  {name}")
    print("all passed")

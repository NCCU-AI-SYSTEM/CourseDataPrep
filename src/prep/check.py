"""Verify the database is fit to ship.

    uv run python -m prep.check

Two things must hold, and both fail silently downstream if they do not:
schema_meta has to agree with contract.yaml, and the course_struct schema
(prep.load_struct) has to be loaded for the same semester, with its bm25 index and a
vector of the contract's dimension on every searchable course. Three SQL smoke queries
(a topic, a time condition, a named course through its alias) must return courses; they
stand in for scheduling_test's search smoke, which needs the query side and runs in
CourseLangChain once the release is loaded there.

Building the artifact is one shell pipe; it lives in the README.
"""
from __future__ import annotations

import sys

import psycopg2

from .contract import (COURSE_SEMESTER, COURSE_YEAR, EMBED_DIM, SCHEMA_META, SEMESTER_LABEL, STRUCT_SCHEMA,
                       database_url)


# the search leaves out cancelled courses (114-2: 2,655 searchable of 2,795); a much smaller doc table
# came from another build or a test fixture.
MIN_DOC_SHARE = 0.8


def verify_struct(cur) -> list[str]:
    """Problems with the course_struct schema; empty when it is fit to ship."""
    s = STRUCT_SCHEMA
    cur.execute(f"SELECT to_regclass('{s}.doc'), to_regclass('{s}.meta')")
    if None in cur.fetchone():
        return [f"no {s} schema — run `uv run python -m prep.load_struct --db <course_struct.db>`"]
    problems = []
    cur.execute(f"SELECT value FROM {s}.meta WHERE key = 'semester'")
    row = cur.fetchone()
    if not row or row[0] != SEMESTER_LABEL:
        problems.append(f"{s} semester: database has {row and row[0]!r}, contract.yaml has {SEMESTER_LABEL!r}")
    cur.execute(f"SELECT count(*), count(*) FILTER (WHERE vector_dims(emb) <> %s) FROM {s}.doc", (EMBED_DIM,))
    docs, wrong_dim = cur.fetchone()
    if not docs:
        problems.append(f"{s}.doc is empty")
    if wrong_dim:
        problems.append(f"{wrong_dim} {s}.doc vectors are not {EMBED_DIM}-dimensional")
    cur.execute("SELECT to_regclass('public.course')")
    if docs and cur.fetchone()[0] is not None:
        cur.execute("SELECT count(DISTINCT id) FROM public.course WHERE y::text = %s AND s::text = %s",
                    (COURSE_YEAR, COURSE_SEMESTER))
        offered = cur.fetchone()[0]
        if offered and docs < MIN_DOC_SHARE * offered:
            problems.append(f"{s}.doc has {docs} courses but public.course has {offered} for {SEMESTER_LABEL}")
    cur.execute(f"SELECT 1 FROM pg_indexes WHERE schemaname = '{s}' AND indexname = 'doc_bm25'")
    if cur.fetchone() is None:
        problems.append(f"{s}.doc has no bm25 index (doc_bm25) — rerun prep.load_struct")
    else:
        cur.execute(f"SELECT toks FROM {s}.doc WHERE toks <> '' LIMIT 1")
        sample = cur.fetchone()
        if sample:   # the index answers a query made of a course's own tokens
            cur.execute(f"SELECT count(*) FROM {s}.doc WHERE toks ||| %s", (" ".join(sample[0].split()[:3]),))
            if not cur.fetchone()[0]:
                problems.append(f"{s} bm25 query on a course's own tokens returned nothing")
    return problems


# label -> (SQL returning a count, parameters). Plans that need no LLM, one per kind of
# search: topic (bm25 on char n-grams, OR-ed like the search does), condition (週三下午,
# hours 13-18 overlapping), named course (an alias the search trusts, found among the docs).
SMOKE = {
    "主題：統計": (f"SELECT count(*) FROM {STRUCT_SCHEMA}.doc WHERE toks ||| %s", ("統 計 統計",)),
    "條件：週三下午": (f"SELECT count(DISTINCT course_id) FROM {STRUCT_SCHEMA}.doc_session "
                   "WHERE weekday = 3 AND start_h < 18 AND end_h > 13", ()),
    "指名：個經": (f"SELECT count(*) FROM {STRUCT_SCHEMA}.doc d JOIN {STRUCT_SCHEMA}.alias a ON a.alias = %s "
                 "AND a.source IN ('rate', 'seed') AND a.in_1142 = 1 "
                 "WHERE d.name LIKE ANY (SELECT m || '%%' FROM json_array_elements_text(a.members::json) m)",
                 ("個經",)),
}


def smoke_struct(cur, queries: dict[str, tuple[str, tuple]] = SMOKE) -> list[str]:
    """Labels of the smoke queries that found nothing (or failed), each as a problem line."""
    problems = []
    for label, (sql, params) in queries.items():
        cur.execute("SAVEPOINT smoke")
        try:
            cur.execute(sql, params or None)
            n = cur.fetchone()[0]
        except psycopg2.Error as e:
            cur.execute("ROLLBACK TO SAVEPOINT smoke")
            problems.append(f"smoke {label}: query failed: {str(e).strip().splitlines()[0]}")
            continue
        cur.execute("RELEASE SAVEPOINT smoke")
        if not n:
            problems.append(f"smoke {label}: no courses")
    return problems


def _verify(conn) -> None:
    cur = conn.cursor()

    cur.execute("SELECT to_regclass('public.schema_meta')")
    if cur.fetchone()[0] is None:
        raise SystemExit("no schema_meta — run `uv run python -m prep.migrate` first.")

    cur.execute("SELECT key, value FROM public.schema_meta")
    meta = dict(cur.fetchall())
    diffs = [
        f"  - {k}: database has {meta.get(k)!r}, contract.yaml has {v!r}"
        for k, v in SCHEMA_META.items()
        if meta.get(k) != v
    ]
    if diffs:
        raise SystemExit(
            "schema_meta disagrees with contract.yaml:\n"
            + "\n".join(diffs)
            + "\nRerun migrate, or check whether contract.yaml changed without a reload."
        )

    problems = verify_struct(cur)
    problems += smoke_struct(cur) if not problems else []
    if problems:
        raise SystemExit(f"{STRUCT_SCHEMA} schema is not fit to ship:\n" + "\n".join(f"  - {p}" for p in problems))
    cur.execute(f"SELECT count(*) FROM {STRUCT_SCHEMA}.doc")
    doc_count = cur.fetchone()[0]
    cur.execute("SELECT count(DISTINCT id) FROM public.course WHERE y = %s AND s = %s",
                (COURSE_YEAR, COURSE_SEMESTER))
    print(f"[check] passed {SEMESTER_LABEL}: {cur.fetchone()[0]} courses, {doc_count} searchable.", flush=True)
    cur.close()


def main() -> None:
    conn = psycopg2.connect(database_url())
    try:
        _verify(conn)
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())

"""One semester's artifact, end to end: the single entry point of this repo.

    uv run python -m prep.release build --source <crawler>.db              # build and check
    uv run python -m prep.release build --source <crawler>.db --promote    # ... and make it current
    uv run python -m prep.release build --from embed                       # resume the latest .partial
    uv run python -m prep.release promote 115-1_20261102-0300
    uv run python -m prep.release rollback
    uv run python -m prep.release list

The semester is contract.yaml's; edit it there (and commit) to build another one. Steps:

  struct         prep.struct.gate: review aspects, structured extraction, runtime tables, coverage
                 gate, into the build folder (course_struct.db, report.json, prepare_report.md)
  reset          drop public and v4 in this repo's database (pgloader creates tables)
  pgloader       crawler SQLite -> public; any ERROR or failed row stops the build
  narrow         bigint -> integer (README step 2), then: the semester has course rows
  migrate        DDL + schema_meta (prep.migrate)
  populate_time  time columns (prep.populate_time)
  embed          course chunks -> vectors, the GPU step (prep.embed)
  load_struct    course_struct.db -> v4 schema (prep.load_struct)
  check          prep.check, including the v4 schema and its SQL smoke queries
  dump           pg_dump | gzip -> data.sql.gz
  manifest       contract.yaml copy, counts, hashes, commits; renames .partial away

Machine settings come from the environment: RELEASE_DIR (default <repo>/releases), ASPECTS_DIR
(default out/aspects/<semester>), EMBED_DEVICE (auto, cuda or cpu; see prep.device; resolved
once per run and passed to every step). The LLMs are models.yaml's. DATABASE_URL must stay
this repo's own database: pgloader and pg_dump run in its compose service, and reset drops schemas.
"""
from __future__ import annotations

import argparse
import gzip
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import psycopg2

from . import releases as R
from .contract import (CONTRACT_PATH, COURSE_SEMESTER, COURSE_YEAR, DEFAULT_DATABASE_URL, REPO_ROOT, SCHEMA_META,
                       SEMESTER_LABEL, database_url)
from .device import device_choice
from .struct import SOURCE as STRUCT_CODE_SOURCE
from .struct import models as struct_models
from .struct.structured.llm import MODES as LLM_MODES

STEPS = ("struct", "reset", "pgloader", "narrow", "migrate", "populate_time", "embed", "load_struct", "check", "dump",
         "manifest")

NARROW_SQL = """
DO $$
DECLARE r RECORD;
BEGIN
    FOR r IN (SELECT c.table_name, c.column_name
              FROM information_schema.columns c
              JOIN information_schema.tables t
                ON t.table_schema = c.table_schema AND t.table_name = c.table_name
              WHERE c.table_schema = 'public' AND c.data_type = 'bigint' AND t.table_type = 'BASE TABLE')
    LOOP
        EXECUTE format('ALTER TABLE %I ALTER COLUMN %I TYPE integer', r.table_name, r.column_name);
    END LOOP;
END;
$$;
"""
# Only the schemas this repo writes. The ParadeDB image creates paradedb, tiger and topology
# (pg_search, PostGIS) in every new database itself, so a full dump restored into a fresh
# container stops at `schema "paradedb" already exists`. vector and pg_search come with it too.
DUMP_SCHEMAS = ("-n", "public", "-n", "v4")
_SUMMARY_ROW = re.compile(r"^\s*([\w\"]+\.[\w\"]+)\s+(\d+)\s+\d+")


@dataclass(frozen=True)
class Build:
    dir: Path
    source: Path
    llm: str
    skip_aspects: bool
    live: Path | None       # the current release's course_struct.db, for the gate's shrink check


def db_owner_path(base: Path) -> Path:
    """Which build last reset the shared database; resuming another build past reset is refused."""
    return base / ".db_owner"


def resume_problems(state: dict, step: str, name: str, db_owner: str | None) -> list[str]:
    """Why resuming `name` at `step` would mix in work that is not this build's."""
    done = state.get("step_seconds", {})
    before = STEPS[:STEPS.index(step)]
    problems = [f"step {s} has not finished in this build" for s in before if s not in done]
    if "reset" in before and db_owner != name:
        problems.append(f"the database was last reset by {db_owner or 'another build'}, not {name}")
    return problems


def steps_from(step: str | None) -> tuple[str, ...]:
    if step is None:
        return STEPS
    if step not in STEPS:
        raise SystemExit(f"[release] unknown step {step!r}; steps: {', '.join(STEPS)}")
    return STEPS[STEPS.index(step):]


def pgloader_errors(output: str) -> list[str]:
    """pgloader exits 0 even when rows or whole constraints fail; read its log instead."""
    problems = [line.strip() for line in output.splitlines() if " ERROR " in line]
    for line in output.splitlines():
        m = _SUMMARY_ROW.match(line)
        if m and int(m.group(2)):
            problems.append(f"{m.group(1)}: {m.group(2)} rows failed")
    return problems


def source_type_problems(path: Path) -> list[str]:
    """Numeric columns holding text: pgloader casts by the declared type and rejects every such row.

    Older crawler files declare COURSE.smtQty INTEGER but store 單學期科目 in it (the crawler
    has since declared it TEXT)."""
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        problems = []
        for (table,) in con.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"):
            for _, col, decl, *_ in con.execute(f'PRAGMA table_info("{table}")'):
                d = (decl or "").upper()
                if not any(k in d for k in ("INT", "REAL", "FLOA", "DOUB", "NUM")):
                    continue
                (n,) = con.execute(f'SELECT count(*) FROM "{table}" WHERE typeof("{col}") = \'text\'').fetchone()
                if n:
                    problems.append(f"{table}.{col} is declared {decl} but holds text in {n} rows")
        return problems
    finally:
        con.close()


def _log(msg: str) -> None:
    print(f"[release] {msg}", flush=True)


def _run(cmd: list[str], log: Path, cwd: Path = Path(REPO_ROOT), env: dict | None = None) -> tuple[int, str]:
    """Stream a command's output to the console and to log; returns (exit code, output)."""
    log.parent.mkdir(parents=True, exist_ok=True)
    out = []
    with log.open("w", encoding="utf-8") as f, subprocess.Popen(
            cmd, cwd=cwd, env={**os.environ, **(env or {})}, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, bufsize=1) as p:
        for line in p.stdout:
            sys.stdout.write(line)
            f.write(line)
            out.append(line)
    return p.returncode, "".join(out)


def _must(cmd: list[str], log: Path, **kw) -> str:
    code, out = _run(cmd, log, **kw)
    if code:
        raise SystemExit(f"[release] {' '.join(map(str, cmd))} exited {code}; log: {log}")
    return out


def _prep(b: Build, module: str, *args: str) -> None:
    _must([sys.executable, "-m", f"prep.{module}", *args], b.dir / "logs" / f"{module}.log")


STRUCT_OUTPUTS = ("course_struct.db", "report.json", "prepare_report.md", "prepare_summary.json")


def step_struct(b: Build) -> None:
    for name in STRUCT_OUTPUTS:
        (b.dir / name).unlink(missing_ok=True)      # a rerun must not keep the previous attempt's files
    cmd = [sys.executable, "-m", "prep.struct.gate", "--semester", SEMESTER_LABEL, "--src", str(b.source),
           "--out-dir", str(b.dir), "--llm", b.llm] + (["--skip-aspects"] * b.skip_aspects) \
        + (["--live", str(b.live)] if b.live else [])
    code, _ = _run(cmd, b.dir / "logs" / "struct.log")
    log = b.dir / "logs" / "struct.log"
    if code == 1:
        raise SystemExit(f"[release] struct quality gate failed; see {b.dir / 'prepare_report.md'}")
    if code:
        raise SystemExit(f"[release] prep.struct.gate exited {code}; log: {log}")
    if not (b.dir / "course_struct.db").exists():
        raise SystemExit(f"[release] prep.struct.gate passed but wrote no course_struct.db in {b.dir}")


def _sql(statement: str, params: tuple = ()) -> list[tuple]:
    conn = psycopg2.connect(database_url())
    try:
        with conn, conn.cursor() as cur:
            cur.execute(statement, params or None)   # () would still run %-substitution (the DO block has %I)
            return cur.fetchall() if cur.description else []
    finally:
        conn.close()


def step_reset(b: Build) -> None:
    _sql("DROP SCHEMA IF EXISTS v4 CASCADE; DROP SCHEMA IF EXISTS public CASCADE; CREATE SCHEMA public;")
    db_owner_path(b.dir.parent).write_text(b.dir.name)


def step_pgloader(b: Build) -> None:
    problems = source_type_problems(b.source)
    if problems:
        raise SystemExit("[release] the crawler file's column types disagree with its values; pgloader would "
                         "drop those rows:\n" + "\n".join(f"  - {p}" for p in problems)
                         + "\nRe-crawl with the current NCCUCourse (it declares these TEXT), or rebuild the file's schema.")
    out = _must(["docker", "compose", "--profile", "load", "run", "--rm", "pgloader"],
                b.dir / "logs" / "pgloader.log", env={"LOAD_SQLITE": str(b.source)})
    problems = pgloader_errors(out)
    if problems:
        raise SystemExit("[release] pgloader reported failures:\n" + "\n".join(f"  - {p}" for p in problems[:20]))


def step_narrow(b: Build) -> None:
    _sql(NARROW_SQL)
    (n,) = _sql("SELECT count(*) FROM public.course WHERE y = %s AND s = %s", (COURSE_YEAR, COURSE_SEMESTER))[0]
    if not n:
        raise SystemExit(f"[release] {b.source} has no course rows for {SEMESTER_LABEL} (contract.yaml)")
    _log(f"{n} course rows for {SEMESTER_LABEL}")


def dump_line(line: bytes) -> bytes:
    """A dump selecting public with -n creates it, but every new database already has public."""
    return b"CREATE SCHEMA IF NOT EXISTS public;\n" if line == b"CREATE SCHEMA public;\n" else line


def step_dump(b: Build) -> None:
    tmp = b.dir / "data.sql.gz.tmp"
    log = b.dir / "logs" / "dump.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["docker", "compose", "exec", "-T", "postgres", "pg_dump", "-U", "postgres", "-d", "academic",
           "-Fp", "--no-owner", "--no-privileges", *DUMP_SCHEMAS]
    try:
        with log.open("wb") as err, gzip.open(tmp, "wb") as out, subprocess.Popen(
                cmd, cwd=REPO_ROOT, stdout=subprocess.PIPE, stderr=err) as p:
            for line in p.stdout:
                out.write(dump_line(line))
        if p.returncode:
            raise SystemExit(f"[release] pg_dump exited {p.returncode}; log: {log}")
        os.replace(tmp, b.dir / "data.sql.gz")
    finally:
        tmp.unlink(missing_ok=True)      # disk full, Ctrl-C or a failed pg_dump leave no half file


def _commit(repo: Path) -> str:
    def git(*args: str) -> str:
        r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
        return r.stdout.strip() if r.returncode == 0 else ""
    sha = git("rev-parse", "--short=12", "HEAD") or "unknown"
    return sha + ("+dirty" if git("status", "--porcelain", "--untracked-files=no") else "")


def _counts() -> dict[str, int]:
    rows = _sql("""
        SELECT 'public.course ' || %s, count(*) FROM public.course WHERE y = %s AND s = %s
        UNION ALL SELECT 'public.course_chunk', count(*) FROM public.course_chunk
        UNION ALL SELECT 'v4.doc', count(*) FROM v4.doc
        UNION ALL SELECT 'v4.doc_session', count(*) FROM v4.doc_session
        UNION ALL SELECT 'v4.eval_item', count(*) FROM v4.eval_item
    """, (SEMESTER_LABEL, COURSE_YEAR, COURSE_SEMESTER))
    return {k: int(v) for k, v in rows}


def struct_embedding_meta(db: Path) -> dict[str, str]:
    """Device, precision and model of course_struct.db's vectors, as build_runtime recorded them."""
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        meta = dict(con.execute("SELECT key, value FROM meta WHERE key LIKE 'embedding_%' OR key LIKE 'llm_%'"))
    finally:
        con.close()
    out = {k.split(":", 1)[0].removeprefix("embedding_"): v for k, v in meta.items() if k.startswith("embedding_")}
    out |= {k: v for k, v in meta.items() if k.startswith("llm_")}
    return out


def step_manifest(b: Build, state: dict) -> None:
    missing = [n for n in ("data.sql.gz", "course_struct.db") if not (b.dir / n).exists()]
    if missing:
        raise SystemExit(f"[release] {b.dir.name} has no {', '.join(missing)}; rerun the steps that make them")
    shutil.copy2(CONTRACT_PATH, b.dir / "contract.yaml")
    counts = _counts()
    report = b.dir / "prepare_report.md"
    text = report.read_text(encoding="utf-8") if report.exists() else ""
    text = text.split("\n## PostgreSQL 成品\n")[0].rstrip("\n")   # a resumed build rewrites it
    report.write_text(text + "\n\n## PostgreSQL 成品\n\n" + "\n".join(f"- {k}: {v}" for k, v in counts.items())
                      + "\n", encoding="utf-8")
    files = {p.name: R.file_entry(p) for p in sorted(b.dir.iterdir()) if p.is_file() and p.name != "build.json"}
    final = b.dir.name.removesuffix(R.PARTIAL)
    R.write_manifest(b.dir, {
        "release": final, "semester": SEMESTER_LABEL, "built_at": datetime.now().isoformat(timespec="seconds"),
        "schema_meta": SCHEMA_META, "files": files, "counts": counts,
        "source": {"path": str(b.source), **R.file_entry(b.source)},
        "commits": {"CourseDataPrep": _commit(Path(REPO_ROOT))},
        "struct_code_source": STRUCT_CODE_SOURCE,
        "models": state.get("models", {}),
        "llm": state.get("llm"),
        # device_choice: the EMBED_DEVICE decision of this run, passed to the steps as a forced value;
        # struct / course_chunk: what each step used (prep.embed always loads float32)
        "embedding": {"device_choice": state.get("device", {}),
                      "struct": struct_embedding_meta(b.dir / "course_struct.db"),
                      "course_chunk": {"device": state.get("device", {}).get("device"), "dtype": "float32"}},
        "step_seconds": state.get("step_seconds", {}),
    })


STEP_FN = {
    "struct": step_struct, "reset": step_reset, "pgloader": step_pgloader, "narrow": step_narrow,
    "migrate": lambda b: _prep(b, "migrate"), "populate_time": lambda b: _prep(b, "populate_time"),
    "embed": lambda b: _prep(b, "embed"), "load_struct": lambda b: _prep(b, "load_struct", "--db", str(b.dir / "course_struct.db")),
    "check": lambda b: _prep(b, "check"), "dump": step_dump,
}


def _guard_database() -> None:
    if database_url() != DEFAULT_DATABASE_URL:
        raise SystemExit("[release] DATABASE_URL points elsewhere; a release only runs against this repo's own "
                         f"database ({DEFAULT_DATABASE_URL}): pgloader and pg_dump use its compose service and "
                         "the reset step drops schemas.")


def build(a: argparse.Namespace) -> None:
    if a.semester and a.semester != SEMESTER_LABEL:
        raise SystemExit(f"[release] contract.yaml is for {SEMESTER_LABEL}, not {a.semester}; "
                         "edit course_year / course_semester there first")
    _guard_database()
    base = R.root()
    base.mkdir(parents=True, exist_ok=True)
    steps = steps_from(a.from_step)
    if a.from_step:
        d = R.latest_partial(base, SEMESTER_LABEL)
        if d is None:
            raise SystemExit(f"[release] no {SEMESTER_LABEL} .partial build to resume in {base}")
    else:
        d = base / (R.release_name(SEMESTER_LABEL, datetime.now()) + R.PARTIAL)
        d.mkdir()
    state_path = d / "build.json"
    state = json.loads(state_path.read_text()) if state_path.exists() else {}
    if a.from_step:
        owner_file = db_owner_path(base)
        owner = owner_file.read_text().strip() if owner_file.exists() else None
        problems = resume_problems(state, a.from_step, d.name, owner)
        if (a.source and "source" in state and a.source.resolve() != Path(state["source"])
                and STEPS.index(a.from_step) > STEPS.index("struct")):   # struct already read the old source
            problems.append(f"--source differs from the one this build loaded ({state['source']})")
        if problems:
            raise SystemExit(f"[release] cannot resume {d.name} at {a.from_step}:\n"
                             + "\n".join(f"  - {p}" for p in problems)
                             + "\nStart a new build, or resume at an earlier step.")
        for s in steps:      # the steps about to run count as not done until they finish again
            state.get("step_seconds", {}).pop(s, None)
    source = (a.source or (Path(state["source"]) if "source" in state else None))
    if source is None or not source.exists():
        raise SystemExit(f"[release] crawler SQLite not found: {source} (pass --source)")
    cur = R.current(base)
    live = base / cur / "course_struct.db" if cur else None
    b = Build(d, source.resolve(), a.llm, a.skip_aspects, live if live and live.exists() else None)
    state["source"] = str(b.source)
    if "struct" in steps:      # what built course_struct.db; a resume past struct keeps the earlier run's values
        state |= {"llm": b.llm, "models": struct_models.load().as_dict()}
    if {"struct", "embed"} & set(steps):
        choice = device_choice()
        os.environ["EMBED_DEVICE"] = choice.device   # every step of this run uses the same device
        state["device"] = choice.as_dict()
        _log(f"embedding device {choice.device} ({choice.reason})")
    _log(f"{d.name}: steps {', '.join(steps)}")
    for step in steps:
        t0 = time.time()
        _log(f"--- {step}")
        if step == "manifest":
            step_manifest(b, state)
        else:
            STEP_FN[step](b)
        state.setdefault("step_seconds", {})[step] = round(time.time() - t0, 1)
        state_path.write_text(json.dumps(state, ensure_ascii=False, indent=1))
    final = base / d.name.removesuffix(R.PARTIAL)
    os.rename(d, final)
    _log(f"built {final}")
    if a.promote:
        R.promote(base, final.name)
        _log(f"current -> {final.name}")
    else:
        _log(f"not promoted; `uv run python -m prep.release promote {final.name}` to make it current")


def main() -> None:
    p = argparse.ArgumentParser(description="Build, promote and roll back semester artifacts.")
    sub = p.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="build one release for contract.yaml's semester")
    b.add_argument("--source", type=Path, help="crawler SQLite (NCCUCourse output)")
    b.add_argument("--semester", help="optional: must equal contract.yaml's, as a guard in schedules")
    b.add_argument("--from", dest="from_step", help=f"resume the latest .partial at this step ({', '.join(STEPS)})")
    b.add_argument("--llm", choices=LLM_MODES, default="on",
                   help="struct step: ask models.yaml's structured model for fields the rules and the cache miss; off reads "
                        "the cache only, which a new semester's syllabi are not in (the gate then fails)")
    b.add_argument("--skip-aspects", action="store_true", help="struct step: keep the review aspects already in ASPECTS_DIR")
    b.add_argument("--promote", action="store_true", help="make it current once every step has passed")
    pr = sub.add_parser("promote", help="point current at a finished release")
    pr.add_argument("name")
    sub.add_parser("rollback", help="swap current and previous")
    sub.add_parser("list", help="releases, newest first")
    a = p.parse_args()
    base = R.root()
    if a.cmd == "build":
        build(a)
    elif a.cmd == "promote":
        R.promote(base, a.name)
        _log(f"current -> {a.name}")
    elif a.cmd == "rollback":
        _log(f"current -> {R.rollback(base)}")
    else:
        cur, prev = R.current(base), R.previous(base)
        for d in R.listing(base):
            mark = "current " if d.name == cur else "previous" if d.name == prev else "        "
            m = d / "manifest.json"
            built = json.loads(m.read_text()).get("built_at", "") if m.exists() else "(unfinished)"
            print(f"{mark}  {d.name:34s} {built}")


if __name__ == "__main__":
    sys.exit(main())

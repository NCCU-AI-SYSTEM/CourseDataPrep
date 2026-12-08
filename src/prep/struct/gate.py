"""Build one semester's course_struct.db and check it before it may ship.

  python -m prep.struct.gate --semester 115-1 --src <crawler>.db --out-dir <build dir>
  python -m prep.struct.gate ... --llm off --skip-aspects --live releases/current/course_struct.db

prep.release runs this as its struct step. Steps, each its own process with STRUCT_SEMESTER and
STRUCT_SOURCE_DB set:
  preflight   the raw DB has COURSE rows for the semester; syllabus fields filled; rows still
              carrying the old scraper's "Course Name:" bug (NCCUCourse repair_course_name_sections.py)
  aspects     review aspects with models.yaml's aspects model (prep.struct.extract_aspects, resumes)
  structure   prep.struct.build_structured into <out-dir>/course_struct.db
  runtime     prep.struct.build_runtime: dept, unit, aspect, embedding, search tables
  verify      prep.struct.verify_structured: coverage per field -> <out-dir>/report.json
  gate        extraction: every field with >= 50 applicable courses reaches --min-coverage (0.90);
              source: each syllabus field has raw text for >= --min-source-fill (0.80) of courses;
              shrink: eval_item, weekly, restriction, session, aspect, embedding keep >= half of
              --live's rows (the current release's course_struct.db)
  diff        against --live: table counts, courses added / removed

Exit code 0 when the gate passes, 1 when it fails, 2 on a step error.

From scheduling_test v5.0（2dd2834） scripts/v4/prepare_semester.py. Not carried over: the crawl
step (the crawler runs on its own), staging / promote / archive (prep.release keeps releases,
current and previous) and the smoke search, which needs the query side: prep.check runs SQL
smoke queries on the loaded course_struct schema, and the full search smoke runs in CourseLangChain.
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

from prep.contract import OUT_DIR
from prep.struct import models
from prep.struct.extract_aspects import aspects_file_name
from prep.struct.semester import parse
from prep.struct.structured.llm import MODES

PY = sys.executable
SOURCE_FIELDS = ("syllabus", "evaluation", "schedule", "teaching_approach", "ai_policy")
# tables that must not shrink by half against the live build (a scrape that lost a column)
STABLE_TABLES = ("eval_item", "weekly", "restriction", "session", "aspect", "embedding")


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def run(cmd: list, env: dict) -> None:
    log("$ " + " ".join(str(c) for c in cmd))
    r = subprocess.run([str(c) for c in cmd], env=env)
    if r.returncode != 0:
        raise RuntimeError(f"step failed ({r.returncode}): {' '.join(str(c) for c in cmd)}")


def preflight(src: Path, year: str, term: str) -> dict:
    if not src.exists():
        raise FileNotFoundError(f"raw database {src} not found")
    con = sqlite3.connect(f"file:{src}?mode=ro", uri=True)
    q = lambda sql: con.execute(sql, (year, term)).fetchone()[0]  # noqa: E731
    n = q("SELECT count(DISTINCT id) FROM COURSE WHERE y = ? AND s = ?")
    fill = {f: q(f"SELECT count(DISTINCT id) FROM COURSE WHERE y = ? AND s = ? AND coalesce({f}, '') <> ''")
            for f in SOURCE_FIELDS}
    bad = q("SELECT count(*) FROM COURSE WHERE y = ? AND s = ? AND "
            "(ai_policy LIKE 'Course Name:%' OR evaluation LIKE 'Course Name:%')")
    con.close()
    return {"courses": n, "filled": fill, "course_name_bug_rows": bad}


def gate(report: dict, min_cov: float, min_n: int = 50, pre: dict | None = None, min_fill: float = 0.80,
         new_counts: dict | None = None, live_counts: dict | None = None) -> list[str]:
    """Three checks. Extraction: share of applicable courses that got a structured value.
    Source: share of courses whose raw field has content at all; without it the first check
    passes on an empty denominator (114-1 in 1142.db has no evaluation or schedule text).
    Shrink: no stable table loses half its rows against the live build."""
    fails = []
    for name, c in report["coverage"].items():
        hit, n = c["all"]
        if n >= min_n and hit / n < min_cov:
            fails.append(f"抽取 {name} {hit}/{n} = {hit / n:.1%}")
    if pre and pre["courses"]:
        for f, k in pre["filled"].items():
            if k / pre["courses"] < min_fill:
                fails.append(f"原始資料 {f} 只有 {k}/{pre['courses']} 門有內容 = {k / pre['courses']:.1%}")
    if new_counts and live_counts:
        for t in STABLE_TABLES:
            old, new = live_counts.get(t, 0), new_counts.get(t, 0)
            if old and new < old * 0.5:
                fails.append(f"{t} 從上線版本的 {old} 列降到 {new} 列")
    return fails


def _counts(db: Path) -> dict:
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    names = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")]
    out: dict = {t: con.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in sorted(names)}
    out["_semester"] = dict(con.execute("SELECT key, value FROM meta")).get("semester")
    con.close()
    return out


def diff(new: Path, live: Path | None) -> str:
    if live is None or not live.exists():
        return "（沒有上線中的 course_struct.db 可比較）"
    a, b = _counts(live), _counts(new)
    lines = [f"上線中：{a.pop('_semester')}　新版：{b.pop('_semester')}", "",
             "| 表 | 上線中 | 新版 | 差 |", "|---|---|---|---|"]
    for t in sorted(set(a) | set(b)):
        lines.append(f"| {t} | {a.get(t, 0)} | {b.get(t, 0)} | {b.get(t, 0) - a.get(t, 0):+d} |")

    def ids(p: Path) -> set[str]:
        con = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
        out = {r[0] for r in con.execute("SELECT course_id FROM course WHERE cancelled = 0")}
        con.close()
        return out

    old_ids, new_ids = ids(live), ids(new)
    lines += ["", f"開課（不含停開）：上線中 {len(old_ids)}，新版 {len(new_ids)}，"
                  f"新版才有 {len(new_ids - old_ids)}，新版沒有 {len(old_ids - new_ids)}"]
    return "\n".join(lines)


def _args() -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--semester", required=True)
    ap.add_argument("--src", type=Path, required=True, help="crawler SQLite")
    ap.add_argument("--out-dir", type=Path, required=True, help="course_struct.db and the reports go here")
    ap.add_argument("--llm", choices=MODES, default="on",
                    help="structured extraction only: on asks models.yaml's structured model for cache misses; "
                         "the aspects step is controlled by --skip-aspects")
    ap.add_argument("--skip-aspects", action="store_true", help="use the aspects file already in --aspects-dir")
    ap.add_argument("--aspects-dir", type=Path, default=None,
                    help="review aspects of this source (default ASPECTS_DIR or out/aspects/<semester>)")
    ap.add_argument("--live", type=Path, default=None, help="current release's course_struct.db, for shrink and diff")
    ap.add_argument("--min-coverage", type=float, default=0.90, help="extraction coverage per field")
    ap.add_argument("--min-source-fill", type=float, default=0.80, help="share of courses with raw syllabus text")
    return ap.parse_args()


def main() -> int:
    """Exit 1 means only a failed gate; anything else that goes wrong is 2, so prep.release does not
    point at a report that was never written."""
    try:
        return _main(_args())
    except Exception as e:  # noqa: BLE001 - any error outside the gate checks is a step error
        log(f"ERROR {e!r}")
        return 2


def _main(a: argparse.Namespace) -> int:
    sem = parse(a.semester)
    src = a.src.resolve()
    a.out_dir.mkdir(parents=True, exist_ok=True)
    out = a.out_dir / "course_struct.db"
    aspects_dir = a.aspects_dir or Path(os.environ.get("ASPECTS_DIR", Path(OUT_DIR) / "aspects" / sem.label))
    m = models.load()
    aspects_file = aspects_dir / aspects_file_name(m.aspects)
    env = {**os.environ, "STRUCT_SEMESTER": sem.label, "STRUCT_SOURCE_DB": str(src), "STRUCT_DB": str(out)}
    summary: dict = {"semester": sem.label, "source": str(src), "out": str(out), "llm": a.llm,
                     "models": m.as_dict(), "aspects_file": str(aspects_file)}
    try:
        pre = preflight(src, sem.year, sem.term)
        summary["preflight"] = pre
        log(f"preflight {pre}")
        if pre["courses"] == 0:
            raise ValueError(f"{src} has no COURSE rows for {sem.label}")
        if pre["course_name_bug_rows"]:
            log(f"warning: {pre['course_name_bug_rows']} rows carry the Course Name: bug; "
                "run NCCUCourse repair_course_name_sections.py first")
        if not a.skip_aspects:
            run([PY, "-m", "prep.struct.extract_aspects", "--out-dir", aspects_dir], env)
        out.unlink(missing_ok=True)
        run([PY, "-m", "prep.struct.build_structured", "--semester", sem.label, "--src", src, "--out", out,
             "--llm", a.llm], env)
        if not aspects_file.exists():
            log(f"warning: no review aspects at {aspects_file}; only syllabus-derived aspects")
        run([PY, "-m", "prep.struct.build_runtime", "--db", out, "--src", src]
            + (["--aspects", aspects_file] if aspects_file.exists() else []), env)
        run([PY, "-m", "prep.struct.verify_structured", "--db", out, "--src", src, "--report-dir", a.out_dir], env)
    except Exception as e:  # noqa: BLE001 - report which step broke; the caller ships nothing
        log(f"ERROR {e}")
        (a.out_dir / "prepare_summary.json").write_text(
            json.dumps(summary | {"error": str(e)}, ensure_ascii=False, indent=1))
        return 2

    report = json.loads((a.out_dir / "report.json").read_text(encoding="utf-8"))
    live = a.live if a.live and a.live.exists() else None
    fails = gate(report, a.min_coverage, pre=pre, min_fill=a.min_source_fill, new_counts=_counts(out),
                 live_counts=_counts(live) if live else None)
    has_aspects = aspects_file.exists()
    summary |= {"gate_failures": fails, "passed": not fails, "live": str(live) if live else None,
                "review_aspects": has_aspects}
    text = [f"# {sem.label} 資料預備結果", "", f"來源：`{src}`　輸出：`{out}`", "",
            f"前置檢查：{pre}", "",
            f"評鑑面向：{aspects_file}" if has_aspects else
            f"評鑑面向：沒有 {aspects_file}，成品只有大綱推得的面向（評鑑相關的偏好排序不會生效）", "",
            "品質門檻：" + ("通過" if not fails else "未通過"), ""]
    text += [f"- {f}" for f in fails] + ["", "## 與上線中版本的差異", "", diff(out, live)]
    (a.out_dir / "prepare_report.md").write_text("\n".join(text) + "\n", encoding="utf-8")
    (a.out_dir / "prepare_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1))
    log(f"report {a.out_dir / 'prepare_report.md'}")
    for f in fails:
        log(f"gate: {f}")
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())

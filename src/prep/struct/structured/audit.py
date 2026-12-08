"""Consistency checks for course_struct.db, reported by prep.struct.verify_structured.

From scheduling_test v5.0（2dd2834） src/v4/structured/audit.py, the surprises only. The
precision samples and judgement files were measured on 114-2 by hand and stay there; they
say nothing about a new semester's build.
"""

from __future__ import annotations

import sqlite3
from collections import Counter

from prep.struct.structured.sessions import parse_time_code
from prep.struct.structured.text import nfkc

_WD = {"mon": 1, "tue": 2, "wed": 3, "thu": 4, "fri": 5, "sat": 6, "sun": 7}


def _time_en(sessions) -> str:
    """Sessions in the official English form: 三78四CD -> wed16-18,thu12-14; two blocks on one
    day are joined with & (三23456 -> wed09-12&14-16)."""
    inv = {v: k for k, v in _WD.items()}
    days: dict[int, list[str]] = {}
    for s in sessions:
        days.setdefault(s.weekday, []).append(f"{int(s.start[:2]):02d}-{int(s.end[:2]):02d}")
    return ",".join(f"{inv[d]}{'&'.join(v)}" for d, v in days.items())


def surprises(out: sqlite3.Connection, raw: dict) -> dict[str, list]:
    st = {r[0]: r for r in out.execute("SELECT course_id, lang, kind_code, ge_category, teach_sum, eval_pct_sum, "
                                       "cancelled, enroll_count, syllabus_lang, ai_policy FROM course")}
    eng = {c for (c,) in out.execute("SELECT course_id FROM restriction WHERE type='english_taught' AND value='英文'")}
    zh = {c for (c,) in out.execute("SELECT course_id FROM restriction WHERE type='english_taught' AND value='中文'")}
    res: dict[str, list] = {}
    res["note_english_but_lang_not"] = sorted(c for c in eng if st[c][1] != "英文")
    res["note_chinese_but_lang_english"] = sorted(c for c in zh if st[c][1] == "英文")
    res["kind4_without_lmtkind"] = sorted(c for c, v in st.items() if v[2] == 4 and not v[3])
    res["lmtkind_kind_not4"] = sorted(c for c, v in st.items() if v[3] and v[2] != 4)
    res["teach_sum_not_100"] = sorted(c for c, v in st.items() if v[4] is not None and v[4] != 100)
    res["eval_sum_over_105"] = sorted(c for c, v in st.items() if (v[5] or 0) > 105)
    res["cancelled_with_students"] = sorted(c for c, v in st.items() if v[6] and (v[7] or 0) > 0)
    res["lang_en_syllabus_zh"] = sorted(c for c, v in st.items() if v[1] == "英文" and v[8] == "zh")
    res["ai_policy_other"] = sorted(c for c, v in st.items() if v[9] == "other")
    mism = []
    for cid, r in raw.items():
        en = nfkc(r["timeEn"]).lower().replace(" ", "")
        if not en or en == "n/a":
            continue
        mine = _time_en(parse_time_code(r["time"]))
        if mine != en:
            mism.append((cid, r["time"], r["timeEn"], mine))
    res["time_vs_timeEn"] = mism
    dup_w = out.execute("SELECT course_id, week, COUNT(*) FROM weekly GROUP BY 1, 2 HAVING COUNT(*) > 1").fetchall()
    res["weekly_duplicate_week"] = sorted({c for c, _, _ in dup_w})
    dup_r = out.execute("SELECT course_id, type, value, COUNT(*) FROM restriction GROUP BY 1, 2, 3 "
                        "HAVING COUNT(*) > 1").fetchall()
    res["restriction_duplicates"] = [(c, t, v) for c, t, v, _ in dup_r]
    same_name = Counter(n for (n,) in out.execute("SELECT name_base FROM course"))
    res["most_repeated_names"] = same_name.most_common(5)
    return res

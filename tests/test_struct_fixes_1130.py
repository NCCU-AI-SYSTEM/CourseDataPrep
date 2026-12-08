"""2026/11/30 data-side fixes: the interaction aspect and same-teacher review history.

    uv run python -m tests.test_struct_fixes_1130

From scheduling_test v5.0（2dd2834） tests/test_v5_fixes_1130.py, the data-side tests only:
syllabus_aspects' interaction buckets (none without teaching shares) and _attach_history keeping
the reviews of the same teacher (falling back to the offering's teacher field when TEACHER has no
row for the review's teacherId). The query-side tests (assessment rules, the planner's interaction
aspect) are in CourseLangChain tests/test_cs_fixes_1130.py.
"""
from __future__ import annotations

import sqlite3
from types import SimpleNamespace

from prep.struct.aspects import syllabus_aspects
from prep.struct.catalog import _attach_history


# ── 1. interaction aspect from the teaching-approach shares ───────────────────

def _course(teaching):
    return SimpleNamespace(teaching=teaching, grading={"reliable": False, "by_cat": {}}, enrollment={})


def test_interaction_buckets():
    assert syllabus_aspects(_course({"lecture": 100}))["interaction"] == 1
    assert syllabus_aspects(_course({"lecture": 50, "discussion": 30, "group": 20}))["interaction"] == 4
    assert syllabus_aspects(_course({"lecture": 20, "discussion": 50, "group": 30}))["interaction"] == 5
    assert "interaction" not in syllabus_aspects(_course({}))


# ── 2. review history: only reviews of the same teacher ───────────────────────

def _db():
    con = sqlite3.connect(":memory:")
    con.executescript("""
    CREATE TABLE COURSE (id TEXT, y TEXT, s TEXT, subNum TEXT, name TEXT, teacher TEXT);
    CREATE TABLE RATE (courseId TEXT, rowId TEXT, teacherId TEXT, content TEXT);
    CREATE TABLE TEACHER (id TEXT, name TEXT);
    INSERT INTO TEACHER VALUES ('t1', '王小明'), ('t2', '李大華'), ('t3', '陳一');
    -- 1131: same subNum, other teacher; 1132: same subNum, same teacher; 1141: same name, new subNum
    INSERT INTO COURSE VALUES ('1131000111001', '113', '1', '000111001', '統計學', '李大華');
    INSERT INTO COURSE VALUES ('1132000111001', '113', '2', '000111001', '統計學', '王小明');
    INSERT INTO COURSE VALUES ('1141000999001', '114', '1', '000999001', '統計學（一）', '王小明、陳一');
    INSERT INTO RATE VALUES ('1131000111001', '1', 't2', '李老師的作業很多');
    INSERT INTO RATE VALUES ('1132000111001', '1', 't1', '王老師講得很清楚');
    INSERT INTO RATE VALUES ('1141000999001', '1', 't1', '王老師合開時也很好');
    INSERT INTO RATE VALUES ('1141000999001', '2', 't3', '陳老師那半學期很難');
    """)
    return con


def _cur(teacher):
    return SimpleNamespace(course=SimpleNamespace(sub_num="000111001", teacher=teacher),
                           family=("統計學", teacher), past_ids=[], reviews=[])


def test_history_keeps_only_this_teachers_reviews():
    x = _cur("王小明")
    _attach_history(_db(), [x], "1142")
    assert x.reviews == ["王老師講得很清楚", "王老師合開時也很好"]
    assert x.past_ids == ["1132000111001", "1141000999001"]


def test_history_unknown_teacher_id_falls_back_to_the_offering():
    con = _db()
    con.executescript("""
    INSERT INTO COURSE VALUES ('1122000111001', '112', '2', '000111001', '統計學', '王小明');
    INSERT INTO COURSE VALUES ('1121000111001', '112', '1', '000111001', '統計學', '李大華');
    INSERT INTO RATE VALUES ('1122000111001', '1', 'gone', '舊學期王老師的評論');
    INSERT INTO RATE VALUES ('1121000111001', '1', 'gone2', '舊學期李老師的評論');
    """)
    x = _cur("王小明")
    _attach_history(con, [x], "1142")
    assert "舊學期王老師的評論" in x.reviews and "舊學期李老師的評論" not in x.reviews


def test_history_co_taught_course_gets_each_teachers_reviews():
    x = _cur("李大華、陳一")
    _attach_history(_db(), [x], "1142")
    assert set(x.reviews) == {"李老師的作業很多", "陳老師那半學期很難"}


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            result = fn()
            print(f"  {result or 'ok'}  {name}")
    print("all passed")

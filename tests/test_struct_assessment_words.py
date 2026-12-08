"""2026/12/04: 考 inside 參考 / 思考 / 考古題 is not an exam (scheduling_test r211).

    uv run python -m tests.test_struct_assessment_words

有參考書的課 and 土地法(二)有考古題嗎 were read as 要有考試. 不要考試 and 要有考試 still cover every exam;
備考 does not count (F1). The search-side half of the fix (named teachers checked against need) has no
copy here; it is in CourseLangChain tests/test_cs_fixes_1204.py. Source: scheduling_test fa37d5e.
"""
from __future__ import annotations

from prep.struct.assessment import parse_query


ALL = ("小考", "期中考", "期末考")


def test_kao_inside_other_words_is_not_an_exam():
    for q in ("有參考書的課", "要有參考資料", "需要思考的課", "土地法(二)有考古題嗎"):
        assert parse_query(q) == ((), ()), q


def test_exam_words_still_count():
    assert parse_query("不要考試") == ((), ALL)
    assert parse_query("要有考試") == (ALL, ())
    assert parse_query("有備考的課") == ((), ())   # 備考 is preparing, not the course having exams


def test_named_exam_drops_the_bare_kao():
    """不想考期中 named one exam; the 考 in front of it must not add the other two (2026/12/04)."""
    assert parse_query("不想考期中") == ((), ("期中考",))
    assert parse_query("不要考期末") == ((), ("期末考",))
    assert parse_query("只考期末") == (("期末考",), ("小考", "期中考"))
    assert parse_query("要有小考") == (("小考",), ())


def test_bare_exam_words_still_mean_every_exam():
    assert parse_query("不要考試") == ((), ALL)
    assert parse_query("要有考試") == (ALL, ())
    assert parse_query("不要考試也不要報告") == ((), ALL + ("書面報告",))


# 2026/12/04 F1: 考 is an exam only as 考試 / 考卷 or as a bare 考 right after the trigger.
# 備考 does not count: 有備考時間的課 is about preparing, and 不用備考 would otherwise rule out every exam.
NO_EXAM = ["要有考察", "要有報考資格的課", "有報考限制嗎", "要有考核", "不要考核太嚴的課", "有考驗思考的課",
           "要有考生", "需要考證照的課", "不考慮遠的教室", "要考量出席", "有參考書的課", "要有參考資料",
           "需要思考的課", "土地法(二)有考古題嗎", "有參考試題嗎", "有備考時間的課"]
EXAM_CASES = {
    "不考": ((), ALL),
    "不用考的通識": ((), ALL),
    "要考的課": (ALL, ()),
    "需要考試的課": (ALL, ()),
    "不用考試": ((), ALL),
    "有考試的課": (ALL, ()),
    "沒有考試": ((), ALL),
    "要有考卷": (ALL, ()),
    "只考期末": (("期末考",), ("小考", "期中考")),
    "不想考期中": ((), ("期中考",)),
    "不要考期末": ((), ("期末考",)),
    "不要考試也不要報告": ((), ALL + ("書面報告",)),
    "要有小考": (("小考",), ()),
    "沒有期末考": ((), ("期末考",)),
}


def test_kao_whitelist_no_exam():
    for q in NO_EXAM:
        assert parse_query(q) == ((), ()), q


def test_kao_whitelist_exam():
    for q, want in EXAM_CASES.items():
        assert parse_query(q) == want, q


# 2026/12/04 G3 (r039): 期中 / 期末 right before a negative trigger names the exam.
TERM_CASES = {
    "期末不用考試的": ((), ("期末考",)),
    "期中不想考": ((), ("期中考",)),
    "期中不考": ((), ("期中考",)),
    "期末沒有考試的課": ((), ("期末考",)),
    "期末都不用考試": ((), ("期末考",)),
    "期中期末都不考": ((), ("期中考", "期末考")),
    "不想考試": ((), ALL),
    "期末要有報告": (("書面報告",), ()),
    "期末不用交報告": ((), ("書面報告",)),
    "期末，不想考試": ((), ALL),
}


def test_term_before_negative_trigger():
    for q, want in TERM_CASES.items():
        assert parse_query(q) == want, q


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            result = fn()
            print(f"  {result or 'ok'}  {name}")
    print("all passed")

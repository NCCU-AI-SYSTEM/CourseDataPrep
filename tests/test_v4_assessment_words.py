"""2026/12/04: 考 inside 參考 / 思考 / 考古題 is not an exam (scheduling_test r211).

    uv run python -m tests.test_v4_assessment_words

有參考書的課 and 土地法(二)有考古題嗎 were read as 要有考試. 不要考試 and 要有考試 still cover every exam;
備考 still counts. The search-side half of the fix (named teachers checked against need) has no
copy here; it is in CourseLangChain tests/test_cs_fixes_1204.py. Source: scheduling_test fa37d5e.
"""
from __future__ import annotations

from prep.v4.assessment import parse_query


ALL = ("小考", "期中考", "期末考")


def test_kao_inside_other_words_is_not_an_exam():
    for q in ("有參考書的課", "要有參考資料", "需要思考的課", "土地法(二)有考古題嗎"):
        assert parse_query(q) == ((), ()), q


def test_exam_words_still_count():
    assert parse_query("不要考試") == ((), ALL)
    assert parse_query("要有考試") == (ALL, ())
    assert parse_query("有備考的課") == (ALL, ())


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            result = fn()
            print(f"  {result or 'ok'}  {name}")
    print("all passed")

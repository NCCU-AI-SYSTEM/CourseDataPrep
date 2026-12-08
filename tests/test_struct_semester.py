"""prep.struct.semester and the gate's checks.

    uv run python -m tests.test_struct_semester

From scheduling_test v5.0（2dd2834） tests/test_v4_semester.py.
"""
import os

from prep.contract import SEMESTER_LABEL
from prep.struct.semester import Semester, current, parse


def test_parse_forms():
    assert parse("114-2") == Semester("114", "2")
    assert parse("1142") == Semester("114", "2")
    assert parse(" 115 1 ") == Semester("115", "1")
    s = parse("115-1")
    assert (s.ys, s.label, s.academic_year) == ("1151", "115-1", 115)
    for bad in ("114-4", "abc", "", "11422"):
        try:
            parse(bad)
        except ValueError:
            continue
        raise AssertionError(f"{bad!r} should be rejected")


def test_current_from_env():
    saved = os.environ.pop("STRUCT_SEMESTER", None)
    try:
        os.environ["STRUCT_SEMESTER"] = "114-2"
        assert current() == Semester("114", "2")
        del os.environ["STRUCT_SEMESTER"]
        assert current() == parse(SEMESTER_LABEL)     # default: contract.yaml's semester
    finally:
        os.environ.pop("STRUCT_SEMESTER", None)
        if saved is not None:
            os.environ["STRUCT_SEMESTER"] = saved


def test_gate_flags_low_coverage():
    from prep.struct.gate import gate

    report = {"coverage": {"sessions": {"all": [99, 100]}, "eval_item": {"all": [80, 100]},
                           "tiny": {"all": [1, 10]}}}
    assert gate(report, 0.90) == ["抽取 eval_item 80/100 = 80.0%"]   # fields under 50 courses are not gated


def test_gate_catches_missing_source_and_shrink():
    from prep.struct.gate import gate

    ok = {"coverage": {"sessions": {"all": [100, 100]}}}
    pre = {"courses": 1000, "filled": {"syllabus": 990, "evaluation": 0}}
    fails = gate(ok, 0.9, pre=pre, new_counts={"eval_item": 0, "weekly": 9000},
                 live_counts={"eval_item": 9000, "weekly": 9000})
    assert any("原始資料 evaluation" in f for f in fails) and any("eval_item" in f for f in fails)
    assert not any("weekly" in f for f in fails) and not any("syllabus" in f for f in fails)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            result = fn()
            print(f"  {result or 'ok'}  {name}")
    print("all passed")

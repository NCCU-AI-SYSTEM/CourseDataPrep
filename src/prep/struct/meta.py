"""Course metadata dict and its categories, the two helpers catalog and struct_store share.

From scheduling_test v5.0（2dd2834）: _course_metadata from src/doc_builders, course_categories
from src/eval/conditions. The query-side condition checks (ge_categories, check, satisfies)
stayed there; build_runtime stores lmt_kind as written, so they do not affect the data.
"""

from __future__ import annotations

from prep.struct.loader import Course


def _course_metadata(c: Course) -> dict:
    return {
        "course_id": c.course_id,
        "name": c.name,
        "teacher": c.teacher,
        "lang": c.lang,
        "kind": c.kind,
        "lmt_kind": c.lmt_kind,
        "core": c.core,
        "point": c.point,
        "unit": c.unit,
        "time_raw": c.time_raw,
        "sessions": [
            {"weekday": s.weekday, "start": s.start_hour, "end": s.end_hour}
            for s in c.sessions
        ],
    }


# COURSE.kind codes, checked against 114-2 data (2026/10/18): 1 必修 (PE sections are
# kind 1 too), 2 選修, 3 群修, 4 通識, 0 interdisciplinary 通識 (lmtKind set). The
# earlier table {通識: 3, 體育: 4} was wrong and silently mapped 通識 to 群修.
def course_categories(meta: dict) -> set[str]:
    kind = meta.get("kind")
    cats = {{1: "必修", 2: "選修", 3: "群修", 4: "通識"}.get(kind, "")} - {""}
    if meta.get("lmt_kind") or kind == 0:
        cats.add("通識")
    if "體育" in (meta.get("name") or ""):
        cats.add("體育")
        cats.discard("必修")
    return cats

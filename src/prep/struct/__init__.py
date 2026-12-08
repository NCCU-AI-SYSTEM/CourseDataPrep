"""Structured data preparation: crawler SQLite -> course_struct.db, the input of prep.load_struct.

Moved from scheduling_test v5.0（2dd2834）: the structured extraction (structured/), the
runtime tables (build_runtime), review aspects (extract_aspects), the coverage report
(verify_structured) and the quality gate (gate, formerly scripts/v4/prepare_semester).
The query side (planner, pipeline, src/v5) stays in scheduling_test and is ported to
CourseLangChain separately; the two meet only in the course_struct schema described by contract.yaml.

Each step is its own module, run as `python -m prep.struct.<step>` with STRUCT_SEMESTER and
STRUCT_SOURCE_DB set: several modules read those at import time, so prep.release starts a
fresh process per step instead of calling them in one.
"""

SOURCE = "scheduling_test v5.0（2dd2834）"

"""Which semester, and which raw database, the struct build reads.

Build steps take a Semester explicitly; module-level defaults come from the environment,
which prep.release sets for every step it starts:

  STRUCT_SEMESTER   e.g. 115-1 (default contract.yaml's semester)
  STRUCT_SOURCE_DB  raw scrape (default data/1142.db, which this repo does not ship: pass it)
  STRUCT_DB  structured output (default data/struct/course_struct.db)

From scheduling_test v5.0（2dd2834） src/v4/semester.py.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

from prep.contract import SEMESTER_LABEL

ROOT = Path(__file__).resolve().parents[3]


@dataclass(frozen=True)
class Semester:
    year: str      # ROC academic year, '114'
    term: str      # '1' fall, '2' spring, '3' summer

    @property
    def ys(self) -> str:
        """'1142': the form COURSE ids, RATE ids and RESULT.yearsem use."""
        return self.year + self.term

    @property
    def label(self) -> str:
        return f"{self.year}-{self.term}"

    @property
    def academic_year(self) -> int:
        return int(self.year)


def parse(s: str) -> Semester:
    """'114-2', '1142' or '114 2' -> Semester('114', '2')."""
    m = re.fullmatch(r"\s*(\d{2,3})\s*[-/ ]?\s*([123])\s*", s or "")
    if not m:
        raise ValueError(f"學期格式應為 114-2 或 1142，收到 {s!r}")
    return Semester(m.group(1), m.group(2))


def current() -> Semester:
    return parse(os.environ.get("STRUCT_SEMESTER", SEMESTER_LABEL))


def source_db() -> Path:
    return Path(os.environ.get("STRUCT_SOURCE_DB", ROOT / "data" / "1142.db"))


def struct_db() -> Path:
    return Path(os.environ.get("STRUCT_DB", ROOT / "data" / "struct" / "course_struct.db"))

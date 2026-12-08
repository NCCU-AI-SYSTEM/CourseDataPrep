"""Build course_struct.db from the raw scrape for one semester.

  python -m prep.struct.build_structured --semester 115-1 --src <crawler>.db --out <dir>/course_struct.db
  python -m prep.struct.build_structured ... --llm off     # cached LLM answers only, no requests

The LLM for cache misses is models.yaml's `structured`. The source database is opened
read-only. From scheduling_test v5.0（2dd2834） scripts/v4/build_structured.py.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from prep.struct import models
from prep.struct.semester import current, parse, source_db
from prep.struct.structured.build import OUT_DB, build
from prep.struct.structured.llm import MODES


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--llm", choices=MODES, default="on", help="on: ask models.yaml's structured model for cache misses")
    ap.add_argument("--semester", default=current().label, help="e.g. 115-1 (default STRUCT_SEMESTER)")
    ap.add_argument("--src", type=Path, default=source_db(), help="raw scrape (default STRUCT_SOURCE_DB)")
    ap.add_argument("--out", type=Path, default=OUT_DB)
    args = ap.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    build(args.llm, models.load().structured, args.out, log=lambda m: print(m, flush=True),
          sem=parse(args.semester), src=args.src)
    return 0


if __name__ == "__main__":
    sys.exit(main())

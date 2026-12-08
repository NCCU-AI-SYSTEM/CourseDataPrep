"""Coverage per field and consistency checks for a freshly built course_struct.db.

  python -m prep.struct.verify_structured --db <dir>/course_struct.db --src <crawler>.db --report-dir <dir>

Writes <report-dir>/report.json; prep.struct.gate reads its coverage. From scheduling_test
v5.0（2dd2834） scripts/v4/verify_structured.py without the 114-2 precision judgements and
the alias evaluation, which are research measurements and stay there.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

from prep.struct.structured import audit, verify
from prep.struct.structured.build import OUT_DB, SRC_DB

GE_ORDER = ["外文", "社會", "人文", "中文", "自然", "資訊", "跨領域", "書院", "核心通識", "非通識"]


def pct(hit: int, n: int) -> str:
    return f"{hit / n:.1%} ({hit}/{n})" if n else "-"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", type=Path, default=OUT_DB, help="structured DB to check")
    ap.add_argument("--src", type=Path, default=SRC_DB, help="raw scrape it was built from")
    ap.add_argument("--report-dir", type=Path, required=True, help="where report.json goes")
    args = ap.parse_args()
    args.report_dir.mkdir(parents=True, exist_ok=True)
    src = sqlite3.connect(f"file:{args.src}?mode=ro", uri=True)
    out = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)
    raw, st = verify.load(src, out)
    cov = verify.coverage(raw, st)
    print("| 欄位 | 覆蓋率 | 說明 |\n|---|---|---|")
    for name, c in cov.items():
        print(f"| {name} | {pct(*c['all'])} | {c['note']} |")
    print("\n| 欄位 | " + " | ".join(GE_ORDER) + " |\n" + "|---" * (len(GE_ORDER) + 1) + "|")
    for name, c in cov.items():
        print(f"| {name} | " + " | ".join(pct(*c["ge"].get(g, (0, 0))) for g in GE_ORDER) + " |")
    colleges = sorted({k for c in cov.values() for k in c["college"]})
    print("\n| 欄位 | " + " | ".join(colleges) + " |\n" + "|---" * (len(colleges) + 1) + "|")
    for name, c in cov.items():
        print(f"| {name} | " + " | ".join(pct(*c["college"].get(k, (0, 0))) for k in colleges) + " |")

    sur = audit.surprises(out, raw)
    print("\nsurprises:", {k: len(v) for k, v in sur.items()})
    report = {"coverage": {k: {kk: vv for kk, vv in v.items() if kk != "misses"} | {"misses": v["misses"][:40]}
                           for k, v in cov.items()},
              "surprises": {k: v[:60] if isinstance(v, list) else v for k, v in sur.items()},
              "surprise_counts": {k: len(v) for k, v in sur.items()}}
    (args.report_dir / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1, default=list),
                                                 encoding="utf-8")
    src.close()
    out.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())

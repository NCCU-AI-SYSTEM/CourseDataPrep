"""Department names <-> codes per level, for the `unit` table of course_struct.db.

From scheduling_test v5.0（2dd2834） src/v4/identity.py: only Unit and UnitTable. The
identity resolution that reads the table at query time (from_profile, from_form, resolve)
stayed in scheduling_test with access and profile.

Names become codes through the course system's own unit tree (unit.json from
qrysub.nccu.edu.tw: college -> 學士/碩士/博士 -> code + name), so 資訊科學系 at 碩士 level is
753 while the same name at 學士 level is 703. nccu_units.tsv (the school's administrative
unit list, pasted by the user from a DepDDL drop-down) supplies names for codes the tree
lacks. build_runtime merges both into the `unit` table.
"""

from __future__ import annotations

import csv
import json
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from prep.struct.offering import Dept

ROOT = Path(__file__).resolve().parents[3]
UNIT_TREE = ROOT / "data" / "struct" / "unit.json"
UNIT_LIST = ROOT / "data" / "struct" / "nccu_units.tsv"
_LEVEL = {"1": "學士", "2": "碩士", "3": "博士"}
_COLLEGE = {"文學院": "文", "社會科學學院": "社會科學", "商學院": "商", "傳播學院": "傳播", "外國語文學院": "外語",
            "法學院": "法", "理學院": "理", "國際事務學院": "國際事務", "教育學院": "教育", "創新國際學院": "創新國際",
            "資訊學院": "資訊", "X實驗學院": "X"}
_LEVEL_SUFFIX = re.compile(r"(學士班|碩士班|博士班)$")


@dataclass(frozen=True)
class Unit:
    code: str
    name: str
    college: str
    level: str


def _n(s: str) -> str:
    return re.sub(r"\s", "", unicodedata.normalize("NFKC", s or ""))


class UnitTable:
    def __init__(self, units: list[Unit], names: dict[str, str]):
        self.units = list(dict.fromkeys(units))
        self.by_code = {}
        for u in self.units:
            self.by_code.setdefault(u.code, u)
        self.by_name = {(_n(u.name), u.level): u for u in self.units}
        self.names = names                      # school unit list: code -> name, every unit
        self.by_listed_name = {_n(n): c for c, n in names.items()}

    @classmethod
    def load(cls, tree: Path = UNIT_TREE, listing: Path = UNIT_LIST) -> "UnitTable":
        units = []
        for l1 in json.loads(tree.read_text(encoding="utf-8")):
            college = _COLLEGE.get(l1["utL1Text"].split()[0], "")
            for l2 in l1.get("utL2", []):
                level = _LEVEL.get(l2["utCodL2"])
                if not level:
                    continue
                for l3 in l2.get("utL3", []):
                    if l3["utCodL3"] != "0":
                        units.append(Unit(l3["utCodL3"], l3["utL3Text"].split(" / ")[0].strip(), college, level))
        names = {}
        if listing.exists():
            with listing.open(encoding="utf-8") as f:
                names = {r["code"]: r["name"] for r in csv.DictReader(f, delimiter="\t")}
        return cls(units, names)

    def rows(self) -> list[tuple[str, str, str, str, str]]:
        """(code, name, college, level, source) for the `unit` table in course_struct.db.
        unit.json rows carry a level; the school's unit list is kept whole with level ''."""
        tree = [(u.code, u.name, u.college, u.level, "unit.json") for u in self.units]
        listing = [(code, name, "", "", "nccu_units") for code, name in sorted(self.names.items())]
        return tree + listing

    @classmethod
    def from_rows(cls, rows) -> "UnitTable":
        rows = list(rows)   # a DB cursor can only be read once
        units = [Unit(code, name, college, level) for code, name, college, level, src in rows if src == "unit.json"]
        names = {code: name for code, name, _c, _l, src in rows if src == "nccu_units"}
        return cls(units, names)

    def code_for(self, name: str, level: str) -> str | None:
        """資訊科學系 + 碩士 -> 753; 資訊科學系碩士班 -> 753; a 3-character code passes through."""
        s = _n(name)
        if re.fullmatch(r"[0-9A-Z]{3}", s):
            return s
        m = re.search(r"[（(]([0-9A-Z]{3})[)）]", s)       # 全人 doubleMajor carries the code
        if m:
            return m.group(1)
        base = _LEVEL_SUFFIX.sub("", s)
        for key in ((s, level), (base, level)):
            if key in self.by_name:
                return self.by_name[key].code
        hits = {u.code for (nm, lv), u in self.by_name.items() if lv == level and (base in nm or nm in base)}
        if len(hits) == 1:
            return hits.pop()
        # 在職專班 and programs missing from the tree: the school unit list has their exact name
        return self.by_listed_name.get(s) if level != "學士" or s in self.by_listed_name else None

    def dept(self, code: str, level: str | None = None) -> Dept | None:
        u = self.by_code.get(code)
        if u is None:
            return None
        if level and (_n(u.name), level) in self.by_name:
            u = self.by_name[(_n(u.name), level)]
        return Dept(u.code, u.college, u.level)

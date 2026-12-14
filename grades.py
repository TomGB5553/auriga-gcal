"""Midterm grades in Auriga ("Mes notes intermédiaires"), and which are new.

fetch_timetable.py opens the page and saves the table the SPA loads to
raw_grades.json. sync_to_gcal.py compares it with grades_seen.json and says
"no new grade" / "N new grades" in the refresh banner. A grade counts as new
when its exam wasn't listed before, or was listed without a mark and now has
one. The mark itself is not put in the banner (banners show on the lock
screen); run `python grades.py` to see it.

    python grades.py      # list what raw_grades.json holds, marking new ones
"""
from __future__ import annotations

import json
from dataclasses import dataclass

import config


@dataclass(frozen=True)
class Grade:
    id: int
    code: str
    caption: str
    mark: float | None

    def short_name(self) -> str:
        # Captions can carry a long exam description after " - ".
        name = self.caption.split(" - ")[0].strip() or self.code
        return name if len(name) <= 40 else name[:39] + "…"


def _caption(v) -> str:
    if isinstance(v, dict):
        return v.get(config.COURSE_LANG) or next((x for x in v.values() if x), "")
    return "" if v is None else str(v)


def _leaf_fields(columns: list[dict]) -> list[str]:
    out: list[str] = []
    for c in columns:
        kids = c.get("children") or []
        out += _leaf_fields(kids) if kids else [c["field"]]
    return out


def parse_search_result(data: dict) -> list[dict]:
    """Turn the searchResult response (nested column definitions + positional
    rows) into plain dicts, locating values by field name."""
    content = data["content"]
    flat = _leaf_fields(content["columns"])
    if not all(len(row) == len(flat) for row in content["lines"]):
        raise ValueError(f"grade rows don't match columns {flat}")
    out = []
    for row in content["lines"]:
        cell = dict(zip(flat, row))
        mark = cell.get("mark")
        if cell.get("isNonMarked"):
            mark = None
        out.append({
            "id": cell["internalMainEntityId"],
            "code": cell.get("code") or "",
            "caption": _caption(cell.get("caption")),
            "mark": mark,
        })
    return out


def load() -> list[Grade] | None:
    """None when this run didn't fetch grades (failed or skipped)."""
    if not config.GRADES_DUMP.exists():
        return None
    return [Grade(**g) for g in json.loads(config.GRADES_DUMP.read_text())]


def _load_seen() -> dict[str, float | None] | None:
    if not config.GRADES_SEEN_FILE.exists():
        return None
    return json.loads(config.GRADES_SEEN_FILE.read_text())


def _is_new(g: Grade, seen: dict) -> bool:
    if g.mark is None:
        return False        # nothing published yet
    return str(g.id) not in seen or seen[str(g.id)] != g.mark


def new_ones(current: list[Grade]) -> list[Grade]:
    seen = _load_seen()
    if seen is None:
        # First ever check: take what's there as the baseline instead of
        # announcing every past grade as "new".
        mark_seen(current)
        return []
    return [g for g in current if _is_new(g, seen)]


def mark_seen(grades: list[Grade]) -> None:
    seen = _load_seen() or {}
    seen.update({str(g.id): g.mark for g in grades})
    config.GRADES_SEEN_FILE.write_text(json.dumps(seen, indent=1, sort_keys=True))


if __name__ == "__main__":
    cur = load()
    if cur is None:
        raise SystemExit(f"{config.GRADES_DUMP.name} missing -- run fetch_timetable.py first.")
    seen = _load_seen() or {}
    print(f"{len(cur)} grade(s)")
    for g in cur:
        flag = "NEW" if _is_new(g, seen) else "   "
        print(" -", flag, f"{g.mark if g.mark is not None else '—':>5}", g.short_name())

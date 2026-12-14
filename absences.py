"""Absences recorded in Auriga ("Mes absences"), and which ones are new.

fetch_timetable.py opens the absences page and saves the table the SPA loads
to raw_absences.json. sync_to_gcal.py then compares it with
absences_seen.json and says "no new absence" / "N new absences" in the
refresh banner.

    python absences.py      # list what raw_absences.json holds, marking new ones
"""
from __future__ import annotations

import datetime as dt
import json
from dataclasses import dataclass
from zoneinfo import ZoneInfo

import config

_LOCAL_TZ = ZoneInfo(config.TIMEZONE)


@dataclass(frozen=True)
class Absence:
    id: int
    start: str          # ISO-8601 UTC, as Auriga sends it
    course: str
    reason: str         # e.g. "Not excused"

    def describe(self) -> str:
        t = dt.datetime.fromisoformat(self.start.replace("Z", "+00:00")).astimezone(_LOCAL_TZ)
        bits = [t.strftime("%a %d %b %H:%M"), self.course or "?"]
        if self.reason:
            bits.append(f"({self.reason})")
        return " ".join(bits)


def _caption(v) -> str:
    if isinstance(v, dict):
        return v.get(config.COURSE_LANG) or next((x for x in v.values() if x), "")
    return "" if v is None else str(v)


def parse_search_result(data: dict) -> list[dict]:
    """Turn the searchResult response (column definitions + positional rows)
    into plain dicts, locating each value by its column's field name so a
    re-ordered table doesn't break this."""
    content = data["content"]
    fields = [c["field"] for c in content["columns"]]
    # "intervention" expands to two cells (startDateTime, endDateTime); every
    # other column is one cell. Build the flat cell list accordingly.
    flat: list[str] = []
    for c in content["columns"]:
        kids = [k["field"] for k in c.get("children") or []]
        if c["field"] == "intervention" and kids:
            flat += kids
        else:
            flat.append(c["field"])
    if not all(len(row) == len(flat) for row in content["lines"]):
        raise ValueError(f"absence rows don't match columns {fields}")
    out = []
    for row in content["lines"]:
        cell = dict(zip(flat, row))
        out.append({
            "id": cell["internalMainEntityId"],
            "start": cell.get("startDateTime"),
            "course": _caption(cell.get("pedagogicalUnit")),
            "reason": _caption(cell.get("absenceReason")),
        })
    return out


def load() -> list[Absence] | None:
    """None when this run didn't fetch absences (failed or skipped)."""
    if not config.ABSENCES_DUMP.exists():
        return None
    return [Absence(**a) for a in json.loads(config.ABSENCES_DUMP.read_text())]


def _load_seen() -> set[int] | None:
    if not config.ABSENCES_SEEN_FILE.exists():
        return None
    return set(json.loads(config.ABSENCES_SEEN_FILE.read_text()))


def new_ones(current: list[Absence]) -> list[Absence]:
    seen = _load_seen()
    if seen is None:
        # First ever check: take what's there as the baseline instead of
        # announcing every past absence as "new".
        mark_seen(current)
        return []
    return [a for a in current if a.id not in seen]


def mark_seen(absences: list[Absence]) -> None:
    seen = _load_seen() or set()
    seen |= {a.id for a in absences}
    config.ABSENCES_SEEN_FILE.write_text(json.dumps(sorted(seen)))


if __name__ == "__main__":
    cur = load()
    if cur is None:
        raise SystemExit(f"{config.ABSENCES_DUMP.name} missing -- run fetch_timetable.py first.")
    seen = _load_seen() or set()
    print(f"{len(cur)} absence(s)")
    for a in cur:
        print(" -", "NEW" if a.id not in seen else "   ", a.describe())

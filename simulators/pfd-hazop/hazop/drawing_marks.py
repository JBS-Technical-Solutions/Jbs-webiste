"""Small marks printed beside a P&ID symbol: FC / FO under a valve, HH / H / L / LL beside an instrument."""

from __future__ import annotations

import re
from typing import Any

FAIL_WORDS = {"FC": "closed", "FO": "open"}
ALARM_WORDS = {"HH", "H", "L", "LL"}


def _center(item: dict[str, Any]) -> tuple[float, float]:
    return (float(item["x0"]) + float(item["x1"])) / 2, (float(item["y0"]) + float(item["y1"])) / 2


def _marks(items: list[dict[str, Any]], words: set[str]) -> list[tuple[str, float, float]]:
    found = []
    for item in items:
        text = re.sub(r"[^A-Z]", "", str(item.get("t") or "").upper())
        if text in words and len(str(item.get("t") or "").strip()) <= len(text) + 1:
            found.append((text, *_center(item)))
    return found


def add_drawing_marks(valves: list[dict[str, Any]], instruments: list[dict[str, Any]], pages: dict[int, list[dict[str, Any]]]) -> None:
    """Set valve["fail"] and instrument["alarms"] from the marks nearest to each symbol."""
    for page, items in pages.items():
        page_valves, page_instruments = (
            [g for g in group if g.get("page") == page and g.get("x") is not None and g.get("y") is not None] for group in (valves, instruments)
        )
        # Check and relief valves have no actuator, so a mark beside them belongs to another valve.
        passive = [v for v in page_valves if v.get("role") in {"check", "psv"} or str(v.get("tag") or "").split("-")[0] in {"CK", "NRV", "PSV", "PRV"}]
        page_valves = [v for v in page_valves if v not in passive]
        for valve in passive:
            valve["fail"] = ""
        # The valve body sits just below its tag bubble, with the fail position under the body.
        fails = _marks(items, set(FAIL_WORDS)) if page_valves else []
        pairs = sorted(
            (abs(float(v["x"]) - x) + abs(y - float(v["y"]) - 24), i, k)
            for i, v in enumerate(page_valves)
            for k, (_word, x, y) in enumerate(fails)
            if abs(float(v["x"]) - x) <= 28 and 4 <= y - float(v["y"]) <= 46
        )
        done_valves: set[int] = set()
        done_marks: set[int] = set()
        for _distance, i, k in pairs:
            if i in done_valves or k in done_marks:
                continue
            done_valves.add(i)
            done_marks.add(k)
            page_valves[i]["fail"] = FAIL_WORDS[fails[k][0]]
        for i, valve in enumerate(page_valves):
            # A value picked up from the text around the valve is dropped when every mark there belongs to another valve.
            around = [k for k, (_word, x, y) in enumerate(fails) if abs(float(valve["x"]) - x) <= 60 and abs(float(valve["y"]) - y) <= 60]
            if i not in done_valves and around and done_marks.issuperset(around):
                valve["fail"] = ""
        for word, x, y in _marks(items, ALARM_WORDS) if page_instruments else []:
            near = min(page_instruments, key=lambda g: (float(g["x"]) - x) ** 2 + (float(g["y"]) - y) ** 2)
            dx, dy = x - float(near["x"]), y - float(near["y"])
            if 4 <= dx <= 28 and abs(dy) <= 18:
                near["alarms"] = sorted({*(near.get("alarms") or []), word})

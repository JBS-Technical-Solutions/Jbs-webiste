"""Small marks printed beside a P&ID symbol: FC / FO under a valve, HH / H / L / LL beside an instrument."""

from __future__ import annotations

import math
import re
from typing import Any

from .tags import VALVE_PREFIXES, find_complete_tags, norm_tag, tag_prefix

FAIL_WORDS = {"FC": "closed", "FO": "open"}
ALARM_WORDS = {"HH", "H", "L", "LL"}
CLOSED_WORDS = {"NC", "NNF", "CSC", "LC", "NORMALLYCLOSED", "NORMALCLOSED", "LOCKCLOSED", "LOCKEDCLOSED", "CARSEALCLOSED", "CARSEALEDCLOSED"}
# Valves on these branches are shut in normal operation by their purpose.
BRANCH_ROLES = {"bypass", "drain", "vent", "psv"}
BRANCH_PREFIXES = {"BDV", "PSV", "PRV"}
# A control or check valve on the flow path is never shut in normal operation. A closed mark beside it belongs to a neighbour.
ALWAYS_OPEN = {"FV", "PV", "TV", "LV", "FCV", "PCV", "TCV", "LCV", "CK", "NRV"}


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


def _closed_marks(items: list[dict[str, Any]]) -> list[tuple[float, float]]:
    found = []
    for item in items:
        text = re.sub(r"[^A-Z0-9]", "", str(item.get("t") or "").upper())
        if text in CLOSED_WORDS:
            found.append(_center(item))
    return found


def _spot(valve: dict[str, Any], items: list[dict[str, Any]]) -> tuple[float, float] | None:
    """Where a valve sits on its sheet. A valve added without coordinates is looked up by its tag."""
    try:
        return float(valve["x"]), float(valve["y"])
    except (KeyError, TypeError, ValueError):
        tag = norm_tag(valve.get("tag"))
        return next((_center(i) for i in items if tag in {norm_tag(t) for t in find_complete_tags(str(i.get("t") or ""))}), None)


def _shut_on_drawing(valve: dict[str, Any], pages: dict[int, list[dict[str, Any]]]) -> bool:
    """True when a closed mark is printed beside this valve and no other valve is closer to it."""
    try:
        items = pages.get(int(valve.get("page"))) or []
    except (TypeError, ValueError):
        return False
    marks = _closed_marks(items)
    here = _spot(valve, items) if marks else None
    if here is None:
        return False
    tag = norm_tag(valve.get("tag"))
    others = []
    for item in items:
        text = str(item.get("t") or "")
        tags = {norm_tag(t) for t in find_complete_tags(text)}
        prefix = re.sub(r"[^A-Z]", "", text.upper())
        if any(t != tag and tag_prefix(t) in VALVE_PREFIXES - ALWAYS_OPEN for t in tags) or (
            not tags and len(text.strip()) <= 4 and prefix in VALVE_PREFIXES - ALWAYS_OPEN - {tag_prefix(tag)}
        ):
            others.append(_center(item))
    for mark in marks:
        gap = math.dist(here, mark)
        if gap <= 50 and all(math.dist(other, mark) >= gap for other in others):
            return True
    return False


def check_normally_closed(valves: list[dict[str, Any]], pages: dict[int, list[dict[str, Any]]]) -> list[str]:
    """Drop normally_closed from valves on the flow path when the drawing does not show it.

    Such a valve gets no closure cause, so a fail-closed mark taken for normally closed would hide real causes.
    Returns a review sentence for the valves where a real mark may have been missed.
    """
    unsure = []
    for valve in valves:
        if not isinstance(valve, dict) or not valve.get("normally_closed"):
            continue
        role, prefix = str(valve.get("role") or "").lower(), tag_prefix(valve.get("tag"))
        if role in BRANCH_ROLES or prefix in BRANCH_PREFIXES:
            continue
        if str(valve["normally_closed"]).strip().lower() in {"false", "no", "0"}:
            valve["normally_closed"] = False
            continue
        always_open = prefix in ALWAYS_OPEN or role in {"control", "check"}
        if not always_open and _shut_on_drawing(valve, pages):
            continue
        valve["normally_closed"] = False
        if not always_open and not valve.get("fail"):
            unsure.append(str(valve.get("tag") or ""))
    if not unsure:
        return []
    return [f"{', '.join(dict.fromkeys(unsure))} was read as normally closed, but no NC, NNF, CSC or LC mark was found beside it on the P&ID. It is treated as normally open. Check the drawing."]

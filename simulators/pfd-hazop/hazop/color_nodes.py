"""Turn coloured P&ID markings into HAZOP nodes.

One colour is one node (Rule_HAZOP). Everything the marking runs through belongs to the node:
equipment, valves, instruments and lines. A node that leaves a sheet through an off-page connector
is followed onto the sheet where the same connector comes in. When a P&ID carries no marking, nothing
here applies and the program builds its own nodes from the PFD paths.
"""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any

from .color_sheets import MASK_SCALE, ColorScan, Sheet
from .tags import (
    EQUIP_PREFIXES,
    VALVE_PREFIXES,
    dominant_loop_length,
    find_complete_tags,
    keep_drawing_tag,
    norm_tag,
    tag_area,
    tag_prefix,
)

ATTACH_PT = 62.0  # Instrument reached along leaders, or sitting on equipment of the node.
VALVE_PT = 34.0  # Valves sit on the line, so they must be close to the marking.
SURE_PT = 26.0
EQUIP_PT = 125.0  # Equipment label reached through the equipment outline.
CONNECTOR_PT = 34.0

EQUIP_LABEL = re.compile(r"(?<![A-Z0-9])((?:MBF|HBG|HAP|[EFRCDVKPHT])-\d{3,5})((?:[A-Z](?![A-Z]))?(?:/[A-Z])*)")
LINE_NO = re.compile(r"(\d+(?:\.\d+)?(?:/\d+)?)[\"'′″”*]*-?([A-Z]{1,4})-(\d{3,6})-([A-Z0-9]{2,6})")
SHEET_REF = re.compile(r"P&?[I1]D[-_ ]*([0-9]{2,4}[A-Z]?)")
CONTROL_PREFIXES = {"FV", "PV", "TV", "LV", "FCV", "PCV", "TCV", "LCV", "CV"}
ISOLATION_PREFIXES = {"XV", "HV", "SDV", "MOV", "AV", "GV", "VB", "BDV"}


def _center(it: dict[str, Any]) -> tuple[float, float]:
    return (float(it["x0"]) + float(it["x1"])) / 2, (float(it["y0"]) + float(it["y1"])) / 2


def _base(tag: str) -> str:
    m = re.match(r"^([A-Z]{1,4}-\d{3,5})", norm_tag(tag))
    return m.group(1) if m else norm_tag(tag)


def reach_map(mask: Any, ink: Any, limit_pt: float) -> Any:
    """Distance (in points) from the marking, travelling only along drawn ink.

    Heavy ink is process pipe, so an unmarked branch line is followed at half speed. Leaders, valve
    bodies and bubbles are thin and are followed at full speed.
    """
    import cv2
    import numpy as np

    kernel = np.ones((3, 3), np.uint8)
    ink8 = cv2.dilate(ink.astype(np.uint8), kernel)  # closes the gaps of dashed leaders
    heavy = cv2.dilate(cv2.morphologyEx(ink.astype(np.uint8), cv2.MORPH_OPEN, kernel), kernel)
    light = ink8 & (1 - heavy)
    front = mask.astype(np.uint8)
    outside = np.zeros(mask.shape, np.uint16)  # steps spent outside the reached area
    steps = int(limit_pt * MASK_SCALE)
    for step in range(1, steps + 1):
        outside += front ^ 1
        front = cv2.bitwise_or(front, cv2.bitwise_and(cv2.dilate(front, kernel), ink8 if step % 2 == 0 else light))
    out = outside.astype("float32") / MASK_SCALE
    out[front == 0] = np.inf
    return out


def _near(field: Any, it: dict[str, Any], pad: float) -> float:
    h, w = field.shape
    x0 = max(0, int((float(it["x0"]) - pad) * MASK_SCALE))
    x1 = min(w, int((float(it["x1"]) + pad) * MASK_SCALE) + 1)
    y0 = max(0, int((float(it["y0"]) - pad) * MASK_SCALE))
    y1 = min(h, int((float(it["y1"]) + pad) * MASK_SCALE) + 1)
    if x0 >= x1 or y0 >= y1:
        return math.inf
    return float(field[y0:y1, x0:x1].min())


def _alongside(air: Any, it: dict[str, Any], gap: float) -> float:
    """Share of a text label's length that has the marking running next to it."""
    h, w = air.shape
    tall = float(it["y1"]) - float(it["y0"]) > float(it["x1"]) - float(it["x0"])
    x0, x1 = max(0, int(float(it["x0"]) * MASK_SCALE)), min(w, int(float(it["x1"]) * MASK_SCALE) + 1)
    y0, y1 = max(0, int(float(it["y0"]) * MASK_SCALE)), min(h, int(float(it["y1"]) * MASK_SCALE) + 1)
    if x0 >= x1 or y0 >= y1:
        return 0.0
    box = air[y0:y1, x0:x1]
    # Measure from the long centre line, so a label that only ends at the marking does not count.
    line = box[:, box.shape[1] // 2] if tall else box[box.shape[0] // 2, :]
    return float((line <= gap).mean())


def _elongated(it: dict[str, Any]) -> bool:
    w, h = float(it["x1"]) - float(it["x0"]), float(it["y1"]) - float(it["y0"])
    return max(w, h) > 2.2 * max(min(w, h), 0.1)


def _sheet_key(text: str) -> str:
    m = SHEET_REF.search(str(text or "").upper().replace(" ", ""))
    return m.group(1) if m else ""


def _split_reference(text: str, keys: set[str]) -> tuple[str, str]:
    """(sheet key, stream number) from connector text such as 140-036-PID-204207 or 211140-034-PID-202C."""
    compact = re.sub(r"[^A-Z0-9&-]", "", str(text or "").upper())
    m = re.search(r"P&?[I1]D[-_]*([0-9][0-9A-Z]*)", compact)
    if not m:
        return "", ""
    tail = m.group(1)
    key = next((k for k in sorted(keys, key=len, reverse=True) if k and tail.startswith(k)), "")
    if not key:
        first = re.match(r"\d{2,3}[A-Z]?", tail)
        key = first.group(0) if first else ""
    rest = re.fullmatch(r"\d{3}", tail[len(key):])
    lead = re.match(r"^(\d{3})(?=\d{3}-|P)", compact)
    return key, rest.group(0) if rest else lead.group(1) if lead else ""


def drawing_numbers(sheets: list[Sheet], pages: dict[int, list[dict[str, Any]]]) -> dict[int, dict[str, str]]:
    """Drawing number printed in the title block of each sheet."""
    out: dict[int, dict[str, str]] = {}
    for sheet in sheets:
        items = pages.get(sheet.page) or []
        best = None
        for it in items:
            x, y = _center(it)
            text = str(it.get("t") or "").upper().replace(" ", "")
            if x < sheet.width * 0.6 or y < sheet.height * 0.85 or not _sheet_key(text):
                continue
            score = (len(text), y)
            if best is None or score > best[0]:
                best = (score, text)
        out[sheet.page] = {"number": best[1] if best else "", "key": _sheet_key(best[1]) if best else ""}
    return out


def _is_reference(text: str) -> bool:
    return bool(re.search(r"(?<![A-Z])(FROM|TO)(?=[^A-Z]|[A-Z]-?\d|[A-Z])", text.upper()) and re.match(r"^\W*(FROM|TO)", text.upper()))


def _connectors(items: list[dict[str, Any]], air: Any, sheet: Sheet, keys: set[str]) -> list[dict[str, Any]]:
    """Off-page connectors touched by the marking: service, stream number, sheet and FROM/TO text."""
    out = []
    for it in items:
        text = " ".join(str(it.get("t") or "").upper().split())
        m = re.match(r"^\W*(FROM|TO)\s*(.+)$", text)
        if not m or len(m.group(2)) < 2 or "BE " in m.group(2)[:4]:
            continue
        x, y = _center(it)
        if x > sheet.width * 0.18 and x < sheet.width * 0.62:
            continue
        if _near(air, it, 0) > CONNECTOR_PT:
            continue
        if any(math.hypot(c["x"] - x, c["y"] - y) < 8 for c in out):
            continue
        number = ref = ""
        service: list[tuple[float, str]] = []
        for other in items:
            if other is it:
                continue
            ox, oy = _center(other)
            word = str(other.get("t") or "").upper().strip()
            if float(other["x1"]) < float(it["x0"]) - 70 or float(other["x0"]) > float(it["x1"]) + 70:
                continue
            up = y - oy
            if not 2 <= up <= 26:
                continue
            compact = word.replace(" ", "")
            if _sheet_key(compact):
                key, stream = _split_reference(compact, keys)
                ref = ref or key
                number = number or stream
            elif re.fullmatch(r"\W*\d{3}\W*", compact):
                number = number or re.sub(r"\D", "", compact)
            elif up > 9 and len(word) <= 30 and re.search(r"[A-Z]{3}", compact) and abs(ox - x) < 75:
                if not LINE_NO.search(compact) and not find_complete_tags(compact) and not re.match(r"^\W*(FROM|TO|NOTE|OTES|\d)", word):
                    if compact not in {t.replace(" ", "") for _x, t in service}:
                        service.append((ox, word))
        out.append(
            {
                "direction": "in" if m.group(1) == "FROM" else "out",
                "place": m.group(2).strip(" ."),
                "service": " ".join(t for _x, t in sorted(service)),
                "number": number,
                "sheet_ref": ref,
                "page": sheet.page,
                "x": round(x, 1),
                "y": round(y, 1),
            }
        )
    return out


def _tag_items(items: list[dict[str, Any]]) -> list[tuple[str, dict[str, Any]]]:
    """Valve and instrument tags with their boxes, best box first."""
    found: dict[str, list[dict[str, Any]]] = {}
    for it in items:
        text = str(it.get("t") or "")
        if len(text) > 40:
            continue
        for tag in find_complete_tags(text):
            if tag_prefix(tag) in EQUIP_PREFIXES or tag_prefix(tag) == "P":
                continue
            found.setdefault(tag, []).append(it)
    return [(tag, it) for tag, boxes in found.items() for it in boxes]


def read_color_nodes(scan: ColorScan, pages: dict[int, list[dict[str, Any]]], known: set[str] | None = None) -> dict[str, Any]:
    """Read the contents of every coloured node and join its sheets.

    pages maps the uploaded page number to its text items; known holds equipment bases from the PFD.
    """
    import pymupdf

    from .color_sheets import _render

    doc = pymupdf.open(scan.clean_pdf)
    numbers = drawing_numbers(scan.sheets, pages)
    keys = {d["key"] for d in numbers.values() if d["key"]}
    trusted = set(known or ()) | _header_equipment(scan.sheets, pages)
    nodes: list[dict[str, Any]] = []
    for color, hex_code in scan.colors.items():
        node: dict[str, Any] = {
            "color": color,
            "hex": hex_code,
            "sheets": [],
            "equipment": [],
            "valves": [],
            "instruments": [],
            "lines": [],
            "connectors": [],
            "branch_valves": [],
            "review": [],
        }
        for sheet in scan.sheets:
            mask = sheet.masks.get(color)
            if mask is None:
                continue
            items = pages.get(sheet.page) or []
            node["sheets"].append({"page": sheet.page, "drawing": numbers[sheet.page]["number"]})
            gray = _render(doc[sheet.index], MASK_SCALE).min(axis=2)
            _read_sheet(node, sheet, mask, gray < 150, items, keys, trusted)
        _clean_tags(node)
        _join_sheets(node, numbers)
        nodes.append(node)
    doc.close()
    nodes.sort(key=lambda n: (n["sheets"][0]["page"], -len(n["equipment"]), n["color"]) if n["sheets"] else (999, 0, ""))
    for i, node in enumerate(nodes, start=1):
        node["id"] = f"NODE-{i}"
    return {"detected": bool(nodes), "nodes": nodes, "drawings": {str(p): d["number"] for p, d in numbers.items()}}


def _read_sheet(node: dict[str, Any], sheet: Sheet, mask: Any, ink: Any, items: list[dict[str, Any]], keys: set[str], trusted: set[str]) -> None:
    import cv2

    h = min(mask.shape[0], ink.shape[0])
    w = min(mask.shape[1], ink.shape[1])
    mask, ink = mask[:h, :w], ink[:h, :w]
    air = cv2.distanceTransform((~mask).astype("uint8"), cv2.DIST_L2, 5) / MASK_SCALE
    reach = reach_map(mask, ink, ATTACH_PT)
    # Bubbles block the way to equipment, so a leader cannot link a node to a neighbour's equipment.
    body = ink.copy()
    for it in items:
        text = re.sub(r"\s+", "", str(it.get("t") or "").upper())
        if find_complete_tags(text) or re.fullmatch(r"\d{4,6}[A-Z]?", text):
            pad = int(5 * MASK_SCALE)
            x0, x1 = int(float(it["x0"]) * MASK_SCALE) - pad, int(float(it["x1"]) * MASK_SCALE) + pad
            y0, y1 = int(float(it["y0"]) * MASK_SCALE) - pad, int(float(it["y1"]) * MASK_SCALE) + pad
            body[max(0, y0) : max(0, y1), max(0, x0) : max(0, x1)] = False
    reach_eq = reach_map(mask, body, EQUIP_PT)

    seen_eq: dict[str, tuple[float, dict[str, Any]]] = {}
    for it in items:
        text = re.sub(r"\s+", "", str(it.get("t") or "").upper())
        if _is_reference(text) or LINE_NO.search(text) or len(text) > 24:
            continue
        for m in EQUIP_LABEL.finditer(text):
            tag = m.group(1) + (m.group(2) or "")
            if m.group(1) not in trusted and (trusted or m.group(1).startswith("P-") or m.group(0) != text):
                continue
            d = _near(reach_eq, it, 14)
            if d > EQUIP_PT:
                continue
            x, y = _center(it)
            rec = {"tag": tag, "base": m.group(1), "page": sheet.page, "x": round(x, 1), "y": round(y, 1)}
            if tag not in seen_eq or d < seen_eq[tag][0]:
                seen_eq[tag] = (d, rec)
    known = {(e["tag"], e["page"]) for e in node["equipment"]}
    node["equipment"] += [rec for _d, rec in seen_eq.values() if (rec["tag"], rec["page"]) not in known]

    best: dict[str, tuple[float, dict[str, Any]]] = {}
    beside: set[str] = set()
    for tag, it in _tag_items(items):
        d = min(_near(reach, it, 7), _near(air, it, 0) * 2.2)
        if d > (VALVE_PT if tag_prefix(tag) in VALVE_PREFIXES else ATTACH_PT):
            continue
        if tag_prefix(tag) in VALVE_PREFIXES and _elongated(it) and _alongside(air, it, 16) < 0.6:
            beside.add(tag)
            continue
        if tag not in best or d < best[tag][0]:
            best[tag] = (d, it)
    on_sheet = {tag for tag, _it in _tag_items(items) if tag_prefix(tag) in VALVE_PREFIXES}
    loops_in = {tag.split("-")[1] for tag in best if tag_prefix(tag) in VALVE_PREFIXES}
    loops_out = {tag.split("-")[1] for tag in on_sheet} - loops_in
    for tag in [t for t in best if tag_prefix(t) not in VALVE_PREFIXES and t.split("-")[1] in loops_out]:
        # The instrument belongs to a valve that the marking does not cover, such as a bypass valve.
        del best[tag]
    for tag in sorted(beside - set(best)):
        node["review"].append(f"{tag} sits next to the marking on an unmarked branch, so it is not in the node. Check the drawing.")
    reads: dict[str, int] = {}
    for tag, _it in _tag_items(items):
        reads[tag] = reads.get(tag, 0) + 1
    for tag, (d, it) in best.items():
        x, y = _center(it)
        # Overlapping OCR tiles can read one bubble two ways. The reading seen most often stays.
        rivals = [
            t for t, (_d, o) in best.items()
            if t != tag and tag_prefix(t) == tag_prefix(tag) and math.hypot(_center(o)[0] - x, _center(o)[1] - y) < 9
        ]
        if any(reads[t] > reads[tag] for t in rivals):
            continue
        rec = {"tag": tag, "page": sheet.page, "x": round(x, 1), "y": round(y, 1), "distance": round(d, 1), "sure": d <= SURE_PT}
        group = "valves" if tag_prefix(tag) in VALVE_PREFIXES else "instruments"
        if not any(v["tag"] == tag for v in node[group]):
            node[group].append(rec)

    _fill_trains(node, sheet, items, air, reach)

    for it in items:
        m = LINE_NO.search(re.sub(r"\s+", "", str(it.get("t") or "").upper()))
        if not m or _alongside(air, it, 14) < 0.6:
            continue
        line = {"line_number": m.group(0), "service": m.group(2), "number": m.group(3), "spec": m.group(4), "page": sheet.page}
        if not any(ln["number"] == line["number"] for ln in node["lines"]):
            node["lines"].append(line)

    node["connectors"] += _connectors(items, air, sheet, keys)
    _note_branches(node, sheet, items)


LOOKALIKE = {"A": "4", "B": "8", "C": "0GO(", "D": "0O", "E": "F", "F": "E"}


def _note_branches(node: dict[str, Any], sheet: Sheet, items: list[dict[str, Any]]) -> None:
    """Keep valves on a branch that leaves a marked line, so a later closure can still name that path."""
    marked = [v for v in node["valves"] if v.get("page") == sheet.page and v.get("x") is not None]
    if len(marked) < 2:
        return
    lines: list[list[Any]] = []
    for valve in sorted(marked, key=lambda v: float(v["y"])):
        if lines and abs(float(valve["y"]) - float(lines[-1][0])) < 20:
            lines[-1][1].append(valve)
        else:
            lines.append([float(valve["y"]), [valve]])
    known = {str(v.get("tag") or "") for v in node["valves"]}
    seen = {str(v.get("tag") or "") for v in node.get("branch_valves") or []}
    for line_y, valves in lines:
        if len(valves) < 2:
            continue
        xs = [float(v["x"]) for v in valves]
        left, right = min(xs), max(xs)
        for tag, it in _tag_items(items):
            if tag in known or tag in seen or tag_prefix(tag) not in VALVE_PREFIXES or tag_prefix(tag) in {"RO", "PSV", "PRV"}:
                continue
            x, y = _center(it)
            gap = abs(y - line_y)
            if not (left - 5 <= x <= right + 5) or gap < 80 or gap > 180:
                continue
            node["branch_valves"].append({"tag": tag, "page": sheet.page, "x": round(x, 1), "y": round(y, 1), "line_y": round(line_y, 1)})
            seen.add(tag)


def _fill_trains(node: dict[str, Any], sheet: Sheet, items: list[dict[str, Any]], air: Any, reach: Any) -> None:
    """Recover a train letter that OCR read as a look-alike digit, such as 201170 for 20117C."""
    for group in ("valves", "instruments"):
        trains: dict[str, set[str]] = {}
        for v in node[group]:
            m = re.match(r"^([A-Z]+-\d{4,5})([A-Z])$", v["tag"])
            if m and v["page"] == sheet.page:
                trains.setdefault(m.group(1), set()).add(m.group(2))
        for stem, letters in trains.items():
            if len(letters) < 3:
                continue
            prefix, digits = stem.split("-")
            for code in range(ord("A"), ord(max(letters)) + 1):
                letter = chr(code)
                if letter in letters or letter not in LOOKALIKE:
                    continue
                for it in items:
                    text = re.sub(r"[^A-Z0-9(]", "", str(it.get("t") or "").upper())
                    if len(text) != len(digits) + 1 or text[:-1] != digits or text[-1] not in LOOKALIKE[letter]:
                        continue
                    x, y = _center(it)
                    above = [o for o in items if re.sub(r"[^A-Z]", "", str(o.get("t") or "").upper()) == prefix and abs(_center(o)[0] - x) < 12 and 1 < y - _center(o)[1] < 17]
                    d = min(_near(reach, it, 7), _near(air, it, 0) * 2.2)
                    if not above or d > (VALVE_PT if group == "valves" else ATTACH_PT):
                        continue
                    node[group].append({"tag": f"{stem}{letter}", "page": sheet.page, "x": round(x, 1), "y": round(y, 1), "distance": round(d, 1), "sure": False})
                    node["review"].append(f"{stem}{letter} was read as {text} and taken as train {letter}. Check the drawing.")
                    break


def _header_equipment(sheets: list[Sheet], pages: dict[int, list[dict[str, Any]]]) -> set[str]:
    """Equipment named in the title row across the top of the marked sheets."""
    out: set[str] = set()
    for sheet in sheets:
        for it in pages.get(sheet.page) or []:
            text = re.sub(r"\s+", "", str(it.get("t") or "").upper())
            m = EQUIP_LABEL.match(text)
            if m and m.group(0) == text and _center(it)[1] < sheet.height * 0.09:
                out.add(m.group(1))
    return out


def _clean_tags(node: dict[str, Any]) -> None:
    """Drop cut-off OCR readings and report trains with a missing letter."""
    everything = node["equipment"] + node["valves"] + node["instruments"]
    loop_len = dominant_loop_length([t["tag"] for t in everything])
    from collections import Counter

    areas = Counter(tag_area(t["tag"]) for t in everything if tag_area(t["tag"]))
    keep = {a for a, n in areas.items() if n >= max(2, 0.06 * sum(areas.values()))} or set(areas)
    fleet: dict[str, set[str]] = {}
    for t in everything:
        m = re.match(r"^([A-Z]+-\d+)([A-Z])$", t["tag"])
        if m:
            fleet.setdefault(m.group(1), set()).add(m.group(2))
    last_train = max((max(v) for v in fleet.values() if len(v) >= 4), default="A")
    for group in ("valves", "instruments"):
        good = [v for v in node[group] if keep_drawing_tag(v["tag"], keep, loop_len)]
        lettered = {re.sub(r"[A-Z/]+$", "", v["tag"]) for v in good if re.search(r"\d[A-Z/]+$", v["tag"])}
        good = [v for v in good if re.search(r"\d[A-Z/]+$", v["tag"]) or v["tag"] not in lettered]
        trains: dict[str, set[str]] = {}
        for v in good:
            m = re.match(r"^([A-Z]+-\d+)([A-Z])$", v["tag"])
            if m:
                trains.setdefault(m.group(1), set()).add(m.group(2))
        for stem, letters in sorted(trains.items()):
            if len(letters) < 3:
                continue
            # A loop on most trains should be on the last one too; a short A/B/C set can be complete.
            last = max(max(letters), last_train) if len(letters) >= 4 else max(letters)
            missing = [chr(c) for c in range(ord("A"), ord(last) + 1) if chr(c) not in letters]
            if missing:
                node["review"].append(f"{', '.join(stem + m for m in missing)} not read, although {stem}{'/'.join(sorted(letters))} were. Check the drawing.")
        node[group] = good


def _join_sheets(node: dict[str, Any], numbers: dict[int, dict[str, str]]) -> None:
    """Follow the node across sheets through matching off-page connectors."""
    marked = {s["page"] for s in node["sheets"]}
    page_of = {d["key"]: page for page, d in numbers.items() if d["key"]}
    conns = node["connectors"]
    joins: list[dict[str, Any]] = []
    used: set[int] = set()
    for i, a in enumerate(conns):
        if a["direction"] != "out" or i in used:
            continue
        ranked = []
        for j, b in enumerate(conns):
            if b["direction"] != "in" or j in used or b["page"] == a["page"]:
                continue
            same_no = bool(a["number"]) and a["number"] == b["number"]
            to_b = bool(a["sheet_ref"]) and page_of.get(a["sheet_ref"]) == b["page"]
            to_a = bool(b["sheet_ref"]) and page_of.get(b["sheet_ref"]) == a["page"]
            if not (same_no and (to_b or to_a or not a["sheet_ref"] or not b["sheet_ref"])) and not (to_b and to_a):
                continue
            if a["number"] and b["number"] and not same_no:
                continue
            ranked.append((same_no, to_b + to_a, a["service"] == b["service"], -j))
        if not ranked:
            continue
        j = -max(ranked)[3]
        used |= {i, j}
        a["joined_page"], conns[j]["joined_page"] = conns[j]["page"], a["page"]
        joins.append({"from_page": a["page"], "to_page": conns[j]["page"], "number": a["number"] or conns[j]["number"], "service": a["service"] or conns[j]["service"]})
    # A sheet without marking that the node both enters and leaves is still part of the route.
    through: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for i, c in enumerate(conns):
        if i not in used and c["sheet_ref"] and page_of.get(c["sheet_ref"]) not in marked:
            through.setdefault(c["sheet_ref"], {"in": [], "out": []})[c["direction"]].append(c)
    for key, sides in through.items():
        own = {e["base"] for e in node["equipment"]}
        returns = any(b in c["place"].replace(" ", "") for c in sides["in"] for b in own)
        if not returns or not sides["out"]:
            continue
        for c in sides["in"] + sides["out"]:
            c["through"] = key
        for a_page in sorted({c["page"] for c in sides["out"]}):
            for b_page in sorted({c["page"] for c in sides["in"]}):
                joins.append({"from_page": a_page, "to_page": b_page, "number": "", "service": sides["out"][0]["service"], "through": key})
        node["review"].append(f"The marked line passes through drawing {key}, which carries no {node['color'].lower()} marking. Items on that drawing are not in the node.")
    node["connections"] = joins
    for i, c in enumerate(conns):
        if i in used or c.get("through"):
            continue
        page = page_of.get(c["sheet_ref"])
        label = f"{c['service']} {'TO' if c['direction'] == 'out' else 'FROM'} {c['place']}".strip()
        if page in marked and page != c["page"]:
            node["review"].append(f"{label} on sheet {c['page']} points to sheet {page}, but its partner was not read there.")
        else:
            c["boundary"] = True
    linked = {s for j in joins for s in (j["from_page"], j["to_page"])}
    if len(marked) > 1:
        for page in sorted(marked - linked):
            node["review"].append(f"Sheet {page} has the same colour, but its connection to the other sheets was not read.")


def _boundary(node: dict[str, Any], direction: str) -> str:
    """Label of the connector where the node starts or ends."""
    own = {e["base"] for e in node.get("equipment") or []}
    pool = [c for c in node.get("connectors") or [] if c.get("boundary") and c.get("direction") == direction]
    pool = [c for c in pool if not any(b in str(c.get("place") or "").replace(" ", "") for b in own)] or pool
    if not pool:
        return ""
    c = pool[0] if direction == "in" else pool[-1]
    place = str(c.get("place") or "").strip(" /")
    service = str(c.get("service") or "").strip()
    return f"{service} {'FROM' if direction == 'in' else 'TO'} {place}".strip()


def _xy(item: dict[str, Any]) -> tuple[float, float]:
    return float(item.get("x") or 0), float(item.get("y") or 0)


def _owner(node: dict[str, Any], item: dict[str, Any]) -> dict[str, Any] | None:
    """Closest equipment of the node, on the same sheet when possible."""
    named = _base(str(item.get("equipment") or ""))
    pool = [e for e in node["equipment"] if e["base"] == named]
    pool = pool or [e for e in node["equipment"] if e.get("page") == item.get("page")]
    if pool:
        x, y = _xy(item)
        # Trains are drawn left to right, so distance along the sheet decides more than height.
        return min(pool, key=lambda e: abs(_xy(e)[0] - x) + 0.2 * abs(_xy(e)[1] - y))
    page = item.get("page")
    near = {j["to_page"] if j["from_page"] == page else j["from_page"] for j in node.get("connections") or [] if page in (j.get("from_page"), j.get("to_page"))}
    pool = [e for e in node["equipment"] if e.get("page") in near] or node["equipment"]
    return pool[0] if pool else None


def _sequence(node: dict[str, Any], bases: list[str], traced: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, Any], bool, bool]:
    """Flow order of the node equipment, taken from the PFD path that shares most of it."""
    want = set(bases)
    ranked = sorted(
        (p for p in traced if want & set(p.get("equipment_bases") or [])),
        key=lambda p: (-len(want & set(p["equipment_bases"])), len(set(p["equipment_bases"]) - want)),
    )
    seq: list[dict[str, Any]] = []
    path: dict[str, Any] = {}
    whole_start = whole_end = False
    if ranked:
        path = ranked[0]
        full = path.get("sequence") or []
        hits = [i for i, ev in enumerate(full) if ev.get("type") == "equipment" and ev.get("base") in want]
        first, last = hits[0], hits[-1]
        whole_start = not any(ev.get("type") == "equipment" for ev in full[:first])
        whole_end = not any(ev.get("type") == "equipment" for ev in full[last + 1 :])
        while first > 0 and full[first - 1].get("type") != "equipment":
            first -= 1
        while last + 1 < len(full) and full[last + 1].get("type") != "equipment":
            last += 1
        seq = [dict(ev) for ev in full[first : last + 1] if ev.get("type") != "equipment" or ev.get("base") in want]
    page_of = {b: min(int(e.get("page") or 0) for e in node["equipment"] if e["base"] == b) for b in bases}
    for base in bases:
        if any(ev.get("type") == "equipment" and ev.get("base") == base for ev in seq):
            continue
        event = {"type": "equipment", "tag": base, "base": base, "name": ""}
        spots = [i for i, ev in enumerate(seq) if ev.get("type") == "equipment" and page_of.get(ev.get("base"), 0) <= page_of[base]]
        seq.insert(spots[-1] + 1 if spots else len(seq) if not seq else 0, event)
    return seq, path, whole_start, whole_end


def paths_from_color_nodes(color: dict[str, Any], traced: dict[str, Any], designs: dict[str, dict[str, str]]) -> list[dict[str, Any]]:
    """Coloured nodes in the same shape as PFD paths, so the worksheet rules run on them unchanged."""
    from .paths import _mark_bypass_pairs

    out = []
    for node in color.get("nodes") or []:
        for key in ("equipment", "valves", "instruments", "lines", "connectors", "connections", "review", "sheets"):
            node[key] = [v for v in node.get(key) or [] if v]
        node["equipment"] = [{**e, "base": _base(str(e.get("base") or e.get("tag") or ""))} for e in node["equipment"] if isinstance(e, dict) and (e.get("tag") or e.get("base"))]
        if not (node["equipment"] or node["lines"] or node["valves"]):
            continue
        if not node["equipment"]:
            # A node of piping only still needs one item to carry its valves.
            line = str((node["lines"][0] if node["lines"] else {}).get("number") or node.get("color") or "")
            node["equipment"] = [{"tag": f"LINE-{line}", "base": f"LINE-{line}", "page": (node["sheets"] or [{}])[0].get("page")}]
        ordered = sorted(node["equipment"], key=lambda e: (int(e.get("page") or 0), _xy(e)[0]))
        bases = list(dict.fromkeys(e["base"] for e in ordered))
        seq, path, whole_start, whole_end = _sequence(node, bases, traced.get("nodes") or [])
        bases = list(dict.fromkeys(ev["base"] for ev in seq if ev.get("type") == "equipment"))
        # PFD labels are cleaner than OCR, but only apply when the node covers that end of the PFD path.
        feed = ((path.get("feed") or {}).get("label") if whole_start else "") or _boundary(node, "in") or f"{node.get('color')} node"
        outlet = ((path.get("outlet") or {}).get("label") if whole_end else "") or _boundary(node, "out")

        valves, instruments = [], []
        for group, target in (("valves", valves), ("instruments", instruments)):
            for item in node[group]:
                if not isinstance(item, dict) or not item.get("tag"):
                    continue
                tag = norm_tag(item["tag"])
                owner = _owner(node, item) or node["equipment"][0]
                prefix = tag_prefix(tag)
                x, _y = _xy(item)
                side = item.get("side") if item.get("side") in {"inlet", "outlet"} else "outlet" if owner.get("page") == item.get("page") and x > _xy(owner)[0] + 8 else "inlet"
                role = item.get("role") or (
                    "psv" if prefix in {"PSV", "PRV"} else "check" if prefix in {"CK", "NRV"} else "control" if prefix in CONTROL_PREFIXES else "isolation" if prefix in ISOLATION_PREFIXES else "process"
                )
                target.append({
                    **item, "tag": tag, "prefix": prefix, "equipment": owner["base"], "side": side, "role": role,
                    "near": str(item.get("near") or ""), "fail": item.get("fail") or "",
                    "normally_closed": bool(item.get("normally_closed")), "control": prefix in CONTROL_PREFIXES,
                    "alarms": re.findall(r"HH|LL|H|L", str(item.get("alarms") or "").upper()),
                })
        _mark_bypass_pairs(valves)
        pages_for = {b: sorted({int(e.get("page") or 0) for e in node["equipment"] if e["base"] == b}) for b in bases}
        out.append({
            "page": (node["sheets"] or [{}])[0].get("page"),
            "color": node.get("color"),
            "color_node": node,
            "feed": {"label": feed, "side": "left", "direction": "in"},
            "outlet": {"label": outlet, "side": "right", "direction": "out"} if outlet else None,
            "sequence": seq,
            "equipment": bases,
            "equipment_bases": bases,
            "streams": [ev["id"] for ev in seq if ev.get("type") == "stream"],
            "side_branches": [],
            "pid": {
                "equipment_pages": pages_for,
                "valves": valves,
                "symbols": [],
                "instruments": instruments,
                "lines": node["lines"],
                "connectors": [{"text": f"{c.get('service') or ''} {'TO' if c.get('direction') == 'out' else 'FROM'} {c.get('place') or ''}".strip(), "page": c.get("page")} for c in node["connectors"]],
                "designs": {b: designs.get(b, {}) for b in bases},
            },
        })
    return out


def color_designs(paths: list[dict[str, Any]], designs: dict[str, dict[str, str]]) -> dict[str, dict[str, str]]:
    """Design values read by the program, completed by the ones the agent wrote on the PFD paths."""
    out = {b: dict(d) for b, d in designs.items()}
    for path in paths:
        for base, d in ((path.get("pid") or {}).get("designs") or {}).items():
            out.setdefault(base, {}).update({k: v for k, v in (d or {}).items() if v})
    return out


def write_node_images(scan: ColorScan, folder: Path) -> list[str]:
    """Marked sheets for the agent: the whole sheet, then enlarged overlapping tiles."""
    import pymupdf

    folder.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open(scan.marked_pdf)
    files = []
    for sheet in scan.sheets:
        page = doc[sheet.index]
        whole = folder / f"sheet_{sheet.page:02d}.jpg"
        page.get_pixmap(matrix=pymupdf.Matrix(1.6, 1.6), alpha=False).save(whole)
        files.append(whole.name)
        cols, rows = 3, 2
        w, h = sheet.width / cols, sheet.height / rows
        for r in range(rows):
            for c in range(cols):
                clip = pymupdf.Rect(c * w - 30, r * h - 30, (c + 1) * w + 30, (r + 1) * h + 30) & page.rect
                tile = folder / f"sheet_{sheet.page:02d}_r{r + 1}c{c + 1}.jpg"
                page.get_pixmap(matrix=pymupdf.Matrix(3.4, 3.4), clip=clip, alpha=False).save(tile)
                files.append(tile.name)
    doc.close()
    return [f"documents/{folder.name}/{name}" for name in files]

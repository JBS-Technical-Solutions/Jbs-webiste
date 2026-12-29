"""Read the equipment-list workbook built from the uploaded PFD."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from openpyxl import load_workbook

from .tags import norm_tag


def _clean(value: object) -> str:
    return " ".join(str(value or "").split())


def _base(tag: object) -> str:
    m = re.match(r"^([A-Z]{1,4}-\d{3,5})", norm_tag(str(tag or "")))
    return m.group(1) if m else norm_tag(str(tag or ""))


def _num(value: object) -> float | None:
    if isinstance(value, (int, float)):
        return float(value)
    text = _clean(value)
    if not text or text in {"-", "—"}:
        return None
    m = re.search(r"-?\d+(?:\.\d+)?", text)
    if not m:
        return None
    try:
        return float(m.group())
    except ValueError:
        return None


def _pairs(text: str) -> list[tuple[str, str]]:
    pairs = []
    m = re.search(r"Fluid path pairs:\s*([^;]+)", text)
    if not m:
        return pairs
    for part in m.group(1).split(","):
        bits = re.split(r"→|->", part)
        if len(bits) == 2:
            a, b = bits[0].strip(), bits[1].strip()
            if a and b:
                pairs.append((a, b))
    return pairs


def load_equipment_list(path: Path) -> dict[str, Any]:
    wb = load_workbook(path, data_only=True)
    equipment: dict[str, dict[str, Any]] = {}
    if "Equip List" in wb.sheetnames:
        ws = wb["Equip List"]
        rows = list(ws.iter_rows(values_only=True))
        header_i = None
        for i, row in enumerate(rows[:20]):
            cells = [_clean(c).lower() for c in row]
            if any(c.startswith("equipment type") for c in cells):
                header_i = i
                break
        if header_i is not None:
            for row in rows[header_i + 1 :]:
                cells = list(row)
                if len(cells) < 11 or not cells[2] or not cells[5] or not cells[6]:
                    continue
                prefix = _clean(cells[2]).upper()
                if not re.fullmatch(r"[A-Z]{1,4}", prefix):
                    continue
                number = _clean(cells[6]).upper()
                tag = f"{prefix}-{_clean(cells[5])}{number}"
                base = _base(tag)
                comments = _clean(cells[30] if len(cells) > 30 else "")
                item = {
                    "tag": tag,
                    "base": base,
                    "name": _clean(cells[9]),
                    "type": _clean(cells[10]),
                    "area": _clean(cells[11]) if len(cells) > 11 else "",
                    "duty": _num(cells[13]) if len(cells) > 13 else None,
                    "operating_pressure": cells[15] if len(cells) > 15 else None,
                    "operating_temperature": cells[16] if len(cells) > 16 else None,
                    "design_pressure": cells[17] if len(cells) > 17 else None,
                    "design_temperature": cells[18] if len(cells) > 18 else None,
                    "comments": comments,
                    "fluid_pairs": _pairs(comments),
                    "purpose": "",
                    "working_principle": "",
                    "process_role": "",
                }
                prev = equipment.get(base)
                if prev is None or len(item["fluid_pairs"]) > len(prev.get("fluid_pairs") or []):
                    if prev:
                        item["purpose"] = prev.get("purpose") or ""
                        item["working_principle"] = prev.get("working_principle") or ""
                        item["process_role"] = prev.get("process_role") or ""
                    equipment[base] = item
                elif prev and not prev.get("fluid_pairs") and item["fluid_pairs"]:
                    prev["fluid_pairs"] = item["fluid_pairs"]

    if "Equipment Purpose" in wb.sheetnames:
        ws = wb["Equipment Purpose"]
        rows = list(ws.iter_rows(values_only=True))
        if rows:
            header = [_clean(c).lower() for c in rows[0]]
            idx = {name: i for i, name in enumerate(header)}
            for row in rows[1:]:
                cells = list(row)
                tag = _clean(cells[idx.get("tag", 0)]) if cells else ""
                if not tag:
                    continue
                base = _base(tag)
                item = equipment.setdefault(base, {"tag": tag, "base": base})
                purpose = _clean(cells[idx.get("purpose", 4)]) if len(cells) > 4 else ""
                if purpose and (not item.get("purpose") or len(purpose) > len(item.get("purpose") or "")):
                    item["purpose"] = purpose
                    item["working_principle"] = _clean(cells[idx.get("working principle", 5)]) if len(cells) > 5 else ""
                    item["process_role"] = _clean(cells[idx.get("process role", 6)]) if len(cells) > 6 else ""
                name = _clean(cells[idx.get("name", 2)]) if len(cells) > 2 else ""
                kind = _clean(cells[idx.get("kind", 3)]) if len(cells) > 3 else ""
                if name and not item.get("name"):
                    item["name"] = name
                if kind:
                    item["kind"] = kind.lower()

    streams: dict[str, dict[str, Any]] = {}
    if "Stream Description" in wb.sheetnames:
        ws = wb["Stream Description"]
        rows = list(ws.iter_rows(values_only=True))
        if rows:
            header = [_clean(c).lower() for c in rows[0]]
            idx = {name: i for i, name in enumerate(header)}
            for row in rows[1:]:
                cells = list(row)
                sid = _clean(cells[0]) if cells else ""
                if not sid:
                    continue
                streams[sid] = {
                    "id": sid,
                    "origin": _clean(cells[idx.get("origin", 1)]) if len(cells) > 1 else "",
                    "destination": _clean(cells[idx.get("destination", 2)]) if len(cells) > 2 else "",
                    "composition": _clean(cells[idx.get("composition", 3)]) if len(cells) > 3 else "",
                    "purpose": _clean(cells[idx.get("process purpose", 4)]) if len(cells) > 4 else "",
                }

    system: dict[str, Any] = {"overall": "", "facility": "", "process": "", "area": "", "areas": {}}
    if "System Purpose" in wb.sheetnames:
        ws = wb["System Purpose"]
        section = ""
        buckets: dict[str, list[str]] = {"overall": [], "facility": [], "process": [], "area": []}
        columns: list[list[str]] = []  # Areas stand side by side: a row of names, then a row of summaries.
        for row in ws.iter_rows(values_only=True):
            text = _clean(row[0] if row else "")
            if not text:
                continue
            low = text.lower()
            if low.startswith("1. overall"):
                section = "overall"
                continue
            if low.startswith("1b. facility"):
                section = "facility"
                continue
            if low.startswith("2. process"):
                section = "process"
                continue
            if low.startswith("2b. area"):
                section = "area"
                continue
            if re.match(r"^\d", low) and len(text) < 40:
                section = ""
                continue
            if section:
                buckets[section].append(text)
            if section == "area":
                columns.append([_clean(c) for c in row])
        for key, vals in buckets.items():
            system[key] = " ".join(vals)
        if len(columns) >= 2:
            system["areas"] = {name: text for name, text in zip(columns[0], columns[1]) if name and text}
        if not system["overall"] and rows_title(ws):
            system["title"] = rows_title(ws)
        else:
            system["title"] = rows_title(ws)

    return {"equipment": equipment, "streams": streams, "system": system, "path": str(path)}


def rows_title(ws: Any) -> str:
    for row in ws.iter_rows(min_row=1, max_row=1, values_only=True):
        return _clean(row[0] if row else "")
    return ""


def lookup_equipment(elist: dict[str, Any], tag: str) -> dict[str, Any]:
    return (elist.get("equipment") or {}).get(_base(tag)) or {}


def fluid_pairs(elist: dict[str, Any]) -> dict[str, list[tuple[str, str]]]:
    out: dict[str, list[tuple[str, str]]] = {}
    for base, item in (elist.get("equipment") or {}).items():
        pairs = item.get("fluid_pairs") or []
        if pairs:
            out[base] = pairs
    return out

#!/usr/bin/env python3
"""Build per-area purpose summaries from an Equipment List workbook.

Used by System Purpose sheet: one column per facility Area/Module.
Sources:
  - Equip List ``Module or/and Area`` (title-block area)
  - Equipment Purpose (tag, name, kind, purpose, process role)
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Optional

from openpyxl import load_workbook

NOT_AVAILABLE = "Not Available in PFD Data"

# Equip List template (same as gather_system_data)
EQUIP_HEADER_ROW = 9
EQUIP_DATA_START = 10
_EQUIP_COLS_BASE = {
    "equipment_type": 2,
    "equipment_modifier": 3,
    "system": 5,
    "number": 6,
    "description": 9,
    "module": 11,  # MODULE or/and AREA (before PFD Number insert)
}

# A101 → Area-A1 (01 = 1st PFD of area A1); A102 → Area-A1; A201 → Area-A2
_SHEET_AREA_CODE = re.compile(r"(?<![A-Z0-9])A(\d)(\d{2})(?![A-Z0-9])", re.I)


def _area_from_sheet_code(text: Optional[str]) -> Optional[str]:
    """A101 / PFD-61712-A101 → Area-A1."""
    if not text:
        return None
    m = _SHEET_AREA_CODE.search(str(text).upper())
    if not m:
        return None
    return f"Area-A{m.group(1)}"


def _equip_cols(ws) -> dict[str, int]:
    header = ws.cell(EQUIP_HEADER_ROW, 2).value
    if isinstance(header, str) and header.strip().lower() == "pfd number":
        shifted = {
            key: (col + 1 if col >= 2 else col) for key, col in _EQUIP_COLS_BASE.items()
        }
        shifted["pfd_number"] = 2
        return shifted
    return dict(_EQUIP_COLS_BASE)


def _as_str(v: Any) -> Optional[str]:
    if v is None:
        return None
    s = str(v).strip()
    return s or None


def _build_tag(ws, row: int, cols: dict[str, int]) -> Optional[str]:
    et = _as_str(ws.cell(row, cols["equipment_type"]).value) or ""
    mod = _as_str(ws.cell(row, cols["equipment_modifier"]).value) or ""
    system = _as_str(ws.cell(row, cols["system"]).value) or ""
    number = _as_str(ws.cell(row, cols["number"]).value) or ""
    if not et or not number:
        return None
    letter = f"{et}{mod}" if mod else et
    return f"{letter}-{system}{number}" if system else f"{letter}-{number}"


def _norm_tag(tag: Optional[str]) -> str:
    if not tag:
        return ""
    return re.sub(r"\s+", "", tag.strip().upper())


def _normalize_module_label(area: Optional[str]) -> Optional[str]:
    """Collapse Module/Area labels onto Area-A1 / Area-A2 / Area-A3 when possible.

    Module-300 / Area-300 → Area-A3 (hundreds digit = facility area).
    Already-canonical Area-A1 kept as-is.
    """
    if not area:
        return None
    text = re.sub(r"\s+", " ", str(area).strip())
    m_a = re.match(r"(?i)^Area-A(\d+)$", text)
    if m_a:
        return f"Area-A{m_a.group(1)}"
    # Area-100 / Module-300 → Area-A1 / Area-A3
    m_h = re.match(r"(?i)^(?:module|area)[\s\-_/]*([1-9])00$", text.replace(" ", ""))
    if m_h:
        return f"Area-A{m_h.group(1)}"
    m = re.match(r"(?i)^(?:module|area)[\s\-_/]*([A-Z]?\d{2,4})$", text)
    if m:
        token = m.group(1).upper()
        if re.fullmatch(r"[1-9]00", token):
            return f"Area-A{token[0]}"
        return f"Area-{token}"
    return text


def _norm_area_key(area: Optional[str]) -> str:
    if not area or not str(area).strip():
        return "__unassigned__"
    normalized = _normalize_module_label(area) or str(area).strip()
    return re.sub(r"\s+", " ", normalized).upper()


def _area_label(key: str, raw: Optional[str]) -> str:
    if key == "__unassigned__":
        return "Unassigned (area not stated on PFD)"
    return (_normalize_module_label(raw) or raw or key).strip()


def _iter_equip_list_sheets(wb):
    """Yield every Equip List sheet — multipage workbooks use Page 1/3/5…"""
    named = _find_sheet(wb, "Equip List", "Equipment List")
    if named is not None:
        yield named
        return
    for name in wb.sheetnames:
        nl = name.strip().lower()
        if nl.startswith("page ") or nl in {"equip list", "equipment list"}:
            yield wb[name]


def _first_sentence(text: str, *, max_len: int = 220) -> str:
    t = re.sub(r"\s+", " ", (text or "").strip())
    if not t:
        return ""
    m = re.match(r"(.+?[.!?])(?:\s|$)", t)
    s = m.group(1).strip() if m else t
    if len(s) > max_len:
        s = s[: max_len - 1].rstrip(" ,;") + "…"
    return s


def _find_sheet(wb, *candidates: str):
    lower = {n.strip().lower(): n for n in wb.sheetnames}
    for c in candidates:
        if c.lower() in lower:
            return wb[lower[c.lower()]]
    for n in wb.sheetnames:
        nl = n.strip().lower()
        for c in candidates:
            if c.lower() in nl:
                return wb[n]
    return None


def _sheet_drawing_hint(ws) -> Optional[str]:
    """Pull PFD-61712-A101 (etc.) from the revision note row when present."""
    for r in range(1, 6):
        for c in range(1, 16):
            v = ws.cell(r, c).value
            if isinstance(v, str) and _SHEET_AREA_CODE.search(v.upper()):
                return v
    return None


def _read_equip_modules(wb) -> dict[str, Optional[str]]:
    """tag_key → module/area string from all Equip List / Page sheets.

    Prefer drawing sheet-code Area-A1/A2/A3 (A101/A201/A301) so multipage
    uploads get one column per facility area. Else Module column (Module-300
    normalized to Area-300).
    """
    out: dict[str, Optional[str]] = {}
    for ws in _iter_equip_list_sheets(wb):
        cols = _equip_cols(ws)
        # Discover module / PFD Number columns by header text if present
        for c in range(1, min(40, (ws.max_column or 1) + 1)):
            h = ws.cell(EQUIP_HEADER_ROW, c).value
            if not isinstance(h, str):
                continue
            hl = h.strip().lower()
            if "module" in hl and "area" in hl:
                cols["module"] = c
            elif hl in {"module", "area", "module/area"}:
                cols["module"] = c
            elif hl == "pfd number":
                cols["pfd_number"] = c

        sheet_area = _area_from_sheet_code(_sheet_drawing_hint(ws))
        for row in range(EQUIP_DATA_START, (ws.max_row or EQUIP_DATA_START) + 1):
            tag = _build_tag(ws, row, cols)
            if not tag:
                continue
            # Prefer title-block Module/Area (Area-300 → Area-A3). Sheet codes like
            # A801 would otherwise invent Area-A8 for the same facility area.
            module = None
            if "module" in cols:
                module = _normalize_module_label(
                    _as_str(ws.cell(row, cols["module"]).value)
                )
            if not module and "pfd_number" in cols:
                module = _area_from_sheet_code(
                    _as_str(ws.cell(row, cols["pfd_number"]).value)
                )
            if not module:
                module = sheet_area
            key = _norm_tag(tag)
            # Keep first strong assignment; don't overwrite Area-A1 with blank
            if key in out and out[key] and not module:
                continue
            if key in out and out[key] and module and out[key].startswith("Area-A"):
                continue
            out[key] = module
    return out


def _read_equipment_purpose_rows(wb) -> list[dict[str, Any]]:
    ws = _find_sheet(wb, "Equipment Purpose")
    if ws is None:
        return []
    headers = [c.value for c in next(ws.iter_rows(min_row=1, max_row=1))]
    idx = {str(h).strip(): i for i, h in enumerate(headers) if h}

    def col(*names: str) -> Optional[int]:
        for n in names:
            if n in idx:
                return idx[n]
        lower = {str(k).lower(): v for k, v in idx.items()}
        for n in names:
            if n.lower() in lower:
                return lower[n.lower()]
        return None

    i_tag = col("Tag")
    i_name = col("Name")
    i_kind = col("Kind")
    i_purpose = col("Purpose")
    i_role = col("Process Role")
    i_pfd = col("PFD Number", "PFD", "Drawing")
    i_area = col("Area", "Module", "MODULE or/and AREA")
    if i_tag is None:
        return []

    rows: list[dict[str, Any]] = []
    for row in ws.iter_rows(min_row=2, values_only=True):
        tag = row[i_tag] if i_tag < len(row) else None
        if not tag:
            continue
        pfd_val = row[i_pfd] if i_pfd is not None and i_pfd < len(row) else None
        area_val = row[i_area] if i_area is not None and i_area < len(row) else None
        rows.append(
            {
                "tag": str(tag),
                "name": str(row[i_name]) if i_name is not None and row[i_name] else None,
                "kind": str(row[i_kind]) if i_kind is not None and row[i_kind] else None,
                "purpose": str(row[i_purpose])
                if i_purpose is not None and row[i_purpose]
                else "",
                "process_role": str(row[i_role])
                if i_role is not None and row[i_role]
                else "",
                "pfd_number": str(pfd_val) if pfd_val else None,
                "area_hint": str(area_val) if area_val else None,
            }
        )
    return rows


def _compose_summary(
    *,
    area_label: str,
    area_stated: bool,
    equipment_rows: list[dict[str, Any]],
) -> str:
    n_eq = len(equipment_rows)
    if area_stated:
        lead = (
            f"{area_label} contains {n_eq} equipment item"
            f"{'s' if n_eq != 1 else ''} on the uploaded PFD sheet(s) for this area."
        )
    else:
        lead = (
            f"{NOT_AVAILABLE}: facility Area/Module on the title block. "
            f"This column summarizes {n_eq} equipment item"
            f"{'s' if n_eq != 1 else ''} without a stated area."
        )

    highlights: list[str] = []
    seen_kinds: set[str] = set()
    for row in equipment_rows:
        tag = row.get("tag") or ""
        name = (row.get("name") or row.get("kind") or "equipment").strip()
        kind_key = (row.get("kind") or name).strip().lower()
        specialty = any(
            k in name.lower() for k in ("jacketed", "electrical", "combustion")
        )
        if kind_key in seen_kinds and not specialty:
            continue
        seen_kinds.add(kind_key)
        role = (row.get("process_role") or "").strip()
        clause = role.rstrip(".") if role else _first_sentence(str(row.get("purpose") or ""))
        if not clause:
            clause = f"{name} on this area flowsheet"
        highlights.append(f"{tag} ({name}): {clause}")
        if len(highlights) >= 6:
            break

    if highlights:
        body = " Key duties — " + "; ".join(highlights) + "."
    else:
        body = " See Equipment Purpose for item-level duties."

    close = (
        " This column is area-scoped; Overall purpose / Process summary cover "
        "the full uploaded PFD."
    )
    return f"{lead}{body}{close}"


def _area_for_equip_sheet(ws) -> Optional[str]:
    """Area for one Equip List / Page sheet — one value, never a combined string.

    Title-block Area-100 / Area-200 / Area-300 becomes Area-A1 / A2 / A3.
    Drawing codes A101 and A102 share Area-A1. A later code such as A801 does
    not open a new column when the sheet module is already Area-300.
    """
    cols = _equip_cols(ws)
    for c in range(1, min(40, (ws.max_column or 1) + 1)):
        h = ws.cell(EQUIP_HEADER_ROW, c).value
        if not isinstance(h, str):
            continue
        hl = h.strip().lower()
        if "module" in hl or hl in {"area", "module/area"}:
            cols["module"] = c
        elif hl == "pfd number":
            cols["pfd_number"] = c

    module = None
    coded = _area_from_sheet_code(_sheet_drawing_hint(ws))
    for row in range(EQUIP_DATA_START, min((ws.max_row or EQUIP_DATA_START) + 1, EQUIP_DATA_START + 40)):
        if module is None and "module" in cols:
            module = _normalize_module_label(_as_str(ws.cell(row, cols["module"]).value))
        if coded is None and "pfd_number" in cols:
            coded = _area_from_sheet_code(_as_str(ws.cell(row, cols["pfd_number"]).value))
        if module and coded:
            break

    # Facility area number (100/200/300) is the column the user expects.
    if module and re.fullmatch(r"Area-A[1-9]", module):
        return module
    if coded and re.fullmatch(r"Area-A[1-3]", coded):
        return coded
    return module or coded


def _rows_on_equip_sheet(ws, purpose_by_tag: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    cols = _equip_cols(ws)
    for c in range(1, min(40, (ws.max_column or 1) + 1)):
        h = ws.cell(EQUIP_HEADER_ROW, c).value
        if isinstance(h, str) and h.strip().lower() in {"description", "description "}:
            cols["description"] = c
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in range(EQUIP_DATA_START, (ws.max_row or EQUIP_DATA_START) + 1):
        tag = _build_tag(ws, row, cols)
        if not tag:
            continue
        key = _norm_tag(tag)
        if key in seen:
            continue
        seen.add(key)
        desc = None
        if "description" in cols:
            desc = _as_str(ws.cell(row, cols["description"]).value)
        base = purpose_by_tag.get(key) or {}
        out.append(
            {
                "tag": tag,
                "name": base.get("name") or desc,
                "kind": base.get("kind"),
                "purpose": base.get("purpose") or "",
                "process_role": base.get("process_role") or "",
            }
        )
    return out


def build_area_purpose_summaries(excel_path: Path) -> list[dict[str, str]]:
    """Return ordered ``[{area, summary}, …]`` — one entry per distinct area."""
    excel_path = Path(excel_path)
    if not excel_path.exists():
        return []

    wb = load_workbook(excel_path, data_only=True)
    try:
        purpose_rows = _read_equipment_purpose_rows(wb)
        purpose_by_tag = {_norm_tag(r.get("tag")): r for r in purpose_rows}
        groups: dict[str, list[dict[str, Any]]] = {}
        raw_by_key: dict[str, Optional[str]] = {}
        seen_on_area: dict[str, set[str]] = {}
        for ws in _iter_equip_list_sheets(wb):
            area = _area_for_equip_sheet(ws)
            akey = _norm_area_key(area)
            sheet_rows = _rows_on_equip_sheet(ws, purpose_by_tag)
            if not sheet_rows:
                continue
            bucket = groups.setdefault(akey, [])
            seen = seen_on_area.setdefault(akey, set())
            for row in sheet_rows:
                key = _norm_tag(row.get("tag"))
                if key in seen:
                    continue
                seen.add(key)
                bucket.append(row)
            raw_by_key.setdefault(akey, area)
    finally:
        wb.close()

    # Stable order: named areas A–Z, then unassigned last
    keys = sorted((k for k in groups if k != "__unassigned__"), key=lambda x: x)
    if "__unassigned__" in groups:
        keys.append("__unassigned__")

    out: list[dict[str, str]] = []
    for akey in keys:
        label = _area_label(akey, raw_by_key.get(akey))
        summary = _compose_summary(
            area_label=label,
            area_stated=akey != "__unassigned__",
            equipment_rows=groups[akey],
        )
        out.append({"area": label, "summary": summary})
    return out

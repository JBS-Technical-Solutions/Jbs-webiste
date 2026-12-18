#!/usr/bin/env python3
"""Compose one Process Summary per PFD page (not a combined paragraph).

Layout B on System Purpose (side-by-side columns):
  row 1 → PFD-61712-A101 (Page 1) | PFD-61712-A102 (Page 3) | …
  row 2 → summary cell for page 1  | summary cell for page 3 | …
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Optional

from compose_process_summary import compose_engineer_process_summary
from gather_system_data import find_equip_list_sheets

EQUIP_HEADER_ROW = 9
EQUIP_DATA_START = 10

_PFD_DRAWING = re.compile(r"(PFD[-_][\w.\-]+)", re.I)
_PAGE_NUM = re.compile(r"(?i)\bpage\s+(\d+)\b")


def _as_str(value: Any) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _norm_tag(tag: Optional[str]) -> str:
    if not tag:
        return ""
    return re.sub(r"\s+", "", tag.strip().upper())


def _equip_cols(ws) -> dict[str, int]:
    """Match gather_system_data / build_area_purpose_summaries column map."""
    base = {
        "equipment_type": 2,
        "equipment_modifier": 3,
        "system": 5,
        "number": 6,
        "description": 9,
    }
    header = ws.cell(EQUIP_HEADER_ROW, 2).value
    if isinstance(header, str) and header.strip().lower() == "pfd number":
        shifted = {k: (v + 1 if v >= 2 else v) for k, v in base.items()}
        shifted["pfd_number"] = 2
        return shifted
    # Scan header row for PFD Number if present without shift
    for c in range(1, min(40, (ws.max_column or 1) + 1)):
        h = ws.cell(EQUIP_HEADER_ROW, c).value
        if isinstance(h, str) and h.strip().lower() == "pfd number":
            base["pfd_number"] = c
            break
    return base


def _build_tag(ws, row: int, cols: dict[str, int]) -> Optional[str]:
    et = _as_str(ws.cell(row, cols["equipment_type"]).value) or ""
    mod = _as_str(ws.cell(row, cols["equipment_modifier"]).value) or ""
    system = _as_str(ws.cell(row, cols["system"]).value) or ""
    number = _as_str(ws.cell(row, cols["number"]).value) or ""
    if not et or not number:
        return None
    letter = f"{et}{mod}" if mod else et
    return f"{letter}-{system}{number}" if system else f"{letter}-{number}"


def _drawing_label_from_sheet(ws, sheet_name: str) -> str:
    """Prefer printed drawing number; fall back to sheet name."""
    for r in range(1, 6):
        for c in range(1, 16):
            value = ws.cell(r, c).value
            if not isinstance(value, str):
                continue
            match = _PFD_DRAWING.search(value)
            if match:
                drawing = match.group(1)
                page_m = _PAGE_NUM.search(sheet_name) or _PAGE_NUM.search(value)
                if page_m:
                    return f"{drawing} (Page {page_m.group(1)})"
                if sheet_name.strip().lower() not in {"equip list", "equipment list"}:
                    return f"{drawing} ({sheet_name})"
                return drawing
    # Dominant PFD Number column value on this page
    cols = _equip_cols(ws)
    if "pfd_number" in cols:
        counts: dict[str, int] = {}
        for row in range(EQUIP_DATA_START, (ws.max_row or EQUIP_DATA_START) + 1):
            pfd = _as_str(ws.cell(row, cols["pfd_number"]).value)
            if not pfd or pfd.upper() in {"PFD", "N/A", "NA"}:
                continue
            counts[pfd] = counts.get(pfd, 0) + 1
        if counts:
            best = max(counts.items(), key=lambda kv: kv[1])[0]
            page_m = _PAGE_NUM.search(sheet_name)
            if page_m:
                return f"{best} (Page {page_m.group(1)})"
            return best
    return sheet_name


def _tags_on_sheet(ws) -> list[str]:
    cols = _equip_cols(ws)
    tags: list[str] = []
    seen: set[str] = set()
    for row in range(EQUIP_DATA_START, (ws.max_row or EQUIP_DATA_START) + 1):
        tag = _build_tag(ws, row, cols)
        if not tag:
            continue
        key = _norm_tag(tag)
        if key in seen:
            continue
        seen.add(key)
        tags.append(tag)
    return tags


def discover_pfd_groups(excel_path: Path) -> list[dict[str, Any]]:
    """One group per Equip List / Page sheet that has equipment rows."""
    try:
        from openpyxl import load_workbook
    except ImportError:
        return []
    excel_path = Path(excel_path)
    if not excel_path.exists():
        return []
    wb = load_workbook(excel_path, data_only=True)
    sheet_names = find_equip_list_sheets(wb)
    groups: list[dict[str, Any]] = []
    for sheet_name in sheet_names:
        ws = wb[sheet_name]
        tags = _tags_on_sheet(ws)
        if not tags:
            continue
        label = _drawing_label_from_sheet(ws, sheet_name)
        groups.append(
            {
                "key": sheet_name,
                "label": label,
                "sheet_name": sheet_name,
                "tags": tags,
            }
        )
    return groups


def _filter_joined(joined: dict[str, Any], tags: list[str]) -> dict[str, Any]:
    wanted = {_norm_tag(t) for t in tags}
    equipment = [
        e
        for e in (joined.get("equipment") or [])
        if _norm_tag(e.get("tag")) in wanted
    ]
    stream_ids: set[str] = set()
    for eq in equipment:
        for key in (
            "inlet_streams",
            "outlet_streams",
            "duty_inlet_streams",
            "duty_outlet_streams",
        ):
            for sid in eq.get(key) or []:
                stream_ids.add(str(sid))
    streams = [
        s
        for s in (joined.get("streams") or [])
        if str(s.get("stream_id")) in stream_ids
    ]
    return {
        **joined,
        "equipment": equipment,
        "streams": streams,
    }


def _filter_roles(roles: dict[str, Any], tags: list[str]) -> dict[str, Any]:
    wanted = {_norm_tag(t) for t in tags}
    rows = [
        r
        for r in (roles.get("equipment_roles") or [])
        if _norm_tag(r.get("tag")) in wanted
    ]
    return {**roles, "equipment_roles": rows}


def compose_per_pfd_process_summaries(
    *,
    excel_path: Path,
    joined: dict[str, Any],
    roles: dict[str, Any],
    system_name: Optional[str] = None,
) -> list[dict[str, Any]]:
    """Return ``[{label, process_summary, major_tags, tag_count}, ...]``."""
    from derive_flow_order import derive_flow_order

    groups = discover_pfd_groups(excel_path)
    # Single-sheet workbook with no discoverable page sheets: one whole-drawing summary.
    if not groups:
        flow = derive_flow_order(joined)
        narrative = compose_engineer_process_summary(
            excel_path=excel_path,
            flow=flow,
            joined=joined,
            roles=roles,
            system_name=system_name,
        )
        label = system_name or "Process"
        return [
            {
                "label": label,
                "process_summary": narrative.get("process_summary") or "",
                "major_tags": narrative.get("major_tags") or [],
                "tag_count": len(joined.get("equipment") or []),
                "method": narrative.get("method"),
            }
        ]

    out: list[dict[str, Any]] = []
    for group in groups:
        tags = list(group.get("tags") or [])
        sub_joined = _filter_joined(joined, tags)
        if not (sub_joined.get("equipment") or []):
            continue
        sub_roles = _filter_roles(roles, tags)
        flow = derive_flow_order(sub_joined)
        label = str(group.get("label") or group.get("sheet_name") or "PFD")
        narrative = compose_engineer_process_summary(
            excel_path=excel_path,
            flow=flow,
            joined=sub_joined,
            roles=sub_roles,
            system_name=label,
            preferred_tag_order=tags,
        )
        summary = (narrative.get("process_summary") or "").strip()
        if not summary:
            summary = (
                f"Insufficient linked stream and equipment data were available to "
                f"write a process summary for {label}."
            )
        inlet_streams: list[str] = []
        outlet_streams: list[str] = []
        equipment_names: list[str] = []
        seen_in: set[str] = set()
        seen_out: set[str] = set()
        for eq in sub_joined.get("equipment") or []:
            name = str(eq.get("name") or "").strip()
            if name:
                equipment_names.append(name)
            for sid in eq.get("inlet_streams") or []:
                key = str(sid)
                if key and key not in seen_in:
                    seen_in.add(key)
                    inlet_streams.append(key)
            for sid in eq.get("outlet_streams") or []:
                key = str(sid)
                if key and key not in seen_out:
                    seen_out.add(key)
                    outlet_streams.append(key)
        out.append(
            {
                "label": label,
                "process_summary": summary,
                "major_tags": narrative.get("major_tags") or [],
                "tag_count": len(tags),
                "sheet_name": group.get("sheet_name"),
                "method": narrative.get("method"),
                "inlet_streams": inlet_streams,
                "outlet_streams": outlet_streams,
                "equipment_names": equipment_names,
            }
        )
    return out

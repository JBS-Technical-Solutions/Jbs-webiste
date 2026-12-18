#!/usr/bin/env python3
"""Build per-area purpose summaries from per-PFD Process Summaries.

Rule (user-defined):
  Area Purpose = summarize each PFD Process Summary in that area, then combine
  those summaries in process / drawing sequence into one area-level paragraph.

Example: 5 PFDs → 3 areas
  Area 1 (PFD-1, PFD-2) → compress PFD-1 + PFD-2 → sequential combine
  Area 2 (PFD-3, PFD-4) → same
  Area 3 (PFD-5) → compressed PFD-5 alone
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Optional

from openpyxl import load_workbook

NOT_AVAILABLE = "Not Available in PFD Data"

EQUIP_HEADER_ROW = 9
EQUIP_DATA_START = 10
_EQUIP_COLS_BASE = {
    "equipment_type": 2,
    "equipment_modifier": 3,
    "system": 5,
    "number": 6,
    "description": 9,
    "module": 11,
}

# A101 → Area-A1; A102 → Area-A1; A201 → Area-A2
_SHEET_AREA_CODE = re.compile(r"(?<![A-Z0-9])A(\d)(\d{2})(?![A-Z0-9])", re.I)
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")


def _area_from_sheet_code(text: Optional[str]) -> Optional[str]:
    """A101 / PFD-61712-A101 → Area-A1."""
    if not text:
        return None
    m = _SHEET_AREA_CODE.search(str(text).upper())
    if not m:
        return None
    return f"Area-A{m.group(1)}"


def _drawing_sort_key(text: Optional[str]) -> tuple[int, int, str]:
    """Sort A101 before A102 before A201."""
    if not text:
        return (999, 999, "")
    m = _SHEET_AREA_CODE.search(str(text).upper())
    if not m:
        return (999, 999, str(text))
    return (int(m.group(1)), int(m.group(2)), str(text))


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


def _normalize_module_label(area: Optional[str]) -> Optional[str]:
    if not area:
        return None
    text = re.sub(r"\s+", " ", str(area).strip())
    m_a = re.match(r"(?i)^Area-A(\d+)$", text)
    if m_a:
        return f"Area-A{m_a.group(1)}"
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


def _iter_equip_list_sheets(wb):
    named = _find_sheet(wb, "Equip List", "Equipment List")
    if named is not None:
        yield named
        return
    for name in wb.sheetnames:
        nl = name.strip().lower()
        if nl.startswith("page ") or nl in {"equip list", "equipment list"}:
            yield wb[name]


def _sheet_drawing_hint(ws) -> Optional[str]:
    for r in range(1, 6):
        for c in range(1, 16):
            v = ws.cell(r, c).value
            if isinstance(v, str) and _SHEET_AREA_CODE.search(v.upper()):
                return v
    return None


def _area_for_equip_sheet(ws) -> Optional[str]:
    """Area for one Equip List / Page sheet."""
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
    for row in range(
        EQUIP_DATA_START, min((ws.max_row or EQUIP_DATA_START) + 1, EQUIP_DATA_START + 40)
    ):
        if module is None and "module" in cols:
            module = _normalize_module_label(_as_str(ws.cell(row, cols["module"]).value))
        if coded is None and "pfd_number" in cols:
            coded = _area_from_sheet_code(_as_str(ws.cell(row, cols["pfd_number"]).value))
        if module and coded:
            break

    if module and re.fullmatch(r"Area-A[1-9]", module):
        return module
    if coded and re.fullmatch(r"Area-A[1-9]", coded):
        return coded
    return module or coded


def _pfd_label_from_sheet(ws, sheet_name: str) -> str:
    """Prefer printed drawing number; fall back to sheet name."""
    hint = _sheet_drawing_hint(ws)
    if hint:
        m = re.search(r"(PFD[-_][\w.\-]+)", hint, re.I)
        if m:
            page_m = re.search(r"(?i)\bpage\s+(\d+)\b", sheet_name)
            if page_m:
                return f"{m.group(1)} (Page {page_m.group(1)})"
            return m.group(1)
    return sheet_name


def _discover_pfd_area_order(excel_path: Path) -> list[dict[str, str]]:
    """Return ``[{label, area, sheet_name}, ...]`` in drawing order."""
    excel_path = Path(excel_path)
    if not excel_path.exists():
        return []
    wb = load_workbook(excel_path, data_only=True)
    try:
        rows: list[dict[str, str]] = []
        for ws in _iter_equip_list_sheets(wb):
            area = _area_for_equip_sheet(ws)
            label = _pfd_label_from_sheet(ws, ws.title)
            rows.append(
                {
                    "label": label,
                    "area": area or "",
                    "sheet_name": ws.title,
                }
            )
        rows.sort(key=lambda r: _drawing_sort_key(r.get("label") or r.get("sheet_name")))
        return rows
    finally:
        wb.close()


def _split_sentences(text: str) -> list[str]:
    parts = _SENTENCE_SPLIT.split(re.sub(r"\s+", " ", (text or "").strip()))
    out: list[str] = []
    for part in parts:
        s = part.strip()
        if not s:
            continue
        if not s.endswith((".", "!", "?")):
            s += "."
        out.append(s)
    return out


def _compress_process_summary(
    text: str,
    *,
    max_sentences: int = 3,
    single_pfd: bool = False,
) -> str:
    """Shorten one PFD Process Summary for area-level stitching."""
    sentences = _split_sentences(text)
    if not sentences:
        return ""
    limit = 5 if single_pfd else max_sentences
    if len(sentences) <= limit:
        return " ".join(sentences)
    # Keep opening flow + a mid beat + the closing hand-off.
    picked = [sentences[0]]
    if len(sentences) > 2:
        mid = sentences[len(sentences) // 2]
        if mid not in picked:
            picked.append(mid)
    if sentences[-1] not in picked:
        picked.append(sentences[-1])
    # If still short of limit and there is a strong second sentence, keep it.
    if len(picked) < limit and len(sentences) > 1 and sentences[1] not in picked:
        picked.insert(1, sentences[1])
    return " ".join(picked[:limit])


def _short_pfd_name(label: str) -> str:
    """PFD-61712-A101 (Page 1) → PFD-61712-A101."""
    text = (label or "").strip()
    m = re.search(r"(PFD[-_][\w.\-]+)", text, re.I)
    if m:
        return m.group(1)
    return text or "this PFD"


def _combine_area_from_pfd_summaries(
    *,
    area_label: str,
    pfd_blocks: list[dict[str, str]],
) -> str:
    """Summarize each PFD process summary, then combine in sequence."""
    blocks = [b for b in pfd_blocks if (b.get("process_summary") or "").strip()]
    if not blocks:
        return (
            f"{area_label}: no Process Summary text was available yet for the "
            f"PFDs in this area."
        )

    single = len(blocks) == 1
    pieces: list[str] = []
    for index, block in enumerate(blocks):
        label = str(block.get("label") or f"PFD {index + 1}")
        short = _short_pfd_name(label)
        compressed = _compress_process_summary(
            str(block.get("process_summary") or ""),
            max_sentences=3,
            single_pfd=single,
        )
        if not compressed:
            continue
        if index == 0:
            if single:
                pieces.append(
                    f"In {area_label}, the process on {short} runs as follows. "
                    f"{compressed}"
                )
            else:
                pieces.append(
                    f"In {area_label}, the process begins on {short}. {compressed}"
                )
        else:
            pieces.append(
                f"Next, on {short}, the area continues. {compressed}"
            )

    if not pieces:
        return (
            f"{area_label}: Process Summaries for this area could not be compressed."
        )
    return " ".join(pieces)


def _match_pfd_summary(
    pfd_meta: dict[str, str],
    process_summaries: list[dict[str, Any]],
) -> Optional[dict[str, Any]]:
    """Attach a composed Process Summary row to a discovered PFD page."""
    label = (pfd_meta.get("label") or "").strip()
    sheet = (pfd_meta.get("sheet_name") or "").strip().lower()
    code_m = _SHEET_AREA_CODE.search(label.upper()) if label else None
    code = code_m.group(0) if code_m else ""

    for row in process_summaries:
        row_label = str(row.get("label") or "")
        row_sheet = str(row.get("sheet_name") or "").strip().lower()
        if sheet and row_sheet == sheet:
            return row
        if label and row_label == label:
            return row
        if code and code in row_label.upper():
            return row
        # Page N fallback
        page_a = re.search(r"(?i)\bpage\s+(\d+)\b", label)
        page_b = re.search(r"(?i)\bpage\s+(\d+)\b", row_label)
        if page_a and page_b and page_a.group(1) == page_b.group(1):
            return row
    return None


def build_area_purpose_summaries(
    excel_path: Path,
    process_summaries_by_pfd: Optional[list[dict[str, Any]]] = None,
) -> list[dict[str, str]]:
    """Return ordered ``[{area, summary}, …]`` — one entry per distinct area.

    When ``process_summaries_by_pfd`` is provided (preferred), each area summary
    is built by compressing that area's PFD Process Summaries and combining them
    in drawing sequence. Without process summaries, returns a short unavailable note.
    """
    excel_path = Path(excel_path)
    if not excel_path.exists():
        return []

    process_summaries = list(process_summaries_by_pfd or [])
    pfd_meta = _discover_pfd_area_order(excel_path)

    # If discovery found no page sheets, synthesize from process-summary labels alone.
    if not pfd_meta and process_summaries:
        for row in process_summaries:
            label = str(row.get("label") or "")
            area = _area_from_sheet_code(label) or ""
            pfd_meta.append(
                {
                    "label": label or "PFD",
                    "area": area,
                    "sheet_name": str(row.get("sheet_name") or ""),
                }
            )

    groups: dict[str, list[dict[str, str]]] = {}
    raw_by_key: dict[str, Optional[str]] = {}

    for meta in pfd_meta:
        area = meta.get("area") or _area_from_sheet_code(meta.get("label"))
        akey = _norm_area_key(area)
        matched = _match_pfd_summary(meta, process_summaries) or {}
        summary_text = str(matched.get("process_summary") or "").strip()
        # If summaries were passed but this page did not match, still keep a stub
        # so the area column exists; compression will skip empty text.
        groups.setdefault(akey, []).append(
            {
                "label": str(matched.get("label") or meta.get("label") or "PFD"),
                "process_summary": summary_text,
                "sheet_name": str(meta.get("sheet_name") or ""),
            }
        )
        raw_by_key.setdefault(akey, area)

    # Stable order: Area-A1, Area-A2, … then other named, then unassigned.
    def _area_sort(key: str) -> tuple[int, str]:
        if key == "__unassigned__":
            return (9999, key)
        m = re.match(r"AREA-A(\d+)$", key)
        if m:
            return (int(m.group(1)), key)
        return (1000, key)

    keys = sorted(groups.keys(), key=_area_sort)

    out: list[dict[str, str]] = []
    for akey in keys:
        label = _area_label(akey, raw_by_key.get(akey))
        blocks = groups[akey]
        # Keep drawing order inside the area.
        blocks.sort(key=lambda b: _drawing_sort_key(b.get("label")))
        if process_summaries:
            summary = _combine_area_from_pfd_summaries(
                area_label=label,
                pfd_blocks=blocks,
            )
        else:
            n = len(blocks)
            summary = (
                f"{label} covers {n} PFD drawing"
                f"{'s' if n != 1 else ''} on this upload, but Process Summary "
                f"text was not available to build the area purpose yet."
            )
            if akey == "__unassigned__":
                summary = (
                    f"{NOT_AVAILABLE}: facility Area/Module on the title block. "
                    + summary
                )
        out.append(
            {
                "area": label,
                "summary": summary,
                "pfd_count": str(len(blocks)),
            }
        )
    return out

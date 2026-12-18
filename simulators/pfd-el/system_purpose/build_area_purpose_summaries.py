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


def _short_pfd_name(label: str) -> str:
    """PFD-61712-A101 (Page 1) → PFD-61712-A101."""
    text = (label or "").strip()
    m = re.search(r"(PFD[-_][\w.\-]+)", text, re.I)
    if m:
        return m.group(1)
    return text or "this PFD"


def _unique_keep_order(items: list[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for item in items:
        key = re.sub(r"\s+", " ", str(item).lower()).strip()
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(str(item).strip())
    return out


def _norm_stream_id(sid: Any) -> str:
    return re.sub(r"\s+", "", str(sid or "").strip().upper())


def _stream_set(values: Any) -> set[str]:
    out: set[str] = set()
    for v in values or []:
        key = _norm_stream_id(v)
        if key:
            out.add(key)
    return out


def _bridge_streams(prev_out: set[str], next_in: set[str]) -> list[str]:
    """Streams that leave one PFD and enter the next (continuity links)."""
    shared = prev_out & next_in
    return sorted(shared, key=lambda s: (len(s), s))


def _handoff_streams(
    prev_out: set[str],
    prev_in: set[str],
    next_in: set[str],
    next_out: set[str],
) -> list[str]:
    """Prefer true PFD→PFD handoffs: leave-only ∩ enter-only, then any shared."""
    shared = prev_out & next_in
    if not shared:
        return []
    leave_only = prev_out - prev_in
    enter_only = next_in - next_out
    preferred = shared & leave_only & enter_only
    if not preferred:
        preferred = shared & leave_only
    if not preferred:
        preferred = shared & enter_only
    if not preferred:
        preferred = shared

    def _sort_key(s: str) -> tuple[int, int, str]:
        m = re.search(r"(\d+)", s)
        return (0 if s in (shared & leave_only & enter_only) else 1, int(m.group(1)) if m else 9999, s)

    return sorted(preferred, key=_sort_key)


def _name_blob(names: list[str] | None) -> str:
    return " ".join(str(n) for n in (names or []) if n).lower()


def _section_purpose_from_equipment(names: list[str] | None) -> str:
    """One clear clause for what a single PFD section does (from equipment names)."""
    b = _name_blob(names)
    if not b:
        return ""

    # Area 1 — solids handling / drying
    if "truck dump" in b or ("dump hopper" in b and "screener" in b):
        return (
            "wood chips are received, screened, and stacked so tramp metal is "
            "removed before drying"
        )
    if "pellet dryer" in b or "hammermill" in b or "dryer feed" in b:
        return (
            "biomass is dried, milled, and locked into the pressurized feed system"
        )

    # Area 2 — conversion
    if "fluidized bed" in b or "char combustor" in b:
        return (
            "feedstock is converted in the catalytic fluidized bed while catalyst "
            "is regenerated in the char combustor with cyclone and heat recovery"
        )

    # Area 3 — quench / product recovery / gas treating
    if "heavy fraction condenser" in b or "pyrolysis vapor heat recovery" in b:
        return (
            "hot pyrolysis vapor is cooled and quenched in the heavy-fraction "
            "condenser absorber train"
        )
    if "light fraction condenser" in b or "organic product surge" in b:
        return (
            "light organics are condensed, phase-separated, and staged in the "
            "organic product surge tank"
        )
    if "high-temperature wgs" in b or (
        "wgs" in b and "superheater" in b and "psa" not in b and "reformer" not in b
    ):
        return (
            "remaining light gas is superheated, shifted in the high-temperature "
            "WGS reactors, and cooled"
        )
    if "psa" in b and "reformer" not in b and "wgs reactor" not in b:
        return "shifted gas is compressed and purified in the PSA"

    # Area 4 — hydroprocessing / fractionation
    if "hydrotreater" in b or ("ht feed" in b and "hydrocracker" not in b):
        return (
            "organic liquid is pumped through the feed furnace into the "
            "hydrotreater and then cooled"
        )
    if "gasoline column" in b or "diesel column" in b:
        return (
            "hydrotreated liquid is fractionated in the gasoline and diesel "
            "columns into specification cuts"
        )
    if "hydrocracker" in b or "hc feed" in b:
        return (
            "heavier liquid is pumped through the feed furnace into the "
            "hydrocracker and then cooled"
        )

    # Area 5 — reforming / shift / H2 PSA
    if "steam reformer" in b or "pyrolysis offgas compressor" in b:
        return (
            "pyrolysis offgas is compressed into the steam reformer with combustor "
            "air and flue-gas heat recovery"
        )
    if "wgs reactor" in b or "lts reactor" in b:
        return (
            "reformate is shifted through the WGS and LTS reactors and cooled"
        )
    if "psa" in b:
        return "shifted gas is compressed and purified in the PSA"

    # Fallback: name the first two distinctive equipment items.
    cleaned = [re.sub(r"\s+", " ", n).strip() for n in (names or []) if n]
    cleaned = [n for n in cleaned if n.lower() not in {"heat recovery"}]
    if not cleaned:
        return "the process stream moves through the main equipment on this drawing"
    if len(cleaned) == 1:
        return f"the process stream passes through the {cleaned[0].lower()}"
    return (
        f"the process stream moves through the {cleaned[0].lower()} and "
        f"{cleaned[1].lower()}"
    )


def _clean_summary_sentence(text: str) -> str:
    s = re.sub(r"\s+", " ", (text or "").strip()).rstrip(".")
    # Drop long "which ..." filler but keep the main clause.
    s = re.sub(r", which [^.]{10,120}$", "", s)
    s = re.sub(r"\bprocess material\b", "process stream", s, flags=re.I)
    s = re.sub(r"\bthe hot feed\b", "the process stream", s, flags=re.I)
    s = re.sub(r"\bhot feed\b", "process stream", s, flags=re.I)
    s = re.sub(r"^(Feed|Product)\b", "The process stream", s)
    s = re.sub(r"\bthe the\b", "the", s, flags=re.I)
    s = re.sub(r"\bThe the\b", "The", s)
    return s.strip(" ,;")


def _is_weak_sentence(text: str) -> bool:
    low = (text or "").lower()
    if len(low) < 25:
        return True
    # Absurd / non-process starts from bad fluid labeling.
    if re.match(r"^(air|steam|feed|product|process gas)\s+enters\b", low):
        return True
    if "then goes to the same" in low or re.search(
        r"goes to the ([^,]+), is heated, and then goes to the \1", low
    ):
        return True
    weak_starts = (
        "feed passes through",
        "product passes through",
        "the process material",
        "insufficient",
    )
    if any(low.startswith(w) for w in weak_starts) and "cooler" not in low and "reactor" not in low:
        # Still usable if it names real equipment beyond generic feed/product.
        if not re.search(
            r"\b(condenser|absorber|compressor|column|furnace|dryer|"
            r"reactor|combustor|cyclone|psa|stripper|tank|drum|heater|"
            r"superheater|cooler|pump|hopper|conveyor|truck)\b",
            low,
        ):
            return True
    return False


def _narrative_essence(text: str, *, max_sentences: int = 2) -> str:
    """Concise rewrite from real Process Summary sentences (not keyword soup)."""
    sentences = [_clean_summary_sentence(s) for s in _split_sentences(text)]
    sentences = [s for s in sentences if s and not _is_weak_sentence(s)]
    if not sentences:
        return ""
    picked: list[str] = []
    if sentences:
        picked.append(sentences[0])
    # Prefer a closing / hand-off sentence.
    for s in reversed(sentences[1:]):
        low = s.lower()
        if any(k in low for k in ("leave", "send", "continues", "onward", "then goes", "cooled", "product")):
            if s not in picked:
                picked.append(s)
            break
    if len(picked) < max_sentences and len(sentences) > 1:
        mid = sentences[len(sentences) // 2]
        if mid not in picked:
            picked.insert(1, mid)
    picked = picked[:max_sentences]
    out = ". ".join(p.rstrip(".") for p in picked if p).strip()
    if out and not out.endswith("."):
        out += "."
    if out:
        out = out[0].upper() + out[1:]
    return out


def _section_clause(block: dict[str, Any]) -> str:
    """Prefer equipment-based purpose; fall back to a non-weak Process Summary essence."""
    from_names = _section_purpose_from_equipment(list(block.get("equipment_names") or []))
    if from_names:
        return from_names.rstrip(".")
    essence = _narrative_essence(str(block.get("process_summary") or ""), max_sentences=1)
    if not essence:
        return "the process stream moves through the main equipment on this drawing"
    clause = essence[0].lower() + essence[1:] if essence else ""
    return clause.rstrip(".")


def _area_purpose_theme(*, blob: str, area_label: str) -> str:
    """One-line area purpose from equipment + process wording."""
    b = (blob or "").lower()
    if any(k in b for k in ("wood chip", "biomass", "dryer", "hammermill", "stacker", "truck dump")):
        return (
            "prepares and conditions solid biomass feedstock so it can be fed "
            "safely to the downstream conversion train"
        )
    if any(k in b for k in ("char combustor", "fluidized bed", "catalytic fluidized", "catalyst steam stripper")):
        return (
            "converts the prepared feedstock, regenerates catalyst, and recovers "
            "heat from the reaction and combustion gases"
        )
    # Reform / H2 train before generic WGS/PSA (Area-A5 vs Area-A3).
    if any(k in b for k in ("steam reformer", "pyrolysis offgas compressor", "reformer combustor")):
        return (
            "reforms pyrolysis offgas to syngas, shifts CO to hydrogen, and "
            "purifies the hydrogen product in PSA"
        )
    if any(k in b for k in ("hydrocracker", "gasoline column", "diesel column", "hydrotreater", "ht feed")):
        return (
            "hydrotreats the organic liquid, fractionates it into gasoline and "
            "diesel cuts, and hydrocracks the heavier fraction"
        )
    if any(k in b for k in ("condenser absorber", "light fraction", "heavy fraction", "organic product surge")):
        return (
            "recovers condensable organics from pyrolysis vapor, shifts the "
            "remaining light gas, and purifies it in PSA"
        )
    if any(k in b for k in ("psa", "wgs")):
        return (
            "treats and purifies the light-gas stream for downstream hydrogen use"
        )
    if any(k in b for k in ("flare", "tail gas", "thermal oxid")):
        return "collects and disposes of offgas and residual process vapors safely"
    if any(k in b for k in ("ammonia", "reformate", "combustion reactor")):
        return "preheats and converts ammonia into reformate, then cools the product"
    _ = area_label
    return "moves the process stream through linked drawings in sequence and delivers the area product onward"


def _combine_area_from_pfd_summaries(
    *,
    area_label: str,
    pfd_blocks: list[dict[str, Any]],
) -> str:
    """Build Area Purpose from section purposes + outlet→inlet stream continuity.

    Rule: shared outlet→inlet streams between successive PFDs drive the narrative
    order. The bridge wording names the handoff in plain language only — never
    print stream diamond numbers in the Area Purpose text.
    """
    blocks = [
        b
        for b in pfd_blocks
        if (b.get("process_summary") or "").strip()
        or (b.get("equipment_names") or [])
    ]
    if not blocks:
        return (
            f"{area_label}: no Process Summary text was available yet for the "
            f"PFDs in this area."
        )

    name_blob = " ".join(
        " ".join(b.get("equipment_names") or []) + " " + str(b.get("process_summary") or "")
        for b in blocks
    )
    theme = _area_purpose_theme(blob=name_blob, area_label=area_label)
    lead = f"{area_label} {theme}."

    parts: list[str] = []
    for index, block in enumerate(blocks):
        clause = _section_clause(block)
        if not clause:
            continue

        if index == 0:
            parts.append(f"Upstream, {clause}.")
            continue

        prev = blocks[index - 1]
        handoff = _handoff_streams(
            _stream_set(prev.get("outlet_streams")),
            _stream_set(prev.get("inlet_streams")),
            _stream_set(block.get("inlet_streams")),
            _stream_set(block.get("outlet_streams")),
        )
        if handoff:
            parts.append(
                "The process stream leaving the previous section then feeds "
                f"the next, where {clause}."
            )
        else:
            parts.append(f"Within the same area, the train continues as {clause}.")

    body = " ".join(parts).strip()
    return f"{lead} {body}".strip()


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


def _streams_for_sheet(
    excel_path: Path,
    sheet_name: str,
    joined: Optional[dict[str, Any]],
) -> tuple[list[str], list[str], list[str]]:
    """Resolve inlet/outlet streams + equipment names for one Equip List page."""
    if not joined:
        return [], [], []
    try:
        from gather_system_data import find_equip_list_sheets  # noqa: F401
    except Exception:
        pass
    # Local import helpers already in this module via openpyxl sheet scan.
    try:
        wb = load_workbook(excel_path, data_only=True)
    except Exception:
        return [], [], []
    try:
        if sheet_name not in wb.sheetnames:
            return [], [], []
        ws = wb[sheet_name]
        cols = _equip_cols(ws)
        tags: list[str] = []
        for row in range(EQUIP_DATA_START, (ws.max_row or EQUIP_DATA_START) + 1):
            # Rebuild tag the same way as compose_per_pfd / gather.
            et = _as_str(ws.cell(row, cols["equipment_type"]).value) or ""
            mod = _as_str(ws.cell(row, cols.get("equipment_modifier", 3)).value) or ""
            system = _as_str(ws.cell(row, cols["system"]).value) or ""
            number = _as_str(ws.cell(row, cols["number"]).value) or ""
            if not et or not number:
                continue
            letter = f"{et}{mod}" if mod else et
            tag = f"{letter}-{system}{number}" if system else f"{letter}-{number}"
            tags.append(tag)
    finally:
        wb.close()

    wanted = {re.sub(r"\s+", "", t.upper()) for t in tags}
    inns: list[str] = []
    outs: list[str] = []
    names: list[str] = []
    seen_in: set[str] = set()
    seen_out: set[str] = set()
    for eq in joined.get("equipment") or []:
        tag = re.sub(r"\s+", "", str(eq.get("tag") or "").upper())
        if tag not in wanted:
            continue
        name = str(eq.get("name") or "").strip()
        if name:
            names.append(name)
        for sid in eq.get("inlet_streams") or []:
            key = str(sid)
            if key and key not in seen_in:
                seen_in.add(key)
                inns.append(key)
        for sid in eq.get("outlet_streams") or []:
            key = str(sid)
            if key and key not in seen_out:
                seen_out.add(key)
                outs.append(key)
    return inns, outs, names


def build_area_purpose_summaries(
    excel_path: Path,
    process_summaries_by_pfd: Optional[list[dict[str, Any]]] = None,
    joined: Optional[dict[str, Any]] = None,
) -> list[dict[str, str]]:
    """Return ordered ``[{area, summary}, …]`` — one entry per distinct area.

    When ``process_summaries_by_pfd`` is provided (preferred), each area summary
    is built by compressing that area's PFD Process Summaries and combining them
    in drawing sequence, using shared outlet→inlet streams between successive
    PFDs as continuity bridges. Without process summaries, returns a short note.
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
        sheet_name = str(
            matched.get("sheet_name") or meta.get("sheet_name") or ""
        )
        inns = list(matched.get("inlet_streams") or [])
        outs = list(matched.get("outlet_streams") or [])
        names = list(matched.get("equipment_names") or [])
        if (not inns and not outs) or not names:
            j_in, j_out, j_names = _streams_for_sheet(excel_path, sheet_name, joined)
            inns = inns or j_in
            outs = outs or j_out
            names = names or j_names
        # Keep stream continuity fields so Area Purpose can bridge PFD→PFD.
        groups.setdefault(akey, []).append(
            {
                "label": str(matched.get("label") or meta.get("label") or "PFD"),
                "process_summary": summary_text,
                "sheet_name": sheet_name,
                "inlet_streams": inns,
                "outlet_streams": outs,
                "equipment_names": names,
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


_AREA_LABEL_RE = re.compile(
    r"\b(?:Area[\s\-_/]*A?\d+|Module[\s\-_/]*\d+)\b",
    re.I,
)


def _strip_area_mentions(text: str) -> str:
    """Remove Area/Module labels from facility narrative (user rule)."""
    s = _AREA_LABEL_RE.sub("", text or "")
    s = re.sub(r"\s{2,}", " ", s)
    s = re.sub(r"\s+([,.;:])", r"\1", s)
    s = re.sub(r"\(\s*\)", "", s)
    return s.strip(" ,;")


def _theme_clause_from_area_summary(summary: str) -> str:
    """First sentence of an Area Purpose, without the Area-A* lead label."""
    text = _strip_area_mentions(summary or "")
    # Drop a leftover leading "Area-A1 prepares…" style if strip left the verb phrase only.
    text = re.sub(
        r"^(?:Area[\s\-_/]*A?\d+|Module[\s\-_/]*\d+)\s+",
        "",
        text,
        flags=re.I,
    ).strip()
    sentences = _split_sentences(text)
    if not sentences:
        return ""
    clause = sentences[0].rstrip(".")
    # Prefer the purpose theme (first sentence), not the long Upstream body.
    return _strip_area_mentions(clause)


def _facility_lead(blob: str) -> str:
    """One plant-level opening sentence (no Area names)."""
    b = (blob or "").lower()
    if any(k in b for k in ("biomass", "wood chip", "pyrolysis")) and any(
        k in b for k in ("hydrogen", "reform", "hydrotreat", "gasoline", "diesel", "psa")
    ):
        return (
            "This facility converts solid biomass into liquid hydrocarbon "
            "products and hydrogen."
        )
    if any(k in b for k in ("biomass", "wood chip", "dryer", "hammermill")):
        return (
            "This facility prepares solid biomass feedstock and converts it "
            "through the linked process trains."
        )
    if any(k in b for k in ("ammonia", "reformate")):
        return (
            "This facility converts ammonia into reformate and delivers the "
            "cooled product."
        )
    return (
        "This facility moves the process stream through linked process trains "
        "and delivers the finished products."
    )


def build_facility_purpose_summary(
    area_purpose_summaries: Optional[list[dict[str, Any]]] = None,
) -> str:
    """Combine Area Purposes into one facility narrative — never name Areas.

    Uses each area's theme sentence in drawing order, bridged in plain language
    (no stream numbers, no Area-A* / Module labels).
    """
    rows = [r for r in (area_purpose_summaries or []) if isinstance(r, dict)]
    # Drop unassigned empty notes from the facility story.
    themes: list[str] = []
    for row in rows:
        label = str(row.get("area") or "")
        if "unassigned" in label.lower():
            continue
        clause = _theme_clause_from_area_summary(str(row.get("summary") or ""))
        if not clause:
            continue
        # Ensure we don't reintroduce area labels from the theme text.
        clause = _strip_area_mentions(clause)
        if clause and clause.lower() not in {t.lower() for t in themes}:
            themes.append(clause)

    if not themes:
        return (
            "Facility purpose is not available yet — Area Purpose text was "
            "missing for this upload."
        )

    lead = _facility_lead(" ".join(themes))
    parts: list[str] = []
    for index, theme in enumerate(themes):
        clause = theme[0].lower() + theme[1:] if theme else ""
        clause = clause.rstrip(".")
        if index == 0:
            parts.append(f"Upstream, the plant {clause}.")
            continue
        parts.append(
            "The process stream then continues into the next train, where the "
            f"process {clause}."
        )
    body = " ".join(parts).strip()
    return _strip_area_mentions(f"{lead} {body}".strip())

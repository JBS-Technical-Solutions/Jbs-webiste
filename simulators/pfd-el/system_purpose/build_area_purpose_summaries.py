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


# Action cues → short area-level verbs (essential duties only).
_ACTION_RULES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b(truck dump|receives? truck|meters? it into the feed-handling)\b", re.I), "receives and meters feedstock"),
    (re.compile(r"\b(dump hopper|collects? in the .+ hopper|surge capacity|stages?)\b", re.I), "stages inventory"),
    (re.compile(r"\b(screen|screener|separating oversize)\b", re.I), "screens the solids"),
    (re.compile(r"\b(magnetic|tramp metal)\b", re.I), "removes tramp metal"),
    (re.compile(r"\b(stacker|stacks?)\b", re.I), "stacks material for storage"),
    (re.compile(r"\b(loader|front end)\b", re.I), "moves bulk solids on site"),
    (re.compile(r"\b(dryer|moisture is driven off|dried)\b", re.I), "dries the feed"),
    (re.compile(r"\b(hammermill|size-reduced|milled)\b", re.I), "mills the solids to size"),
    (re.compile(r"\b(lock hopper|pressurized)\b", re.I), "locks solids into the feed system"),
    (re.compile(r"\b(feed screw|meters?.+onward|conveyor)\b", re.I), "conveys the solids onward"),
    (re.compile(r"\b(flue gas blower|blower)\b", re.I), "moves flue gas"),
    (re.compile(r"\b(air preheater|preheater)\b", re.I), "preheats air"),
    (re.compile(r"\b(fluidizing gas heater|heater)\b", re.I), "heats process gas"),
    (re.compile(r"\b(compressor|is compressed)\b", re.I), "compresses process air or gas"),
    (re.compile(r"\b(catalytic|fluidized bed reactor|converts?.+into)\b", re.I), "reacts the feed to products"),
    (re.compile(r"\b(char combustor|burned to regenerate)\b", re.I), "burns char to regenerate catalyst"),
    (re.compile(r"\b(cyclone|gas and solids separate|recovers? remaining fines)\b", re.I), "separates solids from gas"),
    (re.compile(r"\b(steam stripper|stripped from the solids)\b", re.I), "strips residual hydrocarbons"),
    (re.compile(r"\b(catalyst cooler|fines purge cooler|cooled against)\b", re.I), "cools the process stream"),
    (re.compile(r"\b(heat recovery|superheater|boiler|steam is generated)\b", re.I), "recovers heat and conditions steam"),
    (re.compile(r"\b(ammonia|reformate|hydrogen and nitrogen)\b", re.I), "converts ammonia toward reformate"),
]

_FEED_PATTERNS = [
    re.compile(
        r"\b((?:wood chips|biomass|dried biomass|dried wood chips|ammonia|"
        r"char and catalyst|flue gas|air|recycle gas|process gas|feedstock|"
        r"catalyst|reformate))\b",
        re.I,
    ),
]
_OUTLET_PATTERNS = [
    re.compile(
        r"\bleav(?:e|es|ing)\s+(?:toward the next process step as |as (?:cooled )?|to )?"
        r"([^.]+?)(?:\.|$)",
        re.I,
    ),
    re.compile(
        r"\bcontinues to the ([^.]+?)(?:\.|$)",
        re.I,
    ),
]


def _unique_keep_order(items: list[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for item in items:
        key = re.sub(r"\s+", " ", item.lower()).strip()
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(item.strip())
    return out


def _join_phrases(items: list[str]) -> str:
    items = [i for i in items if i]
    if not items:
        return ""
    if len(items) == 1:
        return items[0]
    if len(items) == 2:
        return f"{items[0]} and {items[1]}"
    return ", ".join(items[:-1]) + f", and {items[-1]}"


def _detect_feed(text: str) -> str:
    """Prefer process solids / reactants over utility air or recycle gas."""
    found: list[str] = []
    for pattern in _FEED_PATTERNS:
        for m in pattern.finditer(text or ""):
            found.append(m.group(1).lower())
    found = _unique_keep_order(found)
    preferred = [
        "wood chips",
        "dried wood chips",
        "biomass",
        "dried biomass",
        "ammonia",
        "char and catalyst",
        "catalyst",
        "reformate",
        "feedstock",
        "flue gas",
        "process gas",
        "recycle gas",
        "air",
    ]
    for pref in preferred:
        if pref in found:
            return pref
    if found:
        return found[0]
    m = re.search(
        r"^([A-Z][^.]{0,40}?)\s+(?:enter|enters|arrive|arrives|move|moves)\b",
        (text or "").strip(),
    )
    if m:
        return m.group(1).strip().lower()
    return "process material"


def _detect_outlet(text: str) -> str:
    sentences = _split_sentences(text)
    tail = " ".join(sentences[-2:]) if sentences else text
    for pattern in _OUTLET_PATTERNS:
        m = pattern.search(tail or "")
        if m:
            out = re.sub(r"\s+", " ", m.group(1)).strip(" ,.")
            out = re.sub(r"^(cooled|hot|the)\s+", "", out, flags=re.I)
            if out and len(out) < 80:
                return out.lower()
    # Common product words near the end.
    for word in (
        "dried biomass",
        "dried wood chips",
        "wood chips",
        "biomass",
        "flue gas",
        "reformate",
        "catalyst",
    ):
        if word in (tail or "").lower():
            return word
    return ""


def _detect_actions(text: str, *, limit: int = 5) -> list[str]:
    actions: list[str] = []
    for pattern, label in _ACTION_RULES:
        if pattern.search(text or ""):
            actions.append(label)
        if len(actions) >= limit:
            break
    return _unique_keep_order(actions)


def _area_purpose_theme(feeds: list[str], actions: list[str], outlets: list[str]) -> str:
    """One-line area purpose from aggregated essentials."""
    blob = " ".join(feeds + actions + outlets).lower()
    if any(k in blob for k in ("wood chip", "biomass", "dryer", "mill", "stack", "screen")):
        return (
            f"prepares and conditions solid biomass feedstock so it can be fed "
            f"safely to the downstream conversion train"
        )
    if any(k in blob for k in ("char combustor", "catalyst", "cyclone", "fluidized", "reacts the feed")):
        return (
            f"converts the prepared feedstock, regenerates catalyst, and recovers "
            f"heat from the reaction and combustion gases"
        )
    if any(k in blob for k in ("ammonia", "reformate")):
        return (
            f"preheats and converts ammonia into reformate, then cools the product "
            f"for downstream use"
        )
    if any(k in blob for k in ("compress", "air", "gas")):
        return f"conditions and moves process gases through the area train"
    feed = feeds[0] if feeds else "process material"
    outlet = outlets[-1] if outlets else "downstream consumers"
    return f"takes {feed} through the area equipment train and delivers {outlet}"


def _concise_pfd_essence(text: str, *, action_limit: int = 6) -> dict[str, str]:
    """Rewrite one Process Summary into a short essential fact set + sentence."""
    clean = re.sub(r"\s+", " ", (text or "").strip())
    if not clean:
        return {"feed": "", "outlet": "", "actions": "", "sentence": ""}

    feed = _detect_feed(clean)
    outlet = _detect_outlet(clean)
    actions = _detect_actions(clean, limit=action_limit)
    action_text = _join_phrases(actions)

    if action_text and outlet:
        core = (
            f"the process {action_text}, then sends {outlet} onward"
            if not outlet.startswith(("to ", "toward "))
            else f"the process {action_text}, then sends material {outlet}"
        )
    elif action_text:
        core = f"the process {action_text}"
    elif outlet:
        core = f"the process handles {feed} and delivers {outlet}"
    else:
        first = _split_sentences(clean)[0]
        first = re.sub(r", which [^,.]+(?=,|\.)", "", first)
        core = first.rstrip(".")

    sentence = core[0].upper() + core[1:]
    if not sentence.endswith("."):
        sentence += "."

    return {
        "feed": feed,
        "outlet": outlet,
        "actions": action_text,
        "sentence": sentence,
    }


def _combine_area_from_pfd_summaries(
    *,
    area_label: str,
    pfd_blocks: list[dict[str, str]],
) -> str:
    """Build Area Purpose: concise PFD essences, connected into one area story."""
    blocks = [b for b in pfd_blocks if (b.get("process_summary") or "").strip()]
    if not blocks:
        return (
            f"{area_label}: no Process Summary text was available yet for the "
            f"PFDs in this area."
        )

    multi = len(blocks) > 1
    action_limit = 5 if multi else 7
    essences: list[dict[str, str]] = []
    for block in blocks:
        essence = _concise_pfd_essence(
            str(block.get("process_summary") or ""),
            action_limit=action_limit,
        )
        if not essence.get("sentence"):
            continue
        essence["label"] = _short_pfd_name(str(block.get("label") or "PFD"))
        essences.append(essence)

    if not essences:
        return (
            f"{area_label}: Process Summaries for this area could not be condensed."
        )

    feeds = _unique_keep_order([e["feed"] for e in essences if e.get("feed")])
    outlets = _unique_keep_order([e["outlet"] for e in essences if e.get("outlet")])
    action_bits: list[str] = []
    for e in essences:
        for part in re.split(r", and | and |, ", e.get("actions") or ""):
            if part.strip():
                action_bits.append(part.strip())
    actions = _unique_keep_order(action_bits)[:8]
    theme = _area_purpose_theme(feeds, actions, outlets)

    # Opening: clear area purpose (why this area exists).
    lead = f"{area_label} {theme}."

    # Body: connected concise PFD essences — not raw Process Summary paste.
    connectors = {0: "First", 1: "Then", 2: "After that"}
    body_parts: list[str] = []
    for index, essence in enumerate(essences):
        label = essence["label"]
        step = essence["sentence"].rstrip(".")
        # "The process …" → keep as clause after "on PFD-…"
        step_l = step[0].lower() + step[1:] if step else ""
        step_l = re.sub(r"^the process\s+", "", step_l, flags=re.I)
        if len(essences) == 1:
            body_parts.append(f"On {label}, the process {step_l}.")
        else:
            bridge = connectors.get(index, "Next")
            body_parts.append(f"{bridge}, on {label}, the process {step_l}.")

    body = " ".join(body_parts).strip()

    # Closing: area hand-off / overall duty.
    final_outlet = outlets[-1] if outlets else ""
    start_feed = feeds[0] if feeds else "feed"
    if final_outlet:
        close = (
            f" Taken as a whole, {area_label} carries the duty from {start_feed} "
            f"through to {final_outlet}."
        )
    elif multi:
        close = (
            f" Taken as a whole, these drawings define the complete {area_label} "
            f"process duty from the first PFD to the last."
        )
    else:
        close = ""

    return f"{lead} {body}{close}".strip()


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

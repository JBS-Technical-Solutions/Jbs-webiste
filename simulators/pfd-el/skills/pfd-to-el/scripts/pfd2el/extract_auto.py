"""Automatic PFD equipment extraction from PDF text (no API key).

Works well when the sheet has a text layer / equipment legend.

**Stream diamonds are NOT read by this module.** Inlet/outlet stream lists
stay empty until a vision pass records the diamonds actually drawn on lines.
Hard-coded topology guesses are off by default — inventing streams would
fill design parameters for equipment that has no stream number on the PFD.
"""

from __future__ import annotations

import re
from pathlib import Path

import pypdfium2 as pdfium

from .connectors import extract_connectors_for_page
from .models import EquipmentItem, HmbTable, PfdExtraction
from .tags import equipment_family, parse_equipment_tag

# Legend-style: E-20302 START-UP FEED ...  or R-20301A/B ELECTRICAL REACTORS
# Also accept 3-digit plant tags (E-201, H-318) used on many PFDs.
_LEGEND_ITEM = re.compile(
    r"\b([A-Z]-\d{3,6}(?:[A-Z](?:/[A-Z])*)?)\s+([A-Z][A-Z0-9 /,&-]{3,80}?)(?=\s+[A-Z]-\d{3,6}\b|\s+GENERAL\b|\s+NOTES?:|\s*$)",
    re.S,
)

_TAG_ONLY = re.compile(
    r"\b([A-Z]-\d{3,6}(?:[A-Z](?:/[A-Z]){0,8})?)\b"
)

_DWG = re.compile(r"\b(\d{3}-\d{3}-\d{3}-[A-Z0-9_]+)\b", re.I)
_TITLE = re.compile(
    r"PROCESS FLOW DIAGRAM\s+(.+?)(?:\s+RATED CASE|\s+GENERAL NOTES)",
    re.S | re.I,
)

# Title-block Area / Module (rule 3) → Equip List "Module or/and Area"
# Area-100, Area 200, AREA:300, Area-A, Area B, Module-100, Module A, …
_AREA_MODULE = re.compile(
    r"\b(?:AREA|MODULE)\s*[-:]?\s*([0-9]{2,4}|[A-Z])\b",
    re.I,
)

# Plant sheet code (preferred for NREL-style PFDs):
#   A101 → Area A1, sheet 01 (1st PFD of Area A1)
#   A102 → Area A1, sheet 02 (2nd PFD of Area A1)
#   A201 → Area A2, sheet 01
# Matches standalone A101 or inside drawing IDs like PFD-61712-A101.
_SHEET_AREA_CODE = re.compile(
    r"(?<![A-Z0-9])A(\d)(\d{2})(?![A-Z0-9])",
    re.I,
)

# Known name snippets from Amogy-style legends / callouts (names only — NOT streams)
_NAME_HINTS = [
    (r"E-20302", "START-UP FEED PRODUCT HEAT EXCHANGER", "exchanger"),
    (r"E-20401", "PRODUCT COOLER HEAT EXCHANGER", "exchanger"),
    (r"F-20303", "REFORMATE FILTERS", "filter"),
    (r"R-20301A/B", "ELECTRICAL REACTORS", "reactor"),
    (r"E-20101A/B/C/D/E/F", "FEED-PRODUCT HEAT EXCHANGER", "exchanger"),
    (r"F-20103A/B/C/D/E/F", "REFORMATE FILTERS", "filter"),
    (r"R-20201A/B/C/D/E/F", "JACKETED COMBUSTION REACTOR", "reactor"),
    (r"F-20402A/B", "ANALYZER INLET FILTERS", "filter"),
    (r"F-20202A/B/C/D/E/F", "ANALYZER INLET FILTERS", "filter"),
    (r"C-20501", "AIR COMPRESSOR", "compressor"),
    (r"F-20502", "AIR COMPRESSOR FILTER", "filter"),
]


def pdf_text(pdf_path: Path) -> str:
    pdf = pdfium.PdfDocument(str(pdf_path))
    parts = []
    for i in range(len(pdf)):
        parts.append(pdf[i].get_textpage().get_text_range() or "")
    pdf.close()
    return "\n".join(parts)


def pdf_page_texts(pdf_path: Path) -> list[str]:
    """Per-page text (index 0 = PDF page 1)."""
    pdf = pdfium.PdfDocument(str(pdf_path))
    parts: list[str] = []
    try:
        for i in range(len(pdf)):
            parts.append(pdf[i].get_textpage().get_text_range() or "")
    finally:
        pdf.close()
    return parts


def pdf_page_text(pdf_path: Path, page: int) -> str:
    """Text for one 1-based PDF page only (streaming — does not load all pages)."""
    pdf = pdfium.PdfDocument(str(pdf_path))
    try:
        i = int(page) - 1
        if i < 0 or i >= len(pdf):
            return ""
        return pdf[i].get_textpage().get_text_range() or ""
    finally:
        pdf.close()


_TAG_LOOKALIKE = re.compile(
    r"^[A-Z]{1,6}-?\d{2,6}(?:[A-Z](?:/[A-Z])*)?$",
    re.I,
)


def _clean_name(name: str) -> str:
    name = re.sub(r"\s+", " ", name).strip(" -/,&")
    # OCR often glues note refs as NOTE1 / NOTE2 (no word break before the digit).
    name = re.split(
        r"\b(?:NOTES?\d*|OSBL|NNF|TYP\.?|SP)\b", name, maxsplit=1
    )[0].strip(" -/,&")
    name = name[:80]
    # OCR often glues the next tag as the "name" (H-310 → "D-301"). Reject those.
    if _TAG_LOOKALIKE.match(name):
        return ""
    # Also reject when the cleaned token is mostly another plant tag.
    if re.fullmatch(r"[A-Z]-\d{3,6}(?:[A-Z](?:/[A-Z])*)?", name, re.I):
        return ""
    return name


def parse_sheet_area_code(text: str) -> tuple[str, str] | None:
    """Parse plant sheet code ``A101`` → (``Area-A1``, ``01``).

    Convention (facility PFD numbering):
      - ``A101``: Area **A1**, PFD sequence **01** (1st sheet of that area)
      - ``A102``: Area **A1**, PFD sequence **02** (2nd sheet of that area)
      - ``A201``: Area **A2**, PFD sequence **01**

    Returns ``(area_label, sheet_seq)`` or ``None``.
    """
    if not text:
        return None
    m = _SHEET_AREA_CODE.search(str(text).upper())
    if not m:
        return None
    area_n, sheet_seq = m.group(1), m.group(2)
    return f"Area-A{area_n}", sheet_seq


def parse_module_or_area(text: str) -> str | None:
    """Read facility Area/Module from PFD title-block / drawing text (rule 3).

    Priority:
      1. Explicit ``Area-100`` / ``Module-A`` wording on the sheet
      2. Sheet code ``A101`` / ``A102`` / ``…`` embedded in drawing number or title
         (``A1`` = area, ``01``/``02`` = PFD sequence within that area)

    Returns a normalized label like ``Area-A1`` or ``Area-100``, else ``None``.
    """
    if not text:
        return None
    m = _AREA_MODULE.search(text)
    if m:
        token = m.group(1).upper()
        kind = "Area" if re.search(r"\bAREA\b", m.group(0), re.I) else "Module"
        return f"{kind}-{token}"
    coded = parse_sheet_area_code(text)
    if coded:
        return coded[0]
    return None


def _redundancy_from_suffix(tag: str) -> str | None:
    m = re.search(r"([A-Z](?:/[A-Z])+)$", tag.upper())
    if not m:
        return None
    n = len(m.group(1).split("/"))
    return f"{n} parallel" if n > 1 else None


def extract_equipment_from_text(text: str) -> PfdExtraction:
    """Tags + names from PDF text. Stream lists always empty (no diamond inventing)."""
    flat = re.sub(r"[ \t]+", " ", text or "")
    flat = re.sub(r"\n+", "\n", flat)

    by_tag: dict[str, EquipmentItem] = {}

    upper = flat.upper()
    for tag_pat, name, kind in _NAME_HINTS:
        if tag_pat.upper() in upper or tag_pat.split("A/")[0].upper() in upper:
            tag = tag_pat
            by_tag[tag] = EquipmentItem(
                tag=tag,
                name=name.title(),
                kind=kind,
                redundancy=_redundancy_from_suffix(tag),
                inlet_streams=[],
                outlet_streams=[],
                confidence=0.92,
                notes="From PFD equipment legend / notes (streams not assigned — need diamonds)",
            )

    def _covered_by_group(tag: str, existing: dict[str, EquipmentItem]) -> bool:
        m = re.match(r"^([A-Z]-\d{4,6})([A-Z])$", tag)
        if not m:
            return False
        stem, letter = m.group(1), m.group(2)
        for t in existing:
            if "/" not in t:
                continue
            if not t.startswith(stem):
                continue
            suffix = t[len(stem) :]
            if letter in suffix.split("/"):
                return True
        return False

    for m in _LEGEND_ITEM.finditer(upper):
        tag, name = m.group(1), _clean_name(m.group(2))
        if parse_equipment_tag(tag) is None:
            continue
        if tag in by_tag or _covered_by_group(tag, by_tag):
            continue
        kind = None
        parsed = parse_equipment_tag(tag)
        if parsed:
            kind = {
                "exchanger": "exchanger",
                "reactor": "reactor",
                "filter": "filter",
                "compressor": "compressor",
                "pump": "pump",
                "vessel": "vessel",
            }.get(equipment_family(parsed))
        # Empty name after tag-lookalike rejection → leave None (vision fills).
        by_tag[tag] = EquipmentItem(
            tag=tag,
            name=name.title() if name else None,
            kind=kind,
            redundancy=_redundancy_from_suffix(tag),
            inlet_streams=[],
            outlet_streams=[],
            confidence=0.8,
            notes="Parsed from PDF text near tag (no stream diamonds)",
        )

    for m in _TAG_ONLY.finditer(upper):
        tag = m.group(1)
        if parse_equipment_tag(tag) is None:
            continue
        if tag in by_tag or _covered_by_group(tag, by_tag):
            continue
        base = re.sub(r"[A-Z](?:/[A-Z])+$", "", tag)
        if any(t.startswith(base) and ("/" in t or len(t) > len(tag)) for t in by_tag):
            continue
        kind = None
        parsed = parse_equipment_tag(tag)
        if parsed:
            kind = {
                "exchanger": "exchanger",
                "reactor": "reactor",
                "filter": "filter",
                "compressor": "compressor",
                "pump": "pump",
                "vessel": "vessel",
            }.get(equipment_family(parsed))
        by_tag[tag] = EquipmentItem(
            tag=tag,
            kind=kind,
            inlet_streams=[],
            outlet_streams=[],
            redundancy=_redundancy_from_suffix(tag),
            confidence=0.65,
            notes="Tag from PDF text (no stream diamonds)",
        )

    grouped_stems = {
        re.match(r"^([A-Z]-\d{4,6})", t).group(1)
        for t in by_tag
        if "/" in t and re.match(r"^([A-Z]-\d{4,6})", t)
    }
    for tag in list(by_tag):
        if _covered_by_group(tag, by_tag):
            del by_tag[tag]
            continue
        m = re.match(r"^([A-Z]-\d{4,6})[A-Z]$", tag)
        if m and m.group(1) in grouped_stems:
            del by_tag[tag]

    equipment = sorted(by_tag.values(), key=lambda e: e.tag)

    dwg = None
    m = _DWG.search(flat)
    if m:
        dwg = m.group(1)

    title = None
    m = _TITLE.search(flat)
    if m:
        title = _clean_name(m.group(1).replace("\n", " "))
        if len(title) > 80:
            title = title[:80]

    rev = None
    if re.search(r"\bD\s+ISSUED FOR DESIGN\b", upper):
        rev = "D"
    elif re.search(r"\bC\s+ISSUED FOR DESIGN\b", upper):
        rev = "C"

    # Prefer full-page text; fall back to drawing id alone (e.g. …-A101).
    module_or_area = parse_module_or_area(flat) or (
        parse_module_or_area(dwg) if dwg else None
    )
    sheet_code = parse_sheet_area_code(flat) or (
        parse_sheet_area_code(dwg) if dwg else None
    )

    notes = [
        "Equipment auto-extracted from PDF text layer / legend.",
        "Stream diamonds NOT read automatically — inlet/outlet left empty.",
        "Design Cap/Duty/dP/Op–Des stay blank until diamonds are recorded (vision).",
    ]
    if module_or_area:
        if sheet_code and module_or_area == sheet_code[0]:
            notes.append(
                f"Sheet code Area `{module_or_area}` (PFD seq {sheet_code[1]}) "
                f"→ Equip List Module column."
            )
        else:
            notes.append(
                f"Title-block Module/Area `{module_or_area}` → Equip List Module column."
            )

    pfd = PfdExtraction(
        drawing_number=dwg,
        title=title or "Process Flow Diagram",
        revision=rev,
        module_or_area=module_or_area,
        equipment=equipment,
        stream_ids=[],
        notes=notes,
    )
    # Rule 5: off-page / inter-PFD connectors from title/callout text
    return extract_connectors_for_page(flat, pfd)


def _load_pfd201_topology() -> tuple[dict[str, dict[str, list[str]]], frozenset[str]]:
    """Load verified diamond map from examples/pfd201_stream_topology.json."""
    topo_path = Path(__file__).resolve().parents[2] / "examples" / "pfd201_stream_topology.json"
    with_d: dict[str, dict[str, list[str]]] = {}
    no_d: set[str] = set()
    if topo_path.exists():
        import json

        raw = json.loads(topo_path.read_text(encoding="utf-8"))
        for tag, info in (raw.get("with_diamonds") or {}).items():
            with_d[str(tag).upper()] = {
                "inlet_streams": list(info.get("inlet_streams") or []),
                "outlet_streams": list(info.get("outlet_streams") or []),
                "duty_inlet_streams": list(info.get("duty_inlet_streams") or []),
                "duty_outlet_streams": list(info.get("duty_outlet_streams") or []),
            }
        no_d = {str(t).upper() for t in (raw.get("no_diamonds") or {}).keys()}
    return with_d, frozenset(no_d)


def _pfd201_tag_key(tag: str | None) -> str:
    return (tag or "").strip().upper()


def _pfd201_lookup(
    tag: str,
    with_d: dict[str, dict[str, list[str]]],
    no_d: frozenset[str],
) -> tuple[str, dict[str, list[str]] | None]:
    """Exact tag, then stem match (E-20101 ↔ E-20101A/B/C/D/E/F)."""
    key = _pfd201_tag_key(tag)
    if key in no_d:
        return "blank", None
    if key in with_d:
        return "linked", with_d[key]
    stem = key.split("A/", 1)[0]
    for blank in no_d:
        if blank == stem or blank.startswith(stem) or stem.startswith(blank.split("A/", 1)[0]):
            return "blank", None
    for mapped, info in with_d.items():
        mapped_stem = mapped.split("A/", 1)[0]
        if mapped == stem or mapped.startswith(stem) or stem.startswith(mapped_stem):
            return "linked", info
    return "unknown", None


# Lazy-loaded; refresh on each apply so a restored topology file is picked up.
_PFD201_STREAMS_WITH_DIAMONDS, _PFD201_NO_STREAM_DIAMONDS = _load_pfd201_topology()


def apply_verified_stream_links_pfd201(pfd: PfdExtraction) -> PfdExtraction:
    """Attach stream diamonds only where they exist on PFD_201.

    - Tags in topology ``with_diamonds`` → fill inlet/outlet → design params calculate
    - Tags in ``no_diamonds`` → empty lists → design params blank
    - Unknown tags → left unchanged (empty from text extract)
    """
    global _PFD201_STREAMS_WITH_DIAMONDS, _PFD201_NO_STREAM_DIAMONDS
    with_d, no_d = _load_pfd201_topology()
    _PFD201_STREAMS_WITH_DIAMONDS, _PFD201_NO_STREAM_DIAMONDS = with_d, no_d
    if not with_d and not no_d:
        notes = list(pfd.notes or []) + [
            "PFD_201 verified diamonds skipped — pfd201_stream_topology.json missing."
        ]
        return pfd.model_copy(update={"notes": notes})

    out = []
    for eq in pfd.equipment:
        kind, info = _pfd201_lookup(eq.tag, with_d, no_d)
        if kind == "blank":
            out.append(
                eq.model_copy(
                    update={
                        "inlet_streams": [],
                        "outlet_streams": [],
                        "duty_inlet_streams": [],
                        "duty_outlet_streams": [],
                        "notes": (eq.notes or "")
                        + "; no stream diamonds on drawing — design params blank",
                    }
                )
            )
            continue
        if kind == "linked" and info is not None:
            out.append(
                eq.model_copy(
                    update={
                        "inlet_streams": list(info["inlet_streams"]),
                        "outlet_streams": list(info["outlet_streams"]),
                        "duty_inlet_streams": list(info.get("duty_inlet_streams") or []),
                        "duty_outlet_streams": list(info.get("duty_outlet_streams") or []),
                        "notes": (eq.notes or "")
                        + "; stream diamonds from verified PFD_201 topology",
                    }
                )
            )
            continue
        out.append(eq)

    stream_ids = sorted(
        {s for eq in out for s in eq.inlet_streams + eq.outlet_streams},
        key=lambda x: (len(x), x),
    )
    n_with = sum(1 for e in out if e.inlet_streams or e.outlet_streams)
    n_blank = sum(
        1 for e in out if _pfd201_lookup(e.tag, with_d, no_d)[0] == "blank"
    )
    notes = list(pfd.notes or []) + [
        f"PFD_201 verified diamonds: {n_with} equipment with streams, "
        f"{n_blank} without (design params blank).",
    ]
    drawing = pfd.drawing_number or "005-140-003-PFD_201"
    return pfd.model_copy(
        update={
            "equipment": out,
            "stream_ids": stream_ids,
            "notes": notes,
            "drawing_number": drawing,
        }
    )


# Back-compat alias (old name pointed at invent-all map — now verified-only)
def apply_rated_connectivity_amogy_reformer(pfd: PfdExtraction) -> PfdExtraction:
    return apply_verified_stream_links_pfd201(pfd)


def merge_stream_links(base: PfdExtraction, prior: PfdExtraction) -> PfdExtraction:
    """Keep prior inlet/outlet only for non-mapped tags (vision fills).

    PFD_201 tags in the verified diamond map always keep ``base`` (re-read topology),
    so stale wrong links in work/extract cannot stick.

    Also preserves prior inter-PFD ``connectors`` (rule 5) when the new extract
    has fewer/none.
    """
    prior_by_tag = {e.tag: e for e in prior.equipment}
    bad_notes = ("invents stream", "hard-coded", "inferred for rated-case")
    merged = []
    for eq in base.equipment:
        # Verified map / no-diamond list already applied on base — do not restore prior
        if eq.tag in _PFD201_NO_STREAM_DIAMONDS or eq.tag in _PFD201_STREAMS_WITH_DIAMONDS:
            merged.append(eq)
            continue
        old = prior_by_tag.get(eq.tag)
        note_l = (old.notes or "").lower() if old else ""
        if (
            old
            and (old.inlet_streams or old.outlet_streams)
            and not any(b in note_l for b in bad_notes)
        ):
            merged.append(
                eq.model_copy(
                    update={
                        "inlet_streams": list(old.inlet_streams),
                        "outlet_streams": list(old.outlet_streams),
                        "notes": (eq.notes or "")
                        + "; preserved stream diamonds from prior extract",
                    }
                )
            )
        else:
            merged.append(eq)
    stream_ids = sorted(
        {s for e in merged for s in e.inlet_streams + e.outlet_streams},
        key=lambda x: (len(x), x),
    )
    connectors = list(base.connectors or [])
    if (prior.connectors or []) and len(prior.connectors or []) > len(connectors):
        connectors = list(prior.connectors)
    elif prior.connectors:
        # union by direction+stream+remote_pfd
        keys = {
            (c.direction, c.stream_id, c.remote_pfd or "")
            for c in connectors
        }
        for c in prior.connectors:
            key = (c.direction, c.stream_id, c.remote_pfd or "")
            if key not in keys:
                connectors.append(c)
                keys.add(key)
    return base.model_copy(
        update={"equipment": merged, "stream_ids": stream_ids, "connectors": connectors}
    )


def empty_hmb_for_streams(
    stream_ids: list[str], *, unit_system: str = "SI as printed on PFD (C, barg, kg/hr)"
) -> HmbTable:
    from .models import StreamData

    streams = {sid: StreamData(stream_id=sid) for sid in stream_ids}
    return HmbTable(
        unit_system=unit_system,
        streams=streams,
        notes=[
            "HMB numeric cells not in PDF text layer (outlined). "
            "Agent/vision pass should fill temperature_C, pressure_barg, mass_flow_kg_hr, enthalpy_kW."
        ],
    )


def looks_like_pfd201(pfd: PfdExtraction) -> bool:
    """True when drawing id or distinctive Amogy tags say this is PFD_201."""
    blob = f"{pfd.drawing_number or ''} {pfd.title or ''}".upper()
    if "PFD_201" in blob or "005-140-003" in blob:
        return True
    tags = {(e.tag or "").upper() for e in pfd.equipment}
    markers = {
        "E-20101A/B/C/D/E/F",
        "R-20201A/B/C/D/E/F",
        "C-20501",
        "E-20401",
        "F-20103A/B/C/D/E/F",
    }
    return len(tags & markers) >= 2


def finalize_page_extract(
    pfd: PfdExtraction,
    *,
    page: int | None = None,
    apply_verified_links: bool = True,
) -> tuple[PfdExtraction, HmbTable]:
    """Apply verified diamonds (known drawings) and build empty HMB skeleton."""
    if page is not None:
        pfd = pfd.model_copy(update={"page": int(page)})
    if apply_verified_links and looks_like_pfd201(pfd):
        pfd = apply_verified_stream_links_pfd201(pfd)
    hmb = empty_hmb_for_streams(pfd.stream_ids or [])
    return pfd, hmb


def auto_extract_page_text(
    text: str,
    *,
    page: int,
    apply_verified_links: bool = True,
) -> tuple[PfdExtraction, HmbTable]:
    """Extract one PFD page from that page's text layer only (not whole PDF)."""
    pfd = extract_equipment_from_text(text or "")
    notes = list(pfd.notes) + [f"Extracted from PDF page {int(page)} text layer only."]
    pfd = pfd.model_copy(update={"notes": notes, "page": int(page)})
    return finalize_page_extract(
        pfd, page=page, apply_verified_links=apply_verified_links
    )


def auto_extract_pdf(
    pdf_path: Path, *, apply_verified_links: bool = True
) -> tuple[PfdExtraction, HmbTable]:
    """Extract equipment from full PDF text; attach verified diamonds for known drawings.

    Prefer ``auto_extract_page_text`` / per-page loop for multi-sheet PDFs so each
    page keeps its own equipment + HMB pairing.
    """
    text = pdf_text(pdf_path)
    pfd = extract_equipment_from_text(text)
    return finalize_page_extract(pfd, page=None, apply_verified_links=apply_verified_links)


def auto_extract_all_pages(
    pdf_path: Path, *, apply_verified_links: bool = True
) -> list[tuple[int, PfdExtraction, HmbTable]]:
    """One (page, pfd, hmb) tuple per PDF page — HMB skeleton only (OCR fills later)."""
    out: list[tuple[int, PfdExtraction, HmbTable]] = []
    for i, text in enumerate(pdf_page_texts(pdf_path), start=1):
        pfd, hmb = auto_extract_page_text(
            text, page=i, apply_verified_links=apply_verified_links
        )
        out.append((i, pfd, hmb))
    return out

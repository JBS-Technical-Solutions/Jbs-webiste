"""Pull API-14C-like equipment tags and names from PDF text / OCR snippets."""

from __future__ import annotations

import re
from collections import defaultdict

from .models import EquipmentItem, PfdExtraction
from .tags import parse_api14c_tag

# HBG-5870, MBF-8250, HAP-2856/2857, HAP-2856
TAG_RE = re.compile(
    r"\b([A-Z]{3})-?\s*(\d{3,5})(?:\s*/\s*(\d{2,5}))?\b",
    re.I,
)
STREAM_RE = re.compile(r"\b(\d{1,3}[LV]?)\b")
REDUNDANCY_RE = re.compile(r"\b(\d\s*[xX×]\s*\d{1,3}\s*%|\d+[xX]\d+%)\b")


def _norm_tag(letters: str, num: str, alt: str | None) -> str:
    base = f"{letters.upper()}-{num}"
    return f"{base}/{alt}" if alt else base


def find_tags_in_text(text: str) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    for m in TAG_RE.finditer(text or ""):
        tag = _norm_tag(m.group(1), m.group(2), m.group(3))
        if parse_api14c_tag(tag.split("/")[0] if "/" in tag else tag) is None and not parse_api14c_tag(
            re.sub(r"/.*", "", tag)
        ):
            # still keep 3-letter industrial tags even if parse is picky
            pass
        key = tag.upper()
        if key not in seen:
            seen.add(key)
            found.append(tag.upper() if tag[1:3].isalpha() else tag)
    # Prefer canonical upper
    out = []
    for t in found:
        letters, rest = t.split("-", 1) if "-" in t else (t[:3], t[3:])
        out.append(f"{letters.upper()}-{rest}")
    return out


def guess_name_near_tag(text: str, tag: str) -> str | None:
    """Best-effort: grab nearby ALL-CAPS words after the tag in text."""
    # Collapse whitespace
    flat = re.sub(r"\s+", " ", text or "")
    # Look for TAG then name-like phrase
    letters, num = tag.split("-", 1)[0], tag.split("-", 1)[1].split("/")[0]
    pat = re.compile(
        rf"{letters}-?\s*{num}(?:\s*/\s*\d+)?\s+([A-Z][A-Z0-9 /&-]{{3,60}})",
        re.I,
    )
    m = pat.search(flat)
    if not m:
        return None
    name = m.group(1).strip(" -/")
    # Cut at next tag-looking token
    name = re.split(r"\b[A-Z]{3}-?\d{3,5}\b", name)[0].strip(" -/")
    if len(name) < 4:
        return None
    return name.title() if name.isupper() else name


def extract_pfd_from_text(text: str, *, drawing_hint: str | None = None) -> PfdExtraction:
    tags = find_tags_in_text(text)
    # Dedupe duplex like HAP-2856 and HAP-2856/2857 → keep longer form
    by_base: dict[str, str] = {}
    for t in tags:
        base = re.sub(r"/.*", "", t)
        prev = by_base.get(base)
        if prev is None or len(t) > len(prev):
            by_base[base] = t
    tags = list(by_base.values())

    equipment: list[EquipmentItem] = []
    for tag in tags:
        name = guess_name_near_tag(text, tag)
        equipment.append(
            EquipmentItem(
                tag=tag,
                name=name,
                inlet_streams=[],
                outlet_streams=[],
                confidence=0.55,
                notes="Tag from PDF text/OCR; stream links need vision or manual fill",
            )
        )

    # Drawing number heuristic
    dwg = drawing_hint
    m = re.search(r"\b([A-Z]{2,5}-[A-Z]{2,5}-[A-Z]{2,5}-\d{2})\b", text or "")
    if m:
        dwg = m.group(1)

    return PfdExtraction(
        drawing_number=dwg,
        title=None,
        equipment=equipment,
        stream_ids=[],
        notes=[
            "Text-only extraction: equipment tags found, inlet/outlet streams empty until vision pass",
        ],
    )

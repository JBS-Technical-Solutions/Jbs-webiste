"""Equipment Types Summary catalog — identity help for PFD → Equipment List.

Loaded from ``references/equipment_types_catalog.json`` (built from
``Equipment_Types_Summary.docx``). Used to:

* map PFD legend / equipment **names** → Type Name + process family
* map tag **prefixes** (H-, P-, K-, R-, …) → likely equipment type / family
* annotate HMB sufficiency notes (does **not** invent HMB numbers)

Retains existing API-14C / plant tag split rules; this catalog is an
additional knowledge layer.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

_CATALOG_PATH = (
    Path(__file__).resolve().parents[2] / "references" / "equipment_types_catalog.json"
)


@lru_cache(maxsize=1)
def load_equipment_types_catalog(path: str | None = None) -> dict[str, Any]:
    p = Path(path) if path else _CATALOG_PATH
    if not p.exists():
        return {"schema_version": "1.0", "equipment_types": [], "notes": ["catalog missing"]}
    return json.loads(p.read_text(encoding="utf-8"))


def all_equipment_types() -> list[dict[str, Any]]:
    return list(load_equipment_types_catalog().get("equipment_types") or [])


_GENERIC_KEYWORDS = frozenset(
    {
        "heat",
        "process",
        "liquid",
        "gas",
        "solid",
        "system",
        "unit",
        "feed",
        "product",
        "flow",
        "steam",
        "water",
        "air",
        "high",
        "low",
        "direct",
        "contact",
        "package",
        "area",
    }
)

# Shared across many solids-handling types — alone must not pick Water-Cooled Screw, etc.
_WEAK_KEYWORDS = frozenset({"conveyor"})


# Specialty catalog rows must see cue words in the printed legend name.
# Prevents "Electrical Reactors" → Circulating Fluidized Bed / turbine generator.
_SPECIALTY_NAME_CUES: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        r"circulating|fluidized-bed reactor|fluidized bed reactor|combustor.?regenerator|riser reactor",
        ("fluidized", "circulating", "cfb", "riser", "regenerator", "pyrolysis"),
    ),
    (
        r"fixed-bed|hydrotreater|hydrocracker|\bwgs\b|catalytic reactor",
        ("fixed", "catalytic", "wgs", "hydrotreater", "hydrocracker", "hydrotreat", "hydrocrack"),
    ),
    (
        r"steam turbine|electrical generator|thermal power",
        ("turbine", "generator", "power generation", "reheat"),
    ),
    (
        r"steam methane reformer|\bsmr\b|syngas generator",
        ("reformer", "smr", "syngas", "methane"),
    ),
    (
        r"fluidized-bed heat exchanger|solids cooler",
        ("fluidized", "solids cooler", "catalyst cooler"),
    ),
)


def catalog_entry_fits_printed_name(
    entry: Optional[dict[str, Any]], name: Optional[str]
) -> bool:
    """True only when specialty catalog rows match cues in the PFD legend name.

    Generic rows (no specialty pattern) always pass. Specialty rows fail unless
    at least one cue appears in the printed name — so a bare \"reactor\" never
    inherits CFB / combustor-regenerator / turbine how-it-works text.
    """
    if not entry:
        return False
    text = (name or "").lower()
    et = (entry.get("equipment_type") or "").lower()
    if not et:
        return False
    for et_pat, cues in _SPECIALTY_NAME_CUES:
        if not re.search(et_pat, et, flags=re.I):
            continue
        if any(re.search(rf"\b{re.escape(c)}\b", text) for c in cues):
            return True
        return False
    return True


def _score_name(entry: dict[str, Any], name: str) -> int:
    text = name.lower()
    et = (entry.get("equipment_type") or "").lower()
    score = 0
    # Strong: full type phrase appears
    short = re.split(r"\(", et)[0].strip().lower()
    if short and short in text:
        score += 20
    seen_kw: set[str] = set()
    for kw in entry.get("name_keywords") or []:
        if not kw or kw in _GENERIC_KEYWORDS or kw in seen_kw:
            continue
        seen_kw.add(kw)
        if re.search(rf"\b{re.escape(kw)}s?\b", text):
            if kw in _WEAK_KEYWORDS:
                score += 1
            else:
                score += 4 if len(kw) > 5 else 2
    # Printed tag listed on this catalog row (e.g. S-102 → Vibrating Feeder)
    for m in re.finditer(r"\b([A-Z]{1,3}-\d+[A-Z]?)\b", name.upper()):
        tag = m.group(1)
        facility = (entry.get("facility_tagging") or "").upper()
        industry = (entry.get("industry_tagging") or "").upper()
        if tag in facility or tag in industry:
            score += 15
            break
    # Specialty boosts
    if "heater" in text and "exchanger" not in text:
        if "heater" in et or "furnace" in et:
            score += 8
        if "exchanger" in et and "furnace" not in et and "heater" not in short:
            score -= 6
    if "exchanger" in text and "exchanger" in et:
        score += 6
    if "pump" in text and "pump" in et:
        score += 6
    if "compressor" in text and "compressor" in et:
        score += 6
    # Bare "reactor" must NOT promote CFB / fixed-bed / SMR specialty rows.
    # Those need catalog_entry_fits_printed_name cues; only a light boost here.
    if "reactor" in text and "reactor" in et:
        if catalog_entry_fits_printed_name(entry, name):
            score += 6
        else:
            score -= 12
    if "vibratory" in text or "vibrating" in text:
        if "vibrat" in et:
            score += 8
        if "water-cooled" in et or "screw" in short:
            score -= 6
    # Hopper feeder without vibrate/screen must NOT collapse onto Vibrating Feeder
    if "hopper feeder" in text and "vibrat" not in text and "screen" not in text:
        if "vibrat" in et or "screening" in et:
            score -= 12
    # Screener feeder needs screen/screener tokens for vibrating/screening row
    if "screener" in text or "screening" in text:
        if "vibrat" in et or "screening" in et or "feeder" in et:
            score += 6
    if "stacker" in text or "radial" in text:
        if "belt" in et:
            score += 8
        if "water-cooled" in et or "screw" in short:
            score -= 6
    # Conveyor / feeder / hopper / bin must not collapse onto dryer / hammermill / cooler rows
    if re.search(r"\b(conveyor|feeder|hopper|bin|stacker|loader)\b", text) and not re.search(
        r"\b(dryer|hammermill|hammer\s*mill)\b", text
    ):
        if "dryer" in et or "hammermill" in et or "comminutor" in et or "size reduc" in et:
            score -= 14
        if "cooler" not in text and ("cooler" in et or "fines" in et):
            score -= 10
        if "screw" in text and ("screw" in et or "conveyor" in et or "feeder" in et) and "cooler" not in et:
            score += 8
    if "dryer" in text and "dryer feed" not in text and "dryer" in et:
        score += 8
    if "hammermill" in text or "hammer mill" in text:
        if "hammermill" in et or "comminutor" in et or "size reduc" in et:
            score += 10
        # Surge / feed bin next to a mill is storage, not the mill itself
        if re.search(r"\b(bin|hopper)\b", text):
            score -= 16
    # Hard reject specialty mismatches (Electrical Reactors ≠ CFB / turbine)
    if not catalog_entry_fits_printed_name(entry, name):
        return -100
    return score


def lookup_by_name(name: Optional[str]) -> Optional[dict[str, Any]]:
    """Best catalog match for a PFD equipment-list / legend name."""
    if not name or not str(name).strip():
        return None
    best: dict[str, Any] | None = None
    best_score = 0
    for entry in all_equipment_types():
        if not catalog_entry_fits_printed_name(entry, name):
            continue
        sc = _score_name(entry, str(name))
        if sc > best_score:
            best_score = sc
            best = entry
    # Require a meaningful specialty hit (not just generic tokens)
    if best is None or best_score < 4:
        return None
    return best


def lookup_by_tag_prefix(tag: Optional[str]) -> Optional[dict[str, Any]]:
    """Match facility/industry tag prefix (first letter or letters before digits)."""
    if not tag:
        return None
    t = tag.strip().upper().replace(" ", "")
    # Plant E-20101 or API14C HBG-5870
    m = re.match(r"^([A-Z]{1,3})", t)
    if not m:
        return None
    # Prefer single letter for plant tags E-…; for API14C use class letter only for family
    if re.match(r"^[A-Z]-", t):
        prefix = t[0]
    else:
        # API-14C: class letter is first; modifier is next two — catalog uses H/P/K/…
        prefix = t[0]

    candidates = [
        e for e in all_equipment_types() if prefix in (e.get("tag_prefixes") or [])
    ]
    if not candidates:
        return None
    # Prefer most frequently used / first listed when multiple share prefix
    def sort_key(e: dict[str, Any]):
        used = e.get("times_used") or ""
        m2 = re.search(r"(\d+)\s*total", used)
        n = int(m2.group(1)) if m2 else 0
        return (-n, e.get("id") or 999)

    return sorted(candidates, key=sort_key)[0]


def _entry_by_type_substring(needle: str) -> Optional[dict[str, Any]]:
    n = needle.lower()
    for entry in all_equipment_types():
        et = (entry.get("equipment_type") or "").lower()
        if n in et:
            return entry
    return None


def is_plant_e_tag(tag: Optional[str]) -> bool:
    """Plant tags E-20101 / E-20302A — plate-and-frame HEX convention."""
    if not tag:
        return False
    return bool(re.match(r"^E-\d+", str(tag).strip().upper()))


def lookup_catalog_entry(
    *,
    name: Optional[str] = None,
    tag: Optional[str] = None,
) -> Optional[dict[str, Any]]:
    """Resolve Equipment_Types_Summary row for a PFD tag + legend name.

    Plant convention (mandatory): tag ``E-…`` → plate-and-frame heat exchanger.
    Do **not** map those to shell-and-tube (default keyword hit for “heat exchanger”).

    Explicit printed words still win when present:
    air-cooled / ACHE, shell-and-tube, plate-and-frame.
    """
    name_l = (name or "").lower()
    # Explicit legend wording overrides tag convention
    if re.search(r"\bair[\s-]*cooled\b", name_l) or re.search(r"\bache\b", name_l):
        return _entry_by_type_substring("air-cooled") or lookup_by_name(name)
    if re.search(r"\bshell\b", name_l) and re.search(r"\btube\b", name_l):
        return _entry_by_type_substring("shell-and-tube") or lookup_by_name(name)
    if re.search(r"\bplate\b", name_l) and re.search(r"\bframe\b", name_l):
        return _entry_by_type_substring("plate-and-frame") or lookup_by_name(name)

    if is_plant_e_tag(tag):
        return _entry_by_type_substring("plate-and-frame") or lookup_by_name(name)

    return lookup_by_name(name) or lookup_by_tag_prefix(tag)


def how_it_works_text(entry: Optional[dict[str, Any]]) -> str:
    """First How-It-Works sentence from catalog ``how_it_works`` or ``hmb_notes``."""
    if not entry:
        return ""
    how = (entry.get("how_it_works") or "").strip()
    if not how:
        notes = entry.get("hmb_notes") or ""
        m = re.search(
            r"How It Works:\s*(.+?)(?:\s*How Sized:|\s*Info Needed|\Z)",
            notes,
            flags=re.I | re.S,
        )
        how = (m.group(1) if m else "").strip()
    if not how:
        return ""
    return re.split(r"(?<=[.])\s+", how)[0].rstrip(".").strip()


def catalog_type_display_name(entry: Optional[dict[str, Any]]) -> str:
    """Purpose-friendly type phrase (prefer plate-and-frame / ACHE wording)."""
    if not entry:
        return ""
    et = (entry.get("equipment_type") or "").strip()
    et_l = et.lower()
    if "plate-and-frame" in et_l or "plate and frame" in et_l:
        return "plate-and-frame heat exchanger"
    if "air-cooled" in et_l or "ache" in et_l:
        return "air-cooled heat exchanger"
    if "shell-and-tube" in et_l or "shell and tube" in et_l:
        return "shell-and-tube heat exchanger"
    # Default: text before parenthesis
    return re.split(r"\(", et)[0].strip() or et


def type_name_from_catalog(
    *,
    name: Optional[str] = None,
    tag: Optional[str] = None,
) -> Optional[str]:
    entry = lookup_catalog_entry(name=name, tag=tag)
    if not entry:
        return None
    return catalog_type_display_name(entry) or None


def family_from_catalog(
    *,
    name: Optional[str] = None,
    tag: Optional[str] = None,
) -> Optional[str]:
    entry = lookup_catalog_entry(name=name, tag=tag)
    if not entry:
        return None
    return entry.get("family")


def catalog_notes_for(
    *,
    name: Optional[str] = None,
    tag: Optional[str] = None,
) -> Optional[str]:
    entry = lookup_catalog_entry(name=name, tag=tag)
    if not entry:
        return None
    bits = [entry.get("equipment_type") or ""]
    if entry.get("hmb_sufficiency"):
        bits.append(f"HMB: {entry['hmb_sufficiency']}")
    how = how_it_works_text(entry)
    if how:
        bits.append(how[:160])
    return " | ".join(b for b in bits if b)


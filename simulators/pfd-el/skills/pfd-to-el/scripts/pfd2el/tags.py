"""Equipment tag parsing: API-14C and non-API-14C (plant / legend) styles.

Column fill for Type / Modifier / System / Number
-------------------------------------------------
**1. API-14C convention** (when the tag matches)::

    H B G - 5 8 7 0
    | | |   | | | |
    | | |   | | +-+→ Number (last two numerics)
    | | |   +-+----→ System (next two numerics)
    | +-+----------→ Equipment Modifier (next two letters)
    +--------------→ Equipment Type (first letter)

Example: ``HBG-5870`` → Type ``H``, Modifier ``BG``, System ``58``, Number ``70``.

**2. Non-API-14C** (PFD top equipment list / plant tags)::

    a. Use the equipment list at the top of the PFD (tag + name).
    b. Equipment **name** tells the kind (heater, reactor, scrubber, …)
       → Description + Type Name from that name.
    c. Single letter in the tag → Equipment Type column.
    d. If the tag has **exactly three** numerics → first digit → System.
    e. Next two numerics → Number.

Example: ``E-201`` + name ``FEED HEATER`` → Type ``E``, System ``2``,
Number ``01``, description/type from the name.

**Retained older rules** (not removed)::

- Flexible / legacy API-14C (1–3 mod letters, odd digit lengths).
- Longer plant numerics: ``E-20101`` → System ``201``, Number ``01``
  (+ train suffix on Number when present).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

# Primary API-14C: exactly 1 type letter + 2 modifier letters + 4 digits (+ optional /alt)
_API14C_STRICT = re.compile(
    r"^(?P<cls>[A-Z])(?P<mod>[A-Z]{2})-?(?P<sys>\d{2})(?P<num>\d{2})"
    r"(?:\s*/\s*(?P<alt>\d{2,5}))?$",
    re.I,
)

# Legacy flexible API-14C (retained): 1–3 mod letters, 3–5 digits
_API14C_LEGACY = re.compile(
    r"^(?P<cls>[A-Z])(?P<mod>[A-Z]{1,3})-?(?P<num>\d{3,5})(?:\s*/\s*(?P<alt>\d{2,5}))?$",
    re.I,
)

# Non-API-14C / plant: E-201, E-20101, E-20101A/B/C/D/E/F, R-20301A/B, C-20501
# 3–6 digit numeric block (3-digit uses rule 2d/2e)
_PLANT = re.compile(
    r"^(?P<cls>[A-Z])-(?P<num>\d{3,6})(?P<suffix>[A-Z](?:/[A-Z])*)?$",
    re.I,
)

TYPE_LETTER = {
    "M": "Pressure Vessel",
    "A": "Atmospheric Vessel",
    "H": "Heater / Exchanger",
    "E": "Heat Exchanger",
    "R": "Reactor",
    "F": "Filter",
    "C": "Compressor",
    "P": "Pump",
    "V": "Vessel",
    "L": "Flowline / Piping",
    "K": "Pipeline Trap / Driver",
}

MODIFIER_NAME = {
    "BF": "Scrubber / KO Drum",
    "BA": "Separator / Cooler (see class letter)",
    "BB": "Three-Phase Separator",
    "AF": "Contactor / Absorber",
    "AK": "Filter Separator",
    "BG": "Shell & Tube Exchanger",
    "BE": "Plate & Frame Exchanger",
    "EA": "Electric Circulation Heater",
    "AP": "Electric / Fired Preheater-Heater",
    "AA": "Fired Heater / Pump (see class letter)",
}

# Non-API-14C: PFD top equipment-list **name** → Type Name (rule 2b)
# Order matters: more specific patterns first (ACHE before generic exchanger).
_NAME_TYPE_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bACHE\b|\bair[-\s]?cooled\b", re.I), "Air-Cooled Heat Exchanger (ACHE)"),
    (re.compile(r"\bchillers?\b", re.I), "Chiller"),
    (re.compile(r"\bcondensers?\b.*\babsorbers?\b|\babsorbers?\b.*\bcondensers?\b", re.I), "Condenser Absorber"),
    (re.compile(r"\bcondensers?\b", re.I), "Condenser"),
    (re.compile(r"\bscrubbers?\b|\bknock[- ]?outs?\b|\bko\s*drums?\b", re.I), "Scrubber / KO Drum"),
    (re.compile(r"\breactors?\b", re.I), "Reactor"),
    (re.compile(r"\bsurge\s+tanks?\b", re.I), "Surge Tank"),
    (re.compile(r"\bheat\s+recovery\b", re.I), "Heat Recovery Exchanger"),
    (re.compile(r"\bpreheaters?\b|\bheaters?\b", re.I), "Heater"),
    (re.compile(r"\bcoolers?\b|\bexchangers?\b|\bheat\s*exchangers?\b", re.I), "Heat Exchanger"),
    (re.compile(r"\bcompressors?\b", re.I), "Compressor"),
    (re.compile(r"\bpumps?\b", re.I), "Pump"),
    (re.compile(r"\bfilters?\b", re.I), "Filter"),
    (re.compile(r"\bseparators?\b|\bdrums?\b|\bvessels?\b", re.I), "Vessel / Separator"),
    (re.compile(r"\btanks?\b", re.I), "Tank"),
    (re.compile(r"\bcontactors?\b|\babsorbers?\b", re.I), "Contactor / Absorber"),
]


@dataclass
class ParsedTag:
    raw: str
    equipment_type: str
    equipment_modifier: str
    system: str
    number: str
    loop_number: str
    alt_suffix: Optional[str] = None
    # api14c | api14c_legacy | plant | plant_3digit
    scheme: str = "api14c"

    @property
    def tag_normalized(self) -> str:
        if self.scheme.startswith("plant"):
            base = f"{self.equipment_type}-{self.loop_number}"
            if self.alt_suffix:
                return f"{base}{self.alt_suffix}"
            return base
        base = f"{self.equipment_type}{self.equipment_modifier}-{self.loop_number}"
        if self.alt_suffix:
            return f"{base}/{self.alt_suffix}"
        return base

    @property
    def is_non_api14c(self) -> bool:
        return self.scheme.startswith("plant")


def _looks_like_plant_tag(t: str) -> bool:
    """Single letter + dash + digits (E-201 / E-20101…) is non-API-14C plant-style."""
    return bool(re.match(r"^[A-Z]-\d{3,6}", t))


def type_name_from_pfd_name(name: Optional[str]) -> Optional[str]:
    """Infer Type Name from PFD top equipment-list name (non-API-14C rule 2b)."""
    if not name or not str(name).strip():
        return None
    text = str(name).strip()
    for pat, label in _NAME_TYPE_PATTERNS:
        if pat.search(text):
            return label
    return None


def split_api14c_columns(
    tag: str,
) -> Optional[tuple[str, str, str, str, str, Optional[str]]]:
    """Apply API-14C column split rules to a tag.

    Returns ``(type, modifier, system, number, loop_number, alt)`` or ``None``
    if the tag is not API-14C-shaped.

    Rules:
    a. First letter → Equipment Type
    b. Next two letters → Equipment Modifier
    c. Next two numerics → System
    d. Last two numerics → Number
    """
    if not tag:
        return None
    t = tag.strip().upper().replace(" ", "")
    if _looks_like_plant_tag(t):
        return None

    m = _API14C_STRICT.match(t)
    if m:
        cls = m.group("cls").upper()
        mod = m.group("mod").upper()
        system = m.group("sys")
        number = m.group("num")
        loop = system + number
        return cls, mod, system, number, loop, m.group("alt")

    # Retained legacy API-14C shapes (e.g. 3-letter mod or odd digit length)
    m2 = _API14C_LEGACY.match(t)
    if not m2:
        return None
    cls = m2.group("cls").upper()
    mod = m2.group("mod").upper()
    num = m2.group("num")
    if len(num) < 4:
        num = num.zfill(4)
    # Still: first two numerics → system, last two → number
    system, number = num[:2], num[-2:]
    return cls, mod, system, number, num, m2.group("alt")


def split_non_api14c_columns(
    tag: str,
) -> Optional[tuple[str, str, str, str, Optional[str], str]]:
    """Split a non-API-14C / plant tag into Equip List columns.

    Returns ``(type, system, number, loop_number, suffix, scheme)`` or ``None``.

    Rules (rule set 2):
    c. Single letter identifier → Equipment Type
    d. Exactly three numerics → first digit → System
    e. Next two numerics → Number

    Longer numeric blocks keep the previous plant split (retained).
    """
    if not tag:
        return None
    t = tag.strip().upper().replace(" ", "")
    m = _PLANT.match(t)
    if not m:
        return None
    cls = m.group("cls").upper()  # rule 2c: one letter → Type
    num = m.group("num")
    suffix = m.group("suffix")
    if suffix:
        suffix = suffix.upper()

    if len(num) == 3:
        # rule 2d/2e: first digit → System, next two → Number
        system, number = num[0], num[1:]
        scheme = "plant_3digit"
    elif len(num) >= 5:
        # retained older plant split
        system, number = num[:3], num[-2:]
        scheme = "plant"
    else:
        # retained: 4-digit plant → first 2 / last 2
        system, number = num[:2], num[-2:]
        scheme = "plant"

    if suffix:
        number = f"{number}{suffix}"
    return cls, system, number, num, suffix, scheme


def parse_api14c_tag(tag: str) -> Optional[ParsedTag]:
    """Parse an API-14C tag into Equip List Type / Modifier / System / Number.

    Prefers the strict 1+2 letter + 4-digit rule; falls back to legacy flexible
    API-14C shapes. Plant tags (``E-201`` / ``E-20101``) are rejected here — use
    ``parse_plant_tag`` / ``parse_equipment_tag``.
    """
    if not tag:
        return None
    t = tag.strip().upper().replace(" ", "")
    if _looks_like_plant_tag(t):
        return None

    parts = split_api14c_columns(tag)
    if parts is None:
        return None
    cls, mod, system, number, loop, alt = parts
    scheme = "api14c" if _API14C_STRICT.match(t) else "api14c_legacy"
    return ParsedTag(
        raw=tag.strip(),
        equipment_type=cls,
        equipment_modifier=mod,
        system=system,
        number=number,
        loop_number=loop,
        alt_suffix=alt,
        scheme=scheme,
    )


def parse_plant_tag(tag: str) -> Optional[ParsedTag]:
    """Non-API-14C / plant-style tag split (rule set 2 + retained longer splits)."""
    parts = split_non_api14c_columns(tag)
    if parts is None:
        return None
    cls, system, number, loop, suffix, scheme = parts
    return ParsedTag(
        raw=tag.strip(),
        equipment_type=cls,  # rule 2c
        equipment_modifier="",  # no API-14C modifier letters
        system=system,
        number=number,
        loop_number=loop,
        alt_suffix=suffix,
        scheme=scheme,
    )


def parse_equipment_tag(tag: str) -> Optional[ParsedTag]:
    """Try non-API-14C/plant first (E-201…), then API-14C (HBG-5870).

    Both rule sets are retained.
    """
    return parse_plant_tag(tag) or parse_api14c_tag(tag)


# Back-compat alias used by older code/tests
parse_api14c_tag_or_plant = parse_equipment_tag


def describe_equipment(parsed: ParsedTag, name_from_pfd: Optional[str] = None) -> tuple[str, str]:
    """Return (description, type_name) for Equip List columns.

    Non-API-14C (rule 2a/2b): prefer the PFD top equipment-list **name** for
    description and to infer Type Name (heater / reactor / scrubber / …).

    Also uses ``Equipment_Types_Summary`` catalog when a name/tag matches.
    """
    if name_from_pfd:
        desc = name_from_pfd.strip()
    else:
        desc = MODIFIER_NAME.get(parsed.equipment_modifier) or TYPE_LETTER.get(
            parsed.equipment_type, "Equipment"
        )

    # Equipment Types Summary catalog (docx → JSON) — prefer for Type Name
    try:
        from .equipment_catalog import type_name_from_catalog

        catalog_type = type_name_from_catalog(name=name_from_pfd, tag=parsed.raw)
    except Exception:  # noqa: BLE001
        catalog_type = None

    if parsed.is_non_api14c:
        # Rule 2a/2b: Description = exact PFD top-legend name (tag + name on
        # the drawing). Type Name also follows that legend text — prefer the
        # printed name itself so Equip List matches the sheet header; fall
        # back to keyword inference, then catalog, then letter map.
        # Never let catalog overwrite ACHE/pump/etc. with a conflicting
        # generic (e.g. Shell-and-Tube for an ACHE).
        if name_from_pfd and name_from_pfd.strip():
            return desc, desc
        inferred = type_name_from_pfd_name(name_from_pfd)
        if inferred:
            return desc, inferred
        if catalog_type:
            return desc, catalog_type
        type_name = {
            "E": "Heat Exchanger",
            "R": "Reactor",
            "F": "Filter",
            "C": "Compressor",
            "P": "Pump",
            "V": "Vessel",
            "T": "Tank",
            "H": "Heater / Exchanger",
            "D": "Column / Vessel",
            "S": "Separator / Filter",
        }.get(parsed.equipment_type, TYPE_LETTER.get(parsed.equipment_type, "Equipment"))
        return desc, type_name

    key = parsed.equipment_modifier
    type_name = {
        ("H", "BG"): "Shell & Tube Heat Exchanger",
        ("H", "BA"): "Air-Cooled Heat Exchanger",
        ("H", "BE"): "Plate & Frame Heat Exchanger",
        ("H", "EA"): "Electric Circulation Heater",
        ("H", "AP"): "Electric Heater / Preheater",
        ("H", "AA"): "Fired Heater",
        ("M", "BF"): "Scrubber / Knock-Out Drum",
        ("M", "BA"): "Two-Phase Separator",
        ("M", "BB"): "Three-Phase Separator",
        ("M", "AF"): "Contactor / Absorber",
        ("P", "AA"): "Horizontal Centrifugal Pump",
        ("C", "BA"): "Centrifugal Compressor",
        ("C", "BB"): "Reciprocating Compressor",
    }.get((parsed.equipment_type, key), TYPE_LETTER.get(parsed.equipment_type, "Equipment"))
    # Catalog can refine Type Name when PFD legend name is present
    if catalog_type and name_from_pfd:
        type_name = catalog_type
    return desc, type_name


def equipment_family(parsed: ParsedTag, name_from_pfd: Optional[str] = None) -> str:
    # Catalog family from Equipment_Types_Summary (retain old letter maps as fallback)
    try:
        from .equipment_catalog import family_from_catalog

        fam = family_from_catalog(name=name_from_pfd, tag=parsed.raw)
        if fam:
            return fam
    except Exception:  # noqa: BLE001
        pass

    if parsed.is_non_api14c:
        # Plant C-**** is often a conveyor / cooler, not a gas compressor.
        name_l = (name_from_pfd or "").lower()
        if parsed.equipment_type == "C" and re.search(
            r"\b(conveyor|feeder|stacker|screw|cooler)\b", name_l
        ):
            if "cooler" in name_l and "conveyor" not in name_l and "screw" not in name_l:
                return "exchanger"
            return "conveyor"
        if parsed.equipment_type == "M" and re.search(
            r"\b(dryer|hammermill|hammer\s*mill)\b", name_l
        ):
            return "dryer" if "dryer" in name_l else "other"
        if parsed.equipment_type == "T" and re.search(
            r"\b(hopper|bin|lock\s+hopper)\b", name_l
        ):
            return "hopper"
        return {
            "C": "compressor",
            "P": "pump",
            "E": "exchanger",
            "H": "exchanger",
            "R": "reactor",
            "F": "filter",
            "V": "vessel",
            "M": "vessel",
            "A": "vessel",
            "T": "vessel",
            "K": "compressor",
            "S": "vessel",
            "D": "vessel",
        }.get(parsed.equipment_type, "other")

    if parsed.equipment_type == "C":
        return "compressor"
    if parsed.equipment_type == "K":
        return "compressor"
    if parsed.equipment_type == "P":
        return "pump"
    if parsed.equipment_type == "H":
        if parsed.equipment_modifier in {"AP", "EA", "AA"}:
            return "heater"
        return "exchanger"
    if parsed.equipment_type == "E":
        return "exchanger"
    if parsed.equipment_type == "R":
        return "reactor"
    if parsed.equipment_type == "F":
        return "filter"
    if parsed.equipment_type in {"M", "A", "T", "S", "V", "D"}:
        return "vessel"
    return "other"

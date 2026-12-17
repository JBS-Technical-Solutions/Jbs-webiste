"""Post-OCR spelling repair for PFD top-legend equipment names (no LLM).

Only applied to legend-column names. Process-area OCR must not invent names.
"""

from __future__ import annotations

import re

# Known OCR misreads → correct token (uppercase).
_OCR_TOKEN_FIXES: dict[str, str] = {
    "ERAGTION": "FRACTION",
    "ERACTION": "FRACTION",
    "FRACTIONN": "FRACTION",
    "CONDENSOR": "CONDENSER",
    "ABSORBERABSORBER": "ABSORBER",
    "ABSQRBER": "ABSORBER",
    "ABSQRBERABSORBER": "ABSORBER",
    "OUENCH": "QUENCH",
    "QENCH": "QUENCH",
    "REGYCLE": "RECYCLE",
    "RECYLE": "RECYCLE",
    "RECGYCLE": "RECYCLE",
    "PYROLISIS": "PYROLYSIS",
    "PYROLVYSIS": "PYROLYSIS",
    "PYROLYSlS": "PYROLYSIS",
    "HEAATEXCHANGER": "HEAT EXCHANGER",
    "HEATEXCHANGER": "HEAT EXCHANGER",
    "EXCHANGEREXCHANGER": "EXCHANGER",
    "RECOVERV": "RECOVERY",
    "RECOVFRY": "RECOVERY",
    "BOTTOMSBOTTOMS": "BOTTOMS",
    "CIRCULATI0N": "CIRCULATION",
    "CIRCULAT1ON": "CIRCULATION",
    "SURGETANK": "SURGE TANK",
    "FEEDHOPPER": "FEED HOPPER",
    "AIRCOOLED": "AIR COOLED",
    "OVERHFAD": "OVERHEAD",
    "OVERHFADHEAT": "OVERHEAD HEAT",
    "ONERHEAD": "OVERHEAD",
    "FEEDONERHEAD": "FEED OVERHEAD",
    "LIQUIDFEED": "LIQUID FEED",
    "VAPORHEAT": "VAPOR HEAT",
    "PYROLYSISVAPOR": "PYROLYSIS VAPOR",
    "HEATRECOVERY": "HEAT RECOVERY",
    "BOTTOMSHEAT": "BOTTOMS HEAT",
    "BOTTOMSPUMP": "BOTTOMS PUMP",
    "BOTTOMSFILTER": "BOTTOMS FILTER",
    "HEATEX": "HEAT EX",
    "CHILLFR": "CHILLER",
    "CHILIER": "CHILLER",
    "FILTERS": "FILTER",
    "EILTER": "FILTER",
    "EILTERS": "FILTER",
    "PUMPI": "PUMP",
    "COMPRESSQR": "COMPRESSOR",
    "REACTQR": "REACTOR",
    "SEPERATOR": "SEPARATOR",
    "SEPRATOR": "SEPARATOR",
    "ABSORBER": "ABSORBER",
    "CONDENSERABSORBER": "CONDENSER ABSORBER",
    "FRACTIONCONDENSER": "FRACTION CONDENSER",
    "HEAVYFRACTION": "HEAVY FRACTION",
    "LIGHTFRACTION": "LIGHT FRACTION",
    "QUENCHRECYCLE": "QUENCH RECYCLE",
    "RECYCLEPUMP": "RECYCLE PUMP",
    "CIRCULATIONSURGE": "CIRCULATION SURGE",
    "ELUIDIZING": "FLUIDIZING",
    "ELUIDIZINGGAS": "FLUIDIZING GAS",
    "FLUlDIZING": "FLUIDIZING",
    "LQADERS": "LOADERS",
    "LOADFRS": "LOADERS",
    "HQPPER": "HOPPER",
    "H0PPER": "HOPPER",
    "EEED": "FEED",
    "COQLER": "COOLER",
    "COOLFR": "COOLER",
    "CONVEYQR": "CONVEYOR",
    "BQT": "BOT",
    "FLUEGAS": "FLUE GAS",
    "CROSSFLOW": "CROSS FLOW",
}

# Process vocabulary for glued-token splitting (longest-first match).
_LEXICON: tuple[str, ...] = tuple(
    sorted(
        {
            "PYROLYSIS",
            "VAPOR",
            "VAPOUR",
            "HEAT",
            "RECOVERY",
            "HEAVY",
            "LIGHT",
            "FRACTION",
            "CONDENSER",
            "ABSORBER",
            "BOTTOMS",
            "PUMP",
            "FILTER",
            "ACHE",
            "FEED",
            "OVERHEAD",
            "LIQUID",
            "CHILLER",
            "EXCHANGER",
            "QUENCH",
            "RECYCLE",
            "CIRCULATION",
            "SURGE",
            "TANK",
            "ORGANIC",
            "AQUEOUS",
            "PRODUCT",
            "PHASE",
            "DECANTER",
            "CHARGE",
            "FLUIDIZING",
            "GAS",
            "HEATER",
            "AIR",
            "PREHEATER",
            "COMPRESSOR",
            "REACTOR",
            "CATALYTIC",
            "FLUIDIZED",
            "BED",
            "CHAR",
            "COMBUSTOR",
            "CYCLONE",
            "PRIMARY",
            "SECONDARY",
            "CATALYST",
            "STEAM",
            "STRIPPER",
            "COOLER",
            "STORAGE",
            "BIN",
            "HOPPER",
            "DUMP",
            "HYDRAULIC",
            "TRUCK",
            "SCALE",
            "SCREENER",
            "FEEDER",
            "CONVEYOR",
            "RADIAL",
            "STACKER",
            "MAGNETIC",
            "HEAD",
            "PULLEY",
            "VIBRATORY",
            "DRYER",
            "CROSS",
            "FLOW",
            "PELLET",
            "HAMMERMILL",
            "FLUE",
            "BLOWER",
            "SCREW",
            "BIOMASS",
            "DRIED",
            "LOCK",
            "FRONT",
            "END",
            "LOADERS",
            "FINES",
            "PURGE",
            "SUPERHEATER",
            "BOILER",
            "DEPLETED",
            "ASH",
            "MAKEUP",
            "INLET",
            "OUTLET",
            "SEPARATOR",
            "VESSEL",
            "COLUMN",
            "DRUM",
            "KNOCKOUT",
            "SCRUBBER",
            "CONTACTOR",
            "PACKAGE",
            "STAGE",
            "AREA",
            "MODULE",
            "PROCESS",
            "WITH",
            "AND",
            "FOR",
            "TO",
            "FROM",
            "OF",
        },
        key=len,
        reverse=True,
    )
)

_TAG_TOKEN = re.compile(r"^[A-Z]-\d{2,6}(?:[A-Z](?:/[A-Z])*)?$", re.I)
_NON_ALNUM = re.compile(r"[^A-Z0-9]+")


def _peel_leading_tag(raw: str) -> tuple[str | None, str]:
    """Split D-301BOTTOMS → (D-301, BOTTOMS); keep real train suffixes (A, A/B)."""
    m = re.match(r"^([A-Z]-)(\d{2,6})(.*)$", raw.upper())
    if not m:
        return None, raw.upper()
    tag = m.group(1) + m.group(2)
    rest = m.group(3) or ""
    m2 = re.match(r"^([A-Z](?:/[A-Z])+)(.*)$", rest)
    if m2:
        return tag + m2.group(1), m2.group(2) or ""
    # Single letter suffix only when not the start of a longer word (BOTTOMS).
    m3 = re.match(r"^([A-Z])(?![A-Z]{2})(.*)$", rest)
    if m3:
        return tag + m3.group(1), m3.group(2) or ""
    return tag, rest


def _fix_token(token: str) -> str:
    t = token.upper().strip()
    if not t:
        return ""
    if t in _OCR_TOKEN_FIXES:
        return _OCR_TOKEN_FIXES[t]
    # Soft digit/letter OCR swaps inside long words
    soft = (
        t.replace("0", "O")
        .replace("1", "I")
        .replace("5", "S")
        if sum(ch.isalpha() for ch in t) >= 4
        else t
    )
    if soft in _OCR_TOKEN_FIXES:
        return _OCR_TOKEN_FIXES[soft]
    return t


def _split_glued(token: str) -> list[str]:
    """Greedy longest-lexicon match to split HEATRECOVERY → HEAT RECOVERY."""
    tag, rest = _peel_leading_tag(token.upper())
    prefix = [tag] if tag else []
    t = re.sub(r"[^A-Z0-9]", "", rest)
    if not t:
        return prefix
    if t.isdigit():
        return prefix + [t]
    if t in _OCR_TOKEN_FIXES:
        return prefix + _OCR_TOKEN_FIXES[t].split()
    if len(t) <= 3:
        return prefix + [t]

    out: list[str] = list(prefix)
    i = 0
    while i < len(t):
        matched = False
        for word in _LEXICON:
            if t.startswith(word, i):
                out.append(word)
                i += len(word)
                matched = True
                break
        if matched:
            continue
        j = i + 1
        while j < len(t):
            if any(t.startswith(word, j) for word in _LEXICON):
                break
            j += 1
        chunk = t[i:j]
        out.append(_fix_token(chunk) if chunk in _OCR_TOKEN_FIXES else chunk)
        i = j
    return out


def repair_legend_name(name: str | None) -> str | None:
    """Normalize a legend OCR name: token fixes + glued-word split + spacing."""
    if not name or not str(name).strip():
        return None
    raw = str(name).upper().strip()
    # Drop note callouts glued by OCR (NOTE1 / NOTES).
    raw = re.sub(r"\bNOTES?\d*\b", " ", raw)
    raw = re.sub(r"\s+", " ", raw).strip()
    if raw in _OCR_TOKEN_FIXES:
        raw = _OCR_TOKEN_FIXES[raw]

    parts: list[str] = []
    for tok in re.findall(r"[A-Z0-9][A-Z0-9/&+-]*", raw):
        fixed = _fix_token(tok)
        if " " in fixed:
            parts.extend(fixed.split())
            continue
        if _TAG_TOKEN.match(fixed):
            parts.append(fixed)
            continue
        parts.extend(_split_glued(fixed))

    # Drop lone letters and leading bare stream numbers (OCR diamond bleed).
    cleaned = [p for p in parts if p and not (len(p) == 1 and p.isalpha())]
    while cleaned and cleaned[0].isdigit() and 2 <= len(cleaned[0]) <= 4:
        cleaned.pop(0)
    if not cleaned:
        return None
    out = re.sub(r"\s+", " ", " ".join(cleaned)).strip(" -/,&")
    # Legend plural for electrical reactors (OCR often drops the S).
    if out == "ELECTRICAL REACTOR":
        out = "ELECTRICAL REACTORS"
    return out or None

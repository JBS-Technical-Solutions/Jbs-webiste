#!/usr/bin/env python3
"""Build a layman-friendly Process Summary from major equipment + materials.

Style: one plain paragraph that walks the process in order, names the real
equipment from the drawing, and says what happens to the materials — easy
enough for a non-engineer to follow. No tags, no hyperlinks, no copied stock
text.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Optional

from fill_sentence_templates import (
    destination_from_product,
    equipment_order_tags,
    is_major_equipment,
    pick_primary_feed,
    pick_primary_product,
)

# Main-path equipment count for a descriptive Process Summary.
_MAX_MAJOR_IN_SUMMARY = 12

# True utilities / instruments — never narrate these.
_TRUE_MINOR_TOKENS = (
    "valve",
    "orifice",
    "instrument",
    "trap",
    "silencer",
    "muffler",
    "nozzle",
    "fitting",
    "indicator",
    "transmitter",
    "controller",
)

# Solids / feed-handling units that carry the process when no HEX/reactor train exists.
_PROCESS_PATH_TOKENS = (
    "truck dump",
    "dump hopper",
    "hopper",
    "bin",
    "feeder",
    "conveyor",
    "screener",
    "screen",
    "magnetic",
    "pulley",
    "stacker",
    "loader",
    "dryer",
    "hammermill",
    "mill",
    "cyclone",
    "stripper",
    "lock hopper",
    "surge",
    "blower",
    "fan",
    "cooler",
    "heater",
    "preheater",
    "boiler",
    "superheater",
    "combustor",
    "reactor",
    "compressor",
    "exchanger",
    "pump",
    "separator",
    "drum",
    "column",
    "tower",
    "furnace",
)

# Formula → everyday compound / material name.
_COMPOUND_NAMES: dict[str, str] = {
    "NH3": "ammonia",
    "NH₃": "ammonia",
    "H2": "hydrogen",
    "H₂": "hydrogen",
    "N2": "nitrogen",
    "N₂": "nitrogen",
    "O2": "oxygen",
    "O₂": "oxygen",
    "H2O": "water",
    "H₂O": "water",
    "CO2": "carbon dioxide",
    "CO₂": "carbon dioxide",
    "CO": "carbon monoxide",
    "CH4": "methane",
    "CH₄": "methane",
    "C2H6": "ethane",
    "C₂H₆": "ethane",
    "C2H4": "ethylene",
    "C₂H₄": "ethylene",
    "C3H8": "propane",
    "C₃H₈": "propane",
    "C3H6": "propylene",
    "C₃H₆": "propylene",
    "H2S": "hydrogen sulfide",
    "H₂S": "hydrogen sulfide",
    "SO2": "sulfur dioxide",
    "SO₂": "sulfur dioxide",
    "NOx": "nitrogen oxides",
    "NOX": "nitrogen oxides",
    "Ar": "argon",
    "AR": "argon",
    "He": "helium",
    "HE": "helium",
}

_STREAM_NUM = re.compile(
    r"\b(?:stream|streams)\s+\d{1,4}[A-Za-z]?\b|\bon\s+stream\s+\d{1,4}[A-Za-z]?\b",
    re.I,
)
_BARE_STREAM_ID = re.compile(r"\bstream\s+\d{1,4}[A-Za-z]?\b", re.I)
_TAG_TOKEN = re.compile(r"\b[A-Z]{1,3}-?\d{2,5}(?:[A-Z](?:/[A-Z])*)?\b")
_EQUIP_DEFINE = re.compile(
    r"\bis\s+an?\s+(?:plate-and-frame|shell-and-tube|jacketed|electrically\s+heated|"
    r"air|centrifugal|reciprocating)?\s*[\w\-/\s]{0,40}?"
    r"(?:heat\s+exchanger|reactor|compressor|pump|cooler|heater|vessel|drum)\b"
    r"(?:\s*:\s*)?",
    re.I,
)


def _as_str(value: Any) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _formula_variants(formula: str) -> list[str]:
    sub = str.maketrans("0123456789", "₀₁₂₃₄₅₆₇₈₉")
    plain = formula.translate(str.maketrans("₀₁₂₃₄₅₆₇₈₉", "0123456789"))
    return sorted({formula, plain, plain.translate(sub)}, key=len, reverse=True)


def expand_compound_names(text: str) -> str:
    """Ensure formulas appear with compound names, never formula-only."""
    if not text:
        return text

    forms: list[tuple[str, str]] = []
    seen_forms: set[str] = set()
    for formula, name in sorted(_COMPOUND_NAMES.items(), key=lambda kv: len(kv[0]), reverse=True):
        for form in _formula_variants(formula):
            if form in seen_forms:
                continue
            seen_forms.add(form)
            forms.append((form, _COMPOUND_NAMES.get(form) or name))

    out = text
    for form, name in forms:
        pattern = re.compile(rf"(?<![A-Za-z0-9₀-₉]){re.escape(form)}(?![A-Za-z0-9₀-₉])")
        pieces: list[str] = []
        last = 0
        changed = False
        for match in pattern.finditer(out):
            start, end = match.span()
            lookbehind = out[max(0, start - len(name) - 4) : start]
            if re.search(rf"{re.escape(name)}\s*\(\s*$", lookbehind, re.I):
                continue
            pieces.append(out[last:start])
            # Prefer ASCII formula in the parenthetical: ammonia (NH3)
            ascii_form = form.translate(str.maketrans("₀₁₂₃₄₅₆₇₈₉", "0123456789"))
            pieces.append(f"{name} ({ascii_form})")
            last = end
            changed = True
        if changed:
            pieces.append(out[last:])
            out = "".join(pieces)
    return out


def strip_stream_noise(text: str) -> str:
    """Remove stream numbers from narrative text (keep equipment tags)."""
    cleaned = _STREAM_NUM.sub("", text or "")
    cleaned = _BARE_STREAM_ID.sub("", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned)
    cleaned = re.sub(r"\s+,", ",", cleaned)
    cleaned = re.sub(r",\s*,+", ", ", cleaned)
    cleaned = re.sub(r"\s+\.", ".", cleaned)
    return cleaned.strip(" ,;")


def strip_stream_and_tag_noise(text: str) -> str:
    """Remove stream numbers and stray equipment tags from material labels."""
    cleaned = strip_stream_noise(text or "")
    cleaned = _TAG_TOKEN.sub("", cleaned)
    cleaned = re.sub(r"\s*\(\s*\)", "", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned)
    return cleaned.strip(" ,;")


def _equipment_ref(label: str, tag: Optional[str]) -> str:
    """Everyday equipment name with tag reference: ``feed–product heat exchanger (E-20101)``."""
    base = (label or "major equipment").strip()
    tag_text = (tag or "").strip()
    if not tag_text:
        return base
    return f"{base} ({tag_text})"


def read_equipment_purpose_rows(excel_path: Path) -> dict[str, dict[str, str]]:
    """Map tag → purpose / name / kind from the Equipment Purpose sheet."""
    try:
        from openpyxl import load_workbook
    except ImportError:
        return {}
    if not excel_path.exists():
        return {}
    wb = load_workbook(excel_path, data_only=True)
    if "Equipment Purpose" not in wb.sheetnames:
        return {}
    ws = wb["Equipment Purpose"]
    headers = [c.value for c in next(ws.iter_rows(min_row=1, max_row=1))]
    idx = {str(h).strip().lower(): i for i, h in enumerate(headers) if h}

    def col(*names: str) -> Optional[int]:
        for name in names:
            if name.lower() in idx:
                return idx[name.lower()]
        return None

    i_tag = col("Tag")
    i_name = col("Name")
    i_kind = col("Kind")
    i_purpose = col("Purpose")
    i_role = col("Process Role")
    if i_tag is None:
        return {}

    out: dict[str, dict[str, str]] = {}
    for row in ws.iter_rows(min_row=2, values_only=True):
        tag = _as_str(row[i_tag] if i_tag < len(row) else None)
        if not tag:
            continue
        out[tag] = {
            "tag": tag,
            "name": _as_str(row[i_name] if i_name is not None and i_name < len(row) else None) or "",
            "kind": _as_str(row[i_kind] if i_kind is not None and i_kind < len(row) else None) or "",
            "purpose": _as_str(row[i_purpose] if i_purpose is not None and i_purpose < len(row) else None)
            or "",
            "process_role": _as_str(row[i_role] if i_role is not None and i_role < len(row) else None)
            or "",
        }
    return out


def _clean_material_label(raw: str) -> str:
    text = raw or ""
    # Drop equipment references embedded in HMB/service notes.
    text = re.sub(
        r"\b(?:to|from|near|after|before|via|at)\s+[A-Z]{1,3}-?\d[\w/]*\b",
        "",
        text,
        flags=re.I,
    )
    text = strip_stream_and_tag_noise(text)
    text = re.sub(r"\([^)]*(?:NOT|filter|OSBL|printed HMB)[^)]*\)", "", text, flags=re.I)
    text = re.sub(r"\b(?:branch|related|suction|discharge)\b", "", text, flags=re.I)
    text = re.sub(r"\s+", " ", text).strip(" ,.-/")
    text = re.sub(r"\b(?:to|from|near|after|before|via|at)\s*$", "", text, flags=re.I)
    text = re.sub(r"^(?:to|from|near|after|before|via|at)\b\s*", "", text, flags=re.I)
    text = text.strip(" ,.-/")
    # Prefer the material noun phrase; keep feed/product/cooling-water sense.
    text = re.sub(r"^(?:small|hot|cold)\s+", "", text, flags=re.I)
    if not text or text.lower() in {"process fluid", "vapour process fluid", "liquid process fluid"}:
        return ""
    # Utility shorthand → readable material names.
    low = text.lower()
    if re.search(r"\bcws\b|cooling\s*water\s*supply", low):
        text = "cooling water"
    elif re.search(r"\bcwr\b|cooling\s*water\s*return", low):
        text = "cooling water return"
    return expand_compound_names(text)


def _stream_material(stream: Optional[dict[str, Any]]) -> Optional[str]:
    if not stream:
        return None
    service = _as_str(stream.get("service"))
    if service:
        cleaned = _clean_material_label(service)
        if cleaned:
            return cleaned
    return None


def _equipment_label(name: Optional[str]) -> str:
    """Short everyday equipment phrase — no tag, no definition."""
    raw = (name or "").strip()
    if not raw:
        return "major equipment"
    label = raw.replace("_", " ").replace("/", " ")
    label = re.sub(r"\s+", " ", label).strip()
    # Prefer title-ish lower for mid-sentence use: "feed–product heat exchanger"
    lower = label.lower()
    lower = lower.replace("feed product", "feed–product")
    lower = lower.replace("re for mate", "reformate")
    return lower


def _unique_materials(values: list[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for value in values:
        key = re.sub(r"\s+", " ", value.lower()).strip()
        # Collapse "ammonia (NH3) feed" vs "ammonia feed"
        key_norm = re.sub(r"\s*\([^)]*\)", "", key).strip()
        if not key_norm or key_norm in seen:
            continue
        if "process fluid" in key_norm:
            continue
        seen.add(key_norm)
        out.append(value)
    return out


def _materials_for_equipment(
    eq: dict[str, Any],
    streams_by_id: dict[str, dict[str, Any]],
) -> tuple[list[str], list[str]]:
    inlets: list[str] = []
    outlets: list[str] = []
    for sid in eq.get("inlet_streams") or []:
        mat = _stream_material(streams_by_id.get(str(sid)))
        if mat:
            inlets.append(mat)
    for sid in eq.get("outlet_streams") or []:
        mat = _stream_material(streams_by_id.get(str(sid)))
        if mat:
            outlets.append(mat)
    # Duty streams often carry the second fluid on HEX / coolers.
    for sid in eq.get("duty_inlet_streams") or []:
        mat = _stream_material(streams_by_id.get(str(sid)))
        if mat:
            inlets.append(mat)
    for sid in eq.get("duty_outlet_streams") or []:
        mat = _stream_material(streams_by_id.get(str(sid)))
        if mat:
            outlets.append(mat)
    return _unique_materials(inlets), _unique_materials(outlets)


def _join_materials(items: list[str]) -> str:
    if not items:
        return ""
    if len(items) == 1:
        return items[0]
    if len(items) == 2:
        return f"{items[0]} and {items[1]}"
    return ", ".join(items[:-1]) + f", and {items[-1]}"


def _reaction_clause_from_purpose(purpose: str) -> Optional[str]:
    """Pull a short conversion clause from Equipment Purpose if present."""
    text = purpose or ""
    # Prefer explicit ammonia cracking with named products (ignore decimals in HMB).
    if re.search(r"\bcracks\b", text, flags=re.I) and re.search(r"\bammonia\b|\bNH[3₃]\b", text, flags=re.I):
        if re.search(r"\bH[₂2]\b", text) and re.search(r"\bN[₂2]\b", text):
            return "cracks ammonia (NH3) to hydrogen (H2) and nitrogen (N2)"
        return "cracks ammonia (NH3) to a hydrogen-rich product"
    if re.search(r"\bconverts\b", text, flags=re.I) and re.search(r"\bammonia\b|\bNH[3₃]\b", text, flags=re.I):
        if re.search(r"\bH[₂2]\b", text) and re.search(r"\bN[₂2]\b", text):
            return "converts ammonia (NH3) to hydrogen (H2) and nitrogen (N2)"
    return None


def _simplify_material(label: str) -> str:
    """Shorten service labels for narrative use."""
    text = label.strip()
    text = re.sub(r"^(?:heated|cooled|combined|hot|cold)\s+", "", text, flags=re.I)
    text = re.sub(r"\s+/.*$", "", text)  # "reformate / fuel" → reformate
    return text.strip()


def _material_family(label: str) -> str:
    key = re.sub(r"\s*\([^)]*\)", "", label.lower()).strip()
    for family in (
        "ammonia",
        "reformate",
        "hydrogen",
        "nitrogen",
        "cooling water",
        "water",
        "air",
        "glycol",
        "steam",
        "methane",
        "feed",
        "product",
    ):
        if family in key:
            return family
    return key


def _hex_material_pair(in_mats: list[str], out_mats: list[str]) -> list[str]:
    """Two materials for an exchanger clause — prefer feed + reformate style."""
    candidates = [_simplify_material(m) for m in (in_mats + out_mats)]
    # Rank: reformate/product/utility before a second ammonia-like label.
    def rank(mat: str) -> int:
        fam = _material_family(mat)
        order = {
            "feed": 0,
            "ammonia": 1,
            "reformate": 2,
            "product": 3,
            "cooling water": 4,
            "water": 5,
            "air": 6,
            "glycol": 7,
            "steam": 8,
        }
        return order.get(fam, 20)

    ranked = sorted(candidates, key=rank)
    pair: list[str] = []
    families: set[str] = set()
    for mat in ranked:
        fam = _material_family(mat)
        if not fam or fam in families:
            continue
        families.add(fam)
        # Prefer the feed-labelled ammonia over bare ammonia.
        if fam == "ammonia":
            feedish = next((m for m in candidates if "feed" in m.lower() and "ammonia" in m.lower()), mat)
            pair.append(feedish)
        else:
            pair.append(mat)
        if len(pair) >= 2:
            break
    return pair


def _is_generic_material(label: str) -> bool:
    key = re.sub(r"\s*\([^)]*\)", "", (label or "").lower()).strip()
    return key in {
        "",
        "product",
        "feed",
        "process fluid",
        "hot process fluid",
        "cold process fluid",
        "vapour process fluid",
        "liquid process fluid",
        "material",
        "fluid",
    }


def _usable_materials(values: list[str]) -> list[str]:
    return [m for m in values if m and not _is_generic_material(m)]


def _plain_material(label: str) -> str:
    """Everyday material name — drop formula parentheticals and trailing 'feed'."""
    text = re.sub(r"\s*\([^)]*\)", "", label or "").strip()
    text = re.sub(r"\s+feed$", "", text, flags=re.I).strip()
    text = re.sub(r"\s+", " ", text).strip()
    return text or "feed"


def _purpose_looks_junk(purpose: str) -> bool:
    low = (purpose or "").lower()
    return any(
        bad in low
        for bad in (
            "taken out through",
            "taken out",
            "path-specific",
            "not available",
            "enthalpy",
            "cold material",
            "hot material",
            "produce wood chips",
            "produce cold",
            "discharging wood chips through",
            "takes material through",
            "on path ",
        )
    )


def _drawing_material_context(
    *,
    system_name: Optional[str],
    purpose_by_tag: dict[str, dict[str, str]],
    eq_by: dict[str, dict[str, Any]],
) -> dict[str, str]:
    """Infer named materials from equipment/system wording when HMB service is blank."""
    # Prefer equipment names — auto purpose text often invents wrong materials.
    name_parts = [system_name or ""]
    purpose_parts: list[str] = []
    for row in purpose_by_tag.values():
        name_parts.append(row.get("name") or "")
        purpose = row.get("purpose") or ""
        if purpose and not _purpose_looks_junk(purpose):
            purpose_parts.append(purpose)
    for eq in eq_by.values():
        name_parts.append(str(eq.get("name") or ""))
        name_parts.append(str(eq.get("type") or ""))
    name_blob = " ".join(name_parts).lower()
    blob = (name_blob + " " + " ".join(purpose_parts)).lower()
    # Material keywords from names first; fall back to cleaned purpose blob.
    if not any(
        k in name_blob
        for k in (
            "wood chip",
            "woodchip",
            "biomass",
            "ammonia",
            "reformate",
            "catalyst",
            "char",
            "flue gas",
        )
    ):
        name_blob = blob
    blob = name_blob

    feed = "feed"
    product = "product"
    reaction_products = "product"
    uses_fuel_combustion = False

    is_reformer = any(
        k in blob
        for k in ("reformer", "reformate", "ammonia cracking", "nh3", "ammonia")
    ) or ("reform" in (system_name or "").lower())

    has_solids_train = any(
        k in blob
        for k in (
            "wood chip",
            "woodchip",
            "truck dump",
            "hopper feeder",
            "stacker",
            "hammermill",
            "pellet dryer",
            "biomass",
        )
    )
    has_reaction_train = any(
        k in blob
        for k in ("char combustor", "fluidized bed", "catalytic", "combustion reactor")
    ) or (("reactor" in blob or "combustor" in blob) and "cooler" in blob)

    # Prefer reaction-page materials over solids-page wording when both appear.
    if has_reaction_train and not has_solids_train:
        if "char" in blob or "catalyst" in blob:
            feed = "char and catalyst"
            product = "flue gas"
            reaction_products = "flue gas and regenerated catalyst"
            uses_fuel_combustion = True
        elif "flue gas" in blob:
            feed = "flue gas"
            product = "flue gas"
    elif has_solids_train:
        if "wood chip" in blob or "woodchip" in blob:
            feed = "wood chips"
            product = "dried wood chips" if "dryer" in blob else "wood chips"
        elif "biomass" in blob or "pellet" in blob:
            feed = "biomass"
            product = "dried biomass" if "dryer" in blob else "biomass"
    elif "catalyst" in blob and ("combustor" in blob or "reactor" in blob):
        feed = "char and catalyst"
        product = "flue gas"
        reaction_products = "flue gas and regenerated catalyst"
        uses_fuel_combustion = True
    elif "flue gas" in blob:
        feed = "flue gas"
        product = "flue gas"

    if is_reformer or "ammonia" in blob or "nh3" in blob:
        feed = "ammonia"
    if is_reformer or "reformate" in blob:
        product = "reformate"
    if "combustion" in blob and ("reactor" in blob or "combustor" in blob):
        uses_fuel_combustion = True
    if "char combustor" in blob or ("combustor" in blob and "char" in blob):
        uses_fuel_combustion = True
        if not has_solids_train:
            if feed in {"feed", "wood chips", "biomass"}:
                feed = "char and catalyst"
            if product in {"product", "wood chips", "dried wood chips", "biomass", "dried biomass"}:
                product = "flue gas"
            reaction_products = "flue gas and regenerated catalyst"
    # Ammonia-cracking product slate only when the drawing itself is that process.
    if is_reformer or (("ammonia" in blob or "nh3" in blob) and "reactor" in blob):
        reaction_products = "hydrogen and nitrogen (reformate)"
        if feed == "feed":
            feed = "ammonia"
        if product == "product":
            product = "reformate"

    return {
        "feed": feed,
        "product": product,
        "reaction_products": reaction_products,
        "cooling_water": "cooling water",
        "air": "air",
        "uses_fuel_combustion": "yes" if uses_fuel_combustion else "",
        "solids_train": "yes" if has_solids_train and not has_reaction_train else "",
    }


def _classify_equipment(name: Optional[str], kind: Optional[str]) -> str:
    """Bucket equipment for sequencing — classic train + solids-handling path."""
    blob = f"{name or ''} {kind or ''}".lower()
    if any(k in blob for k in ("startup", "start-up", "spare", "alternate", "standby")):
        return "skip"
    if any(k in blob for k in ("feed product", "feed-product", "feed/product")):
        return "feed_product_hex"
    # Compressors / blowers first — names like "combustor air compressor" must not
    # be treated as the combustor itself.
    if ("compressor" in blob or "blower" in blob or "fan" in blob) and "filter" not in blob:
        return "compressor"
    if "cooler" in blob and "reactor" not in blob:
        return "cooler" if "product cooler" not in blob else "product_cooler"
    if "product cooler" in blob:
        return "product_cooler"
    if re.search(r"\bchar\s+combustor\b", blob) or (
        re.search(r"\bcombustor\b", blob) and "cyclone" not in blob and "air" not in blob
    ):
        return "combustion_reactor"
    if "combustion" in blob and "reactor" in blob:
        return "combustion_reactor"
    if "reactor" in blob and "electrical" not in blob and "cooler" not in blob:
        return "reactor"
    if "electrical" in blob and "reactor" in blob:
        return "electrical_reactor"
    if "preheater" in blob or "exchanger" in blob or "heater" in blob or "boiler" in blob or "superheater" in blob:
        return "exchanger"
    if "pump" in blob:
        return "pump"
    # Solids / feed-handling train (more specific tokens before broader ones).
    if "truck dump" in blob or "dump with scale" in blob:
        return "receiver"
    if "screener" in blob or ("screen" in blob and "conveyor" in blob):
        return "screener"
    if "magnetic" in blob or "pulley" in blob:
        return "magnet"
    if "stacker" in blob:
        return "stacker"
    if "loader" in blob:
        return "loader"
    # "hopper feeder" / "feed screw" are conveyors, not storage hoppers.
    if "conveyor" in blob or "feeder" in blob or "screw" in blob:
        return "conveyor"
    if "hopper" in blob or "bin" in blob or "surge" in blob:
        return "hopper"
    if re.search(r"\bdryer\b", blob):
        return "dryer"
    if "hammermill" in blob or re.search(r"\bmill\b", blob):
        return "mill"
    if "cyclone" in blob:
        return "cyclone"
    if "stripper" in blob:
        return "stripper"
    return "other"


def _display_equipment_name(name: Optional[str], kind: Optional[str] = None) -> str:
    """Use the real equipment name from the drawing (lowercase everyday form)."""
    label = _equipment_label(name)
    if label and label != "major equipment":
        return label
    blob = (kind or "").lower()
    if "compressor" in blob:
        return "compressor"
    if "reactor" in blob:
        return "reactor"
    if "exchanger" in blob or "heater" in blob:
        return "heat exchanger"
    if "cooler" in blob:
        return "cooler"
    if "pump" in blob:
        return "pump"
    return "equipment"


def _is_plural_equipment(label: str) -> bool:
    words = [w for w in re.split(r"\s+", (label or "").strip().lower()) if w]
    for word in reversed(words):
        if word in {"heat", "and", "or", "the", "a", "an", "of", "for"}:
            continue
        return bool(
            word.endswith("ies")
            or (word.endswith("s") and not word.endswith(("ss", "us", "is", "gas")))
        )
    return False


def _verb(label: str, singular: str, plural: str) -> str:
    return plural if _is_plural_equipment(label) else singular


def _next_equipment_name(
    items: list[tuple[str, dict[str, Any], str]],
    start_index: int,
    *,
    prefer_roles: Optional[tuple[str, ...]] = None,
) -> Optional[str]:
    """Find the next equipment name to mention as a destination."""
    if prefer_roles:
        for role, _item, eq_name in items[start_index + 1 :]:
            if role in prefer_roles:
                return eq_name
        for role, _item, eq_name in items:
            if role in prefer_roles:
                return eq_name
    if start_index + 1 < len(items):
        return items[start_index + 1][2]
    return None


def _conversion_products(purpose: str, feed: str, fallback: str) -> str:
    """What the reactor makes — from purpose text when possible."""
    reaction = _reaction_clause_from_purpose(purpose or "")
    if reaction:
        # "converts ammonia (NH3) to hydrogen (H2) and nitrogen (N2)" → products only
        m = re.search(r"\bto\s+(.+)$", reaction, flags=re.I)
        if m:
            products = m.group(1).strip()
            products = re.sub(
                r"\b(ammonia|hydrogen|nitrogen|oxygen|methane)\s*\((?:NH3|H2|N2|O2|CH4)\)",
                r"\1",
                products,
                flags=re.I,
            )
            return products
    return fallback


_MAIN_PATH_ROLES = (
    "feed_product_hex",
    "exchanger",
    "reactor",
    "combustion_reactor",
    "compressor",
    "product_cooler",
    "cooler",
    "pump",
)

_SOLIDS_PATH_ROLES = (
    "receiver",
    "hopper",
    "conveyor",
    "screener",
    "magnet",
    "stacker",
    "loader",
    "dryer",
    "mill",
    "cyclone",
    "stripper",
    "other",
)


def _pronoun_for_equipment(eq_name: str) -> str:
    return "they" if _is_plural_equipment(eq_name) else "it"


def _cooler_utility(item: dict[str, Any], ctx: dict[str, str]) -> str:
    """Cooling utility for a cooler sentence — prefer stream materials, else context."""
    for mat in item.get("in_mats") or []:
        plain = _plain_material(str(mat))
        low = plain.lower()
        if "cooling" in low or low in {"water", "cws", "glycol"}:
            if low in {"cws", "water"} or "cooling" in low:
                return "cooling water"
            return plain
    for mat in item.get("out_mats") or []:
        plain = _plain_material(str(mat))
        if "cooling" in plain.lower() or plain.lower() == "water":
            return "cooling water"
    utility = (ctx.get("cooling_water") or "").strip()
    return utility or "cooling water"


def _end_destination(ctx: dict[str, str], product: str) -> str:
    """Clear ending destination when known; otherwise a simple product hand-off."""
    dest = (ctx.get("destination") or "").strip()
    dest = strip_stream_noise(dest)
    dest = _TAG_TOKEN.sub("", dest)
    dest = re.sub(r"\s+", " ", dest).strip(" ,.")
    solids_end = (ctx.get("solids_train") or "").strip() == "yes"
    default_end = (
        f"toward the next process step as {product}"
        if solids_end
        else f"as cooled {product}"
    )
    if not dest or _is_generic_material(dest):
        return default_end
    low = dest.lower()
    if low in {"destination", "downstream", "downstream consumers", "product"}:
        return default_end
    # Reject bare stream-id style labels, not words that merely contain "stream".
    if re.search(r"\bstream\s+\d+", low) or low.startswith("stream "):
        return default_end
    # "toward battery limit" / "to OSBL" / named consumer
    if low.startswith(("to ", "toward ", "towards ")):
        return dest
    if low.startswith("downstream"):
        return dest
    return f"to {dest}"


def _order_main_path(
    items: list[tuple[str, dict[str, Any], str]],
) -> list[tuple[str, dict[str, Any], str]]:
    """Keep only the main process train, in a clean sequence."""
    role_rank = {
        "feed_product_hex": 0,
        "exchanger": 1,
        "pump": 2,
        "combustion_reactor": 3,
        "reactor": 3,
        "compressor": 4,  # supporting line; narrated with the reactor
        "product_cooler": 5,
        "cooler": 5,
    }
    selected: list[tuple[str, dict[str, Any], str]] = []
    seen_roles: set[str] = set()
    for role, item, eq_name in items:
        if role not in _MAIN_PATH_ROLES:
            continue
        # One unit per role family on the short summary.
        family = {
            "combustion_reactor": "reactor",
            "reactor": "reactor",
            "product_cooler": "cooler",
            "cooler": "cooler",
            "feed_product_hex": "hex",
            "exchanger": "hex",
        }.get(role, role)
        if family in seen_roles:
            continue
        # Prefer feed-product HEX over a generic exchanger.
        if role == "exchanger" and any(r == "feed_product_hex" for r, _, _ in items):
            continue
        seen_roles.add(family)
        selected.append((role, item, eq_name))

    selected.sort(key=lambda row: (role_rank.get(row[0], 9),))
    return selected


def _action_from_purpose(purpose: str, eq_name: str) -> Optional[str]:
    """Pull the 'which …' action clause from Equipment Purpose prose."""
    text = (purpose or "").strip()
    if not text:
        return None
    # Reject auto-generated junk with stream/path metrics or empty "taken out through".
    if _purpose_looks_junk(text):
        return None
    low = text.lower()
    if any(
        bad in low
        for bad in (
            "°f",
            " deg f",
            "barg",
            "btu/hr",
            "cold process",
            "hot process",
        )
    ):
        return None
    # "T-101 is a dump hopper which holds and surges…"
    match = re.search(r"\bwhich\s+(.+?)(?:\.\s*$|$)", text, flags=re.I | re.S)
    if not match:
        return None
    clause = re.sub(r"\s+", " ", match.group(1)).strip(" ,.;")
    clause = strip_stream_noise(clause)
    clause = _TAG_TOKEN.sub("", clause)
    clause = re.sub(r"\s{2,}", " ", clause).strip(" ,.;")
    clause = re.sub(r"\bprocess fluid\b", "material", clause, flags=re.I)
    clause_low = clause.lower()
    if len(clause) < 12:
        return None
    if any(
        bad in clause_low
        for bad in ("taken out", "produce cold", "produce dried", "through stream")
    ):
        return None
    _ = eq_name
    return clause


def _is_plural_material(label: str) -> bool:
    text = (label or "").strip().lower()
    if " and " in text:
        return True
    words = [w for w in re.split(r"\s+", text) if w]
    if not words:
        return False
    last = words[-1]
    if last in {"gas", "glass", "process", "biomass", "ash"}:
        return False
    return last.endswith("s")


def _mv(feed: str, singular: str, plural: str) -> str:
    """Material-verb agreement helper."""
    return plural if _is_plural_material(feed) else singular


def _solids_sentence(
    *,
    role: str,
    eq_name: str,
    feed: str,
    current: str,
    next_name: Optional[str],
    purpose: str,
    ending: str,
) -> tuple[str, str]:
    """One consecutive solids/feed-handling sentence + updated current material label."""
    action = _action_from_purpose(purpose, eq_name)
    dest = f" to the {next_name}" if next_name else f" and leaves {ending}"
    mat = current if current.lower().startswith(("the ", "that ")) else current

    if role == "receiver":
        if action:
            return (
                f"{feed.capitalize()} {_mv(feed, 'enters', 'enter')} the {eq_name}, "
                f"which {action}",
                feed,
            )
        return (
            f"{feed.capitalize()} {_mv(feed, 'arrives', 'arrive')} at the {eq_name} "
            f"and {_mv(feed, 'is', 'are')} metered into the feed-handling system"
            f"{dest if next_name else ''}",
            feed,
        )

    if role == "hopper":
        if action:
            return (
                f"The {feed} {_mv(feed, 'collects', 'collect')} in the {eq_name}, "
                f"which {action}",
                feed,
            )
        if next_name:
            return (
                f"The {feed} {_mv(feed, 'collects', 'collect')} in the {eq_name}, "
                f"which holds inventory for controlled feed to the {next_name}",
                feed,
            )
        return (
            f"The {feed} {_mv(feed, 'collects', 'collect')} in the {eq_name} before "
            f"leaving {ending}",
            feed,
        )

    if role == "screener":
        if action:
            return (
                f"The {eq_name} then {action}",
                f"the screened {feed}",
            )
        return (
            f"The {eq_name} screens and meters the {feed}, separating oversize and "
            f"undersize material{dest}",
            f"the screened {feed}",
        )

    if role == "magnet":
        if action:
            return (f"The {eq_name} {action}", feed)
        return (
            f"The {eq_name} removes tramp metal from the {feed} to protect "
            f"downstream equipment",
            feed,
        )

    if role == "stacker":
        if action:
            return (f"The {eq_name} {action}", feed)
        return (
            f"The {eq_name} stacks the {feed} onto outdoor storage piles",
            feed,
        )

    if role == "loader":
        move = _verb(eq_name, "moves", "move")
        if action:
            # Purpose clause may already include a singular verb — prefer template
            # when equipment name is clearly plural.
            if _is_plural_equipment(eq_name):
                if next_name:
                    return (
                        f"The {eq_name} {move} bulk {feed} within the feed-handling "
                        f"area toward the {next_name}",
                        feed,
                    )
                return (
                    f"The {eq_name} {move} bulk {feed} within the feed-handling area",
                    feed,
                )
            return (f"The {eq_name} {action}", feed)
        if next_name:
            return (
                f"The {eq_name} {move} bulk {feed} within the feed-handling area "
                f"toward the {next_name}",
                feed,
            )
        return (
            f"The {eq_name} {move} bulk {feed} within the feed-handling area",
            feed,
        )

    if role == "conveyor":
        if action:
            return (f"The {eq_name} {action}", feed)
        onward = "them" if _is_plural_material(feed) else "it"
        if next_name:
            return (
                f"{mat.capitalize()} {_mv(feed, 'enters', 'enter')} the {eq_name}, "
                f"which meters {onward} onward to the {next_name}",
                feed,
            )
        return (
            f"{mat.capitalize()} {_mv(feed, 'enters', 'enter')} the {eq_name}, "
            f"which meters {onward} onward through the train",
            feed,
        )

    if role == "dryer":
        if action:
            return (
                f"The {feed} {_mv(feed, 'enters', 'enter')} the {eq_name}, which "
                f"{action}",
                f"the dried {feed}",
            )
        if next_name:
            return (
                f"The {feed} {_mv(feed, 'enters', 'enter')} the {eq_name}, where "
                f"moisture is driven off, and the dried material continues to the "
                f"{next_name}",
                f"the dried {feed}",
            )
        return (
            f"The {feed} {_mv(feed, 'enters', 'enter')} the {eq_name}, where "
            f"moisture is driven off before leaving {ending}",
            f"the dried {feed}",
        )

    if role == "mill":
        if next_name:
            return (
                f"The {feed} {_mv(feed, 'is', 'are')} size-reduced in the {eq_name} "
                f"and then {_mv(feed, 'goes', 'go')} to the {next_name}",
                feed,
            )
        return (
            f"The {feed} {_mv(feed, 'is', 'are')} size-reduced in the {eq_name} "
            f"before leaving {ending}",
            feed,
        )

    if role == "cyclone":
        if next_name:
            return (
                f"Gas and solids separate in the {eq_name}; the solids continue to "
                f"the {next_name}",
                feed,
            )
        return (
            f"Gas and solids separate in the {eq_name} before the stream leaves "
            f"{ending}",
            feed,
        )

    if role == "stripper":
        if action:
            return (f"In the {eq_name}, which {action}", feed)
        if next_name:
            return (
                f"In the {eq_name}, residual material is stripped from the solids "
                f"before they continue to the {next_name}",
                feed,
            )
        return (
            f"In the {eq_name}, residual material is stripped from the solids "
            f"before leaving {ending}",
            feed,
        )

    # Generic / other — still name equipment and destination.
    if action:
        return (f"At the {eq_name}, which {action}", feed)
    if next_name:
        return (
            f"{mat.capitalize()} pass through the {eq_name} and then continue to "
            f"the {next_name}",
            feed,
        )
    return (
        f"{mat.capitalize()} pass through the {eq_name} before leaving {ending}",
        feed,
    )


def _build_layman_paragraph(
    *,
    majors: list[dict[str, Any]],
    ctx: dict[str, str],
) -> str:
    """Descriptive consecutive story: material enters equipment, what happens, where it goes."""
    feed = _plain_material(ctx.get("feed") or "feed")
    product = _plain_material(ctx.get("product") or "product")
    reaction_products = (ctx.get("reaction_products") or product).strip()
    uses_fuel = bool(ctx.get("uses_fuel_combustion"))
    ending = _end_destination(ctx, product)

    raw_items: list[tuple[str, dict[str, Any], str]] = []
    for item in majors:
        role = _classify_equipment(item.get("name"), item.get("kind"))
        if role == "skip":
            continue
        eq_name = _display_equipment_name(item.get("name"), item.get("kind"))
        raw_items.append((role, item, eq_name))

    classic = _order_main_path(raw_items)
    solids_like = sum(1 for role, _, _ in raw_items if role in _SOLIDS_PATH_ROLES)
    # Classic HEX→reactor train when enough majors; otherwise narrate full page sequence.
    if len(classic) >= 2 and solids_like < 3:
        items = classic
        solids_mode = False
    else:
        items = raw_items
        solids_mode = solids_like >= 2 or not classic

    if not items:
        # Last resort: still name whatever equipment labels we were given.
        named = [
            _display_equipment_name(m.get("name"), m.get("kind"))
            for m in majors
            if (m.get("name") or "").strip()
        ]
        if named:
            chain = ", then ".join(f"the {n}" for n in named[:8])
            return (
                f"{feed.capitalize()} move through {chain} on this drawing and "
                f"leave as {product}."
            )
        return (
            f"Insufficient named equipment were available to describe the process "
            f"sequence on this drawing."
        )

    reactor_name = next(
        (name for role, _item, name in items if role in {"combustion_reactor", "reactor"}),
        None,
    )
    compressor_name = next(
        (name for role, _item, name in items if role == "compressor"),
        None,
    )

    sentences: list[str] = []
    current = feed
    used_compressor = False

    for index, (role, item, eq_name) in enumerate(items):
        purpose = str(item.get("purpose") or "")
        next_name = items[index + 1][2] if index + 1 < len(items) else None
        if role == "compressor" and used_compressor:
            continue

        # Solids / feed-handling narrative (Page 1 style).
        if solids_mode and role in _SOLIDS_PATH_ROLES:
            sentence, current = _solids_sentence(
                role=role,
                eq_name=eq_name,
                feed=feed,
                current=current,
                next_name=next_name,
                purpose=purpose,
                ending=ending,
            )
            sentences.append(sentence)
            continue

        if role in {"feed_product_hex", "exchanger"}:
            dest = reactor_name or next_name
            # Air / gas heaters: narrate the utility side, not solids feed.
            if "air" in eq_name.lower() or "gas" in eq_name.lower():
                gas = "air" if "air" in eq_name.lower() else "gas"
                heat_source = product if product not in {"feed", "product"} else "hot process gas"
                if dest:
                    sentences.append(
                        f"{gas.capitalize()} enters the {eq_name}, where it is heated "
                        f"by {heat_source}, and the heated {gas} then goes to the {dest}."
                    )
                else:
                    sentences.append(
                        f"{gas.capitalize()} enters the {eq_name}, where it is heated "
                        f"by {heat_source} before continuing downstream."
                    )
                current = f"the heated {gas}"
            elif dest:
                sentences.append(
                    f"{current.capitalize()} {_mv(feed, 'enters', 'enter')} the {eq_name}. "
                    f"Inside the {eq_name}, the cold {feed} "
                    f"{_mv(feed, 'is', 'are')} heated by hot {product}, "
                    f"and the heated {feed} then "
                    f"{_mv(feed, 'goes', 'go')} to the {dest}."
                )
                current = f"the heated {feed}"
            else:
                sentences.append(
                    f"{current.capitalize()} {_mv(feed, 'enters', 'enter')} the {eq_name}, "
                    f"where {_mv(feed, 'it is', 'they are')} heated "
                    f"by {product} before continuing downstream."
                )
                current = f"the heated {feed}"

        elif role in {"combustion_reactor", "reactor"}:
            products = _conversion_products(purpose, feed, reaction_products)
            convert = _verb(eq_name, "converts", "convert")
            pronoun = _pronoun_for_equipment(eq_name)
            obj = "them" if _is_plural_material(feed) else "it"
            # If the previous sentence was about air/gas, re-introduce the process feed.
            lead = current.lower()
            if "air" in lead or "gas" in lead:
                sentences.append(
                    f"{feed.capitalize()} {_mv(feed, 'enters', 'enter')} the {eq_name}, "
                    f"where {pronoun} {convert} {obj} into {products}."
                )
            else:
                sentences.append(
                    f"Once that {feed} {_mv(feed, 'reaches', 'reach')} the {eq_name}, "
                    f"{pronoun} {convert} {obj} into {products}."
                )
            if uses_fuel and compressor_name:
                sentences.append(
                    f"To provide the heat, fuel is burned in the {eq_name} with air "
                    f"that enters through the {compressor_name} and is sent to the "
                    f"{eq_name}."
                )
                used_compressor = True
            elif uses_fuel:
                sentences.append(
                    f"Fuel is burned in the {eq_name} to supply the heat needed "
                    f"for this conversion."
                )
            current = f"the hot {product}"

        elif role in {"product_cooler", "cooler"}:
            utility = _cooler_utility(item, ctx)
            sentences.append(
                f"That hot {product} then enters the {eq_name}. "
                f"In the {eq_name} it is cooled against {utility}, and the cooled "
                f"{product} leaves {ending}."
            )
            current = f"the cooled {product}"

        elif role == "compressor":
            dest = reactor_name or next_name
            # Prefer named gas from equipment wording (flue gas blower, air compressor).
            gas = "air"
            low_name = eq_name.lower()
            if "flue" in low_name:
                gas = "flue gas"
            elif "recycle" in low_name or "fluidiz" in low_name:
                gas = "recycle gas"
            if dest:
                sentences.append(
                    f"{gas.capitalize()} enters the {eq_name}, is compressed, and is "
                    f"sent to the {dest} for the process."
                )
            else:
                sentences.append(
                    f"{gas.capitalize()} enters the {eq_name}, is compressed, and is "
                    f"sent into the process."
                )
            used_compressor = True

        elif role == "pump":
            dest = next_name or reactor_name
            if dest:
                sentences.append(
                    f"{current.capitalize()} enters the {eq_name}, which moves it "
                    f"onward to the {dest}."
                )
            else:
                sentences.append(
                    f"{current.capitalize()} enters the {eq_name}, which moves it "
                    f"through the system."
                )

        elif role == "electrical_reactor":
            sentences.append(
                f"When combustion heat is not available, the {eq_name} can heat "
                f"the {feed} electrically so the train can still be started safely."
            )

        elif role in _SOLIDS_PATH_ROLES:
            sentence, current = _solids_sentence(
                role=role,
                eq_name=eq_name,
                feed=feed,
                current=current,
                next_name=next_name,
                purpose=purpose,
                ending=ending,
            )
            sentences.append(sentence)

        else:
            dest = next_name
            if dest:
                sentences.append(
                    f"{current.capitalize()} passes through the {eq_name} and then "
                    f"continues to the {dest}."
                )
            else:
                sentences.append(
                    f"{current.capitalize()} passes through the {eq_name} before "
                    f"leaving {ending}."
                )

    # Ensure a clear ending if the cooler / last solids step did not already close.
    joined_text = " ".join(sentences)
    has_cooler = any(role in {"product_cooler", "cooler"} for role, _i, _n in items)
    if (
        not has_cooler
        and product
        and "leaves" not in joined_text.lower()
        and "leaving" not in joined_text.lower()
    ):
        sentences.append(
            f"The {product} finally {_mv(product, 'leaves', 'leave')} {ending}."
        )

    cleaned: list[str] = []
    for raw in sentences:
        text = re.sub(r"\s+", " ", (raw or "").strip()).rstrip(".")
        if not text:
            continue
        text = text[0].upper() + text[1:]
        cleaned.append(text + ".")
    return " ".join(cleaned)


def _row_name(
    tag: str,
    role_row: dict[str, Any],
    purpose_row: dict[str, Any],
    eq_row: dict[str, Any],
) -> str:
    return str(
        purpose_row.get("name") or role_row.get("name") or eq_row.get("name") or tag
    )


def _equipment_blob(
    *,
    tag: str,
    role_row: dict[str, Any],
    purpose_row: dict[str, Any],
    eq_row: dict[str, Any],
) -> str:
    name = _row_name(tag, role_row, purpose_row, eq_row)
    kind = (
        purpose_row.get("kind")
        or role_row.get("type_raw")
        or eq_row.get("type")
        or eq_row.get("kind")
        or ""
    )
    canonical = role_row.get("canonical_type") or ""
    return " ".join(str(x) for x in (tag, name, kind, canonical) if x).lower()


def _is_true_minor(blob: str) -> bool:
    return any(tok in blob for tok in _TRUE_MINOR_TOKENS)


def _is_process_path_equipment(blob: str) -> bool:
    return any(tok in blob for tok in _PROCESS_PATH_TOKENS)


def _is_major_row(
    *,
    tag: str,
    role_row: dict[str, Any],
    purpose_row: dict[str, Any],
    eq_row: dict[str, Any],
) -> bool:
    name = _row_name(tag, role_row, purpose_row, eq_row)
    kind = (
        purpose_row.get("kind")
        or role_row.get("type_raw")
        or eq_row.get("type")
        or eq_row.get("kind")
    )
    canonical = role_row.get("canonical_type")
    return is_major_equipment(
        tag=tag,
        name=name if isinstance(name, str) else None,
        kind=kind if isinstance(kind, str) else None,
        canonical_type=canonical if isinstance(canonical, str) else None,
    )


def _is_summary_row(
    *,
    tag: str,
    role_row: dict[str, Any],
    purpose_row: dict[str, Any],
    eq_row: dict[str, Any],
    allow_process_path: bool,
) -> bool:
    """Classic majors always; solids-path units when the page has no classic train."""
    blob = _equipment_blob(
        tag=tag, role_row=role_row, purpose_row=purpose_row, eq_row=eq_row
    )
    if _is_true_minor(blob):
        return False
    if _is_major_row(
        tag=tag, role_row=role_row, purpose_row=purpose_row, eq_row=eq_row
    ):
        return True
    if allow_process_path and _is_process_path_equipment(blob):
        return True
    return False


def _major_priority(name: str, kind: str = "") -> int:
    blob = f"{name} {kind}".lower()
    # Keep start-up / spare units out of the short narrative.
    if any(k in blob for k in ("startup", "start-up", "spare", "alternate", "standby")):
        return 20
    if any(k in blob for k in ("feed product", "feed-product", "feed/product")):
        return 0
    if "combustion" in blob or "combustor" in blob or (
        "reactor" in blob and "electrical" not in blob
    ):
        return 1
    if "product cooler" in blob or ("cooler" in blob and "exchanger" in blob):
        return 2
    if ("compressor" in blob or "blower" in blob) and "filter" not in blob:
        return 3
    if "electrical" in blob and "reactor" in blob:
        return 6
    if "exchanger" in blob or "heater" in blob or "cooler" in blob or "preheater" in blob:
        return 4
    if any(k in blob for k in ("pump", "drum", "separator", "column", "tower")):
        return 5
    # Solids path — keep drawing / flow order (priority equal so index wins).
    if any(
        k in blob
        for k in (
            "truck dump",
            "hopper",
            "bin",
            "conveyor",
            "feeder",
            "dryer",
            "cyclone",
            "mill",
            "stacker",
            "loader",
            "magnetic",
            "stripper",
        )
    ):
        return 8
    return 9


def _subject_verb(label: str, singular: str, plural: str) -> str:
    """Pick singular/plural verb from the equipment type noun (usually last word)."""
    words = [w for w in re.split(r"\s+", (label or "").strip().lower()) if w]
    if not words:
        return singular
    # Prefer the equipment-type noun near the end: reactors, exchangers, compressors…
    for word in reversed(words):
        if word in {"heat", "and", "or", "the", "a", "an", "of", "for"}:
            continue
        if word.endswith("ies") or (word.endswith("s") and not word.endswith(("ss", "us", "is", "gas"))):
            return plural
        return singular
    return singular


def _major_tags(
    flow: dict[str, Any],
    roles: dict[str, Any],
    purpose_by_tag: dict[str, dict[str, str]],
    eq_by: dict[str, dict[str, Any]],
    preferred_tag_order: Optional[list[str]] = None,
) -> list[str]:
    role_by = {r["tag"]: r for r in (roles.get("equipment_roles") or []) if r.get("tag")}
    # Prefer Equipment Purpose row order (process sequence), then sheet tags, then flow.
    purpose_order = [
        t for t in purpose_by_tag.keys() if t in eq_by or t in (purpose_by_tag or {})
    ]
    if preferred_tag_order:
        wanted = {
            re.sub(r"\s+", "", t.upper()) for t in preferred_tag_order if t
        }
        purpose_order = [
            t
            for t in purpose_by_tag.keys()
            if re.sub(r"\s+", "", t.upper()) in wanted
        ]
        sheet_order = [
            t
            for t in preferred_tag_order
            if t and (t in eq_by or t in purpose_by_tag)
        ]
    else:
        sheet_order = []
    ordered = purpose_order or sheet_order or equipment_order_tags(flow, roles)
    extras = [tag for tag in purpose_by_tag if tag not in ordered]
    extras.extend(tag for tag in eq_by if tag not in ordered and tag not in extras)
    candidates = list(dict.fromkeys([*ordered, *extras]))

    def _select(allow_process_path: bool) -> list[str]:
        selected: list[str] = []
        for tag in candidates:
            role_row = role_by.get(tag) or {}
            purpose_row = purpose_by_tag.get(tag) or {}
            eq_row = eq_by.get(tag) or {}
            if not _is_summary_row(
                tag=tag,
                role_row=role_row,
                purpose_row=purpose_row,
                eq_row=eq_row,
                allow_process_path=allow_process_path,
            ):
                continue
            selected.append(tag)
            if len(selected) >= _MAX_MAJOR_IN_SUMMARY:
                break
        return selected

    # Prefer classic majors when present; otherwise narrate the solids/process path.
    # Always keep sheet / flow order so the summary follows the real sequence.
    selected = _select(allow_process_path=False)
    if len(selected) < 2:
        selected = _select(allow_process_path=True)
    return selected


def compose_engineer_process_summary(
    *,
    excel_path: Optional[Path],
    flow: dict[str, Any],
    joined: dict[str, Any],
    roles: dict[str, Any],
    system_name: Optional[str] = None,
    preferred_tag_order: Optional[list[str]] = None,
) -> dict[str, Any]:
    """Return a layman process_summary paragraph + supporting sentence blocks."""
    purpose_by_tag = read_equipment_purpose_rows(excel_path) if excel_path else {}
    role_by = {r["tag"]: r for r in (roles.get("equipment_roles") or []) if r.get("tag")}
    eq_by = {e["tag"]: e for e in (joined.get("equipment") or []) if e.get("tag")}
    # When summarizing one PFD page, ignore Equipment Purpose rows for other pages.
    if eq_by:
        allowed = {re.sub(r"\s+", "", t.upper()) for t in eq_by}
        purpose_by_tag = {
            tag: row
            for tag, row in purpose_by_tag.items()
            if re.sub(r"\s+", "", tag.upper()) in allowed
        }

    side_ids = {str(s.get("stream_id")) for s in (flow.get("side_streams") or [])}
    feed = pick_primary_feed(flow, side_ids)
    product = pick_primary_product(flow, side_ids)
    majors = _major_tags(
        flow,
        roles,
        purpose_by_tag,
        eq_by,
        preferred_tag_order=preferred_tag_order,
    )
    ctx = _drawing_material_context(
        system_name=system_name,
        purpose_by_tag=purpose_by_tag,
        eq_by=eq_by,
    )

    # Prefer named materials from streams when available; otherwise drawing context.
    feed_mat = _stream_material(feed)
    if feed_mat and not _is_generic_material(feed_mat):
        ctx["feed"] = _plain_material(feed_mat)
    product_mat = _stream_material(product)
    if product_mat and not _is_generic_material(product_mat):
        ctx["product"] = _plain_material(product_mat)

    dest = destination_from_product(product, "")
    dest_ok = (
        bool(dest)
        and not _is_generic_material(dest)
        and not re.search(r"\bstream\s+\d+", dest, flags=re.I)
    )
    if dest_ok:
        ctx["destination"] = _plain_material(dest)
    elif system_name:
        # Fallback when HMB has no consumer — _end_destination uses cooled product.
        ctx["destination"] = ""

    streams_by_id = {
        str(s.get("stream_id")): s
        for s in (joined.get("streams") or [])
        if s.get("stream_id") is not None
    }

    major_rows: list[dict[str, Any]] = []
    blocks: list[dict[str, Any]] = []
    for tag in majors:
        purpose_row = purpose_by_tag.get(tag) or {}
        role_row = role_by.get(tag) or {}
        eq_row = eq_by.get(tag) or {}
        name = purpose_row.get("name") or role_row.get("name") or eq_row.get("name")
        kind = (
            purpose_row.get("kind")
            or role_row.get("type_raw")
            or eq_row.get("type")
            or eq_row.get("kind")
        )
        in_mats, out_mats = _materials_for_equipment(eq_row, streams_by_id)
        major_rows.append(
            {
                "tag": tag,
                "name": name if isinstance(name, str) else None,
                "kind": kind if isinstance(kind, str) else None,
                "purpose": (purpose_row.get("purpose") or "").strip(),
                "in_mats": in_mats,
                "out_mats": out_mats,
            }
        )
        blocks.append(
            {
                "tag": tag,
                "name": name,
                "major": True,
                "arrival": "",
                "role_sentence": "",
                "outcome_sentence": "",
                "role": "",
                "outcome": "",
                "source": "layman_process_narrative",
            }
        )

    summary = _build_layman_paragraph(majors=major_rows, ctx=ctx)
    summary = strip_stream_noise(summary)
    # Strip only known equipment tags — not drawing numbers like PFD-61712-A101.
    known_tags = sorted(
        {str(e.get("tag") or "") for e in (joined.get("equipment") or []) if e.get("tag")},
        key=len,
        reverse=True,
    )
    for tag in known_tags:
        if not tag:
            continue
        summary = re.sub(rf"(?<![A-Za-z0-9]){re.escape(tag)}(?![A-Za-z0-9])", "", summary)
    summary = _EQUIP_DEFINE.sub(" ", summary)
    summary = re.sub(r"\s*\(\s*\)", "", summary)
    summary = re.sub(r"\s{2,}", " ", summary).strip()
    # Keep everyday names; only expand a bare leftover formula if one slipped in.
    summary = expand_compound_names(summary)
    # Layman style prefers plain compound words — strip formula parentheticals
    # except the intentional "(reformate)" gloss on hydrogen/nitrogen.
    summary = re.sub(
        r"\b(ammonia|hydrogen|nitrogen|oxygen|methane)\s*\((?:NH3|H2|N2|O2|CH4)\)",
        r"\1",
        summary,
        flags=re.I,
    )
    if not summary:
        summary = (
            "Insufficient linked stream and equipment data were available to write "
            "a process summary for this drawing."
        )

    return {
        "process_summary": summary,
        "process_summary_sentences": blocks,
        "process_summary_segments": [{"text": summary, "tag": None}],
        "major_tags": majors,
        "method": "layman_process_narrative",
    }

#!/usr/bin/env python3
"""Build a layman-friendly Process Summary from major equipment + materials.

Style: one plain paragraph that walks the process in order, names the real
equipment from the drawing, and says what happens to the materials — easy
enough for a non-engineer to follow. No tags, no hyperlinks, no copied stock
text.
"""

from __future__ import annotations

import json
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
_MAX_MAJOR_IN_SUMMARY = 14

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
    """Bucket equipment for sequencing — classic train + solids-handling path.

    Prefer the printed equipment *name* over catalog kind — kind is often wrong
    (e.g. cooler tagged as reactor, cyclone tagged under combustor family).
    """
    name_l = (name or "").lower()
    kind_l = (kind or "").lower()
    blob = f"{name_l} {kind_l}".strip()
    if any(k in blob for k in ("startup", "start-up", "spare", "alternate", "standby")):
        return "skip"
    if any(k in name_l for k in ("feed product", "feed-product", "feed/product")):
        return "feed_product_hex"

    # Name-first specialty checks (before kind can mislead).
    if "cyclone" in name_l:
        return "cyclone"
    # Cooler before exchanger — names like "product cooler heat exchanger".
    if "cooler" in name_l:
        return "product_cooler" if "product cooler" in name_l else "cooler"
    if any(
        k in name_l
        for k in ("preheater", "exchanger", "superheater", "boiler", "heat recovery")
    ) or ("heater" in name_l and "stripper" not in name_l):
        return "exchanger"
    if "stripper" in name_l:
        return "stripper"
    if ("compressor" in name_l or "blower" in name_l or "fan" in name_l) and "filter" not in name_l:
        return "compressor"
    if "filter" in name_l:
        return "skip"
    if re.search(r"\bchar\s+combustor\b", name_l):
        return "combustion_reactor"
    if re.search(r"\bcombustor\b", name_l) and "air" not in name_l:
        return "combustion_reactor"
    if "combustion" in name_l and "reactor" in name_l:
        return "combustion_reactor"
    if "electrical" in name_l and "reactor" in name_l:
        return "electrical_reactor"
    if "reactor" in name_l:
        return "reactor"
    if "heater" in name_l:
        return "exchanger"
    if "pump" in name_l:
        return "pump"
    if "truck dump" in name_l or "dump with scale" in name_l:
        return "receiver"
    if "screener" in name_l or ("screen" in name_l and "conveyor" in name_l):
        return "screener"
    if "magnetic" in name_l or "pulley" in name_l:
        return "magnet"
    if "stacker" in name_l:
        return "stacker"
    if "loader" in name_l:
        return "loader"
    if "conveyor" in name_l or "feeder" in name_l or "screw" in name_l:
        return "conveyor"
    if "hopper" in name_l or "bin" in name_l or "surge" in name_l:
        return "hopper"
    if re.search(r"\bdryer\b", name_l):
        return "dryer"
    if "hammermill" in name_l or re.search(r"\bmill\b", name_l):
        return "mill"

    # Kind fallback when the name is sparse.
    if ("compressor" in kind_l or "blower" in kind_l) and "filter" not in blob:
        return "compressor"
    if "cooler" in kind_l:
        return "cooler"
    if "reactor" in kind_l:
        return "reactor"
    if any(k in kind_l for k in ("exchanger", "heater", "boiler")):
        return "exchanger"
    if "pump" in kind_l:
        return "pump"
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


def _dest_phrase(next_name: Optional[str], *, with_the: bool = True) -> str:
    """Format a handoff destination without producing 'the the next area'."""
    text = (next_name or "").strip()
    if not text:
        return ""
    if text.lower().startswith("the "):
        return text
    if re.match(r"^[A-Z]{1,4}-?\d+", text):
        return text
    return f"the {text}" if with_the else text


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


def _load_connectors_near_excel(
    excel_path: Path,
    *,
    drawing_hint: str = "",
) -> list[dict[str, Any]]:
    """Load rule-5 connectors from nearby page extracts when joined lacks them."""
    root = Path(excel_path).resolve().parent
    candidates = [
        root / "extract" / "pages",
        root.parent / "extract" / "pages",
        root / "pages",
    ]
    hint = (drawing_hint or "").upper()
    hint_token = ""
    m = re.search(r"(A\d{3})", hint)
    if m:
        hint_token = m.group(1)
    # Without a sheet code (A102…) do not guess across every page extract.
    if not hint_token:
        return []
    found: list[dict[str, Any]] = []
    for pages_dir in candidates:
        if not pages_dir.is_dir():
            continue
        for pfd_json in sorted(pages_dir.glob("**/pfd_equipment.json")):
            try:
                data = json.loads(pfd_json.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if not isinstance(data, dict):
                continue
            drawing = str(data.get("drawing_number") or data.get("title") or "").upper()
            folder = pfd_json.parent.name.upper()
            if (
                hint_token not in drawing
                and hint_token not in folder
                and hint_token not in str(pfd_json).upper()
            ):
                continue
            for conn in data.get("connectors") or []:
                if isinstance(conn, dict):
                    found.append(conn)
        if found:
            break
    return found


def _stream_consumer_index(
    majors: list[dict[str, Any]],
) -> dict[str, list[str]]:
    """Map stream id → major tags that take it as inlet on this drawing."""
    consumers: dict[str, list[str]] = {}
    for item in majors:
        tag = str(item.get("tag") or "")
        if not tag:
            continue
        for sid in item.get("inlet_streams") or []:
            key = str(sid).strip()
            if not key:
                continue
            consumers.setdefault(key, []).append(tag)
    return consumers


def _path_family(role: str, name: str, material: str = "") -> str:
    """Coarse process-path family for universal handoff checks (any PFD)."""
    blob = f"{role} {name} {material}".lower()
    if any(
        k in blob
        for k in (
            "biomass",
            "wood",
            "chip",
            "screw",
            "conveyor",
            "hopper",
            "bin",
            "dryer",
            "hammermill",
            "mill",
            "screener",
            "stacker",
            "loader",
        )
    ) and not any(k in blob for k in ("flue", "fluidiz", "recycle gas")):
        return "solids"
    if "catalyst" in blob and "cooler" in blob:
        return "catalyst_cooling"
    if any(k in blob for k in ("combustor air", "air preheater")) or (
        "air" in blob and "preheat" in blob
    ):
        return "combustor_air"
    if ("air" in blob or role == "compressor") and "combustor air" in blob:
        return "combustor_air"
    if any(k in blob for k in ("fluidiz", "recycle gas")) and (
        "compressor" in blob or "heater" in blob or "recycle" in blob
    ):
        return "fluidizing_recycle"
    if "flue" in blob and any(k in blob for k in ("blower", "fan", "heat recovery")):
        return "flue_gas"
    if "cyclone" in blob:
        return "cyclone"
    if any(k in blob for k in ("char combustor", "combustor")) and "air" not in blob:
        return "combustor"
    return "other"


def _handoff_compatible(
    *,
    from_role: str,
    from_name: str,
    to_role: str,
    to_name: str,
    current_material: str,
) -> bool:
    """Reject cross-path handoffs on every PFD — not sheet-specific patches.

    Inventory / utility paths stay separate:
      solids ≠ flue-gas blower
      combustor air ≠ fluidizing-gas recycle
      catalyst cooler ≠ cyclone train
    """
    from_blob = f"{from_name} {current_material}".lower()
    to_blob = (to_name or "").lower()
    current = (current_material or "").lower()
    from_fam = _path_family(from_role, from_name, current_material)
    to_fam = _path_family(to_role, to_name, "")

    gas_blower = to_role == "compressor" and any(
        k in to_blob for k in ("flue", "gas blower", "air blower", "blower", "fan")
    )
    solids_unit = from_role in {
        "conveyor",
        "hopper",
        "mill",
        "receiver",
        "screener",
        "magnet",
        "stacker",
        "loader",
        "dryer",
    }
    solids_mat = any(
        k in current or k in from_blob
        for k in ("biomass", "wood", "chip", "solid", "char", "catalyst")
    )
    gas_mat = any(k in current for k in ("flue", "gas", "air", "vapor", "vapour"))

    # Solids path must never narrate into a gas mover.
    if from_fam == "solids" and to_fam in {"flue_gas", "fluidizing_recycle", "combustor_air"}:
        return False
    if solids_unit and gas_blower and solids_mat and not gas_mat:
        return False
    if gas_blower and solids_mat and not gas_mat:
        return False

    # Combustor air loop ≠ fluidizing / recycle gas loop (any drawing).
    if from_fam == "combustor_air" and to_fam == "fluidizing_recycle":
        return False
    air_side = (
        "air" in current
        or "air" in from_blob
        or "preheater" in from_blob
        or "combustor air" in from_blob
    )
    fluidizing_recycle = to_role == "compressor" and (
        "fluidiz" in to_blob or ("recycle" in to_blob and "gas" in to_blob)
    )
    if air_side and fluidizing_recycle:
        return False
    if "heated air" in current and fluidizing_recycle:
        return False

    # Catalyst cooler is local cooling — never invent a cyclone destination.
    if from_fam == "catalyst_cooling" and to_fam == "cyclone":
        return False
    from_catalyst_cooler = "catalyst" in from_blob and "cooler" in from_blob
    to_cyclone = to_role == "cyclone" or "cyclone" in to_blob
    if from_catalyst_cooler and to_cyclone:
        return False
    if to_cyclone and "catalyst" in current and "cooler" in from_blob:
        return False

    # Solids conveyors / hoppers should not jump to combustor cyclones by list order.
    if from_fam == "solids" and to_fam == "cyclone":
        return False

    return True


def _sanitize_summary_antipatterns(text: str) -> str:
    """Last-pass guard so known false handoffs / dual-phase wording never ship."""
    s = text or ""
    # Dual inventory phase — one matter only.
    s = re.sub(
        r"\bsolid\s+(?:or|and)\s+liquid\s+inventory\b",
        "inventory",
        s,
        flags=re.I,
    )
    s = re.sub(
        r"\bsolid\s+(?:or|and)\s+liquid\b",
        "process",
        s,
        flags=re.I,
    )
    # Biomass / solids screw never feeds a flue-gas / air blower.
    s = re.sub(
        r"(biomass[^.]{0,80}(?:screw\s+conveyor|conveyor|feeder)[^.]{0,40})"
        r"onward to the [^.]{0,40}(?:flue\s+gas\s+blower|air\s+blower)",
        r"\1onward to the next area",
        s,
        flags=re.I,
    )
    # Heated air never feeds fluidizing-gas recycle compressor.
    s = re.sub(
        r"heated air then goes to the [^.]{0,60}fluidiz(?:ing|ation)?\s+gas\s+"
        r"recycle\s+compressor",
        "heated air then goes to the combustor air path",
        s,
        flags=re.I,
    )
    # Catalyst cooler never continues into a cyclone.
    s = re.sub(
        r"(catalyst\s+cooler[^.]{0,80})continues to the [^.]{0,60}cyclone",
        r"\1returns to the process",
        s,
        flags=re.I,
    )
    # Primary→secondary cyclone: gas/fines continue, not "captured solids".
    s = re.sub(
        r"captured solids continue to the ([^.]{0,40}secondary\s+cyclone)",
        r"gas and remaining fines continue to the \1 while captured solids drop out",
        s,
        flags=re.I,
    )
    s = re.sub(r"\bthe the\b", "the", s, flags=re.I)
    s = re.sub(r"\s{2,}", " ", s).strip()
    return s


def _bundled_stream_links_dir() -> Optional[Path]:
    """examples/ folder next to the pfd-to-el skill (curated diamond maps)."""
    here = Path(__file__).resolve()
    candidates = [
        here.parents[1] / "skills" / "pfd-to-el" / "examples",
        here.parents[2] / "skills" / "pfd-to-el" / "examples",
    ]
    for path in candidates:
        if path.is_dir():
            return path
    return None


def _drawing_sheet_token(text: str) -> Optional[str]:
    m = re.search(r"(?<![A-Z0-9])A(\d{3})(?![A-Z0-9])", (text or "").upper())
    return f"A{m.group(1)}" if m else None


def _enrich_streams_from_bundled_links(
    joined: dict[str, Any],
    *,
    drawing_hint: str = "",
) -> dict[str, Any]:
    """Fill empty inlet/outlet lists from curated stream_links_pfd_aNNN.json.

    Website extracts sometimes keep legend tags without diamonds; Process Summary
    still needs real outlet→inlet handoffs (e.g. A201 air preheater → combustor).
    """
    examples = _bundled_stream_links_dir()
    if examples is None:
        return joined
    token = _drawing_sheet_token(drawing_hint)
    if not token:
        # Infer from equipment tags present on the page (R-201 / H-209 → A201 pack).
        tags = {
            str(e.get("tag") or "").upper()
            for e in (joined.get("equipment") or [])
            if e.get("tag")
        }
        pack_hits: list[tuple[int, Path]] = []
        for path in examples.glob("stream_links_pfd_a*.json"):
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            links = {
                str(t).upper()
                for t in (raw.get("links") or {})
            }
            overlap = len(tags & links)
            if overlap >= 4:
                pack_hits.append((overlap, path))
        if not pack_hits:
            return joined
        pack_hits.sort(key=lambda row: -row[0])
        link_path = pack_hits[0][1]
    else:
        link_path = examples / f"stream_links_pfd_{token.lower()}.json"
        if not link_path.exists():
            # Also try without leading zeros style already covered by token.
            return joined

    try:
        raw = json.loads(link_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return joined
    links = raw.get("links") or {}
    if not isinstance(links, dict) or not links:
        return joined

    equipment = []
    for eq in joined.get("equipment") or []:
        if not isinstance(eq, dict):
            continue
        tag = str(eq.get("tag") or "").upper()
        info = links.get(tag) or links.get(eq.get("tag") or "")
        if not isinstance(info, dict):
            equipment.append(eq)
            continue
        updated = dict(eq)
        for key in (
            "inlet_streams",
            "outlet_streams",
            "duty_inlet_streams",
            "duty_outlet_streams",
        ):
            cur = list(updated.get(key) or [])
            pack = list(info.get(key) or [])
            if not cur and pack:
                updated[key] = pack
        if not (updated.get("name") or "").strip() and info.get("name"):
            updated["name"] = info.get("name")
        equipment.append(updated)
    return {**joined, "equipment": equipment}


def _downstream_from_streams(
    *,
    item: dict[str, Any],
    role: str,
    eq_name: str,
    current_material: str,
    items_by_tag: dict[str, tuple[str, dict[str, Any], str]],
    consumers: dict[str, list[str]],
) -> Optional[str]:
    """Next equipment on this sheet from shared outlet→inlet stream ids only."""
    tag = str(item.get("tag") or "")
    candidates: list[tuple[int, str]] = []
    current = (current_material or "").lower()
    for sid in item.get("outlet_streams") or []:
        key = str(sid).strip()
        for cons in consumers.get(key) or []:
            if cons == tag:
                continue
            row = items_by_tag.get(cons)
            if not row:
                continue
            to_role, _to_item, to_name = row
            if not _handoff_compatible(
                from_role=role,
                from_name=eq_name,
                to_role=to_role,
                to_name=to_name,
                current_material=current_material,
            ):
                continue
            score = 0
            to_l = (to_name or "").lower()
            # Prefer the fluid path that matches what this sentence is carrying.
            if any(k in current for k in ("flue", "gas", "air")) and (
                to_role == "cyclone" or "cyclone" in to_l or "heat recovery" in to_l
            ):
                score += 5
            if "air" in current and (
                "combustor" in to_l or to_role == "combustion_reactor"
            ):
                score += 5
            if "catalyst" in current and "cooler" in (eq_name or "").lower():
                if to_role == "reactor" or "fluidized" in to_l:
                    score += 4
                if to_role == "cyclone" or "cyclone" in to_l:
                    score -= 10
            if "heated" in current and "fluidiz" in to_l and "compressor" in to_l:
                score -= 10
            candidates.append((score, to_name))
    if not candidates:
        return None
    candidates.sort(key=lambda row: -row[0])
    return candidates[0][1]


def _offpage_destination_name(
    *,
    item: dict[str, Any],
    role: str,
    eq_name: str,
    current_material: str,
    connectors: list[dict[str, Any]],
) -> Optional[str]:
    """Destination wording from an off-page TO connector, else 'the next area'."""
    tag = str(item.get("tag") or "").upper().replace(" ", "")
    outs = {str(s).strip() for s in (item.get("outlet_streams") or []) if s}
    name_l = (eq_name or "").lower()
    mat_l = (current_material or "").lower()

    best: Optional[str] = None
    for raw in connectors or []:
        if not isinstance(raw, dict):
            continue
        if str(raw.get("direction") or "out").lower() not in {"out", "to"}:
            continue
        remote_eq = str(raw.get("remote_equipment") or "").strip()
        remote_pfd = str(raw.get("remote_pfd") or "").strip()
        material = str(raw.get("material") or "").strip()
        local = str(raw.get("local_equipment") or "").upper().replace(" ", "")
        sid = str(raw.get("stream_id") or "").strip()

        score = 0
        if tag and local and local == tag:
            score += 4
        if sid and sid in outs:
            score += 4
        if material and (
            material.lower() in mat_l
            or material.lower() in name_l
            or mat_l in material.lower()
        ):
            score += 3
        if "flue" in name_l and material and "flue" in material.lower():
            score += 2
        if role in {"conveyor", "hopper", "mill"} and material and any(
            k in material.lower() for k in ("biomass", "wood", "chip", "solid")
        ):
            score += 2
        if score < 3 or not (remote_eq or remote_pfd):
            continue

        area = None
        m = re.search(r"(?<![A-Z0-9])A(\d)(\d{2})(?![A-Z0-9])", remote_pfd.upper())
        if m:
            area = f"Area-A{m.group(1)}"
        # Destination only (equipment + drawing + area) — the sentence already
        # names the material ("Flue gas enters… and is sent to M-703…").
        if remote_eq and remote_pfd and area:
            phrase = f"{remote_eq} on {remote_pfd} ({area})"
        elif remote_eq and remote_pfd:
            phrase = f"{remote_eq} on {remote_pfd}"
        elif remote_eq and area:
            phrase = f"{remote_eq} in {area}"
        elif remote_eq:
            phrase = remote_eq
        elif area:
            phrase = f"the next area ({area})"
        else:
            phrase = "the next area"
        if score >= 3:
            best = phrase
            if score >= 6:
                return best
    if best:
        return best
    # Outlet leaves this drawing with no on-page consumer → next area.
    if outs and role in {
        "conveyor",
        "hopper",
        "mill",
        "compressor",
        "dryer",
        "cyclone",
        "reactor",
        "combustion_reactor",
        "exchanger",
        "cooler",
        "product_cooler",
        "other",
        "pump",
    }:
        return "the next area"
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
    # Never keep ambiguous "solid or/and liquid inventory" — one matter only.
    clause = re.sub(
        r"\bsolid\s+(?:or|and)\s+liquid\s+inventory\b",
        "inventory",
        clause,
        flags=re.I,
    )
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


def _sequence_sentence(
    *,
    role: str,
    eq_name: str,
    feed: str,
    product: str,
    reaction_products: str,
    current: str,
    next_name: Optional[str],
    purpose: str,
    ending: str,
    ctx: dict[str, str],
    item: dict[str, Any],
    hopper_index: int = 0,
) -> tuple[str, str]:
    """One consecutive Page-1-style sentence: enter → what happens → where it goes."""
    action = _action_from_purpose(purpose, eq_name)
    dest = f" to the {next_name}" if next_name else f" and leaves {ending}"
    mat = current if current.lower().startswith(("the ", "that ")) else current
    mat_plain = re.sub(r"^(the|that)\s+", "", mat, flags=re.I).strip() or feed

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
        # Vary hopper wording so multi-hopper pages are not repetitive.
        variants = [
            (
                f"The {feed} {_mv(feed, 'collects', 'collect')} in the {eq_name}, "
                f"which holds inventory for controlled feed to the {next_name}"
                if next_name
                else f"The {feed} {_mv(feed, 'collects', 'collect')} in the {eq_name} "
                f"before leaving {ending}"
            ),
            (
                f"From the {eq_name}, the {feed} {_mv(feed, 'is', 'are')} staged and "
                f"then sent to the {next_name}"
                if next_name
                else f"The {eq_name} stages the {feed} before leaving {ending}"
            ),
            (
                f"The {eq_name} provides surge capacity for the {feed} before they "
                f"move on to the {next_name}"
                if next_name and _is_plural_material(feed)
                else (
                    f"The {eq_name} provides surge capacity for the {feed} before it "
                    f"moves on to the {next_name}"
                    if next_name
                    else f"The {eq_name} provides surge capacity before leaving {ending}"
                )
            ),
        ]
        return (variants[hopper_index % len(variants)], feed)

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
            # Off-page: "the next area" / "M-703 on PFD-… (Area-A7)"
            if next_name.lower().startswith("the next area") or re.match(
                r"^[A-Z]{1,4}-?\d+", next_name
            ):
                return (
                    f"{mat.capitalize()} {_mv(feed, 'enters', 'enter')} the {eq_name}, "
                    f"which meters {onward} onward to {next_name}",
                    feed,
                )
            return (
                f"{mat.capitalize()} {_mv(feed, 'enters', 'enter')} the {eq_name}, "
                f"which meters {onward} onward to the {next_name}",
                feed,
            )
        return (
            f"{mat.capitalize()} {_mv(feed, 'enters', 'enter')} the {eq_name}, "
            f"which meters {onward} onward to the next area",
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
        low = eq_name.lower()
        solids_out = "char and catalyst" if "combustor" in low or "char" in low else feed
        next_is_cyclone = bool(next_name and "cyclone" in next_name.lower())
        if "primary" in low:
            if next_name and next_is_cyclone:
                # Overflow gas/fines go to the next cyclone; captured solids drop out.
                clause = (
                    f"Gas and solids separate in the {eq_name}; the gas and remaining "
                    f"fines continue to the {next_name} while captured solids drop out"
                )
            elif next_name:
                clause = (
                    f"Gas and solids separate in the {eq_name}; the separated solids "
                    f"continue to the {next_name}"
                )
            else:
                clause = (
                    f"Gas and solids separate in the {eq_name} before leaving {ending}"
                )
        elif "secondary" in low:
            if next_name:
                dest = (
                    next_name
                    if next_name.lower().startswith("the ")
                    else f"the {next_name}"
                )
                clause = (
                    f"The {eq_name} recovers remaining fines from the gas, and the "
                    f"cleaned gas continues to {dest}"
                )
            else:
                clause = (
                    f"The {eq_name} recovers remaining fines from the gas before "
                    f"leaving {ending}"
                )
        else:
            if next_name and next_is_cyclone:
                clause = (
                    f"Gas and solids separate in the {eq_name}; the gas and remaining "
                    f"fines continue to the {next_name}"
                )
            elif next_name:
                clause = (
                    f"Gas and solids separate in the {eq_name}; the solids continue to "
                    f"the {next_name}"
                )
            else:
                clause = (
                    f"Gas and solids separate in the {eq_name} before leaving {ending}"
                )
        return (clause, solids_out)

    if role == "stripper":
        if action:
            return (f"In the {eq_name}, which {action}", feed)
        if next_name:
            return (
                f"In the {eq_name}, residual hydrocarbons are stripped from the "
                f"solids before they continue to the {next_name}",
                feed,
            )
        return (
            f"In the {eq_name}, residual hydrocarbons are stripped from the solids "
            f"before leaving {ending}",
            feed,
        )

    if role in {"feed_product_hex", "exchanger"}:
        if "air" in eq_name.lower():
            heat_source = product if product not in {"feed", "product"} else "hot process gas"
            # Never send combustor air into the fluidizing-gas recycle compressor.
            if next_name and (
                "fluidiz" in next_name.lower()
                or ("recycle" in next_name.lower() and "compressor" in next_name.lower())
            ):
                next_name = None
            if next_name:
                return (
                    f"Air enters the {eq_name}, where it is heated by {heat_source}, "
                    f"and the heated air then goes to {_dest_phrase(next_name)}",
                    "heated air",
                )
            return (
                f"Air enters the {eq_name}, where it is heated by {heat_source} "
                f"before continuing to the combustor air path",
                "heated air",
            )
        if "gas" in eq_name.lower() and "flue" not in eq_name.lower():
            if next_name:
                return (
                    f"Process gas enters the {eq_name}, is heated, and then goes to "
                    f"the {next_name}",
                    "heated process gas",
                )
            return (
                f"Process gas enters the {eq_name} and is heated before continuing "
                f"downstream",
                "heated process gas",
            )
        if "flue" in eq_name.lower() or "heat recovery" in eq_name.lower():
            if next_name:
                return (
                    f"Hot flue gas enters the {eq_name}, where useful heat is "
                    f"recovered, and then continues to the {next_name}",
                    "flue gas",
                )
            return (
                f"Hot flue gas enters the {eq_name}, where useful heat is recovered "
                f"before leaving {ending}",
                "flue gas",
            )
        if "steam" in eq_name.lower() or "boiler" in eq_name.lower() or "superheater" in eq_name.lower():
            if next_name:
                return (
                    f"Steam is generated or conditioned in the {eq_name} and then "
                    f"sent to the {next_name}",
                    "steam",
                )
            return (
                f"Steam is generated or conditioned in the {eq_name} before leaving "
                f"{ending}",
                "steam",
            )
        if next_name:
            return (
                f"{mat_plain.capitalize()} {_mv(mat_plain, 'enters', 'enter')} the "
                f"{eq_name}. Inside the {eq_name}, the cold {feed} "
                f"{_mv(feed, 'is', 'are')} heated by hot {product}, and the heated "
                f"{feed} then {_mv(feed, 'goes', 'go')} to the {next_name}",
                f"heated {feed}",
            )
        return (
            f"{mat_plain.capitalize()} {_mv(mat_plain, 'enters', 'enter')} the "
            f"{eq_name}, where {_mv(feed, 'it is', 'they are')} heated by {product} "
            f"before continuing downstream",
            f"heated {feed}",
        )

    if role in {"combustion_reactor", "reactor"}:
        products = _conversion_products(purpose, feed, reaction_products)
        convert = _verb(eq_name, "converts", "convert")
        pronoun = _pronoun_for_equipment(eq_name)
        obj = "them" if _is_plural_material(feed) else "it"
        low = eq_name.lower()
        # Char combustor only — not every "combustion reactor" (e.g. ammonia PFD-2).
        if re.search(r"\bchar\s+combustor\b", low) or (
            re.search(r"\bcombustor\b", low) and "reactor" not in low
        ):
            sentence = (
                f"Char and catalyst enter the {eq_name}, where remaining carbon is "
                f"burned to regenerate the catalyst"
            )
            if next_name:
                sentence += (
                    f", and the hot flue gas then goes to {_dest_phrase(next_name)}"
                )
            return (sentence, "hot flue gas")
        sentence = (
            f"{feed.capitalize()} {_mv(feed, 'enters', 'enter')} the {eq_name}, "
            f"where {pronoun} {convert} {obj} into {products}"
        )
        if next_name:
            sentence += (
                f", and the {product} then continues to {_dest_phrase(next_name)}"
            )
        return (sentence, f"hot {product}")

    if role in {"product_cooler", "cooler"}:
        utility = _cooler_utility(item, ctx)
        stream = product if product not in {"feed", "product"} else mat_plain
        if "catalyst" in eq_name.lower():
            stream = "catalyst"
        elif "fines" in eq_name.lower():
            stream = "fines-laden gas" if "gas" in (mat_plain or "").lower() else "fines stream"
        # Catalyst cooler is a local cooling duty — never invent a cyclone handoff.
        if "catalyst" in eq_name.lower() and next_name and "cyclone" in next_name.lower():
            next_name = None
        if next_name:
            return (
                f"The hot {stream} then enters the {eq_name}, where it is cooled "
                f"against {utility}, and continues to the {next_name}",
                f"cooled {stream}",
            )
        if "catalyst" in eq_name.lower():
            return (
                f"The hot {stream} then enters the {eq_name}, where it is cooled "
                f"against {utility} before returning to the process",
                f"cooled {stream}",
            )
        return (
            f"The hot {stream} then enters the {eq_name}. In the {eq_name} it is "
            f"cooled against {utility}, and the cooled {stream} leaves {ending}",
            f"cooled {stream}",
        )

    if role == "compressor":
        gas = "air"
        low_name = eq_name.lower()
        if "flue" in low_name:
            gas = "flue gas"
        elif "recycle" in low_name or "fluidiz" in low_name:
            gas = "recycle gas"
        if next_name:
            # Off-page connector destination already includes tag/PFD/area.
            if next_name.lower().startswith("the next area") or re.match(
                r"^[A-Z]{1,4}-?\d+", next_name
            ):
                return (
                    f"{gas.capitalize()} enters the {eq_name}, is compressed, and is "
                    f"sent to {next_name}",
                    gas,
                )
            return (
                f"{gas.capitalize()} enters the {eq_name}, is compressed, and is "
                f"sent to the {next_name}",
                gas,
            )
        return (
            f"{gas.capitalize()} enters the {eq_name}, is compressed, and is sent "
            f"to the next area",
            gas,
        )

    if role == "pump":
        if next_name:
            return (
                f"{mat_plain.capitalize()} {_mv(mat_plain, 'enters', 'enter')} the "
                f"{eq_name}, which moves {_mv(mat_plain, 'it', 'them')} onward to "
                f"the {next_name}",
                mat_plain,
            )
        return (
            f"{mat_plain.capitalize()} {_mv(mat_plain, 'enters', 'enter')} the "
            f"{eq_name}, which moves {_mv(mat_plain, 'it', 'them')} through the "
            f"system",
            mat_plain,
        )

    if role == "electrical_reactor":
        return (
            f"When combustion heat is not available, the {eq_name} can heat the "
            f"{feed} electrically so the train can still be started safely",
            feed,
        )

    # Generic / other — still name equipment and destination.
    if action:
        return (f"At the {eq_name}, which {action}", feed)
    if next_name:
        return (
            f"{mat.capitalize()} {_mv(mat_plain, 'passes', 'pass')} through the "
            f"{eq_name} and then {_mv(mat_plain, 'continues', 'continue')} to the "
            f"{next_name}",
            feed,
        )
    return (
        f"{mat.capitalize()} {_mv(mat_plain, 'passes', 'pass')} through the "
        f"{eq_name} before leaving {ending}",
        feed,
    )


def _build_layman_paragraph(
    *,
    majors: list[dict[str, Any]],
    ctx: dict[str, Any],
) -> str:
    """Descriptive consecutive story: material enters equipment, what happens, where it goes.

    Default is Page-1 style: walk every selected unit in drawing order. Only very
    small classic HEX→reactor→cooler pages (e.g. PFD-2) use the compressed train.
    """
    feed = _plain_material(ctx.get("feed") or "feed")
    product = _plain_material(ctx.get("product") or "product")
    reaction_products = (ctx.get("reaction_products") or product).strip()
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
    # Default: full Page-1-style sequence. Keep the compact PFD-2 narrative only for
    # classic ammonia / reformate trains.
    classic_ammonia = (
        feed == "ammonia"
        and len(classic) >= 2
        and solids_like == 0
        and any(role in {"feed_product_hex", "exchanger"} for role, _, _ in classic)
        and any(role in {"combustion_reactor", "reactor"} for role, _, _ in classic)
    )
    # Compact PFD-2 order: HEX → reactor → cooler (compressor woven into reactor heat).
    if classic_ammonia:
        items = [
            row
            for row in classic
            if row[0] != "compressor"
        ]
        compressor_name = next(
            (name for role, _item, name in classic if role == "compressor"),
            None,
        )
    else:
        items = raw_items
        compressor_name = None

    if not items:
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

    sentences: list[str] = []
    current = feed
    hopper_index = 0
    seen_compressors: set[str] = set()
    connectors = list(ctx.get("connectors") or []) if isinstance(ctx.get("connectors"), list) else []
    consumers = _stream_consumer_index([row[1] for row in items])
    items_by_tag: dict[str, tuple[str, dict[str, Any], str]] = {}
    page_has_streams = False
    for role, item, eq_name in items:
        tag = str(item.get("tag") or "")
        if tag:
            items_by_tag[tag] = (role, item, eq_name)
        if (item.get("inlet_streams") or item.get("outlet_streams")):
            page_has_streams = True

    for index, (role, item, eq_name) in enumerate(items):
        purpose = str(item.get("purpose") or "")
        own_outs = bool(item.get("outlet_streams"))
        # Prefer real outlet→inlet stream handoffs over equipment-list order.
        next_name = _downstream_from_streams(
            item=item,
            role=role,
            eq_name=eq_name,
            current_material=current,
            items_by_tag=items_by_tag,
            consumers=consumers,
        )
        if not next_name:
            next_name = _offpage_destination_name(
                item=item,
                role=role,
                eq_name=eq_name,
                current_material=current,
                connectors=connectors,
            )
        # List-order is unsafe once any diamonds exist — it invents cross-path
        # links (solids→blower, air→recycle compressor, cooler→cyclone).
        if (
            not next_name
            and not page_has_streams
            and index + 1 < len(items)
        ):
            cand_role, _cand_item, cand_name = items[index + 1]
            if _handoff_compatible(
                from_role=role,
                from_name=eq_name,
                to_role=cand_role,
                to_name=cand_name,
                current_material=current,
            ):
                next_name = cand_name
        elif not next_name and own_outs:
            next_name = "the next area"
        # Avoid repeating the same compressor if already narrated.
        if role == "compressor" and eq_name in seen_compressors:
            continue

        # For classic ammonia pages, send reactor outlet to the cooler (not compressor).
        if classic_ammonia and role in {"combustion_reactor", "reactor"}:
            next_name = next(
                (name for r, _i, name in items[index + 1 :] if r in {"product_cooler", "cooler"}),
                next_name,
            )

        sentence, current = _sequence_sentence(
            role=role,
            eq_name=eq_name,
            feed=feed,
            product=product,
            reaction_products=reaction_products,
            current=current,
            next_name=next_name,
            purpose=purpose,
            ending=ending,
            ctx=ctx,
            item=item,
            hopper_index=hopper_index,
        )
        if role == "hopper":
            hopper_index += 1
        if role == "compressor":
            seen_compressors.add(eq_name)
        sentences.append(sentence)
        if (
            classic_ammonia
            and role in {"combustion_reactor", "reactor"}
            and compressor_name
        ):
            sentences.append(
                f"To provide the heat, fuel is burned in the {eq_name} with air "
                f"that enters through the {compressor_name} and is sent to the "
                f"{eq_name}"
            )
            seen_compressors.add(compressor_name)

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

    # Include classic majors and process-path units (cyclones, hoppers, dryers…)
    # so every page can get a Page-1-style full sequence. Always keep drawing order.
    selected = _select(allow_process_path=True)
    if len(selected) < 2:
        selected = _select(allow_process_path=False)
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
    # Prefer curated diamond maps when extract left inlet/outlet blank.
    joined = _enrich_streams_from_bundled_links(
        joined, drawing_hint=str(system_name or "")
    )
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

    # Off-page connectors (rule 5) when present on joined page data, else
    # recover from nearby extract/pfd_equipment.json (arrow callouts).
    connectors = [
        c
        for c in (joined.get("connectors") or [])
        if isinstance(c, dict)
    ]
    if not connectors and excel_path is not None:
        connectors = _load_connectors_near_excel(
            excel_path, drawing_hint=str(system_name or "")
        )
    if connectors:
        ctx["connectors"] = connectors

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
                "inlet_streams": list(eq_row.get("inlet_streams") or []),
                "outlet_streams": list(eq_row.get("outlet_streams") or []),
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
    # Universal last pass — false handoffs / dual-phase wording never ship.
    summary = _sanitize_summary_antipatterns(summary)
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

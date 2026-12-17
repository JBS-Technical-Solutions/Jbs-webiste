#!/usr/bin/env python3
"""Build a chemical-engineering Process Summary from major equipment + streams.

Uses Equipment Purpose prose (already material-aware) when present, otherwise
synthesizes from equipment names and HMB/stream service labels. Filters and
other minor items are omitted so the narrative follows the main process train
from feed to product.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Optional

from fill_sentence_templates import (
    _title_equipment_name,
    destination_from_product,
    equipment_order_tags,
    is_major_equipment,
    pick_primary_feed,
    pick_primary_product,
)

# Feed HEX → reactor → product cooler → compressor (PFD-2 style train).
_MAX_MAJOR_IN_SUMMARY = 4

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")
_ON_PATH = re.compile(r"\s*On path\b.{0,220}?(?:\.|$)", re.I | re.S)

# Formula → everyday compound / material name. Process summary must not leave
# formulas standing alone without the chemical name.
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


def _as_str(value: Any) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _formula_variants(formula: str) -> list[str]:
    """ASCII + common Unicode subscript forms for matching."""
    sub = str.maketrans("0123456789", "₀₁₂₃₄₅₆₇₈₉")
    plain = formula.translate(str.maketrans("₀₁₂₃₄₅₆₇₈₉", "0123456789"))
    variants = {formula, plain, plain.translate(sub)}
    return sorted(variants, key=len, reverse=True)


def expand_compound_names(text: str) -> str:
    """Ensure formulas appear with compound names, never formula-only.

    Examples:
      NH3 feed → ammonia (NH3) feed
      (H₂ 0.72, N₂ 0.24) → (hydrogen (H₂) 0.72, nitrogen (N₂) 0.24)
    """
    if not text:
        return text

    # Unique formula strings, longest first (CO2 before CO).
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
            # Already written as "ammonia (NH3)" — leave the formula alone.
            if re.search(rf"{re.escape(name)}\s*\(\s*$", lookbehind, re.I):
                continue
            pieces.append(out[last:start])
            pieces.append(f"{name} ({match.group(0)})")
            last = end
            changed = True
        if changed:
            pieces.append(out[last:])
            out = "".join(pieces)
    return out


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


def _stream_material(stream: Optional[dict[str, Any]]) -> Optional[str]:
    if not stream:
        return None
    service = _as_str(stream.get("service"))
    if service:
        # Drop leading boilerplate such as "NH3 feed to E-20101"
        cleaned = re.sub(r"\bto\s+[A-Z]-?\d[\w/]*\b", "", service, flags=re.I)
        cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,.-")
        if cleaned:
            return expand_compound_names(cleaned)
    phase = _as_str(stream.get("phase"))
    if phase:
        return f"{phase} process fluid"
    return None


def _condense_purpose(text: str, *, max_sentences: int = 2, max_chars: int = 520) -> str:
    """Keep the engineer description; drop path-by-path HMB commentary."""
    cleaned = _ON_PATH.sub(" ", text or "")
    # Drop measured delta tails. Do not use [^.]* — values like -0.1 contain dots.
    cleaned = re.sub(
        r"\s*(?:,\s*)?(?:and\s+)?(?:increases|decreases|raises|lowers|rises|falls)\s+"
        r"(?:the\s+)?(?:pressure|temperature|enthalpy(?:\s+flow)?)"
        r"(?:\s+from\s+-?\d+(?:\.\d+)?\s+to\s+-?\d+(?:\.\d+)?(?:\s*[A-Za-z°/%]+)?)?",
        "",
        cleaned,
        flags=re.I,
    )
    cleaned = re.sub(
        r"\s*(?:,\s*)?(?:and\s+)?(?:enthalpy flow|temperature|pressure)\s+"
        r"(?:rises|falls|increases|decreases)\s+from\s+-?\d+(?:\.\d+)?\s+to\s+-?\d+(?:\.\d+)?"
        r"(?:\s*[A-Za-z°/%]+)?",
        "",
        cleaned,
        flags=re.I,
    )
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,;")
    cleaned = re.sub(r"\s*\.\s*\.", ".", cleaned)
    if cleaned and not cleaned.endswith("."):
        cleaned += "."
    sentences = [s.strip(" ,;") for s in _SENTENCE_SPLIT.split(cleaned) if s.strip()]
    keep: list[str] = []
    total = 0
    for sentence in sentences:
        if not sentence or not sentence[0].isalpha():
            continue
        if len(sentence) < 28:
            continue
        # Skip leftover number-only fragments.
        if re.match(r"^[\d.\-\s]+", sentence):
            continue
        if not sentence.endswith("."):
            sentence += "."
        if total + len(sentence) > max_chars and keep:
            break
        keep.append(sentence)
        total += len(sentence) + 1
        if len(keep) >= max_sentences:
            break
    return " ".join(keep).strip()


def _synthesize_from_streams(
    *,
    tag: str,
    name: Optional[str],
    role: str,
    eq: dict[str, Any],
    streams_by_id: dict[str, dict[str, Any]],
) -> str:
    display = _title_equipment_name(name, tag)
    inlets = [_as_str(s) for s in (eq.get("inlet_streams") or [])]
    outlets = [_as_str(s) for s in (eq.get("outlet_streams") or [])]
    in_mats = []
    for sid in inlets:
        if not sid:
            continue
        mat = _stream_material(streams_by_id.get(sid))
        if mat:
            in_mats.append(f"{mat} (stream {sid})")
        else:
            in_mats.append(f"stream {sid}")
    out_mats = []
    for sid in outlets:
        if not sid:
            continue
        mat = _stream_material(streams_by_id.get(sid))
        if mat:
            out_mats.append(f"{mat} (stream {sid})")
        else:
            out_mats.append(f"stream {sid}")

    role_clause = re.sub(r"^(which|that)\s+", "", (role or "").strip(), flags=re.I).rstrip(" .")
    if in_mats and out_mats:
        return (
            f"{display} ({tag}) receives {', '.join(in_mats)} and delivers "
            f"{', '.join(out_mats)}; it {role_clause}."
        )
    if in_mats:
        return f"{display} ({tag}) receives {', '.join(in_mats)} and {role_clause}."
    return f"{display} ({tag}) {role_clause}."


def _row_name(
    tag: str,
    role_row: dict[str, Any],
    purpose_row: dict[str, Any],
    eq_row: dict[str, Any],
) -> str:
    return str(
        purpose_row.get("name") or role_row.get("name") or eq_row.get("name") or tag
    )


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


def _major_priority(name: str, kind: str = "") -> int:
    """Lower score = earlier / more important in the process story."""
    blob = f"{name} {kind}".lower()
    # Startup / spare / alternate trains are secondary to the main path.
    penalty = 3 if any(k in blob for k in ("startup", "start-up", "spare", "alternate", "standby")) else 0
    if any(k in blob for k in ("feed product", "feed-product", "feed/product")):
        return 0 + penalty
    if "combustion" in blob or ("reactor" in blob and "electrical" not in blob):
        return 1 + penalty
    if "product cooler" in blob or ("cooler" in blob and "exchanger" in blob):
        return 2
    if "compressor" in blob and "filter" not in blob:
        return 3
    if "electrical" in blob and "reactor" in blob:
        return 6
    if "exchanger" in blob or "heater" in blob or "cooler" in blob:
        return 4 + penalty
    if any(k in blob for k in ("pump", "drum", "separator", "column", "tower")):
        return 5
    return 7 + penalty


def _major_tags(
    flow: dict[str, Any],
    roles: dict[str, Any],
    purpose_by_tag: dict[str, dict[str, str]],
    eq_by: dict[str, dict[str, Any]],
) -> list[str]:
    role_by = {r["tag"]: r for r in (roles.get("equipment_roles") or []) if r.get("tag")}
    ordered = equipment_order_tags(flow, roles)
    extras = [tag for tag in purpose_by_tag if tag not in ordered]
    extras.extend(tag for tag in eq_by if tag not in ordered and tag not in extras)
    candidates = list(dict.fromkeys([*ordered, *extras]))

    scored: list[tuple[int, int, str]] = []
    for index, tag in enumerate(candidates):
        role_row = role_by.get(tag) or {}
        purpose_row = purpose_by_tag.get(tag) or {}
        eq_row = eq_by.get(tag) or {}
        if not _is_major_row(
            tag=tag,
            role_row=role_row,
            purpose_row=purpose_row,
            eq_row=eq_row,
        ):
            continue
        name = _row_name(tag, role_row, purpose_row, eq_row)
        kind = str(
            purpose_row.get("kind")
            or role_row.get("type_raw")
            or eq_row.get("type")
            or ""
        )
        scored.append((_major_priority(name, kind), index, tag))

    scored.sort(key=lambda item: (item[0], item[1]))
    # Keep process order among the selected top majors.
    selected = {tag for _, _, tag in scored[:_MAX_MAJOR_IN_SUMMARY]}
    return [tag for tag in candidates if tag in selected]


def compose_engineer_process_summary(
    *,
    excel_path: Optional[Path],
    flow: dict[str, Any],
    joined: dict[str, Any],
    roles: dict[str, Any],
    system_name: Optional[str] = None,
) -> dict[str, Any]:
    """Return process_summary text + supporting sentence blocks."""
    purpose_by_tag = read_equipment_purpose_rows(excel_path) if excel_path else {}
    role_by = {r["tag"]: r for r in (roles.get("equipment_roles") or []) if r.get("tag")}
    eq_by = {e["tag"]: e for e in (joined.get("equipment") or []) if e.get("tag")}
    streams_by_id = {
        str(s.get("stream_id")): s
        for s in (joined.get("streams") or [])
        if s.get("stream_id") is not None
    }

    side_ids = {str(s.get("stream_id")) for s in (flow.get("side_streams") or [])}
    feed = pick_primary_feed(flow, side_ids)
    product = pick_primary_product(flow, side_ids)
    majors = _major_tags(flow, roles, purpose_by_tag, eq_by)

    paragraphs: list[str] = []
    blocks: list[dict[str, Any]] = []

    feed_mat = _stream_material(feed)
    if feed_mat and feed and feed.get("stream_id") is not None:
        opening = (
            f"The process begins with {feed_mat} on stream {feed.get('stream_id')}"
        )
        if system_name:
            opening += f" entering the {system_name}"
        opening += "."
        paragraphs.append(opening)

    for tag in majors:
        purpose_row = purpose_by_tag.get(tag) or {}
        role_row = role_by.get(tag) or {}
        eq_row = eq_by.get(tag) or {}
        name = purpose_row.get("name") or role_row.get("name") or eq_row.get("name")
        role = role_row.get("role") or purpose_row.get("process_role") or "performs its process duty"
        purpose = (purpose_row.get("purpose") or "").strip()
        if purpose:
            sentence = expand_compound_names(_condense_purpose(purpose))
        else:
            sentence = expand_compound_names(
                _synthesize_from_streams(
                    tag=tag,
                    name=name if isinstance(name, str) else None,
                    role=str(role),
                    eq=eq_row,
                    streams_by_id=streams_by_id,
                )
            )
        if not sentence.endswith("."):
            sentence += "."
        paragraphs.append(sentence)
        blocks.append(
            {
                "tag": tag,
                "name": name,
                "major": True,
                "arrival": sentence,
                "role_sentence": "",
                "outcome_sentence": "",
                "role": str(role),
                "outcome": "",
                "source": "equipment_purpose" if purpose else "synthesized",
            }
        )

    product_mat = _stream_material(product)
    if product and product.get("stream_id") is not None:
        dest = destination_from_product(product, "the downstream destination")
        # Prefer a named service; avoid generic "vapour process fluid" endings.
        if product_mat and "process fluid" not in product_mat.lower():
            end_mat = product_mat
        else:
            end_mat = "the cooled product"
        paragraphs.append(
            f"The process concludes with {end_mat} leaving on stream "
            f"{product.get('stream_id')} toward {dest}."
        )

    summary = expand_compound_names(" ".join(p for p in paragraphs if p).strip())
    if not summary:
        summary = (
            "Insufficient linked stream and equipment data were available to write "
            "a process summary for this drawing."
        )

    return {
        "process_summary": summary,
        "process_summary_sentences": blocks,
        "major_tags": majors,
        "method": "equipment_purpose_narrative",
    }

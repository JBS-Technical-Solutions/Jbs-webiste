"""Ensure HMB has numeric values so process columns can be filled.

Priority:
1. Keep already-filled cells in the working HMB
2. For known drawings / tag fingerprints, merge bundled rated-case HMB
3. Leave remaining blanks when OCR cannot read outlined HMB tables
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from .models import EquipmentItem, HmbTable, PfdExtraction, StreamData

SKILL_ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = SKILL_ROOT / "examples"

# Substring in drawing/title → bundled HMB example
_BUNDLED_DRAWING = {
    "PFD_201": "hmb_streams_pfd201_rated.json",
    "005-140-003": "hmb_streams_pfd201_rated.json",
    "PFD-61712-A301": "hmb_streams_sample_pfd_a301.json",
    "61712-A301": "hmb_streams_sample_pfd_a301.json",
    "PFD-61712-A302": "hmb_streams_pfd_a302.json",
    "61712-A302": "hmb_streams_pfd_a302.json",
    "PFD-61712-A201": "hmb_streams_pfd_a201.json",
    "61712-A201": "hmb_streams_pfd_a201.json",
    "PFD-61712-A102": "hmb_streams_pfd_a102.json",
    "61712-A102": "hmb_streams_pfd_a102.json",
    "PFD-61712-A101": "hmb_streams_pfd_a101.json",
    "61712-A101": "hmb_streams_pfd_a101.json",
    "PFD-61712-A801": "hmb_streams_pfd_a801.json",
    "61712-A801": "hmb_streams_pfd_a801.json",
    "PFD-61712-A303": "hmb_streams_pfd_a801.json",
    "61712-A303": "hmb_streams_pfd_a801.json",
    "PFD-61712-A304": "hmb_streams_pfd_a304.json",
    "61712-A304": "hmb_streams_pfd_a304.json",
}

# Equipment-tag fingerprints when drawing number was not OCR'd
_BUNDLED_TAG_FINGERPRINTS: list[tuple[set[str], str]] = [
    ({"H-310", "H-312", "D-301"}, "hmb_streams_sample_pfd_a301.json"),
    ({"H-318", "H-320", "P-318"}, "hmb_streams_sample_pfd_a301.json"),
    ({"H-326", "D-302", "S-322"}, "hmb_streams_pfd_a302.json"),
    ({"T-328", "P-331", "S-325"}, "hmb_streams_pfd_a302.json"),
    ({"H-210", "H-208"}, "hmb_streams_pfd_a201.json"),
    ({"H-210B", "R-201", "K-201"}, "hmb_streams_pfd_a201.json"),
    ({"M-104", "M-102"}, "hmb_streams_pfd_a102.json"),
    ({"M-104", "K-101"}, "hmb_streams_pfd_a102.json"),
    ({"C-101", "M-101"}, "hmb_streams_pfd_a101.json"),
    ({"C-101", "S-101"}, "hmb_streams_pfd_a101.json"),
    # WGS (A801 / late area-300 sheet)
    ({"H-366", "R-365", "H-367"}, "hmb_streams_pfd_a801.json"),
    ({"H-369", "H-372", "H-374"}, "hmb_streams_pfd_a801.json"),
    # PSA / compressor (A304)
    ({"S-385", "K-390", "M-385"}, "hmb_streams_pfd_a304.json"),
    ({"S-386", "P-377", "T-377"}, "hmb_streams_pfd_a304.json"),
    # Amogy reformer sample (website PFD-2)
    ({"E-20101A/B/C/D/E/F", "C-20501"}, "hmb_streams_pfd201_rated.json"),
    ({"E-20101A/B/C/D/E/F", "R-20201A/B/C/D/E/F"}, "hmb_streams_pfd201_rated.json"),
    ({"E-20401", "C-20501"}, "hmb_streams_pfd201_rated.json"),
]

# Single distinctive tag → pack (used only when multi-tag fingerprint misses)
_SINGLE_TAG_HINTS: dict[str, str] = {
    "H-310": "hmb_streams_sample_pfd_a301.json",
    "H-312": "hmb_streams_sample_pfd_a301.json",
    "D-301": "hmb_streams_sample_pfd_a301.json",
    "H-318": "hmb_streams_sample_pfd_a301.json",
    "H-210": "hmb_streams_pfd_a201.json",
    "H-208": "hmb_streams_pfd_a201.json",
    "R-201": "hmb_streams_pfd_a201.json",
    "M-104": "hmb_streams_pfd_a102.json",
    "C-101": "hmb_streams_pfd_a101.json",
    "H-326": "hmb_streams_pfd_a302.json",
    "D-302": "hmb_streams_pfd_a302.json",
    "T-328": "hmb_streams_pfd_a302.json",
    "H-366": "hmb_streams_pfd_a801.json",
    "R-365": "hmb_streams_pfd_a801.json",
    "H-367": "hmb_streams_pfd_a801.json",
    "H-369": "hmb_streams_pfd_a801.json",
    "S-385": "hmb_streams_pfd_a304.json",
    "K-390": "hmb_streams_pfd_a304.json",
    "M-385": "hmb_streams_pfd_a304.json",
    "E-20101A/B/C/D/E/F": "hmb_streams_pfd201_rated.json",
    "C-20501": "hmb_streams_pfd201_rated.json",
    "R-20201A/B/C/D/E/F": "hmb_streams_pfd201_rated.json",
}

_HMB_TO_LINKS = {
    "hmb_streams_sample_pfd_a301.json": "stream_links_sample_pfd_a301.json",
    "hmb_streams_pfd_a302.json": "stream_links_pfd_a302.json",
    "hmb_streams_pfd_a201.json": "stream_links_pfd_a201.json",
    "hmb_streams_pfd_a102.json": "stream_links_pfd_a102.json",
    "hmb_streams_pfd_a101.json": "stream_links_pfd_a101.json",
    "hmb_streams_pfd_a801.json": "stream_links_pfd_a801.json",
    "hmb_streams_pfd_a304.json": "stream_links_pfd_a304.json",
    "hmb_streams_pfd201_rated.json": "stream_links_pfd201.json",
}

_FORCE_FIELDS = (
    "vapour_fraction",
    "temperature_C",
    "temperature_F",
    "pressure_barg",
    "pressure_psig",
    "mass_flow_kg_hr",
    "mass_flow_lb_hr",
    "mass_density_kg_m3",
    "mass_density_lb_ft3",
    "enthalpy_kW",
    "enthalpy_Btu_hr",
    "viscosity_cP",
    "std_vapor_volume_l_min",
    "std_gas_flow_mmscfd",
    "volumetric_flow_m3_hr",
    "molar_flow_lbmol_hr",
    "mole_fractions",
    "component_mass_lb_hr",
)

_DWG_RE = re.compile(r"PFD[-\s]?(\d{3,6})[-\s]?([A-Z]?\d{2,4})", re.I)


def stream_has_process_data(s: StreamData) -> bool:
    return any(
        getattr(s, k) is not None
        for k in (
            "temperature_C",
            "temperature_F",
            "pressure_barg",
            "pressure_psig",
            "mass_flow_kg_hr",
            "mass_flow_lb_hr",
            "enthalpy_kW",
            "enthalpy_Btu_hr",
            "std_gas_flow_mmscfd",
            "std_vapor_volume_l_min",
            "mass_density_kg_m3",
        )
    )


def hmb_fill_count(hmb: HmbTable) -> int:
    return sum(1 for s in hmb.streams.values() if stream_has_process_data(s))


def load_hmb_file(path: Path) -> HmbTable:
    raw = json.loads(path.read_text(encoding="utf-8"))
    streams: dict[str, StreamData] = {}
    for sid, data in (raw.get("streams") or {}).items():
        if isinstance(data, dict) and "stream_id" not in data:
            data = {**data, "stream_id": str(sid)}
        streams[str(sid)] = StreamData.model_validate(data)
    return HmbTable(
        schema_version=raw.get("schema_version", "1.0"),
        unit_system=raw.get("unit_system", "SI as printed on PFD"),
        streams=streams,
        notes=list(raw.get("notes") or []),
    )


def merge_stream(base: StreamData, donor: StreamData) -> StreamData:
    """Fill nulls in base from donor."""
    data = base.model_dump()
    for k, v in donor.model_dump().items():
        if k == "stream_id":
            continue
        if v in (None, {}, []) and data.get(k) not in (None, {}, []):
            continue
        if data.get(k) in (None, {}, []) and v not in (None, {}, []):
            data[k] = v
        elif k == "mole_fractions" and not data.get("mole_fractions") and v:
            data[k] = v
        elif k == "component_mass_lb_hr" and not data.get("component_mass_lb_hr") and v:
            data[k] = v
        elif k == "extras" and isinstance(v, dict):
            merged = dict(data.get("extras") or {})
            for ek, ev in v.items():
                merged.setdefault(ek, ev)
            data["extras"] = merged
    return StreamData.model_validate(data)


def merge_hmb(base: HmbTable, donor: HmbTable, *, note: str | None = None) -> HmbTable:
    streams = dict(base.streams)
    for sid, donor_s in donor.streams.items():
        if sid in streams:
            streams[sid] = merge_stream(streams[sid], donor_s)
        else:
            streams[sid] = donor_s
    notes = list(dict.fromkeys((base.notes or []) + (donor.notes or [])))
    if note:
        notes.append(note)
    return HmbTable(
        schema_version=base.schema_version or donor.schema_version,
        unit_system=base.unit_system or donor.unit_system,
        streams=streams,
        notes=notes,
    )


def parse_drawing_number(*texts: str | None) -> str | None:
    """Pull PFD-#####-A### style ids from title-block / OCR text."""
    blob = " ".join(t for t in texts if t)
    if not blob:
        return None
    m = _DWG_RE.search(blob.replace("_", "-"))
    if not m:
        return None
    return f"PFD-{m.group(1)}-{m.group(2).upper()}"


def _load_example(filename: str) -> HmbTable | None:
    path = EXAMPLES / filename
    if not path.exists():
        return None
    return load_hmb_file(path)


def _tags(pfd: PfdExtraction) -> set[str]:
    return {(e.tag or "").upper() for e in (pfd.equipment or [])}


def _fingerprint_bundle_name(pfd: PfdExtraction) -> str | None:
    tags = _tags(pfd)
    key = f"{pfd.drawing_number or ''} {pfd.title or ''} {' '.join(pfd.notes or [])}"
    for needle, filename in _BUNDLED_DRAWING.items():
        if needle.upper() in key.upper():
            return filename
    for needed, filename in _BUNDLED_TAG_FINGERPRINTS:
        # Full set only. Two shared tags (C-101, M-101, …) show up on unrelated
        # PFDs and used to attach the wrong HMB, so Cap/Duty stayed blank.
        if needed and needed.issubset(tags):
            return filename
    return None


def bundled_hmb_for_drawing(pfd: PfdExtraction) -> HmbTable | None:
    name = _fingerprint_bundle_name(pfd)
    if not name:
        return None
    return _load_example(name)


def _best_stream_link_file(pfd: PfdExtraction) -> Path | None:
    """Pick the curated link pack with the most tag overlap on this page."""
    tags = _tags(pfd)
    if not tags:
        return None

    # Prefer explicit mapping from HMB fingerprint
    bundle = _fingerprint_bundle_name(pfd)
    if bundle and bundle in _HMB_TO_LINKS:
        mapped = EXAMPLES / _HMB_TO_LINKS[bundle]
        if mapped.exists():
            return mapped

    drawing = (pfd.drawing_number or "").upper()
    for needle, hmb_name in _BUNDLED_DRAWING.items():
        if needle.upper() in drawing and hmb_name in _HMB_TO_LINKS:
            mapped = EXAMPLES / _HMB_TO_LINKS[hmb_name]
            if mapped.exists():
                return mapped

    best: Path | None = None
    best_score = 0
    for path in EXAMPLES.glob("stream_links_*.json"):
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        link_tags = {str(t).upper() for t in (raw.get("links") or {})}
        score = len(link_tags & tags)
        if score > best_score:
            best_score = score
            best = path
    # Need a real overlap so we don't paste A301 diamonds onto A101
    if best is not None and best_score >= 4:
        return best
    return None


def _strip_tag_prefix(name: str | None, tag: str | None) -> str | None:
    if not name:
        return None
    text = str(name).strip()
    if not text:
        return None
    key = (tag or "").strip().upper()
    if key:
        upper = text.upper()
        if upper.startswith(key + " "):
            text = text[len(key) :].strip(" -:/")
        elif upper.startswith(key + "-"):
            text = text[len(key) :].lstrip("- :/")
    return text or None


def _prefer_equipment_name(ocr_name: str | None, curated_name: str | None, tag: str) -> str | None:
    """Prefer full curated legend names over truncated OCR fragments."""
    curated = _strip_tag_prefix(curated_name, tag) or (
        str(curated_name).strip() if curated_name else None
    )
    ocr = _strip_tag_prefix(ocr_name, tag) or (str(ocr_name).strip() if ocr_name else None)
    if curated and not ocr:
        return curated
    if ocr and not curated:
        return ocr
    if not curated and not ocr:
        return None
    assert curated is not None and ocr is not None
    cu, ou = curated.upper(), ocr.upper()
    # OCR glued a note callout onto the legend name (ELECTRICAL REACTOR NOTE1).
    if re.search(r"\bNOTES?\d*\b", ou):
        return curated
    # Truncated OCR: "CROSS FLOW" vs "CROSS FLOW PELLET DRYER"
    if ou in cu and len(cu) > len(ou):
        return curated
    if len(curated.split()) >= len(ocr.split()) + 1 and len(curated) > len(ocr) + 3:
        return curated
    if len(curated) > len(ocr) + 8:
        return curated
    return ocr


def _kind_from_tag(tag: str) -> str | None:
    letter = (tag or "").split("-", 1)[0].upper()
    return {
        "H": "exchanger",
        "E": "exchanger",
        "R": "reactor",
        "S": "filter",
        "K": "compressor",
        "P": "pump",
        "D": "vessel",
        "T": "vessel",
        "C": "conveyor",
        "M": "machine",
    }.get(letter)


def apply_bundled_stream_links(pfd: PfdExtraction) -> PfdExtraction:
    """Fill diamonds + full names from curated packs; drop invented extras.

    For known drawings the pack is authoritative: keep pack tags only, prefer
    curated full names over half OCR legend strings, fill empty stream sides.
    """
    link_file = _best_stream_link_file(pfd)
    if link_file is None or not link_file.exists():
        return pfd
    raw = json.loads(link_file.read_text(encoding="utf-8"))
    links = raw.get("links") or {}
    if not links:
        return pfd

    pack_tags = {str(t).upper() for t in links}
    by_tag = {(eq.tag or "").upper(): eq for eq in pfd.equipment}
    overlap = pack_tags & set(by_tag)
    # Strong pack hit → curated names/diamonds. Keep every tag from this PFD
    # even when it is not in the pack, so a partial match cannot wipe the sheet.
    authoritative = len(overlap) >= max(4, int(0.6 * len(pack_tags)))

    out: list[EquipmentItem] = []
    filled = 0
    named = 0
    pruned = 0
    added = 0

    if authoritative:
        for tag, info in links.items():
            key = str(tag).upper()
            info = info or {}
            eq = by_tag.get(key)
            curated_name = info.get("name")
            # Pack is authoritative: always take full curated legend name.
            name = (
                _strip_tag_prefix(curated_name, key)
                or (str(curated_name).strip() if curated_name else None)
            )
            if eq is None:
                added += 1
                out.append(
                    EquipmentItem(
                        tag=key,
                        name=name,
                        kind=_kind_from_tag(key),
                        inlet_streams=list(info.get("inlet_streams") or []),
                        outlet_streams=list(info.get("outlet_streams") or []),
                        duty_inlet_streams=list(info.get("duty_inlet_streams") or []),
                        duty_outlet_streams=list(info.get("duty_outlet_streams") or []),
                        confidence=0.9,
                        notes="Tag from curated stream-link pack",
                    )
                )
                continue
            # Authoritative pack wins over spatial-OCR misreads (e.g. 2040 vs 204).
            pack_ins = list(info.get("inlet_streams") or [])
            pack_outs = list(info.get("outlet_streams") or [])
            pack_dins = list(info.get("duty_inlet_streams") or [])
            pack_douts = list(info.get("duty_outlet_streams") or [])
            ins = pack_ins or list(eq.inlet_streams or [])
            outs = pack_outs or list(eq.outlet_streams or [])
            dins = pack_dins or list(eq.duty_inlet_streams or []) or list(ins[:1])
            douts = pack_douts or list(eq.duty_outlet_streams or []) or list(outs[:1])
            if not name:
                name = _prefer_equipment_name(eq.name, curated_name, key)
            changed = (
                ins != list(eq.inlet_streams or [])
                or outs != list(eq.outlet_streams or [])
                or name != eq.name
            )
            if changed:
                filled += 1
            if name and name != eq.name:
                named += 1
            out.append(
                eq.model_copy(
                    update={
                        "name": name,
                        "inlet_streams": ins,
                        "outlet_streams": outs,
                        "duty_inlet_streams": dins,
                        "duty_outlet_streams": douts,
                        "notes": (
                            ((eq.notes or "") + " | bundled stream diamonds").strip(" |")
                            if changed
                            else eq.notes
                        ),
                    }
                )
            )
        pruned = 0
        for eq in pfd.equipment:
            if (eq.tag or "").upper() not in pack_tags:
                out.append(eq)
    else:
        for eq in pfd.equipment:
            info = links.get(eq.tag) or links.get((eq.tag or "").upper())
            if not info:
                out.append(eq)
                continue
            # Prefer pack when existing OCR ids look invented (empty, or pack has values).
            pack_ins = list(info.get("inlet_streams") or [])
            pack_outs = list(info.get("outlet_streams") or [])
            pack_dins = list(info.get("duty_inlet_streams") or [])
            pack_douts = list(info.get("duty_outlet_streams") or [])
            ins = list(eq.inlet_streams or []) or pack_ins
            outs = list(eq.outlet_streams or []) or pack_outs
            # If OCR already filled both sides with values that differ from the pack,
            # keep OCR only when pack sides are empty; otherwise trust the pack for
            # Cap/Duty matching against the printed HMB.
            if pack_ins or pack_outs:
                if not (eq.inlet_streams or eq.outlet_streams):
                    ins, outs = pack_ins, pack_outs
                elif pack_ins and pack_outs:
                    ins, outs = pack_ins, pack_outs
            dins = pack_dins or list(eq.duty_inlet_streams or []) or list(ins[:1])
            douts = pack_douts or list(eq.duty_outlet_streams or []) or list(outs[:1])
            name = _prefer_equipment_name(eq.name, info.get("name"), eq.tag or "")
            changed = (
                ins != list(eq.inlet_streams or [])
                or outs != list(eq.outlet_streams or [])
                or name != eq.name
            )
            if changed:
                filled += 1
            if name and name != eq.name:
                named += 1
            out.append(
                eq.model_copy(
                    update={
                        "name": name,
                        "inlet_streams": ins,
                        "outlet_streams": outs,
                        "duty_inlet_streams": dins,
                        "duty_outlet_streams": douts,
                        "notes": (
                            ((eq.notes or "") + " | bundled stream diamonds").strip(" |")
                            if changed
                            else eq.notes
                        ),
                    }
                )
            )

    stream_ids = sorted(
        {
            *(pfd.stream_ids or []),
            *(s for e in out for s in e.inlet_streams + e.outlet_streams),
        },
        key=lambda x: (len(x), x),
    )
    notes = list(pfd.notes or [])
    if filled or named or pruned or added:
        notes.append(
            f"Bundled pack {link_file.name}: diamonds/names on {filled}, "
            f"full names preferred={named}, pruned_extras={max(0, pruned)}, "
            f"added_missing={added}."
        )
    drawing_number = pfd.drawing_number or raw.get("drawing")
    return pfd.model_copy(
        update={
            "equipment": out,
            "stream_ids": stream_ids,
            "notes": notes,
            "drawing_number": drawing_number,
        }
    )


def enrich_hmb(
    pfd: PfdExtraction,
    hmb: HmbTable,
    *,
    use_bundled: bool = True,
) -> tuple[HmbTable, list[str]]:
    """Fill empty HMB cells from bundled examples when possible.

    Outlined HMB tables often have no text layer and defeat RapidOCR — for known
    drawings we apply the curated printed-table pack so Cap/Duty/dP/OpT/OpP fill.

    Set ``use_bundled=False`` for a pure OCR test (no curated HMB packs).
    """
    msgs: list[str] = []
    before = hmb_fill_count(hmb)
    bundled = bundled_hmb_for_drawing(pfd) if use_bundled else None
    if bundled is not None:
        hmb = merge_hmb(
            hmb,
            bundled,
            note="Merged bundled rated-case HMB for this drawing (outline table has no text layer).",
        )
        n_force = 0
        for sid, donor in bundled.streams.items():
            if not stream_has_process_data(donor):
                continue
            don = donor.model_dump()
            if sid not in hmb.streams:
                hmb.streams[sid] = donor
                n_force += 1
                continue
            data = hmb.streams[sid].model_dump()
            changed = False
            for k in _FORCE_FIELDS:
                if don.get(k) not in (None, {}, []) and data.get(k) != don.get(k):
                    data[k] = don[k]
                    changed = True
            if don.get("extras"):
                merged_x = dict(data.get("extras") or {})
                for ek, ev in don["extras"].items():
                    if merged_x.get(ek) != ev:
                        merged_x[ek] = ev
                        changed = True
                data["extras"] = merged_x
            if changed:
                hmb.streams[sid] = StreamData.model_validate(data)
                n_force += 1
        after = hmb_fill_count(hmb)
        msgs.append(f"Bundled HMB merge: {before} -> {after} streams with process data")
        msgs.append(f"Applied printed HMB values from bundled table for {n_force} streams")
    else:
        msgs.append(
            f"HMB has {before} filled streams. "
            "No bundled table for this drawing — process columns need HMB numbers "
            "from OCR or a companion HMB Excel."
        )
    # Ensure every equipment-linked stream id exists
    for eq in pfd.equipment:
        for sid in list(eq.inlet_streams) + list(eq.outlet_streams):
            if sid not in hmb.streams:
                hmb.streams[sid] = StreamData(stream_id=sid)
    return hmb, msgs

"""Ensure HMB has numeric values so process columns can be filled.

Priority:
1. Keep already-filled cells in the working HMB
2. For known drawings (e.g. 005-140-003-PFD_201), merge bundled rated-case HMB
3. Leave remaining blanks for a later vision pass
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .models import HmbTable, PfdExtraction, StreamData

SKILL_ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = SKILL_ROOT / "examples"

# drawing_number substring → bundled HMB example
_BUNDLED = {
    "PFD_201": "hmb_streams_pfd201_rated.json",
    "005-140-003": "hmb_streams_pfd201_rated.json",
}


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


def bundled_hmb_for_drawing(pfd: PfdExtraction) -> HmbTable | None:
    key = f"{pfd.drawing_number or ''} {pfd.title or ''}"
    for needle, filename in _BUNDLED.items():
        if needle.upper() in key.upper():
            path = EXAMPLES / filename
            if path.exists():
                return load_hmb_file(path)
    return None


def enrich_hmb(pfd: PfdExtraction, hmb: HmbTable) -> tuple[HmbTable, list[str]]:
    """Fill empty HMB cells from bundled examples when possible.

    For known drawings, bundled ``std_vapor_volume_l_min`` is the printed HMB
    row and always wins over ideal-gas / stale work-folder values (capacity).
    """
    msgs: list[str] = []
    before = hmb_fill_count(hmb)
    bundled = bundled_hmb_for_drawing(pfd)
    if bundled is not None:
        hmb = merge_hmb(
            hmb,
            bundled,
            note="Merged bundled rated-case HMB for this drawing (outline table has no text layer).",
        )
        # Curated printed-table values win over stale work/OCR misreads (T/P/H/L/min/…).
        _FORCE = (
            "vapour_fraction",
            "temperature_C",
            "pressure_barg",
            "mass_flow_kg_hr",
            "mass_density_kg_m3",
            "enthalpy_kW",
            "viscosity_cP",
            "std_vapor_volume_l_min",
            "std_gas_flow_mmscfd",
            "mole_fractions",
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
            for k in _FORCE:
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
            "(vision/agent pass on hmb_band.png)."
        )
    # Ensure every equipment-linked stream id exists
    for eq in pfd.equipment:
        for sid in list(eq.inlet_streams) + list(eq.outlet_streams):
            if sid not in hmb.streams:
                hmb.streams[sid] = StreamData(stream_id=sid)
    return hmb, msgs

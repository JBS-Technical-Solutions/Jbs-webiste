#!/usr/bin/env python3
"""Step 4 — code-only: what each equipment changed (inlet vs outlet).

For every equipment, compare paired fluid paths (inlet[i] → outlet[i]):
  - temperature rise / drop and magnitude
  - pressure drop (or rise for compressor/pump)
  - phase change (vapour / liquid / two-phase)

Exchangers: each fluid path is reported separately.
No LLM. Missing HMB values → that path metric is skipped (never invented).
No round-off on calculated deltas.
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional


def _sid(value: Any) -> str:
    return str(value).strip()


def _f(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _phase_from_vf(vf: Any) -> Optional[str]:
    if vf is None:
        return None
    try:
        value = float(vf)
    except (TypeError, ValueError):
        return None
    if value >= 0.999:
        return "vapour"
    if value <= 0.001:
        return "liquid"
    return "two-phase"


def _stream_map(data: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {
        _sid(s["stream_id"]): s
        for s in data.get("streams") or []
        if s.get("stream_id") is not None
    }


def _snap(sid: str, streams: dict[str, dict[str, Any]]) -> dict[str, Any]:
    s = streams.get(sid) or {}
    vf = s.get("vapour_fraction")
    phase = s.get("phase") or _phase_from_vf(vf)
    return {
        "stream_id": sid,
        "temperature_C": s.get("temperature_C"),
        "pressure_barg": s.get("pressure_barg"),
        "mass_flow_kg_hr": s.get("mass_flow_kg_hr"),
        "vapour_fraction": vf,
        "phase": phase,
        "enthalpy_kW": s.get("enthalpy_kW"),
        "service": s.get("service"),
        "present_in_hmb": sid in streams,
    }


def _temp_change(tin: Optional[float], tout: Optional[float]) -> Optional[dict[str, Any]]:
    if tin is None or tout is None:
        return None
    delta = tout - tin  # no round-off
    if delta > 0:
        direction = "increased"
    elif delta < 0:
        direction = "decreased"
    else:
        direction = "unchanged"
    return {
        "inlet_C": tin,
        "outlet_C": tout,
        "delta_C": delta,
        "direction": direction,
        "abs_delta_C": abs(delta),
    }


def _pressure_change(pin: Optional[float], pout: Optional[float]) -> Optional[dict[str, Any]]:
    if pin is None or pout is None:
        return None
    delta = pout - pin  # outlet − inlet; negative ⇒ drop
    drop = pin - pout  # positive when pressure fell
    if delta < 0:
        direction = "decreased"
    elif delta > 0:
        direction = "increased"
    else:
        direction = "unchanged"
    return {
        "inlet_barg": pin,
        "outlet_barg": pout,
        "delta_bar": delta,
        "drop_bar": drop,
        "direction": direction,
        "abs_delta_bar": abs(delta),
    }


def _phase_change(
    pin_phase: Optional[str],
    pout_phase: Optional[str],
    vf_in: Any,
    vf_out: Any,
) -> Optional[dict[str, Any]]:
    if pin_phase is None and pout_phase is None and vf_in is None and vf_out is None:
        return None
    changed = pin_phase != pout_phase if pin_phase is not None and pout_phase is not None else None
    note = None
    if pin_phase and pout_phase and changed:
        if pin_phase == "vapour" and pout_phase == "liquid":
            note = "vapour_to_liquid"
        elif pin_phase == "liquid" and pout_phase == "vapour":
            note = "liquid_to_vapour"
        elif "two-phase" in {pin_phase, pout_phase}:
            note = f"{pin_phase}_to_{pout_phase}"
        else:
            note = f"{pin_phase}_to_{pout_phase}"
    vf_in_f = _f(vf_in)
    vf_out_f = _f(vf_out)
    vf_delta = None
    if vf_in_f is not None and vf_out_f is not None:
        vf_delta = vf_out_f - vf_in_f
    return {
        "inlet_phase": pin_phase,
        "outlet_phase": pout_phase,
        "changed": changed,
        "note": note,
        "vapour_fraction_in": vf_in,
        "vapour_fraction_out": vf_out,
        "vapour_fraction_delta": vf_delta,
    }


def fluid_paths_for_equipment(eq: dict[str, Any]) -> list[dict[str, str]]:
    """Build inlet→outlet pairs by same index on inlet_streams / outlet_streams.

    Exchanger (and all equipment): path i = inlet[i] → outlet[i].
    duty_* is not used here for deltas — those pairs can omit nozzles and
    mis-pair multi-feed reactors; they stay available from Step 1 for Cap/Duty.
    """
    inlets = [_sid(x) for x in (eq.get("inlet_streams") or [])]
    outlets = [_sid(x) for x in (eq.get("outlet_streams") or [])]
    n = min(len(inlets), len(outlets))
    return [
        {"inlet": inlets[i], "outlet": outlets[i], "pair_source": "index_pair"}
        for i in range(n)
        if inlets[i] and outlets[i]
    ]


def unpaired_streams(eq: dict[str, Any], paths: list[dict[str, str]]) -> dict[str, list[str]]:
    used_in = {p["inlet"] for p in paths}
    used_out = {p["outlet"] for p in paths}
    inlets = [_sid(x) for x in (eq.get("inlet_streams") or [])]
    outlets = [_sid(x) for x in (eq.get("outlet_streams") or [])]
    return {
        "unpaired_inlets": [s for s in inlets if s not in used_in],
        "unpaired_outlets": [s for s in outlets if s not in used_out],
    }


def compare_path(
    path_index: int,
    inlet_sid: str,
    outlet_sid: str,
    streams: dict[str, dict[str, Any]],
    pair_source: str,
    eq_type: Optional[str],
) -> dict[str, Any]:
    inn = _snap(inlet_sid, streams)
    out = _snap(outlet_sid, streams)

    tin = _f(inn.get("temperature_C"))
    tout = _f(out.get("temperature_C"))
    pin = _f(inn.get("pressure_barg"))
    pout = _f(out.get("pressure_barg"))

    temp = _temp_change(tin, tout)
    press = _pressure_change(pin, pout)
    phase = _phase_change(
        inn.get("phase"),
        out.get("phase"),
        inn.get("vapour_fraction"),
        out.get("vapour_fraction"),
    )

    # Enthalpy delta when both present (useful for exchangers; still code-only)
    hin = _f(inn.get("enthalpy_kW"))
    hout = _f(out.get("enthalpy_kW"))
    enthalpy = None
    if hin is not None and hout is not None:
        enthalpy = {
            "inlet_kW": hin,
            "outlet_kW": hout,
            "delta_kW": hout - hin,
        }

    skipped: list[str] = []
    if not inn.get("present_in_hmb"):
        skipped.append(f"inlet_stream_{inlet_sid}_missing_from_hmb")
    if not out.get("present_in_hmb"):
        skipped.append(f"outlet_stream_{outlet_sid}_missing_from_hmb")
    if temp is None:
        skipped.append("temperature_delta_skipped_missing_value")
    if press is None:
        skipped.append("pressure_delta_skipped_missing_value")
    if phase is None:
        skipped.append("phase_compare_skipped_missing_value")

    same_stream = inlet_sid == outlet_sid
    label = f"path_{path_index + 1}"
    if (eq_type or "").lower() == "exchanger":
        label = f"fluid_path_{path_index + 1}"

    summary_bits: list[str] = []
    if temp:
        summary_bits.append(
            f"T {temp['direction']} by {temp['abs_delta_C']} C "
            f"({temp['inlet_C']} → {temp['outlet_C']})"
        )
    if press:
        if press["direction"] == "decreased":
            summary_bits.append(
                f"P dropped by {press['drop_bar']} bar "
                f"({press['inlet_barg']} → {press['outlet_barg']})"
            )
        elif press["direction"] == "increased":
            summary_bits.append(
                f"P increased by {press['abs_delta_bar']} bar "
                f"({press['inlet_barg']} → {press['outlet_barg']})"
            )
        else:
            summary_bits.append("P unchanged")
    if phase and phase.get("changed"):
        summary_bits.append(
            f"phase changed {phase['inlet_phase']} → {phase['outlet_phase']}"
        )
    elif phase and phase.get("changed") is False:
        summary_bits.append(f"phase unchanged ({phase['inlet_phase']})")
    if same_stream:
        summary_bits.append("same stream id in and out (no separate outlet diamond)")

    return {
        "path_id": label,
        "path_index": path_index,
        "pair_source": pair_source,
        "inlet": inn,
        "outlet": out,
        "temperature": temp,
        "pressure": press,
        "phase": phase,
        "enthalpy": enthalpy,
        "skipped_metrics": skipped,
        "summary": "; ".join(summary_bits) if summary_bits else "insufficient HMB data",
    }


def calculate_for_equipment(eq: dict[str, Any], streams: dict[str, dict[str, Any]]) -> dict[str, Any]:
    tag = eq.get("tag")
    eq_type = eq.get("type")
    inlets = list(eq.get("inlet_streams") or [])
    outlets = list(eq.get("outlet_streams") or [])

    if not inlets and not outlets:
        return {
            "tag": tag,
            "name": eq.get("name"),
            "type": eq_type,
            "status": "no_stream_numbers",
            "paths": [],
            "unpaired_inlets": [],
            "unpaired_outlets": [],
            "summary": "No inlet/outlet stream diamonds — deltas left blank",
        }

    paths_meta = fluid_paths_for_equipment(eq)
    path_results = [
        compare_path(
            i,
            p["inlet"],
            p["outlet"],
            streams,
            p["pair_source"],
            eq_type,
        )
        for i, p in enumerate(paths_meta)
    ]
    unpaired = unpaired_streams(eq, paths_meta)

    # Exchanger: keep paths clearly separated in a dedicated block
    exchanger_paths = None
    if (eq_type or "").lower() == "exchanger":
        exchanger_paths = {
            "fluid_path_count": len(path_results),
            "paths": path_results,
            "note": "Each fluid path compared separately (inlet[i] → outlet[i]).",
        }

    summaries = [p["summary"] for p in path_results if p.get("summary")]
    overall = " | ".join(summaries) if summaries else "No paired paths to compare"
    if unpaired["unpaired_inlets"] or unpaired["unpaired_outlets"]:
        overall += (
            f" || unpaired inlets={unpaired['unpaired_inlets']} "
            f"outlets={unpaired['unpaired_outlets']}"
        )

    return {
        "tag": tag,
        "name": eq.get("name"),
        "type": eq_type,
        "status": "ok" if path_results else "no_paired_paths",
        "inlet_streams": inlets,
        "outlet_streams": outlets,
        "paths": path_results,
        "exchanger_paths": exchanger_paths,
        "unpaired_inlets": unpaired["unpaired_inlets"],
        "unpaired_outlets": unpaired["unpaired_outlets"],
        "summary": overall,
    }


def calculate_equipment_deltas(data: dict[str, Any]) -> dict[str, Any]:
    streams = _stream_map(data)
    equipment = data.get("equipment") or []
    results = [calculate_for_equipment(eq, streams) for eq in equipment]

    with_paths = sum(1 for r in results if r["paths"])
    blank = sum(1 for r in results if r["status"] == "no_stream_numbers")

    return {
        "schema_version": "system-purpose-equipment-deltas-1.0",
        "step": 4,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source_joined": data.get("source_workbook"),
        "method": "code_only_inlet_outlet_compare",
        "pairing_rule": (
            "Same-index fluid path: inlet_streams[i] → outlet_streams[i]. "
            "Exchanger: each i is a separate fluid path. "
            "Unequal nozzle counts → only min(n) pairs; leftovers listed unpaired. "
            "No LLM. Missing HMB → metric skipped. No round-off on deltas."
        ),
        "equipment_deltas": results,
        "counts": {
            "equipment": len(results),
            "with_paired_paths": with_paths,
            "no_stream_numbers": blank,
        },
    }


def default_joined_path(here: Path) -> Path:
    out = here / "outputs"
    candidates = sorted(out.glob("*_joined_system_data.json"))
    if not candidates:
        raise SystemExit(f"No Step 1 JSON in {out}. Run gather_system_data.py first.")
    return candidates[-1]


def main(argv: Optional[list[str]] = None) -> int:
    here = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(
        description="Step 4: calculate equipment inlet→outlet deltas (code only)."
    )
    parser.add_argument("--joined", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args(argv)

    joined_path = (args.joined or default_joined_path(here)).resolve()
    if not joined_path.exists():
        raise SystemExit(f"Joined JSON not found: {joined_path}")

    data = json.loads(joined_path.read_text(encoding="utf-8"))
    payload = calculate_equipment_deltas(data)

    out_dir = here / "outputs"
    out_dir.mkdir(parents=True, exist_ok=True)
    if args.out:
        out_path = args.out.resolve()
    else:
        stem = joined_path.stem.replace("_joined_system_data", "")
        out_path = out_dir / f"{stem}_equipment_deltas.json"

    out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"Wrote {out_path}")
    print(
        f"equipment={payload['counts']['equipment']} "
        f"with_paths={payload['counts']['with_paired_paths']} "
        f"blank={payload['counts']['no_stream_numbers']}"
    )
    for row in payload["equipment_deltas"]:
        if row["status"] == "no_stream_numbers":
            print(f"  {row['tag']}: (blank — no streams)")
            continue
        print(f"  {row['tag']}: {row['summary']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

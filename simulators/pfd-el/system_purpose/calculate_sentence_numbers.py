#!/usr/bin/env python3
"""Step 10 — calculate numeric facts and inject them into Step 9 sentences.

Computed (code-only, no inventing):
  - total pressure drop (first → last stream on main path)
  - total temperature rise (first → last on main path; also abs rise if cooling)
  - gas flow (MMSCFD) from HMB / KG Nodes when present
  - liquid quantity separated (streams like 15L, or liquid side/product with measured flow)
  - redundancy lines from equipment list

Missing HMB values are skipped / marked unavailable — never invented.
"""

from __future__ import annotations

import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional


def _load(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _f(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _fmt(value: Optional[float], digits: Optional[int] = None) -> str:
    if value is None:
        return "?"
    if digits is None:
        return str(value)  # no round-off on calculated answers
    return f"{value:.{digits}f}"


def resolve_default(out_dir: Path, suffix: str) -> Path:
    cands = sorted(out_dir.glob(f"*_{suffix}.json"))
    if not cands:
        raise SystemExit(f"Missing *_{suffix}.json in {out_dir}")
    return cands[-1]


def main_path_stream_ids(flow: dict[str, Any]) -> list[str]:
    main = flow.get("main_flow_display") or ""
    for p in flow.get("paths") or []:
        if p.get("name") == "main_process" and p.get("display"):
            main = p["display"]
            break
    # keep order, unique consecutive
    ids = re.findall(r"\b(\d{2,4}L?)\b", main, flags=re.I)
    out: list[str] = []
    for sid in ids:
        if not out or out[-1] != sid:
            out.append(sid)
    return out


def load_mmscfd_from_excel(excel_path: Optional[Path]) -> dict[str, float]:
    """Read std_gas_flow_mmscfd from KG Nodes attributes_json."""
    if not excel_path or not excel_path.exists():
        return {}
    try:
        from openpyxl import load_workbook
    except ImportError:
        return {}

    wb = load_workbook(excel_path, data_only=True)
    if "KG Nodes" not in wb.sheetnames:
        return {}
    ws = wb["KG Nodes"]
    out: dict[str, float] = {}
    for row in ws.iter_rows(min_row=2, values_only=True):
        if not row or row[0] is None:
            continue
        node_type = str(row[1]) if len(row) > 1 and row[1] is not None else ""
        if node_type != "Stream":
            continue
        tag = str(row[3]) if len(row) > 3 and row[3] is not None else None
        attrs_raw = row[7] if len(row) > 7 else None
        attrs: dict[str, Any] = {}
        if isinstance(attrs_raw, str) and attrs_raw.strip():
            try:
                attrs = json.loads(attrs_raw)
            except json.JSONDecodeError:
                attrs = {}
        elif isinstance(attrs_raw, dict):
            attrs = attrs_raw
        mm = _f(attrs.get("std_gas_flow_mmscfd"))
        sid = tag or str(row[0]).split(":")[-1]
        if mm is not None and sid:
            out[str(sid)] = mm
    return out


def load_mmscfd_from_hmb(hmb_path: Optional[Path]) -> dict[str, float]:
    if not hmb_path or not hmb_path.exists():
        return {}
    data = _load(hmb_path)
    streams = data.get("streams") or {}
    out: dict[str, float] = {}
    if isinstance(streams, dict):
        items = streams.items()
    else:
        items = ((s.get("stream_id"), s) for s in streams if isinstance(s, dict))
    for sid, s in items:
        if sid is None or not isinstance(s, dict):
            continue
        mm = _f(s.get("std_gas_flow_mmscfd"))
        if mm is not None:
            out[str(sid)] = mm
    return out


def stream_index(joined: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {
        str(s["stream_id"]): s
        for s in (joined.get("streams") or [])
        if s.get("stream_id") is not None
    }


def compute_numbers(
    *,
    flow: dict[str, Any],
    joined: dict[str, Any],
    mmscfd_map: dict[str, float],
) -> dict[str, Any]:
    streams = stream_index(joined)
    path_ids = main_path_stream_ids(flow)
    first_id = path_ids[0] if path_ids else None
    last_id = path_ids[-1] if path_ids else None
    first = streams.get(first_id or "") if first_id else None
    last = streams.get(last_id or "") if last_id else None

    p_in = _f((first or {}).get("pressure_barg"))
    p_out = _f((last or {}).get("pressure_barg"))
    t_in = _f((first or {}).get("temperature_C"))
    t_out = _f((last or {}).get("temperature_C"))

    total_pressure_drop_bar = None
    if p_in is not None and p_out is not None:
        total_pressure_drop_bar = p_in - p_out  # positive when pressure falls

    total_temperature_rise_C = None
    if t_in is not None and t_out is not None:
        total_temperature_rise_C = t_out - t_in  # may be negative (net cool)

    # Gas flow MMSCFD: prefer primary feed on main path if vapour
    side_ids = {str(s.get("stream_id")) for s in (flow.get("side_streams") or [])}
    gas_flow_candidates: list[dict[str, Any]] = []
    for sid in path_ids:
        s = streams.get(sid) or {}
        mm = mmscfd_map.get(sid)
        if mm is None:
            mm = _f(s.get("std_gas_flow_mmscfd"))
        if mm is None:
            continue
        phase = s.get("phase")
        vf = _f(s.get("vapour_fraction"))
        is_gas = phase == "vapour" or (vf is not None and vf >= 0.999)
        gas_flow_candidates.append(
            {
                "stream_id": sid,
                "std_gas_flow_mmscfd": mm,
                "is_gas": is_gas,
                "on_main_path": True,
                "is_side": sid in side_ids,
            }
        )
    # also any feed streams with mmscfd from HMB
    for s in flow.get("feed_streams") or []:
        sid = str(s.get("stream_id"))
        if sid in {c["stream_id"] for c in gas_flow_candidates}:
            continue
        mm = mmscfd_map.get(sid)
        if mm is None:
            mm = _f(s.get("std_gas_flow_mmscfd"))
        if mm is None:
            mm = _f((streams.get(sid) or {}).get("std_gas_flow_mmscfd"))
        if mm is None:
            continue
        gas_flow_candidates.append(
            {
                "stream_id": sid,
                "std_gas_flow_mmscfd": mm,
                "is_gas": (s.get("phase") == "vapour"),
                "on_main_path": False,
                "is_side": sid in side_ids,
            }
        )

    primary_gas = None
    for c in gas_flow_candidates:
        if c["on_main_path"] and c["is_gas"] and not c["is_side"]:
            primary_gas = c
            break
    if primary_gas is None:
        for c in gas_flow_candidates:
            if c["is_gas"]:
                primary_gas = c
                break

    # Redundancy from equipment
    redundancy = []
    for eq in joined.get("equipment") or []:
        if eq.get("redundancy"):
            redundancy.append({"tag": eq.get("tag"), "redundancy": eq.get("redundancy")})

    # Prefer HMB std_gas_flow already on joined streams when mmscfd_map missed a stream
    gas_mmscfd = (primary_gas or {}).get("std_gas_flow_mmscfd")
    gas_sid = (primary_gas or {}).get("stream_id")
    if gas_mmscfd is None:
        for sid in path_ids:
            mm = _f((streams.get(sid) or {}).get("std_gas_flow_mmscfd"))
            if mm is not None:
                gas_mmscfd = mm
                gas_sid = sid
                break

    return {
        "main_path_stream_ids": path_ids,
        "first_stream": first_id,
        "last_stream": last_id,
        "total_pressure_drop_bar": total_pressure_drop_bar,
        "pressure_in_barg": p_in,
        "pressure_out_barg": p_out,
        "total_temperature_rise_C": total_temperature_rise_C,
        "temperature_in_C": t_in,
        "temperature_out_C": t_out,
        "gas_flow_mmscfd": gas_mmscfd,
        "gas_flow_stream_id": gas_sid,
        "gas_flow_candidates": gas_flow_candidates,
        "redundancy": redundancy,
        "source": "HMB stream P/T/flow on main path (first→last)",
        "unavailable": [
            name
            for name, val in (
                ("total_pressure_drop_bar", total_pressure_drop_bar),
                ("total_temperature_rise_C", total_temperature_rise_C),
                ("gas_flow_mmscfd", gas_mmscfd),
            )
            if val is None
        ],
    }


def _tmpl_map(templates_doc: Optional[dict[str, Any]]) -> dict[str, str]:
    return dict((templates_doc or {}).get("sentences") or {})


def _safe_fmt(template: str, **kwargs: Any) -> str:
    class _Safe(dict):
        def __missing__(self, key: str) -> str:
            return "?"

    try:
        return template.format_map(_Safe({k: ("?" if v is None else v) for k, v in kwargs.items()}))
    except Exception:  # noqa: BLE001
        return template


def build_number_sentences(
    numbers: dict[str, Any],
    *,
    templates_doc: Optional[dict[str, Any]] = None,
) -> list[str]:
    t = _tmpl_map(templates_doc)
    sentences: list[str] = []
    if numbers.get("total_pressure_drop_bar") is not None:
        drop = numbers["total_pressure_drop_bar"]
        key = "pressure_drop" if drop >= 0 else "pressure_rise"
        tmpl = t.get(key) or (
            "Total pressure drop stream {first_stream} se {last_stream} tak "
            "{abs_drop} bar ({pressure_in_barg} → {pressure_out_barg} barg)."
        )
        sentences.append(
            _safe_fmt(
                tmpl,
                first_stream=numbers.get("first_stream"),
                last_stream=numbers.get("last_stream"),
                abs_drop=_fmt(abs(drop)),
                pressure_in_barg=_fmt(numbers.get("pressure_in_barg")),
                pressure_out_barg=_fmt(numbers.get("pressure_out_barg")),
            )
        )
    else:
        sentences.append(
            t.get("pressure_unavailable")
            or "Total pressure drop: Not Available in PFD Data "
            "(first/last stream pressures missing)."
        )

    if numbers.get("total_temperature_rise_C") is not None:
        rise = numbers["total_temperature_rise_C"]
        key = "temperature_rise" if rise >= 0 else "temperature_cool"
        tmpl = t.get(key) or (
            "Total temperature rise stream {first_stream} se {last_stream} tak "
            "{rise} °C ({temperature_in_C} → {temperature_out_C} °C)."
        )
        sentences.append(
            _safe_fmt(
                tmpl,
                first_stream=numbers.get("first_stream"),
                last_stream=numbers.get("last_stream"),
                rise=_fmt(rise),
                temperature_in_C=_fmt(numbers.get("temperature_in_C")),
                temperature_out_C=_fmt(numbers.get("temperature_out_C")),
            )
        )
    else:
        sentences.append(
            t.get("temperature_unavailable")
            or "Total temperature rise: Not Available in PFD Data "
            "(first/last stream temperatures missing)."
        )

    if numbers.get("gas_flow_mmscfd") is not None:
        tmpl = t.get("gas_flow") or "Gas flow {gas_flow_mmscfd} MMSCFD (stream {gas_flow_stream_id})."
        sentences.append(
            _safe_fmt(
                tmpl,
                gas_flow_mmscfd=_fmt(numbers["gas_flow_mmscfd"]),
                gas_flow_stream_id=numbers.get("gas_flow_stream_id"),
            )
        )
    else:
        sentences.append(
            t.get("gas_flow_unavailable")
            or "Gas flow (MMSCFD): Not Available in PFD Data "
            "(std_gas_flow_mmscfd missing on linked streams)."
        )

    red_tmpl = t.get("redundancy_item") or "Redundancy: {tag} {redundancy}."
    for r in numbers.get("redundancy") or []:
        sentences.append(
            _safe_fmt(red_tmpl, tag=r.get("tag"), redundancy=r.get("redundancy"))
        )
    if not numbers.get("redundancy"):
        sentences.append(t.get("redundancy_none") or "Redundancy: none listed on equipment.")

    return sentences


def inject_into_sentences(
    filled: dict[str, Any],
    number_sentences: list[str],
    numbers: dict[str, Any],
    *,
    templates_doc: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    # Overall purpose + process summary stay qualitative (no measured figures).
    # Numeric facts belong only in calculated_number_sentences / inputs / outputs.
    overall = filled.get("overall_purpose") or ""
    process = filled.get("process_summary") or ""
    _ = templates_doc  # retained for API compatibility
    return {
        **filled,
        "overall_purpose": overall,
        "overall_purpose_without_numbers": overall,
        "process_summary": process,
        "calculated_number_sentences": number_sentences,
        "calculated_numbers": numbers,
        "step": 10,
        "schema_version": "system-purpose-sentences-with-numbers-1.1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


def find_hmb_near_excel(excel_path: Optional[Path]) -> Optional[Path]:
    if not excel_path:
        return None
    # common project locations
    here = Path(__file__).resolve().parent.parent
    candidates = [
        here / "work" / "PFD-2" / "extract" / "hmb_streams.json",
        here / "work" / "pfd-2" / "extract" / "hmb_streams.json",
    ]
    for c in candidates:
        if c.exists():
            return c
    return None


def main(argv: Optional[list[str]] = None) -> int:
    here = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(
        description="Step 10: calculate numbers and inject into sentences."
    )
    parser.add_argument("--joined", type=Path, default=None)
    parser.add_argument("--flow", type=Path, default=None)
    parser.add_argument("--filled", type=Path, default=None, help="Step 9 filled_sentences.json")
    parser.add_argument("--excel", type=Path, default=None)
    parser.add_argument("--hmb", type=Path, default=None, help="Optional hmb_streams.json")
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args(argv)

    out_dir = here / "outputs"
    joined_path = (args.joined or resolve_default(out_dir, "joined_system_data")).resolve()
    flow_path = (args.flow or resolve_default(out_dir, "flow_order")).resolve()
    filled_path = (args.filled or resolve_default(out_dir, "filled_sentences")).resolve()

    joined = _load(joined_path)
    flow = _load(flow_path)
    filled = _load(filled_path)

    excel = args.excel
    if excel is None and joined.get("source_workbook"):
        excel = Path(joined["source_workbook"])
    excel_path = Path(excel) if excel else None

    hmb_path = args.hmb
    if hmb_path is None:
        hmb_path = find_hmb_near_excel(excel_path)
    else:
        hmb_path = Path(hmb_path)

    mmscfd = {}
    mmscfd.update(load_mmscfd_from_hmb(hmb_path))
    mmscfd.update(load_mmscfd_from_excel(excel_path))  # excel wins if both

    from load_config import load_config

    number_templates = load_config("number_sentence_templates")
    numbers = compute_numbers(flow=flow, joined=joined, mmscfd_map=mmscfd)
    number_sentences = build_number_sentences(numbers, templates_doc=number_templates)
    payload = inject_into_sentences(
        filled, number_sentences, numbers, templates_doc=number_templates
    )
    payload["sources"] = {
        "joined": str(joined_path),
        "flow": str(flow_path),
        "filled": str(filled_path),
        "excel": str(excel_path) if excel_path else None,
        "hmb": str(hmb_path) if hmb_path else None,
    }

    stem = joined_path.stem.replace("_joined_system_data", "")
    out_path = (args.out or (out_dir / f"{stem}_sentences_with_numbers.json")).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"Wrote {out_path}")
    print(
        f"dP={numbers.get('total_pressure_drop_bar')} bar  "
        f"dT={numbers.get('total_temperature_rise_C')} °C  "
        f"gas={numbers.get('gas_flow_mmscfd')} MMSCFD  "
        f"redundancy={len(numbers.get('redundancy') or [])}"
    )
    print("number sentences:")
    for s in number_sentences:
        print(f"  - {s}")
    print("overall:")
    print(payload.get("overall_purpose"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

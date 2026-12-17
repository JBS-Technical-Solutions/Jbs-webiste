#!/usr/bin/env python3
"""Step 1 — join Equip List + KG Nodes + KG Relationships into one dataset.

Reads an Equipment List workbook that already has:
  - Equip List
  - KG Nodes
  - KG Relationships

Produces a single JSON with:
  - equipment (tag, name, type, inlet/outlet streams, notes, redundancy)
  - streams (temperature, pressure, flow, phase / vapour fraction)
  - connections (equipment ↔ stream edges)

Nothing is invented — only values present on those sheets are kept.
"""

from __future__ import annotations

import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from openpyxl import load_workbook

SHEET_EQUIP = "Equip List"
SHEET_NODES = "KG Nodes"
SHEET_RELS = "KG Relationships"

# Equip List template: header row 9, data from row 10 (1-based)
EQUIP_HEADER_ROW = 9
EQUIP_DATA_START = 10
# Base map before optional ``PFD Number`` column at B
_EQUIP_COLS_BASE = {
    "sr_no": 1,  # A — Sr. No. (template_1)
    "equipment_type": 2,  # B
    "equipment_modifier": 3,  # C
    "dash": 4,  # D
    "system": 5,  # E
    "number": 6,  # F
    "redundancy": 8,  # H
    "description": 9,  # I
    "type_name": 10,  # J
    "comments": 30,  # AD
}
# Backward-compatible alias (pre-PFD-Number layout)
EQUIP_COLS = dict(_EQUIP_COLS_BASE)


def _equip_cols_for_sheet(ws) -> dict[str, int]:
    """Resolve Equip List columns; shift right when ``PFD Number`` is at B."""
    header = ws.cell(EQUIP_HEADER_ROW, 2).value
    if isinstance(header, str) and header.strip().lower() == "pfd number":
        shifted = {
            key: (col + 1 if col >= 2 else col) for key, col in _EQUIP_COLS_BASE.items()
        }
        shifted["pfd_number"] = 2
        return shifted
    return dict(_EQUIP_COLS_BASE)

CONNECTION_TYPES = {"HAS_INLET", "HAS_OUTLET", "FEEDS"}

LB_HR_TO_KG_HR = 0.45359237


def _f(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _F_to_C(t_f: Optional[float]) -> Optional[float]:
    if t_f is None:
        return None
    return (t_f - 32.0) * 5.0 / 9.0


def _psig_to_barg(p_psig: Optional[float]) -> Optional[float]:
    if p_psig is None:
        return None
    return p_psig * 0.0689475729


def stream_props_from_hmb_attrs(attrs: dict[str, Any]) -> dict[str, Any]:
    """Take P / T / flow from on-sheet HMB fields (SI preferred, else °F/psig/lb/hr)."""
    temperature_C = _f(attrs.get("temperature_C"))
    if temperature_C is None:
        temperature_C = _F_to_C(_f(attrs.get("temperature_F")))

    pressure_barg = _f(attrs.get("pressure_barg"))
    if pressure_barg is None:
        pressure_barg = _psig_to_barg(_f(attrs.get("pressure_psig")))

    mass_flow_kg_hr = _f(attrs.get("mass_flow_kg_hr"))
    if mass_flow_kg_hr is None:
        lb = _f(attrs.get("mass_flow_lb_hr"))
        if lb is not None:
            mass_flow_kg_hr = lb * LB_HR_TO_KG_HR

    return {
        "temperature_C": temperature_C,
        "pressure_barg": pressure_barg,
        "mass_flow_kg_hr": mass_flow_kg_hr,
        "vapour_fraction": _f(attrs.get("vapour_fraction")),
        "std_gas_flow_mmscfd": _f(attrs.get("std_gas_flow_mmscfd")),
        "std_vapor_volume_l_min": _f(attrs.get("std_vapor_volume_l_min")),
        "enthalpy_kW": _f(attrs.get("enthalpy_kW")),
        "service": attrs.get("service"),
        "hmb_source_units": (
            "SI"
            if attrs.get("temperature_C") is not None or attrs.get("pressure_barg") is not None
            else "US_customary_converted"
            if attrs.get("temperature_F") is not None or attrs.get("pressure_psig") is not None
            else None
        ),
    }


def _cell(ws, row: int, col: int) -> Any:
    return ws.cell(row=row, column=col).value


def _as_str(value: Any) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _parse_json(raw: Any) -> dict[str, Any]:
    if raw is None or raw == "":
        return {}
    if isinstance(raw, dict):
        return raw
    try:
        data = json.loads(str(raw))
    except (TypeError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _stream_id_from_node_id(node_id: str) -> str:
    if node_id.startswith("STREAM:"):
        return node_id.split(":", 1)[1]
    return node_id


def _build_tag_from_equip_row(
    ws, row: int, cols: Optional[dict[str, int]] = None
) -> Optional[str]:
    """Rebuild API-14C style tag from Equip List type/system/number columns."""
    cols = cols or EQUIP_COLS
    et = _as_str(_cell(ws, row, cols["equipment_type"])) or ""
    mod = _as_str(_cell(ws, row, cols["equipment_modifier"])) or ""
    dash = _as_str(_cell(ws, row, cols["dash"])) or "-"
    system = _as_str(_cell(ws, row, cols["system"])) or ""
    number = _as_str(_cell(ws, row, cols["number"])) or ""
    if not (et or mod or system or number):
        return None
    # Sample tags look like E-20101 or E-20101A/B — number may already include suffix
    left = f"{et}{mod}".strip()
    right = f"{system}{number}".strip()
    if not left and not right:
        return None
    if dash not in {"-", "–", "—"}:
        dash = "-"
    return f"{left}{dash}{right}" if left and right else (left or right)


def _normalize_tag_key(tag: Optional[str]) -> str:
    if not tag:
        return ""
    return re.sub(r"\s+", "", tag.strip().upper())


def read_equip_list(ws) -> dict[str, dict[str, Any]]:
    """Index Equip List rows by normalized tag."""
    cols = _equip_cols_for_sheet(ws)
    by_tag: dict[str, dict[str, Any]] = {}
    max_row = ws.max_row or EQUIP_DATA_START
    for row in range(EQUIP_DATA_START, max_row + 1):
        tag = _build_tag_from_equip_row(ws, row, cols)
        if not tag:
            continue
        entry = {
            "tag": tag,
            "name": _as_str(_cell(ws, row, cols["description"])),
            "type": _as_str(_cell(ws, row, cols["type_name"])),
            "equipment_type_letter": _as_str(_cell(ws, row, cols["equipment_type"])),
            "equipment_modifier": _as_str(_cell(ws, row, cols["equipment_modifier"])),
            "redundancy": _as_str(_cell(ws, row, cols["redundancy"])),
            "notes": _as_str(_cell(ws, row, cols["comments"])),
            "source": "Equip List",
        }
        by_tag[_normalize_tag_key(tag)] = entry
    return by_tag


def read_kg_nodes(ws) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """Return equipment rows, stream rows, and raw node map by id."""
    rows = list(ws.iter_rows(min_row=2, values_only=True))
    equipment: list[dict[str, Any]] = []
    streams: list[dict[str, Any]] = []
    by_id: dict[str, dict[str, Any]] = {}

    for row in rows:
        if not row or row[0] is None:
            continue
        node_id = str(row[0])
        node_type = _as_str(row[1]) if len(row) > 1 else None
        tag = _as_str(row[3]) if len(row) > 3 else None
        kind = _as_str(row[4]) if len(row) > 4 else None
        name = _as_str(row[5]) if len(row) > 5 else None
        attrs = _parse_json(row[7] if len(row) > 7 else None)

        by_id[node_id] = {
            "id": node_id,
            "type": node_type,
            "tag": tag,
            "kind": kind,
            "name": name,
            "attributes": attrs,
        }

        if node_type == "Equipment":
            equipment.append(
                {
                    "id": node_id,
                    "tag": tag or node_id,
                    "name": name,
                    "type": kind,
                    "inlet_streams": list(attrs.get("inlet_streams") or []),
                    "outlet_streams": list(attrs.get("outlet_streams") or []),
                    "duty_inlet_streams": list(attrs.get("duty_inlet_streams") or []),
                    "duty_outlet_streams": list(attrs.get("duty_outlet_streams") or []),
                    "notes": attrs.get("notes"),
                    "redundancy": attrs.get("redundancy"),
                    "parent_package": attrs.get("parent_package"),
                    "source": "KG Nodes",
                }
            )
        elif node_type == "Stream":
            stream_id = tag or _stream_id_from_node_id(node_id)
            hmb = stream_props_from_hmb_attrs(attrs if isinstance(attrs, dict) else {})
            streams.append(
                {
                    "id": node_id,
                    "stream_id": str(stream_id),
                    "temperature_C": hmb["temperature_C"],
                    "pressure_barg": hmb["pressure_barg"],
                    "mass_flow_kg_hr": hmb["mass_flow_kg_hr"],
                    "vapour_fraction": hmb["vapour_fraction"],
                    "phase": _phase_from_vapour_fraction(hmb["vapour_fraction"]),
                    "enthalpy_kW": hmb["enthalpy_kW"],
                    "std_gas_flow_mmscfd": hmb["std_gas_flow_mmscfd"],
                    "std_vapor_volume_l_min": hmb["std_vapor_volume_l_min"],
                    "service": hmb["service"],
                    "hmb_source_units": hmb["hmb_source_units"],
                    "source": "HMB via KG Nodes",
                }
            )

    return equipment, streams, by_id


def _phase_from_vapour_fraction(vf: Any) -> Optional[str]:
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


def read_kg_relationships(ws) -> list[dict[str, Any]]:
    connections: list[dict[str, Any]] = []
    for row in ws.iter_rows(min_row=2, values_only=True):
        if not row or row[0] is None:
            continue
        rel_type = _as_str(row[1]) if len(row) > 1 else None
        if rel_type not in CONNECTION_TYPES:
            continue
        source = _as_str(row[2]) if len(row) > 2 else None
        target = _as_str(row[3]) if len(row) > 3 else None
        via = _as_str(row[6]) if len(row) > 6 else None
        attrs = _parse_json(row[7] if len(row) > 7 else None)
        stream_id = via or attrs.get("stream_id") or attrs.get("via_stream")
        if stream_id is None and target and target.startswith("STREAM:"):
            stream_id = _stream_id_from_node_id(target)
        connections.append(
            {
                "id": str(row[0]),
                "type": rel_type,
                "source": source,
                "target": target,
                "stream_id": str(stream_id) if stream_id is not None else None,
                "derived": bool(row[4]) if len(row) > 4 and row[4] is not None else False,
                "source_sheet": "KG Relationships",
            }
        )
    return connections


def merge_equipment(
    kg_equipment: list[dict[str, Any]],
    equip_list: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """Prefer KG connectivity; fill gaps from Equip List."""
    merged: list[dict[str, Any]] = []
    seen: set[str] = set()

    for eq in kg_equipment:
        key = _normalize_tag_key(eq.get("tag"))
        el = equip_list.get(key, {})
        seen.add(key)
        merged.append(
            {
                "tag": eq.get("tag"),
                "name": eq.get("name") or el.get("name"),
                "type": eq.get("type") or el.get("type"),
                "inlet_streams": list(eq.get("inlet_streams") or []),
                "outlet_streams": list(eq.get("outlet_streams") or []),
                "duty_inlet_streams": list(eq.get("duty_inlet_streams") or []),
                "duty_outlet_streams": list(eq.get("duty_outlet_streams") or []),
                "notes": eq.get("notes") if eq.get("notes") not in (None, "") else el.get("notes"),
                "redundancy": eq.get("redundancy")
                if eq.get("redundancy") not in (None, "")
                else el.get("redundancy"),
                "sources": sorted(
                    {s for s in [eq.get("source"), el.get("source") if el else None] if s}
                ),
            }
        )

    # Equip List-only rows (no KG node) — keep, but streams stay empty (never invent)
    for key, el in equip_list.items():
        if key in seen:
            continue
        merged.append(
            {
                "tag": el.get("tag"),
                "name": el.get("name"),
                "type": el.get("type"),
                "inlet_streams": [],
                "outlet_streams": [],
                "notes": el.get("notes"),
                "redundancy": el.get("redundancy"),
                "sources": ["Equip List"],
            }
        )

    merged.sort(key=lambda r: str(r.get("tag") or ""))
    return merged


def _looks_like_equip_list_sheet(ws) -> bool:
    """True when row 9 has Equip List headers (single- or multi-page workbook)."""
    for col in range(1, 12):
        val = ws.cell(EQUIP_HEADER_ROW, col).value
        if not isinstance(val, str):
            continue
        low = val.strip().lower()
        if low in {"sr. no.", "sr no", "equipment type", "pfd number", "description"}:
            return True
    return False


def find_equip_list_sheets(wb) -> list[str]:
    """Resolve Equip List sheet(s).

    Single-page jobs use ``Equip List``. Multi-page jobs rename that sheet to
    ``Page N`` / ``A101 Equip List`` etc. — gather every sheet that still has
    the Equip List header layout (empty companion pages contribute 0 rows).
    """
    names = list(wb.sheetnames)
    if SHEET_EQUIP in names:
        return [SHEET_EQUIP]

    preferred = [
        n
        for n in names
        if n.strip().lower() == "equip list"
        or n.strip().lower().endswith("equip list")
        or "equip list" in n.strip().lower()
    ]
    if preferred:
        return preferred

    skip = {
        SHEET_NODES.lower(),
        SHEET_RELS.lower(),
        "kg summary",
        "kg issues",
        "equipment purpose",
        "stream description",
        "component description",
        "system purpose",
    }
    found: list[str] = []
    for name in names:
        if name.strip().lower() in skip:
            continue
        if name.strip().lower().startswith("kg "):
            continue
        try:
            if _looks_like_equip_list_sheet(wb[name]):
                found.append(name)
        except Exception:  # noqa: BLE001
            continue
    return found


def gather_from_workbook(excel_path: Path) -> dict[str, Any]:
    wb = load_workbook(excel_path, data_only=True)
    equip_sheets = find_equip_list_sheets(wb)
    missing = [s for s in (SHEET_NODES, SHEET_RELS) if s not in wb.sheetnames]
    if not equip_sheets:
        missing = ["Equip List (or multipage Equip List sheets)", *missing]
    if missing:
        raise SystemExit(
            f"Workbook missing required sheet(s) {missing}. Found: {wb.sheetnames}"
        )

    equip_list: dict[str, dict[str, Any]] = {}
    for sheet_name in equip_sheets:
        part = read_equip_list(wb[sheet_name])
        for key, entry in part.items():
            # Keep first occurrence; later pages may repeat tags across areas
            if key not in equip_list:
                tagged = dict(entry)
                tagged["source"] = f"Equip List:{sheet_name}"
                equip_list[key] = tagged

    kg_equipment, streams, _nodes = read_kg_nodes(wb[SHEET_NODES])
    connections = read_kg_relationships(wb[SHEET_RELS])
    equipment = merge_equipment(kg_equipment, equip_list)

    return {
        "schema_version": "system-purpose-gather-1.0",
        "step": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source_workbook": str(excel_path.resolve()),
        "equip_list_sheets": equip_sheets,
        "counts": {
            "equipment": len(equipment),
            "streams": len(streams),
            "connections": len(connections),
            "equip_list_rows": len(equip_list),
            "kg_equipment_nodes": len(kg_equipment),
        },
        "equipment": equipment,
        "streams": streams,
        "connections": connections,
    }


def default_output_path(excel_path: Path, out_dir: Path) -> Path:
    stem = excel_path.stem.replace(" ", "_")
    return out_dir / f"{stem}_joined_system_data.json"


def main(argv: Optional[list[str]] = None) -> int:
    here = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(
        description="Step 1: join Equip List + KG Nodes + KG Relationships."
    )
    parser.add_argument(
        "--excel",
        type=Path,
        required=True,
        help="Equipment List workbook with Equip List / KG Nodes / KG Relationships",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Output JSON path (default: system purpose/outputs/<name>_joined_system_data.json)",
    )
    args = parser.parse_args(argv)

    excel_path = args.excel.resolve()
    if not excel_path.exists():
        raise SystemExit(f"Excel not found: {excel_path}")

    out_dir = here / "outputs"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = args.out.resolve() if args.out else default_output_path(excel_path, out_dir)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    payload = gather_from_workbook(excel_path)
    out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    c = payload["counts"]
    print(f"Wrote {out_path}")
    print(
        f"equipment={c['equipment']} streams={c['streams']} "
        f"connections={c['connections']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

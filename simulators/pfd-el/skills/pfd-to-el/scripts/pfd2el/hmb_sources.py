"""HMB (heat & material balance) source resolution — rule 4.

Stream data may come from:
  1. The same PFD drawing page (on-sheet HMB table / OCR)
  2. Another page of the same PDF
  3. An external Excel workbook

Equipment-list Cap / Duty / dP / Op–Des / Motor are filled only from the
**inlet and outlet stream** numbers linked on that equipment (existing rules).
This module only assembles the HMB lookup table; it never invents stream IDs.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Iterable, Optional, Sequence

from openpyxl import load_workbook

from .hmb_fill import hmb_fill_count, merge_hmb, stream_has_process_data
from .models import HmbTable, PfdExtraction, StreamData

# Excel / table property label → StreamData field
_PROP_ALIASES: dict[str, str] = {
    "vapour_fraction": "vapour_fraction",
    "vapor_fraction": "vapour_fraction",
    "vapour fraction": "vapour_fraction",
    "temperature_c": "temperature_C",
    "temp_c": "temperature_C",
    "t_c": "temperature_C",
    "temperature (c)": "temperature_C",
    "temperature c": "temperature_C",
    "temperature_f": "temperature_F",
    "temp_f": "temperature_F",
    "temperature (f)": "temperature_F",
    "temperature f": "temperature_F",
    "pressure_barg": "pressure_barg",
    "p_barg": "pressure_barg",
    "pressure (barg)": "pressure_barg",
    "pressure barg": "pressure_barg",
    "pressure_psig": "pressure_psig",
    "p_psig": "pressure_psig",
    "pressure (psig)": "pressure_psig",
    "pressure psig": "pressure_psig",
    "mass_flow_kg_hr": "mass_flow_kg_hr",
    "mass flow kg/hr": "mass_flow_kg_hr",
    "mass flow (kg/hr)": "mass_flow_kg_hr",
    "mass_flow_lb_hr": "mass_flow_lb_hr",
    "mass flow lb/hr": "mass_flow_lb_hr",
    "enthalpy_kw": "enthalpy_kW",
    "enthalpy (kw)": "enthalpy_kW",
    "enthalpy kw": "enthalpy_kW",
    "enthalpy_btu_hr": "enthalpy_Btu_hr",
    "enthalpy (btu/hr)": "enthalpy_Btu_hr",
    "mass_density_kg_m3": "mass_density_kg_m3",
    "density kg/m3": "mass_density_kg_m3",
    "mass_density_lb_ft3": "mass_density_lb_ft3",
    "volumetric_flow_m3_hr": "volumetric_flow_m3_hr",
    "volume flow m3/h": "volumetric_flow_m3_hr",
    "volumetric flow m3/h": "volumetric_flow_m3_hr",
    "volumetric flow (m3/h)": "volumetric_flow_m3_hr",
    "std_vapor_volume_l_min": "std_vapor_volume_l_min",
    "standard vapor volume": "std_vapor_volume_l_min",
    "standard vapor volume flow": "std_vapor_volume_l_min",
    "std vapor volume l/min": "std_vapor_volume_l_min",
    "std_gas_flow_mmscfd": "std_gas_flow_mmscfd",
    "mmscfd": "std_gas_flow_mmscfd",
    "std gas flow": "std_gas_flow_mmscfd",
    "molar_flow_lbmol_hr": "molar_flow_lbmol_hr",
}


def _norm_header(val: Any) -> str:
    s = str(val or "").strip().lower()
    s = re.sub(r"\s+", " ", s)
    return s


def _to_float(val: Any) -> float | None:
    if val is None or val == "":
        return None
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip().replace(",", "")
    if not s or s.lower() in {"n/a", "na", "-", "null", "none"}:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _stream_id_cell(val: Any) -> str | None:
    if val is None or val == "":
        return None
    if isinstance(val, float) and val.is_integer():
        return str(int(val))
    s = str(val).strip()
    if re.fullmatch(r"\d+(\.\d+)?", s):
        if "." in s:
            f = float(s)
            if f.is_integer():
                return str(int(f))
        return s.rstrip("0").rstrip(".") if "." in s else s
    # Allow 15L / 15V style
    if re.fullmatch(r"\d+[A-Za-z]?", s):
        return s.upper() if s[-1:].isalpha() else s
    return None


def equipment_stream_ids(pfd: PfdExtraction) -> set[str]:
    ids: set[str] = set(pfd.stream_ids or [])
    for eq in pfd.equipment:
        ids.update(eq.inlet_streams or [])
        ids.update(eq.outlet_streams or [])
        ids.update(eq.duty_inlet_streams or [])
        ids.update(eq.duty_outlet_streams or [])
    return {str(i) for i in ids if i is not None and str(i).strip()}


def missing_process_stream_ids(hmb: HmbTable, needed: Iterable[str]) -> set[str]:
    out: set[str] = set()
    for sid in needed:
        s = hmb.streams.get(str(sid))
        if s is None or not stream_has_process_data(s):
            out.add(str(sid))
    return out


def subset_hmb(hmb: HmbTable, stream_ids: Iterable[str]) -> HmbTable:
    ids = {str(s) for s in stream_ids}
    streams = {sid: hmb.streams[sid] for sid in ids if sid in hmb.streams}
    return HmbTable(
        schema_version=hmb.schema_version,
        unit_system=hmb.unit_system,
        streams=streams,
        notes=list(hmb.notes or []),
    )


def find_hmb_excel_files(work: Path, explicit: Path | None = None) -> list[Path]:
    """Locate HMB Excel workbooks under the work folder (rule 4 source 3)."""
    if explicit is not None:
        p = Path(explicit)
        return [p] if p.exists() else []
    work = Path(work)
    candidates: list[Path] = []
    for folder in (work, work / "extract", work / "hmb"):
        if not folder.exists():
            continue
        for pat in ("*hmb*.xlsx", "*HMB*.xlsx", "*heat*material*.xlsx", "*stream*data*.xlsx"):
            candidates.extend(sorted(folder.glob(pat)))
    # de-dupe preserving order
    seen: set[str] = set()
    out: list[Path] = []
    for c in candidates:
        key = str(c.resolve()).lower()
        if key in seen or c.name.startswith("~$"):
            continue
        seen.add(key)
        out.append(c)
    return out


def _map_prop(label: str) -> str | None:
    key = _norm_header(label)
    if key in _PROP_ALIASES:
        return _PROP_ALIASES[key]
    # loose contains
    for alias, field in _PROP_ALIASES.items():
        if alias in key or key in alias:
            return field
    return None


def _load_hmb_excel_tall(ws) -> HmbTable | None:
    """Rows = streams; columns include Stream ID + property headers."""
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        return None
    header = [_norm_header(c) for c in rows[0]]
    # Find stream-id column
    sid_col = None
    for i, h in enumerate(header):
        if h in {"stream", "stream id", "stream_id", "stream no", "stream number", "sid"}:
            sid_col = i
            break
    if sid_col is None:
        return None
    prop_cols: dict[int, str] = {}
    for i, h in enumerate(header):
        if i == sid_col:
            continue
        field = _map_prop(h)
        if field:
            prop_cols[i] = field
    if not prop_cols:
        return None
    streams: dict[str, StreamData] = {}
    for row in rows[1:]:
        if not row:
            continue
        sid = _stream_id_cell(row[sid_col] if sid_col < len(row) else None)
        if not sid:
            continue
        data: dict[str, Any] = {"stream_id": sid}
        for i, field in prop_cols.items():
            if i >= len(row):
                continue
            val = _to_float(row[i])
            if val is not None:
                data[field] = val
        streams[sid] = StreamData.model_validate(data)
    if not streams:
        return None
    return HmbTable(
        unit_system="as provided in HMB Excel",
        streams=streams,
        notes=[f"Loaded tall HMB sheet `{ws.title}` from Excel (rule 4)."],
    )


def _load_hmb_excel_wide(ws) -> HmbTable | None:
    """Columns = stream IDs; first column = property labels (on-sheet HMB style)."""
    rows = list(ws.iter_rows(values_only=True))
    if len(rows) < 2:
        return None
    header = rows[0]
    stream_cols: dict[int, str] = {}
    for i, cell in enumerate(header):
        if i == 0:
            continue
        sid = _stream_id_cell(cell)
        if sid:
            stream_cols[i] = sid
    if len(stream_cols) < 1:
        return None

    by_sid: dict[str, dict[str, Any]] = {
        sid: {"stream_id": sid} for sid in stream_cols.values()
    }
    prop_hits = 0
    for row in rows[1:]:
        if not row:
            continue
        field = _map_prop(str(row[0] or ""))
        if not field:
            continue
        prop_hits += 1
        for i, sid in stream_cols.items():
            if i >= len(row):
                continue
            val = _to_float(row[i])
            if val is not None:
                by_sid[sid][field] = val
    if prop_hits == 0:
        return None
    streams = {sid: StreamData.model_validate(data) for sid, data in by_sid.items()}
    return HmbTable(
        unit_system="as provided in HMB Excel",
        streams=streams,
        notes=[f"Loaded wide HMB sheet `{ws.title}` from Excel (rule 4)."],
    )


def load_hmb_from_excel(path: Path, *, sheet: str | None = None) -> HmbTable:
    """Read HMB stream table from an Excel file (tall or wide layout)."""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(path)
    wb = load_workbook(path, data_only=True, read_only=True)
    try:
        names = [sheet] if sheet and sheet in wb.sheetnames else list(wb.sheetnames)
        merged: HmbTable | None = None
        for name in names:
            ws = wb[name]
            table = _load_hmb_excel_tall(ws) or _load_hmb_excel_wide(ws)
            if table is None:
                continue
            merged = table if merged is None else merge_hmb(
                merged, table, note=f"Merged Excel sheet `{name}`"
            )
        if merged is None:
            raise ValueError(
                f"No recognizable HMB table in {path.name}. "
                "Use tall (Stream ID + property columns) or wide "
                "(stream columns × property rows) layout."
            )
        merged.notes = list(merged.notes or []) + [f"HMB Excel source: {path.name}"]
        return merged
    finally:
        wb.close()


def resolve_hmb_sources(
    pfd: PfdExtraction,
    page_hmb: HmbTable,
    *,
    other_page_hmbs: Sequence[HmbTable] = (),
    excel_hmb: HmbTable | None = None,
) -> tuple[HmbTable, list[str]]:
    """Assemble HMB for one PFD sheet from same page / other pages / Excel.

    Priority for each stream cell: keep page values; fill gaps from other PDF
    pages; then Excel. Only stream IDs linked on the equipment (or already on
    the page table) are merged from donors — no invented streams.
    """
    sources: list[str] = []
    result = page_hmb
    if hmb_fill_count(page_hmb) > 0:
        sources.append("same_page")

    needed = equipment_stream_ids(pfd)
    # Also keep filling any streams already listed on the page table
    needed |= set(page_hmb.streams.keys())

    miss = missing_process_stream_ids(result, needed)
    for i, donor in enumerate(other_page_hmbs, start=1):
        if not miss:
            break
        subset = subset_hmb(donor, miss)
        if not subset.streams or hmb_fill_count(subset) == 0:
            continue
        result = merge_hmb(
            result,
            subset,
            note=f"Merged HMB stream data from another PDF page (rule 4 source 2).",
        )
        sources.append(f"other_page:{i}")
        miss = missing_process_stream_ids(result, needed)

    if excel_hmb is not None and miss:
        subset = subset_hmb(excel_hmb, miss)
        # If equipment has no diamonds yet, still allow Excel to supply full table
        # for streams already keyed in Excel that appear on page skeleton.
        if hmb_fill_count(subset) == 0 and not equipment_stream_ids(pfd):
            subset = excel_hmb
        if hmb_fill_count(subset) > 0 or subset.streams:
            result = merge_hmb(
                result,
                subset if subset.streams else excel_hmb,
                note="Merged HMB stream data from Excel workbook (rule 4 source 3).",
            )
            sources.append("excel")

    # Ensure linked stream ids exist (blank cells OK — fill rules skip missing)
    for sid in equipment_stream_ids(pfd):
        if sid not in result.streams:
            result.streams[sid] = StreamData(stream_id=sid)

    if not sources:
        sources.append("none")
    return result, sources

"""Write filled rows into a copy of the equipment-list template.

Equip List sheet fill is unchanged. When a knowledge graph is provided, extra
sheets (KG Nodes / KG Relationships / …) are appended to the same workbook.
"""

from __future__ import annotations

import json
import re
import shutil
from copy import copy
from pathlib import Path
from typing import TYPE_CHECKING, Any, Sequence  # Any used by multipage sheet specs

from openpyxl import load_workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from .models import EquipmentListRow

if TYPE_CHECKING:
    from .kg_models import KnowledgeGraph

# Template: ``Equipment list template.xlsx`` (= Equipment list template_1.xlsx).
# Header row 9, data starts row 10. Clear sample demo rows first.
HEADER_ROW = 9
DATA_START = 10

# Extra workbook sheets (appended after Equip List; never replace it)
SHEET_KG_NODES = "KG Nodes"
SHEET_KG_RELATIONSHIPS = "KG Relationships"
SHEET_KG_ISSUES = "KG Issues"
SHEET_KG_SUMMARY = "KG Summary"

# Inserted at fill time, immediately after Sr. No. Template file is unchanged.
PFD_NUMBER_HEADER = "PFD Number"
# Professional sheet label — never paste long title-block drawing IDs.
PFD_NUMBER_DISPLAY = "PFD"


def professional_pfd_label(value: str | None) -> str:
    """Short PFD Number cell value for Equip List / purpose sheets.

    Long document IDs such as ``005-140-003-PFD_201`` make the sheet look
    unprofessional when repeated on every row — display simply as ``PFD``.
    Short lab/test labels (e.g. ``PFD_A``, ``PFD-TEST``) are kept as-is.
    """
    if not value or not str(value).strip():
        return PFD_NUMBER_DISPLAY
    s = str(value).strip()
    if s.upper() == PFD_NUMBER_DISPLAY:
        return PFD_NUMBER_DISPLAY
    # Keep compact labels used in tests / demos
    if len(s) <= 10 and not re.search(r"\d{3}-\d{3}", s):
        return s
    return PFD_NUMBER_DISPLAY

# Column map (1-based) matching Equip List template_1 before the PFD Number insert.
# After insert at column B, use ``_cols_with_pfd_number()``.
COL = {
    "sr_no": 1,  # A — Sr. No.
    "equipment_type": 2,  # B
    "equipment_modifier": 3,  # C
    "dash": 4,  # D
    "system": 5,  # E
    "number": 6,  # F
    "parent_package": 7,  # G
    "redundancy": 8,  # H
    "description": 9,  # I
    "type_name": 10,  # J
    "module": 11,  # K — MODULE or/and AREA
    "capacity": 12,  # L
    "exchanger_duty_kW": 13,  # M
    "differential_pressure_bar": 14,  # N
    "operating_pressure_barg": 15,  # O — template header: Operating Pressure (bar)
    "operating_temperature_C": 16,  # P
    "design_pressure_barg": 17,  # Q — template header: Design Pressure (bar)
    "design_temp_C": 18,  # R
    "heater_motor_kW": 19,  # S
    "comments": 30,  # AD
}


def _cols_with_pfd_number() -> dict[str, int]:
    """Column map after ``PFD Number`` is inserted at column B."""
    shifted = {key: (col + 1 if col >= 2 else col) for key, col in COL.items()}
    shifted["pfd_number"] = 2
    return shifted


def _copy_cell_style(src, dest) -> None:
    if not src.has_style:
        return
    dest.font = copy(src.font)
    dest.alignment = copy(src.alignment)
    dest.fill = copy(src.fill)
    dest.border = copy(src.border)
    dest.number_format = src.number_format


def _ensure_pfd_number_column(ws) -> dict[str, int]:
    """Add PFD Number at column B without ``insert_cols``.

    ``insert_cols`` corrupts this template's merged cells. Shift only the
    table (row 8 downward, columns B–AD) one step right, and leave the
    title block (rows 1–7) in place.
    """
    header = ws.cell(HEADER_ROW, 2).value
    if isinstance(header, str) and header.strip().lower() == PFD_NUMBER_HEADER.lower():
        return _cols_with_pfd_number()

    to_unmerge = [
        str(m)
        for m in ws.merged_cells.ranges
        if m.max_row >= HEADER_ROW - 1 and m.max_col >= 2
    ]
    for ref in to_unmerge:
        ws.unmerge_cells(ref)

    # Move B–AD → C–AE on the header band and any leftover sample rows.
    last_col = COL["comments"]  # 30 before the shift
    for r in range(HEADER_ROW - 1, 201):
        for c in range(last_col, 1, -1):
            src = ws.cell(r, c)
            dest = ws.cell(r, c + 1)
            dest.value = src.value
            _copy_cell_style(src, dest)
            src.value = None
    header_src = ws.cell(HEADER_ROW, 3)  # shifted Equipment Type
    header_cell = ws.cell(HEADER_ROW, 2, PFD_NUMBER_HEADER)
    _copy_cell_style(header_src, header_cell)
    ws.column_dimensions["B"].width = 22
    return _cols_with_pfd_number()


def _clear_data_rows(
    ws, start: int = DATA_START, end: int = 200, end_col: int = 31
) -> None:
    # Unmerge data-area merges that block writing (redundancy groups etc.)
    to_unmerge = []
    for m in ws.merged_cells.ranges:
        if m.min_row >= start:
            to_unmerge.append(str(m))
    for m in to_unmerge:
        ws.unmerge_cells(m)
    for r in range(start, end + 1):
        for c in range(1, end_col + 1):  # Sr. No. through Comments (includes PFD Number)
            ws.cell(r, c).value = None


def _attrs_json(attrs: dict[str, Any] | None) -> str:
    if not attrs:
        return ""
    return json.dumps(attrs, ensure_ascii=False, sort_keys=True)


def _replace_or_create_sheet(wb, title: str):
    if title in wb.sheetnames:
        del wb[title]
    return wb.create_sheet(title)


def _autosize(ws, max_width: int = 48) -> None:
    for col in ws.columns:
        letter = get_column_letter(col[0].column)
        width = 12
        for cell in col[:80]:
            if cell.value is not None:
                width = max(width, min(max_width, len(str(cell.value)) + 2))
        ws.column_dimensions[letter].width = width


def _write_table(ws, headers: list[str], rows: Sequence[Sequence[Any]]) -> None:
    bold = Font(bold=True)
    for c, h in enumerate(headers, 1):
        cell = ws.cell(1, c, h)
        cell.font = bold
    for r_i, row in enumerate(rows, 2):
        for c, v in enumerate(row, 1):
            ws.cell(r_i, c, v)
    _autosize(ws)


def append_kg_sheets(wb, kg: KnowledgeGraph) -> None:
    """Append KG export sheets. Does not modify Equip List."""
    node_headers = [
        "id",
        "type",
        "label",
        "tag",
        "kind",
        "name",
        "confidence",
        "attributes_json",
    ]
    node_rows = [
        [
            n.id,
            n.type,
            n.label,
            n.tag,
            n.kind,
            n.name,
            n.confidence,
            _attrs_json(n.attributes),
        ]
        for n in kg.nodes
    ]
    _write_table(_replace_or_create_sheet(wb, SHEET_KG_NODES), node_headers, node_rows)

    edge_headers = [
        "id",
        "type",
        "source",
        "target",
        "derived",
        "confidence",
        "via_stream",
        "attributes_json",
    ]
    edge_rows = []
    for e in kg.edges:
        attrs = e.attributes or {}
        via = attrs.get("via_stream") or attrs.get("stream_id") or ""
        edge_rows.append(
            [
                e.id,
                e.type,
                e.source,
                e.target,
                e.derived,
                e.confidence,
                str(via) if via else "",
                _attrs_json(attrs),
            ]
        )
    _write_table(
        _replace_or_create_sheet(wb, SHEET_KG_RELATIONSHIPS),
        edge_headers,
        edge_rows,
    )

    issue_headers = ["level", "code", "message"]
    issue_rows = [
        [i.get("level"), i.get("code"), i.get("message")] for i in (kg.issues or [])
    ]
    _write_table(
        _replace_or_create_sheet(wb, SHEET_KG_ISSUES),
        issue_headers,
        issue_rows,
    )

    plant = kg.plant
    stats = kg.stats or {}
    summary_rows = [
        ("schema_version", kg.schema_version),
        ("generator", kg.generator),
        ("generated_at", kg.generated_at),
        ("plant_id", plant.id),
        ("plant_name", plant.name),
        ("drawing_number", plant.drawing_number),
        ("title", plant.title),
        ("source_file", plant.source_file),
        ("node_count", stats.get("node_count", len(kg.nodes))),
        ("edge_count", stats.get("edge_count", len(kg.edges))),
        ("nodes_by_type", _attrs_json(stats.get("nodes_by_type") or {})),
        ("edges_by_type", _attrs_json(stats.get("edges_by_type") or {})),
        ("issue_count", len(kg.issues or [])),
    ]
    _write_table(
        _replace_or_create_sheet(wb, SHEET_KG_SUMMARY),
        ["key", "value"],
        summary_rows,
    )


def _fill_equip_list_sheet(
    ws,
    rows: Sequence[EquipmentListRow],
    *,
    note: str | None = None,
    pfd_number: str | None = None,
) -> None:
    """Fill one Equip List sheet.

    ``pfd_number`` is stored as a short professional label (``PFD``), not the
    long title-block drawing ID. Every row on the sheet gets the same label.
    """
    cols = _ensure_pfd_number_column(ws)
    _clear_data_rows(ws, end_col=max(cols.values()))
    pfd_value = professional_pfd_label(pfd_number)
    for i, row in enumerate(rows):
        r = DATA_START + i
        values = {
            "sr_no": i + 1,
            "pfd_number": pfd_value,
            "equipment_type": row.equipment_type,
            "equipment_modifier": row.equipment_modifier,
            "dash": row.dash,
            "system": row.system,
            "number": row.number,
            "parent_package": row.parent_package,
            "redundancy": row.redundancy,
            "description": row.description,
            "type_name": row.type_name,
            "module": row.module,
            "capacity": row.capacity,
            "exchanger_duty_kW": row.exchanger_duty_kW,
            "differential_pressure_bar": row.differential_pressure_bar,
            "operating_pressure_barg": row.operating_pressure_barg,
            "operating_temperature_C": row.operating_temperature_C,
            "design_pressure_barg": row.design_pressure_barg,
            "design_temp_C": row.design_temp_C,
            "heater_motor_kW": row.heater_motor_kW,
            "comments": row.comments,
        }
        for key, col in cols.items():
            ws.cell(r, col).value = values.get(key)
    ws.cell(2, 7).value = note or (
        "Auto-filled from PFD + HMB (pfd2el) — engineer review required"
    )


def write_equipment_list(
    template: Path,
    rows: Sequence[EquipmentListRow],
    out_path: Path,
    *,
    kg: KnowledgeGraph | None = None,
    pfd_number: str | None = None,
) -> Path:
    """Fill Equip List from ``rows``; optionally append KG sheets from ``kg``.

    Existing Equip List generation (template copy, column map, data rows) is
    preserved. New sheets are only added after that fill when ``kg`` is set.
    """
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(template, out_path)

    wb = load_workbook(out_path)
    ws = wb["Equip List"] if "Equip List" in wb.sheetnames else wb[wb.sheetnames[0]]
    if not pfd_number and kg is not None:
        pfd_number = kg.plant.drawing_number
    _fill_equip_list_sheet(ws, rows, pfd_number=pfd_number)

    if kg is not None:
        append_kg_sheets(wb, kg)

    wb.save(out_path)
    return out_path


def write_multipage_equipment_lists(
    template: Path,
    page_sheets: Sequence[dict[str, Any]],
    out_path: Path,
    *,
    kg: KnowledgeGraph | None = None,
) -> Path:
    """Write one Equip List sheet per PFD page into a single workbook.

    ``page_sheets`` items::
        {"sheet_name": str, "rows": list[EquipmentListRow], "note": str | None}

    Single-page jobs keep the template sheet name ``Equip List``.
    Multi-page jobs rename/copy to per-page names (e.g. ``Page 1``, ``Page 3``).
    """
    from .multipage import safe_excel_sheet_name

    if not page_sheets:
        raise ValueError("write_multipage_equipment_lists requires at least one page")

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(template, out_path)

    wb = load_workbook(out_path)
    base = wb["Equip List"] if "Equip List" in wb.sheetnames else wb[wb.sheetnames[0]]
    _clear_data_rows(base)

    used_names: set[str] = set()
    multi = len(page_sheets) > 1

    # Clone blank template sheets first so copies stay empty
    targets = [base]
    for _ in range(1, len(page_sheets)):
        targets.append(wb.copy_worksheet(base))

    for ws, spec in zip(targets, page_sheets):
        raw_name = str(spec.get("sheet_name") or "Equip List")
        if not multi:
            name = safe_excel_sheet_name("Equip List", used=used_names)
        else:
            name = safe_excel_sheet_name(raw_name, used=used_names)
        ws.title = name
        note = spec.get("note")
        if not note and multi:
            note = (
                f"Auto-filled from PFD page + its HMB (pfd2el) — sheet `{name}` — "
                "engineer review required"
            )
        _fill_equip_list_sheet(
            ws,
            spec.get("rows") or [],
            note=note,
            pfd_number=spec.get("pfd_number"),
        )

    if kg is not None:
        append_kg_sheets(wb, kg)

    wb.save(out_path)
    return out_path


def upsert_equip_list_sheet(
    out_path: Path,
    template: Path,
    *,
    sheet_name: str,
    rows: Sequence[EquipmentListRow],
    note: str | None = None,
    pfd_number: str | None = None,
) -> Path:
    """Create or update one Equip List sheet in ``out_path`` (batch / streaming).

    - Missing workbook → copy template, rename first sheet, fill.
    - Existing sheet with same title → clear data rows and refill.
    - New page → clone a blank Equip List template sheet, rename, fill.
    """
    from .multipage import safe_excel_sheet_name

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    target_name = safe_excel_sheet_name(sheet_name)

    if not out_path.exists():
        shutil.copy2(template, out_path)
        wb = load_workbook(out_path)
        base = wb["Equip List"] if "Equip List" in wb.sheetnames else wb[wb.sheetnames[0]]
        _clear_data_rows(base)
        base.title = target_name
        _fill_equip_list_sheet(base, rows, note=note, pfd_number=pfd_number)
        wb.save(out_path)
        return out_path

    wb = load_workbook(out_path)
    # Find sheet case-insensitively
    existing = None
    for name in wb.sheetnames:
        if name.lower() == target_name.lower():
            existing = wb[name]
            break

    if existing is not None:
        _fill_equip_list_sheet(existing, rows, note=note, pfd_number=pfd_number)
        wb.save(out_path)
        return out_path

    # Clone from an Equip List–like sheet (prefer empty-ish template clone source)
    clone_src = None
    for name in wb.sheetnames:
        if name.lower().startswith("page ") or name == "Equip List":
            clone_src = wb[name]
            break
    if clone_src is None:
        clone_src = wb[wb.sheetnames[0]]
    ws = wb.copy_worksheet(clone_src)
    ws.title = target_name
    _clear_data_rows(ws)
    _fill_equip_list_sheet(ws, rows, note=note, pfd_number=pfd_number)
    wb.save(out_path)
    return out_path


def _preview_cell(v) -> str | None:
    """Stringify preview cells so mixed float|str columns stay Arrow-safe."""
    if v is None:
        return None
    return str(v)


def rows_to_preview_dicts(rows: Sequence[EquipmentListRow]) -> list[dict]:
    # dP / OpP / OpT can be float (single path) or str (hot+cold both) —
    # keep them as strings so Streamlit dataframe Arrow conversion never fails.
    return [
        {
            "Tag": r.source_tag,
            "Type": r.equipment_type,
            "Mod": r.equipment_modifier,
            "Sys": r.system,
            "No": r.number,
            "Description": r.description,
            "Capacity": r.capacity,
            "Duty_kW": r.exchanger_duty_kW,
            "dP_bar": _preview_cell(r.differential_pressure_bar),
            "OpP_barg": _preview_cell(r.operating_pressure_barg),
            "OpT_C": _preview_cell(r.operating_temperature_C),
            "DesP_barg": r.design_pressure_barg,
            "DesT_C": r.design_temp_C,
            "Motor_kW": r.heater_motor_kW,
        }
        for r in rows
    ]

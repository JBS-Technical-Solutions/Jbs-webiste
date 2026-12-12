"""Append purpose / description sheets onto an existing Equipment List workbook.

Technical rules
---------------
* Load the existing workbook with ``openpyxl.load_workbook``.
* Preserve **Equip List** sheet name, columns, formatting, and cell values.
* Append (or safely replace) only the three purpose sheets.
* Handle duplicate purpose sheet names by clearing/replacing those sheets only.
* Save atomically so the final file remains a valid, downloadable workbook.
"""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path
from typing import Any, Mapping, Sequence, Union

from openpyxl import load_workbook
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter

from .pfd_purpose_generator import (
    ComponentPurpose,
    EquipmentPurpose,
    StreamPurpose,
)

# Sheet titles requested for the purpose export
SHEET_EQUIPMENT_PURPOSE = "Equipment Purpose"
SHEET_STREAM_DESCRIPTION = "Stream Description"
SHEET_COMPONENT_DESCRIPTION = "Component Description"

PURPOSE_SHEETS = (
    SHEET_EQUIPMENT_PURPOSE,
    SHEET_STREAM_DESCRIPTION,
    SHEET_COMPONENT_DESCRIPTION,
)

# Never touch these (equipment-list deliverable)
_PROTECTED_SHEETS = frozenset({"Equip List", "Equipment List"})

EquipmentInput = Union[EquipmentPurpose, Mapping[str, Any]]
StreamInput = Union[StreamPurpose, Mapping[str, Any]]
ComponentInput = Union[ComponentPurpose, Mapping[str, Any]]


def _as_mapping(item: Any) -> dict[str, Any]:
    if isinstance(item, Mapping):
        return dict(item)
    if hasattr(item, "to_dict"):
        return dict(item.to_dict())
    if hasattr(item, "__dict__"):
        return {
            k: v
            for k, v in vars(item).items()
            if not k.startswith("_")
        }
    raise TypeError(f"Unsupported purpose row type: {type(item)!r}")


def _autosize(ws, max_width: int = 60) -> None:
    for col in ws.columns:
        letter = get_column_letter(col[0].column)
        width = 12
        for cell in col[:100]:
            if cell.value is not None:
                width = max(width, min(max_width, len(str(cell.value)) + 2))
        ws.column_dimensions[letter].width = width


def _equip_list_fingerprint(wb) -> dict[str, Any]:
    """Capture Equip List identity + a sample of values for post-write checks."""
    name = next((n for n in wb.sheetnames if n in _PROTECTED_SHEETS), None)
    if name is None:
        return {"name": None, "sample": []}
    ws = wb[name]
    sample = []
    for row in ws.iter_rows(min_row=1, max_row=min(40, ws.max_row or 1), max_col=20):
        sample.append(tuple(cell.value for cell in row))
    return {
        "name": name,
        "max_row": ws.max_row,
        "max_column": ws.max_column,
        "sample": sample,
        "sheet_count_before": len(wb.sheetnames),
    }


def _assert_equip_list_preserved(wb, before: dict[str, Any]) -> None:
    name = before.get("name")
    if not name:
        return
    if name not in wb.sheetnames:
        raise RuntimeError(f"Protected sheet disappeared: {name}")
    ws = wb[name]
    if ws.max_row != before.get("max_row") or ws.max_column != before.get("max_column"):
        raise RuntimeError(
            f"Protected sheet dimensions changed: {name} "
            f"({before.get('max_row')}x{before.get('max_column')} → "
            f"{ws.max_row}x{ws.max_column})"
        )
    sample = []
    for row in ws.iter_rows(min_row=1, max_row=min(40, ws.max_row or 1), max_col=20):
        sample.append(tuple(cell.value for cell in row))
    if sample != before.get("sample"):
        raise RuntimeError(f"Protected sheet data changed: {name}")


def _replace_or_create_purpose_sheet(wb, title: str):
    """Safely obtain a writable purpose sheet without touching Equip List.

    Duplicate names: remove only that purpose sheet, then recreate with the
    same exact title (never create Equip List copies / numbered clones).
    """
    if title in _PROTECTED_SHEETS:
        raise ValueError(f"Refusing to overwrite protected sheet: {title!r}")
    if title not in PURPOSE_SHEETS:
        raise ValueError(f"Not a purpose sheet title: {title!r}")

    if title in wb.sheetnames:
        # Remove only the purpose sheet — never rename Equip List
        existing = wb[title]
        if existing.title in _PROTECTED_SHEETS:
            raise RuntimeError("Refusing to delete protected sheet")
        wb.remove(existing)

    # Append at end so Equip List order/format stays put
    return wb.create_sheet(title)


def _write_sheet(wb, title: str, headers: list[str], rows: Sequence[Sequence[Any]]) -> None:
    ws = _replace_or_create_purpose_sheet(wb, title)
    bold = Font(bold=True)
    for c, h in enumerate(headers, 1):
        cell = ws.cell(1, c, h)
        cell.font = bold
    wrap_cols = {
        i
        for i, h in enumerate(headers, 1)
        if h in {"Purpose", "Working Principle", "Process Role"}
    }
    align = Alignment(wrap_text=True, vertical="top")
    for r_i, row in enumerate(rows, 2):
        for c, v in enumerate(row, 1):
            cell = ws.cell(r_i, c, v)
            if c in wrap_cols:
                cell.alignment = align
    _autosize(ws)


def _equipment_rows(equipment: Sequence[EquipmentInput]) -> list[list[Any]]:
    rows: list[list[Any]] = []
    for item in equipment:
        d = _as_mapping(item)
        rows.append(
            [
                d.get("tag"),
                d.get("pfd_number"),
                d.get("name"),
                d.get("kind"),
                d.get("purpose"),
                d.get("working_principle"),
                d.get("process_role"),
                d.get("source"),
            ]
        )
    return rows


def _stream_rows(streams: Sequence[StreamInput]) -> list[list[Any]]:
    rows: list[list[Any]] = []
    for item in streams:
        d = _as_mapping(item)
        rows.append(
            [
                d.get("stream_id"),
                d.get("origin"),
                d.get("destination"),
                d.get("composition"),
                d.get("process_purpose"),
                d.get("source"),
            ]
        )
    return rows


def _component_rows(components: Sequence[ComponentInput]) -> list[list[Any]]:
    rows: list[list[Any]] = []
    for item in components:
        d = _as_mapping(item)
        rows.append(
            [
                d.get("component"),
                d.get("chemical_identity"),
                d.get("chemical_role"),
                d.get("process_significance"),
                d.get("source"),
            ]
        )
    return rows


def _atomic_save(workbook, path: Path) -> None:
    """Write to a temp file, verify it opens, then replace the target."""
    path.parent.mkdir(parents=True, exist_ok=True)
    # Suffix must remain .xlsx — openpyxl rejects non-Excel extensions
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.stem}_purpose_",
        suffix=path.suffix or ".xlsx",
        dir=str(path.parent),
    )
    tmp_path = Path(tmp_name)
    try:
        # mkstemp opens the handle; close before openpyxl writes on Windows
        import os

        os.close(fd)
        workbook.save(tmp_path)
        # Validity check — must reload as a real workbook
        probe = load_workbook(tmp_path, read_only=True, data_only=False)
        names = list(probe.sheetnames)
        probe.close()
        if not names:
            raise RuntimeError("Saved workbook has no sheets")
        # Replace target (works across Windows locks better than Path.replace sometimes)
        if path.exists():
            backup = path.with_suffix(path.suffix + ".bak")
            try:
                if backup.exists():
                    backup.unlink()
                shutil.copy2(path, backup)
            except OSError:
                backup = None
            try:
                tmp_path.replace(path)
                if backup is not None and backup.exists():
                    backup.unlink(missing_ok=True)
            except OSError:
                # Fall back to copy
                shutil.copy2(tmp_path, path)
                tmp_path.unlink(missing_ok=True)
                if backup is not None and backup.exists():
                    backup.unlink(missing_ok=True)
        else:
            tmp_path.replace(path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def add_purpose_sheets(
    file_path: str | Path,
    equipment: Sequence[EquipmentInput],
    streams: Sequence[StreamInput],
    components: Sequence[ComponentInput],
) -> Path:
    """Load an existing workbook and append purpose sheets; save in place.

    Parameters
    ----------
    file_path:
        Path to an existing Excel file (typically the Equipment List workbook).
    equipment / streams / components:
        Rows from the purpose generators (dataclass or dict).

    Notes
    -----
    * **Equip List** / **Equipment List** are never overwritten or deleted.
    * Duplicate purpose sheet names are replaced safely (same title, no clones).
    * Final file is validated by reloading before the replace completes.
    """
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"Excel workbook not found: {path}")

    workbook = load_workbook(path)
    before = _equip_list_fingerprint(workbook)

    # Add Equipment Purpose sheet
    _write_sheet(
        workbook,
        SHEET_EQUIPMENT_PURPOSE,
        [
            "Tag",
            "PFD Number",
            "Name",
            "Kind",
            "Purpose",
            "Working Principle",
            "Process Role",
            "Source",
        ],
        _equipment_rows(equipment),
    )

    # Add Stream Description sheet
    _write_sheet(
        workbook,
        SHEET_STREAM_DESCRIPTION,
        [
            "Stream ID",
            "Origin",
            "Destination",
            "Composition",
            "Process Purpose",
            "Source",
        ],
        _stream_rows(streams),
    )

    # Add Component Description sheet
    _write_sheet(
        workbook,
        SHEET_COMPONENT_DESCRIPTION,
        [
            "Component",
            "Chemical Identity",
            "Chemical Role",
            "Process Significance",
            "Source",
        ],
        _component_rows(components),
    )

    _assert_equip_list_preserved(workbook, before)
    for title in PURPOSE_SHEETS:
        if title not in workbook.sheetnames:
            raise RuntimeError(f"Missing purpose sheet after write: {title}")

    _atomic_save(workbook, path)

    # Final downloadability check on the real path
    final = load_workbook(path, read_only=True)
    try:
        if before.get("name") and before["name"] not in final.sheetnames:
            raise RuntimeError("Equip List missing after save")
        for title in PURPOSE_SHEETS:
            if title not in final.sheetnames:
                raise RuntimeError(f"Purpose sheet missing after save: {title}")
    finally:
        final.close()

    return path


__all__ = [
    "SHEET_EQUIPMENT_PURPOSE",
    "SHEET_STREAM_DESCRIPTION",
    "SHEET_COMPONENT_DESCRIPTION",
    "PURPOSE_SHEETS",
    "add_purpose_sheets",
]

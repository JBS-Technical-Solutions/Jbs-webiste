"""Put this job's intermediate files into the HAZOP workbook."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterator

from openpyxl import load_workbook
from openpyxl.drawing.image import Image as XLImage
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.workbook.workbook import Workbook
from openpyxl.worksheet.worksheet import Worksheet

ACCENT = PatternFill("solid", fgColor="F47A00")
HEAD = Font(bold=True, color="FFFFFF")
TITLE = Font(bold=True, size=14, color="1D1612")
WRAP = Alignment(wrap_text=True, vertical="top")
CELL_LIMIT = 32000
SKIP_DIRS = {"uploads", "__pycache__"}
DATA_SUFFIXES = {".json", ".txt", ".md", ".xlsx", ".xlsm"}
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}
PDF_SUFFIXES = {".pdf"}


def add_intermediate_sheets(wb: Workbook, work: Path) -> None:
    """Add an index and one sheet group for every intermediate file in the job folder."""
    files = _collect(work)
    index = wb.create_sheet("IF Index")
    index["A1"] = "Intermediate files of this HAZOP"
    index["A1"].font = TITLE
    index["A2"] = "Har file jo is study ke dauran bani, uska content neeche ki sheets mein hai."
    headers = ["File", "Kind", "Bytes", "Sheet", "Note"]
    for col, header in enumerate(headers, start=1):
        cell = index.cell(4, col, header)
        cell.fill = ACCENT
        cell.font = HEAD
    index.freeze_panes = "A5"
    used = set(wb.sheetnames)
    row = 5
    for number, path in enumerate(files, start=1):
        rel = path.relative_to(work).as_posix()
        suffix = path.suffix.lower()
        kind = _kind(suffix)
        note = ""
        sheet_name = ""
        if suffix in PDF_SUFFIXES or "uploads" in path.relative_to(work).parts:
            note = "Drawing or upload copy. The file stays in the job folder; it is not a data sheet."
        elif suffix in IMAGE_SUFFIXES:
            sheet_name = _unique(used, f"IMG{number:02d} {_label(path, work)}")
            _image_sheet(wb, sheet_name, rel, path)
            note = "Image embedded on the sheet."
        elif suffix in {".xlsx", ".xlsm"}:
            sheet_name = _unique(used, f"XL{number:02d} {_label(path, work)}")
            copied = _workbook_sheets(wb, used, sheet_name, rel, path)
            note = "Workbook sheets: " + ", ".join(copied) if copied else "Workbook could not be read."
            sheet_name = ", ".join(copied) if copied else sheet_name
        elif suffix == ".json":
            sheet_name = _unique(used, f"IF{number:02d} {_label(path, work)}")
            _json_sheet(wb, sheet_name, rel, path)
            note = "JSON written as field path and value."
        else:
            sheet_name = _unique(used, f"IF{number:02d} {_label(path, work)}")
            _text_sheet(wb, sheet_name, rel, path)
            note = "Text written line by line."
        index.cell(row, 1, rel)
        index.cell(row, 2, kind)
        index.cell(row, 3, path.stat().st_size)
        index.cell(row, 4, sheet_name)
        index.cell(row, 5, note)
        row += 1
    for col, width in enumerate((62, 16, 12, 36, 62), start=1):
        index.column_dimensions[chr(64 + col)].width = width


def _collect(work: Path) -> list[Path]:
    found: list[Path] = []
    if not work.exists():
        return found
    for path in sorted(work.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(work)
        if any(part in SKIP_DIRS for part in rel.parts):
            continue
        if path.suffix.lower() in DATA_SUFFIXES | IMAGE_SUFFIXES | PDF_SUFFIXES:
            found.append(path)
    return found


def _kind(suffix: str) -> str:
    if suffix == ".json":
        return "JSON"
    if suffix in {".txt", ".md"}:
        return "Text"
    if suffix in {".xlsx", ".xlsm"}:
        return "Workbook"
    if suffix in IMAGE_SUFFIXES:
        return "Image"
    if suffix == ".pdf":
        return "PDF"
    return suffix


def _label(path: Path, work: Path) -> str:
    """Short sheet label. The index keeps the full file path."""
    rel = path.relative_to(work)
    stem = path.stem.replace("_", " ")
    if len(rel.parts) == 1:
        return stem[:24]
    return f"{rel.parent.name} {stem}"[:24]


def _unique(used: set[str], raw: str) -> str:
    cleaned = "".join(ch if ch not in r"\/*?:[]" else " " for ch in raw).strip() or "Sheet"
    name = cleaned[:31]
    base = name
    n = 2
    while name in used:
        suffix = f" {n}"
        name = (base[: 31 - len(suffix)] + suffix).strip()
        n += 1
    used.add(name)
    return name


def _header(ws: Worksheet, title: str, source: str) -> None:
    ws["A1"] = title
    ws["A1"].font = TITLE
    ws["A2"] = source
    ws.freeze_panes = "A4"


def _json_sheet(wb: Workbook, name: str, rel: str, path: Path) -> None:
    ws = wb.create_sheet(name)
    _header(ws, name, rel)
    ws.cell(3, 1, "Field").fill = ACCENT
    ws.cell(3, 2, "Value").fill = ACCENT
    ws.cell(3, 1).font = HEAD
    ws.cell(3, 2).font = HEAD
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        ws.cell(4, 1, "read_error")
        ws.cell(4, 2, str(exc))
        return
    if isinstance(payload, dict) and "excel_base64" in payload:
        payload = {key: value for key, value in payload.items() if key != "excel_base64"}
        payload["excel_base64"] = "Omitted. The worksheet itself is this workbook."
    row = 4
    for field, value in _flatten(payload):
        text = _cell(value)
        chunks = [text[i : i + CELL_LIMIT] for i in range(0, max(len(text), 1), CELL_LIMIT)] or [""]
        for offset, chunk in enumerate(chunks):
            ws.cell(row, 1, field if offset == 0 else f"{field} continued")
            cell = ws.cell(row, 2, chunk)
            cell.alignment = WRAP
            row += 1
    ws.column_dimensions["A"].width = 62
    ws.column_dimensions["B"].width = 110
    ws.auto_filter.ref = f"A3:B{max(row - 1, 3)}"


def _text_sheet(wb: Workbook, name: str, rel: str, path: Path) -> None:
    ws = wb.create_sheet(name)
    _header(ws, name, rel)
    ws.cell(3, 1, "Line").fill = ACCENT
    ws.cell(3, 2, "Text").fill = ACCENT
    ws.cell(3, 1).font = HEAD
    ws.cell(3, 2).font = HEAD
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError as exc:
        lines = [str(exc)]
    for i, line in enumerate(lines, start=1):
        ws.cell(i + 3, 1, i)
        ws.cell(i + 3, 2, line[:CELL_LIMIT]).alignment = WRAP
    ws.column_dimensions["A"].width = 10
    ws.column_dimensions["B"].width = 120


def _image_sheet(wb: Workbook, name: str, rel: str, path: Path) -> None:
    ws = wb.create_sheet(name)
    _header(ws, name, rel)
    try:
        image = XLImage(str(path))
        image.width = min(image.width, 900)
        image.height = min(image.height, 1200)
        ws.add_image(image, "A4")
    except Exception as exc:  # noqa: BLE001
        ws["A4"] = f"Image could not be embedded: {exc}"


def _workbook_sheets(wb: Workbook, used: set[str], prefix: str, rel: str, path: Path) -> list[str]:
    try:
        source = load_workbook(path, data_only=True)
    except Exception:
        return []
    copied: list[str] = []
    try:
        for sheet in source.worksheets:
            name = _unique(used, f"{prefix[:18]} {sheet.title}")
            ws = wb.create_sheet(name)
            _header(ws, sheet.title, f"{rel} / {sheet.title}")
            for r_i, row in enumerate(sheet.iter_rows(values_only=True), start=3):
                for c_i, value in enumerate(row, start=1):
                    ws.cell(r_i, c_i, _cell(value) if not isinstance(value, (int, float)) or isinstance(value, bool) else value)
            copied.append(name)
    finally:
        source.close()
    return copied


def _flatten(value: Any, prefix: str = "") -> Iterator[tuple[str, Any]]:
    if isinstance(value, dict):
        if not value:
            yield prefix or "$", "{}"
            return
        for key, item in value.items():
            field = f"{prefix}.{key}" if prefix else str(key)
            yield from _flatten(item, field)
        return
    if isinstance(value, list):
        if not value:
            yield prefix or "$", "[]"
            return
        for index, item in enumerate(value):
            yield from _flatten(item, f"{prefix}[{index}]")
        return
    yield prefix or "$", value


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    text = str(value)
    return "".join(ch for ch in text if ch >= " " or ch in "\n\t")

"""Parse an uploaded piping specification workbook / PDF / image."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Optional

from openpyxl import load_workbook

NUM = re.compile(r"-?\d+(?:\.\d+)?")


def _nums(text: object) -> list[float]:
    return [float(m.group()) for m in NUM.finditer(str(text or "").replace(",", ""))]


def _header_map(row: list[Any]) -> dict[str, int]:
    mapping: dict[str, int] = {}
    for i, cell in enumerate(row):
        key = re.sub(r"\s+", " ", str(cell or "")).strip().lower()
        if not key:
            continue
        if "piping" in key and "spec" in key:
            mapping["spec"] = i
        elif key in {"spec", "class", "piping class", "piping specification"}:
            mapping["spec"] = i
        elif "service" in key:
            mapping["services"] = i
        elif "ansi" in key or "rating" in key:
            mapping["rating"] = i
        elif "material" in key:
            mapping["material"] = i
        elif "temp" in key:
            mapping["temp"] = i
        elif "press" in key:
            mapping["press"] = i
    return mapping


def _row_from_cells(cells: list[Any], cols: dict[str, int]) -> Optional[dict[str, Any]]:
    spec_i = cols.get("spec", 0)
    spec = str(cells[spec_i] or "").strip().upper() if spec_i < len(cells) else ""
    if not spec or spec in {"PIPING SPECIFICATION", "SPEC"}:
        return None
    temps = _nums(cells[cols["temp"]]) if "temp" in cols and cols["temp"] < len(cells) else []
    presses = _nums(cells[cols["press"]]) if "press" in cols and cols["press"] < len(cells) else []
    max_t = max(temps) if temps else None
    # Rule: design P is the rating at the maximum listed temperature.
    design_p = None
    if presses:
        design_p = presses[-1] if temps and len(presses) == len(temps) else min(presses)
        if temps and presses:
            pairs = list(zip(temps, presses[: len(temps)]))
            if pairs:
                design_p = min(pairs, key=lambda tp: (-tp[0], tp[1]))[1]
    return {
        "spec": spec,
        "services": str(cells[cols["services"]] if "services" in cols and cols["services"] < len(cells) else "") or None,
        "rating": str(cells[cols["rating"]] if "rating" in cols and cols["rating"] < len(cells) else "") or None,
        "material": str(cells[cols["material"]] if "material" in cols and cols["material"] < len(cells) else "") or None,
        "design_temp_f": max_t,
        "design_pressure_psig": design_p,
        "temps_f": temps,
        "pressures_psig": presses,
    }


def load_spec_xlsx(path: Path) -> dict[str, Any]:
    wb = load_workbook(path, data_only=True)
    rows_out: list[dict[str, Any]] = []
    for sheet in wb.worksheets:
        header = None
        cols: dict[str, int] = {}
        for row in sheet.iter_rows(values_only=True):
            cells = list(row)
            if header is None:
                mapped = _header_map(cells)
                if "spec" in mapped or any("piping" in str(c or "").lower() for c in cells):
                    header = cells
                    cols = mapped or {"spec": 0, "services": 1, "rating": 2, "material": 3, "temp": 4, "press": 5}
                continue
            parsed = _row_from_cells(cells, cols)
            if parsed:
                rows_out.append(parsed)
    wb.close()
    by_code = {r["spec"]: r for r in rows_out}
    return {"source": path.name, "classes": rows_out, "by_code": by_code}


def load_spec_pdf(path: Path) -> dict[str, Any]:
    import pdfplumber

    rows_out: list[dict[str, Any]] = []
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            for table in page.extract_tables() or []:
                if not table:
                    continue
                cols = _header_map(list(table[0]))
                start = 1 if cols else 0
                if not cols:
                    cols = {"spec": 0, "services": 1, "rating": 2, "material": 3, "temp": 4, "press": 5}
                for raw in table[start:]:
                    parsed = _row_from_cells(list(raw), cols)
                    if parsed:
                        rows_out.append(parsed)
    return {"source": path.name, "classes": rows_out, "by_code": {r["spec"]: r for r in rows_out}}


def load_piping_spec(path: Path) -> dict[str, Any]:
    suffix = path.suffix.lower()
    if suffix in {".xlsx", ".xlsm"}:
        data = load_spec_xlsx(path)
    elif suffix == ".pdf":
        data = load_spec_pdf(path)
    else:
        raise ValueError("Piping spec must be Excel (.xlsx) or PDF with a spec table.")
    if not data["classes"]:
        raise ValueError("No piping classes found in the piping specification.")
    return data


def lookup_spec(spec_table: dict[str, Any], code: str | None) -> Optional[dict[str, Any]]:
    if not code:
        return None
    key = str(code).strip().upper()
    table = spec_table.get("by_code") or {}
    if key in table:
        return table[key]
    # A9A → A9 fallback
    trimmed = re.sub(r"[A-Z]$", "", key)
    if trimmed and trimmed in table:
        row = dict(table[trimmed])
        row["fallback"] = True
        row["requested"] = key
        return row
    return None

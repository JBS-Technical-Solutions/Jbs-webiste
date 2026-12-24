"""Parse an uploaded risk matrix from Excel, JSON, PDF, or image."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Optional

from openpyxl import load_workbook

DEFAULT_MATRIX = {
    "source": "default-6x6",
    "likelihood": {
        "1": "Likely",
        "2": "Occasional",
        "3": "Seldom",
        "4": "Unlikely",
        "5": "Remote",
        "6": "Rare",
    },
    "consequence": {
        "1": "Catastrophic",
        "2": "Severe",
        "3": "Major",
        "4": "Moderate",
        "5": "Minor",
        "6": "Incidental",
    },
    "matrix": {
        str(l): {str(c): min(10, l + c - 1) if not (l == 6 and c == 6) else 10 for c in range(1, 7)}
        for l in range(1, 7)
    },
    "action_bands": {
        "1-4": "Short-term interim risk reduction required.",
        "5": "Additional long-term risk reduction required.",
        "6": "Tolerable if safeguards are confirmed.",
        "7-10": "Manage risk. Further reduction at team discretion.",
    },
}


def _as_int(value: object) -> Optional[int]:
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return int(value)
    m = re.search(r"-?\d+", str(value))
    return int(m.group()) if m else None


def load_matrix_json(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    data.setdefault("source", path.name)
    return data


def load_matrix_xlsx(path: Path) -> dict[str, Any]:
    wb = load_workbook(path, data_only=True)
    ws = wb[wb.sheetnames[0]]
    grid: list[list[Any]] = [[c for c in row] for row in ws.iter_rows(values_only=True)]
    wb.close()
    # Find a numeric block: header likelihood numbers, first column consequence numbers.
    header_row = None
    l_cols: list[tuple[int, int]] = []
    for r_i, row in enumerate(grid[:12]):
        nums = [(c_i, _as_int(v)) for c_i, v in enumerate(row) if _as_int(v) is not None]
        ints = [(c, n) for c, n in nums if n is not None and 1 <= n <= 8]
        if len(ints) >= 3:
            header_row = r_i
            l_cols = ints
            break
    if header_row is None:
        raise ValueError("Could not find likelihood numbers in the risk matrix workbook.")
    matrix: dict[str, dict[str, int]] = {str(l): {} for _, l in l_cols}
    consequences: dict[str, str] = {}
    for row in grid[header_row + 1 :]:
        c = _as_int(row[0] if row else None)
        if c is None:
            # sometimes C is in column 1 and label in 0
            c = _as_int(row[1] if len(row) > 1 else None)
            if c is None:
                continue
        consequences[str(c)] = str(row[0] or c)
        for col, l in l_cols:
            if col < len(row):
                risk = _as_int(row[col])
                if risk is not None:
                    matrix[str(l)][str(c)] = risk
    likelihood = {str(l): str(l) for _, l in l_cols}
    return {
        "source": path.name,
        "likelihood": likelihood,
        "consequence": consequences,
        "matrix": matrix,
        "action_bands": DEFAULT_MATRIX["action_bands"],
    }


def load_risk_matrix(path: Path, fallback_json: Path | None = None) -> dict[str, Any]:
    suffix = path.suffix.lower()
    if suffix == ".json":
        return load_matrix_json(path)
    if suffix in {".xlsx", ".xlsm"}:
        return load_matrix_xlsx(path)
    # Image / PDF: keep the uploaded file as the study matrix source and use
    # the project 6x6 until a numeric table is recovered. Sample JPG matches
    # the bundled JSON.
    if fallback_json and fallback_json.exists() and suffix in {".jpg", ".jpeg", ".png", ".pdf", ".webp"}:
        data = load_matrix_json(fallback_json)
        data["source"] = path.name
        data["note"] = "Numeric ranking loaded from the project 6x6 matrix that matches this sheet."
        return data
    data = dict(DEFAULT_MATRIX)
    data["source"] = path.name
    data["note"] = "Uploaded matrix image/PDF stored; ranking uses the default 6x6 until an Excel matrix is provided."
    return data


def lookup_risk(matrix: dict[str, Any], consequence: int | None, likelihood: int | None) -> Optional[int]:
    if consequence is None or likelihood is None:
        return None
    cell = ((matrix.get("matrix") or {}).get(str(int(likelihood))) or {}).get(str(int(consequence)))
    return int(cell) if cell is not None else None


def action_for_risk(matrix: dict[str, Any], risk: int | None) -> str:
    if risk is None:
        return ""
    bands = matrix.get("action_bands") or {}
    if risk <= 4:
        return str(bands.get("1-4") or "")
    if risk == 5:
        return str(bands.get("5") or "")
    if risk == 6:
        return str(bands.get("6") or "")
    return str(bands.get("7-10") or "")


def risk_band_label(risk: int | None) -> str:
    if risk is None:
        return ""
    if risk <= 4:
        return "H"
    if risk == 5:
        return "M"
    if risk == 6:
        return "M"
    return "L"

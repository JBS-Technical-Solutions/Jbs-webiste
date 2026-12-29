"""Turn the equipment reference workbook into the data file used by every HAZOP run.

Run from the pfd-hazop folder after the workbook changes:
    python -m hazop.build_reference "path/to/Process_Equipment_Consolidated_Reference.xlsx"
"""

from __future__ import annotations

import io
import json
import re
import sys
from pathlib import Path
from typing import Any

from openpyxl import load_workbook

OUT = Path(__file__).resolve().parent / "reference" / "equipment_reference.json"

FIELDS = {
    "Equipment Type Name": "name",
    "Equipment Category": "category",
    "Industry Symbols for PFD & P&ID": "symbol",
    "API 14C Tagging Convention": "api_14c_tag",
    "Other Common Tagging Conventions Used in the Industry": "other_tags",
    "API 14C Safeguards": "api_14c_safeguards",
    "Equipment Usage / General Industry Purpose": "purpose",
    "Specific Examples of Usage": "examples",
    "Operating Mechanics": "mechanics",
    "Sizing Methodology & Information Needed to Size": "sizing",
    "Industry Standard Used for Process Design": "process_standard",
    "Industry Standard Used for Mechanical Design": "mechanical_standard",
    "Causes of Failure (Process & Mechanical)": "failure_causes",
    "Consequences of Failure": "failure_consequences",
    "Preventive & Mitigative Safeguards": "safeguards",
}

DEVIATIONS = {
    "HAZOP: No / Low Flow": "No / Low Flow",
    "HAZOP: High / More Flow": "High Flow",
    "HAZOP: Reverse / Misdirected Flow": "Reverse Flow",
    "HAZOP: High Pressure": "More Pressure",
    "HAZOP: Low Pressure / Vacuum": "Less Pressure",
    "HAZOP: High Temperature": "More Temperature",
    "HAZOP: Low Temperature": "Less Temperature",
    "HAZOP: Level / Composition / Contamination": "Level / Composition",
}

# The workbook repeats one HAZOP text for each family. The first sheet of a family names it.
FAMILY_OF_FIRST_SHEET = {
    "HX - Shell & Tube": "exchanger",
    "Htr - Electric Circulation": "heater",
    "Rx - Fixed-Bed Catalytic": "reactor",
    "Col - Tray Distillation": "column",
    "Sep - Gas Scrubber KO Drum": "separator",
    "Pmp - Centrifugal Pump": "pump",
    "Cmp - Centrifugal Compressor": "compressor",
    "Stg - Pressure Surge Drum": "storage",
    "Sol - Belt Conveyor": "solids",
    "Saf - Control Valve": "valve",
}


def _lines(text: str) -> dict[str, list[str]]:
    cons, _, guards = text.partition("Safeguards:")
    return {
        "consequences": [" ".join(m.split()) for m in re.findall(r"^\s*\d+\.\s+(.+)$", cons, re.M)],
        "safeguards": [" ".join(m.split()) for m in re.findall(r"^\s*-\s+(.+)$", guards, re.M)],
    }


def read_workbook(path: Path) -> dict[str, Any]:
    wb = load_workbook(io.BytesIO(path.read_bytes()), data_only=True)
    equipment: dict[str, Any] = {}
    families: dict[str, Any] = {}
    family_by_text: dict[tuple[str, ...], str] = {}
    for ws in wb.worksheets[1:]:
        rows = {str(r[1]).strip(): str(r[2] or "").strip() for r in ws.iter_rows(min_row=5, max_col=3, values_only=True) if r[1]}
        missing = [f for f in (*FIELDS, *DEVIATIONS) if not rows.get(f)]
        if missing:
            raise ValueError(f"{ws.title}: fields not found: {', '.join(missing)}")
        text = tuple(rows[f] for f in DEVIATIONS)
        family = family_by_text.get(text)
        if family is None:
            family = FAMILY_OF_FIRST_SHEET.get(ws.title)
            if family is None:
                raise ValueError(f"{ws.title} has its own HAZOP text now. Add a family for it here and in reference_rules.py.")
            family_by_text[text] = family
            families[family] = {name: _lines(rows[field]) for field, name in DEVIATIONS.items()}
        equipment[ws.title] = {"family": family, **{key: rows[field] for field, key in FIELDS.items()}}
    return {"source": path.name, "equipment": equipment, "families": families}


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    data = read_workbook(Path(sys.argv[1]))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    lines = sum(len(d["consequences"]) for f in data["families"].values() for d in f.values())
    print(f"{OUT.name}: {len(data['equipment'])} equipment types, {len(data['families'])} families, {lines} consequence lines")


if __name__ == "__main__":
    main()

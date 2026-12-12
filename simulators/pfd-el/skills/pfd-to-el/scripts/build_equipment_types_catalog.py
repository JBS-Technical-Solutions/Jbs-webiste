#!/usr/bin/env python3
"""Build equipment_types_catalog.json from Equipment_Types_Summary.docx."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from docx import Document

SKILL = Path(__file__).resolve().parents[1]
DEFAULT_DOCX = (
    Path(__file__).resolve().parents[3]
    / "PFD to Knowledge Graph"
    / "Equipment_Types_Summary-v2.docx"
)
OUT = SKILL / "references" / "equipment_types_catalog.json"


def cell(row, i: int) -> str:
    return row.cells[i].text.strip()


def split_industry_facility(text: str) -> tuple[str | None, str | None]:
    industry = None
    facility = None
    m = re.search(
        r"Industry Standard[^:]*:\s*(.+?)(?:This Facility Convention:|$)",
        text,
        re.S | re.I,
    )
    if m:
        industry = re.sub(r"\s+", " ", m.group(1)).strip(" |")
    m = re.search(r"This Facility Convention:\s*(.+)$", text, re.S | re.I)
    if m:
        facility = re.sub(r"\s+", " ", m.group(1)).strip(" |")
    return industry, facility


def extract_prefixes(convention_text: str | None) -> list[str]:
    if not convention_text:
        return []
    prefs: list[str] = []
    for m in re.finditer(
        r"\b([A-Z]{1,3})-(?:XXX|XXXX|2XX|3XX|4XX|1XX|[0-9Xx]+)",
        convention_text,
    ):
        prefs.append(m.group(1))
    for m in re.finditer(r"\b([A-Z])-[A-Z]", convention_text):
        prefs.append(m.group(1))
    out: list[str] = []
    for x in prefs:
        if x not in out:
            out.append(x)
    return out


def infer_family(name: str, prefixes: list[str]) -> str:
    n = name.lower()
    if any(
        k in n
        for k in (
            "heat exchanger",
            "cooler",
            "condenser",
            "chiller",
            "ache",
            "plate-and-frame",
            "shell-and-tube",
            "solids cooler",
        )
    ):
        if ("fired" in n or "furnace" in n) and "exchanger" not in n:
            return "heater"
        return "exchanger"
    if "fired" in n or "furnace" in n or ("heater" in n and "exchanger" not in n):
        return "heater"
    if "pump" in n:
        return "pump"
    if "compressor" in n or "blower" in n:
        return "compressor"
    if any(k in n for k in ("reactor", "reformer", "regenerator", "combustor", "psa")):
        return "reactor"
    if "filter" in n:
        return "filter"
    if any(
        k in n
        for k in (
            "drum",
            "tank",
            "vessel",
            "separator",
            "decanter",
            "bin",
            "hopper",
            "clarifier",
            "column",
            "tower",
            "absorber",
            "stripper",
            "scrubber",
        )
    ):
        return "vessel"
    if prefixes:
        return {
            "E": "exchanger",
            "H": "exchanger",
            "P": "pump",
            "C": "compressor",
            "K": "compressor",
            "R": "reactor",
            "F": "filter",
            "V": "vessel",
            "T": "vessel",
            "S": "vessel",
            "D": "vessel",
            "M": "other",
        }.get(prefixes[0], "other")
    return "other"


def keywords_from_name(name: str) -> list[str]:
    stop = {"and", "or", "the", "a", "an", "with", "for", "of", "to", "in"}
    parts = re.split(r"[^A-Za-z0-9]+", name.lower())
    return [p for p in parts if p and p not in stop and len(p) > 2]


def hmb_level_of(hmb: str) -> str | None:
    m = re.match(r"([A-Z][A-Z /]+?)\s*\(", hmb)
    if m:
        return m.group(1).strip()
    u = hmb.upper()
    if u.startswith("COMPLETE"):
        return "COMPLETE"
    if u.startswith("PARTIAL"):
        return "PARTIAL"
    if u.startswith("INSUFFICIENT"):
        return "INSUFFICIENT"
    if u.startswith("NOT IN"):
        return "NOT_IN_HMB"
    if u.startswith("MOSTLY"):
        return "MOSTLY_COMPLETE"
    return None


def build(docx: Path) -> dict:
    doc = Document(str(docx))
    table = doc.tables[0]
    rows = []
    for row in table.rows[1:]:
        num = cell(row, 0)
        if not num or not num.isdigit():
            continue
        etype = re.sub(r"\s+", " ", cell(row, 1).replace("\n", " ")).strip()
        principle = cell(row, 2)
        hmb = cell(row, 3)
        tagging = cell(row, 5)
        industry, facility = split_industry_facility(tagging)
        prefixes = extract_prefixes(facility) or extract_prefixes(industry)
        how = None
        m = re.search(r"How It Works:\s*(.+?)(?:How Sized:|$)", principle, re.S | re.I)
        if m:
            how = re.sub(r"\s+", " ", m.group(1)).strip()
        rows.append(
            {
                "id": int(num),
                "equipment_type": etype,
                "family": infer_family(etype, prefixes),
                "how_it_works": how,
                "hmb_sufficiency": hmb_level_of(hmb),
                "hmb_notes": re.sub(r"\s+", " ", hmb.replace("\n", " "))[:500],
                "industry_tagging": industry,
                "facility_tagging": facility,
                "tag_prefixes": prefixes,
                "name_keywords": keywords_from_name(etype),
                "times_used": re.sub(r"\s+", " ", cell(row, 6).replace("\n", " ")).strip()
                or None,
            }
        )
    return {
        "schema_version": "1.0",
        "source": docx.name,
        "title": "Equipment purpose and working principle",
        "equipment_types": rows,
        "notes": [
            "Catalog of equipment types for PFD→Equipment List recognition.",
            "Used to infer Type Name / kind / family from tag prefixes and PFD legend names.",
            "Does not invent HMB values; only helps identity and capacity-family routing.",
        ],
    }


def main() -> int:
    docx = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_DOCX
    if not docx.exists():
        print(f"error: missing {docx}", file=sys.stderr)
        return 2
    data = build(docx)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, indent=2), encoding="utf-8")
    print(f"wrote {OUT} ({len(data['equipment_types'])} types)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

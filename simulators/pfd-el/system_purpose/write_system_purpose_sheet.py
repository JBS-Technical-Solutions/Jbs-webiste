#!/usr/bin/env python3
"""Step 13 — append a new ``System Purpose`` sheet (do not touch other sheets).

Sections:
  - title + review note
  - overall purpose
  - facility purpose (all areas combined; no Area labels in the text)
  - process summary
  - area purpose summary
  - inputs / outputs
  - equipment roles table
  - assumptions
  - confidence
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from openpyxl import load_workbook
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter


def _sheet_layout() -> dict[str, Any]:
    try:
        from load_config import load_config

        return load_config("sheet_layout")
    except Exception:  # noqa: BLE001
        return {
            "sheet_name": "System Purpose",
            "review_note": (
                "Auto-generated system purpose — engineer review required. "
                "Existing Equip List / KG / purpose sheets were not modified."
            ),
            "sections": {
                "overall_purpose": "1. Overall purpose",
                "facility_purpose": "1b. Facility purpose",
                "process_summary": "2. Process summary",
                "area_purpose_summary": "2b. Area purpose summary",
                "inputs": "3. Inputs",
                "outputs": "4. Outputs",
                "side_streams": "4b. Side streams",
                "calculated_numbers": "5. Calculated numbers",
                "optional_notes": "6. Optional notes",
                "equipment_roles": "7. Equipment roles",
                "assumptions": "8. Assumptions",
                "confidence": "9. Confidence",
            },
            "equipment_role_headers": [
                "Tag",
                "Name",
                "Type",
                "Role",
                "Rule ID",
                "Evidence",
                "Unknown?",
            ],
            "empty_bullet": "(none)",
            "validation_failed_note": (
                "Validation reported failures — see Assumptions (pipeline did not stop)."
            ),
            "confidence_line": "Level: {level}  |  Score: {score}  |  {rationale}",
        }


_LAYOUT = _sheet_layout()
SHEET_NAME = str(_LAYOUT.get("sheet_name") or "System Purpose")
REVIEW_NOTE = str(
    _LAYOUT.get("review_note")
    or (
        "Auto-generated system purpose — engineer review required. "
        "Existing Equip List / KG / purpose sheets were not modified."
    )
)


def _load(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _replace_or_create_sheet(wb, title: str):
    if title in wb.sheetnames:
        del wb[title]
    return wb.create_sheet(title)


def _autosize(ws, max_width: int = 80) -> None:
    for col in ws.columns:
        letter = get_column_letter(col[0].column)
        width = 14
        for cell in col[:120]:
            if cell.value is not None:
                width = max(width, min(max_width, len(str(cell.value)) + 2))
        ws.column_dimensions[letter].width = width


def _write_section_header(ws, row: int, title: str) -> int:
    cell = ws.cell(row, 1, title)
    cell.font = Font(bold=True, size=12)
    return row + 1


def _write_paragraph(ws, row: int, text: str) -> int:
    cell = ws.cell(row, 1, text or "")
    cell.alignment = Alignment(wrap_text=True, vertical="top")
    ws.row_dimensions[row].height = max(30, min(120, 15 * (1 + len(text or "") // 80)))
    return row + 1


def _write_process_summary_layout_b(
    ws,
    row: int,
    *,
    by_pfd: list[dict[str, Any]],
    fallback: str,
) -> int:
    """Layout B: side-by-side columns — one PFD header + summary cell per column."""
    bold = Font(bold=True)
    wrap = Alignment(wrap_text=True, vertical="top")
    items = [
        x
        for x in (by_pfd or [])
        if isinstance(x, dict) and (x.get("process_summary") or "").strip()
    ]
    if not items:
        return _write_paragraph(ws, row, fallback)

    max_len = 0
    for c, item in enumerate(items, 1):
        label = str(item.get("label") or f"PFD {c}").strip()
        cell = ws.cell(row, c, label)
        cell.font = bold
        cell.alignment = wrap
    row += 1
    for c, item in enumerate(items, 1):
        summary = str(item.get("process_summary") or "").strip()
        cell = ws.cell(row, c, summary)
        cell.alignment = wrap
        max_len = max(max_len, len(summary))
    ws.row_dimensions[row].height = max(
        80, min(260, 14 * (1 + max_len // max(40, 18 * max(1, len(items)))))
    )
    row += 1
    for c in range(1, len(items) + 1):
        letter = get_column_letter(c)
        ws.column_dimensions[letter].width = max(
            ws.column_dimensions[letter].width or 12, 42
        )
    return row


def _write_bullets(ws, row: int, lines: list[str]) -> int:
    for line in lines:
        ws.cell(row, 1, f"• {line}")
        ws.cell(row, 1).alignment = Alignment(wrap_text=True)
        row += 1
    return row


def build_sheet_payload(
    *,
    validation: Optional[dict[str, Any]] = None,
    sentences: Optional[dict[str, Any]] = None,
    roles: Optional[dict[str, Any]] = None,
    confidence: Optional[dict[str, Any]] = None,
    system_type: Optional[dict[str, Any]] = None,
    area_purpose_summaries: Optional[list[dict[str, str]]] = None,
    facility_purpose: Optional[str] = None,
) -> dict[str, Any]:
    """Assemble content for the sheet from Step 11/12 (+ fallbacks)."""
    validation = validation or {}
    sentences = sentences or {}
    roles = roles or {}
    confidence = confidence or {}
    system_type = system_type or {}
    area_purpose_summaries = list(area_purpose_summaries or [])
    facility_purpose_text = (facility_purpose or "").strip()
    if not facility_purpose_text:
        try:
            from build_area_purpose_summaries import build_facility_purpose_summary

            facility_purpose_text = build_facility_purpose_summary(
                area_purpose_summaries
            )
        except Exception:  # noqa: BLE001
            facility_purpose_text = ""

    ready = validation.get("sheet_ready") or {}
    match = (system_type.get("match") or {}) if system_type else {}

    title = (
        ready.get("system_name")
        or sentences.get("system_name")
        or match.get("system_display_name")
        or match.get("system_type_name")
        or (system_type.get("drawing") or {}).get("name")
        or "System Purpose"
    )
    drawing_number = (system_type.get("drawing") or {}).get("number")

    overall = ready.get("overall_purpose") or sentences.get("overall_purpose") or ""
    process = ready.get("process_summary") or sentences.get("process_summary") or ""
    process_segments = (
        ready.get("process_summary_segments")
        or sentences.get("process_summary_segments")
        or []
    )
    process_by_pfd = (
        ready.get("process_summary_by_pfd")
        or sentences.get("process_summary_by_pfd")
        or []
    )
    inputs = ready.get("inputs") or sentences.get("inputs") or []
    outputs = ready.get("outputs") or sentences.get("outputs") or []
    sides = ready.get("side_streams") or sentences.get("side_streams") or []
    optional = ready.get("optional_lines") or sentences.get("optional_lines") or []
    number_lines = (
        ready.get("calculated_number_sentences")
        or sentences.get("calculated_number_sentences")
        or []
    )

    assumptions = list(ready.get("Assumptions") or validation.get("Assumptions") or [])
    # also roles assumptions
    for a in roles.get("assumptions") or []:
        if a not in assumptions:
            assumptions.append(a)

    conf = ready.get("confidence") or {
        "level": confidence.get("level"),
        "score": confidence.get("score"),
        "rationale": confidence.get("rationale"),
    }

    role_rows = []
    for r in roles.get("equipment_roles") or []:
        role_rows.append(
            [
                r.get("tag"),
                r.get("name"),
                r.get("type_raw") or r.get("canonical_type"),
                r.get("role"),
                r.get("rule_id"),
                "; ".join(r.get("evidence") or []),
                "yes" if r.get("flag_unknown") else "no",
            ]
        )

    return {
        "title": title,
        "drawing_number": drawing_number,
        "review_note": REVIEW_NOTE,
        "overall_purpose": overall,
        "facility_purpose": facility_purpose_text,
        "process_summary": process,
        "process_summary_segments": process_segments,
        "process_summary_by_pfd": process_by_pfd,
        "area_purpose_summaries": area_purpose_summaries,
        "inputs": inputs,
        "outputs": outputs,
        "side_streams": sides,
        "optional_lines": [
            (x.get("text") if isinstance(x, dict) else str(x)) for x in optional
        ],
        "calculated_number_sentences": number_lines,
        "equipment_roles": role_rows,
        "assumptions": assumptions,
        "confidence": conf,
        "validation_passed": validation.get("passed"),
    }


def write_system_purpose_sheet(excel_path: Path, payload: dict[str, Any]) -> Path:
    """Append/replace only the System Purpose sheet; leave all others untouched."""
    excel_path = Path(excel_path)
    if not excel_path.exists():
        raise FileNotFoundError(excel_path)

    layout = _sheet_layout()
    sheet_name = str(layout.get("sheet_name") or SHEET_NAME)
    sections = dict(layout.get("sections") or {})
    empty = str(layout.get("empty_bullet") or "(none)")

    wb = load_workbook(excel_path)
    existing = list(wb.sheetnames)
    ws = _replace_or_create_sheet(wb, sheet_name)

    bold = Font(bold=True)
    row = 1
    title = payload.get("title") or "System Purpose"
    dn = payload.get("drawing_number")
    header = title if not dn else f"{title} ({dn})"
    ws.cell(row, 1, header).font = Font(bold=True, size=14)
    row += 1
    ws.cell(row, 1, payload.get("review_note") or layout.get("review_note") or REVIEW_NOTE)
    row += 2

    row = _write_section_header(ws, row, sections.get("overall_purpose") or "1. Overall purpose")
    row = _write_paragraph(ws, row, str(payload.get("overall_purpose") or ""))
    row += 1

    row = _write_section_header(
        ws, row, sections.get("facility_purpose") or "1b. Facility purpose"
    )
    row = _write_paragraph(ws, row, str(payload.get("facility_purpose") or ""))
    row += 1

    row = _write_section_header(ws, row, sections.get("process_summary") or "2. Process summary")
    row = _write_process_summary_layout_b(
        ws,
        row,
        by_pfd=list(payload.get("process_summary_by_pfd") or []),
        fallback=str(payload.get("process_summary") or ""),
    )
    row += 1

    # Area purpose summary — one column per facility area / module
    area_rows = list(payload.get("area_purpose_summaries") or [])
    row = _write_section_header(
        ws,
        row,
        sections.get("area_purpose_summary") or "2b. Area purpose summary",
    )
    if area_rows:
        wrap = Alignment(wrap_text=True, vertical="top")
        for c, item in enumerate(area_rows, 1):
            area_name = (
                item.get("area")
                if isinstance(item, dict)
                else str(item)
            )
            cell = ws.cell(row, c, area_name or f"Area {c}")
            cell.font = bold
            cell.alignment = wrap
        row += 1
        # Description row — each column is that area's full summary
        max_len = 0
        for c, item in enumerate(area_rows, 1):
            summary = (
                item.get("summary")
                if isinstance(item, dict)
                else ""
            )
            cell = ws.cell(row, c, summary or "")
            cell.alignment = wrap
            max_len = max(max_len, len(str(summary or "")))
        # Tall row so wrapped multi-area text is readable
        ws.row_dimensions[row].height = max(
            60, min(220, 14 * (1 + max_len // max(40, 20 * max(1, len(area_rows)))))
        )
        row += 1
        # Widen area columns a bit beyond default autosize
        for c in range(1, len(area_rows) + 1):
            letter = get_column_letter(c)
            ws.column_dimensions[letter].width = max(
                ws.column_dimensions[letter].width or 12, 36
            )
    else:
        row = _write_paragraph(
            ws,
            row,
            f"{empty} — no equipment / area grouping available on this workbook.",
        )
    row += 1

    row = _write_section_header(ws, row, sections.get("inputs") or "3. Inputs")
    inputs = list(payload.get("inputs") or [])
    row = _write_bullets(ws, row, [str(x) for x in inputs] or [empty])
    row += 1

    row = _write_section_header(ws, row, sections.get("outputs") or "4. Outputs")
    outputs = list(payload.get("outputs") or [])
    row = _write_bullets(ws, row, [str(x) for x in outputs] or [empty])
    sides = list(payload.get("side_streams") or [])
    if sides:
        row = _write_section_header(ws, row, sections.get("side_streams") or "4b. Side streams")
        row = _write_bullets(ws, row, [str(x) for x in sides])
    row += 1

    nums = list(payload.get("calculated_number_sentences") or [])
    if nums:
        row = _write_section_header(
            ws, row, sections.get("calculated_numbers") or "5. Calculated numbers"
        )
        row = _write_bullets(ws, row, [str(x) for x in nums])
        row += 1

    opt = list(payload.get("optional_lines") or [])
    if opt:
        row = _write_section_header(ws, row, sections.get("optional_notes") or "6. Optional notes")
        row = _write_bullets(ws, row, [str(x) for x in opt])
        row += 1

    row = _write_section_header(ws, row, sections.get("equipment_roles") or "7. Equipment roles")
    headers = list(
        layout.get("equipment_role_headers")
        or ["Tag", "Name", "Type", "Role", "Rule ID", "Evidence", "Unknown?"]
    )
    for c, h in enumerate(headers, 1):
        ws.cell(row, c, h).font = bold
    row += 1
    for erow in payload.get("equipment_roles") or []:
        for c, v in enumerate(erow, 1):
            ws.cell(row, c, v)
            ws.cell(row, c).alignment = Alignment(wrap_text=True, vertical="top")
        row += 1
    row += 1

    # Assumptions / Confidence sections intentionally omitted from the sheet
    # (flags remain in pipeline JSON artifacts when needed).

    row += 1
    try:
        from load_config import config_versions

        vers = config_versions()
        ws.cell(
            row,
            1,
            f"Config package {vers.get('package_version')} | Generated at: {datetime.now(timezone.utc).isoformat()}",
        )
    except Exception:  # noqa: BLE001
        ws.cell(row, 1, f"Generated at: {datetime.now(timezone.utc).isoformat()}")

    _autosize(ws)
    # Side-by-side Process Summary / Area columns must stay readable widths.
    pfd_n = len(
        [
            x
            for x in (payload.get("process_summary_by_pfd") or [])
            if isinstance(x, dict) and (x.get("process_summary") or "").strip()
        ]
    )
    area_n = len(list(payload.get("area_purpose_summaries") or []))
    for c in range(1, max(pfd_n, area_n) + 1):
        letter = get_column_letter(c)
        ws.column_dimensions[letter].width = 42
    # Ensure we did not drop other sheets
    for name in existing:
        if name != sheet_name and name not in wb.sheetnames:
            raise RuntimeError(f"Existing sheet disappeared unexpectedly: {name}")

    wb.save(excel_path)
    return excel_path


def resolve_default(out_dir: Path, suffix: str) -> Optional[Path]:
    cands = sorted(out_dir.glob(f"*_{suffix}.json"))
    return cands[-1] if cands else None


def load_artifacts(out_dir: Path) -> dict[str, Any]:
    def maybe(suffix: str) -> dict[str, Any]:
        p = resolve_default(out_dir, suffix)
        return _load(p) if p and p.exists() else {}

    return {
        "validation": maybe("validation"),
        "sentences": maybe("sentences_with_numbers") or maybe("filled_sentences"),
        "roles": maybe("refined_roles"),
        "confidence": maybe("confidence"),
        "system_type": maybe("system_type"),
    }


def main(argv: Optional[list[str]] = None) -> int:
    here = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description="Step 13: write System Purpose sheet.")
    parser.add_argument("--excel", type=Path, required=True, help="Equipment List workbook")
    parser.add_argument(
        "--artifacts-dir",
        type=Path,
        default=None,
        help="Folder with Step 6–12 JSON (default: system purpose/outputs)",
    )
    args = parser.parse_args(argv)

    excel = args.excel.resolve()
    out_dir = (args.artifacts_dir or (here / "outputs")).resolve()
    arts = load_artifacts(out_dir)
    payload = build_sheet_payload(**arts)
    write_system_purpose_sheet(excel, payload)
    print(f"Wrote sheet '{SHEET_NAME}' → {excel}")
    print(f"title={payload.get('title')!r} assumptions={len(payload.get('assumptions') or [])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

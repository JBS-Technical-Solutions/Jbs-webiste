"""Write the HAZOP worksheet Excel."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill, Border, Side
from openpyxl.utils import get_column_letter

from .intermediate_sheets import add_intermediate_sheets
from .process_sheets import add_process_sheets

HEADERS = [
    "Deviation",
    "Causes",
    "Consequences",
    "Safeguards",
    "Tag",
    "Safety Indication",
    "C",
    "L",
    "Risk",
    "Recommendation",
]


CONTENT_GROUPS = (("equipment", "Equipment"), ("valves", "Valve"), ("instruments", "Instrument"), ("lines", "Line"))


def _contents_text(node: dict[str, Any]) -> str:
    """What the coloured marking covers. Empty for nodes the program built itself."""
    mark = node.get("color_node") or {}
    if not node.get("color") or not mark:
        return ""
    sheets = ", ".join(str(s.get("drawing") or f"page {s.get('page')}") for s in mark.get("sheets") or [])
    lines = [f"{node['color']} marking on: {sheets}"]
    for key, label in CONTENT_GROUPS:
        tags = [str(v.get("tag") or v.get("line_number")) for v in mark.get(key) or []]
        if tags:
            lines.append(f"{label}: {', '.join(sorted(dict.fromkeys(tags)))}")
    if node.get("streams"):
        lines.append(f"PFD streams: {', '.join(str(s) for s in node['streams'])}")
    return "\n".join(lines)


def _contents_sheet(wb: Workbook, nodes: list[dict[str, Any]], fill: PatternFill, font: Font) -> None:
    """One row per item in each coloured node, then its sheet connections and points to check. Other nodes list only their points to check."""
    if not any(n.get("color") or n.get("review") for n in nodes):
        return
    ws = wb.create_sheet("Node Contents")
    ws.append(["Node", "Colour", "Type", "Tag", "P&ID page", "Drawing", "Status"])
    for node in nodes:
        mark = node.get("color_node") or {}
        if not node.get("color"):
            for text in node.get("review") or []:
                ws.append([node.get("node_id"), None, "Check", None, None, None, text])
            continue
        head = [node.get("node_id"), node.get("color")]
        drawing = {s.get("page"): s.get("drawing") for s in mark.get("sheets") or []}
        for key, label in CONTENT_GROUPS:
            for v in mark.get(key) or []:
                status = "Near the marking - check" if v.get("sure") is False else "In node"
                ws.append([*head, label, v.get("tag") or v.get("line_number"), v.get("page"), drawing.get(v.get("page")), status])
        for stream in node.get("streams") or []:
            ws.append([*head, "PFD stream", stream, None, None, "In node"])
        for j in mark.get("connections") or []:
            via = f"through drawing {j['through']}, not marked" if j.get("through") else f"connector {j.get('number') or 'number not read'}"
            ws.append([*head, "Sheet connection", f"page {j.get('from_page')} to page {j.get('to_page')}", None, None, f"{j.get('service') or ''} {via}".strip()])
        for text in [*(mark.get("review") or []), *(node.get("review") or [])]:
            ws.append([*head, "Check", None, None, None, text])
    for cell in ws[1]:
        cell.fill = fill
        cell.font = font
    for col, width in zip("ABCDEFG", (12, 12, 18, 30, 11, 28, 90)):
        ws.column_dimensions[col].width = width
    ws.freeze_panes = "A2"


def _lines(text: object, width: int) -> int:
    return sum(len(part) // width + 1 for part in str(text or "").split("\n"))


def _merge_down(ws, start: int, column: int, span: int) -> None:
    if span > 1:
        ws.merge_cells(start_row=start, start_column=column, end_row=start + span - 1, end_column=column)
        ws.cell(start, column).alignment = Alignment(wrap_text=True, vertical="top", horizontal="center" if column == 6 else "left")


def _merge_worksheet(ws, start: int, rows: list[dict[str, Any]]) -> None:
    """Cause, consequence and ranking cells span the safeguard rows that belong to them."""
    index = 0
    while index < len(rows):
        deviation = rows[index].get("deviation")
        end = index + 1
        while end < len(rows) and rows[end].get("deviation") == deviation:
            end += 1
        _merge_down(ws, start + index, 1, end - index)
        index = end
    for index, row in enumerate(rows):
        cause_span = int(row.get("cause_span") or 0)
        if cause_span > 1:
            _merge_down(ws, start + index, 2, cause_span)
        cons_span = int(row.get("cons_span") or 0)
        if cons_span > 1:
            for column in (3, 6, 7, 8, 9, 10):
                _merge_down(ws, start + index, column, cons_span)


def _fit_merged(ws, start: int, rows: list[dict[str, Any]]) -> None:
    """Excel does not grow rows for merged cells, so make room for the safeguards of this cause."""
    need = max(_lines(rows[0].get("safeguards"), 52), _lines(rows[0].get("causes"), 40), _lines(rows[0].get("tag"), 20))
    have = [max(_lines(row.get("consequences"), 52), _lines(row.get("recommendation"), 34)) for row in rows]
    if need <= sum(have):
        return
    extra = -(-(need - sum(have)) // len(rows))
    for i, lines in enumerate(have):
        ws.row_dimensions[start + i].height = min(409, 15 * (lines + extra))


def write_workbook(
    path: Path,
    *,
    job: str,
    nodes: list[dict[str, Any]],
    rows: list[dict[str, Any]],
    matrix: dict[str, Any],
    sources: dict[str, str],
    work: Path | None = None,
) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "HAZOP Worksheet"
    accent = PatternFill("solid", fgColor="F47A00")
    head_font = Font(bold=True, color="FFFFFF")
    thin = Border(
        left=Side(style="thin", color="ECE3D9"),
        right=Side(style="thin", color="ECE3D9"),
        top=Side(style="thin", color="ECE3D9"),
        bottom=Side(style="thin", color="ECE3D9"),
    )
    ws["A1"] = "HAZOP Worksheet"
    ws["A1"].font = Font(bold=True, size=16, color="1D1612")
    ws["A2"] = f"Job: {job}"
    ws["A3"] = (
        f"PFD: {sources.get('pfd','')} · P&ID: {sources.get('pid','')} · "
        f"Spec: {sources.get('spec','')} · Risk matrix: {sources.get('matrix','')}"
    )
    ws["A4"] = "Machine-assisted draft — engineer review required before the worksheet is used as a study record."
    label_fill = PatternFill("solid", fgColor="FBE7D3")
    r = 6
    rows_by_node: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        rows_by_node.setdefault(str(row.get("node_id") or ""), []).append(row)
    for node in nodes:
        ws.cell(r, 1, f"{node.get('node_id')}  {node.get('name') or ''}").font = Font(bold=True, size=13, color="1D1612")
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=10)
        r += 1
        for label, value in (
            ("Node Description", node.get("node_description") or node.get("design_intent") or ""),
            ("Design Intent", node.get("design_intent") or ""),
        ):
            lab = ws.cell(r, 1, label)
            lab.font = Font(bold=True, color="1D1612")
            lab.fill = label_fill
            lab.alignment = Alignment(wrap_text=True, vertical="top")
            ws.merge_cells(start_row=r, start_column=2, end_row=r, end_column=10)
            cell = ws.cell(r, 2, value)
            cell.alignment = Alignment(wrap_text=True, vertical="top")
            lines = max(2, (len(str(value)) // 140) + 1)
            ws.row_dimensions[r].height = 18 * lines + 12
            r += 1
        lab = ws.cell(r, 1, "Design Conditions")
        lab.font = Font(bold=True, color="1D1612")
        lab.fill = label_fill
        lab.alignment = Alignment(wrap_text=True, vertical="top")
        ws.merge_cells(start_row=r, start_column=2, end_row=r, end_column=10)
        paragraph = node.get("design_conditions_text") or ""
        if not paragraph:
            bits = []
            for cond in node.get("design_conditions") or []:
                bits.append(
                    f"{cond.get('tag')} {cond.get('name') or ''}".strip()
                    + f" operates at {cond.get('operating_pressure')} and {cond.get('operating_temperature')}, "
                    + f"and is designed for {cond.get('design_pressure')} and {cond.get('design_temperature')}."
                )
            paragraph = " ".join(bits) or "Not stated on the PFD or P&ID."
        cell = ws.cell(r, 2, paragraph)
        cell.alignment = Alignment(wrap_text=True, vertical="top")
        ws.row_dimensions[r].height = 72
        contents = _contents_text(node)
        if contents:
            r += 1
            lab = ws.cell(r, 1, "Node Contents (P&ID)")
            lab.font = Font(bold=True, color="1D1612")
            lab.fill = label_fill
            lab.alignment = Alignment(wrap_text=True, vertical="top")
            ws.merge_cells(start_row=r, start_column=2, end_row=r, end_column=10)
            cell = ws.cell(r, 2, contents)
            cell.alignment = Alignment(wrap_text=True, vertical="top")
            ws.row_dimensions[r].height = min(400, 16 * sum(len(line) // 150 + 1 for line in contents.split("\n")) + 8)
        r += 2
        for col, header in enumerate(HEADERS, start=1):
            cell = ws.cell(r, col, header)
            cell.fill = accent
            cell.font = head_font
            cell.alignment = Alignment(wrap_text=True, vertical="center")
        ws.row_dimensions[r].height = 22
        r += 1
        prev_group = None
        node_rows = rows_by_node.get(str(node.get("node_id") or ""), [])
        body = r
        for row in node_rows:
            group = (row.get("node_id") or row.get("tag_eq") or row.get("node"), row.get("deviation"))
            deviation = row.get("deviation") if group != prev_group else ""
            prev_group = group
            values = [
                deviation,
                row.get("causes"),
                row.get("consequences"),
                row.get("safeguards"),
                row.get("tag"),
                row.get("safety_indication"),
                row.get("c"),
                row.get("l"),
                row.get("risk_display") or row.get("risk"),
                row.get("recommendation"),
            ]
            for c_i, value in enumerate(values, start=1):
                cell = ws.cell(r, c_i, value)
                cell.alignment = Alignment(
                    wrap_text=True,
                    vertical="top",
                    horizontal="center" if c_i == 6 else "left",
                )
                cell.border = thin
            lines = max(_lines(row.get("consequences"), 52), _lines(row.get("safeguards"), 52), _lines(row.get("recommendation"), 34), 2)
            ws.row_dimensions[r].height = min(409, 15 * lines + 6)
            r += 1
        _merge_worksheet(ws, body, node_rows)
        r += 1
    widths = [22, 42, 54, 56, 22, 16, 6, 6, 10, 36]
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = "A6"

    ns = wb.create_sheet("Node Summary")
    ns.append(["Node", "Tag", "Name", "Kind", "Design intent", "Op P (psig)", "Des P (psig)", "Op T (°F)", "Des T (°F)", "P&ID match"])
    for node in nodes:
        ns.append(
            [
                node.get("node_id"),
                node.get("tag"),
                node.get("name"),
                node.get("kind"),
                node.get("design_intent"),
                node.get("operating_pressure_psig"),
                node.get("design_pressure_psig"),
                node.get("operating_temperature_F"),
                node.get("design_temp_f"),
                "yes" if node.get("matched_pid") else "review",
            ]
        )

    _contents_sheet(wb, nodes, accent, head_font)

    rm = wb.create_sheet("Risk Matrix")
    rm["A1"] = f"Source: {matrix.get('source')}"
    rm["A2"] = "Risk = matrix[L][C]"
    c_keys = sorted({c for row in (matrix.get("matrix") or {}).values() for c in row}, key=lambda x: int(x))
    l_keys = sorted((matrix.get("matrix") or {}).keys(), key=lambda x: int(x))
    rm.cell(4, 1, "L \\ C")
    for i, c in enumerate(c_keys, start=2):
        rm.cell(4, i, int(c))
    for r_i, l in enumerate(l_keys, start=5):
        rm.cell(r_i, 1, int(l))
        for c_i, c in enumerate(c_keys, start=2):
            rm.cell(r_i, c_i, ((matrix.get("matrix") or {}).get(l) or {}).get(c))

    if work is not None:
        add_intermediate_sheets(wb, work)
    add_process_sheets(wb, job=job, sources=sources)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)

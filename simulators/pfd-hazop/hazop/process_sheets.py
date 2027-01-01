"""Explanation sheets added to every HAZOP workbook after the study sheets."""

from __future__ import annotations

from typing import Any

from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.workbook.workbook import Workbook

ACCENT = PatternFill("solid", fgColor="F47A00")
HEAD = Font(bold=True, color="FFFFFF", size=11)
TITLE = Font(bold=True, size=16, color="1D1612")
LABEL = PatternFill("solid", fgColor="FBE7D3")
INK = Font(color="1D1612", size=11)
BOLD = Font(bold=True, color="1D1612", size=11)
THIN = Border(
    left=Side(style="thin", color="ECE3D9"),
    right=Side(style="thin", color="ECE3D9"),
    top=Side(style="thin", color="ECE3D9"),
    bottom=Side(style="thin", color="ECE3D9"),
)
WRAP = Alignment(wrap_text=True, vertical="top")

PROCESS_SHEETS = (
    "00 Cover",
    "01 Documents",
    "02 Intermediate file",
    "03 Knowledge graph",
    "04 Steps before graph",
    "05 Graph to HAZOP",
    "06 Nodes",
    "07 Worksheet columns",
    "08 Causes consequences",
    "09 Safeguards and risk",
    "10 Numbering layout",
    "11 Excel output",
    "12 Graph to HAZOP use",
)


def _write_sheet(wb: Workbook, title: str, headers: list[str], rows: list[list[Any]], widths: list[int]) -> None:
    ws = wb.create_sheet(title)
    ws["A1"] = title
    ws["A1"].font = TITLE
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(headers))
    ws.row_dimensions[1].height = 24
    for col, header in enumerate(headers, start=1):
        cell = ws.cell(3, col, header)
        cell.fill = ACCENT
        cell.font = HEAD
        cell.alignment = Alignment(wrap_text=True, vertical="center")
    ws.row_dimensions[3].height = 22
    ws.freeze_panes = "A4"
    ws.auto_filter.ref = f"A3:{get_column_letter(len(headers))}{3 + len(rows)}"
    for r_i, row in enumerate(rows, start=4):
        longest = 1
        for c_i, value in enumerate(row, start=1):
            cell = ws.cell(r_i, c_i, value)
            cell.font = BOLD if c_i == 1 else INK
            cell.alignment = WRAP
            cell.border = THIN
            if c_i == 1:
                cell.fill = LABEL
            text = "" if value is None else str(value)
            longest = max(longest, text.count("\n") + 1, (len(text) // max(widths[c_i - 1], 12)) + 1)
        ws.row_dimensions[r_i].height = min(120, 16 * longest + 8)
    for i, width in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = width
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.oddHeader.left.text = "HAZOP process explanation"


def add_process_sheets(wb: Workbook, *, job: str, sources: dict[str, str]) -> None:
    """Append the process explanation sheets. The HAZOP Worksheet stays the first sheet."""
    pfd = sources.get("pfd") or ""
    pid = sources.get("pid") or ""
    spec = sources.get("spec") or ""
    matrix = sources.get("matrix") or ""

    cover = wb.create_sheet("00 Cover")
    cover["A1"] = "How the HAZOP sheet is built"
    cover["A1"].font = TITLE
    cover.merge_cells("A1:B1")
    cover["A3"] = (
        "These sheets explain which intermediate file is written after the uploaded documents are read, "
        "what that file contains, and the sequence that turns the knowledge graph into each HAZOP worksheet column."
    )
    cover["A3"].alignment = WRAP
    cover.merge_cells("A3:B3")
    cover.row_dimensions[3].height = 48
    cover["A5"] = "Sheet"
    cover["B5"] = "What this sheet contains"
    cover["A5"].fill = ACCENT
    cover["B5"].fill = ACCENT
    cover["A5"].font = HEAD
    cover["B5"].font = HEAD
    contents = [
        ("01 Documents", "The four files taken from the user, and the information read from each file."),
        ("02 Intermediate file", "The extract is written first, then the knowledge graph. The HAZOP sheet is built from the graph."),
        ("03 Knowledge graph", "The sections, nodes, and edges inside hazop_kg.json."),
        ("04 Steps before graph", "The sequential steps from reading the documents to writing the knowledge graph."),
        ("05 Graph to HAZOP", "The sequential steps from reading the knowledge graph to writing the HAZOP rows."),
        ("06 Nodes", "How the node, node description, design intent, and design conditions are built."),
        ("07 Worksheet columns", "Where the information in each HAZOP worksheet column comes from."),
        ("08 Causes consequences", "How deviations, causes, and consequences are written."),
        ("09 Safeguards and risk", "How safeguards, Safety Indication, C, L, Risk, and Recommendation are filled."),
        ("10 Numbering layout", "Serial numbers, Refer to, and the layout that shows each cause and consequence once."),
        ("11 Excel output", "The study sheets and explanation sheets in this workbook."),
        ("12 Graph to HAZOP use", "How each section of the knowledge graph is used to build the HAZOP sheet."),
    ]
    for i, (name, text) in enumerate(contents, start=6):
        cover.cell(i, 1, name).font = BOLD
        cover.cell(i, 1).fill = LABEL
        cover.cell(i, 1).alignment = WRAP
        cover.cell(i, 1).border = THIN
        cover.cell(i, 2, text).font = INK
        cover.cell(i, 2).alignment = WRAP
        cover.cell(i, 2).border = THIN
        cover.row_dimensions[i].height = 32
    cover["A19"] = "Files for this study"
    cover["A19"].font = BOLD
    cover["A20"] = f"Job: {job}"
    cover["A21"] = f"PFD: {pfd}"
    cover["A22"] = f"P&ID: {pid}"
    cover["A23"] = f"Piping spec: {spec}"
    cover["A24"] = f"Risk matrix: {matrix}"
    cover["A25"] = "File read before the HAZOP sheet is built: work/<job_id>/kg/hazop_kg.json"
    cover["A26"] = "Reading result written before the graph: work/<job_id>/extract/hazop_extract.json"
    cover["A27"] = "Engineer review is required. This is a machine-assisted draft, not the final study record."
    cover.column_dimensions["A"].width = 28
    cover.column_dimensions["B"].width = 110
    cover.row_dimensions[1].height = 24

    _write_sheet(
        wb,
        "01 Documents",
        ["Step", "Document", "File in this study", "Information taken from it", "Where HAZOP uses it"],
        [
            ["1", "PFD", pfd, "Equipment tags and names, streams, inlet and outlet connectors, valves shown on the PFD, and stream operating conditions when they are written on the drawing.", "Node flow path, equipment sequence, node description, design intent, and fluid."],
            ["2", "P&ID", pid, "Equipment, valves, instruments, lines, design pressure and design temperature, alarm marks, interlocks, and colour-coded node markings when the engineer has marked them.", "Valve or plug triggers in causes, safeguards, tags, design conditions, and colour nodes."],
            ["3", "Piping specification", spec, "Each piping class: service, rating, material, design temperature, and design pressure.", "The design limit of a line when the P&ID header does not state a design value."],
            ["4", "Risk matrix", matrix, "Consequence C, likelihood L, and the risk number. Action bands when the matrix includes them.", "Risk from C and L. The Recommendation action text when the risk is low."],
            ["5", "Interpretation", "Agent or Program", "Agent: the Cursor agent reads the documents. Program: OCR and drawing text are used.", "Both modes write the same knowledge graph. The HAZOP draft runs from that graph."],
        ],
        [10, 24, 36, 70, 62],
    )

    _write_sheet(
        wb,
        "02 Intermediate file",
        ["Order", "File", "When it is written", "What it contains", "How HAZOP uses it"],
        [
            ["1", "work/<job_id>/extract/hazop_extract.json", "Immediately after the documents are read, before the knowledge graph.", "interpreter, pfd, pid, spec, matrix, paths, color_nodes. In Agent mode the agent corrects this file against the drawings.", "This is the reading result. HAZOP rows are not built directly from this file. The knowledge graph is built from it."],
            ["2", "work/<job_id>/pfd/Equipment_List.xlsx", "After the PFD graph is built, when the equipment-list builder can run.", "Equipment purpose, process role, operating and design conditions, stream summary, and system summary.", "This is stored in the equipment_list section of the knowledge graph. Node description and design intent use that purpose."],
            ["3", "work/<job_id>/kg/hazop_kg.json", "After the extract, equipment list, piping spec, and risk matrix are joined.", "schema_version, interpreter, documents, nodes, edges, pfd, pid, spec, matrix, equipment_list, paths.", "This file is read before the HAZOP draft starts. apply_kg turns it back into study inputs. The draft runs from those inputs."],
            ["4", "work/<job_id>/nodes.json", "After the HAZOP nodes are built.", "Each node description, design intent, design conditions, valves, instruments, and review notes.", "Node Description, Design Intent, Design Conditions, and Node Contents in Excel come from here."],
            ["5", "work/<job_id>/summary.json", "When the job finishes.", "Node, row, valve, and instrument counts, node source, review points, and the knowledge graph path.", "The website uses it to show counts and review notes."],
            ["6", "This workbook", "After all rows are ready.", "HAZOP Worksheet, Node Summary, Node Contents, Risk Matrix, and the explanation sheets.", "The user downloads this Excel. Intermediate JSON and drawing dumps are not copied into the workbook."],
        ],
        [10, 52, 42, 70, 70],
    )

    _write_sheet(
        wb,
        "03 Knowledge graph",
        ["Section", "What is stored", "How HAZOP uses it"],
        [
            ["documents", "The names of the four uploaded files: pfd, pid, spec, matrix.", "Source file names in the Excel header."],
            ["interpreter", "ocr or agent. The sample study uses ocr.", "Shows which reading mode built the graph."],
            ["pfd", "Equipment tags, names, kinds, inlet and outlet streams, stream data, and drawing title.", "Flow path, equipment sequence, fluid, and operating values."],
            ["pid", "Equipment, valves, instruments, and lines. Protection loops when alarms and interlocks were read from the P&ID.", "Valve causes, safeguards, tags, and line numbers."],
            ["spec", "Piping classes and the by_code lookup.", "Design pressure and temperature from the line piping class when the drawing does not state them."],
            ["matrix", "Likelihood, consequence, numeric risk grid, and action bands.", "Risk number and the low-risk recommendation."],
            ["equipment_list", "Purpose, process role, operating and design values, and system summary for each item of equipment.", "Node description, design intent, and design conditions."],
            ["paths", "Feed, outlet, equipment sequence, streams, P&ID match, and designs for each HAZOP node. Colour nodes also store color and color_node.", "Node boundary. Causes are built from the path valves, filters, and equipment."],
            ["nodes", "Graph items: Equipment, Stream, Valve, Instrument, Line, PipingClass, RiskCell, Connector, DesignCondition, HazopNode.", "apply_kg joins these items back into the PFD and P&ID lists."],
            ["edges", "FLOWS_INTO, FLOWS_OUT, FLOWS_TO, SPECIFIED_BY, DESIGN_OF, ON_EQUIPMENT, CONTAINS.", "Which stream enters which equipment, which piping class a line uses, and what sits inside a colour node."],
            ["Equipment node", "An id such as pfd:HBG-5870. Tag, name, kind, inlet and outlet streams, purpose, and operating and design values.", "Equipment items on the node."],
            ["Valve node", "P&ID valve tag, role, fail position, equipment, page, and side.", "Close, open, and fail causes, and valve position used as a safeguard."],
            ["Instrument node", "Tag, variable, and pages. Alarm marks come from the protection section.", "Safeguard list and the Tag column."],
            ["Line node", "Line number and spec class.", "Design limit from the piping class."],
            ["RiskCell node", "The risk number for one C and L pair.", "Risk lookup."],
            ["HazopNode", "Only on a colour-coded node. Colour, sheets, connections, and CONTAINS edges.", "Node Contents sheet: equipment, valves, instruments, and lines inside the marking."],
        ],
        [24, 88, 70],
    )

    _write_sheet(
        wb,
        "04 Steps before graph",
        ["Step", "Work", "Input", "Output", "Why the next step needs it"],
        [
            ["1", "The user uploads the PFD, P&ID, piping spec, and risk matrix. A job folder is created.", "4 uploaded files", "Files saved in work/<job_id>/", "The study cannot start without these files."],
            ["2", "The PFD is read. The program renders the PFD and extracts equipment and streams. The sample fuel-gas file uses a saved graph.", "PFD PDF", "PFD equipment, streams, feeds", "The node flow path comes from the PFD."],
            ["3", "Colour marking is searched on the P&ID. When marking is found, only the marked sheets are read.", "P&ID PDF", "Colour nodes, or a note that the program will build nodes", "Engineer-marked nodes are used before program nodes."],
            ["4", "Equipment, valves, instruments, and lines are read from the P&ID.", "P&ID PDF", "pid inventory", "Causes and safeguards are built from P&ID tags."],
            ["5", "The piping specification is read.", "Piping spec", "Piping classes", "Used for the design limit."],
            ["6", "The risk matrix is read. An image matrix is read as a numeric grid.", "Risk matrix", "C, L, and risk grid", "Used for ranking."],
            ["7", "Paths are traced on the PFD from inlet to outlet and matched to the P&ID.", "PFD path + P&ID text", "paths.nodes: feed, sequence, outlet, P&ID valves, instruments, lines, designs", "Each flow path can become one HAZOP node."],
            ["8", "Alarm marks, interlocks, and protection notes are read from the P&ID when a sample graph is not used.", "P&ID pages", "pid.protection", "A safeguard is written only when an alarm, trip, relief device, or interlock is on the drawing."],
            ["9", "All information read from the documents is written to extract/hazop_extract.json.", "pfd, pid, spec, matrix, paths, color_nodes", "hazop_extract.json", "This is the first intermediate file."],
            ["10", "In Agent mode, document images are rendered. The agent corrects the extract against the drawings. A tag that is not on the drawing is removed. Fail-closed and normally-closed are kept separate.", "Rendered pages + extract", "Updated hazop_extract.json", "The reading is checked against the drawing before HAZOP starts."],
            ["11", "When colour nodes have been read and tags inside them were found, the paths are rebuilt from those colour nodes. PFD equipment outside the marking goes to the outside list.", "color_nodes + traced paths", "paths.nodes as colour nodes", "The study uses the nodes marked on the drawing."],
            ["12", "An equipment list can be built from the PFD. Purpose, process role, and conditions are read from it.", "PFD work folder", "Equipment_List.xlsx, then equipment_list data", "Node description uses the equipment purpose."],
            ["13", "When the risk matrix was read from an image, that matrix is kept for ranking.", "Uploaded matrix image", "matrix with read_from image", "Risk comes from the uploaded matrix."],
            ["14", "build_kg joins the extract, equipment list, spec, and matrix into one graph and writes kg/hazop_kg.json.", "All information read from the documents", "hazop_kg.json", "This is the intermediate file from which the HAZOP sheet is built."],
        ],
        [10, 78, 36, 48, 52],
    )

    _write_sheet(
        wb,
        "05 Graph to HAZOP",
        ["Step", "Work", "What is taken from the knowledge graph", "Result"],
        [
            ["1", "hazop_kg.json is read.", "The full graph file", "The single source for the study."],
            ["2", "apply_kg turns the graph back into PFD, P&ID, spec, matrix, equipment list, and paths.", "nodes, edges, pfd, pid, spec, matrix, equipment_list, paths", "Study inputs the draft can use."],
            ["3", "build_nodes creates the HAZOP nodes. When path nodes exist, each flow path is one node. When they do not, each PFD equipment item is one node.", "paths.nodes, otherwise pfd.equipment", "NODE-1, NODE-2, ..."],
            ["4", "Valves on each node are ordered, and review notes are written for missing isolation, control, or bypass valves on the drawing.", "Node valves and instruments", "node.review"],
            ["5", "P&ID protection is attached to the node equipment: alarms, trips, and interlocks.", "pid.protection + node instruments", "Loops used when searching for safeguards."],
            ["6", "Deviations are applied on each node: No/Low Flow, High Flow, Reverse Flow, More/Less Pressure, More/Less Temperature, Composition As Well As, Composition Other Than. A vessel or KO drum also gets More Level and Less Level.", "Node kind and equipment kinds", "Deviation list."],
            ["7", "Causes are built for each deviation. The same cause text is kept once, and its consequences are grouped under it.", "Node path, valves, equipment reference rules", "Cause and consequences."],
            ["8", "Repeated causes are merged. When two outlets give different consequences, those causes stay separate.", "Cause list", "A cleaned cause list."],
            ["9", "Safeguards for each cause are chosen from the P&ID. L is taken by matching the meaning of the cause to a Specific Initiating Event.", "Cause, node safeguards, LOPA reference", "Safeguards, tags, L."],
            ["10", "Severity C is set for each consequence. Risk comes from the risk matrix. Safety Indication is S, A, or €.", "Consequence text, fluid, matrix", "C, L, Risk, Safety Indication."],
            ["11", "Rows are numbered: deviation 1, cause 1.1, consequence 1.1.1.", "Draft rows", "Serial numbers."],
            ["12", "When a consequence already written in the node appears again, the later row only writes Refer to <serial>.", "Consequence text", "Refer rows."],
            ["13", "Recommendations are written. A recommendation that already appeared becomes See the recommendation in <serial>.", "Consequence advice + risk action", "Recommendation column."],
            ["14", "On a Refer row, safeguards, tag, safety indication, C, L, Risk, and Recommendation stay blank.", "Refer rows", "Blank ranking on refer rows."],
            ["15", "Each safeguard is written on its own row. The cause is written once and the consequence is written once. Safeguard rows do not repeat the cause or consequence.", "sg_items", "cause_span and cons_span."],
            ["16", "The Excel workbook is written, the explanation sheets are added, and nodes.json and summary.json are saved.", "Nodes + rows + matrix", "HAZOP Worksheet download."],
        ],
        [10, 78, 62, 48],
    )

    _write_sheet(
        wb,
        "06 Nodes",
        ["Item", "Where it comes from", "How it is built", "Where it appears in Excel"],
        [
            ["Node boundary", "paths.nodes", "The sequence from the PFD inlet connector to the outlet connector. When colour marking is present, the equipment, valves, instruments, and lines inside that marking.", "Each node heading: NODE-1 and the node name."],
            ["Node name", "Feed label, for example FROM GAS TRAIN", "The feed label is cleaned and used as the node name.", "Node heading."],
            ["Equipment sequence", "Equipment events in the path sequence", "Tag, name, kind, purpose, and operating and design values of each item of equipment.", "Node description and causes."],
            ["Node Description", "Feed, outlet, equipment names, equipment-list purpose, system summary", "Where the node starts, where it ends, and which fluid passes through which equipment.", "Node Description row."],
            ["Design Intent", "Equipment purpose and feed/outlet", "What this node does: what each item of equipment does.", "Design Intent row."],
            ["Design Conditions", "PFD stream operating values, P&ID header design values, equipment list, piping spec", "The pressure and temperature at which each item operates, and the pressure and temperature it is designed for. A value that is not on the drawing is written as Not stated. Numbers are not invented.", "Design Conditions row."],
            ["Valves on the node", "P&ID valves on the path, and PFD path valves that match a P&ID tag", "Control, check, relief, and isolation valves. Normally closed bypass, drain, and vent valves are kept separate.", "Causes and review notes."],
            ["Instruments on the node", "P&ID instruments on the path", "Complete loop tags, such as PI, TI, LI, FI.", "Safeguards."],
            ["Colour node contents", "color_node", "Which sheets carry the marking, which tags are inside it, where the sheet connection is, and what must be checked.", "Node Contents on the worksheet, and the Node Contents sheet."],
            ["Fallback node", "pfd.equipment, when path nodes are absent", "Each item of equipment is a separate node. Related P&ID valves and instruments are attached.", "The same worksheet columns."],
        ],
        [28, 48, 78, 48],
    )

    _write_sheet(
        wb,
        "07 Worksheet columns",
        ["Column", "Where it comes from", "How it is filled", "Example of the rule"],
        [
            ["Deviation", "Standard HAZOP guideword + parameter", "The deviation list set for the node. Level deviations are added on a vessel or KO drum.", "1. No / Low Flow"],
            ["Causes", "Node path, P&ID valves, filters, equipment reference rules, fluid name", "A cause names one trigger: valve closed, filter plugged, control valve failed, supply lost. Generic path-blocked wording is not used when a valve or plug is on the drawing.", "1.2. Outlet of the KO drum is blocked, with the valve or plug named when known."],
            ["Consequences", "Equipment reference workbook, filled with node tags, fluid, and downstream equipment", "What happens after the cause. Quantities are not invented. The consequence states the potential harm.", "1.2.1. ... with potential for ..."],
            ["Safeguards", "P&ID instruments, trips, relief valves, check valves, and gas detectors that can stop this cause or consequence", "Only a safeguard that is on the drawing, acts in the correct direction, and is independent of the failed loop. Indication alone is not a safeguard.", "1.2.1.1. High-high level trip ..."],
            ["Tag", "Instrument or valve tag of that safeguard", "Each safeguard row carries the tag of that safeguard.", "LSHH-8250C"],
            ["Safety Indication", "Consequence text and node fluid", "The most severe category: S safety, A asset, € environment. When categories are equal, S is shown, then €, then A.", "S"],
            ["C", "Consequence severity on the risk-matrix consequence scale", "Severity from the consequence wording. Assets row: shutdown and downtime without a major loss is C = 4. Fatality counts and cost are not invented.", "4"],
            ["L", "Initiating Events sheet of the LOPA file", "The meaning of the cause is matched to a row in the Specific Initiating Event column. The cause words do not have to appear in that column. The Rule-of-Thumb of that row is looked up in the If equal or greater than column of Likelihood Definitions. The Likelihood Value of that row is written in L. When no meaning match is found, L stays blank.", "1"],
            ["Risk", "Uploaded risk matrix", "Risk = matrix lookup of C and L. The band label is written with it.", "8 L"],
            ["Recommendation", "Low risk action, missing safeguard, consequence advice", "When the risk is inside the action threshold, the matrix action is used. When no safeguard is found, the recommendation asks for confirmation. Repeated advice points to the earlier serial.", "Confirm whether ..."],
        ],
        [22, 62, 78, 52],
    )

    _write_sheet(
        wb,
        "08 Causes consequences",
        ["Step", "Work", "Where the information comes from", "Rule"],
        [
            ["1", "The reference type of the equipment is identified: exchanger, vessel, filter, reactor, pump, compressor, heater, tank.", "Equipment name and kind", "The reference workbook uses the lines for that type."],
            ["2", "No/Low Flow and High Flow on path nodes are built from separate flow rules.", "Path sequence, valves, filters, equipment", "Each cause must name a trigger: valve closed, valve failed, filter plugged, supply lost."],
            ["3", "The other deviations come from the reference rules for each item of equipment. Level is used only on a vessel or KO drum.", "Equipment type + deviation", "The line that applies to that equipment and deviation becomes the cause."],
            ["4", "The cause uses the fluid name, not the drawing label.", "Feed / stream fluid", "The fluid name, such as fuel gas or buyback gas."],
            ["5", "Burner-side causes are written only when the node contains an air or fuel line.", "Node streams and equipment purpose", "No burner cause without an air or fuel line."],
            ["6", "Heat-effect causes stay, such as loss of heating or cooling medium.", "Exchanger / heater duty", "Heat causes on duty equipment."],
            ["7", "One cause can have several consequences. Each consequence is written in its own row group.", "Reference consequence lines", "The cause once, consequences on separate rows."],
            ["8", "When the same cause text appears twice, the consequences are grouped under one cause.", "Cause text", "No duplicate cause."],
            ["9", "When two outlets give different results, they are kept separate.", "Outlet paths", "A separate consequence for each outlet."],
            ["10", "A quantity that is not written on the drawing is not added to the consequence.", "Consequence text", "No invented numbers."],
            ["11", "When a consequence already written appears again, Refer to serial is used.", "Consequence text in the same node", "Refer to 1.1.1"],
        ],
        [10, 78, 48, 62],
    )

    _write_sheet(
        wb,
        "09 Safeguards and risk",
        ["Item", "Source", "How it is used", "Column"],
        [
            ["Safeguard choice", "Node instruments, P&ID protection loops, relief valves, check valves", "Chosen for the cause and consequence: a low alarm or trip on low flow, a high-high trip or PSV on high pressure, a check valve on reverse flow. The failed control loop is not itself a safeguard.", "Safeguards"],
            ["Independence", "P&ID note when the alarm and control share one controller", "When that note is present, the recommendation asks for independence to be confirmed.", "Recommendation"],
            ["No safeguard", "No matching protection found on the drawing", "Safeguard cell: None identified on the P&ID. The recommendation asks for confirmation.", "Safeguards / Recommendation"],
            ["Safeguard rows", "Safeguards chosen for one cause", "Each safeguard is on its own row. Cause and consequence are written once on those rows. Safety Indication is written on every safeguard row.", "Safeguards, Tag, Safety Indication"],
            ["Safety Indication", "Consequence wording and fluid", "Fire, injury, or toxic exposure -> S. Equipment damage without safety harm -> A. Spill or environmental release -> €. The most severe category is shown.", "Safety Indication"],
            ["C", "Consequence text", "C from Safety, Health, Environment, and Assets wording. Shutdown or production interruption without a major asset loss is Moderate, C = 4. Major, C = 3, is used when the consequence states a major asset loss. Cost is not invented.", "4"],
            ["L", "reference/LOPA_Initiating_Events_IPL_Reference.xlsx", "The meaning of the cause is matched to Specific Initiating Event. The Rule-of-Thumb value is looked up in If equal or greater than on Likelihood Definitions. Likelihood Value is written in L.", "L"],
            ["L blank", "Specific Initiating Event column", "When the meaning of the cause does not match any row in that column, L and Risk stay blank. A default L for the deviation is not applied.", "L"],
            ["Risk", "Uploaded risk matrix", "The matrix cell for C and L. The band label, such as L or M, is written with it.", "Risk"],
            ["Recommendation", "Matrix action bands, consequence recommend lines, missing safeguard", "An action when the risk is low. A repeated recommendation becomes See the recommendation in serial.", "Recommendation"],
            ["Refer row", "Repeated consequence", "Safeguard, tag, indication, C, L, Risk, and Recommendation stay blank. Ranking is on the first row.", "Refer rows"],
        ],
        [24, 52, 88, 28],
    )

    _write_sheet(
        wb,
        "10 Numbering layout",
        ["Item", "Rule", "How it appears on the worksheet"],
        [
            ["Deviation number", "The first deviation in the node is 1, the next is 2.", "1. No / Low Flow"],
            ["Cause number", "The first cause in the deviation is 1.1, the next is 1.2.", "1.2. Outlet ..."],
            ["Consequence number", "Inside the cause: 1.2.1, 1.2.2.", "1.2.1. Liquid accumulation ..."],
            ["Safeguard number", "Inside the consequence: 1.2.1.1, 1.2.1.2.", "1.2.1.1. High-high level trip ..."],
            ["Cause once", "The cause cell is merged across all consequence and safeguard rows of that cause.", "One cause cell, with its consequences below."],
            ["Consequence once", "The consequence cell is merged across all safeguards of that consequence.", "One consequence cell, with safeguard rows beside it."],
            ["Safeguard rows", "Each safeguard is on its own row in the Safeguards column.", "One consequence, several safeguard rows."],
            ["Safety Indication", "Safety Indication is written on every safeguard row. It is the S, A, or € of that consequence.", "S, A, or € beside every safeguard."],
            ["Ranking span", "C, L, Risk, and Recommendation are merged with the consequence.", "Ranking once for that consequence."],
            ["Refer to", "The same consequence text already appeared in the node.", "Refer to 1.1.1. Ranking stays blank."],
            ["Excel merge", "The downloaded Excel uses the same merged cells.", "Merged cause, consequence, and ranking cells."],
        ],
        [24, 78, 62],
    )

    _write_sheet(
        wb,
        "11 Excel output",
        ["Sheet", "What is written", "Where it comes from"],
        [
            ["HAZOP Worksheet", "Job name, source files, and the engineer-review note. Each node description, design intent, and design conditions. Then Deviation, Causes, Consequences, Safeguards, Tag, Safety Indication, C, L, Risk, Recommendation.", "Built nodes + drafted rows + matrix"],
            ["Node Summary", "Node, tag, name, kind, design intent, operating and design pressure and temperature, P&ID match.", "Built nodes"],
            ["Node Contents", "For a colour node: marking, equipment, valves, instruments, lines, sheet connections, and check notes. For a program node: review notes only.", "node.color_node and node.review"],
            ["Risk Matrix", "Source file, and the C/L grid used for ranking.", "Uploaded risk matrix, as read into the knowledge graph"],
            ["00 Cover to 12 Graph to HAZOP use", "Sequential steps from the documents to the knowledge graph, and from the knowledge graph to the HAZOP sheet.", "The process of this study. The cover lists the uploaded file names of this job."],
        ],
        [28, 100, 62],
    )

    _write_sheet(
        wb,
        "12 Graph to HAZOP use",
        ["Step", "What is read from the knowledge graph", "What that builds in HAZOP", "Where it appears on the sheet"],
        [
            ["1", "The full file kg/hazop_kg.json. The draft does not read the drawings again. This graph is the study source.", "read_kg loads the graph into memory.", "HAZOP starts from this graph."],
            ["2", "nodes and edges. Equipment, Stream, Valve, Instrument, Line, PipingClass, DesignCondition, RiskCell, HazopNode, and the FLOWS_TO, ON_EQUIPMENT, CONTAINS, and DESIGN_OF edges.", "apply_kg turns the graph back into pfd, pid, spec, matrix, equipment_list, and paths.", "The next work runs on these study inputs."],
            ["3", "paths.nodes. Feed, outlet, equipment sequence, streams, P&ID valves, instruments, lines, and designs of each path. A colour node also has color and color_node.", "Each marked flow path becomes one HAZOP node. When no path exists, a node is built from pfd.equipment.", "NODE-1 heading, Node Summary."],
            ["4", "equipment_list purpose, process role, operating and design values, and pfd streams.", "Node description, design intent, and design conditions are written. A value that is not on the drawing is not invented.", "Node Description, Design Intent, Design Conditions."],
            ["5", "Valves, instruments, and lines on the node, and the alarm, trip, and interlock entries in pid.protection.", "Valve order, review notes for missing isolation, control, or bypass, and safeguard loops.", "Node Contents, review notes, Safeguards."],
            ["6", "Node kind and the equipment kinds on the node.", "Deviation list: No/Low Flow through Composition Other Than. A vessel or KO drum also gets Level.", "Deviation column."],
            ["7", "Path sequence, P&ID valve tags, filters, fluid name, and equipment purpose.", "Causes for each deviation. A cause names a trigger such as a valve, a plug, or a supply loss. A burner cause is written only when the node has an air or fuel line.", "Causes column."],
            ["8", "Equipment reference rules, node tags, fluid, and downstream equipment.", "Consequences of each cause. The same cause is written once. When two outlets give different results, they stay separate.", "Consequences column."],
            ["9", "Node instruments, relief valves, check valves, and protection loops.", "Matching safeguards for each cause and consequence. The failed loop is not itself a safeguard. When none is found on the drawing: None identified on the P&ID.", "Safeguards and Tag."],
            ["10", "The matrix section: C, L, and the risk grid of the uploaded risk matrix. L is matched from the meaning of the cause to a LOPA Specific Initiating Event.", "C from the consequence, L from the initiating event, Risk from the matrix cell. When L is not found, L and Risk stay blank.", "C, L, Risk."],
            ["11", "Consequence text and node fluid.", "Safety Indication S, A, or €. Recommendation from the matrix action, a missing safeguard, and consequence advice.", "Safety Indication, Recommendation."],
            ["12", "Draft rows and built nodes.", "Serial numbers, Refer to, each cause and consequence once, and each safeguard on its own row. The Excel file is then written.", "HAZOP Worksheet."],
        ],
        [10, 78, 78, 42],
    )

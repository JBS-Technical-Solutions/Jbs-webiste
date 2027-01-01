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
    "05 Graph se HAZOP",
    "06 Nodes",
    "07 Worksheet columns",
    "08 Causes consequences",
    "09 Safeguards and risk",
    "10 Numbering layout",
    "11 Excel output",
    "12 Graph se HAZOP use",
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
    cover["A1"] = "HAZOP sheet kaise banti hai"
    cover["A1"].font = TITLE
    cover.merge_cells("A1:B1")
    cover["A3"] = (
        "Yeh sheets batati hain ki user ke documents lene ke baad kaunsi intermediate file banti hai, "
        "us file mein kya hota hai, aur us file se HAZOP sheet ke har column tak kaam kis sequence mein hota hai."
    )
    cover["A3"].alignment = WRAP
    cover.merge_cells("A3:B3")
    cover.row_dimensions[3].height = 48
    cover["A5"] = "Sheet"
    cover["B5"] = "Is sheet mein kya hai"
    cover["A5"].fill = ACCENT
    cover["B5"].fill = ACCENT
    cover["A5"].font = HEAD
    cover["B5"].font = HEAD
    contents = [
        ("01 Documents", "User se kaunsi 4 files li jaati hain, aur har file se kya information nikalti hai."),
        ("02 Intermediate file", "Pehle extract, phir knowledge graph. HAZOP graph se banti hai."),
        ("03 Knowledge graph", "hazop_kg.json ke andar kya sections, nodes aur edges hote hain."),
        ("04 Steps before graph", "Documents padhne se knowledge graph banne tak ke sequential steps."),
        ("05 Graph se HAZOP", "Knowledge graph padhne ke baad HAZOP rows banne tak ke sequential steps."),
        ("06 Nodes", "Node, node description, design intent aur design conditions kaise bante hain."),
        ("07 Worksheet columns", "HAZOP sheet ke har column mein information kahan se aati hai."),
        ("08 Causes consequences", "Deviation, cause aur consequence kaise likhe jaate hain."),
        ("09 Safeguards and risk", "Safeguard, Safety Indication, C, L, Risk aur Recommendation kaise aate hain."),
        ("10 Numbering layout", "Serial number, Refer to, aur cause/consequence ko ek baar dikhane ka layout."),
        ("11 Excel output", "Is workbook ki study sheets aur explanation sheets."),
        ("12 Graph se HAZOP use", "Knowledge graph ki har section HAZOP sheet banane mein kaise use hoti hai."),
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
    cover["A19"] = "Is study ki files"
    cover["A19"].font = BOLD
    cover["A20"] = f"Job: {job}"
    cover["A21"] = f"PFD: {pfd}"
    cover["A22"] = f"P&ID: {pid}"
    cover["A23"] = f"Piping spec: {spec}"
    cover["A24"] = f"Risk matrix: {matrix}"
    cover["A25"] = "HAZOP banane se pehle jo file padhi jaati hai: work/<job_id>/kg/hazop_kg.json"
    cover["A26"] = "Usse pehle padhne ka result: work/<job_id>/extract/hazop_extract.json"
    cover["A27"] = "Engineer review zaroori hai. Yeh machine-assisted draft hai, final study record nahi."
    cover.column_dimensions["A"].width = 28
    cover.column_dimensions["B"].width = 110
    cover.row_dimensions[1].height = 24

    _write_sheet(
        wb,
        "01 Documents",
        ["Step", "Document", "Is study ki file", "Isse kya information li jaati hai", "HAZOP mein kahan use hoti hai"],
        [
            ["1", "PFD", pfd, "Equipment tags aur names, streams, inlet aur outlet connectors, PFD par valves, stream operating conditions jab drawing par hon.", "Node ka flow path, equipment sequence, node description, design intent, fluid."],
            ["2", "P&ID", pid, "Equipment, valves, instruments, lines, design pressure aur design temperature, alarm marks, interlocks, colour-coded node markings agar engineer ne banaye hon.", "Causes ke valve/plug triggers, safeguards, tags, design conditions, colour nodes."],
            ["3", "Piping specification", spec, "Har piping class: service, rating, material, design temperature, design pressure.", "Line se juda design limit, jab P&ID header par design value na mile."],
            ["4", "Risk matrix", matrix, "Consequence C, likelihood L, aur unka risk number. Action bands agar matrix mein hon.", "C aur L se Risk. Risk kam ho to Recommendation ka action text."],
            ["5", "Interpretation", "Agent ya Program", "Agent: Cursor agent documents padhta hai. Program: OCR aur drawing text se padhta hai.", "Dono modes ke baad same knowledge graph banti hai. HAZOP draft graph se hi chalta hai."],
        ],
        [10, 24, 36, 70, 62],
    )

    _write_sheet(
        wb,
        "02 Intermediate file",
        ["Order", "File", "Kab banti hai", "Isme kya hai", "HAZOP isse kaise padhta hai"],
        [
            ["1", "work/<job_id>/extract/hazop_extract.json", "Documents padhne ke turant baad, knowledge graph se pehle.", "interpreter, pfd, pid, spec, matrix, paths, color_nodes. Agent mode mein agent isi file ko drawing dekh kar theek karta hai.", "Yeh reading result hai. HAZOP rows seedha is file se nahi banti. Is file se knowledge graph banti hai."],
            ["2", "work/<job_id>/pfd/Equipment_List.xlsx", "PFD graph banne ke baad, jab equipment-list builder chal sake.", "Equipment purpose, process role, operating aur design conditions, stream summary, system summary.", "Yeh knowledge graph ke equipment_list section mein chala jaata hai. Node description aur design intent isi purpose se bante hain."],
            ["3", "work/<job_id>/kg/hazop_kg.json", "Extract, equipment list, piping spec aur risk matrix judne ke baad.", "schema_version, interpreter, documents, nodes, edges, pfd, pid, spec, matrix, equipment_list, paths.", "HAZOP draft shuru hone se pehle yeh file padhi jaati hai. apply_kg is file ko wapas study inputs mein badalta hai. Draft inhi inputs se chalta hai."],
            ["4", "work/<job_id>/nodes.json", "HAZOP nodes banne ke baad.", "Har node ka description, design intent, design conditions, valves, instruments, review notes.", "Excel ki Node Description, Design Intent, Design Conditions aur Node Contents yahan se aati hain."],
            ["5", "work/<job_id>/summary.json", "Job khatam hone par.", "Kitne nodes, rows, valves, instruments, node source, review points, knowledge graph path.", "Website par counts aur review notes dikhane ke liye."],
            ["6", "Isi workbook", "Sab rows tayyar hone ke baad.", "HAZOP Worksheet, Node Summary, Node Contents, Risk Matrix, IF Index aur is job ki intermediate file sheets, aur explanation sheets.", "User yeh Excel download karta hai. IF Index par har intermediate file aur uski sheet likhi hoti hai."],
        ],
        [10, 52, 42, 70, 70],
    )

    _write_sheet(
        wb,
        "03 Knowledge graph",
        ["Section", "Andar kya rakha jaata hai", "HAZOP iska use"],
        [
            ["documents", "Chaaron uploaded files ke naam: pfd, pid, spec, matrix.", "Excel ke header par source file names."],
            ["interpreter", "ocr ya agent. Sample study mein ocr.", "Batata hai ki graph kis reading mode se bani."],
            ["pfd", "Equipment tags, names, kinds, inlet/outlet streams, stream data, drawing title.", "Flow path, equipment sequence, fluid aur operating values."],
            ["pid", "Equipment, valves, instruments, lines. Protection loops jab P&ID se alarm/interlock padhe gaye hon.", "Valve causes, safeguards, tags, line numbers."],
            ["spec", "Piping classes aur by_code lookup.", "Line ki piping class se design pressure/temperature, jab drawing par na ho."],
            ["matrix", "Likelihood, consequence, numeric risk grid, action bands.", "L column, Risk number, aur low-risk recommendation."],
            ["equipment_list", "Har equipment ka purpose, process role, operating/design values, system summary.", "Node description, design intent, design conditions."],
            ["paths", "Har HAZOP node ka feed, outlet, equipment sequence, streams, P&ID match, designs. Colour node ho to color aur color_node.", "Node boundary. Causes path ke valves, filters aur equipment se bante hain."],
            ["nodes", "Graph ke items: Equipment, Stream, Valve, Instrument, Line, PipingClass, RiskCell, Connector, DesignCondition, HazopNode.", "apply_kg in items ko wapas PFD/P&ID lists mein jodta hai."],
            ["edges", "FLOWS_INTO, FLOWS_OUT, FLOWS_TO, SPECIFIED_BY, DESIGN_OF, ON_EQUIPMENT, CONTAINS.", "Kaun sa stream kis equipment mein jaata hai, line kis piping class ki hai, colour node ke andar kya hai."],
            ["Equipment node", "id jaise pfd:HBG-5870. Tag, name, kind, inlet/outlet streams, purpose, operating aur design values.", "Node ke equipment items."],
            ["Valve node", "P&ID valve tag, role, fail, equipment, page, side.", "Close/open/fail causes, aur safeguard ke liye valve position."],
            ["Instrument node", "Tag, variable, pages. Alarm marks protection section se aate hain.", "Safeguard list aur Tag column."],
            ["Line node", "Line number aur spec class.", "Piping class se design limit."],
            ["RiskCell node", "Ek C aur L ka risk number.", "Risk lookup."],
            ["HazopNode", "Sirf colour-coded node par. Colour, sheets, connections, aur CONTAINS edges.", "Node Contents sheet: marking ke andar equipment, valves, instruments, lines."],
        ],
        [24, 88, 70],
    )

    _write_sheet(
        wb,
        "04 Steps before graph",
        ["Step", "Kaam", "Input", "Output", "Agla step kyun"],
        [
            ["1", "User PFD, P&ID, piping spec aur risk matrix upload karta hai. Job folder banta hai.", "4 uploaded files", "work/<job_id>/ mein saved files", "Bina in files ke study shuru nahi hoti."],
            ["2", "PFD padha jaata hai. Program PFD ko image bana kar equipment aur streams nikaalta hai. Sample fuel-gas file par pehle se saved graph use hota hai.", "PFD PDF", "PFD equipment, streams, feeds", "Node ka flow path PFD se aata hai."],
            ["3", "P&ID par colour marking dhoondhi jaati hai. Marking mile to sirf marked sheets padhi jaati hain.", "P&ID PDF", "Colour nodes, ya note ki program nodes banayega", "Engineer ke banaye nodes, program nodes se pehle aate hain."],
            ["4", "P&ID se equipment, valves, instruments aur lines padhe jaate hain.", "P&ID PDF", "pid inventory", "Causes aur safeguards P&ID tags se bante hain."],
            ["5", "Piping specification padhi jaati hai.", "Piping spec", "Piping classes", "Design limit ke liye."],
            ["6", "Risk matrix padhi jaati hai. Image ho to numeric grid image se padha jaata hai.", "Risk matrix", "C, L aur risk grid", "Ranking ke liye."],
            ["7", "PFD par inlet se outlet tak paths trace hote hain, aur P&ID par match kiye jaate hain.", "PFD path + P&ID text", "paths.nodes: feed, sequence, outlet, P&ID valves/instruments/lines/designs", "Har flow path ek HAZOP node ban sakta hai."],
            ["8", "P&ID se alarm marks, interlocks aur protection notes padhe jaate hain, jab sample graph na ho.", "P&ID pages", "pid.protection", "Safeguard tabhi likha jaata hai jab drawing par alarm, trip, relief ya interlock dikhe."],
            ["9", "Padhi hui saari information extract/hazop_extract.json mein likhi jaati hai.", "pfd, pid, spec, matrix, paths, color_nodes", "hazop_extract.json", "Yeh pehli intermediate file hai."],
            ["10", "Agent mode ho to documents ki images banti hain. Agent extract file ko drawing dekh kar theek karta hai. Jo tag drawing par na dikhe, woh hata diya jaata hai. Fail-closed aur normally-closed alag rakhe jaate hain.", "Rendered pages + extract", "Updated hazop_extract.json", "HAZOP se pehle reading ko drawing ke against check karna."],
            ["11", "Colour nodes padh liye hon aur unke andar tags mile hon, to paths un colour nodes se ban jaate hain. Marking ke bahar ka PFD equipment outside list mein jaata hai.", "color_nodes + traced paths", "paths.nodes as colour nodes", "Study wahi nodes leti hai jo drawing par marked hain."],
            ["12", "PFD se equipment list ban sakti hai. Usse purpose, process role aur conditions padhi jaati hain.", "PFD work folder", "Equipment_List.xlsx, phir equipment_list data", "Node description equipment purpose se banti hai."],
            ["13", "Agar risk matrix image se padhi gayi ho, to wahi matrix ranking ke liye rakhi jaati hai.", "Uploaded matrix image", "matrix with read_from image", "Risk uploaded matrix se aata hai."],
            ["14", "build_kg extract, equipment list, spec aur matrix ko ek graph mein jodta hai aur kg/hazop_kg.json likhta hai.", "Saari padhi hui information", "hazop_kg.json", "Yeh woh intermediate file hai jisse HAZOP banti hai."],
        ],
        [10, 78, 36, 48, 52],
    )

    _write_sheet(
        wb,
        "05 Graph se HAZOP",
        ["Step", "Kaam", "Knowledge graph se kya liya jaata hai", "Result"],
        [
            ["1", "hazop_kg.json padhi jaati hai.", "Poori graph file", "Study ka ek hi source."],
            ["2", "apply_kg graph ko wapas PFD, P&ID, spec, matrix, equipment list aur paths mein badalta hai.", "nodes, edges, pfd, pid, spec, matrix, equipment_list, paths", "Draft ko padhne layak study inputs."],
            ["3", "build_nodes se HAZOP nodes bante hain. Path nodes hon to har flow path ek node. Path na hon to har PFD equipment ek node.", "paths.nodes, warna pfd.equipment", "NODE-1, NODE-2, ..."],
            ["4", "Har node ke valves order hote hain, aur drawing par missing isolation/control/bypass ke review notes likhe jaate hain.", "Node ke valves aur instruments", "node.review"],
            ["5", "Node ke equipment par P&ID protection attach hoti hai: alarms, trips, interlocks.", "pid.protection + node instruments", "Safeguard dhoondhne ke liye loops."],
            ["6", "Har node par deviations chalte hain: No/Low Flow, High Flow, Reverse Flow, More/Less Pressure, More/Less Temperature, Composition As Well As, Composition Other Than. Vessel ya KO drum ho to More Level aur Less Level bhi.", "Node kind aur equipment kinds", "Deviation list."],
            ["7", "Har deviation ke causes bante hain. Same cause text ek baar rakha jaata hai, uske consequences jud jaate hain.", "Node path, valves, equipment reference rules", "Cause + consequences."],
            ["8", "Repeat causes merge hote hain. Do outlets alag consequences dete hon to woh alag rakhe jaate hain.", "Cause list", "Saaf cause list."],
            ["9", "Har cause ke safeguards P&ID se chune jaate hain. L cause ke meaning ko Specific Initiating Event se milaakar aata hai.", "Cause, node safeguards, LOPA reference", "Safeguards, tags, L."],
            ["10", "Har consequence ki severity C banti hai. Risk matrix se Risk nikalta hai. Safety Indication S, A ya € hota hai.", "Consequence text, fluid, matrix", "C, L, Risk, Safety Indication."],
            ["11", "Rows number hoti hain: deviation 1, cause 1.1, consequence 1.1.1.", "Draft rows", "Serial numbers."],
            ["12", "Node mein pehle likhi consequence dobara aaye to baad wali row sirf Refer to <serial> likhti hai.", "Consequence text", "Refer rows."],
            ["13", "Recommendations likhi jaati hain. Jo recommendation pehle aa chuki ho, woh See the recommendation in <serial> ban jaati hai.", "Consequence advice + risk action", "Recommendation column."],
            ["14", "Refer row par safeguards, tag, safety indication, C, L, Risk aur Recommendation khaali rehte hain.", "Refer rows", "Blank ranking on refer rows."],
            ["15", "Har safeguard alag row banti hai. Cause ek baar, consequence ek baar. Safeguard rows par cause aur consequence repeat nahi hote.", "sg_items", "cause_span aur cons_span."],
            ["16", "Excel workbook likhi jaati hai, explanation sheets judti hain, aur nodes.json / summary.json save hote hain.", "Nodes + rows + matrix", "HAZOP Worksheet download."],
        ],
        [10, 78, 62, 48],
    )

    _write_sheet(
        wb,
        "06 Nodes",
        ["Item", "Kahan se aata hai", "Kaise banta hai", "Excel mein kahan dikhta hai"],
        [
            ["Node boundary", "paths.nodes", "PFD inlet connector se outlet connector tak ka sequence. Colour marking ho to us marking ka equipment, valves, instruments aur lines.", "Har node ka heading: NODE-1 aur node name."],
            ["Node name", "Feed label, jaise FROM GAS TRAIN", "Feed label saaf karke node name banta hai.", "Node heading."],
            ["Equipment sequence", "Path sequence ke equipment events", "Har equipment ka tag, name, kind, purpose, operating aur design values.", "Node description aur causes."],
            ["Node Description", "Feed, outlet, equipment names, equipment-list purpose, system summary", "Node kahan se shuru hota hai, kahan khatam hota hai, beech mein kaun sa fluid kin equipment se guzarta hai.", "Node Description row."],
            ["Design Intent", "Equipment purpose aur feed/outlet", "Is node ka kaam kya hai: kaun sa equipment kya karta hai.", "Design Intent row."],
            ["Design Conditions", "PFD streams ke operating values, P&ID header design values, equipment list, piping spec", "Har equipment operate kis pressure/temperature par hai, aur design kis pressure/temperature ke liye hai. Value drawing par na ho to Not stated likha jaata hai. Number invent nahi hota.", "Design Conditions row."],
            ["Valves on the node", "Path ke P&ID valves, aur PFD path valves jinpar P&ID tag match ho", "Control, check, relief, isolation valves. Normally closed bypass/drain/vent alag rehte hain.", "Causes aur review notes."],
            ["Instruments on the node", "Path ke P&ID instruments", "Complete loop tags, jaise PI, TI, LI, FI.", "Safeguards."],
            ["Colour node contents", "color_node", "Marking kin sheets par hai, andar kaun se tags hain, sheet connection kahan hai, kya check karna hai.", "Node Contents on the worksheet, aur Node Contents sheet."],
            ["Fallback node", "pfd.equipment, jab path nodes na hon", "Har equipment alag node. P&ID se related valves aur instruments jude jaate hain.", "Same worksheet columns."],
        ],
        [28, 48, 78, 48],
    )

    _write_sheet(
        wb,
        "07 Worksheet columns",
        ["Column", "Kahan se aata hai", "Kaise bhara jaata hai", "Example of the rule"],
        [
            ["Deviation", "Standard HAZOP guideword + parameter", "Node ke liye tay deviation list. Vessel/KO drum par level deviations judte hain.", "1. No / Low Flow"],
            ["Causes", "Node path, P&ID valves, filters, equipment reference rules, fluid name", "Cause ek trigger batata hai: valve close, filter plug, control valve fail, supply loss. Generic path-blocked wording tab nahi likhi jaati jab drawing par valve ya plug ho.", "1.2. Outlet of the KO drum is blocked, with the valve or plug named when known."],
            ["Consequences", "Equipment reference workbook, filled with node tags, fluid aur downstream equipment", "Cause ke baad kya hota hai. Quantity invent nahi hoti. Consequence mein potential harm likha jaata hai.", "1.2.1. ... with potential for ..."],
            ["Safeguards", "P&ID instruments, trips, relief valves, check valves, gas detectors jo is cause ya consequence ko rok sakte hain", "Sirf wahi safeguard jo drawing par ho, sahi direction mein kaam kare, aur failed loop se independent ho. Indication akela safeguard nahi.", "1.2.1.1. High-high level trip ..."],
            ["Tag", "Us safeguard ka instrument ya valve tag", "Har safeguard row par usi safeguard ka tag.", "LSHH-8250C"],
            ["Safety Indication", "Consequence text aur node fluid", "Sabse severe category: S safety, A asset, € environment. Barabar ho to S, phir €, phir A.", "S"],
            ["C", "Consequence ki severity, risk matrix ke consequence scale par", "Consequence ke words se severity. Assets row: shutdown aur downtime bina major loss ke C = 4. Fatality count aur cost invent nahi hota.", "4"],
            ["L", "LOPA file ki Initiating Events sheet", "Cause ka meaning Specific Initiating Event column ki row se milaya jaata hai. Cause ke shabd us column mein hone zaroori nahi. Us row ka Rule-of-Thumb, Likelihood Definitions sheet ke If equal or greater than column mein dhoondha jaata hai. Us row ka Likelihood Value L mein likha jaata hai. Meaning na mile to L khaali.", "1"],
            ["Risk", "Uploaded risk matrix", "Risk = matrix lookup of C and L. Band label saath likha jaata hai.", "8 L"],
            ["Recommendation", "Low risk action, missing safeguard, consequence advice", "Risk threshold ke andar ho to matrix action. Safeguard na mile to confirm karne ko kaha jaata hai. Repeat advice pehle serial ko point karti hai.", "Confirm whether ..."],
        ],
        [22, 62, 78, 52],
    )

    _write_sheet(
        wb,
        "08 Causes consequences",
        ["Step", "Kaam", "Information kahan se", "Rule"],
        [
            ["1", "Equipment ka reference type pehchana jaata hai: exchanger, vessel, filter, reactor, pump, compressor, heater, tank.", "Equipment name aur kind", "Reference workbook usi type ki lines use karti hai."],
            ["2", "No/Low Flow aur High Flow path nodes par alag flow rules se bante hain.", "Path sequence, valves, filters, equipment", "Har cause ka trigger hona chahiye: valve close, valve fail, filter plug, supply loss."],
            ["3", "Baaki deviations har equipment ke liye reference rules se aate hain. Level sirf vessel/KO drum par.", "Equipment type + deviation", "Jo line us equipment aur deviation par lagti hai, wahi cause banti hai."],
            ["4", "Cause mein fluid ka naam aata hai, drawing label nahi.", "Feed / stream fluid", "Fuel gas, buyback gas, jaise fluid ka naam."],
            ["5", "Burner side ke causes tabhi aate hain jab node mein air ya fuel line ho.", "Node streams aur equipment purpose", "Bina air/fuel line ke burner cause nahi."],
            ["6", "Heat-effect causes rehte hain, jaise heating ya cooling medium ka loss.", "Exchanger / heater duty", "Duty equipment par heat causes."],
            ["7", "Ek cause ke kai consequences ho sakte hain. Har consequence alag row group mein jaati hai.", "Reference consequence lines", "Cause ek baar, consequences alag rows."],
            ["8", "Same cause text do baar aaye to consequences ek cause ke neeche jud jaate hain.", "Cause text", "Duplicate cause nahi."],
            ["9", "Do outlets alag result dein to unhe alag rakha jaata hai.", "Outlet paths", "Har outlet ka consequence alag."],
            ["10", "Consequence mein drawing par na likhi quantity nahi daali jaati.", "Consequence text", "No invented numbers."],
            ["11", "Pehle se likhi consequence dobara aaye to Refer to serial.", "Consequence text in the same node", "Refer to 1.1.1"],
        ],
        [10, 78, 48, 62],
    )

    _write_sheet(
        wb,
        "09 Safeguards and risk",
        ["Item", "Source", "Kaise use hota hai", "Column"],
        [
            ["Safeguard choice", "Node instruments, P&ID protection loops, relief valves, check valves", "Cause aur consequence ke hisaab se: low flow par low alarm/trip, high pressure par high-high trip ya PSV, reverse flow par check valve. Failed control loop khud safeguard nahi.", "Safeguards"],
            ["Independence", "P&ID note agar alarm aur control ek controller mein hon", "Aisi note ho to recommendation mein independence confirm karne ko kaha jaata hai.", "Recommendation"],
            ["No safeguard", "Drawing par koi matching protection na mile", "Safeguard cell: None identified on the P&ID. Recommendation mein confirm karne ko kaha jaata hai.", "Safeguards / Recommendation"],
            ["Safeguard rows", "Ek cause ke chune hue safeguards", "Har safeguard alag row. Cause aur consequence un rows par ek hi baar. Safety Indication har safeguard row par.", "Safeguards, Tag, Safety Indication"],
            ["Safety Indication", "Consequence wording aur fluid", "Fire, injury, toxic exposure -> S. Equipment damage bina safety harm -> A. Spill ya environmental release -> €. Sabse severe dikhaya jaata hai.", "Safety Indication"],
            ["C", "Consequence text", "Safety, Health, Environment aur Assets ki wording se C. Shutdown ya production interruption bina major asset loss ke Moderate, C = 4. Major, C = 3, tab jab consequence major asset loss kahe. Cost invent nahi hota.", "4"],
            ["L", "reference/LOPA_Initiating_Events_IPL_Reference.xlsx", "Cause ka meaning Specific Initiating Event se milaya jaata hai. Rule-of-Thumb value Likelihood Definitions ke If equal or greater than column mein milti hai. Likelihood Value L mein jaati hai.", "L"],
            ["L blank", "Specific Initiating Event column", "Cause ka meaning us column ki kisi row se na mile to L aur Risk khaali rehte hain. Deviation ka default L nahi lagta.", "L"],
            ["Risk", "Uploaded risk matrix", "C aur L se matrix cell. Band label jaise L, M saath.", "Risk"],
            ["Recommendation", "Matrix action bands, consequence recommend lines, missing safeguard", "Kam risk par action. Repeat recommendation See the recommendation in serial.", "Recommendation"],
            ["Refer row", "Repeated consequence", "Safeguard, tag, indication, C, L, Risk, Recommendation khaali. Ranking pehli row par hai.", "Refer rows"],
        ],
        [24, 52, 88, 28],
    )

    _write_sheet(
        wb,
        "10 Numbering layout",
        ["Item", "Rule", "Worksheet par kaisa dikhta hai"],
        [
            ["Deviation number", "Node ke andar pehla deviation 1, agla 2.", "1. No / Low Flow"],
            ["Cause number", "Deviation ke andar pehla cause 1.1, agla 1.2.", "1.2. Outlet ..."],
            ["Consequence number", "Cause ke andar 1.2.1, 1.2.2.", "1.2.1. Liquid accumulation ..."],
            ["Safeguard number", "Consequence ke andar 1.2.1.1, 1.2.1.2.", "1.2.1.1. High-high level trip ..."],
            ["Cause once", "Ek cause ki saari consequence aur safeguard rows par cause cell merge hota hai.", "Cause ek cell, neeche uske consequences."],
            ["Consequence once", "Ek consequence ke saare safeguards par consequence cell merge hota hai.", "Consequence ek cell, bagal mein safeguard rows."],
            ["Safeguard rows", "Safeguards column mein har safeguard alag row.", "Ek consequence, kai safeguard rows."],
            ["Safety Indication", "Har safeguard row par Safety Indication likha jaata hai. Yeh us consequence ka S, A ya € hota hai.", "S, A ya € har safeguard ke saamne."],
            ["Ranking span", "C, L, Risk aur Recommendation consequence ke saath merge hote hain.", "Ranking ek baar, us consequence ke liye."],
            ["Refer to", "Wahi consequence text node mein pehle aa chuki ho.", "Refer to 1.1.1. Ranking khaali."],
            ["Excel merge", "Download Excel mein bhi yahi cells merge hote hain.", "Cause, consequence aur ranking merged cells."],
        ],
        [24, 78, 62],
    )

    _write_sheet(
        wb,
        "11 Excel output",
        ["Sheet", "Kya likha jaata hai", "Kahan se aata hai"],
        [
            ["HAZOP Worksheet", "Job name, source files, engineer-review note. Har node ka description, design intent, design conditions. Phir Deviation, Causes, Consequences, Safeguards, Tag, Safety Indication, C, L, Risk, Recommendation.", "Built nodes + drafted rows + matrix"],
            ["Node Summary", "Node, tag, name, kind, design intent, operating/design pressure aur temperature, P&ID match.", "Built nodes"],
            ["Node Contents", "Colour node ho to marking, equipment, valves, instruments, lines, sheet connections, check notes. Program node ho to sirf review notes.", "node.color_node and node.review"],
            ["Risk Matrix", "Source file, aur C/L grid jo ranking mein use hui.", "Uploaded risk matrix, as read into the knowledge graph"],
            ["IF Index", "Is job ki har intermediate file, uska size, aur workbook mein uski sheet.", "Job folder, uploads ko chhod kar."],
            ["IF / XL sheets", "hazop_extract.json, hazop_kg.json, nodes.json, summary.json, PFD extract, equipment list, OCR text aur design reads. Drawing images in sheets mein nahi aati.", "Isi study ki intermediate files."],
            ["00 Cover to 12 Graph se HAZOP use", "Documents se knowledge graph, aur knowledge graph se HAZOP sheet banne ke sequential steps.", "Is study ka process. Cover par is job ki uploaded file names."],
        ],
        [28, 100, 62],
    )

    _write_sheet(
        wb,
        "12 Graph se HAZOP use",
        ["Step", "Knowledge graph se kya padha jaata hai", "Usse HAZOP mein kya banta hai", "Sheet par kahan dikhta hai"],
        [
            ["1", "Poori file kg/hazop_kg.json. Draft drawings dobara nahi padhta. Study ka source yahi graph hai.", "read_kg graph ko memory mein laati hai.", "HAZOP isi graph se shuru hoti hai."],
            ["2", "nodes aur edges. Equipment, Stream, Valve, Instrument, Line, PipingClass, DesignCondition, RiskCell, HazopNode, aur unke FLOWS_TO, ON_EQUIPMENT, CONTAINS, DESIGN_OF edges.", "apply_kg graph ko wapas pfd, pid, spec, matrix, equipment_list aur paths mein badalta hai.", "Agla kaam in study inputs par chalta hai."],
            ["3", "paths.nodes. Har path ka feed, outlet, equipment sequence, streams, P&ID valves, instruments, lines aur designs. Colour node ho to color aur color_node.", "Har marked flow path ek HAZOP node banta hai. Path na ho to pfd.equipment se node banta hai.", "NODE-1 heading, Node Summary."],
            ["4", "equipment_list purpose, process role, operating aur design values, aur pfd streams.", "Node description, design intent aur design conditions likhe jaate hain. Drawing par na likhi value invent nahi hoti.", "Node Description, Design Intent, Design Conditions."],
            ["5", "Node ke valves, instruments, lines, aur pid.protection ke alarm, trip aur interlock.", "Valve order, missing isolation/control/bypass ke review notes, aur safeguard loops.", "Node Contents, review notes, Safeguards."],
            ["6", "Node kind aur uske equipment kinds.", "Deviation list: No/Low Flow se Composition Other Than. Vessel ya KO drum par Level bhi.", "Deviation column."],
            ["7", "Path sequence, P&ID valve tags, filters, fluid name, aur equipment purpose.", "Har deviation ke causes. Cause mein valve, plug ya supply loss jaisa trigger hota hai. Burner cause tabhi jab node mein air ya fuel line ho.", "Causes column."],
            ["8", "Equipment reference rules, node tags, fluid, aur downstream equipment.", "Har cause ke consequences. Same cause ek baar. Do outlets alag result dein to alag rehte hain.", "Consequences column."],
            ["9", "Node instruments, relief valves, check valves, aur protection loops.", "Har cause aur consequence ke matching safeguards. Failed loop khud safeguard nahi. Drawing par na mile to None identified on the P&ID.", "Safeguards aur Tag."],
            ["10", "matrix section: uploaded risk matrix ka C, L aur risk grid. L cause ke meaning ko LOPA Specific Initiating Event se milta hai.", "C consequence se, L initiating event se, Risk matrix cell se. L na mile to L aur Risk khaali.", "C, L, Risk."],
            ["11", "Consequence text aur node fluid.", "Safety Indication S, A ya €. Recommendation matrix action, missing safeguard aur consequence advice se.", "Safety Indication, Recommendation."],
            ["12", "Draft rows aur built nodes.", "Serial numbers, Refer to, cause aur consequence ek baar, har safeguard alag row. Phir Excel likhi jaati hai.", "HAZOP Worksheet."],
        ],
        [10, 78, 78, 42],
    )

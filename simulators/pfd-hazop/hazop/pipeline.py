"""Run the four-file HAZOP job."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable

from .engine import draft_worksheet
from .equipment_list import load_equipment_list
from .excel_out import write_workbook
from .inventory import load_json, pfd_from_graph, pfd_from_pdf, pid_from_graph, pid_from_pdf
from .matrix import load_risk_matrix
from .color_nodes import color_designs, paths_from_color_nodes, read_color_nodes, write_node_images
from .drawing_marks import add_drawing_marks, check_normally_closed
from .paths import _base, _pid_design_headers, header_designs, match_pid, merge_designs, trace_pfd_nodes
from .pdf_text import extract_pdf_items
from .protection import read_protection
from .spec import load_piping_spec
from .tag_check import drop_unread_tags, tags_in, tags_on_drawing

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "samples"
PFD_EL_SCRIPTS = ROOT.parent / "pfd-el" / "skills" / "pfd-to-el" / "scripts"

Progress = Callable[[str], None]


def _is_sample_name(name: str, needles: tuple[str, ...]) -> bool:
    n = name.lower().replace("_", " ").replace("-", " ")
    return any(needle in n for needle in needles)


def _try_pfd_graph(pdf_path: Path, work: Path, progress: Progress, extractor: str = "ocr") -> dict[str, Any] | None:
    run_auto = PFD_EL_SCRIPTS / "run_auto.py"
    build_kg = PFD_EL_SCRIPTS / "build_kg.py"
    if not run_auto.exists():
        return None
    progress(
        "Rendering the PFD and reading it with the program."
        if extractor == "ocr"
        else "Rendering the PFD for the Cursor agent."
    )
    pfd_work = work / "pfd"
    pfd_work.mkdir(parents=True, exist_ok=True)
    dest = pfd_work / pdf_path.name
    shutil.copy2(pdf_path, dest)
    cmd = [
        sys.executable,
        str(run_auto),
        str(dest),
        "--work",
        str(pfd_work),
        "--long-edge",
        "3000",
        "--format",
        "jpeg",
        "--skip-kg",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60 * 40)
    if proc.returncode != 0 and not (pfd_work / "extract" / "pfd_equipment.json").exists() and not (
        pfd_work / "extract" / "pages_index.json"
    ).exists():
        return None
    kg_proc = subprocess.run(
        [sys.executable, str(build_kg), str(pfd_work), "--plant-id", "hazop-pfd", "--source-file", str(dest)],
        capture_output=True,
        text=True,
        timeout=120,
    )
    graph_path = pfd_work / "kg" / "graph.json"
    if kg_proc.returncode != 0 or not graph_path.exists():
        return None
    pfd = pfd_from_graph(load_json(graph_path))
    return pfd


def _finish_pfd_graph(pdf_path: Path, work: Path, progress: Progress, pfd: dict[str, Any]) -> dict[str, Any]:
    pfd_work = work / "pfd"
    build_kg = PFD_EL_SCRIPTS / "build_kg.py"
    graph_path = pfd_work / "kg" / "graph.json"
    kg_proc = subprocess.run(
        [sys.executable, str(build_kg), str(pfd_work), "--plant-id", "hazop-pfd", "--source-file", str(pfd_work / pdf_path.name)],
        capture_output=True,
        text=True,
        timeout=120,
    )
    if kg_proc.returncode == 0 and graph_path.exists():
        paths = pfd.get("paths")
        pfd = pfd_from_graph(load_json(graph_path))
        if paths:
            pfd["paths"] = paths
    elist_path = pfd_work / "Equipment_List.xlsx"
    builder = PFD_EL_SCRIPTS / "build_equipment_list.py"
    if builder.exists():
        progress("Building the equipment list from the PFD.")
        el_proc = subprocess.run(
            [sys.executable, str(builder), str(pfd_work), "--out", str(elist_path), "--system-purpose"],
            capture_output=True,
            text=True,
            timeout=60 * 10,
        )
        if el_proc.returncode != 0 or not elist_path.exists():
            progress("Equipment list could not be built; continuing from the PFD graph.")
        else:
            pfd["equipment_list_path"] = str(elist_path)
    return pfd


def _scan_colors(pid_path: Path, work: Path, note: Progress):
    from .color_sheets import scan_color_nodes

    note("Looking for colour-coded nodes on the P&ID.")
    try:
        scan = scan_color_nodes(pid_path, work / "pid_nodes")
    except Exception as exc:  # noqa: BLE001
        note(f"Colour check of the P&ID failed ({type(exc).__name__}: {exc}).")
        return None
    if not scan.found:
        note("No colour-coded nodes on the P&ID. The program will build the nodes.")
        return None
    pages = ", ".join(str(s.page) for s in scan.sheets)
    note(f"Found {len(scan.colors)} colour-coded node(s) ({', '.join(scan.colors)}) on P&ID page(s) {pages}. Reading those sheets.")
    return scan


def _marked_inventory(scan, work: Path) -> dict[str, Any]:
    """P&ID inventory of the marked sheets, with the page numbers of the uploaded file."""
    pid = pid_from_pdf(scan.clean_pdf, cache_dir=work)
    page_of = {s.index + 1: s.page for s in scan.sheets}
    for group in ("equipment", "valves", "instruments"):
        for item in pid.get(group) or []:
            item["pages"] = [page_of.get(n, n) for n in item.get("pages") or []]
    for line in pid.get("lines") or []:
        line["page"] = page_of.get(line.get("page"), line.get("page"))
    return pid


def run_job(
    *,
    work: Path,
    pfd_path: Path,
    pid_path: Path,
    spec_path: Path,
    matrix_path: Path,
    job: str,
    out_xlsx: Path,
    sample: bool = False,
    progress: Progress | None = None,
    extractor: str = "ocr",
) -> dict[str, Any]:
    from .kg import apply_kg, build_kg, read_kg, render_documents, write_kg

    note = progress or (lambda _msg: None)
    work.mkdir(parents=True, exist_ok=True)
    mode = "agent" if extractor == "agent" and not sample else "ocr"

    use_sample_graphs = sample or (
        _is_sample_name(pfd_path.name, ("fuel gas", "fuel_gas"))
        and _is_sample_name(pid_path.name, ("merged pid", "merged_pid", "merged pids"))
        and (SAMPLES / "pfd_graph.json").exists()
        and (SAMPLES / "pid_graph.json").exists()
    )
    scan = None
    pid_text: list[list[dict[str, Any]]] = []
    tag_review: list[str] = []

    if use_sample_graphs:
        note("Loading the sample PFD knowledge graph.")
        pfd = pfd_from_graph(load_json(SAMPLES / "pfd_graph.json"))
        note("Loading the sample P&ID knowledge graph.")
        pid = pid_from_graph(load_json(SAMPLES / "pid_graph.json"))
    else:
        pfd = _try_pfd_graph(pfd_path, work, note, extractor=mode)
        if not pfd or not pfd.get("equipment"):
            note("PFD graph was incomplete — reading equipment tags from the drawing text.")
            pfd = pfd_from_pdf(pfd_path)
        scan = _scan_colors(pid_path, work, note)
        note("Reading P&ID tags, lines, valves, and instruments.")
        pid = _marked_inventory(scan, work) if scan else pid_from_pdf(pid_path, cache_dir=work)

    note("Reading the piping specification.")
    spec = load_piping_spec(spec_path)
    note("Reading the risk matrix.")
    matrix = load_risk_matrix(matrix_path, fallback_json=SAMPLES / "risk_matrix.json")

    if not pfd.get("equipment"):
        raise ValueError("No equipment tags were found on the PFD.")
    if not (pid.get("equipment") or pid.get("valves") or pid.get("instruments") or pid.get("lines")):
        raise ValueError("No P&ID tags, lines, or instruments were found.")

    elist: dict[str, Any] = {"equipment": {}, "streams": {}, "system": {}}
    elist_path = work / "pfd" / "Equipment_List.xlsx"

    color: dict[str, Any] = {"detected": False, "nodes": []}
    designs: dict[str, dict[str, str]] = {}
    note("Tracing PFD inlet-to-outlet paths and matching them on the P&ID.")
    try:
        traced = trace_pfd_nodes(pfd_path)
        if scan is None:
            try:
                pid_items = extract_pdf_items(pid_path, cache_dir=work)
            except Exception:
                pid_items = []
            pid_text = pid_items
            match_pid(pid_items, traced, pid_path, cache_dir=work)
        pfd["paths"] = traced
    except Exception as exc:  # noqa: BLE001
        note(f"PFD path tracing was incomplete ({type(exc).__name__}: {exc}).")
        pfd["paths"] = {"nodes": [], "skipped": []}
    if scan is not None:
        note("Reading the valves, equipment, instruments and lines inside each coloured node and joining its sheets.")
        items = extract_pdf_items(scan.clean_pdf, cache_dir=work)
        known = {_base(str(e.get("tag") or "")) for e in pfd.get("equipment") or []}
        pid_text = items
        marked_pages = {s.page: items[s.index] for s in scan.sheets}
        color = read_color_nodes(scan, marked_pages, known)
        for found in color.get("nodes") or []:
            add_drawing_marks(found.get("valves") or [], found.get("instruments") or [], marked_pages)
        designs = merge_designs(_pid_design_headers(scan.clean_pdf, work), header_designs(items))
        for path in pfd["paths"].get("nodes") or []:
            path["pid"] = {"designs": {b: designs.get(b, {}) for b in path.get("equipment_bases") or []}}

    protection: dict[str, Any] = {}
    if pid_text and not use_sample_graphs:
        note("Reading alarm marks, interlocks and protection notes on the P&ID.")
        try:
            bases = {_base(str(e.get("tag") or "")) for e in pfd.get("equipment") or []}
            bases |= {b for path in (pfd.get("paths") or {}).get("nodes") or [] for b in path.get("equipment_bases") or []}
            if scan is not None:
                protection = read_protection(scan.clean_pdf, marked_pages, {s.page: s.index for s in scan.sheets}, bases)
            else:
                protection = read_protection(pid_path, dict(enumerate(pid_text, start=1)), None, bases)
        except Exception as exc:  # noqa: BLE001
            note(f"Alarm marks could not be read ({type(exc).__name__}: {exc}).")

    sources_kg = {"pfd": pfd_path.name, "pid": pid_path.name, "spec": spec_path.name, "matrix": matrix_path.name}
    extract_path = work / "extract" / "hazop_extract.json"
    kg_path = work / "kg" / "hazop_kg.json"
    extract = {
        "interpreter": mode,
        "pfd": pfd,
        "pid": pid,
        "spec": spec,
        "matrix": matrix,
        "paths": pfd.get("paths") or {},
        "color_nodes": color,
    }
    write_kg(extract_path, extract)

    if mode == "ocr":
        note("Program mode: OCR extract is ready. Cursor agent is off.")
    else:
        from .agent_kg import run_agent

        note("Rendering the uploaded documents.")
        rendered = render_documents(work, {"pfd": pfd_path, "pid": pid_path, "spec": spec_path, "matrix": matrix_path})
        if scan is not None:
            rendered["pid_nodes"] = write_node_images(scan, work / "documents" / "pid_nodes")
        drafted_tags = tags_in(pid, *(color.get("nodes") or []), *((p.get("pid") or {}) for p in (pfd.get("paths") or {}).get("nodes") or []))
        run_agent(work, rendered, note)
        extract = read_kg(extract_path)
        read = extract.get("color_nodes")
        if isinstance(read, dict) and isinstance(read.get("nodes"), list) and read["nodes"]:
            color = read
        pfd = extract.get("pfd") or pfd
        pid = extract.get("pid") or pid
        spec = extract.get("spec") or spec
        matrix = extract.get("matrix") or matrix
        pfd["paths"] = extract.get("paths") or pfd.get("paths") or {}
        on_drawing = tags_on_drawing(pid_text)
        if on_drawing:
            for found in color.get("nodes") or []:
                found["review"] = [*(found.get("review") or []), *drop_unread_tags(found, drafted_tags, on_drawing)]
            # With coloured nodes only the marked sheets were read, so tags of other sheets cannot be checked.
            sections = [] if scan is not None else [pid, *(p["pid"] for p in pfd["paths"].get("nodes") or [] if isinstance(p.get("pid"), dict))]
            for section in sections:
                tag_review += drop_unread_tags(section, drafted_tags, on_drawing)
        sheets = marked_pages if scan is not None else dict(enumerate(pid_text, start=1))
        for found in color.get("nodes") or []:
            notes = check_normally_closed(found.get("valves") or [], sheets)
            if notes:
                found["review"] = [*(found.get("review") or []), *notes]
        for path in pfd["paths"].get("nodes") or []:
            if isinstance(path.get("pid"), dict):
                for group in ("valves", "symbols"):
                    tag_review += check_normally_closed(path["pid"].get(group) or [], sheets)
        if (work / "pfd").exists():
            pfd = _finish_pfd_graph(pfd_path, work, note, pfd)

    node_source = "program"
    if color.get("nodes"):
        paths = pfd.get("paths") or {}
        traced_nodes = paths.get("nodes") or []
        marked = paths_from_color_nodes(color, paths, color_designs(traced_nodes, designs))
        if marked:
            node_source = "color"
            covered = {b for path in marked for b in path["equipment_bases"]}
            outside = sorted({b for path in traced_nodes for b in path.get("equipment_bases") or []} - covered)
            pfd["paths"] = {**paths, "nodes": marked, "skipped": [], "outside": outside}
            note(f"Using {len(marked)} colour-coded node(s) from the P&ID as the HAZOP nodes.")
        else:
            note("Colour-coded nodes were found but no tags could be read inside them. The program will build the nodes.")

    if mode == "ocr" and (work / "pfd").exists():
        pfd = _finish_pfd_graph(pfd_path, work, note, pfd)
    if elist_path.exists():
        note("Reading equipment purpose, process summary, area summary and facility summary from the equipment list.")
        try:
            elist = load_equipment_list(elist_path)
        except Exception as exc:  # noqa: BLE001
            note(f"Equipment list could not be read ({type(exc).__name__}).")
    note(
        "Building the knowledge graph from the agent extract."
        if mode == "agent"
        else "Building the knowledge graph from the program OCR extract."
    )
    if protection:
        pid = {**pid, "protection": protection}
    pictured = load_risk_matrix(matrix_path, fallback_json=SAMPLES / "risk_matrix.json")
    if pictured.get("read_from") == "image":
        matrix = pictured
        note("Risk ranking read from the uploaded risk matrix.")
    kg = build_kg(
        interpreter=mode,
        pfd=pfd,
        pid=pid,
        spec=spec,
        matrix=matrix,
        elist=elist,
        paths=pfd.get("paths") or {},
        sources=sources_kg,
    )
    write_kg(kg_path, kg)

    note("Using the knowledge graph to build the HAZOP study.")
    pfd, pid, spec, matrix, elist, paths = apply_kg(read_kg(kg_path))
    pfd["paths"] = paths
    pfd["equipment_list"] = elist
    if elist_path.exists():
        pfd["equipment_list_path"] = str(elist_path)

    note("Building HAZOP nodes and drafting worksheet rows.")
    drafted = draft_worksheet(pfd=pfd, pid=pid, spec=spec, matrix=matrix)
    sources = {
        "pfd": pfd_path.name,
        "pid": pid_path.name,
        "spec": spec_path.name,
        "matrix": matrix_path.name,
    }
    summary = {
        "job": job,
        "pfd_equipment": len(pfd.get("equipment") or []),
        "pid_equipment": len(pid.get("equipment") or []),
        "pid_valves": len(pid.get("valves") or []),
        "pid_instruments": len(pid.get("instruments") or []),
        "pid_lines": len(pid.get("lines") or []),
        "spec_classes": len(spec.get("classes") or []),
        "nodes": len(drafted["nodes"]),
        "rows": len(drafted["rows"]),
        "pfd_source": pfd.get("source"),
        "pid_source": pid.get("source"),
        "matrix_source": matrix.get("source"),
        "warning": matrix.get("note"),
        "equipment_list": elist_path.name if elist_path.exists() else None,
        "skipped_inlets": [s.get("feed") for s in (pfd.get("paths") or {}).get("skipped") or []],
        "interpreter": mode,
        "node_source": node_source,
        "node_colors": [str(p.get("color")) for p in (paths.get("nodes") or []) if p.get("color")],
        "node_review": list(dict.fromkeys([*(str(r) for p in (paths.get("nodes") or []) for r in (p.get("color_node") or {}).get("review") or []), *tag_review, *(f"{n['node_id']}: {r}" for n in drafted["nodes"] for r in n.get("review") or [])])),
        "outside_nodes": paths.get("outside") or [],
        "color_unread": bool(color.get("nodes")) and node_source != "color",
        "knowledge_graph": "kg/hazop_kg.json",
        "kg_nodes": len(kg.get("nodes") or []),
        "kg_edges": len(kg.get("edges") or []),
    }
    (work / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    (work / "nodes.json").write_text(json.dumps(drafted["nodes"], indent=2), encoding="utf-8")
    note("Writing the HAZOP Excel workbook.")
    write_workbook(
        out_xlsx,
        job=job,
        nodes=drafted["nodes"],
        rows=drafted["rows"],
        matrix=matrix,
        sources=sources,
        work=work,
    )
    return {
        "summary": summary,
        "nodes": drafted["nodes"],
        "rows": drafted["rows"],
        "excel_path": str(out_xlsx),
        "warning": summary.get("warning"),
    }

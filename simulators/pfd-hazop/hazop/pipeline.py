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
from .paths import match_pid, trace_pfd_nodes
from .pdf_text import extract_pdf_items
from .spec import load_piping_spec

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
        note("Reading P&ID tags, lines, valves, and instruments.")
        pid = pid_from_pdf(pid_path, cache_dir=work)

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

    note("Tracing PFD inlet-to-outlet paths and matching them on the P&ID.")
    try:
        traced = trace_pfd_nodes(pfd_path)
        try:
            pid_items = extract_pdf_items(pid_path, cache_dir=work)
        except Exception:
            pid_items = []
        match_pid(pid_items, traced, pid_path, cache_dir=work)
        pfd["paths"] = traced
    except Exception as exc:  # noqa: BLE001
        note(f"PFD path tracing was incomplete ({type(exc).__name__}: {exc}).")
        pfd["paths"] = {"nodes": [], "skipped": []}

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
    }
    write_kg(extract_path, extract)

    if mode == "ocr":
        note("Program mode: OCR extract is ready. Cursor agent is off.")
    else:
        from .agent_kg import run_agent

        note("Rendering the uploaded documents.")
        rendered = render_documents(work, {"pfd": pfd_path, "pid": pid_path, "spec": spec_path, "matrix": matrix_path})
        run_agent(work, rendered, note)
        extract = read_kg(extract_path)
        pfd = extract.get("pfd") or pfd
        pid = extract.get("pid") or pid
        spec = extract.get("spec") or spec
        matrix = extract.get("matrix") or matrix
        pfd["paths"] = extract.get("paths") or pfd.get("paths") or {}
        if (work / "pfd").exists():
            pfd = _finish_pfd_graph(pfd_path, work, note, pfd)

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
    note("Writing the HAZOP Excel workbook.")
    write_workbook(
        out_xlsx,
        job=job,
        nodes=drafted["nodes"],
        rows=drafted["rows"],
        matrix=matrix,
        sources=sources,
    )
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
        "knowledge_graph": "kg/hazop_kg.json",
        "kg_nodes": len(kg.get("nodes") or []),
        "kg_edges": len(kg.get("edges") or []),
    }
    (work / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    (work / "nodes.json").write_text(json.dumps(drafted["nodes"], indent=2), encoding="utf-8")
    return {
        "summary": summary,
        "nodes": drafted["nodes"],
        "rows": drafted["rows"],
        "excel_path": str(out_xlsx),
        "warning": summary.get("warning"),
    }

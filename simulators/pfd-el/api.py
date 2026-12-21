"""PFD → Equipment List API for the Next.js frontend.

POST /generate  multipart: file (PDF), job_name (optional)
GET  /health
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import re
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware

ROOT = Path(__file__).resolve().parent
SKILL = ROOT / "skills" / "pfd-to-el"
SKILL_SCRIPTS = SKILL / "scripts"
OUTPUTS = ROOT / "outputs"
WORK_ROOT = ROOT / "work"

sys.path.insert(0, str(SKILL_SCRIPTS))

from pfd2el.excel_out import rows_to_preview_dicts  # noqa: E402
from pfd2el.kg_models import KnowledgeGraph  # noqa: E402
from pfd2el.kg_to_el import build_rows_from_kg  # noqa: E402

OUTPUTS.mkdir(parents=True, exist_ok=True)
WORK_ROOT.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="JBS PFD → Equipment List", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def _safe_slug(name: str) -> str:
    s = re.sub(r"[^\w\-]+", "-", name.strip(), flags=re.UNICODE)
    return (s.strip("-") or "pfd-job")[:60]


def _load_pages_index(work: Path) -> dict | None:
    path = work / "extract" / "pages_index.json"
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


def _preview_from_work(work: Path) -> tuple[list[dict], dict]:
    preview_rows: list = []
    kg_stats: dict = {}
    graph_path = work / "kg" / "graph.json"
    idx = _load_pages_index(work)

    if idx and int(idx.get("page_count") or 0) >= 1:
        for page_row in idx.get("pages") or []:
            page_graph = work / Path(page_row.get("graph_json") or "")
            if not page_graph.exists():
                page_graph = (
                    work
                    / "kg"
                    / "pages"
                    / (page_row.get("page_key") or f"page_{int(page_row['page']):02d}")
                    / "graph.json"
                )
            if not page_graph.exists():
                continue
            pkg = KnowledgeGraph.model_validate_json(page_graph.read_text(encoding="utf-8"))
            preview_rows.extend(build_rows_from_kg(pkg))
        if graph_path.exists():
            kg = KnowledgeGraph.model_validate_json(graph_path.read_text(encoding="utf-8"))
            kg_stats = {
                **(kg.stats or {}),
                "page_count": idx.get("page_count"),
            }
    elif graph_path.exists():
        kg = KnowledgeGraph.model_validate_json(graph_path.read_text(encoding="utf-8"))
        preview_rows = build_rows_from_kg(kg)
        kg_stats = kg.stats or {}
        kg_stats.setdefault("page_count", 1)

    return rows_to_preview_dicts(preview_rows), kg_stats


def _normalize_extractor(value: str | None) -> str | None:
    raw = (value or "").strip().lower()
    # UI labels / aliases
    if raw in {"ocr", "program", "programmatic", "interpretation using program"}:
        return "ocr"
    if raw in {"agent", "cursor", "interpretation using agent"}:
        return "agent"
    return None


def _extractor_mode(override: str | None = None) -> str:
    """Which reader fills ``pfd_equipment.json`` after ``run_auto``.

    Per-upload override (form field ``extractor``) wins when set.
    Else environment:
      PFD_EL_EXTRACTOR=ocr|agent
      PFD_EL_OCR_ONLY=1 → ocr
    Default: agent.
    """
    chosen = _normalize_extractor(override)
    if chosen:
        return chosen
    raw = (os.environ.get("PFD_EL_EXTRACTOR") or "").strip().lower()
    chosen = _normalize_extractor(raw)
    if chosen:
        return chosen
    ocr_only = (os.environ.get("PFD_EL_OCR_ONLY") or "").strip().lower()
    if ocr_only in {"1", "true", "yes", "on"}:
        return "ocr"
    return "agent"


@app.get("/health")
async def health() -> dict:
    import os

    mode = _extractor_mode()
    return {
        "ok": True,
        "service": "pfd-el",
        "extractor": mode,
        "agent": mode == "agent"
        and bool((os.environ.get("CURSOR_API_KEY") or "").strip()),
        "ocr_only": mode == "ocr",
    }


def _run_cmd(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    """Blocking helper — always call via asyncio.to_thread so /health stays up."""
    return subprocess.run(cmd, capture_output=True, text=True, check=False)


_JOBS = WORK_ROOT / "_jobs"
_background: set[asyncio.Task] = set()


def _write_job(job_id: str, payload: dict) -> None:
    _JOBS.mkdir(parents=True, exist_ok=True)
    dest = _JOBS / f"{job_id}.json"
    tmp = dest.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload), encoding="utf-8")
    tmp.replace(dest)


def _read_job(job_id: str) -> dict | None:
    path = _JOBS / f"{job_id}.json"
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


def _phase(job_id: str, phase: str) -> None:
    current = _read_job(job_id) or {}
    current["status"] = "running"
    current["phase"] = phase
    _write_job(job_id, current)


async def _finish_job(
    job_id: str,
    pdf_bytes: bytes,
    filename: str,
    job_name: str,
    extractor: str,
) -> None:
    """Run extract off the request so proxies never wait on the first response byte."""
    try:
        result = await _generate_impl(
            pdf_bytes=pdf_bytes,
            filename=filename,
            job_name=job_name,
            job_id=job_id,
            extractor=extractor,
        )
        _write_job(
            job_id,
            {
                "status": "done",
                "phase": "Ready",
                "extractor": extractor,
                **result,
            },
        )
    except HTTPException as exc:
        detail = exc.detail if isinstance(exc.detail, str) else str(exc.detail)
        _write_job(job_id, {"status": "error", "detail": detail, "extractor": extractor})
    except Exception as exc:  # noqa: BLE001
        _write_job(
            job_id,
            {
                "status": "error",
                "detail": f"PFD generate crashed: {type(exc).__name__}: {exc}",
                "extractor": extractor,
            },
        )


@app.post("/generate")
async def generate(
    file: UploadFile = File(...),
    job_name: str = Form("my-pfd"),
    extractor: str = Form(""),
) -> dict:
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Upload a PFD PDF.")
    pdf_bytes = await file.read()
    if not pdf_bytes:
        raise HTTPException(status_code=400, detail="PDF is empty.")

    mode = _extractor_mode(extractor)
    if mode == "agent":
        import os

        if not (os.environ.get("CURSOR_API_KEY") or "").strip():
            raise HTTPException(
                status_code=400,
                detail=(
                    "Interpretation using Agent needs CURSOR_API_KEY on the server. "
                    "Choose Interpretation using Program, or set the API key."
                ),
            )

    job_id = uuid.uuid4().hex
    slug = _safe_slug(job_name or Path(file.filename).stem)
    phase = (
        "PDF saved. Starting Program (OCR) extract."
        if mode == "ocr"
        else "PDF saved. Starting Agent extract."
    )
    _write_job(
        job_id,
        {
            "status": "running",
            "phase": phase,
            "job": slug,
            "source_name": file.filename,
            "extractor": mode,
        },
    )
    task = asyncio.create_task(
        _finish_job(job_id, pdf_bytes, file.filename, job_name, mode)
    )
    _background.add(task)
    task.add_done_callback(_background.discard)
    return {
        "job_id": job_id,
        "status": "running",
        "phase": phase,
        "job": slug,
        "source_name": file.filename,
        "extractor": mode,
    }


@app.get("/jobs/{job_id}")
async def job_status(job_id: str) -> dict:
    if not re.fullmatch(r"[a-f0-9]{32}", job_id):
        raise HTTPException(status_code=404, detail="Job not found")
    payload = _read_job(job_id)
    if payload is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return payload


async def _generate_impl(
    *,
    pdf_bytes: bytes,
    filename: str,
    job_name: str,
    job_id: str,
    extractor: str | None = None,
) -> dict:
    run_auto = SKILL_SCRIPTS / "run_auto.py"
    build_kg = SKILL_SCRIPTS / "build_kg.py"
    build = SKILL_SCRIPTS / "build_equipment_list.py"
    if not run_auto.exists() or not build_kg.exists() or not build.exists():
        raise HTTPException(status_code=500, detail="Pipeline scripts missing.")

    slug = _safe_slug(job_name or Path(filename).stem)
    # One folder per upload so a second file with the same name cannot wipe a running job.
    work = WORK_ROOT / job_id
    if work.exists():
        shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True, exist_ok=True)
    (work / "extract").mkdir(exist_ok=True)

    pdf_path = work / Path(filename).name
    pdf_path.write_bytes(pdf_bytes)

    out_xlsx = OUTPUTS / f"{slug}_{job_id[:8]}_Equipment_List.xlsx"
    if out_xlsx.exists():
        out_xlsx.unlink()

    extractor = _extractor_mode(extractor)
    _phase(
        job_id,
        "Rendering the PDF and reading tables with OCR (Program)."
        if extractor == "ocr"
        else "Rendering the PDF and reading the HMB tables (Agent).",
    )
    # Extract only. No Excel here — neither OCR nor the agent fills workbook cells;
    # build_equipment_list.py writes the Excel after JSON is ready.
    cmd = [
        sys.executable,
        str(run_auto),
        str(pdf_path),
        "--work",
        str(work),
        "--long-edge",
        "3600",
        "--jpeg-quality",
        "93",
        "--format",
        "jpeg",
        "--skip-kg",
    ]
    # Optional pure-OCR lab switch only. Website Program mode must still attach
    # verified / bundled diamonds + HMB packs so Cap/Duty/Op can fill — spatial
    # diamond OCR alone often invents wrong stream ids (e.g. 2040 vs 204).
    pure_ocr = (os.environ.get("PFD_EL_PURE_OCR") or "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }
    if extractor == "ocr" and pure_ocr:
        cmd += ["--skip-bundled", "--skip-verified-links"]
    try:
        proc = await asyncio.to_thread(_run_cmd, cmd)
    except OSError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    log = ((proc.stdout or "") + (proc.stderr or "")).strip()
    ready = (work / "extract" / "pages_index.json").exists() or (
        work / "extract" / "pfd_equipment.json"
    ).exists()
    if proc.returncode != 0 and not ready:
        raise HTTPException(
            status_code=500,
            detail=(log[-2500:] if log else "PFD extract failed"),
        )

    if extractor == "ocr":
        # run_auto already wrote legend + spatial-OCR stream diamonds into
        # extract/pages/*/pfd_equipment.json. Skip Cursor agent entirely.
        _phase(
            job_id,
            "Program mode: legend + stream-diamond OCR (Cursor agent off).",
        )
        log = (
            log
            + "\nextractor=ocr (Program / OCR; Cursor agent skipped"
            + ("; pure OCR — bundled/verified skipped)" if pure_ocr else
               "; verified/bundled diamonds + HMB packs enabled for Cap/Duty)")
        ).strip()
    else:
        from agent_extract import agent_lock, fill_equipment_json

        def _waiting() -> None:
            _phase(
                job_id,
                "Waiting for the Cursor agent. Another drawing is being read.",
            )

        _phase(
            job_id,
            "Cursor agent is reading tags and stream diamonds on your current plan.",
        )
        try:
            async with agent_lock(WORK_ROOT, _waiting):
                _phase(
                    job_id,
                    "Cursor agent is reading tags and stream diamonds on your current plan.",
                )
                agent_text = await fill_equipment_json(work)
        except RuntimeError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        log = (log + "\n" + (agent_text or "")).strip()

    # Merge even-page HMB numbers into the odd-page PFD extract again so
    # Cap/Duty/Op/Design columns can fill (after OCR and/or agent diamonds).
    _phase(job_id, "Attaching companion HMB tables to each PFD page.")
    try:
        sys.path.insert(0, str(SKILL_SCRIPTS))
        from run_auto import _attach_companion_hmb_and_relink  # type: ignore

        await asyncio.to_thread(
            _attach_companion_hmb_and_relink,
            work,
            skip_stream_ocr=False,
            skip_bundled=(extractor == "ocr" and pure_ocr),
        )
    except Exception as exc:  # noqa: BLE001
        log = (log + f"\ncompanion HMB re-attach skipped: {exc}").strip()

    _phase(
        job_id,
        "Building the equipment list Excel from OCR JSON."
        if extractor == "ocr"
        else "Building the equipment list Excel from the agent's JSON.",
    )
    kg_proc = await asyncio.to_thread(
        _run_cmd,
        [
            sys.executable,
            str(build_kg),
            str(work),
            "--plant-id",
            slug,
            "--source-file",
            str(pdf_path),
        ],
    )
    log = (log + "\n" + ((kg_proc.stdout or "") + (kg_proc.stderr or "")).strip()).strip()
    if kg_proc.returncode != 0 or not (work / "kg" / "graph.json").exists():
        msg = ((kg_proc.stdout or "") + (kg_proc.stderr or "")).strip()
        raise HTTPException(
            status_code=500,
            detail=(msg[-2500:] if msg else "Knowledge graph build failed"),
        )

    proc2 = await asyncio.to_thread(
        _run_cmd,
        [
            sys.executable,
            str(build),
            str(work),
            "--out",
            str(out_xlsx),
            "--system-purpose",
        ],
    )
    log = (log + "\n" + ((proc2.stdout or "") + (proc2.stderr or "")).strip()).strip()
    if proc2.returncode != 0 or not out_xlsx.exists():
        msg = ((proc2.stdout or "") + (proc2.stderr or "")).strip()
        raise HTTPException(
            status_code=500,
            detail=(msg[-2500:] if msg else "Excel build failed"),
        )

    rows, stats = _preview_from_work(work)
    excel_b64 = base64.b64encode(out_xlsx.read_bytes()).decode("ascii")

    # Confirm System Purpose + design params made it into the file the user downloads
    sheets: list[str] = []
    design_filled = 0
    try:
        from openpyxl import load_workbook

        wb = load_workbook(out_xlsx, read_only=True, data_only=True)
        sheets = list(wb.sheetnames)
        equip_sheets = [
            s
            for s in wb.sheetnames
            if s == "Equip List" or s.startswith("Page") or s.endswith("Equip List")
        ] or [wb.sheetnames[0]]
        for sheet_name in equip_sheets:
            equip = wb[sheet_name]
            header_row = None
            headers: list[str] = []
            for i, row in enumerate(
                equip.iter_rows(min_row=1, max_row=15, values_only=True), start=1
            ):
                vals = [str(c or "") for c in row]
                if any("Operating Pressure" in v or "Capacity" in v for v in vals):
                    header_row, headers = i, vals
                    break
            if not header_row or not headers:
                continue
            op_i = next(
                (i for i, h in enumerate(headers) if "Operating Pressure" in h), None
            )
            ot_i = next(
                (i for i, h in enumerate(headers) if "Operating Temperature" in h), None
            )
            duty_i = next(
                (i for i, h in enumerate(headers) if "Duty" in h or "Exchanger" in h),
                None,
            )
            cap_i = next((i for i, h in enumerate(headers) if "Capacity" in h), None)
            for r in equip.iter_rows(
                min_row=header_row + 1, max_row=header_row + 120, values_only=True
            ):
                if not any(r):
                    continue
                if (
                    (op_i is not None and r[op_i] not in (None, ""))
                    or (ot_i is not None and r[ot_i] not in (None, ""))
                    or (duty_i is not None and r[duty_i] not in (None, ""))
                    or (cap_i is not None and r[cap_i] not in (None, ""))
                ):
                    design_filled += 1
        wb.close()
    except Exception:  # noqa: BLE001
        pass

    warning = None
    if not rows:
        warning = (
            "No equipment tags were found on this PDF. "
            "Scanned/image-only drawings may need a clearer legend, "
            "or a drawing with a text layer (like PFD-2)."
        )
    elif "System Purpose" not in sheets:
        warning = (
            (warning + " " if warning else "")
            + "System Purpose sheet was not added — check pipeline logs."
        ).strip()
    elif design_filled == 0:
        # Distinguish empty HMB vs missing/wrong stream-diamond links.
        hmb_filled = 0
        linked_eq = 0
        try:
            from pfd2el.hmb_fill import hmb_fill_count, load_hmb_file
            from pfd2el.models import PfdExtraction

            hmb_path = work / "extract" / "hmb_streams.json"
            pfd_path = work / "extract" / "pfd_equipment.json"
            if hmb_path.exists():
                hmb_filled = hmb_fill_count(load_hmb_file(hmb_path))
            if pfd_path.exists():
                pe = PfdExtraction.model_validate_json(
                    pfd_path.read_text(encoding="utf-8")
                )
                linked_eq = sum(
                    1
                    for e in pe.equipment
                    if e.inlet_streams or e.outlet_streams
                )
        except Exception:  # noqa: BLE001
            pass
        if hmb_filled == 0:
            detail = (
                "HMB numbers were not recovered for this drawing "
                "(outlined tables often need a clearer scan or companion HMB page)."
            )
        elif linked_eq == 0:
            detail = (
                f"HMB recovered {hmb_filled} streams, but no equipment has "
                "stream-diamond links — Cap/Duty/Op cannot be calculated."
            )
        else:
            detail = (
                f"HMB recovered {hmb_filled} streams and {linked_eq} equipment "
                "have diamond links, but Cap/Duty/Op still blank — linked stream "
                "ids likely do not match the HMB table."
            )
        warning = (
            (warning + " " if warning else "")
            + "Equipment tags found, but Cap/Duty/Op columns are blank — "
            + detail
        ).strip()

    return {
        "job": slug,
        "source_name": filename,
        "page_count": int(stats.get("page_count") or 1),
        "node_count": int(stats.get("node_count") or 0),
        "rows": rows,
        "excel_filename": out_xlsx.name,
        "excel_base64": excel_b64,
        "excel_sheets": sheets,
        "design_rows_filled": design_filled,
        "has_system_purpose": "System Purpose" in sheets,
        "warning": warning,
        "log_tail": log[-2500:] if log else "",
    }

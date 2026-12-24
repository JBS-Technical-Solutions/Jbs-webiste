"""PFD + P&ID + Risk Matrix + Piping Spec → HAZOP worksheet API."""

from __future__ import annotations

import asyncio
import base64
import json
import re
import shutil
import uuid
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware

from hazop.pipeline import SAMPLES, run_job

ROOT = Path(__file__).resolve().parent
WORK_ROOT = ROOT / "work"
OUTPUTS = ROOT / "outputs"
WORK_ROOT.mkdir(parents=True, exist_ok=True)
OUTPUTS.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="JBS PFD + P&ID → HAZOP", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

_jobs: dict[str, dict] = {}
_background: set[asyncio.Task] = set()


def _safe_slug(name: str) -> str:
    s = re.sub(r"[^\w\-]+", "-", name.strip())
    return (s.strip("-") or "hazop-job")[:60]


def _job_path(job_id: str) -> Path:
    return WORK_ROOT / job_id / "job.json"


def _write_job(job_id: str, payload: dict) -> None:
    _jobs[job_id] = payload
    path = _job_path(job_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def _read_job(job_id: str) -> dict | None:
    if job_id in _jobs:
        return _jobs[job_id]
    path = _job_path(job_id)
    if not path.exists():
        return None
    payload = json.loads(path.read_text(encoding="utf-8"))
    _jobs[job_id] = payload
    return payload


def _phase(job_id: str, message: str) -> None:
    current = _read_job(job_id) or {}
    current["status"] = "running"
    current["phase"] = message
    _write_job(job_id, current)


async def _save_upload(upload: UploadFile, dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(await upload.read())
    if dest.stat().st_size == 0:
        raise HTTPException(status_code=400, detail=f"{upload.filename or dest.name} is empty.")
    return dest


def _check_name(upload: UploadFile, allowed: tuple[str, ...], label: str) -> str:
    name = upload.filename or ""
    if not name.lower().endswith(allowed):
        raise HTTPException(status_code=400, detail=f"{label} must be one of: {', '.join(allowed)}")
    return name


@app.get("/health")
def health() -> dict:
    return {"ok": True, "service": "pfd-hazop"}


async def _finish(
    job_id: str,
    *,
    pfd_path: Path,
    pid_path: Path,
    spec_path: Path,
    matrix_path: Path,
    job_name: str,
    sample: bool,
    extractor: str = "ocr",
) -> None:
    try:
        work = WORK_ROOT / job_id
        slug = _safe_slug(job_name)
        out_xlsx = OUTPUTS / f"{slug}_{job_id[:8]}_HAZOP_Worksheet.xlsx"
        result = await asyncio.to_thread(
            run_job,
            work=work,
            pfd_path=pfd_path,
            pid_path=pid_path,
            spec_path=spec_path,
            matrix_path=matrix_path,
            job=slug,
            out_xlsx=out_xlsx,
            sample=sample,
            progress=lambda msg: _phase(job_id, msg),
            extractor=extractor,
        )
        excel_b64 = base64.b64encode(out_xlsx.read_bytes()).decode("ascii")
        _write_job(
            job_id,
            {
                "status": "done",
                "phase": "Worksheet ready.",
                "job": slug,
                "source_names": {
                    "pfd": pfd_path.name,
                    "pid": pid_path.name,
                    "spec": spec_path.name,
                    "matrix": matrix_path.name,
                },
                "extractor": extractor,
                "summary": result["summary"],
                "nodes": result["nodes"],
                "rows": result["rows"],
                "excel_filename": out_xlsx.name,
                "excel_base64": excel_b64,
                "warning": result.get("warning"),
            },
        )
    except HTTPException as exc:
        detail = exc.detail if isinstance(exc.detail, str) else str(exc.detail)
        _write_job(job_id, {"status": "error", "detail": detail})
    except Exception as exc:  # noqa: BLE001
        _write_job(job_id, {"status": "error", "detail": f"{type(exc).__name__}: {exc}"})


@app.post("/generate")
async def generate(
    pfd: UploadFile = File(...),
    pid: UploadFile = File(...),
    piping_spec: UploadFile = File(...),
    risk_matrix: UploadFile = File(...),
    job_name: str = Form("my-hazop"),
    extractor: str = Form("agent"),
) -> dict:
    pfd_name = _check_name(pfd, (".pdf",), "PFD")
    pid_name = _check_name(pid, (".pdf",), "P&ID")
    spec_name = _check_name(piping_spec, (".xlsx", ".xlsm", ".pdf"), "Piping spec")
    matrix_name = _check_name(risk_matrix, (".xlsx", ".xlsm", ".pdf", ".jpg", ".jpeg", ".png", ".webp", ".json"), "Risk matrix")

    job_id = uuid.uuid4().hex
    work = WORK_ROOT / job_id
    if work.exists():
        shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True, exist_ok=True)
    uploads = work / "uploads"
    pfd_path = await _save_upload(pfd, uploads / Path(pfd_name).name)
    pid_path = await _save_upload(pid, uploads / Path(pid_name).name)
    spec_path = await _save_upload(piping_spec, uploads / Path(spec_name).name)
    matrix_path = await _save_upload(risk_matrix, uploads / Path(matrix_name).name)

    mode = "ocr" if (extractor or "").strip().lower() in {"ocr", "program"} else "agent"
    if mode == "agent":
        from hazop.agent_kg import agent_ready

        if not agent_ready():
            raise HTTPException(
                status_code=400,
                detail="Interpretation using Agent needs CURSOR_API_KEY on the server. Choose Interpretation using OCR, or set the API key.",
            )
    phase = "Files saved. Starting Program (OCR) extract." if mode == "ocr" else "Files saved. Starting Agent extract."
    _write_job(job_id, {"status": "running", "phase": phase, "job": _safe_slug(job_name), "extractor": mode})
    task = asyncio.create_task(
        _finish(
            job_id,
            pfd_path=pfd_path,
            pid_path=pid_path,
            spec_path=spec_path,
            matrix_path=matrix_path,
            job_name=job_name,
            sample=False,
            extractor=mode,
        )
    )
    _background.add(task)
    task.add_done_callback(_background.discard)
    return {"job_id": job_id, "status": "running", "phase": "Files saved. Starting HAZOP.", "job": _safe_slug(job_name)}


@app.post("/sample")
async def sample(job_name: str = Form("fuel-gas-hazop")) -> dict:
    required = [
        SAMPLES / "PFD_Fuel_gas_system.pdf",
        SAMPLES / "Merged_PIDs.pdf",
        SAMPLES / "Piping_Spec.xlsx",
        SAMPLES / "risk_matrix.jpg",
    ]
    missing = [p.name for p in required if not p.exists()]
    if missing:
        raise HTTPException(status_code=500, detail=f"Sample files missing: {', '.join(missing)}")
    job_id = uuid.uuid4().hex
    work = WORK_ROOT / job_id
    work.mkdir(parents=True, exist_ok=True)
    _write_job(job_id, {"status": "running", "phase": "Loading sample fuel-gas study.", "job": _safe_slug(job_name)})
    task = asyncio.create_task(
        _finish(
            job_id,
            pfd_path=required[0],
            pid_path=required[1],
            spec_path=required[2],
            matrix_path=required[3],
            job_name=job_name,
            sample=True,
        )
    )
    _background.add(task)
    task.add_done_callback(_background.discard)
    return {"job_id": job_id, "status": "running", "phase": "Loading sample fuel-gas study.", "job": _safe_slug(job_name)}


@app.get("/jobs/{job_id}")
def job_status(job_id: str) -> dict:
    if not re.fullmatch(r"[a-f0-9]{32}", job_id):
        raise HTTPException(status_code=404, detail="Job not found")
    payload = _read_job(job_id)
    if payload is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return payload

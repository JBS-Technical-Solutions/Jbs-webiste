"""PFD → Equipment List API for the Next.js frontend.

POST /generate  multipart: file (PDF), job_name (optional)
GET  /health
"""

from __future__ import annotations

import base64
import json
import re
import subprocess
import sys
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


@app.get("/health")
def health() -> dict:
    return {"ok": True, "service": "pfd-el"}


@app.post("/generate")
async def generate(
    file: UploadFile = File(...),
    job_name: str = Form("my-pfd"),
) -> dict:
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Upload a PFD PDF.")

    run_auto = SKILL_SCRIPTS / "run_auto.py"
    if not run_auto.exists():
        raise HTTPException(status_code=500, detail="Pipeline scripts missing.")

    slug = _safe_slug(job_name or Path(file.filename).stem)
    work = WORK_ROOT / slug
    work.mkdir(parents=True, exist_ok=True)
    (work / "extract").mkdir(exist_ok=True)

    pdf_path = work / Path(file.filename).name
    pdf_path.write_bytes(await file.read())

    out_xlsx = OUTPUTS / f"{slug}_Equipment_List.xlsx"
    cmd = [
        sys.executable,
        str(run_auto),
        str(pdf_path),
        "--work",
        str(work),
        "--out",
        str(out_xlsx),
        "--long-edge",
        "3000",
        "--format",
        "jpeg",
        # Keep overview rasters so tag OCR can run on image-only PFDs.
        "--incremental-excel",
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    except OSError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    log = ((proc.stdout or "") + (proc.stderr or "")).strip()
    ready = (work / "extract" / "pfd_equipment.json").exists() or (
        work / "kg" / "graph.json"
    ).exists()
    if proc.returncode != 0 and not ready:
        raise HTTPException(
            status_code=500,
            detail=(log[-2500:] if log else "PFD extract failed"),
        )

    # Rebuild Excel if missing
    if not out_xlsx.exists():
        build = SKILL_SCRIPTS / "build_equipment_list.py"
        proc2 = subprocess.run(
            [sys.executable, str(build), str(work), "--out", str(out_xlsx)],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc2.returncode != 0 or not out_xlsx.exists():
            msg = ((proc2.stdout or "") + (proc2.stderr or "")).strip()
            raise HTTPException(
                status_code=500,
                detail=(msg[-2500:] if msg else "Excel build failed"),
            )

    rows, stats = _preview_from_work(work)
    excel_b64 = base64.b64encode(out_xlsx.read_bytes()).decode("ascii")

    warning = None
    if not rows:
        warning = (
            "No equipment tags were found on this PDF. "
            "Scanned/image-only drawings may need a clearer legend, "
            "or a drawing with a text layer (like PFD-2)."
        )

    return {
        "job": slug,
        "source_name": file.filename,
        "page_count": int(stats.get("page_count") or 1),
        "node_count": int(stats.get("node_count") or 0),
        "rows": rows,
        "excel_filename": out_xlsx.name,
        "excel_base64": excel_b64,
        "warning": warning,
        "log_tail": log[-2000:] if log else "",
    }

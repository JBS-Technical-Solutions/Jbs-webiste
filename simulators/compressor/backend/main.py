"""
FastAPI backend for the JBS centrifugal compressor digital twin.

Run:  .venv\\Scripts\\uvicorn main:app --reload --port 8003
Docs: http://localhost:8003/docs
"""

from __future__ import annotations

import os
from pathlib import Path

import joblib
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from compressor.config import (
    CLASSIFIER_PATH,
    INPUT_COLS,
    META_PATH,
    OUTPUT_COLS,
    SEVERITY_PATH,
    TWIN_PATH,
)
from compressor.curves import (
    AVAILABLE_RPMS,
    delta_p_vs_efficiency_curves,
    delta_p_vs_power_curves,
    delta_p_vs_temperature_curves,
    flow_vs_efficiency_curves,
    flow_vs_power_curves,
)
from compressor.inference import diagnose_performance, load_artifacts

ARTIFACTS = Path(__file__).resolve().parent / "models"
REQUIRED = [
    TWIN_PATH.name,
    CLASSIFIER_PATH.name,
    SEVERITY_PATH.name,
    META_PATH.name,
]
missing = [f for f in REQUIRED if not (ARTIFACTS / f).exists()]
if missing:
    raise RuntimeError(
        f"Missing model files {missing} in {ARTIFACTS}. "
        "Copy trained artifacts from Compressor Model/models or run train_models.py."
    )

app = FastAPI(title="JBS Compressor Digital Twin API", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000").split(","),
    allow_methods=["*"],
    allow_headers=["*"],
)

API_KEY = os.getenv("API_KEY")


@app.middleware("http")
async def require_api_key(request: Request, call_next):
    if API_KEY and request.url.path != "/" and request.headers.get("x-api-key") != API_KEY:
        return JSONResponse({"detail": "Unauthorized"}, status_code=401)
    return await call_next(request)


@app.on_event("startup")
def _warmup() -> None:
    load_artifacts()


@app.get("/")
def root():
    return {"service": "JBS compressor digital twin API"}


class DiagnoseRequest(BaseModel):
    inputs: dict[str, float] = Field(default_factory=dict)
    outputs: dict[str, float] = Field(default_factory=dict)


@app.get("/health")
def health() -> dict:
    return {"ok": True}


@app.get("/info")
def info() -> dict:
    meta = joblib.load(META_PATH)
    return {
        "input_cols": INPUT_COLS,
        "output_cols": OUTPUT_COLS,
        "input_ranges": meta.get("input_ranges", {}),
        "output_ranges": meta.get("output_ranges", {}),
        "examples": meta.get("examples", {}),
        "twin_metrics": meta.get("twin_metrics", {}),
        "fault_metrics": meta.get("fault_metrics", {}),
    }


@app.post("/diagnose")
def diagnose(body: DiagnoseRequest) -> dict:
    try:
        inputs = {c: float(body.inputs[c]) for c in INPUT_COLS}
        outputs = {c: float(body.outputs[c]) for c in OUTPUT_COLS}
    except KeyError as exc:
        raise HTTPException(status_code=400, detail=f"Missing field: {exc}") from exc
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=f"Invalid number: {exc}") from exc

    try:
        return diagnose_performance(inputs, outputs)
    except Exception as exc:  # noqa: BLE001 — surface model errors to UI
        raise HTTPException(status_code=500, detail=str(exc)) from exc


def _curve_rpm_ok(rpm: float | None) -> None:
    if rpm is not None and rpm not in AVAILABLE_RPMS and (rpm < 1000 or rpm > 20000):
        raise HTTPException(status_code=400, detail="rpm out of range")


@app.get("/curves/flow-vs-power")
def flow_vs_power(
    rpm: float | None = None,
    delta_p: float | None = None,
    delta_p_tol: float = 20.0,
) -> dict:
    try:
        _curve_rpm_ok(rpm)
        return flow_vs_power_curves(rpm=rpm, delta_p=delta_p, delta_p_tol=delta_p_tol)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/curves/flow-vs-efficiency")
def flow_vs_efficiency(
    rpm: float | None = None,
    delta_p: float | None = None,
    delta_p_tol: float = 20.0,
) -> dict:
    try:
        _curve_rpm_ok(rpm)
        return flow_vs_efficiency_curves(rpm=rpm, delta_p=delta_p, delta_p_tol=delta_p_tol)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/curves/delta-p-vs-power")
def delta_p_vs_power(
    rpm: float | None = None,
    flow: float | None = None,
    flow_tol: float = 15.0,
) -> dict:
    try:
        _curve_rpm_ok(rpm)
        return delta_p_vs_power_curves(rpm=rpm, flow=flow, flow_tol=flow_tol)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/curves/delta-p-vs-efficiency")
def delta_p_vs_efficiency(
    rpm: float | None = None,
    flow: float | None = None,
    flow_tol: float = 15.0,
) -> dict:
    try:
        _curve_rpm_ok(rpm)
        return delta_p_vs_efficiency_curves(rpm=rpm, flow=flow, flow_tol=flow_tol)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/curves/delta-p-vs-temperature")
def delta_p_vs_temperature(
    rpm: float | None = None,
    flow: float | None = None,
    flow_tol: float = 15.0,
) -> dict:
    try:
        _curve_rpm_ok(rpm)
        return delta_p_vs_temperature_curves(rpm=rpm, flow=flow, flow_tol=flow_tol)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=str(exc)) from exc

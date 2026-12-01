"""Characteristic curves from labeled compressor sheets."""

from __future__ import annotations

from functools import lru_cache

import numpy as np
import pandas as pd
from scipy.interpolate import LinearNDInterpolator, NearestNDInterpolator
from scipy.spatial import cKDTree

from .config import DATA_PATH
from .preprocess import load_all_data

CURVE_CASES = (
    {
        "id": "fresh",
        "label": "Fresh",
        "sheet": "Data-Fresh",
        "color": "#3ecfcf",
    },
    {
        "id": "fouling_100",
        "label": "Fouling 100%",
        "sheet": "Data-DTR1-100%",
        "color": "#ff8a3d",
    },
    {
        "id": "seal_10",
        "label": "Seal leak 10%",
        "sheet": "Data-Fresh_10%SL",
        "color": "#4da3ff",
    },
)

# Back-compat alias
FLOW_POWER_CASES = CURVE_CASES

AVAILABLE_RPMS = (5200.0, 5500.0, 5800.0)
DEFAULT_DP_TOL = 20.0
DEFAULT_FLOW_TOL = 15.0

Y_SPECS = {
    "power": {
        "column": "Power",
        "key": "power",
        "label": "Power",
        "unit": "hp",
    },
    "efficiency": {
        "column": "Polytropic Efficiency",
        "key": "efficiency",
        "label": "Polytropic Efficiency",
        "unit": "%",
    },
    "temperature": {
        "column": "Outlet Temp",
        "key": "temperature",
        "label": "Outlet Temp",
        "unit": "°F",
    },
}


@lru_cache(maxsize=1)
def _labeled_frame() -> pd.DataFrame:
    df = load_all_data(DATA_PATH).copy()
    df["delta_p"] = df["Outlet Press"] - df["Inlet Pressure"]
    return df


def clear_curve_cache() -> None:
    _labeled_frame.cache_clear()


def nearest_rpm(rpm: float | None) -> float:
    if rpm is None or not np.isfinite(rpm):
        return 5500.0
    return float(min(AVAILABLE_RPMS, key=lambda v: abs(v - float(rpm))))


def _sheet_at_rpm(df: pd.DataFrame, sheet: str, rpm: float) -> pd.DataFrame:
    return df[(df["source_sheet"] == sheet) & (np.isclose(df["Compressor Speed"], rpm))].copy()


def _case_frames(rpm: float) -> list[pd.DataFrame]:
    df = _labeled_frame()
    frames = [_sheet_at_rpm(df, case["sheet"], rpm) for case in CURVE_CASES]
    if any(f.empty for f in frames):
        raise ValueError(f"No rows at {rpm:g} rpm for one or more cases.")
    return frames


def _pick_target_value(
    frames: list[pd.DataFrame],
    column: str,
    preferred: float | None,
    tol: float,
    step: float,
) -> float:
    """Pick a held constant that maximizes min coverage across cases."""
    lo = max(float(f[column].min()) for f in frames)
    hi = min(float(f[column].max()) for f in frames)
    if lo >= hi:
        return float(frames[0][column].median())

    if preferred is not None and np.isfinite(preferred) and lo <= preferred <= hi:
        return float(preferred)

    candidates = np.arange(np.ceil(lo), np.floor(hi) + 1e-9, step)
    if len(candidates) == 0:
        return float(np.mean([lo, hi]))

    best_target = float(candidates[0])
    best_score = (-1, -1.0)
    for target in candidates:
        counts = [int(frame[column].between(target - tol, target + tol).sum()) for frame in frames]
        score = (min(counts), float(np.mean(counts)))
        if score > best_score:
            best_score = score
            best_target = float(target)
    return best_target


def _pick_target_dp(rpm: float, preferred: float | None, tol: float) -> float:
    return _pick_target_value(_case_frames(rpm), "delta_p", preferred, tol, step=5.0)


def _pick_target_flow(rpm: float, preferred: float | None, tol: float) -> float:
    return _pick_target_value(
        _case_frames(rpm), "Gas Actual Flow", preferred, tol, step=10.0
    )


def _slice_curve(
    frame: pd.DataFrame,
    *,
    x_column: str,
    x_key: str,
    hold_column: str,
    hold_key: str,
    hold_value: float,
    hold_tol: float,
    y_column: str,
    y_key: str,
    n_points: int = 48,
    query_scale: tuple[float, float] = (1.0, 0.35),
) -> list[dict[str, float]]:
    """Interpolate y vs x while holding one operating coordinate constant."""
    if frame.empty:
        return []

    pts = frame[[x_column, hold_column]].to_numpy(dtype=float)
    y_vals = frame[y_column].to_numpy(dtype=float)

    band = frame[frame[hold_column].between(hold_value - hold_tol, hold_value + hold_tol)]
    if len(band) < 3:
        band = frame[
            frame[hold_column].between(hold_value - hold_tol * 1.5, hold_value + hold_tol * 1.5)
        ]
    if band.empty:
        return []

    x_min = float(band[x_column].min())
    x_max = float(band[x_column].max())
    if x_max <= x_min:
        return [
            {
                x_key: float(band[x_column].iloc[0]),
                y_key: float(band[y_column].iloc[0]),
                hold_key: float(band[hold_column].iloc[0]),
            }
        ]

    x_grid = np.linspace(x_min, x_max, n_points)
    query = np.column_stack([x_grid, np.full(n_points, hold_value)])

    linear = LinearNDInterpolator(pts, y_vals)
    nearest = NearestNDInterpolator(pts, y_vals)
    scale = np.asarray(query_scale, dtype=float)
    tree = cKDTree(pts * scale)
    _, idx = tree.query(query * scale)
    near_hold = pts[idx, 1]
    ok = np.abs(near_hold - hold_value) <= hold_tol * 1.25
    if ok.sum() < 3:
        ok = np.abs(near_hold - hold_value) <= hold_tol * 1.75

    y = linear(query)
    missing = np.isnan(y)
    y[missing] = nearest(query[missing])

    series = []
    for i, keep in enumerate(ok):
        if not keep or not np.isfinite(y[i]):
            continue
        series.append(
            {
                x_key: float(x_grid[i]),
                y_key: float(y[i]),
                hold_key: float(hold_value),
            }
        )
    return series


def _pack_series(rpm_val: float, builder) -> list[dict]:
    df = _labeled_frame()
    series = []
    for case in CURVE_CASES:
        frame = _sheet_at_rpm(df, case["sheet"], rpm_val)
        points = builder(frame)
        series.append(
            {
                "id": case["id"],
                "label": case["label"],
                "sheet": case["sheet"],
                "color": case["color"],
                "points": points,
                "n_points": len(points),
            }
        )
    return series


def _flow_vs_y_curves(
    y_spec_key: str,
    rpm: float | None = None,
    delta_p: float | None = None,
    delta_p_tol: float = DEFAULT_DP_TOL,
) -> dict:
    spec = Y_SPECS[y_spec_key]
    rpm_val = nearest_rpm(rpm)
    tol = float(delta_p_tol) if delta_p_tol and delta_p_tol > 0 else DEFAULT_DP_TOL
    target_dp = _pick_target_dp(rpm_val, delta_p, tol)

    def builder(frame: pd.DataFrame):
        return _slice_curve(
            frame,
            x_column="Gas Actual Flow",
            x_key="flow",
            hold_column="delta_p",
            hold_key="delta_p",
            hold_value=target_dp,
            hold_tol=tol,
            y_column=spec["column"],
            y_key=spec["key"],
            query_scale=(1.0, 0.35),
        )

    return {
        "x": "Gas Actual Flow",
        "x_unit": "ACFM",
        "x_key": "flow",
        "y": spec["label"],
        "y_unit": spec["unit"],
        "y_key": spec["key"],
        "rpm": rpm_val,
        "delta_p": float(target_dp),
        "delta_p_tol": tol,
        "delta_p_unit": "psi",
        "available_rpms": list(AVAILABLE_RPMS),
        "constraint": "constant_rpm_constant_delta_p",
        "series": _pack_series(rpm_val, builder),
    }


def flow_vs_power_curves(
    rpm: float | None = None,
    delta_p: float | None = None,
    delta_p_tol: float = DEFAULT_DP_TOL,
) -> dict:
    """Actual flow vs power at constant RPM and constant compressor ΔP."""
    return _flow_vs_y_curves("power", rpm=rpm, delta_p=delta_p, delta_p_tol=delta_p_tol)


def flow_vs_efficiency_curves(
    rpm: float | None = None,
    delta_p: float | None = None,
    delta_p_tol: float = DEFAULT_DP_TOL,
) -> dict:
    """Actual flow vs polytropic efficiency at constant RPM and constant ΔP."""
    return _flow_vs_y_curves(
        "efficiency", rpm=rpm, delta_p=delta_p, delta_p_tol=delta_p_tol
    )


def _delta_p_vs_y_curves(
    y_spec_key: str,
    rpm: float | None = None,
    flow: float | None = None,
    flow_tol: float = DEFAULT_FLOW_TOL,
) -> dict:
    """Differential pressure vs y at constant RPM and constant actual flow."""
    spec = Y_SPECS[y_spec_key]
    rpm_val = nearest_rpm(rpm)
    tol = float(flow_tol) if flow_tol and flow_tol > 0 else DEFAULT_FLOW_TOL
    target_flow = _pick_target_flow(rpm_val, flow, tol)

    def builder(frame: pd.DataFrame):
        return _slice_curve(
            frame,
            x_column="delta_p",
            x_key="delta_p",
            hold_column="Gas Actual Flow",
            hold_key="flow",
            hold_value=target_flow,
            hold_tol=tol,
            y_column=spec["column"],
            y_key=spec["key"],
            # Prefer nearby flow over nearby ΔP when querying.
            query_scale=(0.35, 1.0),
        )

    return {
        "x": "Differential Pressure",
        "x_unit": "psi",
        "x_key": "delta_p",
        "y": spec["label"],
        "y_unit": spec["unit"],
        "y_key": spec["key"],
        "rpm": rpm_val,
        "flow": float(target_flow),
        "flow_tol": tol,
        "flow_unit": "ACFM",
        "available_rpms": list(AVAILABLE_RPMS),
        "constraint": "constant_rpm_constant_actual_flow",
        "series": _pack_series(rpm_val, builder),
    }


def delta_p_vs_power_curves(
    rpm: float | None = None,
    flow: float | None = None,
    flow_tol: float = DEFAULT_FLOW_TOL,
) -> dict:
    """Differential pressure vs power at constant RPM and constant actual flow."""
    return _delta_p_vs_y_curves("power", rpm=rpm, flow=flow, flow_tol=flow_tol)


def delta_p_vs_efficiency_curves(
    rpm: float | None = None,
    flow: float | None = None,
    flow_tol: float = DEFAULT_FLOW_TOL,
) -> dict:
    """Differential pressure vs efficiency at constant RPM and constant actual flow."""
    return _delta_p_vs_y_curves(
        "efficiency", rpm=rpm, flow=flow, flow_tol=flow_tol
    )


def delta_p_vs_temperature_curves(
    rpm: float | None = None,
    flow: float | None = None,
    flow_tol: float = DEFAULT_FLOW_TOL,
) -> dict:
    """Differential pressure vs outlet temperature at constant RPM and constant flow."""
    return _delta_p_vs_y_curves(
        "temperature", rpm=rpm, flow=flow, flow_tol=flow_tol
    )

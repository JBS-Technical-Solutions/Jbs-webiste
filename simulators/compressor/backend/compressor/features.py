"""Engineered features for twin + fault diagnosis."""

from __future__ import annotations

import numpy as np
import pandas as pd

from .config import INPUT_COLS, OUTPUT_COLS, RESIDUAL_COLS, SEVERITY_RANGES

ENGINEERED_INPUT_COLS = [
    "pressure_head_proxy",
    "flow_per_rpm",
    "density_flow",
    "std_to_actual_ratio",
    "molar_mw",
]

REL_RESIDUAL_COLS = [f"rel_{c}" for c in OUTPUT_COLS]
FINGERPRINT_COLS = [
    "fp_power",
    "fp_tout",
    "fp_pout",
    "fp_eff",
    "fp_power_over_pout",
    "fp_tout_over_power",
    "rel_l2",
    "rel_signed_power",
    "rel_signed_pout",
]

# Relative residual order: Power, Outlet Temp, Outlet Press, Eff
REL_SCALE = np.array([0.05, 0.02, 0.03, 0.04], dtype=float)

DEFAULT_REL_PROTOTYPES = {
    "Healthy": {0.0: np.array([0.0, 0.0, 0.0, 0.0])},
    "Fouling": {
        50.0: np.array([-0.0745, -0.0359, -0.0553, -0.0835]),
        100.0: np.array([-0.1138, -0.0528, -0.0781, -0.1203]),
    },
    "Seal_Leakage": {
        5.0: np.array([0.0377, 0.0072, -0.0061, -0.0513]),
        10.0: np.array([0.0769, 0.0148, -0.0129, -0.1061]),
    },
}

SEVERITY_BANDS = {
    "Healthy": [0.0],
    "Fouling": [50.0, 100.0],
    "Seal_Leakage": [5.0, 10.0],
}


def add_input_features(df: pd.DataFrame) -> pd.DataFrame:
    """Physics-ish features from operating inputs."""
    out = df.copy()
    speed = out["Compressor Speed"].astype(float).clip(lower=1e-6)
    actual = out["Gas Actual Flow"].astype(float)
    std = out["Gas STD Flow"].astype(float)
    dens = out["Inlet Gas Mass Density"].astype(float)
    pin = out["Inlet Pressure"].astype(float)
    mw = out["Gas MW"].astype(float)
    molar = out["Molar Flow"].astype(float)

    out["pressure_head_proxy"] = pin / dens.clip(lower=1e-6)
    out["flow_per_rpm"] = actual / speed
    out["density_flow"] = dens * actual
    out["std_to_actual_ratio"] = std / actual.clip(lower=1e-6)
    out["molar_mw"] = molar * mw
    return out


def twin_feature_cols() -> list[str]:
    return INPUT_COLS + ENGINEERED_INPUT_COLS


def build_residual_features(
    expected: np.ndarray | pd.DataFrame,
    actual: np.ndarray | pd.DataFrame,
) -> pd.DataFrame:
    """Absolute + relative residuals and fingerprint ratios."""
    exp = np.asarray(expected, dtype=float)
    act = np.asarray(actual, dtype=float)
    delta = act - exp
    rel = delta / np.where(np.abs(exp) < 1e-9, 1.0, exp)

    frame = pd.DataFrame(delta, columns=RESIDUAL_COLS)
    for i, col in enumerate(OUTPUT_COLS):
        frame[f"rel_{col}"] = rel[:, i]

    d_power = delta[:, 0]
    d_tout = delta[:, 1]
    d_pout = delta[:, 2]
    d_eff = delta[:, 3]

    frame["fp_power"] = d_power
    frame["fp_tout"] = d_tout
    frame["fp_pout"] = d_pout
    frame["fp_eff"] = d_eff
    frame["fp_power_over_pout"] = d_power / np.where(np.abs(d_pout) < 1e-6, 1.0, d_pout)
    frame["fp_tout_over_power"] = d_tout / np.where(np.abs(d_power) < 1e-6, 1.0, d_power)
    frame["rel_l2"] = np.linalg.norm(rel, axis=1)
    frame["rel_signed_power"] = rel[:, 0]
    frame["rel_signed_pout"] = rel[:, 2]
    return frame


def diagnosis_feature_cols() -> list[str]:
    return twin_feature_cols() + RESIDUAL_COLS + REL_RESIDUAL_COLS + FINGERPRINT_COLS


def severity_feature_cols() -> list[str]:
    """Relative-only features — more stable for deterioration-rate estimation."""
    return REL_RESIDUAL_COLS + [
        "rel_l2",
        "rel_signed_power",
        "rel_signed_pout",
        "fp_power_over_pout",
        "fp_tout_over_power",
    ]


def relative_vector(deltas: dict | None = None, residual_row: pd.Series | None = None) -> np.ndarray:
    if residual_row is not None:
        return np.array(
            [float(residual_row[f"rel_{c}"]) for c in OUTPUT_COLS], dtype=float
        )
    assert deltas is not None
    return np.array(
        [
            deltas.get("delta_Power", 0.0) / 500.0,
            deltas.get("delta_Outlet Temp", 0.0) / 160.0,
            deltas.get("delta_Outlet Press", 0.0) / 900.0,
            deltas.get("delta_Polytropic Efficiency", 0.0) / 70.0,
        ],
        dtype=float,
    )


def rule_based_fault(deltas: dict, rel: np.ndarray | None = None) -> tuple[str | None, float]:
    """
    High-confidence physics rules from residual signatures.
    Returns (fault_type or None, confidence).
    """
    d_power = deltas.get("delta_Power", 0.0)
    d_tout = deltas.get("delta_Outlet Temp", 0.0)
    d_pout = deltas.get("delta_Outlet Press", 0.0)
    d_eff = deltas.get("delta_Polytropic Efficiency", 0.0)

    if rel is not None:
        r_power, r_tout, r_pout, r_eff = rel
        if (
            abs(r_power) < 0.02
            and abs(r_tout) < 0.01
            and abs(r_pout) < 0.015
            and abs(r_eff) < 0.03
        ):
            return "Healthy", 0.95
        # Elevated power vs healthy baseline cannot be Healthy (seal recycle signature).
        if r_power > 0.025:
            return "Seal_Leakage", 0.93
        # Seal: power up + temp up
        if r_power > 0.015 and r_tout > 0.003 and r_pout > -0.03:
            return "Seal_Leakage", 0.92
        # Fouling: outlet pressure down + power down
        if r_pout < -0.025 and r_power < -0.01:
            return "Fouling", 0.92

    if abs(d_power) < 8 and abs(d_tout) < 1.2 and abs(d_pout) < 12 and abs(d_eff) < 1.5:
        return "Healthy", 0.9
    # Clear power rise vs healthy baseline → seal leakage, even if Tout rise is mild.
    if d_power > 10:
        return "Seal_Leakage", 0.9
    if d_power > 8 and d_tout > 0.4 and d_pout > -25:
        return "Seal_Leakage", 0.88
    if d_pout < -20 and d_power < -5:
        return "Fouling", 0.88
    return None, 0.0


def _prototype_map(
    fault_type: str,
    prototypes: dict | None = None,
) -> dict[float, np.ndarray]:
    raw = (prototypes or DEFAULT_REL_PROTOTYPES).get(fault_type, {})
    out = {0.0: np.zeros(4, dtype=float)}
    for sev, proto in raw.items():
        out[float(sev)] = np.asarray(proto, dtype=float)
    return out


def _prototype_distances(
    fault_type: str,
    rel_vec: np.ndarray,
    prototypes: dict | None = None,
) -> dict[float, float]:
    proto_map = _prototype_map(fault_type, prototypes)
    dists = {}
    for sev, proto in proto_map.items():
        dists[float(sev)] = float(np.linalg.norm((rel_vec - proto) / REL_SCALE))
    return dists


def severity_from_residuals(
    fault_type: str,
    deltas: dict | None = None,
    rel_vec: np.ndarray | None = None,
    prototypes: dict | None = None,
) -> float | None:
    """Nearest relative-residual prototype severity."""
    if fault_type == "Healthy":
        return 0.0
    if rel_vec is None:
        rel_vec = relative_vector(deltas=deltas)
    dists = _prototype_distances(fault_type, rel_vec, prototypes)
    if not dists:
        return None
    # Prefer non-zero bands for nearest-band reporting
    nonzero = {s: d for s, d in dists.items() if s > 0}
    use = nonzero or dists
    return float(min(use, key=use.get))


def continuous_severity(
    fault_type: str,
    rel_vec: np.ndarray,
    prototypes: dict | None = None,
) -> float:
    """
    Piecewise-linear deterioration % along the residual-prototype chain.

    Includes Healthy (0%) so mild residuals map to low rates instead of
    jumping straight to the nearest labeled band (50% / 5%).
    """
    if fault_type == "Healthy":
        return 0.0

    proto_map = _prototype_map(fault_type, prototypes)
    sevs = sorted(proto_map.keys())
    if len(sevs) < 2:
        return float(sevs[0]) if sevs else 0.0

    lo_bound, hi_bound = SEVERITY_RANGES.get(fault_type, (0.0, 100.0))
    rel = np.asarray(rel_vec, dtype=float)

    # Project onto each consecutive prototype segment and pick the best fit.
    best = None
    for i in range(len(sevs) - 1):
        s0, s1 = sevs[i], sevs[i + 1]
        p0, p1 = proto_map[s0], proto_map[s1]
        seg = p1 - p0
        seg_norm2 = float(np.dot(seg / REL_SCALE, seg / REL_SCALE))
        if seg_norm2 < 1e-12:
            continue
        t = float(np.dot((rel - p0) / REL_SCALE, seg / REL_SCALE) / seg_norm2)
        t_clamped = float(np.clip(t, 0.0, 1.0))
        proj = p0 + t_clamped * seg
        dist = float(np.linalg.norm((rel - proj) / REL_SCALE))
        sev = s0 + t_clamped * (s1 - s0)
        cand = (dist, abs(t - t_clamped), sev)
        if best is None or cand < best:
            best = cand

    if best is None:
        # Fallback: inverse-distance blend
        dists = _prototype_distances(fault_type, rel, prototypes)
        inv = {s: 1.0 / (d + 1e-6) for s, d in dists.items()}
        total = sum(inv.values())
        sev = float(sum(s * w for s, w in inv.items()) / total)
    else:
        sev = float(best[2])

    return float(np.clip(sev, lo_bound, hi_bound))


def clamp_severity(fault_type: str, value: float) -> float:
    lo, hi = SEVERITY_RANGES.get(fault_type, (0.0, 100.0))
    if fault_type == "Healthy":
        return 0.0
    return float(np.clip(float(value), lo, hi))


def nearest_severity_band(fault_type: str, severity: float) -> float:
    bands = SEVERITY_BANDS.get(fault_type, [0.0])
    return float(min(bands, key=lambda b: abs(b - float(severity))))


def estimate_severity(
    fault_type: str,
    rel_vec: np.ndarray,
    ml_severity: float | None = None,
    prototypes: dict | None = None,
) -> tuple[float, float]:
    """
    Discrete reference band + continuous deterioration %.

    Continuous estimate prefers the trained regressor when available, otherwise
    piecewise prototype interpolation. Band is the nearest labeled sheet rate.
    """
    if fault_type == "Healthy":
        return 0.0, 0.0

    proto_cont = continuous_severity(fault_type, rel_vec, prototypes)
    if ml_severity is not None and np.isfinite(ml_severity):
        cont = clamp_severity(fault_type, ml_severity)
        # Blend lightly with prototype path so out-of-family ML noise is damped
        cont = clamp_severity(fault_type, 0.85 * cont + 0.15 * proto_cont)
    else:
        cont = proto_cont

    band = nearest_severity_band(fault_type, cont)
    return band, cont

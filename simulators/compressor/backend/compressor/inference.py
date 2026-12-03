"""Diagnose compressor deterioration from measured inputs + outputs."""

from __future__ import annotations

from functools import lru_cache

import joblib
import numpy as np
import pandas as pd

from .config import (
    CLASSIFIER_PATH,
    INPUT_COLS,
    META_PATH,
    OUTPUT_COLS,
    RESIDUAL_COLS,
    SEVERITY_PATH,
    TWIN_PATH,
)
from .explain import explain_fault, rule_hint
from .features import (
    DEFAULT_REL_PROTOTYPES,
    add_input_features,
    build_residual_features,
    diagnosis_feature_cols,
    estimate_severity,
    rule_based_fault,
    severity_feature_cols,
    twin_feature_cols,
)


def _predict_ml_severity(sev_artifact, fault_type: str, sev_feat: pd.DataFrame) -> float | None:
    """Support continuous per-fault regressors and legacy band classifiers."""
    try:
        if isinstance(sev_artifact, dict) and sev_artifact.get("mode") == "continuous_per_fault":
            model = sev_artifact.get("models", {}).get(fault_type)
            if model is None:
                return None
            return float(model.predict(sev_feat)[0])
        return float(sev_artifact.predict(sev_feat)[0])
    except Exception:
        return None


@lru_cache(maxsize=1)
def load_artifacts():
    twin = joblib.load(TWIN_PATH)
    clf = joblib.load(CLASSIFIER_PATH)
    sev = joblib.load(SEVERITY_PATH)
    meta = joblib.load(META_PATH)
    return twin, clf, sev, meta


def clear_artifact_cache():
    load_artifacts.cache_clear()


def _input_frame(values: dict) -> pd.DataFrame:
    row = {col: float(values[col]) for col in INPUT_COLS}
    base = pd.DataFrame([row], columns=INPUT_COLS)
    return add_input_features(base)[twin_feature_cols()]


def _pred_dict(model, X: pd.DataFrame) -> dict:
    pred = np.asarray(model.predict(X)[0], dtype=float)
    return {col: float(pred[i]) for i, col in enumerate(OUTPUT_COLS)}


def _proto_dict(meta: dict) -> dict:
    raw = meta.get("rel_prototypes") or DEFAULT_REL_PROTOTYPES
    out = {}
    for fault, bands in raw.items():
        out[fault] = {float(sev): np.asarray(vec, dtype=float) for sev, vec in bands.items()}
    return out


def diagnose_performance(input_values: dict, output_values: dict) -> dict:
    """
    Measured operating point → deterioration diagnosis.

    1) Healthy baseline model predicts expected outputs from inputs
    2) Residuals = measured outputs − expected (healthy) outputs
    3) Hybrid classifier + physics rules decide Healthy / Fouling / Seal Leakage
    4) Deterioration rate from relative residual fingerprint (robust)
    """
    twin, clf, sev, meta = load_artifacts()
    X = _input_frame(input_values)

    expected = _pred_dict(twin, X)
    measured = {col: float(output_values[col]) for col in OUTPUT_COLS}

    expected_arr = np.array([expected[c] for c in OUTPUT_COLS], dtype=float)
    measured_arr = np.array([measured[c] for c in OUTPUT_COLS], dtype=float)
    residual_feats = build_residual_features(
        expected_arr.reshape(1, -1), measured_arr.reshape(1, -1)
    )

    deltas = {
        RESIDUAL_COLS[i]: float(residual_feats.iloc[0][RESIDUAL_COLS[i]])
        for i in range(len(OUTPUT_COLS))
    }
    delta_by_output = {
        OUTPUT_COLS[i]: float(residual_feats.iloc[0][RESIDUAL_COLS[i]])
        for i in range(len(OUTPUT_COLS))
    }
    rel_vec = np.array(
        [float(residual_feats.iloc[0][f"rel_{c}"]) for c in OUTPUT_COLS], dtype=float
    )

    feat_cols = meta.get("feature_cols", diagnosis_feature_cols())
    feat = pd.concat(
        [X.reset_index(drop=True), residual_feats.reset_index(drop=True)], axis=1
    )[feat_cols]

    proba = clf.predict_proba(feat)[0]
    classes = list(clf.named_steps["model"].classes_)
    ml_idx = int(np.argmax(proba))
    ml_fault = classes[ml_idx]
    ml_conf = float(proba[ml_idx])
    class_probs = {cls: float(p) for cls, p in zip(classes, proba)}

    rule_fault, rule_conf = rule_based_fault(deltas, rel=rel_vec)
    d_power = float(deltas.get("delta_Power", 0.0))
    r_power = float(rel_vec[0])
    # Power clearly above healthy baseline cannot be Healthy (seal-recycle signature).
    elevated_power = d_power > 10.0 or r_power > 0.025

    if rule_fault is not None and (rule_conf >= ml_conf or rule_fault == ml_fault):
        fault_type = rule_fault
        confidence = max(rule_conf, ml_conf)
        source = "hybrid_rule"
        class_probs = {
            c: (
                confidence
                if c == fault_type
                else (1.0 - confidence) / max(len(classes) - 1, 1)
            )
            for c in classes
        }
    else:
        fault_type = ml_fault
        confidence = ml_conf
        source = "ml"

    # Final physics gate: never keep Healthy when measured power is well above baseline.
    if fault_type == "Healthy" and elevated_power:
        fault_type = (
            rule_fault
            if rule_fault is not None and rule_fault != "Healthy"
            else "Seal_Leakage"
        )
        confidence = max(rule_conf, confidence, 0.85)
        source = "physics_gate"
        class_probs = {
            c: (
                confidence
                if c == fault_type
                else (1.0 - confidence) / max(len(classes) - 1, 1)
            )
            for c in classes
        }

    sev_cols = meta.get("severity_feature_cols", severity_feature_cols())
    sev_feat = residual_feats[sev_cols]
    ml_severity = (
        None
        if fault_type == "Healthy"
        else _predict_ml_severity(sev, fault_type, sev_feat)
    )

    prototypes = _proto_dict(meta)
    severity_band, severity_continuous = estimate_severity(
        fault_type, rel_vec, ml_severity=ml_severity, prototypes=prototypes
    )
    # Primary deterioration rate shown to user = continuous estimate
    if fault_type == "Healthy":
        severity = 0.0
        severity_continuous = 0.0
    else:
        severity = float(severity_continuous)

    deviation_pct = {}
    for col in OUTPUT_COLS:
        base = expected[col]
        deviation_pct[col] = float(
            100.0 * (measured[col] - base) / base if abs(base) > 1e-9 else 0.0
        )

    deteriorating = fault_type != "Healthy"
    if fault_type == "Fouling":
        cause = "fouling"
    elif fault_type == "Seal_Leakage":
        cause = "seal_leakage"
    else:
        cause = "none"

    return {
        "expected_outputs": expected,
        "measured_outputs": measured,
        "deltas": deltas,
        "delta_by_output": delta_by_output,
        "deviation_pct": deviation_pct,
        "fault_type": fault_type,
        "cause": cause,
        "severity": severity,
        "severity_band": severity_band,
        "severity_continuous": severity_continuous,
        "confidence": confidence,
        "class_probs": class_probs,
        "deteriorating": deteriorating,
        "source": source,
        "reason": explain_fault(fault_type, severity, deltas, confidence),
        "rule_hint": rule_hint(deltas),
        "conclusion": (
            "Performance is NOT deteriorating (healthy)."
            if not deteriorating
            else (
                f"Performance IS deteriorating due to "
                f"{'impeller fouling' if cause == 'fouling' else 'seal leakage'} "
                f"(deterioration rate {severity:.1f}%)."
            )
        ),
    }

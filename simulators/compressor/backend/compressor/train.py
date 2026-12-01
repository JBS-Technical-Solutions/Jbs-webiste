"""Train Fresh digital twin + fault / deterioration-rate models."""

from __future__ import annotations

from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor
from sklearn.metrics import accuracy_score, classification_report, mean_absolute_percentage_error
from sklearn.model_selection import GroupShuffleSplit
from sklearn.multioutput import MultiOutputRegressor
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from .config import (
    CLASSIFIER_PATH,
    FOULING_TWIN_PATH,
    INPUT_COLS,
    META_PATH,
    MODELS_DIR,
    OUTPUT_COLS,
    RESIDUAL_COLS,
    SEAL_TWIN_PATH,
    SEVERITY_PATH,
    TWIN_PATH,
)
from .features import (
    REL_RESIDUAL_COLS,
    add_input_features,
    build_residual_features,
    diagnosis_feature_cols,
    severity_feature_cols,
    twin_feature_cols,
)
from .preprocess import (
    default_input_ranges,
    default_output_ranges,
    load_all_data,
    load_fresh_data,
)


def _case_key(df: pd.DataFrame) -> pd.Series:
    """Stable operating-point key so same case doesn't leak across train/test."""
    return (
        df["Compressor Speed"].round(1).astype(str)
        + "|"
        + df["Molar Flow"].round(1).astype(str)
        + "|"
        + df["Gas Actual Flow"].round(2).astype(str)
        + "|"
        + df["Inlet Pressure"].round(2).astype(str)
    )


def _build_twin() -> Pipeline:
    base = HistGradientBoostingRegressor(
        max_depth=8,
        learning_rate=0.05,
        max_iter=500,
        min_samples_leaf=6,
        l2_regularization=0.08,
        random_state=42,
    )
    return Pipeline(
        steps=[
            ("scaler", StandardScaler()),
            ("model", MultiOutputRegressor(base)),
        ]
    )


def _build_classifier() -> Pipeline:
    return Pipeline(
        steps=[
            ("scaler", StandardScaler()),
            (
                "model",
                HistGradientBoostingClassifier(
                    max_depth=8,
                    learning_rate=0.05,
                    max_iter=450,
                    min_samples_leaf=8,
                    l2_regularization=0.08,
                    random_state=42,
                ),
            ),
        ]
    )


def _build_severity_regressor() -> Pipeline:
    """Continuous deterioration-rate regressor from residual fingerprints."""
    return Pipeline(
        steps=[
            ("scaler", StandardScaler()),
            (
                "model",
                HistGradientBoostingRegressor(
                    max_depth=6,
                    learning_rate=0.05,
                    max_iter=500,
                    min_samples_leaf=10,
                    l2_regularization=0.1,
                    random_state=42,
                ),
            ),
        ]
    )


def _prepare_X(df: pd.DataFrame) -> pd.DataFrame:
    feats = add_input_features(df)
    return feats[twin_feature_cols()]


def train_fresh_twin(fresh_df: pd.DataFrame):
    X_all = _prepare_X(fresh_df)
    y_all = fresh_df[OUTPUT_COLS]
    groups = _case_key(fresh_df)

    splitter = GroupShuffleSplit(n_splits=1, test_size=0.2, random_state=42)
    train_idx, test_idx = next(splitter.split(X_all, y_all, groups))
    X_train, X_test = X_all.iloc[train_idx], X_all.iloc[test_idx]
    y_train, y_test = y_all.iloc[train_idx], y_all.iloc[test_idx]

    twin = _build_twin()
    twin.fit(X_train, y_train)
    pred = twin.predict(X_test)
    mape = {
        col: float(mean_absolute_percentage_error(y_test[col], pred[:, i]) * 100)
        for i, col in enumerate(OUTPUT_COLS)
    }

    prod_twin = _build_twin()
    prod_twin.fit(X_all, y_all)

    metrics = {
        "mape_pct": mape,
        "n_train": int(len(X_train)),
        "n_test": int(len(X_test)),
        "split": "GroupShuffleSplit_by_operating_case",
    }
    return prod_twin, metrics


def build_diagnosis_frame(all_df: pd.DataFrame, twin) -> pd.DataFrame:
    X_in = _prepare_X(all_df)
    y_pred = twin.predict(X_in)
    residual_feats = build_residual_features(y_pred, all_df[OUTPUT_COLS].to_numpy())
    frame = pd.concat(
        [
            X_in.reset_index(drop=True),
            residual_feats.reset_index(drop=True),
            all_df[["fault_type", "severity"]].reset_index(drop=True),
            _case_key(all_df).rename("case_key").reset_index(drop=True),
        ],
        axis=1,
    )
    return frame


def compute_rel_prototypes(diag_df: pd.DataFrame) -> dict:
    """Mean relative residual fingerprint per fault / severity band."""
    prototypes: dict = {"Healthy": {0.0: [0.0, 0.0, 0.0, 0.0]}}
    for (fault, sev), g in diag_df.groupby(["fault_type", "severity"]):
        vec = g[REL_RESIDUAL_COLS].mean().tolist()
        prototypes.setdefault(str(fault), {})[float(sev)] = vec
    return prototypes


def _refresh_severity_derived(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    rel = out[REL_RESIDUAL_COLS].to_numpy(dtype=float)
    out["rel_l2"] = np.linalg.norm(rel, axis=1)
    out["rel_signed_power"] = rel[:, 0]
    out["rel_signed_pout"] = rel[:, 2]
    return out


def _augment_severity_rows(
    diag_df: pd.DataFrame, n_copies: int = 3, noise: float = 0.008
) -> pd.DataFrame:
    """Augment relative residuals so deterioration-rate model is noise-robust."""
    rng = np.random.default_rng(42)
    frames = [diag_df]
    sev_cols = severity_feature_cols()
    for _ in range(n_copies):
        copy = diag_df.copy()
        for col in REL_RESIDUAL_COLS:
            copy[col] = copy[col] + rng.normal(0.0, noise, size=len(copy))
        frames.append(_refresh_severity_derived(copy))
    out = pd.concat(frames, ignore_index=True)
    missing = [c for c in sev_cols if c not in out.columns]
    if missing:
        raise ValueError(f"Missing severity features after augment: {missing}")
    return out


def _anchor_outputs_by_case(all_df: pd.DataFrame) -> dict[str, dict[float, pd.DataFrame]]:
    """Map fault family → severity → case-keyed output table."""
    keyed = all_df.copy()
    keyed["case_key"] = _case_key(keyed)
    families: dict[str, dict[float, pd.DataFrame]] = {
        "Fouling": {},
        "Seal_Leakage": {},
    }
    # Healthy is shared 0% anchor for both families
    healthy = keyed[keyed["fault_type"] == "Healthy"][
        ["case_key", *INPUT_COLS, *OUTPUT_COLS]
    ].drop_duplicates("case_key")
    families["Fouling"][0.0] = healthy
    families["Seal_Leakage"][0.0] = healthy

    for fault in ("Fouling", "Seal_Leakage"):
        part = keyed[keyed["fault_type"] == fault]
        for sev, g in part.groupby("severity"):
            families[fault][float(sev)] = g[
                ["case_key", *INPUT_COLS, *OUTPUT_COLS]
            ].drop_duplicates("case_key")
    return families


def build_severity_continuum(all_df: pd.DataFrame, twin) -> pd.DataFrame:
    """
    Build continuous deterioration labels by interpolating matched operating cases.

    Fouling continuum: 0→50→100 (%). Seal continuum: 0→5→10 (%).
    Residuals are always vs the healthy digital twin.
    """
    families = _anchor_outputs_by_case(all_df)
    grids = {
        "Fouling": [10.0, 20.0, 30.0, 40.0, 50.0, 60.0, 70.0, 80.0, 90.0, 100.0],
        "Seal_Leakage": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0],
    }

    rows = []
    for fault, targets in grids.items():
        anchors = families[fault]
        sorted_sevs = sorted(anchors.keys())
        base = anchors[0.0].set_index("case_key")
        for target in targets:
            # Find surrounding labeled anchors
            lo = max(s for s in sorted_sevs if s <= target)
            hi = min(s for s in sorted_sevs if s >= target)
            low_df = anchors[lo].set_index("case_key")
            high_df = anchors[hi].set_index("case_key")
            common = base.index.intersection(low_df.index).intersection(high_df.index)
            if len(common) == 0:
                continue
            if hi == lo:
                blend = high_df.loc[common, OUTPUT_COLS].to_numpy(dtype=float)
            else:
                t = (target - lo) / (hi - lo)
                blend = (1.0 - t) * low_df.loc[common, OUTPUT_COLS].to_numpy(
                    dtype=float
                ) + t * high_df.loc[common, OUTPUT_COLS].to_numpy(dtype=float)

            inputs = base.loc[common, INPUT_COLS]
            X = _prepare_X(inputs.reset_index(drop=True))
            expected = twin.predict(X)
            residual_feats = build_residual_features(expected, blend)
            frame = pd.concat(
                [
                    X.reset_index(drop=True),
                    residual_feats.reset_index(drop=True),
                ],
                axis=1,
            )
            frame["fault_type"] = fault
            frame["severity"] = float(target)
            frame["case_key"] = common.to_numpy()
            frame["source"] = "continuum"
            rows.append(frame)

    if not rows:
        raise RuntimeError("Failed to build severity continuum — no matched cases.")
    return pd.concat(rows, ignore_index=True)


def train_fault_models(diag_df: pd.DataFrame, continuum_df: pd.DataFrame):
    feature_cols = diagnosis_feature_cols()
    sev_cols = severity_feature_cols()
    X = diag_df[feature_cols]
    y_cls = diag_df["fault_type"]
    groups = diag_df["case_key"]

    splitter = GroupShuffleSplit(n_splits=1, test_size=0.2, random_state=42)
    train_idx, test_idx = next(splitter.split(X, y_cls, groups))
    X_train, X_test = X.iloc[train_idx], X.iloc[test_idx]
    y_cls_train, y_cls_test = y_cls.iloc[train_idx], y_cls.iloc[test_idx]

    clf = _build_classifier()
    clf.fit(X_train, y_cls_train)
    cls_pred = clf.predict(X_test)
    cls_acc = float(accuracy_score(y_cls_test, cls_pred))
    cls_report = classification_report(y_cls_test, cls_pred, output_dict=True)

    train_keys = set(diag_df.iloc[train_idx]["case_key"])
    test_keys = set(diag_df.iloc[test_idx]["case_key"])

    # Continuous severity train/test from synthetic continuum (no case leakage)
    cont_train = continuum_df[continuum_df["case_key"].isin(train_keys)].copy()
    cont_test = continuum_df[continuum_df["case_key"].isin(test_keys)].copy()
    # Also keep real labeled deteriorated rows in train/test
    real_train = diag_df.iloc[train_idx]
    real_train = real_train[real_train["fault_type"] != "Healthy"].copy()
    real_test = diag_df.iloc[test_idx]
    real_test = real_test[real_test["fault_type"] != "Healthy"].copy()
    real_train["source"] = "labeled"
    real_test["source"] = "labeled"

    sev_train = pd.concat([cont_train, real_train], ignore_index=True)
    sev_test = pd.concat([cont_test, real_test], ignore_index=True)
    aug_train = _augment_severity_rows(sev_train, n_copies=2, noise=0.008)

    models: dict[str, Pipeline] = {}
    family_mae: dict[str, float] = {}
    for fault in ("Fouling", "Seal_Leakage"):
        tr = aug_train[aug_train["fault_type"] == fault]
        te = sev_test[sev_test["fault_type"] == fault]
        model = _build_severity_regressor()
        model.fit(tr[sev_cols], tr["severity"].astype(float))
        models[fault] = model
        if len(te):
            pred = np.asarray(model.predict(te[sev_cols]), dtype=float)
            family_mae[fault] = float(np.mean(np.abs(te["severity"].to_numpy() - pred)))
        else:
            family_mae[fault] = float("nan")

    # Holdout MAE across continuum + labeled
    hold_pred = []
    hold_true = []
    for fault, model in models.items():
        te = sev_test[sev_test["fault_type"] == fault]
        if te.empty:
            continue
        hold_pred.append(np.asarray(model.predict(te[sev_cols]), dtype=float))
        hold_true.append(te["severity"].to_numpy(dtype=float))
    if hold_pred:
        hold_pred_arr = np.concatenate(hold_pred)
        hold_true_arr = np.concatenate(hold_true)
        sev_mae = float(np.mean(np.abs(hold_true_arr - hold_pred_arr)))
        tols = []
        for fault in models:
            te = sev_test[sev_test["fault_type"] == fault]
            tols.extend([5.0 if fault == "Fouling" else 0.5] * len(te))
        tols_arr = np.asarray(tols, dtype=float)
        sev_acc = float(np.mean(np.abs(hold_true_arr - hold_pred_arr) <= tols_arr))
    else:
        sev_mae = float("nan")
        sev_acc = float("nan")

    # Noise robustness on continuum holdout
    rng = np.random.default_rng(0)
    noisy = sev_test.copy()
    for col in REL_RESIDUAL_COLS:
        noisy[col] = noisy[col] + rng.normal(0.0, 0.01, size=len(noisy))
    noisy = _refresh_severity_derived(noisy)
    noisy_err = []
    for fault, model in models.items():
        te = noisy[noisy["fault_type"] == fault]
        if te.empty:
            continue
        pred = np.asarray(model.predict(te[sev_cols]), dtype=float)
        true = te["severity"].to_numpy(dtype=float)
        tol = 5.0 if fault == "Fouling" else 0.5
        noisy_err.append(np.abs(pred - true) <= tol)
    noisy_acc = float(np.mean(np.concatenate(noisy_err))) if noisy_err else float("nan")

    # Production models on full data
    prod_clf = _build_classifier()
    prod_clf.fit(X, y_cls)
    prod_models: dict[str, Pipeline] = {}
    sev_all = pd.concat(
        [
            continuum_df,
            diag_df[diag_df["fault_type"] != "Healthy"].assign(source="labeled"),
        ],
        ignore_index=True,
    )
    aug_all = _augment_severity_rows(sev_all, n_copies=2, noise=0.008)
    for fault in ("Fouling", "Seal_Leakage"):
        tr = aug_all[aug_all["fault_type"] == fault]
        model = _build_severity_regressor()
        model.fit(tr[sev_cols], tr["severity"].astype(float))
        prod_models[fault] = model

    prod_sev = {
        "mode": "continuous_per_fault",
        "models": prod_models,
        "ranges": {"Fouling": [0.0, 100.0], "Seal_Leakage": [0.0, 10.0]},
    }
    rel_prototypes = compute_rel_prototypes(diag_df)

    metrics = {
        "accuracy": cls_acc,
        "classification_report": cls_report,
        "severity_mae": sev_mae,
        "severity_accuracy": sev_acc,
        "severity_noisy_accuracy": noisy_acc,
        "severity_mae_by_fault": family_mae,
        "severity_mode": "continuous_per_fault",
        "n_train": int(len(X_train)),
        "n_test": int(len(X_test)),
        "n_severity_continuum": int(len(continuum_df)),
        "feature_cols": feature_cols,
        "severity_feature_cols": sev_cols,
        "rel_prototypes": rel_prototypes,
        "split": "GroupShuffleSplit_by_operating_case",
    }
    return prod_clf, prod_sev, metrics


def _train_condition_twin(df: pd.DataFrame):
    """Train a performance twin on one condition family (fouling / seal)."""
    X = _prepare_X(df)
    y = df[OUTPUT_COLS]
    model = _build_twin()
    model.fit(X, y)
    return model


def train_and_save(data_path=None) -> dict:
    MODELS_DIR.mkdir(parents=True, exist_ok=True)

    from .config import DATA_PATH as _DEFAULT_DATA

    data_path = data_path or _DEFAULT_DATA
    data_path = Path(data_path)
    if data_path.name != "Compressor data_Organized.xlsx":
        raise ValueError(
            f"Training is locked to Compressor data_Organized.xlsx only. Got: {data_path.name}"
        )
    if not data_path.exists():
        raise FileNotFoundError(f"Training data not found: {data_path}")

    fresh_df = load_fresh_data(data_path)
    all_df = load_all_data(data_path)

    twin, twin_metrics = train_fresh_twin(fresh_df)
    fouling_twin = _train_condition_twin(all_df[all_df["fault_type"] == "Fouling"].copy())
    seal_twin = _train_condition_twin(all_df[all_df["fault_type"] == "Seal_Leakage"].copy())

    diag_df = build_diagnosis_frame(all_df, twin)
    continuum_df = build_severity_continuum(all_df, twin)
    clf, sev, fault_metrics = train_fault_models(diag_df, continuum_df)

    examples = {}
    for sheet, g in all_df.groupby("source_sheet"):
        row = g.iloc[0]
        examples[sheet] = {
            "inputs": {c: float(row[c]) for c in INPUT_COLS},
            "outputs": {c: float(row[c]) for c in OUTPUT_COLS},
            "fault_type": str(row["fault_type"]),
            "severity": float(row["severity"]),
        }

    ranges = default_input_ranges(all_df)
    output_ranges = default_output_ranges(all_df)
    feature_cols = diagnosis_feature_cols()
    meta = {
        "input_cols": INPUT_COLS,
        "output_cols": OUTPUT_COLS,
        "residual_cols": RESIDUAL_COLS,
        "feature_cols": feature_cols,
        "severity_feature_cols": fault_metrics["severity_feature_cols"],
        "twin_feature_cols": twin_feature_cols(),
        "input_ranges": ranges,
        "output_ranges": output_ranges,
        "twin_metrics": twin_metrics,
        "fault_metrics": fault_metrics,
        "fault_classes": list(clf.named_steps["model"].classes_),
        "rel_prototypes": fault_metrics["rel_prototypes"],
        "examples": examples,
        "model_version": "v6_continuous_deterioration_rate",
        "severity_mode": fault_metrics.get("severity_mode"),
        "severity_ranges": {"Fouling": [0.0, 100.0], "Seal_Leakage": [0.0, 10.0]},
    }

    joblib.dump(twin, TWIN_PATH)
    joblib.dump(fouling_twin, FOULING_TWIN_PATH)
    joblib.dump(seal_twin, SEAL_TWIN_PATH)
    joblib.dump(clf, CLASSIFIER_PATH)
    joblib.dump(sev, SEVERITY_PATH)
    joblib.dump(meta, META_PATH)

    return {
        "twin_metrics": twin_metrics,
        "fault_metrics": {
            "accuracy": fault_metrics["accuracy"],
            "severity_mae": fault_metrics["severity_mae"],
            "severity_accuracy": fault_metrics.get("severity_accuracy"),
            "severity_noisy_accuracy": fault_metrics.get("severity_noisy_accuracy"),
            "severity_mae_by_fault": fault_metrics.get("severity_mae_by_fault"),
            "n_severity_continuum": fault_metrics.get("n_severity_continuum"),
            "n_train": fault_metrics["n_train"],
            "n_test": fault_metrics["n_test"],
        },
        "paths": {
            "twin": str(TWIN_PATH),
            "fouling_twin": str(FOULING_TWIN_PATH),
            "seal_twin": str(SEAL_TWIN_PATH),
            "classifier": str(CLASSIFIER_PATH),
            "severity": str(SEVERITY_PATH),
            "meta": str(META_PATH),
        },
    }


if __name__ == "__main__":
    result = train_and_save()
    print("Training complete")
    print(result)

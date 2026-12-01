"""Load and prepare compressor sheets from Compressor data_Organized.xlsx."""

from __future__ import annotations

import pandas as pd

from .config import COLUMN_MAP, DATA_PATH, INPUT_COLS, OUTPUT_COLS, SHEET_META


def _read_sheet(path, sheet_name: str) -> pd.DataFrame:
    """Read a data sheet, skip unit rows, rename columns."""
    df = pd.read_excel(path, sheet_name=sheet_name, header=0)
    # Row 0 = headers, row 1 often blank, row 2 = units → drop non-numeric case rows
    df = df.rename(columns=COLUMN_MAP)
    needed = INPUT_COLS + OUTPUT_COLS
    missing = [c for c in needed if c not in df.columns]
    if missing:
        raise ValueError(f"{sheet_name}: missing columns {missing}")

    out = df[needed].copy()
    out = out.apply(pd.to_numeric, errors="coerce")
    out = out.dropna(subset=needed).reset_index(drop=True)
    return out


def load_all_data(path=None) -> pd.DataFrame:
    """Combine all labeled operating sheets into one dataframe."""
    path = path or DATA_PATH
    frames = []
    for sheet, meta in SHEET_META.items():
        part = _read_sheet(path, sheet)
        part["fault_type"] = meta["fault_type"]
        part["severity"] = meta["severity"]
        part["source_sheet"] = sheet
        frames.append(part)

    data = pd.concat(frames, ignore_index=True)
    return data


def load_fresh_data(path=None) -> pd.DataFrame:
    """Healthy / fresh compressor rows only."""
    path = path or DATA_PATH
    df = _read_sheet(path, "Data-Fresh")
    df["fault_type"] = "Healthy"
    df["severity"] = 0.0
    return df


def _col_ranges(df: pd.DataFrame, cols: list[str]) -> dict:
    ranges = {}
    for col in cols:
        series = df[col]
        ranges[col] = {
            "min": float(series.min()),
            "max": float(series.max()),
            "median": float(series.median()),
        }
    return ranges


def default_input_ranges(df: pd.DataFrame) -> dict:
    """Min / max / median for Streamlit input widgets."""
    return _col_ranges(df, INPUT_COLS)


def default_output_ranges(df: pd.DataFrame) -> dict:
    """Min / max / median for Streamlit measured-output widgets."""
    return _col_ranges(df, OUTPUT_COLS)

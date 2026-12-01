from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
# ONLY training workbook — do not point elsewhere
DATA_PATH = ROOT / "Compressor data_Organized.xlsx"
MODELS_DIR = BACKEND / "models"

INPUT_COLS = [
    "Compressor Speed",
    "Molar Flow",
    "Gas MW",
    "Inlet Gas Mass Density",
    "Inlet Temp",
    "Inlet Pressure",
    "Gas STD Flow",
    "Gas Actual Flow",
]

OUTPUT_COLS = [
    "Power",
    "Outlet Temp",
    "Outlet Press",
    "Polytropic Efficiency",
]

# Raw Excel header → clean name
COLUMN_MAP = {
    "K-100 - Compressor Speed": "Compressor Speed",
    "Molar Flow": "Molar Flow",
    "Gas MW": "Gas MW",
    "Inlet Gas Mass Density": "Inlet Gas Mass Density",
    "Inlet Temp": "Inlet Temp",
    "Inlet Pressure": "Inlet Pressure",
    "Gas STD Flow": "Gas STD Flow",
    "Gas Actual Flow": "Gas Actual Flow",
    "Power": "Power",
    "Outlet Temp": "Outlet Temp",
    "Outlet Press": "Outlet Press",
    "Polytropic Efficiency": "Polytropic Efficiency",
}

# Sheets used from Compressor data_Organized.xlsx only
SHEET_META = {
    "Data-Fresh": {"fault_type": "Healthy", "severity": 0.0},
    "Data-DTR-50%": {"fault_type": "Fouling", "severity": 50.0},
    "Data-DTR1-100%": {"fault_type": "Fouling", "severity": 100.0},
    "Data-Fresh_5%SL": {"fault_type": "Seal_Leakage", "severity": 5.0},
    "Data-Fresh_10%SL": {"fault_type": "Seal_Leakage", "severity": 10.0},
}

# Continuous deterioration ranges reported by the twin
SEVERITY_RANGES = {
    "Healthy": (0.0, 0.0),
    "Fouling": (0.0, 100.0),
    "Seal_Leakage": (0.0, 10.0),
}

RESIDUAL_COLS = [f"delta_{c}" for c in OUTPUT_COLS]

TWIN_PATH = MODELS_DIR / "fresh_twin.joblib"
FOULING_TWIN_PATH = MODELS_DIR / "fouling_twin.joblib"
SEAL_TWIN_PATH = MODELS_DIR / "seal_twin.joblib"
CLASSIFIER_PATH = MODELS_DIR / "fault_classifier.joblib"
SEVERITY_PATH = MODELS_DIR / "severity_model.joblib"
META_PATH = MODELS_DIR / "meta.joblib"

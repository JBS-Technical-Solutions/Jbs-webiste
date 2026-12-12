"""Repair OCR digit confusions in HMB numbers (esp. 3 ↔ 5 ↔ 8).

Windows OCR often swaps look-alike digits on dense HMB tables. This module:
1. Generates limited 3/5/8 (and common OCR letter→digit) variants of a raw value
2. Scores each candidate with physical / row-context constraints
3. Keeps the original when it already scores best

Used after OCR parse and when snapping std vapor L/min.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, Optional

# Digits that OCR most often confuses on these sheets
_CONFUSED = {
    "3": "58",
    "5": "38",
    "8": "35",
}

# Letter / symbol misreads that should be digits
_LETTER_DIGIT = str.maketrans(
    {
        "O": "0",
        "o": "0",
        "Q": "0",
        "D": "0",
        "I": "1",
        "l": "1",
        "L": "1",
        "|": "1",
        "S": "5",
        "s": "5",
        "B": "8",
        "Z": "2",
        "z": "2",
        "G": "6",
        "g": "9",
    }
)

_NUM_TOKEN = re.compile(r"[-+]?\d+(?:\.\d+)?")


def normalize_ocr_number_token(token: str) -> str:
    """Map common OCR letter→digit mistakes, keep sign/decimal."""
    t = (token or "").strip().replace(",", ".")
    t = t.translate(_LETTER_DIGIT)
    # Drop leftover non-numeric except leading sign / one dot
    t = re.sub(r"[^0-9.+-]", "", t)
    if t.count(".") > 1:
        # Keep first decimal only
        i = t.find(".")
        t = t[: i + 1] + t[i + 1 :].replace(".", "")
    return t


def _swap_confused_digits(s: str, max_swaps: int = 3) -> list[str]:
    """Generate strings after swapping confused digits (bounded)."""
    digits = list(s)
    conf_idx = [i for i, ch in enumerate(digits) if ch in _CONFUSED]
    if not conf_idx:
        return [s]

    out = {s}
    # Single swaps
    for i in conf_idx:
        for alt in _CONFUSED[digits[i]]:
            d = digits[:]
            d[i] = alt
            out.add("".join(d))
    # Pairwise swaps (limited)
    if max_swaps >= 2 and len(conf_idx) >= 2:
        for a in range(len(conf_idx)):
            for b in range(a + 1, len(conf_idx)):
                i, j = conf_idx[a], conf_idx[b]
                for alt_i in _CONFUSED[digits[i]]:
                    for alt_j in _CONFUSED[digits[j]]:
                        d = digits[:]
                        d[i] = alt_i
                        d[j] = alt_j
                        out.add("".join(d))
                        if len(out) > 64:
                            return sorted(out)
    return sorted(out)


def digit_confusion_candidates(raw: float | str, *, max_swaps: int = 3) -> list[float]:
    """Float candidates from 3/5/8 digit swaps + decade shifts."""
    if isinstance(raw, float):
        # Prefer original decimal formatting when possible
        token = format(raw, ".12g")
    else:
        token = normalize_ocr_number_token(str(raw))
    if not token or token in {"+", "-", ".", "+.", "-."}:
        return []

    variants = _swap_confused_digits(token, max_swaps=max_swaps)
    vals: set[float] = set()
    for v in variants:
        try:
            f = float(v)
        except ValueError:
            continue
        vals.add(f)
        # Missing / extra decimal decade (89573 ↔ 8957.3)
        for scale in (10.0, 100.0, 0.1, 0.01):
            vals.add(f * scale)
            vals.add(f / scale)
    return sorted(vals)


@dataclass(frozen=True)
class FieldBounds:
    lo: float
    hi: float
    name: str


BOUNDS_T_C = FieldBounds(-120.0, 1200.0, "temperature_C")
BOUNDS_P_BARG = FieldBounds(-2.0, 250.0, "pressure_barg")
BOUNDS_L_MIN = FieldBounds(1.0, 500_000.0, "std_vapor_volume_l_min")
BOUNDS_MASS_KG_HR = FieldBounds(0.01, 1_000_000.0, "mass_flow_kg_hr")
BOUNDS_H_KW = FieldBounds(-1_000_000.0, 1_000_000.0, "enthalpy_kW")
BOUNDS_RHO = FieldBounds(0.01, 5000.0, "mass_density_kg_m3")


def expected_l_min(mass_kg_hr: Optional[float], mw: Optional[float]) -> Optional[float]:
    if mass_kg_hr is None or mw is None or mw <= 0 or mass_kg_hr <= 0:
        return None
    return (mass_kg_hr / mw) * 22.414 * (1000.0 / 60.0)


# Back-compat alias
_expected_l_min = expected_l_min


def _in_bounds(v: float, bounds: FieldBounds) -> bool:
    return bounds.lo <= v <= bounds.hi


def pick_best_candidate(
    raw: float | str,
    *,
    bounds: FieldBounds,
    expected: Optional[float] = None,
    expected_tol: float = 0.35,
    prefer_closer_to: Optional[float] = None,
) -> tuple[float, str]:
    """Choose best digit-confusion / decade candidate.

    Returns (value, reason).
    """
    try:
        raw_f = float(normalize_ocr_number_token(str(raw))) if not isinstance(raw, float) else float(raw)
    except ValueError:
        raw_f = float("nan")

    cands = digit_confusion_candidates(raw)
    if raw_f == raw_f:  # not NaN
        cands = sorted(set(cands) | {raw_f})

    in_range = [c for c in cands if _in_bounds(c, bounds)]
    if not in_range:
        # Fall back to raw if finite
        if raw_f == raw_f:
            return raw_f, "raw_out_of_range_kept"
        return 0.0, "unparseable"

    # 1) Match expected (mass/MW etc.) within tolerance
    if expected is not None and expected > 0:
        near = [c for c in in_range if abs(c - expected) / expected <= expected_tol]
        if near:
            best = min(near, key=lambda c: abs(c - expected))
            if abs(best - raw_f) < 1e-9 if raw_f == raw_f else False:
                return best, "raw_matches_expected"
            return best, f"digit_repair_vs_expected({bounds.name})"

    # 2) Prefer candidate closest to a trusted reference (bundled / prior)
    if prefer_closer_to is not None:
        best = min(in_range, key=lambda c: abs(c - prefer_closer_to))
        return best, "digit_repair_vs_reference"

    # 3) Prefer original if already in range
    if raw_f == raw_f and _in_bounds(raw_f, bounds):
        return raw_f, "raw_in_range"

    return in_range[0], "first_in_range"


def repair_l_min(
    raw: float,
    *,
    mass_kg_hr: Optional[float] = None,
    mw: Optional[float] = None,
    reference: Optional[float] = None,
) -> tuple[float, str]:
    expected = expected_l_min(mass_kg_hr, mw)
    # Printed reference (bundled HMB) wins over ideal-gas expected when provided.
    # Never use ideal-gas as prefer_closer_to — that pulls good printed values away
    # (e.g. 8957.3 → ~899) when outside the 35% band.
    if reference is not None:
        fixed, reason = pick_best_candidate(
            raw,
            bounds=BOUNDS_L_MIN,
            prefer_closer_to=reference,
        )
    else:
        fixed, reason = pick_best_candidate(
            raw,
            bounds=BOUNDS_L_MIN,
            expected=expected,
            expected_tol=0.35,
        )
    # OCR dropped a decimal (89573 → 8957.3): decade-normalize when raw is huge
    if raw >= 20_000:
        cands = [c for c in digit_confusion_candidates(raw) if 100.0 <= c <= 50_000.0]
        if cands:
            if reference is not None:
                return min(cands, key=lambda c: abs(c - reference)), "decade_vs_reference"
            if expected is not None and expected > 0:
                near = [c for c in cands if abs(c - expected) / expected <= 0.35]
                if near:
                    return min(near, key=lambda c: abs(c - expected)), "decade_vs_expected"
            # Printed HMB can disagree with ideal-gas — keep decade near raw/10
            return min(cands, key=lambda c: abs(c - raw / 10.0)), "decade_normalize"
    return fixed, reason


def repair_temperature_C(raw: float, *, reference: Optional[float] = None) -> tuple[float, str]:
    return pick_best_candidate(raw, bounds=BOUNDS_T_C, prefer_closer_to=reference)


def repair_pressure_barg(raw: float, *, reference: Optional[float] = None) -> tuple[float, str]:
    return pick_best_candidate(raw, bounds=BOUNDS_P_BARG, prefer_closer_to=reference)


def repair_mass_kg_hr(raw: float, *, reference: Optional[float] = None) -> tuple[float, str]:
    return pick_best_candidate(raw, bounds=BOUNDS_MASS_KG_HR, prefer_closer_to=reference)


def repair_enthalpy_kW(raw: float, *, reference: Optional[float] = None) -> tuple[float, str]:
    return pick_best_candidate(raw, bounds=BOUNDS_H_KW, prefer_closer_to=reference)


def parse_number_token_safe(token: str, *, bounds: FieldBounds) -> Optional[float]:
    """Parse one OCR token with letter→digit normalize + digit repair."""
    norm = normalize_ocr_number_token(token)
    if not norm:
        return None
    try:
        raw = float(norm)
    except ValueError:
        return None
    val, _ = pick_best_candidate(raw, bounds=bounds)
    return val if _in_bounds(val, bounds) else None


def consensus_number(readings: list[float], *, bounds: FieldBounds, tol: float = 0.02) -> Optional[float]:
    """Majority / median consensus across multi-pass OCR readings."""
    vals = [v for v in readings if _in_bounds(v, bounds)]
    if not vals:
        return None
    vals = sorted(vals)
    # Cluster near-equal values
    clusters: list[list[float]] = []
    for v in vals:
        placed = False
        for cluster in clusters:
            ref = cluster[0]
            if abs(v - ref) <= max(tol, abs(ref) * tol):
                cluster.append(v)
                placed = True
                break
        if not placed:
            clusters.append([v])
    clusters.sort(key=lambda c: (-len(c), abs(sum(c) / len(c))))
    best = clusters[0]
    best.sort()
    return best[len(best) // 2]


def ocr_value_is_plausible(
    ocr_val: float,
    *,
    current: Optional[float] = None,
    expected: Optional[float] = None,
    bounds: FieldBounds = BOUNDS_L_MIN,
    tol: float = 0.35,
) -> bool:
    """True if OCR reading should replace / fill a cell (rejects 3/5/8 garbage)."""
    fixed, _ = pick_best_candidate(ocr_val, bounds=bounds, expected=expected)
    if not _in_bounds(fixed, bounds):
        return False
    if expected is not None and expected > 0:
        if abs(fixed - expected) / expected <= tol:
            return True
        # Reject OCR that is far from physics even after digit repair
        if abs(ocr_val - expected) / expected > tol and abs(fixed - expected) / expected > tol:
            return False
    if current is not None:
        # Keep current if OCR is only a confused-digit twin and current already
        # matches expected better — caller decides overwrite policy.
        cur_cands = set(digit_confusion_candidates(current))
        if fixed in cur_cands or any(abs(fixed - c) <= max(1e-6, abs(c) * 1e-6) for c in cur_cands):
            return True
    return _in_bounds(fixed, bounds)


def accept_ocr_numeric(
    ocr_val: Optional[float],
    current: Optional[float],
    *,
    bounds: FieldBounds,
    expected: Optional[float] = None,
) -> Optional[float]:
    """Merge policy: fill blanks; replace current only when OCR repairs cleaner."""
    if ocr_val is None:
        return current
    fixed, _ = pick_best_candidate(ocr_val, bounds=bounds, expected=expected, prefer_closer_to=current)
    if not _in_bounds(fixed, bounds):
        return current
    if current is None:
        return fixed
    if expected is not None and expected > 0:
        err_cur = abs(current - expected) / expected
        err_new = abs(fixed - expected) / expected
        if err_new + 1e-9 < err_cur:
            return fixed
        return current
    # No expected: keep current unless OCR+repair clearly in-range and current looks confused
    cur_fixed, _ = pick_best_candidate(current, bounds=bounds)
    if abs(cur_fixed - current) > 1e-9 and abs(fixed - ocr_val) <= 1e-9:
        # current needed repair, OCR already clean
        return fixed
    return current


def repair_stream_numeric_fields(
    data: dict,
    *,
    reference: Optional[dict] = None,
) -> tuple[dict, list[str]]:
    """Repair T/P/mass/H/L-min fields on one stream dict. Returns (data, notes)."""
    ref = reference or {}
    notes: list[str] = []
    mw = None
    extras = data.get("extras") or {}
    if isinstance(extras, dict) and extras.get("average_MW") is not None:
        try:
            mw = float(extras["average_MW"])
        except (TypeError, ValueError):
            mw = None

    repairs: list[tuple[str, Callable[..., tuple[float, str]], Optional[float]]] = [
        (
            "std_vapor_volume_l_min",
            lambda raw, reference=None: repair_l_min(
                raw,
                mass_kg_hr=data.get("mass_flow_kg_hr"),
                mw=mw,
                reference=reference,
            ),
            ref.get("std_vapor_volume_l_min"),
        ),
        ("temperature_C", repair_temperature_C, ref.get("temperature_C")),
        ("pressure_barg", repair_pressure_barg, ref.get("pressure_barg")),
        ("mass_flow_kg_hr", repair_mass_kg_hr, ref.get("mass_flow_kg_hr")),
        ("enthalpy_kW", repair_enthalpy_kW, ref.get("enthalpy_kW")),
    ]

    out = dict(data)
    for key, fn, prefer in repairs:
        raw = out.get(key)
        if raw is None:
            continue
        try:
            raw_f = float(raw)
        except (TypeError, ValueError):
            continue
        fixed, reason = fn(raw_f, reference=prefer)
        if abs(fixed - raw_f) > 1e-9:
            out[key] = fixed
            notes.append(f"{out.get('stream_id', '?')}.{key}: {raw_f} → {fixed} ({reason})")
        else:
            out[key] = fixed
    return out, notes

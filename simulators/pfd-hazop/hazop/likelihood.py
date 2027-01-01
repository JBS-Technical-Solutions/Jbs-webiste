"""Likelihood of a cause, from the initiating-event reference.

Only two sheets are read: "Likelihood Definitions" and "Initiating Events (IEF)".
The cause is matched to a row in the Specific Initiating Event column. The
Rule-of-Thumb value of that row is found in the If equal or greater than column,
and the Likelihood Value of that row is written in the L column.
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from openpyxl import load_workbook

BOOK = Path(__file__).resolve().parents[1] / "reference" / "LOPA_Initiating_Events_IPL_Reference.xlsx"
LIKELIHOOD_SHEET = "Likelihood Definitions"
IEF_SHEET = "Initiating Events (IEF)"

# Each check is tried in order. The needle must appear in the Specific Initiating Event column.
# The Rule-of-Thumb value is read from that same sheet row.
_CHECKS: tuple[tuple[str, str], ...] = (
    (r"instrument air", "loss of instrument air"),
    (r"cooling water", "loss of cooling water"),
    (r"electric power|power failure|power is lost|loss of power", "loss of electric power"),
    (r"\bsteam\b|heating medium|heat supply", "loss of steam"),
    (r"hose rupture|loading|unloading", "hose rupture"),
    (r"wrong manual entry|console operator|manual entry", "human error during routine operation"),
    (r"opened for|changeout|maintenance|non-routine", "human error during non-routine operation"),
    (r"inadvertent|by mistake|opened by", "inadvertent valve closure"),
    (r"psv|relief valve|spurious opening", "relief valve"),
    (r"regulator|pressure reducing|\bpcv-", "regulator failure"),
    (r"seal leak|mechanical seal", "seal leak"),
    (r"tube rupture|tube leak", "tube rupture"),
    (r"gasket|small pipe leak|pinhole", "gasket blowout"),
    (r"full-bore|pipe rupture", "full-bore rupture"),
    (r"vessel rupture|catastrophic rupture", "pressure vessel catastrophic rupture"),
    (r"storage tank.*rupture", "storage tank catastrophic rupture"),
    (r"storage tank|tank leak", "storage tank leak"),
    (r"vehicle|third-party|impact", "third-party impact"),
    (r"lightning", "lightning strike"),
    (r"pump|compressor|\bfan\b", "pump, compressor, or fan"),
    (r"fails closed|fails open|opens fully|control[- ]system|control valve|controller|transmitter|temperature control|\b[plt]v-|\bfv-", "control valve fails"),
    (r"spurious|on-off valve|solenoid|\bxv-|\bsdv-|closes on the outlet|close[s]? at the same time|\bcloses\b", "on-off valve"),
)


def _number(value: object) -> float | None:
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return None


@lru_cache(maxsize=1)
def reference() -> dict[str, Any]:
    """Specific initiating events, their rule-of-thumb values, and the likelihood tables."""
    wb = load_workbook(BOOK, data_only=True, read_only=True)
    try:
        events: list[dict[str, Any]] = []
        rows = wb[IEF_SHEET].iter_rows(values_only=True)
        header = None
        for row in rows:
            cells = [str(c).strip() if c is not None else "" for c in row]
            if "Specific Initiating Event" in cells and "Rule-of-Thumb (/yr)" in cells:
                header = {name: i for i, name in enumerate(cells)}
                continue
            if not header:
                continue
            specific = cells[header["Specific Initiating Event"]] if header["Specific Initiating Event"] < len(cells) else ""
            freq = _number(row[header["Rule-of-Thumb (/yr)"]] if header["Rule-of-Thumb (/yr)"] < len(row) else None)
            ref = cells[header["Ref ID"]] if "Ref ID" in header and header["Ref ID"] < len(cells) else ""
            if specific and freq is not None:
                events.append({"ref": ref, "specific": specific, "frequency": freq})
        tables: dict[int, list[tuple[float, int]]] = {}
        size = 0
        threshold_col = None
        value_col = None
        for row in wb[LIKELIHOOD_SHEET].iter_rows(values_only=True):
            cells = list(row)
            labels = [str(c).strip() if c is not None else "" for c in cells]
            joined = " ".join(labels)
            if "6X6" in joined.upper():
                size = 6
                tables[size] = []
                threshold_col = None
                continue
            if "5X5" in joined.upper():
                size = 5
                tables[size] = []
                threshold_col = None
                continue
            if "If equal or greater than" in labels and "Likelihood Value" in labels:
                threshold_col = labels.index("If equal or greater than")
                value_col = labels.index("Likelihood Value")
                continue
            if size and threshold_col is not None and value_col is not None:
                threshold = _number(cells[threshold_col] if threshold_col < len(cells) else None)
                value = _number(cells[value_col] if value_col < len(cells) else None)
                if threshold is not None and value is not None:
                    tables[size].append((threshold, int(value)))
        return {"events": events, "tables": tables}
    finally:
        wb.close()


def matrix_size(matrix: dict[str, Any]) -> int:
    """5 or 6, from the likelihood levels of the study matrix."""
    levels = matrix.get("likelihood") or {}
    return 5 if len(levels) == 5 else 6


def _event_row(needle: str) -> dict[str, Any] | None:
    needle = needle.lower()
    for event in reference()["events"]:
        if needle in str(event["specific"]).lower():
            return event
    return None


def event_of(cause: str) -> str:
    """Specific Initiating Event text that matches the cause, or empty when none matches."""
    row = matched_event(cause)
    return str(row["specific"]) if row else ""


def matched_event(cause: str) -> dict[str, Any] | None:
    """Find the cause in the Specific Initiating Event column."""
    text = " ".join(str(cause or "").split()).lower()
    if not text:
        return None
    for pattern, needle in _CHECKS:
        if re.search(pattern, text):
            row = _event_row(needle)
            if row:
                return row
    return None


def likelihood_value(frequency: float, size: int) -> int | None:
    """Likelihood Value for a rule-of-thumb frequency.

    The frequency is looked up in the If equal or greater than column. An exact
    threshold is used when the sheet has one. Otherwise the first row whose
    threshold the frequency meets or exceeds is used.
    """
    table = reference()["tables"].get(size) or reference()["tables"].get(6) or []
    for threshold, value in table:
        if frequency == threshold:
            return value
    for threshold, value in table:
        if frequency >= threshold:
            return value
    return table[-1][1] if table else None


def likelihood(cause: str, matrix: dict[str, Any]) -> int | None:
    """L for one cause, or None when the Specific Initiating Event column has no match."""
    row = matched_event(cause)
    if not row:
        return None
    return likelihood_value(float(row["frequency"]), matrix_size(matrix))

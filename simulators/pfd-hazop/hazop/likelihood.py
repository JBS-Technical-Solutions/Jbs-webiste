"""Likelihood of a cause, from the initiating-event reference.

Only two sheets are read: "Likelihood Definitions" and "Initiating Events (IEF)".
The Rule-of-Thumb frequency of the matching initiating event is looked up on the
6x6 or 5x5 table, and the Likelihood Value of that row is written in the L column.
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

# Cause wording -> Ref ID on the Initiating Events sheet. The first match wins.
_EVENTS: tuple[tuple[str, str], ...] = (
    (r"instrument air", "IEF-13"),
    (r"cooling water", "IEF-12"),
    (r"electric power|power failure|power is lost|loss of power", "IEF-14"),
    (r"steam|heating medium|heat supply", "IEF-15"),
    (r"hose rupture|loading|unloading", "IEF-08"),
    (r"wrong manual entry|console operator|manual entry", "IEF-06"),
    (r"opened for|changeout|maintenance|non-routine", "IEF-07"),
    (r"inadvertent|by mistake|opened by", "IEF-05"),
    (r"psv|relief valve|spurious opening", "IEF-04"),
    (r"regulator|pressure reducing|pcv-", "IEF-03"),
    (r"spurious|on-off valve|solenoid", "IEF-02"),
    (r"fails closed|fails open|opens fully|control system|control valve|controller|transmitter|temperature control", "IEF-01"),
    (r"seal leak|mechanical seal", "IEF-11"),
    (r"pump|compressor|\bfan\b", "IEF-09"),
    (r"tube rupture|tube leak", "IEF-21"),
    (r"gasket|plate or gasket|small pipe leak|pinhole", "IEF-16"),
    (r"full-bore|pipe rupture", "IEF-17"),
    (r"vessel rupture|catastrophic rupture", "IEF-18"),
    (r"storage tank.*rupture", "IEF-20"),
    (r"storage tank|tank leak", "IEF-19"),
    (r"vehicle|third-party|impact", "IEF-22"),
    (r"lightning", "IEF-23"),
    (r"\bxv-|\bsdv-|closes on the outlet|closes at the same time", "IEF-02"),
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
    """Frequencies and the two likelihood tables. Other sheets of the workbook are not read."""
    wb = load_workbook(BOOK, data_only=True, read_only=True)
    try:
        events: dict[str, float] = {}
        rows = wb[IEF_SHEET].iter_rows(values_only=True)
        header = None
        for row in rows:
            cells = [str(c).strip() if c is not None else "" for c in row]
            if "Ref ID" in cells and "Rule-of-Thumb (/yr)" in cells:
                header = {name: i for i, name in enumerate(cells)}
                continue
            if not header:
                continue
            ref = cells[header["Ref ID"]] if header["Ref ID"] < len(cells) else ""
            freq = _number(row[header["Rule-of-Thumb (/yr)"]] if header["Rule-of-Thumb (/yr)"] < len(row) else None)
            if ref.startswith("IEF-") and freq is not None:
                events[ref] = freq
        tables: dict[int, list[tuple[float, int]]] = {}
        size = 0
        for row in wb[LIKELIHOOD_SHEET].iter_rows(values_only=True):
            cells = list(row)
            label = " ".join(str(c) for c in cells if c is not None)
            if "6X6" in label.upper():
                size = 6
                tables[size] = []
            elif "5X5" in label.upper():
                size = 5
                tables[size] = []
            elif size and len(cells) >= 4:
                threshold, value = _number(cells[1]), _number(cells[3])
                if threshold is not None and value is not None:
                    tables[size].append((threshold, int(value)))
        return {"events": events, "tables": tables}
    finally:
        wb.close()


def matrix_size(matrix: dict[str, Any]) -> int:
    """5 or 6, from the likelihood levels of the study matrix."""
    levels = matrix.get("likelihood") or {}
    return 5 if len(levels) == 5 else 6


def likelihood_value(frequency: float, size: int) -> int:
    """Likelihood Value for a frequency: the first row whose threshold it meets or exceeds."""
    table = reference()["tables"].get(size) or reference()["tables"][6]
    for threshold, value in table:
        if frequency >= threshold:
            return value
    return table[-1][1]


def event_of(cause: str) -> str:
    text = " ".join(str(cause or "").split()).lower()
    for pattern, ref in _EVENTS:
        if re.search(pattern, text):
            return ref
    return ""


def likelihood(cause: str, matrix: dict[str, Any]) -> int | None:
    """L for one cause, or None when the reference has no initiating event for it."""
    ref = event_of(cause)
    freq = reference()["events"].get(ref) if ref else None
    if freq is None:
        return None
    return likelihood_value(freq, matrix_size(matrix))

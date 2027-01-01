"""Likelihood of a cause, from the initiating-event reference.

Only two sheets are read: "Likelihood Definitions" and "Initiating Events (IEF)".
The cause is matched by its meaning to a row in the Specific Initiating Event
column. The Rule-of-Thumb value of that row is found in the If equal or greater
than column, and the Likelihood Value of that row is written in the L column.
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


def _equipment_text(cause: str, node: dict[str, Any] | None) -> str:
    """Purpose and name of equipment named in the cause, when the node is known."""
    if not node:
        return ""
    text = cause.lower()
    parts: list[str] = []
    for item in node.get("equipment_items") or []:
        tag = str(item.get("tag") or "")
        base = str(item.get("base") or tag.split("/")[0])
        names = [part for part in (tag, base) if part]
        if not any(name.lower() in text for name in names):
            continue
        parts.extend(str(item.get(key) or "") for key in ("purpose", "name", "service", "kind"))
    return " ".join(parts).lower()


def _needle_for(cause: str, node: dict[str, Any] | None = None) -> str:
    """Specific Initiating Event wording that has the same meaning as the cause."""
    text = " ".join(str(cause or "").split()).lower()
    if not text:
        return ""
    equipment = _equipment_text(cause, node)

    if re.search(r"cooling water pump|utility pump", text):
        return "utility pump"
    if re.search(r"instrument air", text):
        return "loss of instrument air"
    if re.search(r"cooling water|loss of cooling|cooling(?:-side)? flow|cooling(?: side)? (?:is )?lost|overhead cooling|cooling of \w+ is lost", text):
        return "loss of cooling water"
    if re.search(r"cold-side flow .{0,40} is lost", text) and "cooling water" in equipment:
        return "loss of cooling water"
    if re.search(r"electric power|power failure|power is lost|loss of power", text):
        return "loss of electric power"
    if re.search(r"\bsteam\b|heating medium|heat supply|heat tracing|heat input|reboiler heat|feed preheat|loss of heat", text):
        return "loss of steam"
    if re.search(r"hose rupture|loading|unloading", text):
        return "hose rupture"
    if re.search(r"wrong manual entry|console operator|manual entry|wrong valve lineup|wrong material|wrong feed|wrong or a dirty|feed ratio", text):
        return "human error during routine operation"
    if re.search(r"opened for|changeout|maintenance|non-routine|opened with pressure trapped", text):
        return "human error during non-routine operation"
    if re.search(r"inadvertent|by mistake|opened by|left open|left fully open|blocked in|blocked-in", text):
        return "inadvertent valve closure"
    if re.search(r"psv|relief valve|spurious opening|depressured quickly|blown down quickly", text):
        return "relief valve"
    if re.search(r"regulator|pressure reducing|\bpcv-", text):
        return "regulator failure"
    if re.search(r"seal leak|seal damage|mechanical seal|seal failure", text):
        return "seal leak"
    if re.search(r"tube rupture|tube leak|tube bursts", text):
        return "tube rupture"
    if re.search(r"gasket|small pipe leak|pinhole|corrosion or gasket", text):
        return "gasket blowout"
    if re.search(r"full-bore|pipe rupture", text):
        return "full-bore rupture"
    if re.search(r"vessel rupture|catastrophic rupture", text):
        return "pressure vessel catastrophic rupture"
    if re.search(r"storage tank.*rupture", text):
        return "storage tank catastrophic rupture"
    if re.search(r"storage tank|tank leak", text):
        return "storage tank leak"
    if re.search(r"vehicle|third-party|impact", text):
        return "third-party impact"
    if re.search(r"lightning", text):
        return "lightning strike"
    if re.search(r"too high|excess cooling|excess heat", text):
        return "control valve fails"
    if re.search(
        r"pump|compressor|\bfan\b|agitator stops|\btrips\b|combustion air|"
        r"loss of .{0,40}supply|supply .{0,40}(?:is lost|falls)|supply from the header|"
        r"loss of feed|upstream feed|suction supply|pressure ahead of|trip or depressuring|"
        r"cold-side flow .{0,40} is lost|hot-side flow .{0,40} is lost|hot-side flow to",
        text,
    ):
        return "pump, compressor, or fan"
    if re.search(
        r"fails closed|fails open|opens fully|control[- ]system|control valve|controller|transmitter|"
        r"temperature control|power controller|too high|over-fired|excess heat|excess cooling|"
        r"above its normal temperature|is upset|\b[plt]v-|\bfv-",
        text,
    ):
        return "control valve fails"
    if re.search(r"spurious|on-off valve|solenoid|\bxv-|\bsdv-|closes on the outlet|close[s]? at the same time|\bcloses\b|closed or restricted", text):
        return "on-off valve"
    return ""


def event_of(cause: str, node: dict[str, Any] | None = None) -> str:
    """Specific Initiating Event text that matches the cause, or empty when none matches."""
    row = matched_event(cause, node)
    return str(row["specific"]) if row else ""


def matched_event(cause: str, node: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """Find the Specific Initiating Event whose meaning matches the cause."""
    needle = _needle_for(cause, node)
    if not needle:
        return None
    return _event_row(needle)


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


def likelihood(cause: str, matrix: dict[str, Any], node: dict[str, Any] | None = None) -> int | None:
    """L for one cause, or None when no Specific Initiating Event has the same meaning."""
    row = matched_event(cause, node)
    if not row:
        return None
    return likelihood_value(float(row["frequency"]), matrix_size(matrix))

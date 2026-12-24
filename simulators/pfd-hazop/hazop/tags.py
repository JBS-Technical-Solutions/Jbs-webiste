"""Tag helpers shared by extractors and the HAZOP engine."""

from __future__ import annotations

import re
from typing import Optional

EQUIP_PREFIXES = {"E", "F", "R", "C", "H", "T", "D", "V", "K", "MBF", "HBG", "HAP"}
INSTRUMENT_PREFIXES = {
    "PI", "PIC", "PIT", "PT", "PAH", "PAL", "PAHH", "PALL", "PSHH", "PSLL", "PSH", "PSL",
    "PDI", "DPI", "PDIT", "PY",
    "TI", "TIC", "TT", "TIT", "TAH", "TAL", "TAHH", "TALL", "TE", "TW", "TY",
    "FI", "FIC", "FT", "FIT", "FALL", "FAL", "FAHH", "FSLL",
    "LI", "LIC", "LT", "LG", "LIT", "LAH", "LAL",
    "AI", "AIC", "AT", "AY", "BI",
    "HS", "XS", "IT", "ZI", "ZT",
}
VALVE_PREFIXES = {
    "PSV",
    "PRV",
    "AV",
    "XV",
    "HV",
    "CK",
    "NRV",
    "SDV",
    "BDV",
    "MOV",
    "GV",
    "VB",
    "FV",
    "PV",
    "LV",
    "TV",
    "PCV",
    "FCV",
    "TCV",
    "LCV",
    "RO",
    "CV",
}
EQUIP_RE = re.compile(
    r"\b((?:E|F|R|C|P|H|T|D|V|K|MBF|HBG|HAP)-\d{3,5}(?:[A-Z](?:/[A-Z])*)?(?:/[A-Z](?:/[A-Z])*)*)\b"
)
INSTR_RE = re.compile(
    r"\b((?:PSV|PSHH|PSLL|PAHH|PALL|PAH|PAL|LSHH|LSLL|LAHH|LALL|TAHH|TALL|TAH|TAL|"
    r"FSHH|FSLL|FAHH|FALL|FAL|PIC|LIC|TIC|FIC|AIC|PIT|LIT|TIT|FIT|"
    r"PI|TI|LI|FI|AI|AT|AY|BI|LG|LT|PT|TT|FT|TE|TW|HS|HV|XV|PV|LV|TV|FV|AV|CK|"
    r"PSV|PCV|TCV|LCV|FCV|SDV|BDV|MOV|RO|PDI|DPI)[- ]?\d{2,5}[A-Z0-9/-]*)\b",
    re.IGNORECASE,
)
ANY_TAG_RE = re.compile(r"\b([A-Z]{1,6})-(\d{2,5}[A-Z0-9/]*)\b")
LINE_RE = re.compile(
    r"""\b(\d+(?:\.\d+)?(?:/\d+)?\s*(?:"|″|”|\*|′|')?\s*-?\s*[A-Z]{1,4}-\d{3,5}-[A-Z0-9]{1,6}(?:-\d+\s*(?:"|″|”|\*|′|')?\s*[A-Z]{0,3})?)\b"""
)
OCR_LETTER_FIX = {
    "FICH": "FIC",
    "TICH": "TIC",
    "PICH": "PIC",
    "AICH": "AIC",
    "LICH": "LIC",
}
LOOP_RE = re.compile(r"(\d{3,5})")
ISA_LETTERS_RE = re.compile(r"^[A-Z]{1,6}$")
ISA_NUMBER_RE = re.compile(r"^\d{2,5}[A-Z]{0,2}(?:/[A-Z]{1,2})*$")
GROUPED_TAG_RE = re.compile(
    r"^([A-Z]{1,4}-\d{3,5})([A-Z])(?:/([A-Z]))+$"
)


def norm_tag(tag: str | None) -> str:
    return re.sub(r"\s+", "", str(tag or "")).upper()


def loop_numbers(tag: str | None) -> set[str]:
    return set(LOOP_RE.findall(str(tag or "")))


def area_codes(tag: str | None) -> set[str]:
    codes = set()
    for num in loop_numbers(tag):
        if len(num) >= 3:
            codes.add(num[:3])
    return codes


def expand_equipment_tag(tag: str | None) -> list[str]:
    """E-20101A/B/C → [E-20101A, E-20101B, E-20101C, E-20101A/B/C]."""
    raw = norm_tag(tag)
    if not raw:
        return []
    out = [raw]
    m = re.match(r"^([A-Z]{1,4}-\d{3,5})([A-Z](?:/[A-Z])+)$", raw)
    if m:
        base = m.group(1)
        for suffix in m.group(2).split("/"):
            item = f"{base}{suffix}"
            if item not in out:
                out.append(item)
    return out


def stitch_ocr_tags(text: str) -> str:
    """Join ISA letters and loop numbers that OCR placed on neighbouring lines."""
    lines = [ln.strip() for ln in str(text or "").splitlines()]
    out: list[str] = []
    i = 0
    while i < len(lines):
        cur = lines[i]
        nxt = lines[i + 1] if i + 1 < len(lines) else ""
        letters = OCR_LETTER_FIX.get(re.sub(r"[^A-Z]", "", cur.upper()), re.sub(r"[^A-Z]", "", cur.upper()))
        number = re.sub(r"\s+", "", nxt.upper()).replace("O", "0")
        if ISA_LETTERS_RE.match(letters) and ISA_NUMBER_RE.match(number) and len(letters) <= 6:
            out.append(f"{letters}-{number}")
            i += 2
            continue
        compact = re.sub(r"\s+", "", cur.upper())
        m = re.match(r"^([A-Z]{1,6})(\d{2,5}[A-Z0-9/]*)$", compact)
        if m and m.group(1) not in {"NOTE", "SHEET", "PAGE"}:
            prefix = OCR_LETTER_FIX.get(m.group(1), m.group(1))
            out.append(f"{prefix}-{m.group(2)}")
            i += 1
            continue
        out.append(cur)
        i += 1
    return "\n".join(out)


def parse_line_number(raw: str) -> dict[str, Optional[str]]:
    text = str(raw or "").strip()
    empty = {"raw": text, "size": None, "service": None, "spec": None, "number": None}
    quote_at = -1
    for mark in ('"', "″", "”", "*", "′", "'"):
        quote_at = text.find(mark)
        if quote_at >= 0:
            break
    if quote_at >= 0:
        size = text[: quote_at + 1]
        rest = text[quote_at + 1 :].lstrip("-")
    else:
        parts0 = [p for p in re.split(r"[-\s]+", text) if p]
        size = parts0[0] if parts0 else None
        rest = text[len(size or "") :].lstrip("- ")
    parts = [p for p in rest.split("-") if p]
    if len(parts) < 3:
        return {**empty, "size": size}
    return {
        "raw": text,
        "size": size,
        "service": parts[0],
        "spec": parts[1],
        "number": parts[2],
    }


def tag_prefix(tag: str | None) -> str:
    t = norm_tag(tag)
    m = re.match(r"^([A-Z]{1,6})", t)
    return m.group(1) if m else ""


def is_equipment_tag(tag: str | None) -> bool:
    prefix = tag_prefix(tag)
    if prefix not in EQUIP_PREFIXES:
        return False
    return True


def is_psv(tag: str | None, kind: str | None = None) -> bool:
    t = norm_tag(tag)
    k = (kind or "").lower()
    return t.startswith(("PSV", "PRV")) or "relief" in k


def is_control_valve(tag: str | None, kind: str | None = None) -> bool:
    t = norm_tag(tag)
    k = (kind or "").lower()
    if "control" in k:
        return True
    return bool(re.match(r"^(PV|LV|TV|FV|PCV|LCV|TCV|FCV|XV|SDV|AV)-", t))


def is_valve(tag: str | None, kind: str | None = None) -> bool:
    k = (kind or "").lower()
    if "valve" in k:
        return True
    prefix = tag_prefix(tag)
    return prefix in VALVE_PREFIXES or is_psv(tag, kind)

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


TAG_PREFIXES = VALVE_PREFIXES | INSTRUMENT_PREFIXES | EQUIP_PREFIXES
COMPLETE_TAG_RE = re.compile(
    r"(?<![A-Z0-9])("
    + "|".join(sorted(TAG_PREFIXES, key=len, reverse=True))
    + r")-?(\d{4,5})([A-Z](?:/[A-Z])*)?(?![0-9A-Z])",
    re.IGNORECASE,
)
LOOP_NUMBER_RE = re.compile(r"^(\d{4,5})([A-Z](?:/[A-Z])*)?$")
OCR_LOOP_VARIANT_RE = re.compile(r"^(\d{5})9$")


def clean_ocr_token(text: str) -> str:
    raw = str(text or "").strip()
    raw = raw.replace("（", "(").replace("）", ")").replace("–", "-").replace("—", "-")
    raw = re.sub(r"^[(\[]+|[)\]]+$", "", raw).strip()
    return raw


def loop_digits(tag: str | None) -> str:
    m = re.search(r"-(\d{2,5})", norm_tag(tag))
    return m.group(1) if m else ""


def tag_area(tag: str | None) -> str:
    digits = loop_digits(tag)
    return digits[:3] if len(digits) >= 4 else ""


def dominant_loop_length(tags: list[str]) -> int:
    lengths = [len(loop_digits(tag)) for tag in tags if len(loop_digits(tag)) >= 4]
    if not lengths:
        return 4
    return max(set(lengths), key=lengths.count)


def keep_drawing_tag(tag: str | None, areas: set[str], loop_len: int) -> bool:
    """Keep a tag only when its loop number is complete for this drawing set."""
    if not is_complete_loop_tag(tag):
        return False
    digits = loop_digits(tag)
    if len(digits) < max(4, loop_len):
        return False
    area = tag_area(tag)
    if areas and area not in areas:
        return False
    return True


def is_complete_loop_tag(tag: str | None) -> bool:
    """Accept only tags whose loop number was read in full. HV-20 is rejected."""
    raw = norm_tag(tag)
    m = re.match(r"^([A-Z]{1,6})-(\d{4,5})([A-Z](?:/[A-Z])*)?$", raw)
    if not m:
        return False
    return m.group(1) in TAG_PREFIXES or m.group(1) in {"P"}


def find_complete_tags(text: str) -> list[str]:
    found: list[str] = []
    sources = [str(text or "").upper(), re.sub(r"\s+", "", str(text or "").upper())]
    loose = re.compile(
        r"("
        + "|".join(sorted(VALVE_PREFIXES | INSTRUMENT_PREFIXES, key=len, reverse=True))
        + r")-?(\d{4,5})([A-Z](?:/[A-Z])*)?"
    )
    for source in sources:
        source = source.replace("（", "(").replace("）", ")")
        for pattern in (COMPLETE_TAG_RE, loose):
            for m in pattern.finditer(source):
                suffix = (m.group(3) or "").upper()
                nxt = source[m.end() : m.end() + 1]
                # A longer token such as 20117AB is a range, not a single readable tag.
                if nxt and (nxt.isalnum() or nxt == "/"):
                    continue
                tag = f"{m.group(1).upper()}-{m.group(2)}{suffix}"
                if is_complete_loop_tag(tag) and tag not in found:
                    found.append(tag)
    return found


def _item_center(item: dict) -> tuple[float, float]:
    return ((float(item["x0"]) + float(item["x1"])) / 2, (float(item["y0"]) + float(item["y1"])) / 2)


def _prefix_only(text: str) -> str:
    letters = re.sub(r"[^A-Z]", "", clean_ocr_token(text).upper())
    letters = OCR_LETTER_FIX.get(letters, letters)
    if letters in TAG_PREFIXES and not find_complete_tags(text):
        return letters
    return ""


def _loop_only(text: str) -> str:
    raw = clean_ocr_token(text).upper().replace(" ", "").replace("O", "0").lstrip("-")
    if LOOP_NUMBER_RE.match(raw):
        return raw
    return ""


def _variant_loop(text: str) -> str:
    raw = clean_ocr_token(text).upper().replace(" ", "").replace("O", "0").lstrip("-")
    m = OCR_LOOP_VARIANT_RE.match(raw)
    return m.group(1) if m else ""


def stitch_positional_items(items: list[dict]) -> list[dict]:
    """Join ISA letters sitting above a loop number, and drop truncated leftovers."""
    import math

    cleaned: list[dict] = []
    for item in items or []:
        rec = dict(item)
        rec["t"] = clean_ocr_token(str(item.get("t") or ""))
        cleaned.append(rec)

    prefixes = [i for i, item in enumerate(cleaned) if _prefix_only(item["t"])]
    numbers = [i for i, item in enumerate(cleaned) if _loop_only(item["t"])]
    variants = [i for i, item in enumerate(cleaned) if _variant_loop(item["t"])]
    pairs: list[tuple[float, int, int, str]] = []
    for pi in prefixes:
        pcx, pcy = _item_center(cleaned[pi])
        for ni in numbers:
            number = _loop_only(cleaned[ni]["t"])
            ncx, ncy = _item_center(cleaned[ni])
            dx = abs(ncx - pcx)
            dy = ncy - pcy
            below = 1.2 <= dy <= 16 and dx <= 11
            beside = 1.5 <= (ncx - pcx) <= 24 and abs(ncy - pcy) <= 7
            if below or beside:
                pairs.append((math.hypot(ncx - pcx, ncy - pcy), pi, ni, number))
        # A six-digit OCR read such as 201179 is not used as a tag.
        # If the same bubble also has a five-digit train number, use that.
        if any(p[1] == pi for p in pairs):
            continue
        nearby_lettered = []
        for ni in numbers:
            number = _loop_only(cleaned[ni]["t"])
            if not re.search(r"[A-Z]", number):
                continue
            ncx, ncy = _item_center(cleaned[ni])
            if math.hypot(ncx - pcx, ncy - pcy) <= 22:
                nearby_lettered.append((math.hypot(ncx - pcx, ncy - pcy), ni, number))
        variant_near = False
        for vi in variants:
            vcx, vcy = _item_center(cleaned[vi])
            if math.hypot(vcx - pcx, vcy - pcy) <= 16:
                variant_near = True
                break
        if variant_near and len(nearby_lettered) == 1:
            dist, ni, number = nearby_lettered[0]
            pairs.append((dist, pi, ni, number))

    pairs.sort()
    used_p: set[int] = set()
    used_n: set[int] = set()
    joined: list[dict] = []
    for _dist, pi, ni, number in pairs:
        if pi in used_p or ni in used_n:
            continue
        used_p.add(pi)
        used_n.add(ni)
        prefix = _prefix_only(cleaned[pi]["t"])
        left, right = cleaned[pi], cleaned[ni]
        joined.append(
            {
                "t": f"{prefix}-{number}",
                "x0": min(float(left["x0"]), float(right["x0"])),
                "y0": min(float(left["y0"]), float(right["y0"])),
                "x1": max(float(left["x1"]), float(right["x1"])),
                "y1": max(float(left["y1"]), float(right["y1"])),
            }
        )

    # A number that lost its prefix, such as -20108, can join a nearby prefix.
    for ni, item in enumerate(cleaned):
        if ni in used_n:
            continue
        number = _loop_only(item["t"])
        if not number or not str(item["t"]).strip().startswith("-"):
            continue
        ncx, ncy = _item_center(item)
        best = None
        for pi in prefixes:
            if pi in used_p:
                continue
            pcx, pcy = _item_center(cleaned[pi])
            dist = math.hypot(ncx - pcx, ncy - pcy)
            if dist <= 28 and (best is None or dist < best[0]):
                best = (dist, pi)
        if best is None:
            continue
        used_p.add(best[1])
        used_n.add(ni)
        prefix = _prefix_only(cleaned[best[1]]["t"])
        left = cleaned[best[1]]
        joined.append(
            {
                "t": f"{prefix}-{number}",
                "x0": min(float(left["x0"]), float(item["x0"])),
                "y0": min(float(left["y0"]), float(item["y0"])),
                "x1": max(float(left["x1"]), float(item["x1"])),
                "y1": max(float(left["y1"]), float(item["y1"])),
            }
        )
    return cleaned + joined

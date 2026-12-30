"""Protection drawn on the P&ID: alarm marks beside instrument bubbles, interlock symbols and notes about them.

The sheet-wide OCR drops most single letters, so an H or L beside a bubble is lost. Here each bubble is looked at
again on its own, and the letters H and L are recognised by their shape. The result is one record per instrument
loop on the sheet, whether or not a coloured node covers it.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from pathlib import Path
from typing import Any

from .tags import EQUIP_PREFIXES, INSTRUMENT_PREFIXES, VALVE_PREFIXES, find_complete_tags, loop_digits, tag_prefix

EXTRA_PREFIXES = {
    "PDT", "DPT", "DPIT", "PDAH", "PDAHH", "PDSH", "PDSHH", "PDSL", "PDSLL", "DPAH", "DPSH", "PDAL",
    "TSH", "TSL", "TSHH", "TSLL", "FSH", "FSL", "FSHH", "FAH", "LSH", "LSL", "LSHH", "LSLL", "LAHH", "LALL",
    "AIT", "AE", "AAH", "AAHH", "ASH", "ASHH", "AAL", "BE", "BSL", "BSLL", "BAL", "BT",
    "VI", "VT", "VIT", "VAH", "VAHH", "VSH", "VSHH", "SSH", "SSHH", "SSL", "SSLL", "SAHH", "SAL",
    "GD", "GT", "PICA", "TICA", "FICA", "LICA", "FE", "LE", "FY", "LY",
}
RELIEF_PREFIXES = {"PSV", "PRV", "TRV", "TSV", "PSE", "PVRV", "PVSV"}
_KNOWN = INSTRUMENT_PREFIXES | EXTRA_PREFIXES | VALVE_PREFIXES | RELIEF_PREFIXES
_MEASURED = re.compile(r"^(PD|DP|[PTFLABVS])(I|T|IT|IC|ICA|C|E|Y|A|S|SH|SL|AH|AL|SHH|SLL|AHH|ALL)$")
_LOOKALIKE = {"4": "A", "8": "B", "9": "C", "0": "C", "O": "C", "G": "C", "(": "C"}
_EQUIPMENT = re.compile(r"((?:MBF|HBG|HAP|[EFRCDVKPHT])-\d{3,5})([A-Z]?)")
_INTERLOCK = re.compile(r"^I-?\d{1,3}[A-D]?$")
_GAS = {"O2": "O2", "02": "O2", "NOX": "NOx", "NH3": "NH3", "H2S": "H2S", "CO": "CO", "CO2": "CO2", "H2": "H2"}


def measures(prefix: str) -> bool:
    return bool(_MEASURED.match(prefix))


def _center(item: dict[str, Any]) -> tuple[float, float]:
    return (float(item["x0"]) + float(item["x1"])) / 2, (float(item["y0"]) + float(item["y1"])) / 2


def _prefix(text: str) -> str:
    raw = re.sub(r"[^A-Za-z]", "", text.strip())
    if not 2 <= len(raw) <= 6 or re.search(r"\d", text):
        return ""
    word = raw.replace("l", "I").upper()
    for guess in (word, word[:-1] if word.endswith(("H", "L")) else "", word[:-2] if word.endswith(("HH", "LL")) else ""):
        if guess in _KNOWN:
            return guess
        if guess.startswith("OP") and "D" + guess[1:] in _KNOWN:
            return "D" + guess[1:]
    return ""


# --- Bubbles -----------------------------------------------------------------------------------

def _bubbles(items: list[dict[str, Any]], length: int, areas: set[str]) -> list[dict[str, Any]]:
    """Every bubble on a sheet: letters above a loop number. One record per place."""
    spots: list[dict[str, Any]] = []
    numbers = []
    for item in items:
        text = str(item.get("t") or "").upper().replace(" ", "")
        if len(text) > length + 5 or "-" in text[1:]:
            continue
        hits = (re.match(rf"(\d{{{length}}})([A-Z0-9(]?)", text[k:]) for k in range(len(text) - length + 1))
        m = next((h for h in hits if h and h.group(1)[:3] in areas), None)
        if m:
            numbers.append((m.group(1), m.group(2), *_center(item)))
    letters = [(p, *_center(i)) for i in items if (p := _prefix(str(i.get("t") or "")))]
    for digits, tail, x, y in numbers:
        spot = next((s for s in spots if abs(s["x"] - x) < 7 and abs(s["y"] - y) < 6), None)
        if spot is None:
            spot = {"x": x, "y": y, "reads": []}
            spots.append(spot)
        spot["reads"].append((digits, tail, x, y))
    out = []
    for spot in spots:
        x = sum(r[2] for r in spot["reads"]) / len(spot["reads"])
        y = sum(r[3] for r in spot["reads"]) / len(spot["reads"])
        above = [(abs(lx - x) + abs(y - ly - 9), p) for p, lx, ly in letters if abs(lx - x) <= 9 and 3 <= y - ly <= 16]
        if not above:
            continue
        votes = Counter(p for _d, p in above)
        prefix = max(votes, key=lambda p: (votes[p], -min(d for d, q in above if q == p)))
        digits = Counter(r[0] for r in spot["reads"]).most_common(1)[0][0]
        tails = [r[1] for r in spot["reads"] if r[0] == digits]
        # H and L after a loop number are usually the alarm mark read into it.
        good = Counter(t for t in tails if t.isalpha() and t not in "OGIHL")
        odd = Counter(t for t in tails if t in _LOOKALIKE)
        out.append({"prefix": prefix, "digits": digits, "letter": good.most_common(1)[0][0] if good else "",
                    "odd": odd.most_common(1)[0][0] if odd and not good else "", "x": x, "y": y})
    _settle_letters(out)
    return out


def _settle_letters(bubbles: list[dict[str, Any]]) -> None:
    """A train letter that OCR read as a digit, or lost, is taken back when the same loop has letters elsewhere."""
    for b in bubbles:
        if b["letter"]:
            continue
        # Loops numbered per train, such as 20207A, 20217A and 20227, share their letter.
        kin = {o["letter"] for o in bubbles if o["prefix"] == b["prefix"] and o["letter"] and o["digits"] != b["digits"]
               and len(b["digits"]) == 5 and o["digits"][:-2] == b["digits"][:-2] and o["digits"][-1] == b["digits"][-1]}
        stem = [o for o in bubbles if o["digits"] == b["digits"] and o["letter"]]
        same = {o["letter"] for o in stem if o["prefix"] == b["prefix"]}
        if len(kin) == 1 and not same:
            b["letter"] = kin.pop()
            continue
        if b["odd"] and (stem or any(o["digits"][:4] == b["digits"][:4] and o["letter"] for o in bubbles)):
            b["letter"] = _LOOKALIKE[b["odd"]]
            continue
        twin = [o["letter"] for o in stem if o["prefix"][:1] == b["prefix"][:1] and math.dist((o["x"], o["y"]), (b["x"], b["y"])) < 45]
        if twin:
            b["letter"] = twin[0]
        elif same:
            free = sorted({o["letter"] for o in stem} - same)
            b["letter"] = free[0] if len(free) == 1 else ""


# --- Alarm letters -----------------------------------------------------------------------------

def _glyph(mask) -> str:
    """H or L from the shape of one connected stroke, else empty."""
    h, w = mask.shape
    if h < 10 or not 0.35 <= w / h <= 1.15:
        return ""
    col, row = mask.mean(axis=0), mask.mean(axis=1)
    third = max(1, w // 3)
    left, right = col[:third].max(), col[-third:].max()
    band = max(2, h // 4)
    top, bottom, middle = row[:band].max(), row[-band:].max(), row[int(h * 0.35):int(h * 0.65)].max()
    if left < 0.75:
        return ""
    if w / h >= 0.45 and right > 0.75 and middle > 0.75 and top < 0.7 and bottom < 0.7:
        return "H"
    if w / h <= 1.0 and bottom > 0.75 and top < 0.6 and row[int(h * 0.3):int(h * 0.7)].max() < 0.6:
        return "L"
    return ""


def _glyphs(page, x: float, y: float, unit: float, scale: float) -> list[tuple[str, float, float, float]]:
    """Free-standing H and L letters around a bubble: (letter, x, y, height) in sheet points."""
    import cv2
    import numpy as np
    import pymupdf

    clip = pymupdf.Rect(x - 6.5 * unit, y - 5 * unit, x + 6.5 * unit, y + 3 * unit) & page.rect
    if clip.is_empty:
        return []
    win, x0, y0 = _ink(page, scale, clip)
    if win.size == 0:
        return []
    found: list[tuple[str, float, float, float]] = []
    long = max(8, int(2.6 * unit * scale))
    frame = cv2.morphologyEx(win, cv2.MORPH_OPEN, np.ones((long, 1), np.uint8)) | cv2.morphologyEx(win, cv2.MORPH_OPEN, np.ones((1, long), np.uint8))
    # The second pass frees a letter that touches the frame of its bubble.
    for layer in (win, win & (1 - cv2.dilate(frame, np.ones((3, 3), np.uint8)))):
        count, labels, stats, _c = cv2.connectedComponentsWithStats(layer, 8)
        boxes = [stats[k] for k in range(1, count)]
        for k in range(1, count):
            gx, gy, gw, gh, _a = (int(v) for v in stats[k])
            if not 0.6 * unit <= gh / scale <= 1.7 * unit:
                continue
            cx, cy = (x0 + gx + gw / 2) / scale, (y0 + gy + gh / 2) / scale
            if abs(cx - x) < 1.9 * unit or any(abs(cx - f[1]) < 0.4 * unit and abs(cy - f[2]) < 0.4 * unit for f in found):
                continue
            letter = _glyph(labels[gy:gy + gh, gx:gx + gw] == k)
            if not letter:
                continue
            # A letter inside a word, such as the H of HC or the L of LINE, is not a mark.
            crowded = False
            for j, (ox, oy, ow, oh, _oa) in enumerate(boxes, start=1):
                if j == k or not 0.7 * gh <= oh <= 1.3 * gh or abs((oy + oh / 2) - (gy + gh / 2)) > 0.3 * gh or ow > 1.4 * gh:
                    continue
                gap = max(ox - (gx + gw), gx - (ox + ow))
                if -1 <= gap <= 0.45 * gh and ow >= 0.3 * gh and not _glyph(labels[oy:oy + oh, ox:ox + ow] == j):
                    crowded = True
                    break
            if not crowded:
                found.append((letter, cx, cy, gh / scale))
    return found


def _groups(glyphs: list[tuple[str, float, float, float]]) -> list[tuple[str, float, float, float]]:
    """Join two equal letters side by side into HH or LL."""
    rest = sorted(glyphs, key=lambda g: g[1])
    out = []
    while rest:
        letter, x, y, h = rest.pop(0)
        twin = next((g for g in rest if g[0] == letter and 0 < g[1] - x <= 1.3 * h and abs(g[2] - y) < 0.4 * h), None)
        if twin:
            rest.remove(twin)
            out.append((letter * 2, (x + twin[1]) / 2, (y + twin[2]) / 2, h))
        else:
            out.append((letter, x, y, h))
    return out


def _assign(bubbles: list[dict[str, Any]], marks: list[tuple[str, float, float, float]]) -> None:
    """Give each mark to the bubble it sits beside. Marks on the right win over marks on the left."""
    for mark, x, y, h in marks:
        best = None
        for b in bubbles:
            dx, dy = (x - b["x"]) / h, (y - b["y"]) / h
            if not (1.9 <= abs(dx) <= 4.6 and -3.6 <= dy <= 1.8):
                continue
            cost = abs(abs(dx) - 2.8) + 0.5 * abs(dy + 1) + (1.5 if dx < 0 else 0)
            if b["prefix"].endswith(("Y", "E")) or not measures(b["prefix"]):
                cost += 1.5
            if best is None or cost < best[0]:
                best = (cost, b)
        if best:
            best[1].setdefault("marks", set()).add(mark)


def _text_marks(items: list[dict[str, Any]], unit: float) -> list[tuple[str, float, float, float]]:
    out = []
    for item in items:
        text = str(item.get("t") or "").strip()
        if text in {"H", "HH", "L", "LL"}:
            out.append((text, *_center(item), unit))
    return out


def _ink(page, scale: float, clip):
    import numpy as np
    import pymupdf

    pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), clip=clip, alpha=False, colorspace=pymupdf.csGRAY)
    return (np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width) < 170).astype(np.uint8), pix.x, pix.y


def _lines(page) -> list[dict[str, Any]]:
    out = []
    for block in page.get_text("dict").get("blocks", []):
        for line in block.get("lines", []):
            text = "".join(span.get("text", "") for span in line.get("spans", []))
            x0, y0, x1, y1 = line["bbox"]
            if len(text) >= 6:
                out.append({"t": text, "x0": x0, "y0": y0, "x1": x1, "y1": y1})
    return out


def _unit(items: list[dict[str, Any]], bubbles: list[dict[str, Any]]) -> float:
    """Typical height of a mark letter, from the spacing inside the bubbles."""
    letters = [_center(i) for i in items if _prefix(str(i.get("t") or ""))]
    gaps = sorted(b["y"] - ly for b in bubbles for lx, ly in letters if abs(lx - b["x"]) <= 9 and 3 <= b["y"] - ly <= 16)
    return max(2.5, min(8.0, gaps[len(gaps) // 2] * 0.55)) if gaps else 5.0


# --- Notes -------------------------------------------------------------------------------------

def _notes(items: list[dict[str, Any]]) -> list[str]:
    """Numbered notes of a sheet, each as one string without spaces (OCR often drops them)."""
    lines = sorted((i for i in items if len(str(i.get("t") or "")) >= 6), key=lambda i: (float(i["y0"]), float(i["x0"])))
    notes = []
    for i, item in enumerate(lines):
        text = re.sub(r"\s+", "", str(item["t"]).upper())
        if not re.match(r"\d{1,2}[.,][A-Z]", text):
            continue
        left, height, last = float(item["x0"]), max(4.0, float(item["y1"]) - float(item["y0"])), float(item["y0"])
        body = [text]
        for other in lines[i + 1:]:
            top = float(other["y0"])
            if top - last > 2.2 * height:
                break
            if top - last < 0.6 * height or abs(float(other["x0"]) - left) > 2.5 * height:
                continue
            more = re.sub(r"\s+", "", str(other["t"]).upper())
            if re.match(r"\d{1,2}[.,][A-Z]", more):
                break
            body.append(more)
            last = top
        notes.append("".join(body))
    return notes


def _note_tags(note: str) -> list[re.Pattern]:
    """Tags named in a note. TT-202X1A/B/C stands for the indicator of loops 20201, 20211 and so on."""
    out = []
    for m in re.finditer(r"(PD|DP|[PTFAB])(IC|IT|I|T|E|Y)-?(\d{2,4}X?\d{0,2}?)([A-F](?:/[A-F])*)?(?=[^0-9]|$)", note):
        number, letters = m.group(3), (m.group(4) or "").replace("/", "")
        if len(number) >= 4:
            tail = f"[{letters}]?" if letters else ""
            out.append(re.compile(f"{m.group(1)}[A-Z]*-{number.replace('X', '[0-9]')}{tail}"))
    return out


def _read_notes(notes: list[str]) -> dict[str, Any]:
    found: dict[str, Any] = {"shared": False, "interlock": [], "metal": [], "flame": [], "combustion": []}
    for note in notes:
        if re.search(r"SAFETYINSTRUMENT.*(SINGLE|SAME|COMMON)CONTROLLER|SAMECONTROLLER", note):
            found["shared"] = True
        for sentence in re.split(r"(?<=[A-Z0-9])\.(?=[A-Z]{3})", note):
            tags = _note_tags(sentence)
            if not tags:
                continue
            if re.search(r"FLAME(LOSS|FAIL|OUT)", sentence):
                found["flame"] += tags
            elif re.search(r"INTERLOCK|SHUTDOWN|TRIP", sentence):
                found["interlock"] += tags
        if re.search(r"METALTEMP|SKINTEMP|TUBEMETAL|TUBESKIN|HOTTEST", note):
            found["metal"] += _note_tags(note)
        if re.search(r"COMBUSTIONEXHAUST|FLUEGAS|STACKGAS", note):
            # Every analyser of that loop number samples the same gas.
            found["combustion"] += [re.compile(re.sub(r"\[[A-F]+\]\?$", "[A-Z]?", t.pattern)) for t in _note_tags(note) if t.pattern.startswith("A")]
    return found


# --- Sheet -------------------------------------------------------------------------------------

def _equipment_labels(items: list[dict[str, Any]], height: float, known: set[str]) -> list[tuple[str, str, float, float]]:
    out = []
    for item in items:
        text = re.sub(r"\s+", "", str(item.get("t") or "").upper())
        m = _EQUIPMENT.fullmatch(text)
        if not m or (known and m.group(1) not in known) or (not known and m.group(1).startswith("P-")):
            continue
        x, y = _center(item)
        if y > height * 0.15 and not any(o[0] == text for o in out):
            out.append((text, m.group(1), x, y))
    return out


def read_sheet(items: list[dict[str, Any]], page=None, *, number: int = 1, known: set[str] | None = None, length: int = 0, areas: set[str] | None = None) -> dict[str, Any]:
    """Instrument loops of one sheet with their alarm marks."""
    tags = [t for i in items for t in find_complete_tags(str(i.get("t") or "")) if tag_prefix(t) not in EQUIP_PREFIXES]
    numbers = [loop_digits(t) for t in tags]
    if not numbers:
        # Some sheets write every tag inside a bubble, so the bare loop numbers give the numbering.
        numbers = [m.group(1) for i in items if (m := re.fullmatch(r"(\d{4,5})[A-Z]?", str(i.get("t") or "").strip().upper()))]
    if not length:
        sizes = Counter(len(n) for n in numbers)
        length = sizes.most_common(1)[0][0] if sizes else 4
    if areas is None:
        seen = Counter(n[:3] for n in numbers if len(n) == length)
        areas = {a for a, n in seen.items() if n >= max(2, 0.08 * sum(seen.values()))} or set(seen)
    bubbles = _bubbles(items, length, areas)
    unit = _unit(items, bubbles)
    height = float(page.rect.height) if page is not None else max((float(i["y1"]) for i in items), default=800.0)
    marks: list[tuple[str, float, float, float]] = []
    written = page is not None and len(page.get_text("text").strip()) >= 80
    if page is not None and written:
        # A text layer holds every mark as it is, and its notes come word by word.
        items = [*items, *_lines(page)]
    if page is not None and bubbles and not written:
        scale = max(3.0, min(10.0, 36 / unit))
        glyphs: list[tuple[str, float, float, float]] = []
        for b in bubbles[:400]:
            if measures(b["prefix"]):
                for g in _glyphs(page, b["x"], b["y"], unit, scale):
                    if not any(abs(g[1] - o[1]) < 0.4 * unit and abs(g[2] - o[2]) < 0.4 * unit for o in glyphs):
                        glyphs.append(g)
        if glyphs:
            typical = sorted(g[3] for g in glyphs)[len(glyphs) // 2]
            marks = _groups([g for g in glyphs if 0.8 * typical <= g[3] <= 1.25 * typical])
    # Marks the sheet text already holds count where the shape reading found nothing.
    size = sorted(m[3] for m in marks)[len(marks) // 2] if marks else unit
    marks += [m for m in _text_marks(items, size) if not any(math.dist(m[1:3], o[1:3]) < 1.5 * size for o in marks)]
    _assign(bubbles, marks)

    notes = _read_notes(_notes(items))
    labels = _equipment_labels(items, height, known or set())
    symbols = [_center(i) for i in items if _INTERLOCK.match(str(i.get("t") or "").strip().upper())]
    gases = [(_GAS[w], *_center(i)) for i in items if (w := str(i.get("t") or "").strip().upper()) in _GAS]
    loops: dict[str, dict[str, Any]] = {}
    for b in bubbles:
        prefix = b["prefix"]
        if not (measures(prefix) or prefix in RELIEF_PREFIXES):
            continue
        tag = f"{prefix}-{b['digits']}{b['letter']}"
        rec = loops.setdefault(tag, {"tag": tag, "page": number, "x": round(b["x"], 1), "y": round(b["y"], 1), "alarms": set(), "interlock": False})
        rec["alarms"] |= b.get("marks", set())
        if any(math.dist((b["x"], b["y"]), s) <= 7 * unit for s in symbols):
            rec["interlock"] = True
        if prefix.startswith("A"):
            gas = sorted({g for g, gx, gy in gases if math.dist((b["x"], b["y"]), (gx, gy)) <= 7 * unit})
            if gas:
                rec["measures"] = "/".join(gas)
        if labels:
            label = min(labels, key=lambda e: abs(e[2] - b["x"]) + 0.2 * abs(e[3] - b["y"]))
            rec["equipment"], rec["unit"] = label[1], label[0]
            rec["reach"] = round(math.dist((b["x"], b["y"]), label[2:]) * 1224 / max(float(page.rect.width) if page is not None else 1224.0, 1.0))
    for tag in tags:
        if tag_prefix(tag) in RELIEF_PREFIXES and tag not in loops and loop_digits(tag)[:3] in areas:
            item = next(i for i in items if tag in find_complete_tags(str(i.get("t") or "")))
            x, y = _center(item)
            rec = loops[tag] = {"tag": tag, "page": number, "x": round(x, 1), "y": round(y, 1), "alarms": set(), "interlock": False}
            if labels:
                label = min(labels, key=lambda e: math.dist((e[2], e[3]), (x, y)))
                rec["equipment"], rec["unit"], rec["reach"] = label[1], label[0], round(math.dist((x, y), label[2:]))
    for tag, rec in loops.items():
        hit = lambda key: any(p.fullmatch(tag) for p in notes[key])  # noqa: E731
        for duty in ("flame", "metal", "combustion"):
            if hit(duty):
                rec["duty"] = duty
                break
        if hit("interlock") and not tag_prefix(tag).endswith(("C", "Y", "E")):
            rec["interlock"] = True
        rec["alarms"] = sorted(rec["alarms"])
    return {"loops": list(loops.values()), "shared_controller": notes["shared"], "equipment": sorted({e[1] for e in labels})}


def _share_in_banks(loops: list[dict[str, Any]]) -> None:
    """Identical loops of parallel trains carry the same marks. A mark read on most of them holds for the rest."""
    banks: dict[str, list[dict[str, Any]]] = {}
    for rec in loops:
        m = re.fullmatch(r"([A-Z]+-\d+)[A-Z]", rec["tag"])
        if m:
            banks.setdefault(m.group(1), []).append(rec)
        n = re.fullmatch(r"([A-Z]+-\d{3})\d(\d[A-Z]?)", rec["tag"])
        if n and rec.get("unit", "")[-1:].isalpha() and rec.get("unit") != rec.get("equipment"):
            banks.setdefault(f"{n.group(1)}x{n.group(2)}|{rec.get('equipment')}", []).append(rec)
    for key, bank in banks.items():
        # Numbered loops form a bank only when each sits at its own train.
        if len(bank) < 3 or ("|" in key and len({r.get("unit") for r in bank}) < len(bank)):
            continue
        count = Counter(a for r in bank for a in r["alarms"])
        common = {a for a, n in count.items() if n > len(bank) / 2}
        trips = sum(bool(r.get("interlock")) for r in bank) > len(bank) / 2
        duty = next((r["duty"] for r in bank if r.get("duty")), "")
        gas = next((r["measures"] for r in bank if r.get("measures")), "")
        for r in bank:
            r["alarms"] = sorted(set(r["alarms"]) | common)
            r["interlock"] = r.get("interlock") or trips
            if duty:
                r.setdefault("duty", duty)
            if gas:
                r.setdefault("measures", gas)


def read_protection(pdf: Path | None, pages: dict[int, list[dict[str, Any]]], index: dict[int, int] | None = None, known: set[str] | None = None) -> dict[str, Any]:
    """Protection on every sheet read. index maps a page number to its place in the pdf."""
    doc = None
    if pdf is not None:
        import pymupdf

        doc = pymupdf.open(pdf)
    loops: dict[str, dict[str, Any]] = {}
    shared = False
    try:
        for number, items in pages.items():
            if not items:
                continue
            at = (index or {}).get(number, number - 1)
            page = doc[at] if doc is not None and 0 <= at < doc.page_count else None
            sheet = read_sheet(items, page, number=number, known=known)
            shared = shared or sheet["shared_controller"]
            for rec in sheet["loops"]:
                old = loops.get(rec["tag"])
                if old is None or (len(rec["alarms"]), -rec.get("reach", 9999)) > (len(old["alarms"]), -old.get("reach", 9999)):
                    if old:
                        rec["alarms"] = sorted({*rec["alarms"], *old["alarms"]})
                    loops[rec["tag"]] = rec
                else:
                    old["alarms"] = sorted({*rec["alarms"], *old["alarms"]})
    finally:
        if doc is not None:
            doc.close()
    found = list(loops.values())
    _share_in_banks(found)
    return {"loops": found, "shared_controller": shared}

#!/usr/bin/env python3
"""Extract multi-page PDF where each PFD is followed by its HMB page.

Layout assumed (PFD 3 / NREL style):
  page 1 = PFD, page 2 = HMB for that PFD, page 3 = PFD, page 4 = HMB, …

Writes only PFD pages into extract/pages/page_NN/ and pages_index.json.
Does not invent stream diamonds — Cap/Duty stay blank until diamonds are linked.
"""

from __future__ import annotations

import argparse
import asyncio
import re
import sys
from pathlib import Path

from PIL import Image, ImageEnhance
from winocr import recognize_pil

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))

from pfd2el.extract_auto import extract_equipment_from_text  # noqa: E402
from pfd2el.hmb_fill import enrich_hmb, hmb_fill_count  # noqa: E402
from pfd2el.models import (  # noqa: E402
    EquipmentItem,
    HmbTable,
    PfdExtraction,
    SheetConnector,
    StreamData,
)
from pfd2el.multipage import (  # noqa: E402
    PageExtractResult,
    PageRef,
    equip_list_sheet_name,
    ensure_page_dirs,
    page_key,
    write_pages_index,
)
from pfd2el.tags import parse_equipment_tag  # noqa: E402

_TAG_RE = re.compile(
    r"\b([A-Z])[\-\s]?([0-9OIl]{2,6})([A-Z](?:/[A-Z])*)?\b"
)
_DWG_RE = re.compile(r"\b(PFD[-\s]?\d{4,6}[-\s]?[A-Z]?\d{2,4})\b", re.I)
_AREA_RE = re.compile(r"\bAREA\s*[:\-]?\s*(\d{2,4}|[A-Z])\b", re.I)
_STREAM_HDR_RE = re.compile(r"\b([1-9]\d{2,3})\b")


def _fix_digits(s: str) -> str:
    return (
        s.replace("O", "0")
        .replace("o", "0")
        .replace("I", "1")
        .replace("l", "1")
        .replace("|", "1")
    )


def _norm_tag(letter: str, digits: str, suffix: str | None) -> str | None:
    num = _fix_digits(digits)
    if not num.isdigit():
        return None
    tag = f"{letter.upper()}-{num}"
    if suffix:
        tag += suffix.upper()
    if parse_equipment_tag(tag) is None:
        return None
    return tag


async def _ocr(img: Image.Image) -> str:
    if img.mode != "RGB":
        img = img.convert("RGB")
    # upscale thin legend/title crops
    if img.width < 1800:
        img = img.resize((img.width * 2, img.height * 2), Image.Resampling.LANCZOS)
    r = await recognize_pil(img, lang="en")
    return (r.text or "").replace("\n", " ")


async def _ocr_words(img: Image.Image) -> list[tuple[str, int, int, int, int]]:
    """Return (text, x, y, w, h) words from winocr."""
    if img.mode != "RGB":
        img = img.convert("RGB")
    r = await recognize_pil(img, lang="en")
    out: list[tuple[str, int, int, int, int]] = []
    for line in r.lines:
        for word in line.words:
            rect = word.bounding_rect
            out.append(
                (
                    word.text or "",
                    int(rect.x),
                    int(rect.y),
                    int(rect.width),
                    int(rect.height),
                )
            )
    return out


def _crop(path: Path, box: tuple[float, float, float, float]) -> Image.Image:
    img = Image.open(path).convert("RGB")
    w, h = img.size
    x0, y0, x1, y1 = box
    return img.crop((int(x0 * w), int(y0 * h), int(x1 * w), int(y1 * h)))


def _fuller_name(current: str | None, new: str | None) -> str | None:
    """Keep the complete legend name. A longer name that contains the short one wins."""
    cur = (current or "").strip()
    nxt = (new or "").strip()
    if not nxt:
        return cur or None
    if not cur:
        return nxt
    if cur.lower() in nxt.lower() and len(nxt) > len(cur):
        return nxt
    return cur


def _merge_equipment(
    primary: list[EquipmentItem], extra: list[EquipmentItem]
) -> list[EquipmentItem]:
    """Keep ``primary`` order and streams; append new tags and extend short names."""
    by_tag = {item.tag.upper(): item for item in extra}
    merged: list[EquipmentItem] = []
    seen: set[str] = set()
    for item in primary:
        key = item.tag.upper()
        seen.add(key)
        other = by_tag.get(key)
        fuller = _fuller_name(item.name, other.name if other else None)
        if fuller != item.name:
            item.name = fuller
        merged.append(item)
    for item in extra:
        key = item.tag.upper()
        if key in seen:
            continue
        seen.add(key)
        merged.append(item)
    return merged


def _tag_centers(
    words: list[tuple[str, int, int, int, int]], tags: list[str]
) -> list[int]:
    """X-center of each legend tag word, in tag order, when OCR boxed that word."""
    unused = set(range(len(words)))
    centers: list[int] = []
    for tag in tags:
        bare = tag.replace("-", "")
        found = None
        for i in list(unused):
            text, x, _y, w, _h = words[i]
            norm = text.upper().replace(" ", "").replace("-", "")
            if norm == bare or text.upper().replace(" ", "") == tag:
                found = x + w // 2
                unused.remove(i)
                break
        if found is not None:
            centers.append(found)
    return centers


def _legend_gap_spans(centers: list[int], width: int) -> list[tuple[int, int]]:
    """X-ranges between legend tags that are wide enough to hide a missed column.

    A dropped tag roughly doubles the gap to the next tag (K-201 sits between
    K-202 and H-201). Re-OCR only those spans.
    """
    xs = sorted(centers)
    if width <= 0 or len(xs) < 2:
        return []
    gaps = [xs[i + 1] - xs[i] for i in range(len(xs) - 1)]
    median = sorted(gaps)[len(gaps) // 2]
    thresh = max(median * 1.55, median + 80)
    spans: list[tuple[int, int]] = []
    if xs[0] > thresh:
        spans.append((0, max(xs[0] - 8, 0)))
    for i, gap in enumerate(gaps):
        if gap > thresh:
            spans.append((xs[i] + 8, max(xs[i + 1] - 8, xs[i] + 9)))
    if width - xs[-1] > thresh:
        spans.append((min(xs[-1] + 8, width - 1), width))
    return [(a, b) for a, b in spans if b - a >= 40]


async def _ocr_contrast(img: Image.Image) -> str:
    """High-contrast OCR for a single legend cell (underlined tags)."""
    if img.mode != "RGB":
        img = img.convert("RGB")
    img = img.resize((max(img.width * 3, 1), max(img.height * 3, 1)), Image.Resampling.LANCZOS)
    img = ImageEnhance.Contrast(img).enhance(2.0)
    result = await recognize_pil(img, lang="en")
    return (result.text or "").replace("\n", " ")


async def _recover_missed_legend_tags(
    overview: Path, equipment: list[EquipmentItem]
) -> list[EquipmentItem]:
    """Add legend tags the full-width OCR pass skipped.

    The top equipment list is a row of underlined tag + name cells. A single
    OCR line often drops one underlined tag. Any gap much wider than the
    typical column spacing is read again with contrast so that tag is kept.
    """
    legend_img = _crop(overview, (0.0, 0.015, 1.0, 0.11))
    words = await _ocr_words(legend_img)
    centers = _tag_centers(words, [item.tag for item in equipment])
    spans = _legend_gap_spans(centers, legend_img.width)
    if not spans:
        return equipment
    found: list[EquipmentItem] = []
    for x0, x1 in spans:
        cell = legend_img.crop((x0, 0, x1, legend_img.height))
        text = await _ocr_contrast(cell)
        found.extend(_parse_legend_equipment(text))
    return _merge_equipment(equipment, found)


def _word_as_tag(text: str) -> str | None:
    """Read one OCR word as an equipment tag, or None."""
    raw = (text or "").upper().replace(" ", "")
    raw = raw.replace("Æ", "6").replace("Ø", "0")
    raw = raw.replace("—", "-").replace("–", "-").replace("_", "-").replace(".", "")
    # The leading H is often read as 1: 1-1-201, 1-1-210B.
    misread_h = re.match(r"^1-1-(\d{2,4})([A-Z](?:/[A-Z])*)?$", raw)
    if misread_h:
        return _norm_tag("H", misread_h.group(1), misread_h.group(2))
    plus_h = re.match(r"^1\+(\d{2,4})([A-Z](?:/[A-Z])*)?$", raw)
    if plus_h:
        return _norm_tag("H", plus_h.group(1), plus_h.group(2))
    m = re.match(r"^([A-Z])-?([0-9OIL|]{2,6})([A-Z](?:/[A-Z])*)?$", raw)
    if not m:
        return None
    return _norm_tag(m.group(1), m.group(2), m.group(3))


async def _legend_word_boxes(img: Image.Image) -> list[tuple[str, int, int, int, int]]:
    """Word boxes in the image's own pixel coordinates."""
    if img.mode != "RGB":
        img = img.convert("RGB")
    scale = 2
    big = img.resize((img.width * scale, img.height * scale), Image.Resampling.LANCZOS)
    big = ImageEnhance.Contrast(big).enhance(1.8)
    words = await _ocr_words(big)
    out: list[tuple[str, int, int, int, int]] = []
    for text, x, y, w, h in words:
        out.append((text, x // scale, y // scale, max(w // scale, 1), max(h // scale, 1)))
    return out


def _tag_centers_from_words(
    words: list[tuple[str, int, int, int, int]],
) -> list[tuple[str, int]]:
    found: list[tuple[str, int]] = []
    seen: set[str] = set()
    for text, x, _y, w, _h in words:
        tag = _word_as_tag(text)
        if not tag or tag in seen:
            continue
        seen.add(tag)
        found.append((tag, x + w // 2))
    found.sort(key=lambda item: item[1])
    return found


async def _add_gap_tag_centers(
    legend_img: Image.Image, centers: list[tuple[str, int]]
) -> list[tuple[str, int]]:
    """Put a center on a legend tag the full-width pass did not box."""
    known = {tag for tag, _x in centers}
    spans = _legend_gap_spans([x for _t, x in centers], legend_img.width)
    extra: list[tuple[str, int]] = []
    for x0, x1 in spans:
        cell = legend_img.crop((x0, 0, x1, legend_img.height))
        for text, x, _y, w, _h in await _legend_word_boxes(cell):
            tag = _word_as_tag(text)
            if not tag or tag in known:
                continue
            known.add(tag)
            extra.append((tag, x0 + x + w // 2))
    return sorted([*centers, *extra], key=lambda item: item[1])


def _names_beside_tags(
    words: list[tuple[str, int, int, int, int]],
    centers: list[tuple[str, int]],
) -> dict[str, str]:
    """Each legend column's stacked name, using words nearest that tag.

    The old parser read the legend as one line, so a name was cut at the next
    tag or glued to the neighbour. Words stay with the tag in their own column.
    """
    if not centers:
        return {}
    xs = [x for _tag, x in centers]
    buckets: dict[str, list[tuple[int, int, str]]] = {tag: [] for tag, _x in centers}
    for text, x, y, w, _h in words:
        if _word_as_tag(text):
            continue
        token = re.sub(r"[^A-Za-z0-9/&+-]", "", text or "")
        if len(token) < 2:
            continue
        if sum(ch.isdigit() for ch in token) > len(token) / 2:
            continue
        cx = x + w // 2
        best = min(range(len(xs)), key=lambda i: abs(xs[i] - cx))
        reach = 10**6
        if best > 0:
            reach = min(reach, (xs[best] - xs[best - 1]) / 2 + 14)
        if best + 1 < len(xs):
            reach = min(reach, (xs[best + 1] - xs[best]) / 2 + 14)
        if abs(xs[best] - cx) > reach:
            continue
        buckets[centers[best][0]].append((y, x, token))
    names: dict[str, str] = {}
    for tag, parts in buckets.items():
        # Same printed line (y within a few pixels) stays left to right.
        parts.sort(key=lambda p: ((p[0] // 18) * 18, p[1]))
        name = re.sub(r"\s+", " ", " ".join(p[2] for p in parts)).strip(" -")
        if len(name) >= 3:
            names[tag] = name.title()
    return names


# Words that show up in these PFD legends. A one-character OCR miss
# (SECONDARh, COMBUSTOF) is corrected only when it is this close.
_LEGEND_WORDS = (
    "secondary", "primary", "compressor", "combustor", "cyclone", "stripper",
    "heater", "cooler", "reactor", "condenser", "recovery", "storage", "catalyst",
    "fluidizing", "hydrogen", "quench", "furnace", "exchanger", "bottoms",
    "absorber", "fraction", "recycle", "superheater", "preheater", "conveyor",
    "hopper", "feeder", "dryer", "hydrotreater", "condensate", "deaerator",
    "circulation", "collection", "depleted", "fines", "purge", "steam",
    "catalytic", "fluidized", "magnetic", "vibratory", "radial", "stacker",
    "screener", "hydraulic", "biomass", "hammermill", "effluent", "makeup",
    "scrubber", "turbine", "generator", "blowdown", "reformer", "offgas",
    "clarifier", "gasoline", "diesel", "ammonia", "firewater", "polishing",
    "chiller", "boiler", "preheater", "separator", "filter", "column",
    "overhead", "offgas",
)


def _edit_distance(a: str, b: str, limit: int = 2) -> int:
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        best = i
        for j, cb in enumerate(b, 1):
            cur.append(min(cur[-1] + 1, prev[j] + 1, prev[j - 1] + (ca != cb)))
            best = min(best, cur[-1])
        if best > limit:
            return limit + 1
        prev = cur
    return prev[-1]


def _close_legend_word(token: str) -> str:
    """Fix a small OCR miss against a known legend word (SECONDARh, HYDEQGEN)."""
    low = re.sub(r"[^a-z]", "", token.lower())
    if len(low) < 5 or low in _LEGEND_WORDS or low in _KEEP_WORDS:
        return token
    for word in _LEGEND_WORDS:
        if abs(len(word) - len(low)) > 1:
            continue
        if len(word) == len(low) and sum(a != b for a, b in zip(word, low)) == 1:
            return word
        if len(word) == len(low) + 1 and (word.startswith(low) or word.endswith(low)):
            return word
    if len(low) >= 7:
        hits = [word for word in _LEGEND_WORDS if _edit_distance(low, word) <= 2]
        if len(hits) == 1:
            return hits[0]
    return token


async def _fill_names_from_column_ocr(
    legend_img: Image.Image,
    centers: list[tuple[str, int]],
    names: dict[str, str],
) -> dict[str, str]:
    """Read each legend cell again so a word the full-width pass skipped is kept."""
    xs = [x for _tag, x in centers]
    for i, (tag, x) in enumerate(centers):
        left = 0 if i == 0 else int((xs[i - 1] + x) / 2)
        right = legend_img.width - 1 if i + 1 == len(xs) else int((x + xs[i + 1]) / 2)
        if right - left < 24:
            continue
        cell = legend_img.crop((max(left, 0), 0, min(right, legend_img.width), legend_img.height))
        text = await _ocr_contrast(cell)
        # Word boxes already have the right left-to-right order. The cell
        # read is used only to put back a clipped word such as SECONDARh.
        box = [w for w in (names.get(tag) or "").split() if w]
        for raw in re.findall(r"[A-Za-z][A-Za-z0-9/&+-]{2,}", text):
            if _word_as_tag(raw):
                continue
            fixed = _close_legend_word(raw)
            # A full legend word the wide pass dropped (SECONDARY) is kept.
            # A neighbour fragment (HEA, TER) is not in the word list, so it is dropped.
            if fixed.lower() not in _LEGEND_WORDS:
                continue
            if any(fixed.lower() == word.lower() for word in box):
                continue
            # Insert before the next column word that follows it in this cell.
            rest = text[text.lower().find(raw.lower()) + len(raw) :]
            insert_at = len(box)
            for j, word in enumerate(box):
                if word.lower()[:4] in rest.lower():
                    insert_at = j
                    break
            box.insert(insert_at, fixed.title())
        if box:
            names[tag] = " ".join(box).title()
    return names


def _legend_columns(
    words: list[tuple[str, int, int, int, int]], touch: int = 22
) -> list[list[tuple[str, int, int, int, int]]]:
    """Group legend words into columns.

    Stacked words in one column overlap in x. Words on the same printed line
    (CHAR COMBUSTOR, STAGE 2 COOLER) join when the gap is only a few pixels.
    A long word that merely touches the next column stays with its own tag,
    because those boxes sit on different lines and do not overlap.
    """
    parent = list(range(len(words)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    def x_gap(i: int, j: int) -> int:
        ax, aw = words[i][1], words[i][3]
        bx, bw = words[j][1], words[j][3]
        if ax + aw < bx:
            return bx - (ax + aw)
        if bx + bw < ax:
            return ax - (bx + bw)
        return 0

    def same_line(i: int, j: int) -> bool:
        ay, ah = words[i][2], words[i][4]
        by, bh = words[j][2], words[j][4]
        return ay < by + bh and by < ay + ah

    for i in range(len(words)):
        for j in range(i + 1, len(words)):
            gap = x_gap(i, j)
            if gap == 0 or (gap <= touch and same_line(i, j)):
                union(i, j)
    groups: dict[int, list[tuple[str, int, int, int, int]]] = {}
    for i, word in enumerate(words):
        groups.setdefault(find(i), []).append(word)
    columns = sorted(groups.values(), key=lambda col: min(w[1] for w in col))
    split: list[list[tuple[str, int, int, int, int]]] = []
    for col in columns:
        split.extend(_split_tag_row(col))
    return split


def _split_tag_row(
    col: list[tuple[str, int, int, int, int]],
) -> list[list[tuple[str, int, int, int, int]]]:
    """Two tags on the legend's tag line are two columns that touched."""
    top = min(word[2] for word in col)
    centers: list[tuple[str, float]] = []
    for word in col:
        if word[2] > top + 18:
            continue
        tag = _word_as_tag(word[0])
        if tag:
            centers.append((tag, word[1] + word[3] / 2))
    if len({tag for tag, _cx in centers}) < 2:
        return [col]
    groups: dict[str, list[tuple[str, int, int, int, int]]] = {}
    for word in col:
        cx = word[1] + word[3] / 2
        tag = min(centers, key=lambda item: abs(item[1] - cx))[0]
        groups.setdefault(tag, []).append(word)
    return [groups[tag] for tag, _cx in sorted(centers, key=lambda item: item[1])]


_DIGITISH = str.maketrans({"A": "4", "I": "1", "L": "1", "O": "0", "S": "5", "B": "8", "Z": "2"})


def _column_tag(
    col: list[tuple[str, int, int, int, int]],
) -> tuple[str | None, set[int]]:
    """Tag painted at the top of one legend column, and the word indexes that spell it."""
    top = min(word[2] for word in col)
    idxs = [i for i, word in enumerate(col) if word[2] <= top + 18]
    idxs.sort(key=lambda i: col[i][1])
    for i in idxs:
        tag = _word_as_tag(col[i][0])
        if not tag:
            continue
        used = {i}
        if tag[-1].isdigit():
            x1 = col[i][1] + col[i][3]
            for j in idxs:
                if j == i or col[j][1] < col[i][1]:
                    continue
                if abs(col[j][2] - col[i][2]) > 14:
                    continue
                if col[j][1] - x1 > 28:
                    continue
                suffix = re.sub(r"[^A-Za-z]", "", col[j][0]).upper()
                if re.fullmatch(r"[A-Z]", suffix or "") and parse_equipment_tag(tag + suffix):
                    return tag + suffix, {i, j}
        return tag, used
    for n, i in enumerate(idxs):
        raw = re.sub(r"[^A-Z0-9]", "", col[i][0].upper())
        if len(raw) != 3 or not raw[0].isalpha():
            continue
        mapped = raw[1:].translate(_DIGITISH)
        if not mapped.isdigit():
            continue
        for j in idxs:
            if col[j][1] <= col[i][1] or abs(col[j][2] - col[i][2]) > 14:
                continue
            if col[j][1] - (col[i][1] + col[i][3]) > 30:
                continue
            extra = re.sub(r"\D", "", col[j][0])
            if not re.fullmatch(r"\d", extra or ""):
                continue
            tag = _norm_tag(raw[0], mapped + extra, None)
            if tag:
                return tag, {i, j}
    return None, set()


def _tag_from_ocr(text: str) -> str | None:
    """Tag from a column's own OCR line, including H read as 1 and a split H 412."""
    cleaned = text.upper().replace("Æ", "6").replace("Ø", "0")
    cleaned = cleaned.replace("—", "-").replace("–", "-").replace("_", "-")
    misread = re.search(r"\b1-1-(\d{2,4})([A-Z])?\b", cleaned)
    if misread:
        tag = _norm_tag("H", misread.group(1), misread.group(2))
        if tag:
            return tag
    spaced = re.search(r"\b([A-Z])\s*-?\s*(\d{3,4})([A-Z])?\b", cleaned)
    if spaced:
        tag = _norm_tag(spaced.group(1), spaced.group(2), spaced.group(3))
        if tag:
            return tag
    broken = re.search(r"\b([A-Z][A-Z]{2})\s+(\d)\b", cleaned)
    if broken:
        mapped = broken.group(1)[1:].translate(_DIGITISH)
        if mapped.isdigit():
            tag = _norm_tag(broken.group(1)[0], mapped + broken.group(2), None)
            if tag:
                return tag
    return None


_SMALL_CAPS = {
    "HT", "HP", "LP", "KO", "ACHE", "PSA", "WGS", "RTO", "LTS", "HTS",
    "BFW", "EDI", "RO", "HC",
}
# Real words that are one letter away from a legend word (surge/purge). Do not "correct" them.
_KEEP_WORDS = {
    "surge", "stage", "steam", "stack", "flash", "phase", "feed", "pump", "tank",
    "vapor", "vapour", "liquid", "heat", "char", "drum", "coil", "fire", "water",
    "vent", "fuel", "acid", "amine", "sour", "rich", "lean", "plus", "area", "line",
}


def _repair_name_tokens(tokens: list[str]) -> list[str]:
    """Join a split 'Pu Mp' and put the hyphen back in a tag written as D450."""
    out: list[str] = []
    i = 0
    while i < len(tokens):
        cur = tokens[i]
        nxt = tokens[i + 1] if i + 1 < len(tokens) else ""
        if cur.lower() == "pu" and nxt.lower() == "mp":
            out.append("Pump")
            i += 2
            continue
        glued = re.fullmatch(r"([A-Za-z])(\d{3,4})([A-Za-z])?", cur)
        if glued:
            tag = _norm_tag(glued.group(1), glued.group(2), glued.group(3))
            if tag:
                out.append(tag)
                i += 1
                continue
        out.append(cur)
        i += 1
    return out


def _title_legend_tokens(tokens: list[str]) -> str:
    out: list[str] = []
    for token in tokens:
        bare = token.strip(":")
        if bare == "/":
            out.append("/")
        elif bare.upper() in _SMALL_CAPS:
            out.append(bare.upper())
        else:
            out.append(bare.title())
    name = re.sub(r"\s+", " ", " ".join(out)).strip()
    return name.replace(" / ", "/")


def _strip_column_tag(text: str, tag: str | None) -> str:
    if not tag or "-" not in tag:
        return text
    letter, rest = tag.split("-", 1)
    m = re.match(r"(\d+)([A-Z].*)?$", rest)
    if not m:
        return text
    digits, suffix = m.group(1), m.group(2) or ""
    patterns = [
        re.escape(tag),
        rf"{letter}\s*[-_]?\s*{digits}\s*{re.escape(suffix)}",
        rf"1-1-{digits}{re.escape(suffix)}",
        rf"1\+{digits}{re.escape(suffix)}",
    ]
    out = text
    for pattern in patterns:
        out = re.sub(pattern, " ", out, flags=re.I)

    def _drop_digitish(match: re.Match[str]) -> str:
        raw = match.group(1).upper()
        mapped = raw[1:].translate(_DIGITISH)
        if mapped.isdigit() and _norm_tag(raw[0], mapped + match.group(2), None) == tag:
            return " "
        return match.group(0)

    return re.sub(r"\b([A-Za-z]{3})\s+(\d)\b", _drop_digitish, out)


def _tokens_to_name(text: str, own_tag: str | None = None) -> str:
    kept: list[str] = []
    for raw in re.findall(r"[A-Za-z0-9][A-Za-z0-9/&+-]*", text):
        if "/" in raw:
            bits: list[str] = []
            for bit in raw.split("/"):
                if not bit or (own_tag and _word_as_tag(bit) == own_tag):
                    continue
                fixed_bit = _close_legend_word(bit)
                bits.append(fixed_bit if fixed_bit.lower() in _LEGEND_WORDS else bit)
            if bits:
                kept.append("/".join(bits))
            continue
        if own_tag and _word_as_tag(raw) == own_tag:
            continue
        fixed = _close_legend_word(raw)
        letters = sum(ch.isalpha() for ch in fixed)
        digits = sum(ch.isdigit() for ch in fixed)
        if letters == 0 and digits != 1:
            continue
        if letters == 1 and digits == 0:
            continue
        kept.append(fixed if fixed.lower() in _LEGEND_WORDS else raw)
    while kept and kept[0].isdigit():
        kept.pop(0)
    return _title_legend_tokens(_repair_name_tokens(kept))


def _name_from_column(
    ocr: str,
    tag: str | None,
    col: list[tuple[str, int, int, int, int]],
    used: set[int],
) -> str:
    """Name words under the tag. The column OCR is the reading; word boxes fill a bad read."""
    cleaned = _strip_column_tag(ocr, tag)
    for i in used:
        cleaned = re.sub(rf"\b{re.escape(col[i][0])}\b", " ", cleaned, flags=re.I)
    from_ocr = _tokens_to_name(cleaned, tag)
    parts = [col[i] for i in range(len(col)) if i not in used]
    parts.sort(key=lambda word: ((word[2] // 18) * 18, word[1]))
    from_boxes = _tokens_to_name(" ".join(word[0] for word in parts), tag)
    if _legend_name_ok(from_ocr):
        return from_ocr
    return from_boxes


async def legend_column_names(overview: Path) -> dict[str, str]:
    """Full equipment names from the top legend, one column per tag.

    The legend is a row of stacked columns. Reading it as one line cuts a name
    at the next tag or glues on the neighbour. Each column is read on its own.
    """
    legend_img = _crop(overview, (0.0, 0.012, 1.0, 0.11))
    words = await _legend_word_boxes(legend_img)
    tag_ys = [word[2] for word in words if _word_as_tag(word[0])]
    if tag_ys:
        # Keep the tag line and the stacked name under it. A stream arrow
        # drawn just below the legend (OFFGAS FROM D-302) is not a name.
        roof = min(tag_ys)
        words = [word for word in words if word[2] <= roof + 100]
        legend_img = legend_img.crop((0, 0, legend_img.width, min(legend_img.height, roof + 108)))
    if not words:
        return {}
    touch = max(12, int(22 * legend_img.width / 4500))
    columns = _legend_columns(words, touch=touch)
    bounds = [(min(w[1] for w in col), max(w[1] + w[3] for w in col)) for col in columns]
    names: dict[str, str] = {}
    for i, col in enumerate(columns):
        tag, used = _column_tag(col)
        left_limit = 0 if i == 0 else (bounds[i - 1][1] + bounds[i][0]) // 2
        right_limit = (
            legend_img.width if i + 1 == len(columns) else (bounds[i][1] + bounds[i + 1][0]) // 2
        )
        x0 = max(bounds[i][0] - 28, left_limit, 0)
        x1 = min(bounds[i][1] + 16, right_limit, legend_img.width)
        if x1 - x0 < 12:
            continue
        ocr = await _ocr_contrast(legend_img.crop((x0, 0, x1, legend_img.height)))
        if not tag:
            tag = _tag_from_ocr(ocr)
        if not tag or tag in names:
            continue
        name = _name_from_column(ocr, tag, col, used)
        if name:
            names[tag] = name
    return names


def _legend_name_ok(name: str) -> bool:
    """Reject a column read that is mostly digits or punctuation."""
    letters = sum(ch.isalpha() for ch in name)
    # Digits that belong to a referenced tag (D-301) are part of the name.
    outside = re.sub(r"\b[A-Za-z]-\d{2,4}[A-Za-z]?\b", " ", name)
    digits = sum(ch.isdigit() for ch in outside)
    junk = sum(1 for ch in name if not (ch.isalnum() or ch in " /-&+"))
    return letters >= 3 and digits <= max(2, letters // 4) and junk <= 1


def _choose_legend_name(current: str | None, column: str | None) -> str | None:
    """Use the name read from that tag's own legend column."""
    cur = (current or "").strip()
    col = (column or "").strip()
    if not col or not _legend_name_ok(col):
        return cur or None
    return col


async def _apply_legend_column_names(
    overview: Path, equipment: list[EquipmentItem]
) -> list[EquipmentItem]:
    names = await legend_column_names(overview)
    if not names:
        return equipment
    updated: list[EquipmentItem] = []
    for item in equipment:
        column = names.get(item.tag.upper())
        chosen = _choose_legend_name(item.name, column)
        if chosen != item.name:
            item.name = chosen
        updated.append(item)
    return updated


def _parse_legend_equipment(text: str) -> list[EquipmentItem]:
    """Parse OCR legend text into tag + trailing name chunks."""
    upper = text.upper()
    # Fix common OCR: M-IOI → M-101 style before regex
    upper = re.sub(
        r"\b([A-Z])[\-\s]?([0-9OIL|]{2,6})\b",
        lambda m: f"{m.group(1)}-{_fix_digits(m.group(2))}",
        upper,
    )
    matches = list(re.finditer(r"\b([A-Z]-\d{2,6}(?:[A-Z](?:/[A-Z])*)?)\b", upper))
    items: list[EquipmentItem] = []
    seen: set[str] = set()
    for i, m in enumerate(matches):
        tag = m.group(1)
        if tag in seen or parse_equipment_tag(tag) is None:
            continue
        # "TO M-703" / "FROM T-103" is an off-page callout, not equipment on this sheet.
        before = upper[max(0, m.start() - 16) : m.start()]
        if re.search(r"\b(TO|FROM)\s*$", before):
            continue
        seen.add(tag)
        end = matches[i + 1].start() if i + 1 < len(matches) else len(upper)
        name = re.sub(r"\s+", " ", upper[m.end() : end]).strip(" -:;.,")
        # drop noise words that are really other tags remnants
        name = re.sub(r"\b[A-Z]-\d{2,6}\b", " ", name)
        name = re.sub(r"\s+", " ", name).strip(" -:;.,")
        if name and ("PFD-" in name or re.fullmatch(r"\d+", name)):
            name = None
        if name:
            # drop leading OCR garbage tokens
            name = re.sub(r"^[^A-Z0-9]+", "", name)
            name = re.sub(r"\b\d{3,4}\b", " ", name)  # stray stream nos in legend
            name = re.sub(r"\s+", " ", name).strip(" -:;.,")
        if not name or len(name) < 3:
            name = None
        items.append(
            EquipmentItem(
                tag=tag,
                name=name.title() if name else None,
                inlet_streams=[],
                outlet_streams=[],
                confidence=0.75,
                notes="OCR from PFD top equipment legend (no stream diamonds yet)",
            )
        )
    # Drop obvious false positives (single letter + area/stream confusion)
    cleaned: list[EquipmentItem] = []
    for it in items:
        if it.tag.startswith("A-") and (not it.name or len(it.name) < 5):
            continue
        cleaned.append(it)
    return cleaned


def _parse_title_meta(text: str) -> dict[str, str | None]:
    dwg = None
    m = _DWG_RE.search(text.replace(" ", ""))
    if m:
        dwg = m.group(1).upper().replace(" ", "")
        if not dwg.startswith("PFD-"):
            dwg = "PFD-" + dwg.replace("PFD", "").lstrip("-")
    area = None
    m = _AREA_RE.search(text)
    if m:
        tok = m.group(1).upper()
        area = f"Area-{tok}"
    title = None
    mt = re.search(
        r"PROCESS\s+FLOW\s+DIAGRAM\s*[-:]?\s*(.+?)(?:PFD-|REV|SHEET|DRAWING|\Z)",
        text,
        re.I,
    )
    if mt:
        title = re.sub(r"\s+", " ", mt.group(1)).strip(" -:")[:120]
    return {"drawing_number": dwg, "module_or_area": area, "title": title}


def _parse_connectors(text: str) -> list[SheetConnector]:
    cons: list[SheetConnector] = []
    # e.g. TO C-104 PFD-61712-A102  / FROM T-103 PFD-...
    for m in re.finditer(
        r"\b(TO|FROM)\s+([A-Z]-?\d{2,6}[A-Z]?)\s+(PFD[-\s]?\d{4,6}[-\s]?[A-Z]?\d{2,4})\b",
        text.upper(),
    ):
        direction = "out" if m.group(1) == "TO" else "in"
        remote_eq = m.group(2)
        if "-" not in remote_eq:
            remote_eq = remote_eq[0] + "-" + remote_eq[1:]
        remote_pfd = m.group(3).replace(" ", "")
        if not remote_pfd.startswith("PFD-"):
            remote_pfd = "PFD-" + remote_pfd.replace("PFD", "").lstrip("-")
        # stream id unknown from this alone — leave blank via skip? schema requires stream_id
        # Prefer skip unless a nearby 3-digit stream is found
        cons.append(
            SheetConnector(
                direction=direction,
                stream_id="",  # filled below if possible
                remote_pfd=remote_pfd,
                remote_equipment=remote_eq,
                label=m.group(0),
                confidence=0.6,
            )
        )
    # Drop empty stream_id connectors (schema requires id); keep only if we can attach stream later
    return [c for c in cons if c.stream_id]


async def extract_pfd_page(overview: Path, page: int) -> PfdExtraction:
    legend = await _ocr(_crop(overview, (0.0, 0.015, 1.0, 0.11)))
    title_blk = await _ocr(_crop(overview, (0.55, 0.78, 1.0, 1.0)))
    process = await _ocr(_crop(overview, (0.0, 0.12, 1.0, 0.78)))
    meta = _parse_title_meta(title_blk + " " + legend)
    if not meta.get("drawing_number"):
        meta.update({k: v or meta.get(k) for k, v in _parse_title_meta(process).items()})

    equipment = _parse_legend_equipment(legend)
    equipment = await _recover_missed_legend_tags(overview, equipment)
    equipment = await _apply_legend_column_names(overview, equipment)
    if not equipment:
        # fallback: whole-page OCR via text extractor patterns
        pfd = extract_equipment_from_text(legend + "\n" + process + "\n" + title_blk)
        equipment = list(pfd.equipment)

    # Stream diamonds: only keep 3-digit ids that look like process streams (100-999)
    # Do NOT invent equipment links — only collect candidate stream_ids for HMB skeleton
    stream_votes: dict[str, int] = {}
    for chunk in (process, legend):
        for m in _STREAM_HDR_RE.finditer(chunk):
            sid = m.group(1)
            if 100 <= int(sid) <= 999:
                stream_votes[sid] = stream_votes.get(sid, 0) + 1
    stream_ids = sorted(stream_votes, key=lambda s: int(s))

    notes = [
        f"PFD page {page}; HMB expected on page {page + 1}.",
        "Equipment from OCR of top legend; Cap/Duty blank until diamonds linked.",
    ]
    return PfdExtraction(
        drawing_number=meta.get("drawing_number"),
        title=meta.get("title"),
        page=page,
        module_or_area=meta.get("module_or_area"),
        equipment=equipment,
        stream_ids=stream_ids,
        connectors=[],
        notes=notes,
    )


def _to_float(tok: str) -> float | None:
    tok = tok.replace(",", "").strip()
    tok = _fix_digits(tok)
    try:
        return float(tok)
    except ValueError:
        return None


def _join_split_flow(nums: list[float]) -> float | None:
    """Join OCR-split totals like 204 + 131 → 204131 when both look like fragments.

    ``nums`` must already be left-to-right (increasing x).
    """
    if not nums:
        return None
    if len(nums) == 1:
        return nums[0]
    large = [n for n in nums if n >= 1000]
    if large:
        return large[0]
    # Two nearby fragments of a 5–6 digit lb/h total (left = high place value)
    if len(nums) >= 2 and all(n < 1000 for n in nums[:2]):
        a, b = int(nums[0]), int(nums[1])
        if a >= 10 and b >= 0:
            return float(a * (10 ** len(str(b))) + b)
    return nums[0]


async def extract_hmb_page(overview: Path, page: int) -> HmbTable:
    """OCR full-page HMB via word boxes (US customary: lb/h, °F, psia, MMBtu/h)."""
    img = Image.open(overview).convert("RGB")
    w, h = img.size
    # Top band with headers + Total Flow / T / P / VF / Enthalpy (+ a few comps)
    band = img.crop((0, 0, int(w * 0.82), int(h * 0.28)))
    words = await _ocr_words(band)
    if not words:
        return HmbTable(notes=[f"HMB OCR produced no words on page {page}"])

    # Stream headers: prefer a horizontal row of unique 3-digit ids (101,102,…)
    # — not Total Flow fragments like 204|131 that OCR also sees as 3-digit tokens.
    cand = [
        (t, x, y, ww, hh)
        for t, x, y, ww, hh in words
        if re.fullmatch(r"[1-9]\d{2,3}", t) and 100 <= int(t) <= 9999
    ]
    if not cand:
        return HmbTable(notes=[f"No stream headers OCR'd on HMB page {page}"])

    from collections import defaultdict

    buckets: dict[int, list[tuple[str, int, int, int, int]]] = defaultdict(list)
    for row in cand:
        buckets[row[2] // 15].append(row)

    # Label column is on the left — stream headers sit to the right of ~unit labels
    x_min = int(band.width * 0.12)

    def _score_bucket(rows: list[tuple[str, int, int, int, int]]) -> tuple[float, list[tuple[str, int]]]:
        rows = sorted(rows, key=lambda r: r[1])
        headers_local: list[tuple[str, int]] = []
        seen: set[str] = set()
        for t, x, y, ww, hh in rows:
            if x < x_min:
                continue
            if t in seen:
                continue
            # Prefer classic 3-digit stream numbers for this drawing set
            if not (100 <= int(t) <= 999):
                continue
            seen.add(t)
            headers_local.append((t, x + ww // 2))
        if len(headers_local) < 1:
            return (-1.0, [])
        xs = [x for _, x in headers_local]
        ids = [int(s) for s, _ in headers_local]
        increasing = sum(1 for i in range(1, len(ids)) if ids[i] >= ids[i - 1])
        gaps = [xs[i] - xs[i - 1] for i in range(1, len(xs))]
        gap_ok = sum(1 for g in gaps if 60 <= g <= 180)
        # Strongly reward consecutive-ish plant stream sequences (101,102,103…)
        consec = sum(1 for i in range(1, len(ids)) if 0 < ids[i] - ids[i - 1] <= 5)
        score = len(headers_local) * 2 + increasing + gap_ok * 2 + consec * 5
        # Penalize duplicated / fragment-like rows (204,131 repeating across x)
        if len(set(ids)) < max(1, len(ids) // 2):
            score -= 20
        # Tiny bonus if 101-style anchors present
        if any(s.endswith("01") or s.endswith("02") for s, _ in headers_local):
            score += 3
        return (float(score), headers_local)

    best_score = -1.0
    headers: list[tuple[str, int]] = []
    for rows in buckets.values():
        score, hdrs = _score_bucket(rows)
        if score > best_score:
            best_score = score
            headers = hdrs
    headers.sort(key=lambda r: r[1])
    if not headers:
        return HmbTable(notes=[f"Could not rank stream header row on HMB page {page}"])

    # Property label y positions (left side)
    def _label_y(*needles: str) -> int | None:
        for t, x, y, ww, hh in words:
            if x > band.width * 0.25:
                continue
            up = t.upper()
            if any(n.upper() in up for n in needles):
                return y + hh // 2
        return None

    y_flow = _label_y("Total", "Flow") or 40
    y_temp = _label_y("Temperature") or (y_flow + 30)
    y_press = _label_y("Pressure") or (y_temp + 30)
    y_vf = _label_y("Fraction", "Vapor", "Va") or (y_press + 30)
    y_enth = _label_y("Enthal") or (y_vf + 30)

    def _nums_near(y_target: int, x_center: int, *, y_tol: int = 18, x_tol: int = 55) -> list[float]:
        hits: list[tuple[int, float]] = []
        for t, x, y, ww, hh in words:
            if abs((y + hh // 2) - y_target) > y_tol:
                continue
            cx = x + ww // 2
            if abs(cx - x_center) > x_tol:
                continue
            if not re.fullmatch(r"[-+]?\d[\d,]*(?:\.\d+)?", t):
                continue
            v = _to_float(t)
            if v is not None:
                hits.append((x, v))
        hits.sort()
        return [v for _, v in hits]

    streams: dict[str, StreamData] = {}
    for sid, xc in headers:
        data: dict = {"stream_id": sid, "extras": {}}
        flow = _join_split_flow(_nums_near(y_flow, xc, y_tol=24, x_tol=48))
        # Total Flow row often sits above stream id row — also try slightly above header
        if flow is None or flow < 10:
            flow = _join_split_flow(_nums_near(y_flow, xc, y_tol=45, x_tol=48))
        temps = _nums_near(y_temp, xc, x_tol=48)
        press = _nums_near(y_press, xc, x_tol=48)
        vfs = _nums_near(y_vf, xc, x_tol=48)
        enths = _nums_near(y_enth, xc, x_tol=48)

        if flow is not None and flow > 1:
            data["mass_flow_lb_hr"] = flow
        if temps:
            # temperature typically 0–2000 F
            tval = next((t for t in temps if -100 <= t <= 2500), temps[0])
            data["temperature_F"] = tval
        if press:
            p = next((p for p in press if 0 <= p <= 5000), press[0])
            data["pressure_psig"] = max(0.0, p - 14.7) if p >= 14.0 else p
            data["extras"]["pressure_psia_printed"] = p
        if vfs:
            v = vfs[0]
            if 0 <= v <= 1.0:
                data["vapour_fraction"] = v
        if enths:
            data["enthalpy_Btu_hr"] = enths[0] * 1e6
        streams[sid] = StreamData.model_validate(data)

    notes = [
        f"HMB OCR from PDF page {page} (column-aligned word boxes).",
        f"Stream headers: {', '.join(s for s, _ in headers)}",
        "Values are OCR — engineer must verify against the printed HMB.",
    ]
    return HmbTable(
        unit_system="US customary as printed (lb/h, °F, psia, MMBtu/h)",
        streams=streams,
        notes=notes,
    )


async def run_job(work: Path, *, max_pairs: int | None = None) -> int:
    work = Path(work)
    pages_root = work / "pages"
    if not pages_root.exists():
        print(f"error: missing {pages_root} — run render_pfd.py first", file=sys.stderr)
        return 2

    page_dirs = sorted(pages_root.glob("page_*"))
    n_pages = len(page_dirs)
    pairs = list(range(1, n_pages, 2))  # 1,3,5,...
    if max_pairs is not None:
        pairs = pairs[: max_pairs]

    used_names: set[str] = set()
    results: list[PageExtractResult] = []

    for pfd_page in pairs:
        hmb_page = pfd_page + 1
        pfd_dir = pages_root / f"page_{pfd_page:02d}"
        hmb_dir = pages_root / f"page_{hmb_page:02d}"
        overview_pfd = pfd_dir / "overview.png"
        overview_hmb = hmb_dir / "overview.png"
        if not overview_pfd.exists():
            print(f"skip pair {pfd_page}/{hmb_page}: missing PFD overview")
            continue

        key = page_key(pfd_page)
        ref = PageRef(
            page=pfd_page,
            page_key=key,
            pages_dir=pfd_dir,
            extract_dir=work / "extract" / "pages" / key,
            kg_dir=work / "kg" / "pages" / key,
            overview=overview_pfd,
            hmb_band=(pfd_dir / "hmb_band.png")
            if (pfd_dir / "hmb_band.png").exists()
            else None,
        )
        ensure_page_dirs(ref)
        print(f"pair PFD p{pfd_page} + HMB p{hmb_page} …")
        pfd = await extract_pfd_page(overview_pfd, pfd_page)
        if overview_hmb.exists():
            hmb = await extract_hmb_page(overview_hmb, hmb_page)
        else:
            hmb = HmbTable(notes=[f"Missing HMB page {hmb_page}"])

        # Ensure HMB has skeleton columns for any stream_ids seen on PFD
        for sid in pfd.stream_ids or []:
            if sid not in hmb.streams:
                hmb.streams[sid] = StreamData(stream_id=sid)

        hmb, msgs = enrich_hmb(pfd, hmb)
        for m in msgs:
            print(f"  {m}")

        ref.pfd_json.parent.mkdir(parents=True, exist_ok=True)
        ref.pfd_json.write_text(pfd.model_dump_json(indent=2), encoding="utf-8")
        ref.hmb_json.write_text(hmb.model_dump_json(indent=2), encoding="utf-8")

        sheet = equip_list_sheet_name(pfd, page=pfd_page, multi=True, used=used_names)
        print(
            f"  → {len(pfd.equipment)} equipment, "
            f"{hmb_fill_count(hmb)}/{len(hmb.streams)} HMB filled, sheet `{sheet}`"
        )
        results.append(
            PageExtractResult(
                page=ref,
                pfd=pfd,
                hmb=hmb,
                excel_sheet_name=sheet,
                hmb_sources=["next_page_hmb", "ocr"] if overview_hmb.exists() else ["ocr"],
            )
        )

    if not results:
        print("error: no PFD/HMB pairs extracted", file=sys.stderr)
        return 1

    # Root extract = first PFD
    root = results[0]
    (work / "extract").mkdir(parents=True, exist_ok=True)
    (work / "extract" / "pfd_equipment.json").write_text(
        root.pfd.model_dump_json(indent=2), encoding="utf-8"
    )
    (work / "extract" / "hmb_streams.json").write_text(
        root.hmb.model_dump_json(indent=2), encoding="utf-8"
    )
    write_pages_index(work, results)
    print(f"wrote pages_index ({len(results)} PFD sheets)")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("work", type=Path)
    ap.add_argument("--max-pairs", type=int, default=None)
    args = ap.parse_args()
    return asyncio.run(run_job(args.work, max_pairs=args.max_pairs))


if __name__ == "__main__":
    raise SystemExit(main())

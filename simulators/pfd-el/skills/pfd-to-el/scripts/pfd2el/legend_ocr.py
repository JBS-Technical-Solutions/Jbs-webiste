"""Programmatic top-legend names from the PFD overview (no LLM).

The equipment list at the top of a PFD is a row of columns: tag above,
stacked name below. Reading the whole band as one OCR line glues the next
tag onto the previous name. This module crops the legend, OCR's word boxes,
groups words into columns around each tag, and assigns that column's name.
"""

from __future__ import annotations

import asyncio
import re
from pathlib import Path

from PIL import Image, ImageEnhance

from .extract_hmb_ocr import _ocr_backend, _rapid_engine, ocr_available
from .models import EquipmentItem, PfdExtraction
from .tags import parse_equipment_tag

_TAG_AS_NAME = re.compile(
    r"^[A-Z]{1,6}-?\d{2,6}(?:[A-Z](?:/[A-Z])*)?$",
    re.I,
)
_TAG_WORD = re.compile(
    r"^([A-Z])-?([0-9OIL|]{2,6})([A-Z](?:/[A-Z])*)?$",
    re.I,
)


def name_looks_like_tag(name: str | None) -> bool:
    if not name or not str(name).strip():
        return False
    return bool(_TAG_AS_NAME.match(str(name).strip()))


def sanitize_bad_legend_names(pfd: PfdExtraction) -> PfdExtraction:
    """Drop OCR names that are actually neighboring tags (H-310→D-301)."""
    changed = False
    equipment: list[EquipmentItem] = []
    for eq in pfd.equipment:
        if name_looks_like_tag(eq.name):
            equipment.append(
                eq.model_copy(update={"name": None, "confidence": min(eq.confidence, 0.5)})
            )
            changed = True
        else:
            equipment.append(eq)
    if not changed:
        return pfd
    notes = list(pfd.notes or []) + ["Cleared OCR names that looked like equipment tags."]
    return pfd.model_copy(update={"equipment": equipment, "notes": notes})


def _fix_digits(raw: str) -> str:
    return (
        raw.upper()
        .replace("O", "0")
        .replace("I", "1")
        .replace("L", "1")
        .replace("|", "1")
    )


def _word_as_tag(text: str) -> str | None:
    m = _TAG_WORD.fullmatch((text or "").strip().upper().replace(" ", ""))
    if not m:
        return None
    digits = _fix_digits(m.group(2))
    if not digits.isdigit() or not 2 <= len(digits) <= 6:
        return None
    tag = f"{m.group(1).upper()}-{digits}{m.group(3) or ''}".upper()
    if parse_equipment_tag(tag) is None:
        return None
    return tag


async def _ocr_words(img: Image.Image) -> list[tuple[str, int, int, int, int]]:
    """Return (text, x, y, w, h) in image pixel coordinates."""
    backend = _ocr_backend()
    if img.mode != "RGB":
        img = img.convert("RGB")

    if backend == "winocr":
        from winocr import recognize_pil

        result = await recognize_pil(img, lang="en")
        words: list[tuple[str, int, int, int, int]] = []
        lines = getattr(result, "lines", None) or []
        for line in lines:
            for word in getattr(line, "words", None) or []:
                text = str(getattr(word, "text", "") or "").strip()
                if not text:
                    continue
                rect = getattr(word, "bounding_rect", None) or getattr(word, "rect", None)
                if rect is None:
                    continue
                x = int(getattr(rect, "x", getattr(rect, "left", 0)))
                y = int(getattr(rect, "y", getattr(rect, "top", 0)))
                w = int(getattr(rect, "width", 0) or 0)
                h = int(getattr(rect, "height", 0) or 0)
                if w <= 0 or h <= 0:
                    continue
                words.append((text, x, y, w, h))
        if words:
            return words
        # Fallback: whole-line boxes if word boxes unavailable
        for line in lines:
            text = str(getattr(line, "text", "") or "").strip()
            if not text:
                continue
            rect = getattr(line, "bounding_rect", None) or getattr(line, "rect", None)
            if rect is None:
                continue
            x = int(getattr(rect, "x", getattr(rect, "left", 0)))
            y = int(getattr(rect, "y", getattr(rect, "top", 0)))
            w = int(getattr(rect, "width", 0) or 0)
            h = int(getattr(rect, "height", 0) or 0)
            if w > 0 and h > 0:
                words.append((text, x, y, w, h))
        return words

    if backend == "rapidocr":
        import numpy as np

        result, _ = _rapid_engine()(np.asarray(img))
        words = []
        if not result:
            return words
        for item in result:
            if len(item) < 2:
                continue
            box, text = item[0], str(item[1] or "").strip()
            if not text or not box:
                continue
            xs = [float(p[0]) for p in box]
            ys = [float(p[1]) for p in box]
            x0, y0, x1, y1 = int(min(xs)), int(min(ys)), int(max(xs)), int(max(ys))
            words.append((text, x0, y0, max(1, x1 - x0), max(1, y1 - y0)))
        return words

    return []


def _legend_name_ok(name: str) -> bool:
    letters = sum(ch.isalpha() for ch in name)
    outside = re.sub(r"\b[A-Za-z]-\d{2,6}[A-Za-z]?\b", " ", name)
    digits = sum(ch.isdigit() for ch in outside)
    junk = sum(1 for ch in name if not (ch.isalnum() or ch in " /-&+"))
    return letters >= 3 and digits <= max(2, letters // 4) and junk <= 2 and not name_looks_like_tag(name)


def _tokens_to_name(text: str, own_tag: str | None) -> str:
    kept: list[str] = []
    for raw in re.findall(r"[A-Za-z0-9][A-Za-z0-9/&+-]*", text or ""):
        if own_tag and _word_as_tag(raw) == own_tag:
            continue
        # Neighbor equipment tags are not part of the name.
        if _word_as_tag(raw):
            continue
        letters = sum(ch.isalpha() for ch in raw)
        digits = sum(ch.isdigit() for ch in raw)
        if letters == 0 and digits > 1:
            continue
        if letters == 1 and digits == 0 and len(raw) == 1:
            continue
        kept.append(raw)
    while kept and kept[0].isdigit():
        kept.pop(0)
    name = re.sub(r"\s+", " ", " ".join(kept)).strip(" -/,&")
    if not _legend_name_ok(name):
        return ""
    return name.upper()


def _legend_columns(
    words: list[tuple[str, int, int, int, int]], *, touch: int
) -> list[list[tuple[str, int, int, int, int]]]:
    """Cluster words into left-to-right columns by x proximity."""
    if not words:
        return []
    ordered = sorted(words, key=lambda w: (w[1] + w[3] // 2, w[2]))
    columns: list[list[tuple[str, int, int, int, int]]] = [[ordered[0]]]
    for word in ordered[1:]:
        col = columns[-1]
        cx = word[1] + word[3] // 2
        col_cx = sum(w[1] + w[3] // 2 for w in col) / len(col)
        if abs(cx - col_cx) <= touch:
            col.append(word)
        else:
            columns.append([word])
    return columns


def _column_tag(
    col: list[tuple[str, int, int, int, int]],
) -> tuple[str | None, set[int]]:
    used: set[int] = set()
    # Prefer the uppermost tag word in the column.
    candidates: list[tuple[int, int, str]] = []
    for i, (text, _x, y, _w, _h) in enumerate(col):
        tag = _word_as_tag(text)
        if tag:
            candidates.append((y, i, tag))
    if not candidates:
        return None, used
    candidates.sort()
    _y, idx, tag = candidates[0]
    used.add(idx)
    return tag, used


async def legend_column_names(overview: Path) -> dict[str, str]:
    """Map tag → printed name from the top equipment-list band."""
    if not ocr_available() or not overview.exists():
        return {}
    img = Image.open(overview)
    w, h = img.size
    # Top ~11% of the sheet is the equipment list on typical PFDs.
    legend = img.crop((0, int(h * 0.01), w, int(h * 0.12)))
    if legend.mode != "RGB":
        legend = legend.convert("RGB")
    legend = ImageEnhance.Contrast(legend).enhance(1.6)

    scale = 2
    big = legend.resize(
        (legend.width * scale, legend.height * scale), Image.Resampling.LANCZOS
    )
    words_big = await _ocr_words(big)
    words = [
        (t, x // scale, y // scale, max(1, ww // scale), max(1, hh // scale))
        for t, x, y, ww, hh in words_big
    ]
    if not words:
        return {}

    tag_ys = [y for text, _x, y, _w, _h in words if _word_as_tag(text)]
    if tag_ys:
        roof = min(tag_ys)
        words = [word for word in words if word[2] <= roof + 110]

    touch = max(14, int(24 * legend.width / 4500))
    columns = _legend_columns(words, touch=touch)
    names: dict[str, str] = {}
    for col in columns:
        tag, used = _column_tag(col)
        if not tag or tag in names:
            continue
        parts = [col[i] for i in range(len(col)) if i not in used]
        parts.sort(key=lambda word: ((word[2] // 16) * 16, word[1]))
        name = _tokens_to_name(" ".join(p[0] for p in parts), tag)
        if name:
            names[tag] = name
    return names


def apply_legend_names(overview: Path, pfd: PfdExtraction) -> PfdExtraction:
    """Overwrite equipment names from top-legend OCR columns (sync wrapper)."""
    try:
        names = asyncio.run(legend_column_names(overview))
    except RuntimeError:
        # Already inside an event loop — rare in this CLI; fall back empty.
        names = {}
    except Exception:  # noqa: BLE001
        return pfd
    if not names:
        return pfd

    equipment: list[EquipmentItem] = []
    updated = 0
    for eq in pfd.equipment:
        column = names.get(eq.tag.upper())
        if column and _legend_name_ok(column):
            if eq.name != column:
                updated += 1
            equipment.append(
                eq.model_copy(
                    update={
                        "name": column,
                        "confidence": max(eq.confidence, 0.85),
                        "notes": (eq.notes or "") + " | legend-column OCR",
                    }
                )
            )
        else:
            name = None if name_looks_like_tag(eq.name) else eq.name
            equipment.append(eq.model_copy(update={"name": name}))

    notes = list(pfd.notes or [])
    notes.append(f"Legend-column OCR named {updated}/{len(equipment)} equipment (no LLM).")
    return pfd.model_copy(update={"equipment": equipment, "notes": notes})

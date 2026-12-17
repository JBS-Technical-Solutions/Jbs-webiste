"""Programmatic top-legend names + tags from the PFD overview (no LLM).

The equipment list at the top of a PFD is a row of columns: tag above,
stacked name below. Reading the whole band as one OCR line glues the next
tag onto the previous name. This module crops the legend, OCR's word boxes,
groups words into columns around each tag, and assigns that column's name.
Missing tags found only in the legend are added to the extract.
"""

from __future__ import annotations

import asyncio
import re
from pathlib import Path

from PIL import Image, ImageEnhance

from .extract_hmb_ocr import ocr_available
from .models import EquipmentItem, PfdExtraction
from .name_lexicon import repair_legend_name
from .ocr_words import ocr_words
from .tags import equipment_family, parse_equipment_tag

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


def clear_all_equipment_names(pfd: PfdExtraction) -> PfdExtraction:
    """Strip every name so only top-legend column OCR may re-fill them."""
    if not any(eq.name for eq in pfd.equipment):
        return pfd
    equipment = [
        eq.model_copy(update={"name": None}) if eq.name else eq for eq in pfd.equipment
    ]
    notes = list(pfd.notes or []) + [
        "Cleared non-legend names (description comes only from top equipment list)."
    ]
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


def _kind_for_tag(tag: str) -> str | None:
    parsed = parse_equipment_tag(tag)
    if not parsed:
        return None
    return {
        "exchanger": "exchanger",
        "reactor": "reactor",
        "filter": "filter",
        "compressor": "compressor",
        "pump": "pump",
        "vessel": "vessel",
    }.get(equipment_family(parsed))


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
    if not name:
        return ""
    repaired = repair_legend_name(name.upper()) or ""
    if not _legend_name_ok(repaired):
        return ""
    return repaired


def _legend_columns(
    words: list[tuple[str, int, int, int, int]], *, touch: int
) -> list[list[tuple[str, int, int, int, int]]]:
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
    # Top band — taller crop so multi-line stacked names are not cut mid-word.
    legend = img.crop((0, int(h * 0.005), w, int(h * 0.16)))
    if legend.mode != "RGB":
        legend = legend.convert("RGB")
    legend = ImageEnhance.Contrast(legend).enhance(1.85)

    # Keep more width — aggressive downscale was truncating legend names.
    max_w = 3600
    if legend.width > max_w:
        scale = max_w / float(legend.width)
        legend = legend.resize(
            (max_w, max(1, int(legend.height * scale))),
            Image.Resampling.LANCZOS,
        )
    up = 2.0 if legend.width < 1800 else 1.6
    big = legend.resize(
        (max(1, int(legend.width * up)), max(1, int(legend.height * up))),
        Image.Resampling.LANCZOS,
    )
    words_big = await ocr_words(big)
    words = [
        (t, int(x / up), int(y / up), max(1, int(ww / up)), max(1, int(hh / up)))
        for t, x, y, ww, hh in words_big
    ]
    if not words:
        return {}

    tag_ys = [y for text, _x, y, _w, _h in words if _word_as_tag(text)]
    if tag_ys:
        roof = min(tag_ys)
        # Allow more vertical room under the tag for 3–4 line names.
        words = [word for word in words if word[2] <= roof + 160]

    touch = max(12, int(20 * legend.width / 4500))
    columns = _legend_columns(words, touch=touch)
    names: dict[str, str] = {}
    for col in columns:
        tag, used = _column_tag(col)
        if not tag or tag in names:
            continue
        parts = [col[i] for i in range(len(col)) if i not in used]
        parts.sort(key=lambda word: ((word[2] // 16) * 16, word[1]))
        name = _tokens_to_name(" ".join(p[0] for p in parts), tag)
        # Keep the tag even when name OCR fails (caller may still add the item).
        names[tag] = name
    return names


def apply_legend_extract(overview: Path, pfd: PfdExtraction) -> PfdExtraction:
    """Add missing legend tags + set names **only** from top-legend columns.

    Any prior names (full-page OCR / text-layer adjacency) are cleared first.
    Lexicon repair runs on every legend name.
    """
    pfd = clear_all_equipment_names(pfd)
    try:
        names = asyncio.run(legend_column_names(overview))
    except RuntimeError:
        names = {}
    except Exception:  # noqa: BLE001
        return pfd
    if not names:
        return pfd

    by_tag = {eq.tag.upper(): eq for eq in pfd.equipment}
    named = 0
    added = 0
    for tag, name in names.items():
        key = tag.upper()
        clean_name = repair_legend_name(name) if name else None
        if clean_name and not _legend_name_ok(clean_name):
            clean_name = None
        if key in by_tag:
            eq = by_tag[key]
            if clean_name:
                named += 1
                by_tag[key] = eq.model_copy(
                    update={
                        "name": clean_name,
                        "confidence": max(eq.confidence, 0.85),
                        "notes": ((eq.notes or "") + " | legend-column OCR").strip(" |"),
                    }
                )
        else:
            added += 1
            by_tag[key] = EquipmentItem(
                tag=key,
                name=clean_name,
                kind=_kind_for_tag(key),
                inlet_streams=[],
                outlet_streams=[],
                confidence=0.82 if clean_name else 0.65,
                notes="Tag from top equipment-list legend OCR",
            )

    # Equipment found only outside the legend stay unnamed (tags OK, name blank).
    notes = list(pfd.notes or [])
    notes.append(
        f"Legend-only names + lexicon: named={named}, added_tags={added} (no LLM)."
    )
    return pfd.model_copy(update={"equipment": list(by_tag.values()), "notes": notes})


# Back-compat alias
def apply_legend_names(overview: Path, pfd: PfdExtraction) -> PfdExtraction:
    return apply_legend_extract(overview, pfd)

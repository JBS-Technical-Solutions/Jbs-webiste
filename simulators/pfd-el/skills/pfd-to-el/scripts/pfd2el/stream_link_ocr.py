"""Link stream diamonds + discover process tags via one fast OCR pass (no LLM).

Heavy tiled OCR was timing out website generates. This module downscales the
process band and runs a **single** RapidOCR/winocr pass for both tag discovery
and diamond proximity linking.
"""

from __future__ import annotations

import asyncio
import re
from pathlib import Path

from PIL import Image, ImageEnhance, ImageOps

from .extract_hmb_ocr import ocr_available
from .models import EquipmentItem, PfdExtraction
from .ocr_words import ocr_words
from .tags import equipment_family, parse_equipment_tag

_STREAM_RE = re.compile(r"^\d{3,4}$")
_TAG_WORD = re.compile(
    r"^([A-Z])-?([0-9OIL|]{2,6})([A-Z](?:/[A-Z])*)?$",
    re.I,
)

# Process-band OCR width — high enough for stream diamonds on dense PFDs.
_MAX_OCR_WIDTH = 3200


def _fix_digits(raw: str) -> str:
    return (
        raw.upper()
        .replace("O", "0")
        .replace("I", "1")
        .replace("L", "1")
        .replace("|", "1")
    )


def _norm_tag(text: str) -> str | None:
    raw = re.sub(r"[^A-Z0-9/-]", "", (text or "").strip().upper().replace(" ", ""))
    m = _TAG_WORD.fullmatch(raw)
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


def _symbol_xy(
    pts: list[tuple[float, float]], img_h: float
) -> tuple[float, float] | None:
    if not pts:
        return None
    body = [p for p in pts if p[1] >= img_h * 0.09]
    if not body:
        return None
    ordered = sorted(body, key=lambda p: p[1])
    gap = img_h * 0.08
    clusters: list[list[tuple[float, float]]] = [[ordered[0]]]
    for pt in ordered[1:]:
        if pt[1] - clusters[-1][-1][1] > gap:
            clusters.append([pt])
        else:
            clusters[-1].append(pt)
    chosen = clusters[-1]
    return (
        sum(p[0] for p in chosen) / len(chosen),
        sum(p[1] for p in chosen) / len(chosen),
    )


def _pick_closest(
    cands: list[tuple[float, str]],
    *,
    hmb_ids: set[str],
    max_n: int = 2,
    near_factor: float = 1.75,
) -> list[str]:
    if not cands:
        return []
    ordered = sorted(
        cands,
        key=lambda d_s: (d_s[0], 0 if (not hmb_ids or d_s[1] in hmb_ids) else 1),
    )
    nearest = ordered[0][0]
    cutoff = max(nearest * near_factor, nearest + 1e-6)
    seen: set[str] = set()
    out: list[str] = []
    for dist, sid in ordered:
        if dist > cutoff and len(out) >= 1:
            break
        if sid in seen:
            continue
        seen.add(sid)
        out.append(sid)
        if len(out) >= max_n:
            break
    return out


def _proximity_links(
    words: list[tuple[str, float, float, float, float]],
    equipment_tags: set[str],
    *,
    img_w: int,
    img_h: int,
    hmb_ids: set[str],
) -> dict[str, dict[str, list[str]]]:
    stream_y_min = img_h * 0.07
    y_max = img_h * 0.93

    tags: list[tuple[str, float, float]] = []
    streams: list[tuple[str, float, float]] = []
    for text, cx, cy, _w, _h in words:
        if cy > y_max:
            continue
        if cx > img_w * 0.70 and cy > img_h * 0.78:
            continue
        t = text.upper().replace(" ", "")
        tag = _norm_tag(t)
        if tag and tag in equipment_tags:
            tags.append((tag, cx, cy))
            continue
        if cy < stream_y_min:
            continue
        # Diamonds are often read as "419." or glued "419/420" — pull each 3–4 digit id.
        for match in re.finditer(r"\d{3,4}", t):
            sid = match.group(0)
            if not 100 <= int(sid) <= 9999:
                continue
            streams.append((str(int(sid)), cx, cy))

    grouped: dict[str, list[tuple[float, float]]] = {}
    for tag, cx, cy in tags:
        grouped.setdefault(tag, []).append((cx, cy))
    tag_pts: list[tuple[str, float, float]] = []
    for tag, pts in grouped.items():
        xy = _symbol_xy(pts, img_h)
        if xy is None:
            continue
        tag_pts.append((tag, xy[0], xy[1]))

    norm_streams: list[tuple[str, float, float]] = []
    for sid, cx, cy in streams:
        if not sid.isdigit():
            continue
        sid = str(int(sid))
        # Do NOT drop diamonds absent from HMB OCR — companion HMB tables often
        # mis-read headers, and a hard filter left late PFDs with 0 Cap/Duty links.
        # hmb_ids still bias proximity ranking in _pick_closest.
        if any(
            sid == ks and abs(cx - kx) < 40 and abs(cy - ky) < 40
            for ks, kx, ky in norm_streams
        ):
            continue
        norm_streams.append((sid, cx, cy))

    diag = (img_w**2 + img_h**2) ** 0.5
    # Slightly wider than 0.14 — sparse diamond OCR still needs a link for duty/dP.
    radius = 0.18 * diag
    owned: dict[str, dict[str, list[tuple[float, str]]]] = {}
    for sid, sx, sy in norm_streams:
        scored: list[tuple[float, str, float]] = []
        for tag, tx, ty in tag_pts:
            dist = ((sx - tx) ** 2 + (sy - ty) ** 2) ** 0.5
            if dist > radius:
                continue
            scored.append((dist, tag, tx))
        if not scored:
            continue
        scored.sort(key=lambda row: row[0])
        nearest = scored[0][0]
        kept = [row for row in scored if row[0] <= nearest + 30.0] or scored[:1]
        for dist, tag, tx in kept:
            side = "in" if sx <= tx else "out"
            owned.setdefault(tag, {"in": [], "out": []})[side].append((dist, sid))

    by_tag: dict[str, dict[str, list[str]]] = {}
    for tag, sides in owned.items():
        ins = _pick_closest(sides["in"], hmb_ids=hmb_ids, max_n=2, near_factor=1.25)
        outs = _pick_closest(sides["out"], hmb_ids=hmb_ids, max_n=2, near_factor=1.25)
        if not ins and not outs:
            continue
        if ins and not outs and len(ins) >= 2:
            outs = [ins[-1]]
            ins = ins[:1]
        elif outs and not ins and len(outs) >= 2:
            ins = [outs[0]]
            outs = outs[1:]
        n = min(len(ins), len(outs)) if ins and outs else 0
        by_tag[tag] = {
            "inlet_streams": ins,
            "outlet_streams": outs,
            "duty_inlet_streams": list(ins[:n]) if n else list(ins[:1]),
            "duty_outlet_streams": list(outs[:n]) if n else list(outs[:1]),
        }
    return by_tag


def _downscale(img: Image.Image, max_width: int = _MAX_OCR_WIDTH) -> tuple[Image.Image, float]:
    if img.width <= max_width:
        return img, 1.0
    scale = max_width / float(img.width)
    out = img.resize(
        (max_width, max(1, int(img.height * scale))),
        Image.Resampling.BILINEAR,
    )
    return out, scale


async def _ocr_process_band(overview: Path) -> tuple[list[tuple[str, float, float, float, float]], int, int]:
    """OCR process area (legend→HMB). Uses a tiled pass when diamonds are sparse."""
    from .ocr_words import ocr_words_tiled  # local — optional heavy path

    img = Image.open(overview)
    if img.mode != "RGB":
        img = img.convert("RGB")
    w, h = img.size
    # Include the lower flowsheet. Diamonds often sit below 74% of the page,
    # above the title block.
    band = img.crop((0, int(h * 0.05), w, int(h * 0.90)))
    small, scale = _downscale(band)
    # Light contrast only — avoid expensive 1.6× upscale tiles.
    prep = ImageOps.grayscale(small)
    prep = ImageEnhance.Contrast(prep).enhance(1.5).convert("RGB")
    words_raw = await ocr_words(prep)
    words: list[tuple[str, float, float, float, float]] = []
    y_off = h * 0.05

    def _map_word(text: str, x: float, y: float, ww: float, hh: float, *, sc: float) -> None:
        fx = (x / sc) if sc else float(x)
        fy = (y / sc) + y_off if sc else float(y) + y_off
        fw = (ww / sc) if sc else float(ww)
        fh = (hh / sc) if sc else float(hh)
        words.append((text, fx + fw / 2, fy + fh / 2, fw, fh))

    for text, x, y, ww, hh in words_raw:
        _map_word(text, x, y, ww, hh, sc=scale)

    n_streams = sum(
        1
        for text, *_rest in words
        if _STREAM_RE.match(text.upper().replace(" ", ""))
        and text.replace(" ", "").isdigit()
        and 100 <= int(text.replace(" ", "")) <= 9999
    )
    # Tiny diamond digits disappear on one downscaled pass. Tile whenever
    # the first pass did not see a real stream set.
    if n_streams < 8:
        try:
            tiled = await ocr_words_tiled(band, cols=3, rows=2, overlap=0.15)
            for text, x, y, ww, hh in tiled:
                _map_word(text, x, y, ww, hh, sc=1.0)
        except Exception:  # noqa: BLE001
            pass
    return words, w, h


def apply_overview_spatial_ocr(
    overview: Path,
    pfd: PfdExtraction,
    *,
    hmb_ids: set[str] | None = None,
    discover_tags: bool = True,
    link_streams: bool = True,
) -> PfdExtraction:
    """Discover process tags + link diamonds with a single OCR pass."""
    if not ocr_available() or not overview.exists():
        return pfd
    if not discover_tags and not link_streams:
        return pfd
    try:
        words, img_w, img_h = asyncio.run(_ocr_process_band(overview))
    except Exception:  # noqa: BLE001
        return pfd
    if not words:
        return pfd

    equipment = list(pfd.equipment)
    known = {eq.tag.upper() for eq in equipment}
    added = 0
    if discover_tags:
        for text, _cx, _cy, _w, _h in words:
            tag = _norm_tag(text)
            if not tag or tag in known:
                continue
            known.add(tag)
            added += 1
            equipment.append(
                EquipmentItem(
                    tag=tag,
                    name=None,
                    kind=_kind_for_tag(tag),
                    inlet_streams=[],
                    outlet_streams=[],
                    confidence=0.7,
                    notes="Tag from process-area OCR (name left blank)",
                )
            )

    draft = pfd.model_copy(update={"equipment": equipment})
    if not link_streams or not draft.equipment:
        notes = list(draft.notes or [])
        if added:
            notes.append(f"Process OCR added {added} tags (fast single-pass).")
        return draft.model_copy(update={"notes": notes}) if added else draft

    links = _proximity_links(
        words,
        {eq.tag.upper() for eq in draft.equipment},
        img_w=img_w,
        img_h=img_h,
        hmb_ids=hmb_ids or set(),
    )
    out_eq: list[EquipmentItem] = []
    linked = 0
    for eq in draft.equipment:
        link = links.get(eq.tag.upper())
        if not link:
            out_eq.append(eq)
            continue
        def _prefer(old: list[str], new: list[str]) -> list[str]:
            """Replace a link when the new diamonds actually exist on the HMB."""
            if not new:
                return list(old or [])
            if not old:
                return list(new)
            ids = hmb_ids or set()
            if ids and sum(s in ids for s in new) > sum(s in ids for s in old):
                return list(new)
            return list(old)

        ins = _prefer(list(eq.inlet_streams or []), link["inlet_streams"])
        outs = _prefer(list(eq.outlet_streams or []), link["outlet_streams"])
        replaced = ins != list(eq.inlet_streams or []) or outs != list(
            eq.outlet_streams or []
        )
        if link["inlet_streams"] or link["outlet_streams"]:
            linked += 1
        n_pair = min(len(ins), len(outs)) if ins and outs else 0
        duty_in = (
            list(ins[:n_pair] or ins[:1])
            if replaced
            else (eq.duty_inlet_streams or link.get("duty_inlet_streams") or ins)
        )
        duty_out = (
            list(outs[:n_pair] or outs[:1])
            if replaced
            else (eq.duty_outlet_streams or link.get("duty_outlet_streams") or outs)
        )
        out_eq.append(
            eq.model_copy(
                update={
                    "inlet_streams": ins,
                    "outlet_streams": outs,
                    "duty_inlet_streams": duty_in,
                    "duty_outlet_streams": duty_out,
                    "notes": ((eq.notes or "") + " | diamond OCR link").strip(" |"),
                    "confidence": max(eq.confidence, 0.8),
                }
            )
        )

    stream_ids = sorted(
        {
            *(draft.stream_ids or []),
            *(s for eq in out_eq for s in eq.inlet_streams + eq.outlet_streams),
        }
    )
    notes = list(draft.notes or [])
    notes.append(
        f"Fast spatial OCR: +{added} tags, linked {linked}/{len(out_eq)} (single pass, no LLM)."
    )
    return draft.model_copy(update={"equipment": out_eq, "stream_ids": stream_ids, "notes": notes})


def apply_stream_diamond_links(
    overview: Path,
    pfd: PfdExtraction,
    *,
    hmb_ids: set[str] | None = None,
) -> PfdExtraction:
    return apply_overview_spatial_ocr(
        overview, pfd, hmb_ids=hmb_ids, discover_tags=False, link_streams=True
    )


def discover_process_tags(overview: Path) -> list[str]:
    """Compatibility helper — prefer apply_overview_spatial_ocr in the pipeline."""
    if not ocr_available() or not overview.exists():
        return []
    try:
        words, _w, _h = asyncio.run(_ocr_process_band(overview))
    except Exception:  # noqa: BLE001
        return []
    found: list[str] = []
    seen: set[str] = set()
    for text, _cx, _cy, _ww, _hh in words:
        tag = _norm_tag(text)
        if not tag or tag in seen:
            continue
        seen.add(tag)
        found.append(tag)
    return found

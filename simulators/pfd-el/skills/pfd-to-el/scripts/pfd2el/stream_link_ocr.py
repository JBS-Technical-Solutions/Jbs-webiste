"""Link stream diamonds to equipment via OCR word boxes + proximity (no LLM).

Only attaches stream IDs that OCR actually sees. Prefer diamonds near the
equipment symbol (process area, not the top legend row).
"""

from __future__ import annotations

import asyncio
import re
from pathlib import Path

from PIL import Image

from .extract_hmb_ocr import ocr_available
from .models import EquipmentItem, PfdExtraction
from .ocr_words import ocr_words_tiled
from .tags import parse_equipment_tag

_STREAM_RE = re.compile(r"^\d{3,4}$")
_TAG_WORD = re.compile(
    r"^([A-Z])-?([0-9OIL|]{2,6})([A-Z](?:/[A-Z])*)?$",
    re.I,
)


def _fix_digits(raw: str) -> str:
    return (
        raw.upper()
        .replace("O", "0")
        .replace("I", "1")
        .replace("L", "1")
        .replace("|", "1")
    )


def _norm_tag(text: str) -> str | None:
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


def _symbol_xy(
    pts: list[tuple[float, float]], img_h: float
) -> tuple[float, float] | None:
    """Prefer the lower cluster (process symbol), not the legend row."""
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
        if cy >= stream_y_min and _STREAM_RE.match(t) and 100 <= int(t) <= 9999:
            streams.append((t.lstrip("0") if len(t) > 1 else t, cx, cy))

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
        if hmb_ids and sid not in hmb_ids:
            continue
        if any(
            sid == ks and abs(cx - kx) < 40 and abs(cy - ky) < 40
            for ks, kx, ky in norm_streams
        ):
            continue
        norm_streams.append((sid, cx, cy))

    diag = (img_w**2 + img_h**2) ** 0.5
    radius = 0.14 * diag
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


def apply_stream_diamond_links(
    overview: Path,
    pfd: PfdExtraction,
    *,
    hmb_ids: set[str] | None = None,
) -> PfdExtraction:
    """Fill inlet/outlet stream diamonds from OCR proximity (sync)."""
    if not ocr_available() or not overview.exists() or not pfd.equipment:
        return pfd
    try:
        img = Image.open(overview)
        words_raw = asyncio.run(ocr_words_tiled(img, cols=3, rows=2))
    except Exception:  # noqa: BLE001
        return pfd

    words = [
        (t, float(x + w / 2), float(y + h / 2), float(w), float(h))
        for t, x, y, w, h in words_raw
    ]
    tags = {eq.tag.upper() for eq in pfd.equipment}
    links = _proximity_links(
        words,
        tags,
        img_w=img.size[0],
        img_h=img.size[1],
        hmb_ids=hmb_ids or set(),
    )
    if not links:
        return pfd

    equipment: list[EquipmentItem] = []
    linked = 0
    for eq in pfd.equipment:
        link = links.get(eq.tag.upper())
        if not link:
            equipment.append(eq)
            continue
        # Prefer OCR diamonds when current lists are empty; keep prior if already set.
        ins = eq.inlet_streams or link["inlet_streams"]
        outs = eq.outlet_streams or link["outlet_streams"]
        if link["inlet_streams"] or link["outlet_streams"]:
            linked += 1
        equipment.append(
            eq.model_copy(
                update={
                    "inlet_streams": ins,
                    "outlet_streams": outs,
                    "duty_inlet_streams": eq.duty_inlet_streams
                    or link.get("duty_inlet_streams")
                    or ins,
                    "duty_outlet_streams": eq.duty_outlet_streams
                    or link.get("duty_outlet_streams")
                    or outs,
                    "notes": ((eq.notes or "") + " | diamond OCR link").strip(" |"),
                    "confidence": max(eq.confidence, 0.8),
                }
            )
        )

    stream_ids = sorted(
        {
            *(pfd.stream_ids or []),
            *(s for eq in equipment for s in eq.inlet_streams + eq.outlet_streams),
        }
    )
    notes = list(pfd.notes or [])
    notes.append(f"Stream-diamond OCR linked {linked}/{len(equipment)} equipment (no LLM).")
    return pfd.model_copy(update={"equipment": equipment, "stream_ids": stream_ids, "notes": notes})


def discover_process_tags(overview: Path) -> list[str]:
    """Find equipment tags drawn on the process area (not only the legend)."""
    if not ocr_available() or not overview.exists():
        return []
    try:
        img = Image.open(overview)
        w, h = img.size
        # Process area under legend, above HMB band
        band = img.crop((0, int(h * 0.10), w, int(h * 0.72)))
        words = asyncio.run(ocr_words_tiled(band, cols=3, rows=2))
    except Exception:  # noqa: BLE001
        return []
    found: list[str] = []
    seen: set[str] = set()
    for text, _x, _y, _w, _h in words:
        tag = _norm_tag(text)
        if not tag or tag in seen:
            continue
        seen.add(tag)
        found.append(tag)
    return found

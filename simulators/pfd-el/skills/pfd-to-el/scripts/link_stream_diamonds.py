#!/usr/bin/env python3
"""Link PFD stream diamonds to equipment using OCR word boxes + optional topology overlay.

Hard rules:
- Only attach stream IDs that OCR actually sees on the process area (not invented).
- Prefer diamonds **closely connected** to the equipment (nearest on nozzles /
  lines touching the symbol). Never prefer a distant / off-page diamond over a
  closer one on the same equipment.
- Overlay JSON (from vision) wins over proximity guesses.

Overlay path (optional)::
  work/extract/stream_topology.json
  {
    "pages": {
      "5": {
        "R-201": {"inlet_streams": ["105"], "outlet_streams": ["210"],
                  "duty_inlet_streams": ["105"], "duty_outlet_streams": ["210"]}
      }
    }
  }
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
from pathlib import Path

from PIL import Image, ImageEnhance, ImageOps
from winocr import recognize_pil

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))

from pfd2el.hmb_fill import enrich_hmb, hmb_fill_count  # noqa: E402
from pfd2el.models import EquipmentItem, HmbTable, PfdExtraction, StreamData  # noqa: E402
from pfd2el.tags import parse_equipment_tag  # noqa: E402

_TAG_RE = re.compile(r"\b([A-Z])-?(\d{2,6})([A-Z](?:/[A-Z])*)?\b")
_STREAM_RE = re.compile(r"^\d{3,4}$")


def _norm_tag(text: str) -> str | None:
    """Read a tag word. OCR often prints 1/0 as I/O (K-IOI is K-101)."""
    raw = text.upper().replace(" ", "").replace("—", "-").replace("–", "-")
    m = re.fullmatch(r"([A-Z])-?([0-9OIL|]+)([A-Z](?:/[A-Z])*)?", raw)
    if not m:
        return None
    digits = (
        m.group(2)
        .replace("O", "0")
        .replace("I", "1")
        .replace("L", "1")
        .replace("|", "1")
    )
    if not digits.isdigit() or not 2 <= len(digits) <= 6:
        return None
    tag = f"{m.group(1)}-{digits}{m.group(3) or ''}"
    if parse_equipment_tag(tag) is None:
        return None
    return tag


def _symbol_xy(
    pts: list[tuple[float, float]], img_h: float
) -> tuple[float, float] | None:
    """Position of the equipment symbol.

    The legend prints the same tag in the top row. Averaging that label with
    the symbol parks the tag in between and the nozzle diamonds attach to the
    neighbour. Use the lower cluster. A hit that only exists in the legend
    row is not a symbol.
    """
    if not pts:
        return None
    # Drop the legend row. What remains is the symbol, even when it sits high
    # on the sheet (M-104's tag is only just under the legend).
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


def _on_segment(
    sx: float,
    sy: float,
    ax: float,
    ay: float,
    bx: float,
    by: float,
    tol: float = 38.0,
) -> bool:
    """True when the diamond sits on the process line between two symbols."""
    dx, dy = bx - ax, by - ay
    length2 = dx * dx + dy * dy
    if length2 < 1.0:
        return False
    t = ((sx - ax) * dx + (sy - ay) * dy) / length2
    if t < 0.12 or t > 0.88:
        return False
    px = ax + t * dx
    py = ay + t * dy
    return ((sx - px) ** 2 + (sy - py) ** 2) ** 0.5 <= tol


def _callout_only_tags(
    words: list[tuple[str, float, float, float, float]],
) -> set[str]:
    """Tags that appear only as 'TO M-703' / 'FROM T-103', not as equipment."""
    hits: dict[str, list[tuple[float, float]]] = {}
    flags: list[tuple[float, float]] = []
    for text, cx, cy, _w, _h in words:
        raw = text.upper().replace(" ", "")
        tag = _norm_tag(raw)
        if tag:
            hits.setdefault(tag, []).append((cx, cy))
            continue
        if raw in {"TO", "FROM"}:
            flags.append((cx, cy))

    def _beside_callout(cx: float, cy: float) -> bool:
        return any(abs(cy - fy) <= 22 and 8 <= (cx - fx) <= 160 for fx, fy in flags)

    return {
        tag
        for tag, pts in hits.items()
        if pts and all(_beside_callout(cx, cy) for cx, cy in pts)
    }


async def _ocr_words(img: Image.Image) -> list[tuple[str, float, float, float, float]]:
    if img.mode != "RGB":
        img = img.convert("RGB")
    r = await recognize_pil(img, lang="en")
    out: list[tuple[str, float, float, float, float]] = []
    for line in r.lines:
        for word in line.words:
            rect = word.bounding_rect
            cx = float(rect.x) + float(rect.width) / 2.0
            cy = float(rect.y) + float(rect.height) / 2.0
            out.append((word.text or "", cx, cy, float(rect.width), float(rect.height)))
    return out


async def _ocr_contrast_tile(tile: Image.Image) -> list[tuple[str, float, float, float, float]]:
    """Read a tile with stronger contrast so digits inside diamonds are kept."""
    gray = ImageOps.grayscale(tile)
    gray = ImageEnhance.Contrast(gray).enhance(2.0).convert("RGB")
    scale = 1.5
    big = gray.resize(
        (max(1, int(gray.width * scale)), max(1, int(gray.height * scale))),
        Image.Resampling.LANCZOS,
    )
    words = await _ocr_words(big)
    return [
        (text, cx / scale, cy / scale, ww / scale, hh / scale)
        for text, cx, cy, ww, hh in words
    ]


async def _ocr_words_page(img: Image.Image) -> list[tuple[str, float, float, float, float]]:
    """Overlapping contrast tiles.

    A single full-page pass misses the small number inside a stream diamond.
    Tile coordinates are mapped back onto the page.
    """
    w, h = img.size
    cols, rows = 3, 2
    tw, th = w / cols, h / rows
    ox, oy = tw * 0.15, th * 0.15
    words: list[tuple[str, float, float, float, float]] = []
    for r_i in range(rows):
        for c_i in range(cols):
            x0 = max(0, int(c_i * tw - ox))
            y0 = max(0, int(r_i * th - oy))
            x1 = min(w, int((c_i + 1) * tw + ox))
            y1 = min(h, int((r_i + 1) * th + oy))
            for text, cx, cy, ww, hh in await _ocr_contrast_tile(img.crop((x0, y0, x1, y1))):
                words.append((text, cx + x0, cy + y0, ww, hh))
    return words


def _load_overlay(work: Path) -> dict[str, dict[str, dict]]:
    path = work / "extract" / "stream_topology.json"
    if not path.exists():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    pages = raw.get("pages") or raw
    return {str(k): v for k, v in pages.items()}


def _pick_closest(
    cands: list[tuple[float, str]],
    *,
    hmb_ids: set[str],
    max_n: int = 2,
    near_factor: float = 1.75,
) -> list[str]:
    """Keep only the closest stream IDs (distance primary; HMB presence is tie-break).

    A 2nd (or 3rd) candidate is kept only when it is nearly as close as the nearest
    (within ``near_factor`` × nearest distance) — avoids distant off-page diamonds.
    """
    if not cands:
        return []
    ordered = sorted(
        cands,
        key=lambda d_s: (d_s[0], 0 if (not hmb_ids or d_s[1] in hmb_ids) else 1),
    )
    nearest = ordered[0][0]
    # Absolute floor so tiny OCR jitter still allows a true dual-path HEX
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


def _corridor_ink(px, w: int, h: int, x0: float, y0: float, x1: float, y1: float) -> int:
    """Dark pixels along the segment from a diamond toward an equipment tag.

    A diamond drawn on a nozzle has a process line toward that equipment.
    A nearer tag with no line between them is not the owner.
    """
    dark = 0
    n = 28
    half = 12
    for i in range(n):
        t = (i + 0.5) / n
        x = int(x0 + (x1 - x0) * t)
        y = int(y0 + (y1 - y0) * t)
        for dy in range(-half, half + 1, 4):
            yy = y + dy
            if yy < 0 or yy >= h:
                continue
            for dx in range(-half, half + 1, 4):
                xx = x + dx
                if 0 <= xx < w and px[xx, yy] < 90:
                    dark += 1
    return dark


def _proximity_links(
    words: list[tuple[str, float, float, float, float]],
    equipment_tags: set[str],
    *,
    img_w: int,
    img_h: int,
    hmb_ids: set[str],
    img: Image.Image | None = None,
) -> dict[str, dict[str, list[str]]]:
    """Attach stream diamonds that are drawn on the line to that equipment.

    The tag label often sits away from the nozzle, so a tight circle around the
    tag leaves a real diamond unused and the design columns blank. A diamond is
    kept when it is within reach of the tag and a process line runs toward that
    tag. Left of the tag is treated as inlet, right as outlet.
    """
    # Stream diamonds on the upper process lines sit just under the legend.
    stream_y_min = img_h * 0.07
    y_max = img_h * 0.93

    tags: list[tuple[str, float, float]] = []
    streams: list[tuple[str, float, float]] = []
    for text, cx, cy, _w, _h in words:
        if cy > y_max:
            continue
        if cx > img_w * 0.70 and cy > img_h * 0.78:
            continue
        # Tags may be split "R" "-" "201" — also accept glued forms
        t = text.upper().replace(" ", "")
        tag = _norm_tag(t)
        if tag and tag in equipment_tags:
            tags.append((tag, cx, cy))
            continue
        if cy >= stream_y_min and _STREAM_RE.match(t) and 100 <= int(t) <= 9999:
            streams.append((t.lstrip("0") if len(t) > 1 else t, cx, cy))

    # One symbol position per tag. The legend label is not averaged in.
    grouped: dict[str, list[tuple[float, float]]] = {}
    for tag, cx, cy in tags:
        grouped.setdefault(tag, []).append((cx, cy))
    tag_pts: list[tuple[str, float, float]] = []
    for tag, pts in grouped.items():
        xy = _symbol_xy(pts, img_h)
        if xy is None:
            continue
        tag_pts.append((tag, xy[0], xy[1]))

    # One position per diamond. Drop a number that is not an HMB column.
    norm_streams: list[tuple[str, float, float]] = []
    for sid, cx, cy in streams:
        if not sid.isdigit():
            continue
        sid = str(int(sid))
        if hmb_ids and sid not in hmb_ids:
            continue
        if any(sid == ks and abs(cx - kx) < 40 and abs(cy - ky) < 40 for ks, kx, ky in norm_streams):
            continue
        norm_streams.append((sid, cx, cy))

    # Nozzle diamonds sit off the tag. A long screw's discharge is a little farther;
    # that extra reach is used only when nothing closer is on the diamond.
    diag = (img_w**2 + img_h**2) ** 0.5
    radius = 0.13 * diag
    extend = 0.16 * diag
    gray = img.convert("L") if img is not None else None
    px = gray.load() if gray is not None else None
    owned: dict[str, dict[str, list[tuple[float, str]]]] = {}
    for sid, sx, sy in norm_streams:
        scored: list[tuple[float, int, str, float, float]] = []
        for tag, tx, ty in tag_pts:
            dist = ((sx - tx) ** 2 + (sy - ty) ** 2) ** 0.5
            if dist > extend:
                continue
            ink = _corridor_ink(px, img_w, img_h, sx, sy, tx, ty) if px is not None else 1
            scored.append((dist, ink, tag, tx, ty))
        if not scored:
            continue
        close = [row for row in scored if row[0] <= radius]
        if close:
            scored = close
        scored.sort(key=lambda row: row[0])
        nearest = scored[0][0]
        nearest_ink = scored[0][1]
        # A clearly farther tag owns the diamond when the process line toward it
        # is darker (107 runs into M-104, not the nearer C-104 label). A tag
        # only a short step farther is left alone so a crossing line cannot
        # take the diamond.
        strong = [
            row
            for row in scored
            if row[0] >= nearest * 1.5
            and nearest_ink > 0
            and row[1] >= nearest_ink * 1.3
        ]
        if strong:
            kept = [max(strong, key=lambda row: row[1])]
        else:
            band_cut = max(nearest * 1.2, nearest + 45.0)
            band = [row for row in scored if row[0] <= band_cut]
            # Shared nozzle: the next tag is only a few pixels farther (203 between K-201 and H-201).
            kept = [row for row in band if row[0] <= nearest + 25.0] or band[:1]
        # A diamond drawn on the line that joins two symbols belongs to both ends.
        anchor = kept[0]
        have = {row[2] for row in kept}
        for row in scored:
            if row[2] in have:
                continue
            if _on_segment(sx, sy, anchor[3], anchor[4], row[3], row[4]):
                kept.append(row)
                have.add(row[2])
        for dist, _ink, tag, tx, _ty in kept:
            side = "in" if sx <= tx else "out"
            owned.setdefault(tag, {"in": [], "out": []})[side].append((dist, sid))

    by_tag: dict[str, dict[str, list[str]]] = {}
    for tag, sides in owned.items():
        near_in = sides["in"]
        near_out = sides["out"]
        ins = _pick_closest(near_in, hmb_ids=hmb_ids, max_n=2, near_factor=1.22)
        outs = _pick_closest(near_out, hmb_ids=hmb_ids, max_n=2, near_factor=1.22)
        if not ins and not outs:
            continue
        # Pair lengths when possible (single fluid path)
        if ins and not outs and len(ins) >= 2:
            outs = [ins[-1]]
            ins = ins[:1]
        elif outs and not ins and len(outs) >= 2:
            ins = [outs[0]]
            outs = outs[1:]
        # Index-align duty pairs to the closest streams only
        n = min(len(ins), len(outs)) if ins and outs else 0
        duty_in = list(ins[:n]) if n else list(ins[:1])
        duty_out = list(outs[:n]) if n else list(outs[:1])
        by_tag[tag] = {
            "inlet_streams": ins,
            "outlet_streams": outs,
            "duty_inlet_streams": duty_in,
            "duty_outlet_streams": duty_out,
        }
    return by_tag


def _normalize_close_link(link: dict[str, list[str]]) -> dict[str, list[str]]:
    """Canonical closely-connected link: duty_* index pairs drive Cap/Duty/dP/Op–Des.

    When duty pairs are recorded, keep inlet/outlet lists as the close streams
    (duty lists first, then any extra close nozzles). Never invent IDs.
    """
    ins = [str(v) for v in (link.get("inlet_streams") or []) if str(v).strip()]
    outs = [str(v) for v in (link.get("outlet_streams") or []) if str(v).strip()]
    din = [str(v) for v in (link.get("duty_inlet_streams") or []) if str(v).strip()]
    dout = [str(v) for v in (link.get("duty_outlet_streams") or []) if str(v).strip()]

    if din or dout:
        # Align unequal duty lists to the shorter side (one fluid path per index)
        n = min(len(din), len(dout)) if din and dout else 0
        if n:
            din, dout = din[:n], dout[:n]
        # Inlet/outlet = duty pairs + any remaining close nozzles (deduped, order kept)
        def _merge(primary: list[str], extra: list[str]) -> list[str]:
            seen: set[str] = set()
            out: list[str] = []
            for sid in primary + extra:
                if sid in seen:
                    continue
                seen.add(sid)
                out.append(sid)
            return out

        ins = _merge(din, ins)
        outs = _merge(dout, outs)
    elif ins and outs and len(ins) == len(outs):
        din, dout = list(ins), list(outs)
    elif ins or outs:
        # Single-sided or unequal without duty → first close pair only for calc
        din = list(ins[:1])
        dout = list(outs[:1])

    return {
        "inlet_streams": ins,
        "outlet_streams": outs,
        "duty_inlet_streams": din,
        "duty_outlet_streams": dout,
    }


def _apply_links(
    pfd: PfdExtraction,
    links: dict[str, dict[str, list[str]]],
    *,
    source: str,
) -> PfdExtraction:
    new_eq: list[EquipmentItem] = []
    all_sids: set[str] = set(pfd.stream_ids or [])
    known = {eq.tag.upper() for eq in pfd.equipment}
    added: list[EquipmentItem] = []
    for tag, link in links.items():
        if tag.upper() in known or parse_equipment_tag(tag) is None:
            continue
        # Legend OCR dropped this tag; topology / drawing still has it.
        known.add(tag.upper())
        added.append(
            EquipmentItem(
                tag=tag,
                name=None,
                inlet_streams=[],
                outlet_streams=[],
                confidence=0.7,
                notes="Legend OCR missed this tag; added before diamond link",
            )
        )
    for eq in list(pfd.equipment) + added:
        data = eq.model_dump()
        link = links.get(eq.tag)
        if link:
            norm = _normalize_close_link(link)
            for key in (
                "inlet_streams",
                "outlet_streams",
                "duty_inlet_streams",
                "duty_outlet_streams",
            ):
                # Always write normalized lists (may be empty → clears distant junk)
                vals = list(norm.get(key) or [])
                data[key] = vals
                all_sids.update(vals)
            note = (data.get("notes") or "").strip()
            marker = "diamonds linked ("
            if marker in note:
                note = note.split(marker)[0].rstrip("; ").strip()
            data["notes"] = (
                f"{note}; diamonds linked ({source}, closely connected)".strip("; ").strip()
            )
            data["confidence"] = max(float(data.get("confidence") or 0.7), 0.8)
        new_eq.append(EquipmentItem.model_validate(data))
    return pfd.model_copy(
        update={
            "equipment": new_eq,
            "stream_ids": sorted(all_sids, key=lambda s: int(s) if s.isdigit() else 0),
        }
    )


async def process_page(
    work: Path,
    page: int,
    overlay: dict[str, dict[str, dict]],
    *,
    use_proximity: bool,
) -> tuple[int, int]:
    key = f"page_{page:02d}"
    extract = work / "extract" / "pages" / key
    overview = work / "pages" / key / "overview.png"
    pfd_path = extract / "pfd_equipment.json"
    hmb_path = extract / "hmb_streams.json"
    if not pfd_path.exists():
        return 0, 0

    pfd = PfdExtraction.model_validate_json(pfd_path.read_text(encoding="utf-8"))
    if overview.exists():
        from extract_pfd_hmb_pairs import _recover_missed_legend_tags

        recovered = await _recover_missed_legend_tags(overview, list(pfd.equipment))
        if len(recovered) != len(pfd.equipment):
            added = [
                e.tag
                for e in recovered
                if e.tag.upper() not in {x.tag.upper() for x in pfd.equipment}
            ]
            print(f"  Page {page}: legend OCR recovered {', '.join(added)}")
            pfd = pfd.model_copy(update={"equipment": recovered})
    hmb = (
        HmbTable.model_validate_json(hmb_path.read_text(encoding="utf-8"))
        if hmb_path.exists()
        else HmbTable()
    )
    hmb_ids = set(hmb.streams.keys())
    tags = {e.tag for e in pfd.equipment}

    overlay_links = overlay.get(str(page)) or overlay.get(key) or {}
    # normalize overlay keys
    overlay_norm = {str(k).upper(): v for k, v in overlay_links.items()}

    prox: dict[str, dict[str, list[str]]] = {}
    if use_proximity and overview.exists() and tags:
        img = Image.open(overview).convert("RGB")
        words = await _ocr_words_page(img)
        drop = _callout_only_tags(words) & tags
        if drop:
            print(f"  Page {page}: off-page callout removed {', '.join(sorted(drop))}")
            tags = tags - drop
            pfd = pfd.model_copy(
                update={"equipment": [e for e in pfd.equipment if e.tag not in drop]}
            )
        prox = _proximity_links(
            words,
            tags,
            img_w=img.width,
            img_h=img.height,
            hmb_ids=hmb_ids,
            img=img,
        )

    # Merge: overlay wins
    merged: dict[str, dict[str, list[str]]] = dict(prox)
    for tag, link in overlay_norm.items():
        # match equipment tag ignoring case
        match = next((t for t in tags if t.upper() == tag.upper()), tag)
        merged[match] = {
            "inlet_streams": list(link.get("inlet_streams") or []),
            "outlet_streams": list(link.get("outlet_streams") or []),
            "duty_inlet_streams": list(
                link.get("duty_inlet_streams") or link.get("inlet_streams") or []
            ),
            "duty_outlet_streams": list(
                link.get("duty_outlet_streams") or link.get("outlet_streams") or []
            ),
        }

    source = "vision overlay" if overlay_norm else "OCR proximity"
    if overlay_norm and prox:
        source = "vision overlay + OCR proximity"
    pfd2 = _apply_links(pfd, merged, source=source)

    # Ensure HMB skeleton for linked streams
    for sid in pfd2.stream_ids or []:
        if sid not in hmb.streams:
            hmb.streams[sid] = StreamData(stream_id=sid)
    hmb, _msgs = enrich_hmb(pfd2, hmb)

    pfd_path.write_text(pfd2.model_dump_json(indent=2), encoding="utf-8")
    hmb_path.write_text(hmb.model_dump_json(indent=2), encoding="utf-8")

    linked = sum(1 for e in pfd2.equipment if e.inlet_streams or e.outlet_streams)
    return linked, hmb_fill_count(hmb)


async def run(work: Path, *, use_proximity: bool = True) -> int:
    work = Path(work)
    overlay = _load_overlay(work)
    pages = sorted(
        int(p.name.split("_")[1])
        for p in (work / "extract" / "pages").glob("page_*")
        if p.is_dir()
    )
    print(f"linking diamonds on {len(pages)} pages (proximity={use_proximity})")
    total_linked = 0
    for page in pages:
        linked, filled = await process_page(
            work, page, overlay, use_proximity=use_proximity
        )
        total_linked += linked
        print(f"  Page {page}: {linked} equipment with diamonds; HMB filled={filled}")
    print(f"total equipment-with-diamonds instances: {total_linked}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("work", type=Path)
    ap.add_argument("--no-proximity", action="store_true")
    return asyncio.run(run(ap.parse_args().work, use_proximity=not ap.parse_args().no_proximity))


if __name__ == "__main__":
    # parse once
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("work", type=Path)
    ap.add_argument("--no-proximity", action="store_true")
    args = ap.parse_args()
    raise SystemExit(asyncio.run(run(args.work, use_proximity=not args.no_proximity)))

"""Read text from a PDF text layer, with OCR fallback for scanned sheets."""

from __future__ import annotations

import hashlib
from pathlib import Path

from .tags import stitch_positional_items

POS_CACHE = "pos_v2"


def pdf_page_count(path: Path) -> int:
    import pymupdf

    doc = pymupdf.open(path)
    n = doc.page_count
    doc.close()
    return n


def extract_pdf_pages(path: Path, *, max_pages: int = 40, cache_dir: Path | None = None, force_ocr: bool = False) -> list[str]:
    import pymupdf

    doc = pymupdf.open(path)
    pages = min(doc.page_count, max_pages)
    texts = [(doc.load_page(i).get_text("text") or "") for i in range(pages)]
    doc.close()
    joined = "\n".join(texts)
    if len(joined.strip()) >= 80 and not force_ocr:
        return texts
    items = extract_pdf_items(path, max_pages=max_pages, cache_dir=cache_dir, force_ocr=True)
    return ["\n".join(str(item.get("t") or "") for item in page) for page in items]


def extract_pdf_text(path: Path, *, max_pages: int = 40, cache_dir: Path | None = None, force_ocr: bool = False) -> str:
    return "\n".join(extract_pdf_pages(path, max_pages=max_pages, cache_dir=cache_dir, force_ocr=force_ocr))


def extract_pdf_items(path: Path, *, max_pages: int = 40, cache_dir: Path | None = None, force_ocr: bool = False) -> list[list[dict]]:
    """Page text items with PDF-space boxes, from the text layer or tiled OCR."""
    import json
    import pymupdf

    doc = pymupdf.open(path)
    n = min(doc.page_count, max_pages)
    pages: list[list[dict]] = []
    text_chars = 0
    for i in range(n):
        page = doc.load_page(i)
        words = page.get_text("words") or []
        items = [{"t": w[4], "x0": w[0], "y0": w[1], "x1": w[2], "y1": w[3]} for w in words]
        text_chars += sum(len(str(w[4])) for w in words)
        pages.append(items)
    if text_chars >= 80 and not force_ocr:
        doc.close()
        return [stitch_positional_items(page) for page in pages]
    cache = None
    if cache_dir is not None:
        digest = hashlib.sha1(path.read_bytes()).hexdigest()[:16]
        cache = cache_dir / f"{path.stem}_{digest}_{n}.{POS_CACHE}.json"
        if cache.exists():
            try:
                cached = json.loads(cache.read_text(encoding="utf-8"))
                if isinstance(cached, list) and len(cached) == n:
                    doc.close()
                    return cached
            except Exception:
                pass
    try:
        from rapidocr_onnxruntime import RapidOCR
    except Exception:
        doc.close()
        return pages
    ocr = RapidOCR()
    pages = []
    for i in range(n):
        page = doc.load_page(i)
        items = _ocr_page_tiles(page, ocr)
        items = _refine_incomplete_tags(page, ocr, items)
        pages.append(stitch_positional_items(items))
    doc.close()
    if cache is not None:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(pages), encoding="utf-8")
    return pages


def _ocr_page_tiles(page, ocr) -> list[dict]:
    """Read a scanned sheet as overlapping tiles so small valve tags stay readable."""
    import pymupdf

    items: list[dict] = []
    items.extend(_ocr_clip(page, ocr, scale=2.5, clip=None))
    tile_w, tile_h, overlap = 250.0, 190.0, 42.0
    y = 0.0
    while y < page.rect.height - 1:
        x = 0.0
        while x < page.rect.width - 1:
            clip = pymupdf.Rect(x, y, min(x + tile_w, page.rect.width), min(y + tile_h, page.rect.height))
            items.extend(_ocr_clip(page, ocr, scale=4.0, clip=clip))
            if clip.x1 >= page.rect.width:
                break
            x += tile_w - overlap
        if clip.y1 >= page.rect.height:
            break
        y += tile_h - overlap
    return _dedupe_items(items)


def _ocr_clip(page, ocr, *, scale: float, clip) -> list[dict]:
    import numpy as np
    import pymupdf

    pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), clip=clip, alpha=False)
    if pix.width < 8 or pix.height < 8:
        return []
    img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
    if pix.n >= 3:
        gray = img[:, :, :3].mean(axis=2)
    else:
        gray = img
    if float((gray < 242).mean()) < 0.0025:
        return []
    result, _ = ocr(img[:, :, :3] if pix.n >= 3 else img)
    origin_x = float(clip.x0) if clip is not None else 0.0
    origin_y = float(clip.y0) if clip is not None else 0.0
    items = []
    for item in result or []:
        if not item or len(item) < 2:
            continue
        box, text = item[0], str(item[1]).strip()
        if not text:
            continue
        xs = [p[0] / scale + origin_x for p in box]
        ys = [p[1] / scale + origin_y for p in box]
        items.append({"t": text, "x0": min(xs), "y0": min(ys), "x1": max(xs), "y1": max(ys)})
    return items


def _refine_incomplete_tags(page, ocr, items: list[dict]) -> list[dict]:
    """Re-read small bubbles whose tag was only partly recovered."""
    import pymupdf
    from .tags import find_complete_tags

    priority: list[tuple[int, float, float]] = []
    for item in items:
        text = str(item.get("t") or "").strip().upper().replace(" ", "")
        complete = find_complete_tags(text)
        rank = 0
        if text in {"XV", "FV", "PV", "HV", "CK", "TV", "LV", "PSV", "PCV", "AV"} or text.startswith("K-") or text.startswith("-"):
            rank = 1
        elif text.isdigit() and len(text) == 5:
            rank = 2
        if complete or not rank:
            continue
        cx = (float(item["x0"]) + float(item["x1"])) / 2
        cy = (float(item["y0"]) + float(item["y1"])) / 2
        if any(abs(cx - x) < 10 and abs(cy - y) < 10 for _rank, x, y in priority):
            continue
        priority.append((rank, cx, cy))
    priority.sort()
    refined = list(items)
    for _rank, cx, cy in priority[:120]:
        clip = pymupdf.Rect(max(0, cx - 28), max(0, cy - 24), min(page.rect.width, cx + 28), min(page.rect.height, cy + 24))
        refined.extend(_ocr_clip(page, ocr, scale=6.0, clip=clip))
    return _dedupe_items(refined)


def _dedupe_items(items: list[dict]) -> list[dict]:
    kept: list[dict] = []
    for item in items:
        text = " ".join(str(item.get("t") or "").split()).upper()
        cx = (float(item["x0"]) + float(item["x1"])) / 2
        cy = (float(item["y0"]) + float(item["y1"])) / 2
        duplicate = False
        for prev in kept:
            prev_text = " ".join(str(prev.get("t") or "").split()).upper()
            if prev_text != text:
                continue
            px = (float(prev["x0"]) + float(prev["x1"])) / 2
            py = (float(prev["y0"]) + float(prev["y1"])) / 2
            if abs(px - cx) <= 8 and abs(py - cy) <= 8:
                duplicate = True
                break
        if not duplicate:
            kept.append(item)
    return kept


def _ocr_pdf_pages(path: Path, *, max_pages: int = 12) -> list[str]:
    return extract_pdf_pages(path, max_pages=max_pages, force_ocr=True)


def _ocr_pdf(path: Path, *, max_pages: int = 8) -> str:
    return "\n".join(_ocr_pdf_pages(path, max_pages=max_pages))

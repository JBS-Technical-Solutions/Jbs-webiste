"""Read text from a PDF text layer, with OCR fallback for scanned sheets."""

from __future__ import annotations

import hashlib
from pathlib import Path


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
    cached = _read_cache(path, cache_dir, pages)
    if cached is not None:
        return cached
    ocr_pages = _ocr_pdf_pages(path, max_pages=pages)
    _write_cache(path, cache_dir, ocr_pages)
    return ocr_pages


def extract_pdf_text(path: Path, *, max_pages: int = 40, cache_dir: Path | None = None, force_ocr: bool = False) -> str:
    return "\n".join(extract_pdf_pages(path, max_pages=max_pages, cache_dir=cache_dir, force_ocr=force_ocr))


def _cache_path(path: Path, cache_dir: Path | None, pages: int) -> Path | None:
    if cache_dir is None:
        return None
    digest = hashlib.sha1(path.read_bytes()).hexdigest()[:16]
    return cache_dir / f"{path.stem}_{digest}_{pages}.ocr.txt"


def _read_cache(path: Path, cache_dir: Path | None, pages: int) -> list[str] | None:
    cache = _cache_path(path, cache_dir, pages)
    if cache is None or not cache.exists():
        return None
    raw = cache.read_text(encoding="utf-8")
    parts = raw.split("\n\f\n")
    if len(parts) != pages:
        return None
    return parts


def _write_cache(path: Path, cache_dir: Path | None, pages: list[str]) -> None:
    cache = _cache_path(path, cache_dir, len(pages))
    if cache is None:
        return
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text("\n\f\n".join(pages), encoding="utf-8")


def _ocr_pdf_pages(path: Path, *, max_pages: int = 12) -> list[str]:
    try:
        import numpy as np
        import pymupdf
        from rapidocr_onnxruntime import RapidOCR
    except Exception:
        return [""] * max_pages
    ocr = RapidOCR()
    doc = pymupdf.open(path)
    pages: list[str] = []
    for i in range(min(doc.page_count, max_pages)):
        page = doc.load_page(i)
        pix = page.get_pixmap(matrix=pymupdf.Matrix(2, 2), alpha=False)
        img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
        result, _ = ocr(img)
        lines = [item[1] for item in result if item and len(item) > 1] if result else []
        pages.append("\n".join(lines))
    doc.close()
    return pages


def extract_pdf_items(path: Path, *, max_pages: int = 40, cache_dir: Path | None = None, force_ocr: bool = False) -> list[list[dict]]:
    """Page text items with PDF-space boxes, from the text layer or OCR."""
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
        return pages
    cache = None
    if cache_dir is not None:
        digest = hashlib.sha1(path.read_bytes()).hexdigest()[:16]
        cache = cache_dir / f"{path.stem}_{digest}_{n}.pos.json"
        if cache.exists():
            try:
                cached = json.loads(cache.read_text(encoding="utf-8"))
                if isinstance(cached, list) and len(cached) == n:
                    doc.close()
                    return cached
            except Exception:
                pass
    try:
        import numpy as np
        from rapidocr_onnxruntime import RapidOCR
    except Exception:
        doc.close()
        return pages
    ocr = RapidOCR()
    pages = []
    for i in range(n):
        page = doc.load_page(i)
        scale = 2.0
        pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
        img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
        result, _ = ocr(img)
        items = []
        for item in result or []:
            if not item or len(item) < 2:
                continue
            box, text = item[0], str(item[1])
            xs = [p[0] / scale for p in box]
            ys = [p[1] / scale for p in box]
            items.append({"t": text, "x0": min(xs), "y0": min(ys), "x1": max(xs), "y1": max(ys)})
        pages.append(items)
    doc.close()
    if cache is not None:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(pages), encoding="utf-8")
    return pages


def _ocr_pdf(path: Path, *, max_pages: int = 8) -> str:
    return "\n".join(_ocr_pdf_pages(path, max_pages=max_pages))

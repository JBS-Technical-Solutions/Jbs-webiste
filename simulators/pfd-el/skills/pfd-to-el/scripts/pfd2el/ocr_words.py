"""Shared OCR word boxes (winocr on Windows, RapidOCR on Linux) — no LLM."""

from __future__ import annotations

from PIL import Image, ImageEnhance, ImageOps

from .extract_hmb_ocr import _ocr_backend, _rapid_engine


async def ocr_words(img: Image.Image) -> list[tuple[str, int, int, int, int]]:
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
                if w > 0 and h > 0:
                    words.append((text, x, y, w, h))
        if words:
            return words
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


async def ocr_words_contrast(img: Image.Image, *, scale: float = 1.6) -> list[tuple[str, int, int, int, int]]:
    gray = ImageOps.grayscale(img)
    gray = ImageEnhance.Contrast(gray).enhance(2.0).convert("RGB")
    big = gray.resize(
        (max(1, int(gray.width * scale)), max(1, int(gray.height * scale))),
        Image.Resampling.LANCZOS,
    )
    words = await ocr_words(big)
    return [
        (t, int(x / scale), int(y / scale), max(1, int(w / scale)), max(1, int(h / scale)))
        for t, x, y, w, h in words
    ]


async def ocr_words_tiled(
    img: Image.Image,
    *,
    cols: int = 3,
    rows: int = 2,
    overlap: float = 0.12,
) -> list[tuple[str, int, int, int, int]]:
    """Overlapping tiles so small diamond digits / tags are not missed."""
    w, h = img.size
    tw, th = w / cols, h / rows
    ox, oy = tw * overlap, th * overlap
    out: list[tuple[str, int, int, int, int]] = []
    for r_i in range(rows):
        for c_i in range(cols):
            x0 = max(0, int(c_i * tw - ox))
            y0 = max(0, int(r_i * th - oy))
            x1 = min(w, int((c_i + 1) * tw + ox))
            y1 = min(h, int((r_i + 1) * th + oy))
            tile = img.crop((x0, y0, x1, y1))
            for text, x, y, ww, hh in await ocr_words_contrast(tile):
                out.append((text, x + x0, y + y0, ww, hh))
    return out

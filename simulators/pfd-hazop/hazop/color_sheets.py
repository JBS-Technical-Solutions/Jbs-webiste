"""Find coloured HAZOP node markings on P&ID sheets and prepare upright, readable sheets.

Engineers mark a HAZOP node by drawing over its lines with one colour. The marking can be a PDF
annotation, coloured vector line work, or part of a scanned image, so detection works on rendered
pixels. Only broad strokes count as a marking: thin coloured CAD lines and coloured text do not.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SHEET_W = 1224.0  # Upright sheets are scaled to this width so distances mean the same on every PDF.
MASK_SCALE = 2.0  # Mask pixels per sheet point.
MIN_STROKE_PT = 2.4
MIN_NODE_AREA_PT = 500.0
MIN_CHROMA = 55

HUE_NAMES = (
    (14, "Red"),
    (40, "Orange"),
    (70, "Yellow"),
    (165, "Green"),
    (200, "Cyan"),
    (255, "Blue"),
    (290, "Purple"),
    (342, "Pink"),
    (361, "Red"),
)


@dataclass
class Sheet:
    page: int  # Page number in the uploaded P&ID.
    index: int  # Page index in the upright copies, which hold marked sheets only.
    width: float
    height: float
    rotation: int = 0
    masks: dict[str, Any] = field(default_factory=dict)  # colour name -> bool array at MASK_SCALE


@dataclass
class ColorScan:
    clean_pdf: Path | None
    marked_pdf: Path | None
    sheets: list[Sheet]
    colors: dict[str, str]  # colour name -> hex

    @property
    def found(self) -> bool:
        return bool(self.colors)


def _render(page: Any, scale: float, annots: bool = True) -> Any:
    import numpy as np
    import pymupdf

    pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False, annots=annots, colorspace=pymupdf.csRGB)
    return np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3).copy()


def _chroma(img: Any) -> Any:
    return img.max(axis=2).astype("int16") - img.min(axis=2).astype("int16")


def _hue(img: Any) -> Any:
    import cv2

    return cv2.cvtColor(img, cv2.COLOR_RGB2HSV_FULL)[:, :, 0].astype("float32") * (360.0 / 255.0)


def hue_name(hue: float) -> str:
    for limit, name in HUE_NAMES:
        if hue < limit:
            return name
    return "Red"


def _broad(mask: Any, px_per_pt: float) -> Any:
    """Keep only strokes at least MIN_STROKE_PT wide, restored to their full shape."""
    import cv2
    import numpy as np

    raw = mask.astype(np.uint8)
    # Black line work under a marking splits it, so close those hairline gaps first.
    gap = max(3, int(round(1.6 * px_per_pt)) | 1)
    closed = cv2.morphologyEx(raw, cv2.MORPH_CLOSE, np.ones((gap, gap), np.uint8))
    k = max(2, int(round(MIN_STROKE_PT * px_per_pt)))
    core = cv2.morphologyEx(closed, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    grow = max(3, int(round(2.0 * px_per_pt)) | 1)
    return (cv2.dilate(core, np.ones((grow, grow), np.uint8)) & closed).astype(bool)


def _content_box(img: Any, scale: float) -> tuple[float, float, float, float]:
    """Drawing extent in page points, without the blank paper around it."""
    import numpy as np

    ink = img.min(axis=2) < 225
    rows = np.flatnonzero(ink.sum(axis=1) > 2)
    cols = np.flatnonzero(ink.sum(axis=0) > 2)
    h, w = ink.shape
    if not len(rows) or not len(cols):
        return 0.0, 0.0, w / scale, h / scale
    pad = 3.0
    return (
        max(0.0, cols[0] / scale - pad),
        max(0.0, rows[0] / scale - pad),
        min(w / scale, cols[-1] / scale + pad),
        min(h / scale, rows[-1] / scale + pad),
    )


def _text_rotation(page: Any, img_scale: float = 2.0) -> int:
    """Clockwise turn (0, 90, 180, 270) that makes the sheet text read left to right."""
    import collections

    votes: collections.Counter = collections.Counter()
    for block in page.get_text("dict").get("blocks") or []:
        for line in block.get("lines") or []:
            dx, dy = line.get("dir") or (1, 0)
            size = sum(len(s.get("text") or "") for s in line.get("spans") or [])
            turn = 0 if dx > 0.7 else 180 if dx < -0.7 else 90 if dy < -0.7 else 270
            votes[turn] += size
    if sum(votes.values()) >= 80:
        return votes.most_common(1)[0][0]
    try:
        import numpy as np
        from rapidocr_onnxruntime import RapidOCR
    except Exception:
        return 0
    img = _render(page, img_scale, annots=False)
    ocr = RapidOCR()
    # Attribute names differ between rapidocr-onnxruntime 1.2 and 1.3+.
    detect = getattr(ocr, "text_det", None) or getattr(ocr, "text_detector", None)
    recognise = getattr(ocr, "text_rec", None) or getattr(ocr, "text_recognizer", None)
    if detect is None or recognise is None:
        return 0
    boxes = detect(img)[0]
    tall: list[tuple[int, int, int, int]] = []
    tall_len = wide_len = 0.0
    for box in boxes if boxes is not None else []:
        xs, ys = [p[0] for p in box], [p[1] for p in box]
        w, h = max(xs) - min(xs), max(ys) - min(ys)
        if h > 2.2 * w:
            tall_len += h
            tall.append((int(min(xs)), int(min(ys)), int(max(xs)) + 1, int(max(ys)) + 1))
        elif w > 2.2 * h:
            wide_len += w
    if tall_len <= wide_len:
        return 0
    # Read the longest labels both ways and keep the turn that gives confident text.
    tall.sort(key=lambda b: b[3] - b[1], reverse=True)
    score = {90: 0.0, 270: 0.0}
    for x0, y0, x1, y1 in tall[:16]:
        crop = img[max(0, y0 - 2) : y1 + 2, max(0, x0 - 2) : x1 + 2]
        for turn, k in ((90, 3), (270, 1)):
            read = recognise([np.ascontiguousarray(np.rot90(crop, k))])[0]
            for item in read or []:
                score[turn] += float(item[1]) * len(str(item[0]))
    return max(score, key=lambda t: score[t])


def _dominant_colors(counts: Any) -> list[tuple[float, float]]:
    """(hue centre, pixel share) for each separate marking colour in a 360-bin hue histogram."""
    import numpy as np

    left = counts.astype("float64").copy()
    total = left.sum()
    out: list[tuple[float, float]] = []
    while total > 0:
        smooth = sum(np.roll(left, s) for s in range(-6, 7))
        centre = int(smooth.argmax())
        window = [(centre + s) % 360 for s in range(-16, 17)]
        weight = left[window].sum()
        if weight / total < 0.004 or len(out) >= 14:
            break
        out.append((float(centre), float(weight)))
        left[window] = 0
    return out


def scan_color_nodes(pdf_path: Path, work: Path) -> ColorScan:
    """Detect node colours. When found, also write an upright copy of the P&ID without the markings."""
    import numpy as np
    import pymupdf

    doc = pymupdf.open(pdf_path)
    probe_scale: dict[int, float] = {}
    hist = np.zeros(360)
    colored: list[int] = []
    for i, page in enumerate(doc):
        scale = SHEET_W * MASK_SCALE / max(page.rect.width, page.rect.height)
        probe_scale[i] = scale
        img = _render(page, scale)
        mask = (_chroma(img) >= MIN_CHROMA)
        if not mask.any():
            continue
        x0, y0, x1, y1 = _content_box(img, scale)
        # Real sheet scale: the drawing can fill only part of the paper.
        px_per_pt = max(x1 - x0, y1 - y0) * scale / SHEET_W
        broad = _broad(mask, px_per_pt)
        if broad.sum() / (px_per_pt**2) < MIN_NODE_AREA_PT / 2:
            continue
        strong = broad & mask
        hist += np.bincount(_hue(img)[strong].astype(int) % 360, minlength=360)
        colored.append(i)
    if not colored:
        doc.close()
        return ColorScan(None, None, [], {})
    centres = _dominant_colors(hist)

    # Upright copy: every sheet cropped to its frame, turned, and scaled to the same width.
    marked = pymupdf.open()
    clean = pymupdf.open()
    plain = pymupdf.open(pdf_path)  # show_pdf_page leaves annotations out, so this copy is unmarked.
    baked = pymupdf.open(pdf_path)
    baked.bake()
    turns: dict[tuple[int, int], int] = {}
    plan: dict[int, tuple[int, Any]] = {}
    for i in colored:
        page = plain[i]
        size = (int(page.rect.width), int(page.rect.height))
        if size not in turns:
            turns[size] = _text_rotation(page)
        x0, y0, x1, y1 = _content_box(_render(page, 1.0, annots=False), 1.0)
        plan[i] = (turns[size], pymupdf.Rect(x0, y0, x1, y1))
    sheets: list[Sheet] = []
    for index, i in enumerate(colored):
        turn, clip = plan[i]
        w, h = (clip.height, clip.width) if turn in (90, 270) else (clip.width, clip.height)
        height = SHEET_W * h / max(w, 1)
        for source, target in ((baked, marked), (plain, clean)):
            dest = target.new_page(width=SHEET_W, height=height)
            # show_pdf_page turns anticlockwise for positive angles.
            dest.show_pdf_page(dest.rect, source, i, clip=clip, rotate=-turn)
        sheets.append(Sheet(page=i + 1, index=index, width=SHEET_W, height=height, rotation=turn))

    area: dict[str, float] = {}
    rgb: dict[str, Any] = {}
    names = _color_names([c for c, _ in centres])
    for sheet in sheets:
        source = doc[sheet.page - 1]
        img = _render(marked[sheet.index], MASK_SCALE)
        mask = _chroma(img) >= MIN_CHROMA
        broad = _broad(mask, MASK_SCALE)
        hue = _hue(img)
        for (centre, _share), name in zip(centres, names):
            near = np.abs((hue - centre + 180) % 360 - 180) <= 16
            own = _broad(mask & near, MASK_SCALE) & broad
            pts = own.sum() / MASK_SCALE**2
            if pts < 60:
                continue
            sheet.masks[name] = own
            area[name] = area.get(name, 0.0) + pts
            rgb.setdefault(name, []).append(np.median(img[own & mask & near], axis=0))
        if source.get_images() and not source.get_drawings():
            _whiten(clean, sheet)
    colors = {}
    for name, pts in area.items():
        if pts < MIN_NODE_AREA_PT:
            for sheet in sheets:
                sheet.masks.pop(name, None)
            continue
        r, g, b = (int(v) for v in np.median(rgb[name], axis=0))
        colors[name] = f"#{r:02X}{g:02X}{b:02X}"
    clean_path = work / f"{pdf_path.stem}_upright.pdf"
    clean_path.parent.mkdir(parents=True, exist_ok=True)
    clean.save(clean_path, garbage=3, deflate=True)
    marked_path = work / f"{pdf_path.stem}_marked.pdf"
    marked.save(marked_path, garbage=3, deflate=True)
    for d in (doc, marked, clean, plain, baked):
        d.close()
    if not colors:
        return ColorScan(None, None, [], {})
    return ColorScan(clean_path, marked_path, [s for s in sheets if s.masks], colors)


def _color_names(centres: list[float]) -> list[str]:
    names: list[str] = []
    for c in centres:
        base = hue_name(c)
        name, n = base, 2
        while name in names:
            name = f"{base} {n}"
            n += 1
        names.append(name)
    return names


def _whiten(clean: Any, sheet: Sheet) -> None:
    """On scanned sheets, turn the marking white so the text under it can be read."""
    import numpy as np
    import pymupdf
    from io import BytesIO
    from PIL import Image

    scale = 4.0
    index = sheet.index
    img = _render(clean[index], scale)
    bright = (_chroma(img) >= 40) & (img.max(axis=2) > 140)
    img[bright] = 255
    buf = BytesIO()
    Image.fromarray(np.ascontiguousarray(img)).save(buf, format="JPEG", quality=92)
    clean.delete_page(index)
    fresh = clean.new_page(pno=index, width=sheet.width, height=sheet.height)
    fresh.insert_image(pymupdf.Rect(0, 0, sheet.width, sheet.height), stream=buf.getvalue())

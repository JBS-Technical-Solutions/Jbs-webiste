"""Read on-sheet HMB from rendered PFD images via Windows OCR (winocr).

Primary goal: capture Standard vapor volume flow (L/min) so capacity can
convert to MMSCFD. Also fills T/P/mass/density/enthalpy when OCR is clear.

Hardening vs digit confusion (3 ↔ 5 ↔ 8):
- Multi-pass preprocess + OCR consensus
- Letter→digit normalize, then digit-confusion repair scored vs mass/MW / bounds
"""

from __future__ import annotations

import asyncio
import re
from pathlib import Path
from typing import Optional

from PIL import Image, ImageEnhance, ImageFilter, ImageOps

from .hmb_ocr_repair import (
    BOUNDS_L_MIN,
    BOUNDS_P_BARG,
    BOUNDS_T_C,
    consensus_number,
    normalize_ocr_number_token,
    repair_l_min,
    repair_pressure_barg,
    repair_stream_numeric_fields,
    repair_temperature_C,
)
from .models import HmbTable, StreamData
from .units import mmscfd_from_std_vapor_l_min

_NUM = re.compile(r"[-+]?(?:\d+(?:[.,]\d+)?|\d*[OoIlSsBbZzGg]\d*(?:[.,]\d+)?)")


def _ocr_backend() -> str | None:
    """Prefer Windows OCR locally; RapidOCR on Linux/server."""
    try:
        import winocr  # noqa: F401

        return "winocr"
    except Exception:
        pass
    try:
        from rapidocr_onnxruntime import RapidOCR  # noqa: F401

        return "rapidocr"
    except Exception:
        return None


def ocr_available() -> bool:
    return _ocr_backend() is not None


_RAPID: object | None = None


def _rapid_engine():
    global _RAPID
    if _RAPID is None:
        from rapidocr_onnxruntime import RapidOCR

        _RAPID = RapidOCR()
    return _RAPID


async def _ocr_text(img: Image.Image) -> str:
    backend = _ocr_backend()
    if backend == "winocr":
        from winocr import recognize_pil

        # winocr prefers RGB
        if img.mode != "RGB":
            img = img.convert("RGB")
        result = await recognize_pil(img, lang="en")
        return (result.text or "").replace("\n", " ")

    if backend == "rapidocr":
        import numpy as np

        rgb = img.convert("RGB") if img.mode != "RGB" else img
        result, _ = _rapid_engine()(np.asarray(rgb))
        if not result:
            return ""
        return " ".join(str(item[1]) for item in result if len(item) > 1).replace("\n", " ")

    raise RuntimeError("No OCR backend available (winocr or rapidocr-onnxruntime)")


def _prep(img: Image.Image, scale: int = 3, *, mode: str = "sharp") -> Image.Image:
    """Prep variants — different modes reduce 3/5/8 OCR swaps on dense tables."""
    g = ImageOps.autocontrast(img.convert("L"))
    if mode == "sharp":
        g = ImageEnhance.Sharpness(g).enhance(2.2)
        g = ImageEnhance.Contrast(g).enhance(1.4)
    elif mode == "binary":
        g = ImageEnhance.Contrast(g).enhance(2.0)
        g = g.point(lambda p: 255 if p > 160 else 0)
    elif mode == "soft":
        g = g.filter(ImageFilter.MedianFilter(size=3))
        g = ImageEnhance.Contrast(g).enhance(1.6)
    elif mode == "invert":
        g = ImageOps.invert(g)
        g = ImageEnhance.Contrast(g).enhance(1.5)
    g = g.resize((g.width * scale, g.height * scale), resample=Image.Resampling.LANCZOS)
    return g.convert("RGB")


def _prep_variants(img: Image.Image) -> list[Image.Image]:
    return [
        _prep(img, scale=3, mode="sharp"),
        _prep(img, scale=4, mode="binary"),
        _prep(img, scale=3, mode="soft"),
        _prep(img, scale=3, mode="invert"),
    ]


async def _ocr_text_multipass(img: Image.Image) -> list[str]:
    texts: list[str] = []
    for prepared in _prep_variants(img):
        try:
            texts.append(await _ocr_text(prepared))
        except Exception:
            continue
    return texts


def _parse_numbers(text: str) -> list[float]:
    out: list[float] = []
    for m in _NUM.finditer(text.replace(",", ".")):
        raw = normalize_ocr_number_token(m.group(0))
        try:
            out.append(float(raw))
        except ValueError:
            continue
    return out


def _parse_numbers_consensus(texts: list[str], *, bounds=BOUNDS_L_MIN) -> list[float]:
    """Align multi-pass OCR number lists by index and consensus each column."""
    parsed = [_parse_numbers(t) for t in texts if t]
    if not parsed:
        return []
    max_len = max(len(p) for p in parsed)
    out: list[float] = []
    for i in range(max_len):
        col = [p[i] for p in parsed if i < len(p)]
        # Also expand each reading with digit-repair then consensus
        repaired_col: list[float] = []
        for v in col:
            fixed, _ = repair_l_min(v) if bounds is BOUNDS_L_MIN else (v, "")
            if bounds is BOUNDS_T_C:
                fixed, _ = repair_temperature_C(v)
            elif bounds is BOUNDS_P_BARG:
                fixed, _ = repair_pressure_barg(v)
            repaired_col.append(fixed)
        chosen = consensus_number(repaired_col, bounds=bounds)
        if chosen is not None:
            out.append(chosen)
    return out


def _fix_l_min(raw: float, mass_kg_hr: Optional[float], mw: Optional[float]) -> float:
    """Fix OCR missing decimals + 3/5/8 swaps using mass+MW as a hint only.

    Never replace a printed HMB Standard vapor volume with ideal-gas L/min.
    Capacity must follow the sheet value (e.g. stream 217 = 8957.3 L/min).
    """
    fixed, _ = repair_l_min(raw, mass_kg_hr=mass_kg_hr, mw=mw)
    return fixed


def _fix_temperature(raw: float) -> float:
    fixed, _ = repair_temperature_C(raw)
    return fixed


def _fix_pressure(raw: float) -> float:
    fixed, _ = repair_pressure_barg(raw)
    return fixed


def _hmb_table_crop(overview: Image.Image) -> Image.Image:
    w, h = overview.size
    # Lower sheet band where HMB sits on most PFDs (incl. reformer sheet)
    return overview.crop((int(w * 0.02), int(h * 0.74), int(w * 0.72), int(h * 0.97)))


async def _read_stream_headers(table: Image.Image) -> list[str]:
    tw, th = table.size
    crop = table.crop((0, 0, tw, max(8, int(th * 0.08))))
    texts = await _ocr_text_multipass(crop)
    # Prefer 3-digit stream numbers in 100-999 range; vote across passes
    vote: dict[str, int] = {}
    order: list[str] = []
    for text in texts:
        for n in _parse_numbers(text):
            iv = int(round(n))
            if 100 <= iv <= 999:
                sid = str(iv)
                if sid not in vote:
                    order.append(sid)
                vote[sid] = vote.get(sid, 0) + 1
    # Keep ids seen in ≥2 passes when we have enough passes; else keep all
    min_votes = 2 if len(texts) >= 3 else 1
    out = [s for s in order if vote.get(s, 0) >= min_votes]
    return out or order


def _filter_vapor_row_numbers(nums: list[float]) -> list[float]:
    """Drop row-label / footnote integers (1..15) that OCR inserts between cells."""
    out: list[float] = []
    for v in nums:
        # Footnotes and "12 Standard vapor..." row index
        if float(v).is_integer() and 1 <= int(v) <= 15:
            continue
        if v < 20:
            continue
        fixed, _ = repair_l_min(float(v))
        out.append(fixed)
    return out


async def _read_std_vapor_row(table: Image.Image) -> list[float]:
    tw, th = table.size
    # Try a few bottom bands — table footer crop varies by PDF render scale
    best: list[float] = []
    for y0f in (0.86, 0.88, 0.90, 0.92):
        strip = table.crop((0, int(th * y0f), tw, th))
        texts = await _ocr_text_multipass(strip)
        # Consensus across prep modes, then filter footnotes
        vals = _filter_vapor_row_numbers(
            _parse_numbers_consensus(texts, bounds=BOUNDS_L_MIN)
        )
        if not vals:
            # Fallback: union of all passes
            merged: list[float] = []
            for t in texts:
                merged.extend(_filter_vapor_row_numbers(_parse_numbers(t)))
            vals = merged
        if len(vals) > len(best):
            best = vals
    return best


def repair_hmb_ocr_values(hmb: HmbTable, *, reference: HmbTable | None = None) -> HmbTable:
    """Apply 3/5/8 digit-confusion repair across all numeric HMB fields."""
    notes: list[str] = list(hmb.notes or [])
    ref_streams = reference.streams if reference is not None else {}
    for sid, s in list(hmb.streams.items()):
        data = s.model_dump()
        ref = ref_streams[sid].model_dump() if sid in ref_streams else None
        fixed, repair_notes = repair_stream_numeric_fields(data, reference=ref)
        if repair_notes:
            notes.extend(repair_notes)
        if fixed.get("std_vapor_volume_l_min") is not None:
            fixed["std_gas_flow_mmscfd"] = mmscfd_from_std_vapor_l_min(
                float(fixed["std_vapor_volume_l_min"])
            )
        hmb.streams[sid] = StreamData.model_validate(fixed)
    hmb.notes = notes
    return hmb


def snap_std_vapor_using_mass(hmb: HmbTable) -> HmbTable:
    """Decade-fix OCR L/min + digit repair; derive from mass+MW only if missing.

    Never invent Standard vapor volume for liquids (CW / vapour fraction < 0.5);
    those use m3/h from printed mass/density, or stay blank if mass is not on HMB.
    """
    hmb = repair_hmb_ocr_values(hmb)
    for sid, s in list(hmb.streams.items()):
        # Liquids: do not fabricate L/min (was producing fake ~10k L/min on stream 230)
        if s.vapour_fraction is not None and s.vapour_fraction < 0.5:
            if s.std_vapor_volume_l_min is not None or s.std_gas_flow_mmscfd is not None:
                data = s.model_dump()
                data["std_vapor_volume_l_min"] = None
                data["std_gas_flow_mmscfd"] = None
                hmb.streams[sid] = StreamData.model_validate(data)
            continue
        if s.mass_density_kg_m3 is not None and s.mass_density_kg_m3 >= 50.0:
            continue
        mw = (s.extras or {}).get("average_MW")
        mw_f = float(mw) if mw is not None else None
        data = s.model_dump()
        if s.std_vapor_volume_l_min is not None:
            fixed = _fix_l_min(float(s.std_vapor_volume_l_min), s.mass_flow_kg_hr, mw_f)
        elif s.mass_flow_kg_hr and mw_f and mw_f > 0:
            # Last resort only — printed Standard vapor volume is preferred for capacity
            fixed = (s.mass_flow_kg_hr / mw_f) * 22.414 * (1000.0 / 60.0)
        else:
            continue
        data["std_vapor_volume_l_min"] = fixed
        data["std_gas_flow_mmscfd"] = mmscfd_from_std_vapor_l_min(fixed)
        hmb.streams[sid] = StreamData.model_validate(data)
    return hmb


async def extract_hmb_from_overview(overview_png: Path) -> HmbTable:
    """OCR Standard vapor volume flow row; assign to sequential stream numbers."""
    overview = Image.open(overview_png)
    table = _hmb_table_crop(overview)
    headers = await _read_stream_headers(table)
    std_vals = await _read_std_vapor_row(table)

    streams: dict[str, StreamData] = {}

    # Align by index from first stream header (typical: 200, 201, 202…)
    start = 200
    if headers:
        try:
            start = int(headers[0])
        except ValueError:
            start = 200

    # Prefer sequential ids — header OCR often inserts/drops numbers
    for i, raw in enumerate(std_vals):
        sid = str(start + i)
        fixed, _ = repair_l_min(float(raw))
        streams[sid] = StreamData(
            stream_id=sid,
            std_vapor_volume_l_min=fixed,
            std_gas_flow_mmscfd=mmscfd_from_std_vapor_l_min(fixed),
        )

    return HmbTable(
        unit_system="SI as printed on PFD (C, barg, kg/hr, L/min std vapor)",
        streams=streams,
        notes=[
            f"HMB Standard vapor volume flow (L/min) read via {_ocr_backend() or 'OCR'} from rendered PFD.",
            "Multi-pass OCR + 3/5/8 digit-confusion repair; decimals snapped using mass/MW when available.",
            "Capacity converts L/min -> MMSCFD.",
        ],
    )


def extract_hmb_ocr(overview_png: Path) -> HmbTable:
    if not ocr_available():
        raise RuntimeError(
            "No OCR backend — install winocr (Windows) or rapidocr-onnxruntime (Linux)"
        )
    return asyncio.run(extract_hmb_from_overview(Path(overview_png)))


def ocr_image_to_text(image_path: Path, *, max_width: int = 2200) -> str:
    """OCR a rendered PFD overview to plain text (for tag/legend recovery)."""
    if not ocr_available():
        return ""
    path = Path(image_path)
    if not path.exists():
        return ""
    img = Image.open(path)
    if img.width > max_width:
        ratio = max_width / float(img.width)
        img = img.resize((max_width, max(1, int(img.height * ratio))))
    return asyncio.run(_ocr_text(img))


def find_overview(work: Path) -> Path | None:
    candidates = [
        work / "pages" / "page_01" / "overview.png",
        work / "pages" / "page_01" / "overview.jpg",
        work / "pages" / "overview.png",
        work / "pages" / "overview.jpg",
    ]
    for c in candidates:
        if c.exists():
            return c
    if (work / "pages").exists():
        pages: list[Path] = []
        for pat in ("page_*/overview.png", "page_*/overview.jpg", "page_*/overview.jpeg"):
            pages.extend(sorted((work / "pages").glob(pat)))
        if pages:
            return pages[0]
    return None


def find_all_overviews(work: Path) -> list[tuple[int, Path]]:
    """Return (1-based page, overview.png|jpg) for every rendered page, sorted."""
    work = Path(work)
    pages_root = work / "pages"
    found: dict[int, Path] = {}
    if pages_root.exists():
        for pat in ("page_*/overview.png", "page_*/overview.jpg", "page_*/overview.jpeg"):
            for overview in sorted(pages_root.glob(pat)):
                m = re.search(r"page_(\d+)", overview.parent.name)
                if m:
                    p = int(m.group(1))
                    # Prefer png if both exist (first pattern wins)
                    found.setdefault(p, overview)
    if found:
        return sorted(found.items(), key=lambda t: t[0])
    single = find_overview(work)
    return [(1, single)] if single else []

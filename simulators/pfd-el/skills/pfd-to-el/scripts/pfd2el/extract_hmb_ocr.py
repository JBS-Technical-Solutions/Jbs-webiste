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
_STREAM_HDR = re.compile(r"^\d{3,4}$")
_MAX_HMB_WIDTH = 2800

# Left-label → StreamData field (US + SI HMB layouts)
_ROW_FIELDS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"vapou?r\s*frac|vapor\s*frac", re.I), "vapour_fraction"),
    (re.compile(r"temperature.*\bF\b|temp.*\(F\)|°\s*F", re.I), "temperature_F"),
    (re.compile(r"temperature.*\bC\b|temp.*\(C\)|°\s*C", re.I), "temperature_C"),
    (re.compile(r"temperature", re.I), "temperature_C"),
    (re.compile(r"pressure.*psia|psia", re.I), "pressure_psia"),
    (re.compile(r"pressure.*psig|psig", re.I), "pressure_psig"),
    (re.compile(r"pressure.*bar[g]?|barg", re.I), "pressure_barg"),
    (re.compile(r"pressure", re.I), "pressure_barg"),
    (re.compile(r"mass\s*flow.*lb|lb\s*/\s*h|lb/hr", re.I), "mass_flow_lb_hr"),
    (re.compile(r"mass\s*flow.*kg|kg\s*/\s*h|kg/hr", re.I), "mass_flow_kg_hr"),
    (re.compile(r"mass\s*flow", re.I), "mass_flow_kg_hr"),
    (re.compile(r"mass\s*dens.*lb|lb\s*/\s*ft", re.I), "mass_density_lb_ft3"),
    (re.compile(r"mass\s*dens|density.*kg", re.I), "mass_density_kg_m3"),
    (re.compile(r"enthalpy.*btu|mmbtu|btu\s*/\s*h", re.I), "enthalpy_Btu_hr"),
    (re.compile(r"enthalpy.*k\s*w|enthalpy.*kw|\(kw\)", re.I), "enthalpy_kW"),
    (re.compile(r"enthalpy", re.I), "enthalpy_kW"),
    (re.compile(r"standard\s*vapor|std\.?\s*vapor|std\s*vol", re.I), "std_vapor_volume_l_min"),
    (re.compile(r"volumetric\s*flow|volume\s*flow.*m", re.I), "volumetric_flow_m3_hr"),
    (re.compile(r"molar\s*flow.*lbmol|lbmol", re.I), "molar_flow_lbmol_hr"),
]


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


def _hmb_candidate_crops(overview: Image.Image) -> list[tuple[str, Image.Image]]:
    """Try several regions — PFD corner HMB vs full-page companion HMB sheets.

    Lower-left ``hmb_band`` / bottom crop miss stream-number headers on dedicated
    HMB pages (headers live near the top). Return crops richest→fallback.
    """
    w, h = overview.size
    # Already a narrow band crop (hmb_band.png) — use as-is plus a top strip if tall.
    aspect = w / max(h, 1)
    crops: list[tuple[str, Image.Image]] = []
    # Dedicated HMB pages keep stream numbers in the top third.
    crops.append(
        (
            "hmb_top",
            overview.crop((0, 0, int(w * 0.90), int(h * 0.36))),
        )
    )
    if aspect > 1.6 or h < 900:
        # Likely pre-cropped band — still try full image first
        crops.append(("full", overview.copy()))
    else:
        crops.append(
            (
                "full_hmb_page",
                overview.crop((int(w * 0.01), int(h * 0.02), int(w * 0.99), int(h * 0.72))),
            )
        )
        crops.append(
            (
                "top_half",
                overview.crop((int(w * 0.01), int(h * 0.02), int(w * 0.99), int(h * 0.55))),
            )
        )
        crops.append(("pfd_corner", _hmb_table_crop(overview)))
        crops.append(
            (
                "lower_wide",
                overview.crop((int(w * 0.01), int(h * 0.45), int(w * 0.98), int(h * 0.98))),
            )
        )
    return crops


def _hmb_fill_score(hmb: HmbTable) -> int:
    """Prefer tables with stream headers + process properties (T/P/mass/H)."""
    n = 0
    for s in hmb.streams.values():
        if any(
            v is not None
            for v in (
                s.temperature_C,
                s.temperature_F,
                s.pressure_barg,
                s.pressure_psig,
                s.mass_flow_kg_hr,
                s.mass_flow_lb_hr,
                s.enthalpy_kW,
                s.enthalpy_Btu_hr,
                s.std_vapor_volume_l_min,
                s.vapour_fraction,
            )
        ):
            n += 1
    return n * 10 + len(hmb.streams)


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


def _parse_num_token(text: str) -> float | None:
    raw = normalize_ocr_number_token((text or "").strip().replace(",", ""))
    if not raw:
        return None
    # Scientific / MMBtu style:  -6.82E+08  or  -682e6
    try:
        if re.search(r"[eE]", raw):
            return float(raw)
        return float(raw)
    except ValueError:
        return None


def _match_row_field(label: str) -> str | None:
    text = re.sub(r"\s+", " ", (label or "").strip())
    if not text or len(text) < 3:
        return None
    for pat, field in _ROW_FIELDS:
        if pat.search(text):
            return field
    return None


def _cluster_rows(
    words: list[tuple[str, int, int, int, int]], *, y_tol: int
) -> list[list[tuple[str, int, int, int, int]]]:
    ordered = sorted(words, key=lambda w: (w[2] + w[4] / 2, w[1]))
    rows: list[list[tuple[str, int, int, int, int]]] = []
    for w in ordered:
        cy = w[2] + w[4] / 2
        if not rows:
            rows.append([w])
            continue
        prev_cy = rows[-1][0][2] + rows[-1][0][4] / 2
        if abs(cy - prev_cy) <= y_tol:
            rows[-1].append(w)
        else:
            rows.append([w])
    return rows


def _header_streams(
    rows: list[list[tuple[str, int, int, int, int]]], *, table_w: int
) -> list[tuple[str, float]]:
    """Stream numbers across the top of the HMB (x-centers)."""
    best: list[tuple[str, float]] = []
    for row in rows[:6]:
        hits: list[tuple[str, float]] = []
        for text, x, _y, ww, _hh in sorted(row, key=lambda t: t[1]):
            t = text.strip()
            if not _STREAM_HDR.match(t):
                continue
            iv = int(t)
            if not (100 <= iv <= 9999):
                continue
            # Headers live in the value columns, not the far-left label gutter
            cx = x + ww / 2
            if cx < table_w * 0.08:
                continue
            hits.append((str(iv), cx))
        if len(hits) > len(best):
            best = hits
    # Dedup near-duplicates
    out: list[tuple[str, float]] = []
    for sid, cx in best:
        if out and abs(cx - out[-1][1]) < 18 and sid == out[-1][0]:
            continue
        out.append((sid, cx))
    return out


def _row_label_and_nums(
    row: list[tuple[str, int, int, int, int]], *, label_max_x: float
) -> tuple[str, list[tuple[float, float]]]:
    label_parts: list[str] = []
    nums: list[tuple[float, float]] = []
    for text, x, _y, ww, _hh in sorted(row, key=lambda t: t[1]):
        cx = x + ww / 2
        if cx <= label_max_x:
            label_parts.append(text)
            continue
        val = _parse_num_token(text)
        if val is None:
            # Keep non-numeric fragments that may be part of the label if still leftish
            if cx < label_max_x * 1.15:
                label_parts.append(text)
            continue
        nums.append((cx, val))
    return " ".join(label_parts), nums


def _assign_by_columns(
    nums: list[tuple[float, float]], headers: list[tuple[str, float]]
) -> dict[str, float]:
    if not nums or not headers:
        return {}
    out: dict[str, float] = {}
    # Prefer 1:1 left-to-right when counts match closely
    if abs(len(nums) - len(headers)) <= 2 and len(nums) >= max(2, len(headers) - 2):
        for i, (_cx, val) in enumerate(nums[: len(headers)]):
            out[headers[i][0]] = val
        return out
    for cx, val in nums:
        sid, _ = min(headers, key=lambda h: abs(h[1] - cx))
        # Keep first (leftmost) assignment on collision
        if sid in out:
            continue
        out[sid] = val
    return out


def _apply_field(stream: dict, field: str, value: float) -> None:
    if field == "pressure_psia":
        # Printed psia → store psig approx (psia - 14.7) in extras + psig when sensible
        stream.setdefault("extras", {})
        stream["extras"]["pressure_psia_printed"] = value
        if stream.get("pressure_psig") is None and value > 14.0:
            stream["pressure_psig"] = value - 14.696
        return
    if field == "std_vapor_volume_l_min":
        fixed, _ = repair_l_min(float(value))
        stream[field] = fixed
        stream["std_gas_flow_mmscfd"] = mmscfd_from_std_vapor_l_min(fixed)
        return
    if field == "temperature_C":
        fixed, _ = repair_temperature_C(float(value))
        stream[field] = fixed
        return
    if field == "pressure_barg":
        fixed, _ = repair_pressure_barg(float(value))
        stream[field] = fixed
        return
    if field == "enthalpy_Btu_hr":
        # OCR often drops zeros / scientific notation on huge enthalpies
        v = float(value)
        if abs(v) < 1e5 and abs(v) >= 1:
            # Heuristic: MMBtu/h printed as small number → Btu/h
            if abs(v) < 5000:
                v = v * 1_000_000.0
        stream[field] = v
        return
    stream[field] = float(value)


async def _extract_hmb_from_table(
    table: Image.Image, *, crop_name: str
) -> HmbTable:
    """Parse one HMB table crop into streams (headers + property rows)."""
    from .ocr_words import ocr_words  # local import avoids circular load with ocr_words

    if table.width > _MAX_HMB_WIDTH:
        scale = _MAX_HMB_WIDTH / float(table.width)
        table = table.resize(
            (_MAX_HMB_WIDTH, max(1, int(table.height * scale))),
            Image.Resampling.BILINEAR,
        )
    prep = ImageOps.grayscale(table)
    prep = ImageEnhance.Contrast(prep).enhance(1.55).convert("RGB")
    words = await ocr_words(prep)
    if not words:
        # Fallback: legacy vapor-only multipass (slower, capacity only)
        headers = await _read_stream_headers(table)
        std_vals = await _read_std_vapor_row(table)
        streams: dict[str, StreamData] = {}
        start = int(headers[0]) if headers and headers[0].isdigit() else 200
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
                f"HMB fallback vapor-row OCR via {_ocr_backend() or 'OCR'} "
                f"(crop={crop_name}).",
            ],
        )

    y_tol = max(8, int(table.height * 0.018))
    rows = _cluster_rows(words, y_tol=y_tol)
    headers = _header_streams(rows, table_w=table.width)
    label_max_x = table.width * 0.22
    if headers:
        label_max_x = min(label_max_x, headers[0][1] - 20)

    by_sid: dict[str, dict] = {sid: {"stream_id": sid, "extras": {}} for sid, _ in headers}
    used_fields: set[str] = set()
    for row in rows:
        label, nums = _row_label_and_nums(row, label_max_x=label_max_x)
        field = _match_row_field(label)
        if not field or field in used_fields:
            continue
        mapped = _assign_by_columns(nums, headers)
        if not mapped:
            continue
        used_fields.add(field)
        for sid, val in mapped.items():
            bucket = by_sid.setdefault(sid, {"stream_id": sid, "extras": {}})
            _apply_field(bucket, field, val)

    # If headers failed but vapor row found, keep legacy sequential fill
    if not by_sid:
        headers_legacy = await _read_stream_headers(table)
        std_vals = await _read_std_vapor_row(table)
        start = (
            int(headers_legacy[0])
            if headers_legacy and headers_legacy[0].isdigit()
            else 200
        )
        for i, raw in enumerate(std_vals):
            sid = str(start + i)
            fixed, _ = repair_l_min(float(raw))
            by_sid[sid] = {
                "stream_id": sid,
                "std_vapor_volume_l_min": fixed,
                "std_gas_flow_mmscfd": mmscfd_from_std_vapor_l_min(fixed),
                "extras": {},
            }

    streams_out: dict[str, StreamData] = {}
    for sid, data in by_sid.items():
        extras = data.get("extras") or {}
        if not extras:
            data.pop("extras", None)
        streams_out[sid] = StreamData.model_validate(data)

    has_us = any(
        s.temperature_F is not None
        or s.pressure_psig is not None
        or s.mass_flow_lb_hr is not None
        for s in streams_out.values()
    )
    unit = (
        "US customary as printed (lb/h, °F, psig, Btu/h)"
        if has_us
        else "SI as printed on PFD (C, barg, kg/hr, L/min std vapor)"
    )
    return HmbTable(
        unit_system=unit,
        streams=streams_out,
        notes=[
            f"HMB property table read via fast single-pass {_ocr_backend() or 'OCR'} "
            f"(crop={crop_name}; {len(used_fields)} rows: "
            f"{', '.join(sorted(used_fields)) or 'none'}).",
            "No LLM — values come only from printed HMB cells.",
        ],
    )


def _num_token(text: str) -> float | None:
    raw = text.strip().replace(",", "")
    raw = raw.replace("O", "0").replace("o", "0").replace("I", "1").replace("l", "1")
    if not re.fullmatch(r"[-+]?\d+(?:\.\d+)?", raw):
        return None
    try:
        return float(raw)
    except ValueError:
        return None


async def _extract_hmb_column_aligned(
    table: Image.Image, *, crop_name: str
) -> HmbTable:
    """Read an HMB by stream-number columns, not by the first text rows.

    Dedicated HMB sheets put 101/337/415… across one header row and Total Flow,
    Temperature, Pressure under those columns. The older parser kept the first
    few word-rows (often 200, 201, …) and left the real streams without T/P.
    """
    from .ocr_words import ocr_words

    # Do not shrink this band. Downscaling drops Temperature / Pressure labels
    # and the numbers get written onto the wrong stream row.
    prep = ImageOps.grayscale(table)
    prep = ImageEnhance.Contrast(prep).enhance(1.6).convert("RGB")
    words = await ocr_words(prep)
    cand = []
    for text, x, y, ww, hh in words:
        t = text.strip()
        if re.fullmatch(r"[1-9]\d{2,3}", t) and 100 <= int(t) <= 9999:
            cand.append((t, x, y, ww, hh))
    if len(cand) < 3:
        return HmbTable(streams={}, notes=[f"column-align: no headers ({crop_name})"])

    buckets: dict[int, list[tuple[str, int, int, int, int]]] = {}
    for row in cand:
        buckets.setdefault(row[2] // 14, []).append(row)

    x_min = int(table.width * 0.10)
    best_score = -1.0
    headers: list[tuple[str, int]] = []
    for rows in buckets.values():
        rows = sorted(rows, key=lambda r: r[1])
        local: list[tuple[str, int]] = []
        seen: set[str] = set()
        for t, x, _y, ww, _hh in rows:
            if x < x_min or t in seen:
                continue
            seen.add(t)
            local.append((t, x + ww // 2))
        if len(local) < 3:
            continue
        ids = [int(s) for s, _ in local]
        xs = [x for _, x in local]
        consec = sum(1 for i in range(1, len(ids)) if 0 < ids[i] - ids[i - 1] <= 8)
        gaps = [xs[i] - xs[i - 1] for i in range(1, len(xs))]
        gap_ok = sum(1 for g in gaps if 40 <= g <= 220)
        # Real HMB headers step by 1–8 (411,414,415…). Random 3-digit
        # noise (drawing numbers, split flows) does not.
        if consec < 4:
            continue
        score = consec * 10 + len(local) + gap_ok
        if len(set(ids)) < max(1, len(ids) // 2):
            score -= 30
        if score > best_score:
            best_score = score
            headers = local
    if len(headers) < 3:
        return HmbTable(streams={}, notes=[f"column-align: weak headers ({crop_name})"])

    header_y = None
    # y of the winning bucket: median y of those header tokens
    wanted = {sid for sid, _ in headers}
    ys = [y + hh // 2 for t, _x, y, _w, hh in cand if t in wanted]
    header_y = sorted(ys)[len(ys) // 2] if ys else 0

    def nums_near(y_target: int, x_center: int, *, y_tol: int = 12, x_tol: int = 42) -> list[float]:
        hits: list[tuple[int, float]] = []
        for text, x, y, ww, hh in words:
            if abs((y + hh // 2) - y_target) > y_tol:
                continue
            cx = x + ww // 2
            if abs(cx - x_center) > x_tol:
                continue
            val = _num_token(text)
            if val is None:
                continue
            hits.append((x, val))
        hits.sort()
        return [v for _, v in hits]

    def label_y(*needles: str) -> int | None:
        for text, x, y, _ww, hh in words:
            if x > table.width * 0.28:
                continue
            up = text.upper()
            if any(n.upper() in up for n in needles):
                return y + hh // 2
        return None

    blob = " ".join(text.upper() for text, *_rest in words)
    us_units = any(k in blob for k in ("PSIA", "PSIG", "LB/H", "BTU", "FAHRENHEIT"))
    y_flow = label_y("FLOW", "LB/H", "KG/H", "MASS")
    y_temp = label_y("TEMP")
    y_press = label_y("PRESS")
    y_vf = label_y("FRAC", "VAPOR", "VAPOUR")
    y_enth = label_y("ENTH")
    # Positional fallback around the stream-number row when labels OCR poorly.
    # Rows of numbers under the stream headers, used when a label is missed.
    value_rows: dict[int, list[float]] = {}
    for text, x, y, ww, hh in words:
        if x < table.width * 0.18:
            continue
        val = _num_token(text)
        if val is None:
            continue
        cy = y + hh // 2
        if cy < header_y + 8:
            continue
        value_rows.setdefault(cy // 16, []).append(val)
    ordered_rows = sorted(value_rows)
    def _row_y(index: int, fallback: int) -> int:
        if index < len(ordered_rows):
            return ordered_rows[index] * 16 + 8
        return fallback
    if y_flow is None:
        y_flow = _row_y(0, header_y + 24)
    if y_temp is None:
        y_temp = _row_y(1, header_y + 48)
    if y_press is None:
        y_press = _row_y(2, header_y + 72)
    if y_enth is None:
        y_enth = _row_y(4, header_y + 120)

    streams: dict[str, StreamData] = {}
    for sid, xc in headers:
        data: dict = {"stream_id": sid, "extras": {}}
        flows = [v for v in nums_near(y_flow, xc, y_tol=14, x_tol=42) if int(v) != int(sid)]
        temps = nums_near(y_temp, xc)
        press = nums_near(y_press, xc)
        vfs = nums_near(y_vf, xc) if y_vf is not None else []
        enths = nums_near(y_enth, xc, y_tol=14)
        flow = None
        small = [v for v in flows if v < 1000]
        if len(small) >= 2:
            a, b = int(small[0]), int(abs(small[1]))
            if a >= 10:
                flow = float(a * (10 ** len(str(b))) + b)
        if flow is None:
            flow = next((v for v in flows if v >= 50), None)
        if flow is not None and flow >= 50:
            if flow > 500:
                data["mass_flow_lb_hr"] = flow
            else:
                data["mass_flow_kg_hr"] = flow
        if temps:
            tval = next((t for t in temps if -80 <= t <= 2500), None)
            if tval is not None:
                if us_units or tval > 150:
                    data["temperature_F"] = tval
                else:
                    data["temperature_C"] = tval
        if press:
            p = next((v for v in press if 0 <= v <= 5000), None)
            if p is not None:
                if p > 30:
                    data["pressure_psig"] = max(0.0, p - 14.696)
                    data["extras"]["pressure_psia_printed"] = p
                else:
                    data["pressure_barg"] = p
        if vfs:
            v = vfs[0]
            if 0 <= v <= 1:
                data["vapour_fraction"] = v
        if enths:
            e = enths[0]
            data["enthalpy_Btu_hr"] = e * 1_000_000.0 if abs(e) < 5000 else e
        streams[sid] = StreamData.model_validate(data)

    return HmbTable(
        unit_system="as printed on HMB (column-aligned OCR)",
        streams=streams,
        notes=[
            f"HMB column-aligned OCR ({crop_name}); headers "
            + ",".join(s for s, _ in headers[:18])
        ],
    )


async def extract_hmb_from_overview(overview_png: Path) -> HmbTable:
    """Fast HMB OCR: try full-page / top crops then PFD corner band."""
    overview = Image.open(overview_png)
    if overview.mode != "RGB":
        overview = overview.convert("RGB")

    best: HmbTable | None = None
    best_score = -1
    for crop_name, table in _hmb_candidate_crops(overview):
        cand = None
        try:
            aligned = await _extract_hmb_column_aligned(table, crop_name=crop_name)
        except Exception:
            aligned = None
        try:
            legacy = await _extract_hmb_from_table(table, crop_name=crop_name)
        except Exception:
            legacy = None
        for option in (aligned, legacy):
            if option is None:
                continue
            if cand is None or _hmb_fill_score(option) > _hmb_fill_score(cand):
                cand = option
        if cand is None:
            continue
        score = _hmb_fill_score(cand)
        if score > best_score:
            best = cand
            best_score = score
        # Good enough: several streams with process data
        if score >= 40:
            break

    if best is None:
        return HmbTable(
            streams={},
            notes=[f"HMB OCR found no table on {Path(overview_png).name}"],
        )
    return best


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

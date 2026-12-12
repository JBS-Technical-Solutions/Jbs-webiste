"""Vision refine: read the PFD overview like an engineer / agent.

Uses Gemini (GEMINI_API_KEY) to set equipment **name** and stream diamonds from
the drawing — same reading order as references/extraction_procedure.md.
OCR/text extract remains the fallback when no key or the call fails.
"""

from __future__ import annotations

import base64
import json
import os
import re
import time
from pathlib import Path
from typing import Any

import httpx

from .models import EquipmentItem, PfdExtraction
from .tags import equipment_family, parse_equipment_tag

TIMEOUT = httpx.Timeout(180.0, connect=20.0)

_TAG_AS_NAME = re.compile(
    r"^[A-Z]{1,6}-?\d{2,6}(?:[A-Z](?:/[A-Z])*)?$",
    re.I,
)

SYSTEM = """You are a senior process engineer extracting an equipment list from a PFD.
Read the drawing the same way a human agent would:
1. Title block → drawing number, title, revision, Area/Module.
2. Equipment list at the TOP of the sheet → exact tag + printed name for each item.
3. Every tagged symbol on the flowsheet (plant tags like H-310 / E-201 or API-14C).
4. For each equipment, trace process lines and record ONLY stream numbers printed inside DIAMONDS on those lines as inlet_streams / outlet_streams (flow order). Never invent diamonds.
5. Note package boxes and redundancy (2x100%, A/B, …) when printed.

Rules:
- name MUST be the printed equipment-list / callout name (e.g. "PYROLYSIS VAPOR HEAT RECOVERY"), never another tag like "D-301" or "H-313".
- If the name is unreadable, set name to null — do not guess from nearby tags.
- kind: exchanger | vessel | heater | pump | compressor | filter | reactor | package | other
- Output ONLY JSON matching the schema. No markdown."""

USER_PROMPT = """Extract pfd_equipment JSON from this PFD overview image.

Return exactly:
{
  "drawing_number": "... or null",
  "title": "... or null",
  "revision": "... or null",
  "module_or_area": "Area-300 or null",
  "equipment": [
    {
      "tag": "H-310",
      "name": "PYROLYSIS VAPOR HEAT RECOVERY",
      "kind": "exchanger",
      "parent_package": null,
      "redundancy": null,
      "inlet_streams": ["300"],
      "outlet_streams": ["311"],
      "duty_inlet_streams": ["300"],
      "duty_outlet_streams": ["311"],
      "notes": null,
      "confidence": 0.9
    }
  ],
  "notes": []
}

Draft tags already found by OCR (may have WRONG names — correct them from the top equipment list):
__DRAFT__
"""


def vision_available() -> bool:
    return bool(os.getenv("GEMINI_API_KEY", "").strip())


def name_looks_like_tag(name: str | None) -> bool:
    if not name or not str(name).strip():
        return False
    return bool(_TAG_AS_NAME.match(str(name).strip()))


def _as_str_list(v: Any) -> list[str]:
    if v is None:
        return []
    if isinstance(v, str):
        s = v.strip()
        return [s] if s else []
    out: list[str] = []
    for x in v:
        s = str(x).strip()
        if s:
            out.append(s)
    return out


def _kind_from_tag(tag: str, hinted: str | None) -> str | None:
    if hinted and str(hinted).strip():
        return str(hinted).strip().lower()
    parsed = parse_equipment_tag(tag)
    if not parsed:
        return None
    fam = equipment_family(parsed)
    return {
        "exchanger": "exchanger",
        "reactor": "reactor",
        "filter": "filter",
        "compressor": "compressor",
        "pump": "pump",
        "vessel": "vessel",
    }.get(fam)


def _image_b64(path: Path, max_long_edge: int = 2200) -> tuple[str, str]:
    raw = path.read_bytes()
    mime = "image/jpeg" if path.suffix.lower() in {".jpg", ".jpeg"} else "image/png"
    try:
        from PIL import Image
        import io

        im = Image.open(io.BytesIO(raw))
        w, h = im.size
        long_edge = max(w, h)
        if long_edge > max_long_edge:
            scale = max_long_edge / float(long_edge)
            im = im.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            if mime == "image/png":
                im.save(buf, format="PNG", optimize=True)
            else:
                if im.mode not in ("RGB", "L"):
                    im = im.convert("RGB")
                im.save(buf, format="JPEG", quality=85, optimize=True)
            raw = buf.getvalue()
    except Exception:  # noqa: BLE001
        pass
    return base64.b64encode(raw).decode("ascii"), mime


def _draft_summary(pfd: PfdExtraction) -> str:
    rows = []
    for eq in pfd.equipment:
        rows.append(
            {
                "tag": eq.tag,
                "name": eq.name,
                "inlet_streams": eq.inlet_streams,
                "outlet_streams": eq.outlet_streams,
            }
        )
    return json.dumps(rows[:80], indent=2)


def _parse_json_text(text: str) -> dict:
    text = (text or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    return json.loads(text)


def _call_gemini(image_b64: str, mime: str, prompt: str) -> str:
    key = os.getenv("GEMINI_API_KEY", "").strip()
    if not key:
        raise RuntimeError("GEMINI_API_KEY not set")
    # Match HAZOP defaults — gemini-2.5-flash is 404 for this API key ("no longer
    # available to new users"); 3.8 / 3.5 work for vision equipment extract.
    primary = os.getenv("GEMINI_MODEL", "gemini-3.8-flash").strip() or "gemini-3.8-flash"
    fallbacks = [
        m.strip()
        for m in os.getenv(
            "GEMINI_FALLBACK_MODELS",
            "gemini-3.5-flash,gemini-3.7-flash,gemini-flash-latest",
        ).split(",")
        if m.strip()
    ]
    models = [primary, *[m for m in fallbacks if m != primary]]
    errors: list[str] = []
    with httpx.Client(timeout=TIMEOUT) as client:
        for attempt, model in enumerate(models):
            if attempt:
                time.sleep(2 * attempt)
            r = client.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                headers={"x-goog-api-key": key},
                json={
                    "systemInstruction": {"parts": [{"text": SYSTEM}]},
                    "contents": [
                        {
                            "role": "user",
                            "parts": [
                                {"inline_data": {"mime_type": mime, "data": image_b64}},
                                {"text": prompt},
                            ],
                        }
                    ],
                    "generationConfig": {
                        "responseMimeType": "application/json",
                        "temperature": 0.1,
                    },
                },
            )
            if r.status_code in (404, 429, 500, 503):
                errors.append(f"{model}: {r.status_code} {r.text[:180]}")
                continue
            if r.status_code >= 400:
                raise RuntimeError(f"Gemini error {r.status_code}: {r.text[:400]}")
            parts = r.json()["candidates"][0]["content"]["parts"]
            return "".join(p.get("text", "") for p in parts)
    raise RuntimeError("Gemini failed: " + " | ".join(errors[-3:]) if errors else "no response")


def _item_from_vision(raw: dict) -> EquipmentItem | None:
    tag = str(raw.get("tag") or "").strip().upper()
    if not tag or parse_equipment_tag(tag) is None:
        return None
    name = raw.get("name")
    if name is not None:
        name = str(name).strip() or None
    if name_looks_like_tag(name):
        name = None
    inlets = _as_str_list(raw.get("inlet_streams"))
    outlets = _as_str_list(raw.get("outlet_streams"))
    duty_in = _as_str_list(raw.get("duty_inlet_streams")) or list(inlets)
    duty_out = _as_str_list(raw.get("duty_outlet_streams")) or list(outlets)
    return EquipmentItem(
        tag=tag,
        name=name,
        kind=_kind_from_tag(tag, raw.get("kind")),
        parent_package=(str(raw["parent_package"]).strip() if raw.get("parent_package") else None),
        redundancy=(str(raw["redundancy"]).strip() if raw.get("redundancy") else None),
        inlet_streams=inlets,
        outlet_streams=outlets,
        duty_inlet_streams=duty_in,
        duty_outlet_streams=duty_out,
        notes=(str(raw["notes"]).strip() if raw.get("notes") else "Vision refine from PFD overview"),
        confidence=float(raw.get("confidence") or 0.9),
    )


def merge_vision_into_pfd(draft: PfdExtraction, vision: PfdExtraction) -> PfdExtraction:
    """Prefer vision names + diamonds; keep OCR-only tags with cleaned names."""
    by_tag: dict[str, EquipmentItem] = {}
    for eq in vision.equipment:
        by_tag[eq.tag.upper()] = eq

    for eq in draft.equipment:
        key = eq.tag.upper()
        if key in by_tag:
            vis = by_tag[key]
            # Keep vision name; if vision null, keep draft only if not a tag-looking garbage
            name = vis.name
            if not name and eq.name and not name_looks_like_tag(eq.name):
                name = eq.name
            inlets = vis.inlet_streams or eq.inlet_streams
            outlets = vis.outlet_streams or eq.outlet_streams
            by_tag[key] = vis.model_copy(
                update={
                    "name": name,
                    "inlet_streams": inlets,
                    "outlet_streams": outlets,
                    "duty_inlet_streams": vis.duty_inlet_streams or inlets,
                    "duty_outlet_streams": vis.duty_outlet_streams or outlets,
                    "kind": vis.kind or eq.kind,
                    "redundancy": vis.redundancy or eq.redundancy,
                    "parent_package": vis.parent_package or eq.parent_package,
                }
            )
        else:
            name = None if name_looks_like_tag(eq.name) else eq.name
            by_tag[key] = eq.model_copy(
                update={
                    "name": name,
                    "notes": (eq.notes or "") + " (OCR tag; vision did not list)",
                    "confidence": min(eq.confidence, 0.55),
                }
            )

    notes = list(draft.notes or []) + list(vision.notes or [])
    notes.append("Equipment names/streams refined via Gemini vision (agent-parity pass).")
    return draft.model_copy(
        update={
            "drawing_number": vision.drawing_number or draft.drawing_number,
            "title": vision.title or draft.title,
            "revision": vision.revision or draft.revision,
            "module_or_area": vision.module_or_area or draft.module_or_area,
            "equipment": list(by_tag.values()),
            "stream_ids": sorted(
                {
                    *(vision.stream_ids or []),
                    *(draft.stream_ids or []),
                    *(s for eq in by_tag.values() for s in eq.inlet_streams + eq.outlet_streams),
                }
            ),
            "notes": notes,
        }
    )


def refine_pfd_with_vision(
    overview: Path,
    draft: PfdExtraction,
    *,
    page: int | None = None,
) -> PfdExtraction:
    """Call Gemini on overview; merge corrected names + diamonds into draft."""
    if not vision_available():
        raise RuntimeError("GEMINI_API_KEY not set")
    if not overview.exists():
        raise FileNotFoundError(str(overview))

    image_b64, mime = _image_b64(overview)
    prompt = USER_PROMPT.replace("__DRAFT__", _draft_summary(draft))
    raw_text = _call_gemini(image_b64, mime, prompt)
    data = _parse_json_text(raw_text)

    items: list[EquipmentItem] = []
    for row in data.get("equipment") or []:
        if not isinstance(row, dict):
            continue
        item = _item_from_vision(row)
        if item:
            items.append(item)

    if not items:
        raise RuntimeError("Vision returned no valid equipment")

    stream_ids = sorted(
        {
            *(_as_str_list(data.get("stream_ids"))),
            *(s for eq in items for s in eq.inlet_streams + eq.outlet_streams),
        }
    )
    vision = PfdExtraction(
        drawing_number=data.get("drawing_number"),
        title=data.get("title"),
        revision=data.get("revision"),
        page=page if page is not None else draft.page,
        module_or_area=data.get("module_or_area"),
        equipment=items,
        stream_ids=stream_ids,
        notes=_as_str_list(data.get("notes")),
    )
    return merge_vision_into_pfd(draft, vision)


def sanitize_bad_legend_names(pfd: PfdExtraction) -> PfdExtraction:
    """Drop OCR legend names that are actually other tags (H-310→D-301)."""
    changed = False
    equipment: list[EquipmentItem] = []
    for eq in pfd.equipment:
        if name_looks_like_tag(eq.name):
            equipment.append(eq.model_copy(update={"name": None, "confidence": min(eq.confidence, 0.5)}))
            changed = True
        else:
            equipment.append(eq)
    if not changed:
        return pfd
    notes = list(pfd.notes or []) + ["Cleared OCR names that looked like equipment tags."]
    return pfd.model_copy(update={"equipment": equipment, "notes": notes})

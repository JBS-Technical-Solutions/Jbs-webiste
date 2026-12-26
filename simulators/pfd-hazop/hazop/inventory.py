"""Turn PFD / P&ID graphs or drawing text into a HAZOP inventory."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .pdf_text import extract_pdf_pages, extract_pdf_text
from .tags import (
    ANY_TAG_RE,
    EQUIP_RE,
    INSTRUMENT_PREFIXES,
    LINE_RE,
    dominant_loop_length,
    find_complete_tags,
    is_complete_loop_tag,
    keep_drawing_tag,
    tag_area,
    is_control_valve,
    is_equipment_tag,
    is_psv,
    is_valve,
    norm_tag,
    parse_line_number,
    stitch_ocr_tags,
    tag_prefix,
)


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def pfd_from_graph(graph: dict[str, Any]) -> dict[str, Any]:
    streams: dict[str, dict[str, Any]] = {}
    equipment: list[dict[str, Any]] = []
    feeds: list[dict[str, Any]] = []
    for node in graph.get("nodes") or []:
        if node.get("type") == "Stream":
            sid = str(node.get("tag") or node.get("label") or "").replace("STREAM:", "")
            streams[sid] = {"stream_id": sid, **(node.get("attributes") or {}), "name": node.get("name")}
        elif node.get("type") == "Equipment":
            attrs = node.get("attributes") or {}
            equipment.append(
                {
                    "tag": node.get("tag") or node.get("id"),
                    "name": _clean_name(node.get("name") or node.get("label"), node.get("tag") or node.get("id")),
                    "kind": node.get("kind"),
                    "inlet_streams": list(attrs.get("inlet_streams") or []),
                    "outlet_streams": list(attrs.get("outlet_streams") or []),
                    "redundancy": attrs.get("redundancy"),
                    "notes": attrs.get("notes"),
                }
            )
    inlet_of: dict[str, list[str]] = {}
    outlet_of: dict[str, list[str]] = {}
    for edge in graph.get("edges") or []:
        if edge.get("type") == "HAS_INLET":
            inlet_of.setdefault(edge["source"], []).append(str((edge.get("attributes") or {}).get("stream_id") or ""))
        elif edge.get("type") == "HAS_OUTLET":
            outlet_of.setdefault(edge["source"], []).append(str((edge.get("attributes") or {}).get("stream_id") or ""))
        elif edge.get("type") == "FEEDS":
            feeds.append(
                {
                    "from": edge.get("source"),
                    "to": edge.get("target"),
                    "stream": (edge.get("attributes") or {}).get("via_stream")
                    or (edge.get("attributes") or {}).get("stream_id"),
                }
            )
    for eq in equipment:
        tag = eq["tag"]
        if not eq["inlet_streams"]:
            eq["inlet_streams"] = [s for s in inlet_of.get(tag, []) if s]
        if not eq["outlet_streams"]:
            eq["outlet_streams"] = [s for s in outlet_of.get(tag, []) if s]
        eq["operating"] = _operating_from_streams(eq, streams)
    plant = graph.get("plant") or {}
    return {
        "source": "pfd-graph",
        "title": plant.get("title") or plant.get("name"),
        "drawing_number": plant.get("drawing_number"),
        "equipment": equipment,
        "streams": streams,
        "feeds": feeds,
        "page_count": (plant.get("attributes") or {}).get("page_count") or 1,
        "node_count": len(graph.get("nodes") or []),
    }


def _operating_from_streams(eq: dict[str, Any], streams: dict[str, dict[str, Any]]) -> dict[str, Any]:
    ids = list(eq.get("inlet_streams") or []) + list(eq.get("outlet_streams") or [])
    pressures: list[float] = []
    temps_f: list[float] = []
    temps_c: list[float] = []
    labels: list[str] = []
    for sid in ids:
        st = streams.get(str(sid)) or {}
        if isinstance(st.get("pressure_psig"), (int, float)):
            pressures.append(float(st["pressure_psig"]))
        elif isinstance(st.get("pressure_barg"), (int, float)):
            pressures.append(float(st["pressure_barg"]) * 14.5038)
        if isinstance(st.get("temperature_F"), (int, float)):
            temps_f.append(float(st["temperature_F"]))
        if isinstance(st.get("temperature_C"), (int, float)):
            temps_c.append(float(st["temperature_C"]))
            temps_f.append(float(st["temperature_C"]) * 9 / 5 + 32)
        extras = st.get("extras") or {}
        label = extras.get("material_label") or st.get("name")
        if label:
            labels.append(str(label))
    return {
        "pressure_psig": max(pressures) if pressures else None,
        "temperature_F": max(temps_f) if temps_f else None,
        "temperature_C": max(temps_c) if temps_c else None,
        "fluids": labels,
    }


def pfd_from_pdf(path: Path) -> dict[str, Any]:
    text = extract_pdf_text(path)
    tags = []
    seen = set()
    for m in EQUIP_RE.finditer(text.upper()):
        tag = m.group(1)
        if tag in seen:
            continue
        seen.add(tag)
        tags.append({"tag": tag, "name": tag, "kind": _kind_from_tag(tag), "inlet_streams": [], "outlet_streams": [], "operating": {}})
    return {
        "source": "pfd-pdf-text",
        "title": path.stem,
        "drawing_number": None,
        "equipment": tags,
        "streams": {},
        "feeds": [],
        "page_count": 1,
        "node_count": len(tags),
        "text_chars": len(text),
    }


def pid_from_graph(graph: dict[str, Any]) -> dict[str, Any]:
    equipment, valves, instruments, lines = [], [], [], []
    seen_lines = set()
    for node in graph.get("nodes") or []:
        typ = node.get("type")
        tag = node.get("tag") or node.get("id")
        kind = node.get("kind")
        attrs = node.get("attributes") or {}
        if typ == "Equipment":
            equipment.append({"tag": tag, "name": node.get("name"), "kind": kind})
        elif typ == "Instrument":
            instruments.append(
                {
                    "tag": tag,
                    "kind": kind,
                    "variable": attrs.get("variable"),
                    "functions": attrs.get("functions") or [],
                    "role": attrs.get("role"),
                }
            )
        elif typ == "Component":
            item = {"tag": tag, "kind": kind, "name": node.get("name"), "line": attrs.get("line_number")}
            named = bool(tag) and "-" in str(tag) and not str(tag).startswith("P0")
            if named and (is_psv(tag, kind) or is_valve(tag, kind) or is_control_valve(tag, kind)):
                valves.append(item)
        elif typ == "PipeSegment":
            line = attrs.get("line_number") or tag
            if line and line not in seen_lines:
                seen_lines.add(line)
                parsed = parse_line_number(str(line))
                lines.append({"line_number": line, **parsed, "service_name": attrs.get("service")})
    nearby = _nearby_tags(graph, hops=4)
    for item in valves + instruments:
        item["near_equipment"] = sorted(nearby.get(norm_tag(item.get("tag")), set()))
    plant = graph.get("plant") or {}
    return {
        "source": "pid-graph",
        "title": plant.get("name"),
        "equipment": equipment,
        "valves": valves,
        "instruments": instruments,
        "lines": lines,
        "page_count": len(plant.get("sheets") or []) or 1,
        "node_count": len(graph.get("nodes") or []),
    }


def _nearby_tags(graph: dict[str, Any], hops: int = 10) -> dict[str, set[str]]:
    """Map each valve/instrument tag to equipment reached within a few FLOWS_TO hops."""
    adj: dict[str, set[str]] = {}
    equip = {norm_tag(n.get("tag") or n.get("id")) for n in graph.get("nodes") or [] if n.get("type") == "Equipment"}
    id_to_tag = {str(n.get("id")): norm_tag(n.get("tag") or n.get("id")) for n in graph.get("nodes") or []}
    for edge in graph.get("edges") or []:
        if edge.get("type") not in {"FLOWS_TO", "FEEDS"}:
            continue
        a = str(edge.get("source"))
        b = str(edge.get("target"))
        adj.setdefault(a, set()).add(b)
        adj.setdefault(b, set()).add(a)
    found: dict[str, set[str]] = {}
    start_ids = [
        str(n.get("id"))
        for n in graph.get("nodes") or []
        if n.get("type") in {"Component", "Instrument"}
    ]
    for start in start_ids:
        seen = {start}
        frontier = [start]
        hits: set[str] = set()
        for _ in range(hops):
            nxt: list[str] = []
            for node_id in frontier:
                for other in adj.get(node_id, ()):
                    if other in seen:
                        continue
                    seen.add(other)
                    tag = id_to_tag.get(other, "")
                    if tag in equip:
                        hits.add(tag)
                    nxt.append(other)
            frontier = nxt
            if not frontier:
                break
        found[id_to_tag.get(start, start)] = hits
    return found


def pid_from_pdf(path: Path, cache_dir: Path | None = None, force_ocr: bool = False) -> dict[str, Any]:
    pages = extract_pdf_pages(path, max_pages=30, cache_dir=cache_dir, force_ocr=force_ocr)
    equipment: list[dict[str, Any]] = []
    valves: list[dict[str, Any]] = []
    instruments: list[dict[str, Any]] = []
    lines: list[dict[str, Any]] = []
    seen_eq: dict[str, dict[str, Any]] = {}
    seen_valves: dict[str, dict[str, Any]] = {}
    seen_inst: dict[str, dict[str, Any]] = {}
    seen_lines: set[str] = set()
    page_equipment: list[set[str]] = []
    text_chars = 0

    for page_no, raw in enumerate(pages, start=1):
        text = stitch_ocr_tags(raw)
        text_chars += len(text)
        upper = text.upper()
        eq_on_page: set[str] = set()
        names = _names_from_page(text)

        for m in EQUIP_RE.finditer(upper):
            tag = norm_tag(m.group(1))
            if not is_equipment_tag(tag):
                continue
            eq_on_page.add(tag)
            item = seen_eq.get(tag)
            if item is None:
                item = {
                    "tag": tag,
                    "name": names.get(tag) or tag,
                    "kind": _kind_from_tag(tag),
                    "pages": [page_no],
                }
                seen_eq[tag] = item
                equipment.append(item)
            else:
                if page_no not in item["pages"]:
                    item["pages"].append(page_no)
                if names.get(tag) and (not item.get("name") or item.get("name") == tag):
                    item["name"] = names[tag]

        parsed_tags = []
        for m in ANY_TAG_RE.finditer(upper):
            parsed_tags.append(_clean_parsed_tag(f"{m.group(1)}-{m.group(2)}"))
        for tag in find_complete_tags(upper):
            if tag not in parsed_tags:
                parsed_tags.append(tag)
        for tag in parsed_tags:
            prefix = tag_prefix(tag)
            if is_equipment_tag(tag) or prefix in {"NOTE", "SHEET", "PAGE", "REV"}:
                continue
            if not is_complete_loop_tag(tag):
                continue
            if is_psv(tag) or is_valve(tag) or is_control_valve(tag):
                item = seen_valves.get(tag)
                kind = "relief_valve" if is_psv(tag) else ("check_valve" if prefix == "CK" else "valve")
                if item is None:
                    item = {"tag": tag, "kind": kind, "name": tag, "pages": [page_no], "near_equipment": []}
                    seen_valves[tag] = item
                    valves.append(item)
                elif page_no not in item["pages"]:
                    item["pages"].append(page_no)
            elif prefix in INSTRUMENT_PREFIXES:
                item = seen_inst.get(tag)
                if item is None:
                    item = {
                        "tag": tag,
                        "kind": "instrument",
                        "variable": _variable_from_tag(tag),
                        "functions": [],
                        "pages": [page_no],
                        "near_equipment": [],
                    }
                    seen_inst[tag] = item
                    instruments.append(item)
                elif page_no not in item["pages"]:
                    item["pages"].append(page_no)

        for m in LINE_RE.finditer(text):
            line = re_sub_spaces(m.group(1))
            if line in seen_lines:
                continue
            seen_lines.add(line)
            parsed = parse_line_number(line)
            lines.append({"line_number": line, **parsed, "page": page_no})
        page_equipment.append(eq_on_page)

    from collections import Counter

    area_counts = Counter(tag_area(tag) for tag in seen_eq if tag_area(tag))
    shared_areas = {area for area, count in area_counts.items() if count >= 2}
    areas = shared_areas or set(area_counts)
    loop_len = dominant_loop_length(list(seen_eq))
    valves = [item for item in valves if keep_drawing_tag(item.get("tag"), areas, loop_len)]
    instruments = [item for item in instruments if keep_drawing_tag(item.get("tag"), areas, loop_len)]

    for item in valves + instruments:
        near: set[str] = set()
        for page_no in item.get("pages") or []:
            if 1 <= page_no <= len(page_equipment):
                near.update(page_equipment[page_no - 1])
        item["near_equipment"] = sorted(near)

    return {
        "source": "pid-pdf-text",
        "title": path.stem,
        "equipment": equipment,
        "valves": valves,
        "instruments": instruments,
        "lines": lines,
        "page_count": len(pages) or 1,
        "node_count": len(equipment) + len(valves) + len(instruments),
        "text_chars": text_chars,
    }


def re_sub_spaces(value: str) -> str:
    return "".join(str(value or "").split())


def _clean_parsed_tag(raw: str) -> str:
    tag = norm_tag(raw)
    m = re.match(r"^([A-Z]{1,6}-\d{2,5}(?:[A-Z](?:/[A-Z])*)?)", tag)
    return m.group(1) if m else tag


def _looks_like_instrument(prefix: str) -> bool:
    if not prefix or prefix in {"NOTE", "SHEET"}:
        return False
    if prefix in {"E", "F", "R", "C", "H", "T", "D", "V", "K", "P"}:
        return False
    return prefix[0] in {"A", "B", "D", "F", "H", "I", "L", "P", "T", "X", "Z", "S"} or len(prefix) >= 2


def _clean_name(name: object, tag: object) -> str | None:
    text = " ".join(str(name or "").split()).strip(" -")
    tag_n = norm_tag(str(tag or ""))
    if not text or text in {"-", "—"}:
        return None
    if norm_tag(text) == tag_n:
        return None
    junk = {
        "FILTER",
        "GAS",
        "EXCHANGER SIGNAL",
        "SIGNAL",
        "EQUIPMENT",
        "GENERAL NOTES:",
        "GENERAL NOTES",
        "IN ACCESSIBLE AREAS.",
        "NNNNNN",
        "NH3 VAPOR",
        "NH3 VAPOR NH3 VAPOR",
    }
    upper = text.upper()
    if (
        upper in junk
        or upper.startswith(("DUTY:", "NOTE", "FROM ", "TO "))
        or "NOTES" in upper
        or "DELETED" in upper
        or upper[:1].isdigit()
    ):
        return None
    if len(text) < 4:
        return None
    if set(upper.replace(" ", "")) <= {"N"}:
        return None
    hints = (
        "EXCHANGER",
        "FILTER",
        "REACTOR",
        "COMPRESSOR",
        "COOLER",
        "HEATER",
        "PUMP",
        "VESSEL",
        "DRUM",
        "MIXER",
        "COLUMN",
        "SEPARATOR",
    )
    if not any(h in upper for h in hints):
        return None
    return text


def _names_from_page(text: str) -> dict[str, str]:
    names: dict[str, str] = {}
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    for i, line in enumerate(lines):
        upper = line.upper()
        for m in EQUIP_RE.finditer(upper):
            tag = norm_tag(m.group(1))
            window = lines[max(0, i - 6) : i + 3]
            candidate = _description_from_window(window, tag)
            if candidate:
                names[tag] = candidate
    return names


def _description_from_window(lines: list[str], tag: str) -> str | None:
    bits: list[str] = []
    for line in lines:
        cleaned = " ".join(line.replace(tag, " ").split())
        if not cleaned:
            continue
        if EQUIP_RE.search(cleaned.upper()) or ANY_TAG_RE.search(cleaned.upper()):
            if bits:
                break
            continue
        letters = sum(ch.isalpha() for ch in cleaned)
        if letters < 6:
            continue
        up = cleaned.upper()
        if up in {"NOTE", "NOTES", "LEGEND"} or up.startswith(("NOTE", "FROM ", "TO ", "DUTY:")):
            continue
        if LINE_RE.search(cleaned):
            continue
        bits.append(cleaned)
        joined = " ".join(bits)
        if _clean_name(joined, tag):
            break
    name = _clean_name(" ".join(bits), tag)
    return name


def _kind_from_tag(tag: str) -> str:
    prefix = tag.split("-")[0].upper()
    return {
        "H": "exchanger",
        "E": "exchanger",
        "F": "filter",
        "HBG": "exchanger",
        "HAP": "heater",
        "P": "pump",
        "K": "compressor",
        "C": "compressor",
        "R": "reactor",
        "T": "vessel",
        "D": "vessel",
        "S": "vessel",
        "MBF": "vessel",
        "V": "vessel",
    }.get(prefix, "equipment")


def _variable_from_tag(tag: str) -> str:
    t = norm_tag(tag)
    prefix = tag_prefix(t)
    if prefix.startswith(("P", "PA", "PS", "PD")) or prefix in {"PIC", "PI", "PT", "PDI"}:
        return "pressure"
    if prefix.startswith(("T", "TA")) or prefix in {"TIC", "TI", "TT", "TV"}:
        return "temperature"
    if prefix.startswith(("L", "LA", "LS")):
        return "level"
    if prefix.startswith(("F", "FA", "FS")) or prefix in {"FIC", "FI", "FT", "FV"}:
        return "flow"
    if prefix.startswith("A"):
        return "analysis"
    return "other"

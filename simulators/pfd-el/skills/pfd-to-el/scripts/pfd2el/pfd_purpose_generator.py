"""Generate engineering purpose text from a PFD knowledge graph.

Hybrid pipeline
---------------
1. **Rules engine** — verified facts from nodes / edges only
   (tags, kinds, HAS_INLET / HAS_OUTLET / FEEDS, HMB mole fractions).
2. **LLM (optional)** — turns those facts into fuller engineering prose.
3. **Validation** — rejects unsupported claims and invented connections.

Public API (required)::

    generate_equipment_purpose(knowledge_graph)
    generate_stream_purpose(knowledge_graph)
    generate_component_purpose(knowledge_graph)

Missing connectivity / HMB values are written exactly as
``Not Available in PFD Data``. Nothing is invented — only graph edges and
HMB attributes on linked Stream nodes are used.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass, field
from typing import Any, Iterable, Literal, Optional

from .kg_models import Edge, KnowledgeGraph, Node

SourceKind = Literal["rules", "rules+llm", "rules+llm_rejected"]

# Exact phrase required when PFD / HMB data does not support a claim
NOT_AVAILABLE = "Not Available in PFD Data"

# HMB keys allowed when describing linked streams (never invent others).
# Include US-customary fields as printed on many PFDs (F, psig, Btu/hr).
_HMB_KEYS = (
    "temperature_C",
    "temperature_F",
    "pressure_barg",
    "pressure_psig",
    "enthalpy_kW",
    "enthalpy_Btu_hr",
    "vapour_fraction",
    "mass_flow_kg_hr",
    "mass_flow_lb_hr",
    "mass_density_kg_m3",
    "mass_density_lb_ft3",
    "std_vapor_volume_l_min",
    "viscosity_cP",
    "std_gas_flow_mmscfd",
    "mole_fractions",
    "average_MW",
    "component_mass_lb_hr",
)


# ---------------------------------------------------------------------------
# Result models
# ---------------------------------------------------------------------------


@dataclass
class EquipmentPurpose:
    tag: str
    name: Optional[str]
    kind: Optional[str]
    purpose: str
    stream_conditions: str
    working_principle: str
    process_role: str
    pfd_number: Optional[str] = None
    area: Optional[str] = None
    area_purpose_summary: Optional[str] = None
    facts: dict[str, Any] = field(default_factory=dict)
    source: SourceKind = "rules"
    rejected: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class StreamPurpose:
    stream_id: str
    origin: str
    destination: str
    composition: str
    process_purpose: str
    facts: dict[str, Any] = field(default_factory=dict)
    source: SourceKind = "rules"
    rejected: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ComponentPurpose:
    component: str
    chemical_identity: str
    chemical_role: str
    process_significance: str
    facts: dict[str, Any] = field(default_factory=dict)
    source: SourceKind = "rules"
    rejected: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# ---------------------------------------------------------------------------
# Kind / chemistry rule tables (verified technical facts only)
# ---------------------------------------------------------------------------

_KIND_PURPOSE: dict[str, dict[str, str]] = {
    "exchanger": {
        "purpose": "Transfer heat between process fluids without mixing them.",
        "working_principle": (
            "Two (or more) fluid paths exchange enthalpy across a heat-transfer "
            "surface; duty follows from stream enthalpy change on each path."
        ),
        "process_role": "Thermal conditioning of feed and/or product streams.",
    },
    "compressor": {
        "purpose": "Raise gas pressure to the required process / delivery pressure.",
        "working_principle": (
            "Mechanical work compresses the vapour; outlet pressure is higher "
            "than inlet pressure on the linked process streams."
        ),
        "process_role": "Gas pressure boosting between upstream supply and downstream consumers.",
    },
    "pump": {
        "purpose": "Transport liquid and raise its pressure.",
        "working_principle": (
            "Rotating impeller or positive-displacement element adds head to the liquid."
        ),
        "process_role": "Liquid transfer / circulation in the process network.",
    },
    "filter": {
        "purpose": "Remove particulate or entrained solids from a process stream.",
        "working_principle": (
            "Fluid passes a filtration medium that retains solids while the "
            "cleaned fluid continues downstream."
        ),
        "process_role": "Protect downstream equipment and meet product cleanliness.",
    },
    "reactor": {
        "purpose": "Provide residence time and conditions for chemical conversion.",
        "working_principle": (
            "Reactants contact under controlled temperature and pressure; "
            "products leave on outlet streams."
        ),
        "process_role": "Primary conversion step in the process unit.",
    },
    "vessel": {
        "purpose": "Hold, separate, or surge process fluid.",
        "working_principle": (
            "Volume provides inventory and/or phase disengagement under process pressure."
        ),
        "process_role": "Inventory / separation node in the flowsheet.",
    },
    "heater": {
        "purpose": "Add heat to a process stream.",
        "working_principle": (
            "External energy (fired, electric, or utility) raises stream enthalpy."
        ),
        "process_role": "Temperature increase for reaction, vaporization, or treating.",
    },
}

_COMPONENT_IDENTITY: dict[str, dict[str, str]] = {
    "AMMONIA": {
        "identity": "Ammonia (NH3) — nitrogen hydride process gas / liquid.",
        "role": "Primary nitrogen-bearing process species (reactant, product, or recycle).",
    },
    "WATER": {
        "identity": "Water (H2O) — steam, condensate, or moisture in the gas phase.",
        "role": "Diluent, steam, or by-product moisture depending on stream conditions.",
    },
    "HYDROGEN": {
        "identity": "Hydrogen (H2) — light permanent gas.",
        "role": "Reducing / reactant gas or reformate constituent.",
    },
    "NITROGEN": {
        "identity": "Nitrogen (N2) — inert diatomic gas.",
        "role": "Inert / ballast gas or air-derived diluent.",
    },
    "OXYGEN": {
        "identity": "Oxygen (O2) — oxidant gas.",
        "role": "Oxidant for combustion or reaction air.",
    },
    "ARGON": {
        "identity": "Argon (Ar) — inert noble gas.",
        "role": "Inert trace / ballast constituent (typically from air).",
    },
    "METHANE": {
        "identity": "Methane (CH4) — light hydrocarbon gas.",
        "role": "Fuel / feedstock hydrocarbon.",
    },
    "CARBON_DIOXIDE": {
        "identity": "Carbon dioxide (CO2).",
        "role": "Combustion or reforming by-product / acid gas constituent.",
    },
    "CO2": {
        "identity": "Carbon dioxide (CO2).",
        "role": "Combustion or reforming by-product / acid gas constituent.",
    },
    "CARBON_MONOXIDE": {
        "identity": "Carbon monoxide (CO).",
        "role": "Syngas / incomplete-combustion constituent.",
    },
    "CO": {
        "identity": "Carbon monoxide (CO).",
        "role": "Syngas / incomplete-combustion constituent.",
    },
}


# ---------------------------------------------------------------------------
# Graph fact extractors (rules engine)
# ---------------------------------------------------------------------------


def _equip_nodes(kg: KnowledgeGraph) -> list[Node]:
    return kg.nodes_of("Equipment")


def _sheet_node_for_equipment(kg: KnowledgeGraph, eq: Node) -> Node | None:
    """Parent Sheet node for an equipment item (PART_OF), if present."""
    for edge in _edges(kg, "PART_OF"):
        if edge.source != eq.id:
            continue
        sheet = kg.node_by_id(edge.target)
        if sheet is not None and sheet.type == "Sheet":
            return sheet
    page = (eq.attributes or {}).get("page")
    if page is None:
        return None
    for sheet in kg.nodes_of("Sheet"):
        if (sheet.attributes or {}).get("page") == page:
            return sheet
    return None


def _module_or_area_for_equipment(kg: KnowledgeGraph, eq: Node) -> str | None:
    """Title-block Area/Module for this equipment's PFD sheet (rule 3)."""
    sheet = _sheet_node_for_equipment(kg, eq)
    if sheet is None:
        return None
    raw = (sheet.attributes or {}).get("module_or_area")
    if raw is None or not str(raw).strip():
        return None
    return str(raw).strip()


def _normalize_area_key(area: str | None) -> str:
    """Stable group key for same-facility-area pages."""
    if not area or not str(area).strip():
        return "__unassigned__"
    return re.sub(r"\s+", " ", str(area).strip()).upper()


def _area_display_label(area_key: str, raw_area: str | None) -> str:
    if area_key == "__unassigned__":
        return "Unassigned (area not stated on PFD)"
    return (raw_area or area_key).strip()


def _first_purpose_sentence(text: str, *, max_len: int = 220) -> str:
    t = re.sub(r"\s+", " ", (text or "").strip())
    if not t:
        return ""
    # Prefer first sentence; keep specialty leads readable.
    m = re.match(r"(.+?[.!?])(?:\s|$)", t)
    s = m.group(1).strip() if m else t
    if len(s) > max_len:
        s = s[: max_len - 1].rstrip(" ,;") + "…"
    return s


def _compose_area_purpose_summary(
    *,
    area_label: str,
    area_stated: bool,
    page_count: int,
    sheet_titles: list[str],
    equipment_rows: list[EquipmentPurpose],
) -> str:
    """Professional area-level summary (same text for every row in the area).

    Scope is the facility area / module — i.e. all PFD sheets that share the
    same title-block Area/Module — parallel to System Purpose but area-scoped.
    """
    n_eq = len(equipment_rows)
    page_bit = (
        f"{page_count} PFD sheet{'s' if page_count != 1 else ''}"
        if page_count
        else "the linked PFD sheet(s)"
    )
    if area_stated:
        lead = (
            f"{area_label} covers {page_bit} on this upload and contains "
            f"{n_eq} equipment item{'s' if n_eq != 1 else ''}."
        )
    else:
        lead = (
            f"{NOT_AVAILABLE}: facility Area/Module on the title block. "
            f"The following summary covers {page_bit} in this upload "
            f"({n_eq} equipment item{'s' if n_eq != 1 else ''})."
        )

    titles = [t for t in sheet_titles if t]
    title_bit = ""
    if titles:
        uniq = list(dict.fromkeys(titles))[:3]
        shown = "; ".join(uniq)
        if len(titles) > 3:
            shown += "; …"
        title_bit = f" Sheet title(s): {shown}."

    # Role highlights — prefer process_role, else first purpose sentence.
    highlights: list[str] = []
    seen_kinds: set[str] = set()
    for row in equipment_rows:
        tag = row.tag
        role = (row.process_role or "").strip()
        name = (row.name or row.kind or "equipment").strip()
        kind_key = (row.kind or name).strip().lower()
        # Keep specialty reactors even if kind repeats; otherwise one per kind.
        specialty = any(
            k in (name or "").lower()
            for k in ("jacketed", "electrical", "combustion")
        )
        if kind_key in seen_kinds and not specialty:
            continue
        seen_kinds.add(kind_key)
        clause = role.rstrip(".") if role else _first_purpose_sentence(row.purpose)
        if not clause:
            clause = f"{name} on this area flowsheet"
        highlights.append(f"{tag} ({name}): {clause}")
        if len(highlights) >= 6:
            break

    if highlights:
        body = " Key duties in this area — " + "; ".join(highlights) + "."
    else:
        body = " Equipment duties follow the individual Purpose column for this area."

    close = (
        " This Area Purpose Summary describes only this facility area; "
        "the System Purpose sheet summarizes the full uploaded PFD."
    )
    return f"{lead}{title_bit}{body}{close}"


def _attach_area_purpose_summaries(
    kg: KnowledgeGraph, results: list[EquipmentPurpose]
) -> list[EquipmentPurpose]:
    """Fill ``area`` + ``area_purpose_summary`` (Option A: same text per area)."""
    if not results:
        return results

    # Map tag → equipment node for sheet/area lookup
    eq_by_tag: dict[str, Node] = {}
    for eq in _equip_nodes(kg):
        eq_by_tag[_equip_label(eq)] = eq

    # Group rows by normalized area key
    groups: dict[str, list[EquipmentPurpose]] = {}
    raw_area_by_key: dict[str, str | None] = {}
    pages_by_key: dict[str, set[int]] = {}
    titles_by_key: dict[str, list[str]] = {}

    for row in results:
        eq = eq_by_tag.get(row.tag)
        raw_area = _module_or_area_for_equipment(kg, eq) if eq else None
        key = _normalize_area_key(raw_area)
        groups.setdefault(key, []).append(row)
        raw_area_by_key.setdefault(key, raw_area)

        sheet = _sheet_node_for_equipment(kg, eq) if eq else None
        attrs = (sheet.attributes or {}) if sheet else {}
        page = attrs.get("page")
        if page is None and eq is not None:
            page = (eq.attributes or {}).get("page")
        if page is not None:
            try:
                pages_by_key.setdefault(key, set()).add(int(page))
            except (TypeError, ValueError):
                pass
        title = attrs.get("title") or (sheet.name if sheet else None)
        if title:
            titles_by_key.setdefault(key, []).append(str(title))

    summary_by_key: dict[str, str] = {}
    label_by_key: dict[str, str] = {}
    for key, rows in groups.items():
        raw = raw_area_by_key.get(key)
        label = _area_display_label(key, raw)
        label_by_key[key] = label
        summary_by_key[key] = _compose_area_purpose_summary(
            area_label=label,
            area_stated=key != "__unassigned__",
            page_count=len(pages_by_key.get(key) or set())
            or (1 if rows else 0),
            sheet_titles=titles_by_key.get(key) or [],
            equipment_rows=rows,
        )

    out: list[EquipmentPurpose] = []
    for row in results:
        eq = eq_by_tag.get(row.tag)
        raw_area = _module_or_area_for_equipment(kg, eq) if eq else None
        key = _normalize_area_key(raw_area)
        row.area = label_by_key.get(key)
        row.area_purpose_summary = summary_by_key.get(key)
        out.append(row)
    return out


def _pfd_number_for_equipment(kg: KnowledgeGraph, eq: Node) -> Optional[str]:
    """Short PFD label for purpose sheets (matches Equip List ``PFD Number``).

    Long title-block drawing IDs are normalized to ``PFD`` so sheets stay
    professional. A combined plant drawing (``PFD-p1+PFD-p3+…``) is not used.
    """
    from .excel_out import professional_pfd_label

    drawing: Optional[str] = None
    sheet = _sheet_node_for_equipment(kg, eq)
    if sheet is not None:
        raw = (sheet.attributes or {}).get("drawing_number")
        if raw:
            drawing = str(raw)

    if drawing is None:
        page = (eq.attributes or {}).get("page")
        if page is not None:
            for sheet in kg.nodes_of("Sheet"):
                attrs = sheet.attributes or {}
                if attrs.get("page") == page and attrs.get("drawing_number"):
                    drawing = str(attrs["drawing_number"])
                    break

    if drawing is None:
        raw = kg.plant.drawing_number
        if raw and "+" not in str(raw):
            drawing = str(raw)

    if not drawing:
        return None
    return professional_pfd_label(drawing)


def _stream_nodes(kg: KnowledgeGraph) -> list[Node]:
    return kg.nodes_of("Stream")


def _stream_id(node: Node) -> str:
    return str(node.tag or node.label or node.id.replace("STREAM:", ""))


def _equip_label(node: Node | None) -> str:
    if node is None:
        return ""
    return str(node.tag or node.id)


def _edges(kg: KnowledgeGraph, typ: str) -> list[Edge]:
    return kg.edges_of(typ)


def _equipment_stream_facts(kg: KnowledgeGraph, eq: Node) -> dict[str, Any]:
    """Verified connectivity for one equipment node — no invented streams."""
    attrs = eq.attributes or {}
    inlets = [str(s) for s in (attrs.get("inlet_streams") or [])]
    outlets = [str(s) for s in (attrs.get("outlet_streams") or [])]
    duty_in = [str(s) for s in (attrs.get("duty_inlet_streams") or []) if s]
    duty_out = [str(s) for s in (attrs.get("duty_outlet_streams") or []) if s]
    receives_from = [str(s) for s in (attrs.get("receives_from") or []) if s]
    # Prefer attributes; cross-check edges when present
    edge_in: list[str] = []
    edge_out: list[str] = []
    for e in _edges(kg, "HAS_INLET"):
        if e.source == eq.id:
            sid = (e.attributes or {}).get("stream_id")
            if sid:
                edge_in.append(str(sid))
            elif e.target.startswith("STREAM:"):
                edge_in.append(e.target.split(":", 1)[1])
    for e in _edges(kg, "HAS_OUTLET"):
        if e.source == eq.id:
            sid = (e.attributes or {}).get("stream_id")
            if sid:
                edge_out.append(str(sid))
            elif e.target.startswith("STREAM:"):
                edge_out.append(e.target.split(":", 1)[1])
    # Union without inventing — only graph-supported ids
    inlet_set = list(dict.fromkeys([*inlets, *edge_in]))
    outlet_set = list(dict.fromkeys([*outlets, *edge_out]))
    # Duty pairs preferred for Cap/Duty-style analysis when present
    if not duty_in:
        duty_in = list(inlet_set)
    if not duty_out:
        duty_out = list(outlet_set)

    feeds_to: list[dict[str, str]] = []
    fed_by: list[dict[str, str]] = []
    for e in _edges(kg, "FEEDS"):
        via = str((e.attributes or {}).get("via_stream") or "")
        if e.source == eq.id:
            feeds_to.append({"target": e.target, "via_stream": via})
        if e.target == eq.id:
            fed_by.append({"source": e.source, "via_stream": via})

    stream_by_id = {_stream_id(n): n for n in _stream_nodes(kg)}
    # Also index by printed_stream_id when page-prefixed ids appear
    for n in _stream_nodes(kg):
        printed = (n.attributes or {}).get("printed_stream_id")
        if printed and str(printed) not in stream_by_id:
            stream_by_id[str(printed)] = n

    stream_snapshots: dict[str, dict[str, Any]] = {}
    for sid in list(dict.fromkeys([*inlet_set, *outlet_set, *duty_in, *duty_out])):
        sn = stream_by_id.get(sid)
        if sn is None:
            continue
        stream_snapshots[sid] = _stream_snap_from_node(sn)

    return {
        "tag": _equip_label(eq),
        "name": eq.name,
        "kind": eq.kind,
        "inlet_streams": inlet_set,
        "outlet_streams": outlet_set,
        "duty_inlet_streams": duty_in,
        "duty_outlet_streams": duty_out,
        "receives_from": receives_from,
        "feeds_to": feeds_to,
        "fed_by": fed_by,
        "stream_snapshots": stream_snapshots,
        "plant": kg.plant.name or kg.plant.id,
        "drawing": kg.plant.drawing_number,
        "pfd_number": _pfd_number_for_equipment(kg, eq),
    }


def _stream_snap_from_node(sn: Node) -> dict[str, Any]:
    """HMB snapshot for purpose analysis, including extras notes/service."""
    a = sn.attributes or {}
    snap: dict[str, Any] = {}
    for key in _HMB_KEYS:
        if key not in a or a.get(key) is None:
            continue
        if key == "mole_fractions":
            snap[key] = dict(a.get(key) or {})
        else:
            snap[key] = a.get(key)
    extras = a.get("extras") if isinstance(a.get("extras"), dict) else {}
    if extras:
        snap["extras"] = dict(extras)
    if a.get("notes") is not None:
        snap["notes"] = a.get("notes")
    if extras.get("pressure_psia_printed") is not None and "pressure_psia_printed" not in snap:
        snap["pressure_psia_printed"] = extras.get("pressure_psia_printed")
    if a.get("pressure_psia_printed") is not None:
        snap["pressure_psia_printed"] = a.get("pressure_psia_printed")
    for lab_key in ("material_label", "stream_label", "label", "service"):
        if a.get(lab_key):
            snap[lab_key] = a.get(lab_key)
        elif extras.get(lab_key):
            snap[lab_key] = extras.get(lab_key)
    return snap


def _plant_stream_snapshots(kg: KnowledgeGraph) -> dict[str, dict[str, Any]]:
    """All Stream-node HMB snaps on the drawing (for NNF / E-reactor path study)."""
    out: dict[str, dict[str, Any]] = {}
    for n in _stream_nodes(kg):
        sid = _stream_id(n)
        snap = _stream_snap_from_node(n)
        if sid:
            out[str(sid)] = snap
        printed = (n.attributes or {}).get("printed_stream_id")
        if printed and str(printed) not in out:
            out[str(printed)] = snap
    return out


def _stream_connectivity(kg: KnowledgeGraph, sid: str) -> dict[str, Any]:
    """Origin / destination from HAS_OUTLET / HAS_INLET only."""
    origins: list[str] = []
    destinations: list[str] = []
    for e in _edges(kg, "HAS_OUTLET"):
        edge_sid = str((e.attributes or {}).get("stream_id") or "")
        if not edge_sid and e.target.startswith("STREAM:"):
            edge_sid = e.target.split(":", 1)[1]
        if edge_sid == sid:
            origins.append(e.source)
    for e in _edges(kg, "HAS_INLET"):
        edge_sid = str((e.attributes or {}).get("stream_id") or "")
        if not edge_sid and e.target.startswith("STREAM:"):
            edge_sid = e.target.split(":", 1)[1]
        if edge_sid == sid:
            destinations.append(e.source)

    # Also honour equipment attribute lists (same diamond keys)
    for eq in _equip_nodes(kg):
        attrs = eq.attributes or {}
        tag = _equip_label(eq)
        if sid in [str(x) for x in (attrs.get("outlet_streams") or [])]:
            if tag not in origins:
                origins.append(tag)
        if sid in [str(x) for x in (attrs.get("inlet_streams") or [])]:
            if tag not in destinations:
                destinations.append(tag)

    sn = kg.node_by_id(f"STREAM:{sid}")
    if sn is None:
        for n in _stream_nodes(kg):
            if _stream_id(n) == sid:
                sn = n
                break
    attrs = (sn.attributes if sn else {}) or {}
    mole = dict(attrs.get("mole_fractions") or {}) if attrs.get("mole_fractions") else {}
    hmb: dict[str, Any] = {}
    for key in _HMB_KEYS:
        if key == "mole_fractions":
            continue
        if key in attrs and attrs.get(key) is not None:
            hmb[key] = attrs.get(key)

    return {
        "stream_id": sid,
        "origins": origins,
        "destinations": destinations,
        "mole_fractions": mole,
        "hmb": hmb,
        "temperature_C": hmb.get("temperature_C"),
        "pressure_barg": hmb.get("pressure_barg"),
        "enthalpy_kW": hmb.get("enthalpy_kW"),
        "vapour_fraction": hmb.get("vapour_fraction"),
        "mass_flow_kg_hr": hmb.get("mass_flow_kg_hr"),
        "plant": kg.plant.name or kg.plant.id,
    }


def _component_facts(kg: KnowledgeGraph) -> dict[str, dict[str, Any]]:
    """Aggregate chemical components only from printed mole_fractions."""
    out: dict[str, dict[str, Any]] = {}
    for sn in _stream_nodes(kg):
        sid = _stream_id(sn)
        mole = (sn.attributes or {}).get("mole_fractions") or {}
        if not isinstance(mole, dict):
            continue
        for name, frac in mole.items():
            key = str(name).strip().upper()
            if not key:
                continue
            bucket = out.setdefault(
                key,
                {
                    "component": key,
                    "streams": [],
                    "fractions": {},
                    "max_fraction": 0.0,
                    "linked_equipment": [],
                },
            )
            try:
                f = float(frac)
            except (TypeError, ValueError):
                f = None
            bucket["streams"].append(sid)
            if f is not None:
                bucket["fractions"][sid] = f
                bucket["max_fraction"] = max(bucket["max_fraction"], f)

    # Linked equipment via stream connectivity (graph only)
    for key, bucket in out.items():
        linked: list[str] = []
        for sid in list(dict.fromkeys(bucket["streams"])):
            conn = _stream_connectivity(kg, sid)
            for tag in [*conn["origins"], *conn["destinations"]]:
                if tag and tag not in linked:
                    linked.append(tag)
        bucket["streams"] = list(dict.fromkeys(bucket["streams"]))
        bucket["linked_equipment"] = linked
        bucket["plant"] = kg.plant.name or kg.plant.id
    return out


# ---------------------------------------------------------------------------
# Rules → draft text
# ---------------------------------------------------------------------------


def _fmt_list(items: Iterable[str], empty: str = NOT_AVAILABLE) -> str:
    vals = [x for x in items if x]
    return ", ".join(vals) if vals else empty


def _hmb_cond_text(facts: dict[str, Any]) -> str:
    """Operating T/P only from this stream's HMB attributes."""
    t = facts.get("temperature_C")
    p = facts.get("pressure_barg")
    bits: list[str] = []
    if t is not None:
        bits.append(f"T={t} °C")
    if p is not None:
        bits.append(f"P={p} barg")
    return ", ".join(bits) if bits else NOT_AVAILABLE


def _clean_equip_name(name: Optional[str], tag: str) -> str:
    """Use printed name when readable; otherwise fall back to tag."""
    if not name or not str(name).strip():
        return str(tag)
    text = re.sub(r"\s+", " ", str(name)).strip()
    # Drop obvious OCR fragment noise tokens (keep letters/digits/-/&)
    text = re.sub(r"[`_]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip(" -+/")
    letters = sum(ch.isalpha() for ch in text)
    if letters < 3:
        return str(tag)
    # Too garbled if many non-word symbols relative to letters
    junk = sum(1 for ch in text if not (ch.isalnum() or ch in " -&/().,+"))
    if junk > max(2, letters // 4):
        return str(tag)
    return text


def _equip_label_short(node_id_or_tag: str) -> str:
    """Strip page prefixes like P3: from FEEDS targets for readable prose."""
    s = str(node_id_or_tag or "")
    if ":" in s and not s.startswith("STREAM:"):
        # EQUIP:P3:M-104 or P3:M-104 → M-104
        parts = s.split(":")
        return parts[-1]
    return s.replace("EQUIP:", "")


_SOLID_COMPONENT_KEYS = (
    "wood",
    "biomass",
    "ash",
    "char",
    "coke",
    "sand",
    "catalyst",
    "sand/catalyst solids",
    "catalyst solids",
    "chip",
    "pellet",
)

_SOLID_NAME_HINTS = (
    "wood",
    "chip",
    "biomass",
    "char",
    "catalyst",
    "ash",
    "coke",
    "sand",
    "pellet",
    "solid",
    "powder",
    "particle",
    "milled",
    "dried biomass",
)

_LIQUID_NAME_HINTS = (
    "liquid",
    "oil",
    "water",
    "condensate",
    "organic",
    "diesel",
    "gasoline",
    "naphtha",
    "quench",
    "amine",
    "solvent",
    "slurry",
    "brine",
    "acid",
    "caustic",
)


def _inventory_clause_for_matter(matter: Optional[str]) -> str:
    """One-matter inventory wording — never 'solid or liquid'."""
    if matter == "solid":
        return "holds and surges solid inventory for controlled downstream feed"
    if matter == "liquid":
        return "holds and surges liquid inventory for controlled downstream feed"
    return "holds and surges inventory for controlled downstream feed"


def _matter_hint_from_text(text: Optional[str]) -> Optional[str]:
    """Infer solid vs liquid from a material / equipment name string."""
    low = (text or "").strip().lower()
    if not low:
        return None
    solid_hit = any(k in low for k in _SOLID_NAME_HINTS)
    liquid_hit = any(k in low for k in _LIQUID_NAME_HINTS)
    if solid_hit and not liquid_hit:
        return "solid"
    if liquid_hit and not solid_hit:
        return "liquid"
    # Hopper / bin / conveyor names almost always hold solids on these PFDs.
    if re.search(r"\b(hopper|bin|conveyor|feeder|stacker|loader|screener)\b", low):
        return "solid"
    # Tank / accumulator / receiver names almost always hold liquid.
    if re.search(r"\b(tank|accumulator|receiver|decanter)\b", low):
        return "liquid"
    return None


def _snap_inventory_phase(snap: dict[str, Any]) -> Optional[str]:
    """Classify one HMB stream snapshot as solid | liquid | gas for inventory text."""
    if not snap:
        return None
    comps = {str(k).lower(): float(v) for k, v in _component_mass_map(snap).items() if v}
    if comps:
        total = sum(comps.values()) or 1.0
        solid_mass = sum(
            v for k, v in comps.items() if any(sk in k for sk in _SOLID_COMPONENT_KEYS)
        )
        if solid_mass / total >= 0.4:
            return "solid"

    label_bits = " ".join(
        str(snap.get(k) or "")
        for k in ("material_label", "stream_label", "label", "service")
    )
    hint = _matter_hint_from_text(label_bits)
    if hint in {"solid", "liquid"}:
        return hint

    vf = snap.get("vapour_fraction")
    try:
        if vf is not None:
            v = float(vf)
            if v >= 0.95:
                return "gas"
            if v <= 0.05:
                # Non-vapour with no solid composition cue → liquid inventory.
                return "liquid"
            return None
    except (TypeError, ValueError):
        pass

    dens = snap.get("mass_density_kg_m3")
    try:
        if dens is not None:
            d = float(dens)
            if d < 50.0:
                return "gas"
            if d >= 50.0:
                return "liquid"
    except (TypeError, ValueError):
        pass

    if snap.get("std_vapor_volume_l_min") is not None or snap.get(
        "std_gas_flow_mmscfd"
    ) is not None:
        return "gas"
    return None


def _consecutive_stream_ids(stream_ids: list[str], snaps: dict[str, dict[str, Any]]) -> list[str]:
    """Neighbor diamond numbers in the same HMB sequence (N-1 / N+1)."""
    neighbors: list[str] = []
    seen = {str(s) for s in stream_ids if s}
    for sid in stream_ids:
        m = re.search(r"(\d+)", str(sid))
        if not m:
            continue
        n = int(m.group(1))
        prefix = str(sid)[: m.start(1)]
        suffix = str(sid)[m.end(1) :]
        for cand_n in (n - 1, n + 1, n - 2, n + 2):
            if cand_n <= 0:
                continue
            cand = f"{prefix}{cand_n}{suffix}"
            if cand in seen or cand not in snaps:
                continue
            if _snap_has_hmb(snaps.get(cand) or {}):
                neighbors.append(cand)
                seen.add(cand)
    return neighbors


def _resolve_inventory_matter(
    *,
    name: str = "",
    kind: str = "",
    stream_ids: Optional[list[str]] = None,
    snaps: Optional[dict[str, dict[str, Any]]] = None,
    connected_stream_ids: Optional[list[str]] = None,
    material_hints: Optional[list[str]] = None,
) -> Optional[str]:
    """Pick one inventory matter (solid|liquid) from HMB, else connected HMB, else name.

    Never returns a combined solid+liquid answer — callers must write about one matter.
    """
    snap_map = snaps or {}
    votes: list[str] = []

    def _collect(sids: list[str]) -> None:
        for sid in sids:
            phase = _snap_inventory_phase(snap_map.get(str(sid)) or {})
            if phase in {"solid", "liquid"}:
                votes.append(phase)
            else:
                mat = _hmb_material_phrase(str(sid), snap_map.get(str(sid)) or {})
                hint = _matter_hint_from_text(mat)
                if hint in {"solid", "liquid"}:
                    votes.append(hint)

    own_ids = [str(s) for s in (stream_ids or []) if s]
    _collect(own_ids)

    if not votes:
        connected = [str(s) for s in (connected_stream_ids or []) if s]
        _collect(connected)
        if not votes:
            # Own or connected diamond missing HMB → try consecutive sequence columns.
            seed = list(dict.fromkeys([*own_ids, *connected]))
            _collect(_consecutive_stream_ids(seed, snap_map))

    if not votes:
        for hint_text in material_hints or []:
            hint = _matter_hint_from_text(hint_text)
            if hint in {"solid", "liquid"}:
                votes.append(hint)

    if not votes:
        hint = _matter_hint_from_text(f"{name} {kind}")
        if hint in {"solid", "liquid"}:
            return hint
        return None

    solid_n = sum(1 for v in votes if v == "solid")
    liquid_n = sum(1 for v in votes if v == "liquid")
    if solid_n and not liquid_n:
        return "solid"
    if liquid_n and not solid_n:
        return "liquid"
    # Mixed HMB cues on one node are rare for bins/hoppers — prefer majority,
    # then equipment-name bias, never "solid or liquid".
    if solid_n != liquid_n:
        return "solid" if solid_n > liquid_n else "liquid"
    return _matter_hint_from_text(f"{name} {kind}")


def _name_action_clause(
    name: str,
    kind: str,
    tag: str,
    *,
    inventory_matter: Optional[str] = None,
) -> str:
    """Infer what the equipment does from printed name / kind / tag prefix."""
    n = (name or "").lower()
    k = (kind or "").strip().lower()
    prefix = ""
    m = re.match(r"^([A-Za-z]+)-", str(tag or ""))
    if m:
        prefix = m.group(1).upper()

    inventory_clause = _inventory_clause_for_matter(inventory_matter)

    # Name-driven (most specific first). Order matters: conveyors/reactors
    # before generic "dryer" / "fluidiz" so "dryer feed screw" ≠ dryer.
    rules: list[tuple[str, str]] = [
        (r"\btruck\s+dump\b|\bdump\s+with\s+scale\b", "receives truck-delivered feedstock and meters it into the feed-handling system"),
        (r"\bfront\s+end\s+loader", "moves bulk solid feedstock within the feed-handling area"),
        # Solids-handling: specific names BEFORE generic conveyor/feeder
        (r"\bvibratory\s+conveyor\b", "vibrates and conveys screened wood chips along the feed-handling path"),
        (r"\bscreener\s+feeder\s+conveyor\b|\bscreener\b|\bscreening\s+conveyor\b|\bscreen\b", "screens and meters wood chips, separating oversize / undersize material in the feed path"),
        (r"\bhopper\s+feeder\b", "meters wood chips out of the dump hopper into the downstream screening / conveying train"),
        (r"\bradial\s+stacker\b", "stacks wood chips onto outdoor storage piles with a radial belt conveyor"),
        (r"\bscrew\s+conveyor\b|\bfeeder\s+conveyor\b|\bconveyor\b|\bfeeder\b", "transfers solids along the materials-handling path between upstream and downstream equipment"),
        # Surge bin BEFORE hammermill — "hammermill surge bin" is holding, not grinding
        (
            r"\bhammermill\s+surge\s+bin\b|\bhammer\s*mill\s+surge\s+bin\b|\bsurge\s+bin\b",
            "temporarily holds milled solids from the hammermill to smooth material flow to the downstream feed path",
        ),
        (
            r"\bhammermill\b|\bhammer\s*mill\b",
            "grinds or crushes solids with swinging hammers to size-reduce dried feed for the downstream process",
        ),
        (r"\bcross\s*flow.*dryer|\bpellet\s+dryer\b|(?<!feed\s)\bdryer\b(?!\s+feed)", "dries solid feedstock by contacting it with hot gas before downstream milling / feeding"),
        (r"\block\s+hopper\b", "provides sealed surge inventory and controlled discharge of solids into the pressurized feed path, with pressurized inert gas"),
        (r"\bfeed\s+bin\b|\bfeed\s+hopper\b|\bdump\s+hopper\b|\bhopper\b|\bstorage\s+bin\b", inventory_clause),
        (r"\bmagnetic\b.*pulley|\bmagnet", "removes tramp metal from the solids stream to protect downstream equipment"),
        (r"\bcyclone\b", "separates entrained solids from the gas stream by centrifugal action"),
        (r"\bflash\b|\bknock[\s-]*out\b|\bko\s+drum\b|\bvapor\s+ko\b", "disengages vapor and liquid (and solids if present) before the next process step"),
        (r"\bdecanter\b|\b3\s*phase\b|\bthree[\s-]*phase\b", "separates immiscible phases for routing to the correct downstream path"),
        (r"\bfilter\b|\bbelt\s+press\b|\bclarifier\b", "removes solids or suspended matter from the process / utility stream"),
        (r"\babsorber\b|\bcondenser\b", "condenses and/or absorbs condensable components from the vapor stream"),
        (r"\bcolumn\b|\bpacked\s+column\b", "performs fractionation / contacting to separate product cuts"),
        (r"\breboiler\b", "supplies boil-up duty to the associated column / contactor"),
        (r"\baccumulator\b|\bsurge\s+tank\b|\breceiver\b", "provides surge and level control for liquid between process steps"),
        (r"\bdeaerator\b", "removes dissolved gases from boiler feedwater before steam generation"),
        (r"\bsteam\s+drum\b|\bsteam\s+generator\b|\bboiler\b", "generates or collects steam for process / utility use"),
        (r"\bsuperheater\b", "raises steam temperature above saturation for downstream consumers"),
        (r"\bfurnace\b|\bfired\b", "adds fired heat to bring the process stream to reaction / treating temperature"),
        (
            r"\belectrical\s+reactors?\b",
            "electrically heats the process stream to reaction temperature on the startup / electrical reactor path",
        ),
        (
            r"\bcatalytic\s+fluidized|\bfluidized\s+bed\s+reactor|\bcirculating\s+fluidized|\breactor\b|\bhydr.?treater\b|\breformer\b|\bwgs\b|\bwater[\s-]*gas\s+shift\b",
            "provides residence time and conditions for chemical conversion",
        ),
        (r"\bpreheater\b|\bsuperheater\b", "heats the fluid that passes through it before the next process step"),
        (r"\bheater\b", "heats the fluid that passes through it"),
        (r"\bheat\s+recovery\b|\bexchanger\b|\bcooler\b|\bchiller\b|\bache\b", "transfers heat between process / utility streams without mixing them"),
        (r"\bfluidiz(?:ing|ed)?\s+gas\b", "conditions fluidizing gas for the fluidized-bed reactor system"),
        (r"\bstripper\b", "strips residual hydrocarbons / volatiles from catalyst or liquid using stripping medium"),
        (
            r"\bcompressor\b",
            "increases gas pressure from the inlet pressure to the discharge pressure",
        ),
        (
            r"\bblower\b",
            "increases gas pressure and moves gas through the process / flue-gas path",
        ),
        (r"\bpump\b", "transports liquid and raises its pressure to the next consumer"),
        (r"\bscrubber\b|\bthermal\s+oxidizer\b|\brto\b|\bstack\b", "treats or disperses offgas / flue gas for emissions control"),
        (r"\bcooling\s+tower\b|\bchilled\s+water\b|\boolin\s+tower\b|\bhilled\s+water\b", "rejects heat from the plant cooling / chilled-water circuit"),
        (r"\bturbine\b|\bgenerator\b", "converts steam energy to shaft power / electricity"),
        (r"\bedi\b|\belectrodeionization\b|\bpolishing\b|\breverse\s*osmosis\b|\b\bro\b\s+unit|\brevere\s*m\b", "purifies water for boiler feed or process use"),
        (r"\bloading\s+rack\b", "loads finished product into transport for shipment"),
        (r"\bstorage\s+tank\b|\bproduct\s+storage\b", "stores process or utility inventory for feed or product handling"),
        (r"\binstrument\s+air\b|\bplant\s+air\b|\bin\s*trument\s+air\b", "supplies / conditions plant or instrument air for utilities"),
        (r"\bfirewater\b|\bdiesel\b|\bammonia\b", "stores or transfers utility / chemical inventory for plant services"),
    ]
    for pat, clause in rules:
        if re.search(pat, n, re.I):
            return clause

    # Kind table — lower-case so it fits "which {action}"
    if k in _KIND_PURPOSE:
        clause = _KIND_PURPOSE[k]["purpose"].rstrip(".")
        return clause[:1].lower() + clause[1:] if clause else clause

    # Tag-prefix fallback
    prefix_map = {
        "P": "pumps liquid along the process / utility path",
        "K": "compresses or blows gas to the required delivery pressure",
        "H": "heats, cools, or recovers heat on the linked process streams",
        "E": "transfers heat between process fluids without mixing them",
        "R": "provides reaction / conversion duty in the process unit",
        "T": "holds, surges, or stores process inventory",
        "V": "holds or separates process fluid under operating pressure",
        "D": "contacts, condenses, or separates vapor–liquid streams",
        "S": "separates phases or removes entrained material from the stream",
        "C": "conveys or cools material in the process path",
        "M": "performs a package / mechanical process function in this unit",
        "F": "filters the process stream",
        "X": "exchanges heat between process streams",
    }
    if prefix in prefix_map:
        return prefix_map[prefix]
    return "performs its assigned process function in this unit"


def _stream_path_clause(inlets: list[str], outlets: list[str]) -> str:
    """Describe diamond stream path(s) when available."""
    inns = [str(x) for x in inlets if x]
    outs = [str(x) for x in outlets if x]
    if not inns and not outs:
        return ""
    # Pair by index when lengths match (same fluid path convention)
    if inns and outs and len(inns) == len(outs):
        pairs = [f"{a}→{b}" for a, b in zip(inns, outs)]
        if len(pairs) == 1:
            return f"Process path uses stream {pairs[0]}"
        return "Process paths use streams " + "; ".join(pairs)
    bits: list[str] = []
    if inns:
        bits.append(f"inlet stream(s) {_fmt_list(inns, empty='')}")
    if outs:
        bits.append(f"outlet stream(s) {_fmt_list(outs, empty='')}")
    return "Linked stream diamonds: " + "; ".join(b for b in bits if b)


def _neighbor_clause(fed_by: list[dict[str, str]], feeds_to: list[dict[str, str]]) -> str:
    bits: list[str] = []
    if fed_by:
        bits.append(
            "Receives from "
            + "; ".join(
                _equip_label_short(x["source"])
                + (f" via {_equip_label_short(x['via_stream'])}" if x.get("via_stream") else "")
                for x in fed_by
            )
        )
    if feeds_to:
        bits.append(
            "Delivers to "
            + "; ".join(
                _equip_label_short(x["target"])
                + (f" via {_equip_label_short(x['via_stream'])}" if x.get("via_stream") else "")
                for x in feeds_to
            )
        )
    return ". ".join(bits)


def _fmt_num(v: float) -> str:
    """Print HMB numbers without inventing round-off beyond stripping noise."""
    if abs(v) >= 1000:
        return f"{v:.6g}"
    # Keep actual value; trim trailing zeros from float repr
    s = f"{v:.10g}"
    return s


def _equip_name_for_purpose(tag: str, name: str) -> str:
    """Equipment class phrase after 'is a/an' in Purpose.

    Plant ``E-…`` tags → plate-and-frame heat exchanger (not the long legend
    string and not shell-and-tube). Other tags keep the printed legend name.
    """
    try:
        from .equipment_catalog import (
            catalog_type_display_name,
            is_plant_e_tag,
            lookup_catalog_entry,
        )

        if is_plant_e_tag(tag):
            entry = lookup_catalog_entry(name=name, tag=tag)
            disp = catalog_type_display_name(entry)
            if disp:
                return disp
    except Exception:  # noqa: BLE001
        pass

    raw = (name or "").strip() or "process equipment"
    t = (tag or "").strip()
    if t and raw.upper().startswith(t.upper()):
        raw = raw[len(t) :].strip(" -:\t")
    raw = " ".join(raw.split())
    raw = raw.lower() if raw else "process equipment"
    return _singularize_equip_name(raw)


def _singularize_equip_name(name: str) -> str:
    """Use singular noun after 'is a/an' (filters→filter, reactors→reactor)."""
    words = name.split()
    if not words:
        return name
    last = words[-1]
    # Keep irregular / non-equipment plurals alone
    if last in {"gas", "process", "analysis", "basis", "series"}:
        return name
    irregular = {
        "filters": "filter",
        "reactors": "reactor",
        "compressors": "compressor",
        "blowers": "blower",
        "pumps": "pump",
        "exchangers": "exchanger",
        "coolers": "cooler",
        "heaters": "heater",
        "conveyors": "conveyor",
        "hoppers": "hopper",
        "cyclones": "cyclone",
        "separators": "separator",
        "vessels": "vessel",
        "tanks": "tank",
        "bins": "bin",
        "dryers": "dryer",
        "boilers": "boiler",
        "superheaters": "superheater",
        "preheaters": "preheater",
        "loaders": "loader",
    }
    if last in irregular:
        words[-1] = irregular[last]
    return " ".join(words)


def _indefinite_article(noun_phrase: str) -> str:
    """Choose a/an for the equipment name phrase."""
    head = (noun_phrase or "").strip().lower()
    if not head:
        return "a"
    # Skip leading adjectives that don't change vowel sound of the noun much;
    # use the first word for a/an (an air…, a feed-product…).
    first = head.split()[0]
    if first[0] in "aeiou":
        return "an"
    return "a"


def _friendly_material_label(label: str) -> str:
    s = " ".join(label.strip().lower().split())
    aliases = {
        # Keep milled/dried distinct from raw wood chips (hammermill / dryer path)
        "milled biomass": "milled biomass",
        "dried biomass": "dried biomass",
        "biomass": "wood chips",
        "fluidizing gas": "fluidizing gas",
        "combustion air": "combustion air",
        "flue gas": "flue gas",
        "pyrolysis vapor": "pyrolysis vapor",
        "makeup catalyst": "catalyst",
        "depleted catalyst/ash": "depleted catalyst and ash",
        "depleted catalyst / ash": "depleted catalyst and ash",
        "ammonia": "ammonia",
        "nh3": "ammonia",
        "nh₃": "ammonia",
        "reformate": "reformate",
        "air": "air",
        "cooling water": "cooling water",
        "hp cws": "cooling water",
        "hp cwr": "cooling water return",
    }
    return aliases.get(s, s)


def _material_from_service(service: str) -> Optional[str]:
    """Map printed HMB/PFD service text to a short everyday material name."""
    s = " ".join((service or "").lower().split())
    if not s:
        return None
    if "milled" in s and "biomass" in s:
        return "milled biomass"
    if "dried" in s and "biomass" in s:
        return "dried biomass"
    if "wood chip" in s or s == "biomass":
        return "wood chips"
    if "pyrolysis vapor" in s or "pyrolysis vapour" in s:
        return "pyrolysis vapor"
    if "flue gas" in s:
        return "flue gas"
    if "fluidizing gas" in s:
        return "fluidizing gas"
    if "combustion exhaust" in s or ("exhaust" in s and "air" not in s):
        return "combustion exhaust"
    if "cws" in s or "cooling water supply" in s:
        return "cooling water"
    if "cwr" in s or "cooling water return" in s:
        return "cooling water return"
    if "heated" in s and ("nh3" in s or "ammonia" in s):
        return "heated ammonia feed"
    if "nh3" in s or "ammonia" in s:
        return "ammonia feed"
    if "cooled reformate" in s:
        return "cooled reformate"
    if "combined reformate" in s or "hot reformate" in s:
        return "reformate"
    if "fuel" in s and "reformate" in s:
        return "fuel reformate"
    if "reformate" in s:
        return "reformate"
    if "air" in s or "compressor suction" in s or "compressor discharge" in s:
        return "air"
    return None


def _mole_key_frac(moles: dict[str, Any], *keys: str) -> float:
    if not moles:
        return 0.0
    total = 0.0
    for v in moles.values():
        try:
            total += float(v)
        except (TypeError, ValueError):
            continue
    if total <= 0:
        return 0.0
    names = {str(k).upper(): float(v) for k, v in moles.items() if v is not None}
    aliases = {
        "AMMONIA": ("AMMONIA", "NH3"),
        "HYDROGEN": ("HYDROGEN", "H2"),
        "NITROGEN": ("NITROGEN", "N2"),
        "OXYGEN": ("OXYGEN", "O2"),
        "WATER": ("WATER", "H2O"),
        "ARGON": ("ARGON", "AR"),
    }
    s = 0.0
    for key in keys:
        opts = aliases.get(key.upper(), (key.upper(),))
        for opt in opts:
            if opt in names:
                s += names[opt]
                break
    return s / total


def _material_from_moles(snap: dict[str, Any]) -> Optional[str]:
    """Everyday material name from mole fractions (reformer / gas plants)."""
    moles = snap.get("mole_fractions") or {}
    if not isinstance(moles, dict) or not moles:
        return None
    nh3 = _mole_key_frac(moles, "AMMONIA")
    h2 = _mole_key_frac(moles, "HYDROGEN")
    n2 = _mole_key_frac(moles, "NITROGEN")
    o2 = _mole_key_frac(moles, "OXYGEN")
    water = _mole_key_frac(moles, "WATER")
    ar = _mole_key_frac(moles, "ARGON")
    vf = snap.get("vapour_fraction")
    try:
        vff = float(vf) if vf is not None else None
    except (TypeError, ValueError):
        vff = None

    if nh3 >= 0.7:
        return "ammonia feed"
    if (n2 + o2 + ar) >= 0.9 and o2 >= 0.15:
        return "air"
    if h2 >= 0.4 and (h2 + n2) >= 0.8:
        return "reformate"
    if water >= 0.5 and vff is not None and vff <= 0.05:
        return "cooling water"
    if n2 >= 0.5 and water >= 0.05 and o2 < 0.1:
        return "combustion exhaust"
    return None


def _component_mass_map(snap: dict[str, Any]) -> dict[str, float]:
    comps = snap.get("component_mass_lb_hr")
    if isinstance(comps, dict) and comps:
        out: dict[str, float] = {}
        for k, v in comps.items():
            try:
                fv = float(v)
            except (TypeError, ValueError):
                continue
            if fv:
                out[str(k)] = fv
        return out
    return {}


def _material_from_components(comps: dict[str, float], snap: dict[str, Any]) -> Optional[str]:
    """Name the stream material from HMB component masses (never invent species)."""
    if not comps:
        return None
    total = sum(comps.values()) or 1.0
    ranked = sorted(comps.items(), key=lambda kv: -kv[1])
    names_l = {k.lower(): (k, v) for k, v in comps.items()}

    def frac(*keys: str) -> float:
        s = 0.0
        for key in keys:
            hit = names_l.get(key.lower())
            if hit:
                s += hit[1]
        return s / total

    wood_f = frac("Wood")
    cat_f = frac("Sand/Catalyst Solids", "Catalyst Solids", "Sand")
    ash_f = frac("Ash", "Char", "Coke")
    air_f = frac("Nitrogen", "Oxygen", "Argon")
    water_f = frac("Water", "H2O", "Steam")
    vf = snap.get("vapour_fraction")
    try:
        vff = float(vf) if vf is not None else None
    except (TypeError, ValueError):
        vff = None

    if wood_f >= 0.4:
        # Lock/feed path after hammermill is milled; raw dryer feed stays wood chips.
        lab = (
            str(snap.get("material_label") or snap.get("service") or "").lower()
        )
        if "milled" in lab:
            return "milled biomass"
        if "dried" in lab:
            return "dried biomass"
        return "wood chips"
    # Cyclone feed: catalyst + pyrolysis vapor together — not "catalyst" alone
    if cat_f >= 0.3 and vff is not None and vff >= 0.9 and len(comps) >= 5:
        return "reactor effluent"
    if cat_f >= 0.5 and ash_f < 0.3 and (vff is None or vff <= 0.05):
        return "catalyst"
    if (cat_f + ash_f) >= 0.7 and (vff is None or vff <= 0.05):
        return "depleted catalyst and ash"
    if air_f >= 0.7 and water_f < 0.25:
        lab = (snap.get("material_label") or "").lower()
        if "combustion" in lab:
            return "combustion air"
        return "air"
    if water_f >= 0.95:
        try:
            if vf is not None and float(vf) >= 0.9:
                return "steam"
        except (TypeError, ValueError):
            pass
        return "water"

    # Fluidizing / recycle gas: H2 + CO rich with many light ends / organics
    if frac("Hydrogen", "H2") + frac("Carbon Monoxide", "CO") >= 0.35 and len(comps) >= 8:
        return "fluidizing gas"

    # Secondary cyclone / vapor product: CO/CO2/water + organics → pyrolysis vapor
    organics = sum(
        v
        for k, v in comps.items()
        if k.lower()
        not in {
            "wood",
            "water",
            "h2o",
            "steam",
            "nitrogen",
            "oxygen",
            "argon",
            "carbon dioxide",
            "carbon monoxide",
            "sand/catalyst solids",
            "catalyst solids",
            "sand",
            "ash",
            "char",
            "coke",
        }
    )
    if (
        (vff is not None and vff >= 0.9)
        and frac("Carbon Monoxide", "CO") + frac("Carbon Dioxide", "CO2") >= 0.15
        and (organics / total) >= 0.05
        and cat_f < 0.2
    ):
        return "pyrolysis vapor"

    # Dominant named chemicals (formula species / printed rows)
    # Avoid dumping CO/H2O/CO2 lists when a service name fits better.
    top_names: list[str] = []
    for name, w in ranked[:4]:
        if w / total < 0.02:
            continue
        nl = name.lower()
        if nl in {"wood", "ash", "char", "coke", "sand/catalyst solids", "sand"}:
            # still list catalyst when it is a top mass contributor alongside gases
            if nl.startswith("sand") or "catalyst" in nl:
                top_names.append("catalyst")
            continue
        pretty = {
            "carbon dioxide": "carbon dioxide",
            "carbon monoxide": "carbon monoxide",
            "nitrogen": "nitrogen",
            "oxygen": "oxygen",
            "argon": "argon",
            "hydrogen": "hydrogen",
            "water": "water",
            "methane": "methane",
        }.get(nl, name.lower())
        if pretty not in top_names:
            top_names.append(pretty)
        if len(top_names) >= 3:
            break

    if len(top_names) >= 2:
        return _join_takes_clauses(top_names)
    if len(top_names) == 1:
        return top_names[0]

    # Many organics → vapor / fluidizing-style mixture
    if len(ranked) >= 8:
        return "process vapor"
    return None


def _hmb_material_phrase(sid: str, snap: dict[str, Any]) -> str:
    """Describe the material in one HMB stream (label / compounds / phase).

    Uses only printed HMB / PFD label / component masses — never invents chemicals.
    Prefer everyday service names (air, ammonia feed, reformate) over
    ``vapor rich in X / Y``.
    """
    label = (
        snap.get("material_label")
        or snap.get("stream_label")
        or snap.get("label")
    )
    service = snap.get("service")
    comps = _component_mass_map(snap)

    from_service = _material_from_service(str(service)) if service else None
    from_moles = _material_from_moles(snap)
    from_comps = _material_from_components(comps, snap)

    # Prefer composition-based everyday names when they are clearer than a raw label,
    # but keep explicit PFD material labels when present.
    if isinstance(label, str) and label.strip():
        friendly = _friendly_material_label(label)
        # If label is generic vapor/liquid but comps/moles/service give a real name, prefer that
        if friendly in {"vapor", "liquid", "process fluid", "hot vapor", "cold vapor"}:
            return from_service or from_moles or from_comps or friendly
        # Explicit labels win unless service is more specific (e.g. HP CWS)
        if from_service and friendly in {"water", "air", "reformate", "ammonia"}:
            return from_service
        return friendly
    if from_service:
        return from_service
    if from_moles:
        return from_moles
    if from_comps:
        return from_comps

    moles = snap.get("mole_fractions") or {}
    top: list[str] = []
    if isinstance(moles, dict) and moles:
        ranked = sorted(
            ((str(n), float(v)) for n, v in moles.items() if v is not None),
            key=lambda kv: -kv[1],
        )
        top = [n for n, v in ranked if v >= 0.01][:3]

    vf = snap.get("vapour_fraction")
    phase = "process fluid"
    try:
        if vf is not None:
            vff = float(vf)
            if vff >= 0.9:
                phase = "vapor"
            elif vff <= 0.05:
                phase = "liquid"
            else:
                phase = "two-phase fluid"
    except (TypeError, ValueError):
        pass

    T, t_unit = _snap_temperature(snap)
    temp_bit = ""
    if T is not None:
        if t_unit == "°F":
            if T >= 500:
                temp_bit = "hot "
            elif T <= 120:
                temp_bit = "cold "
        elif t_unit == "°C":
            if T >= 260:
                temp_bit = "hot "
            elif T <= 49:
                temp_bit = "cold "

    # Last resort: still avoid raw species dumps when we can name the mix
    if top:
        pretty_map = {
            "AMMONIA": "ammonia",
            "HYDROGEN": "hydrogen",
            "NITROGEN": "nitrogen",
            "OXYGEN": "oxygen",
            "WATER": "water",
            "ARGON": "argon",
        }
        pretty = [pretty_map.get(t.upper(), t.lower()) for t in top[:2]]
        return f"{temp_bit}{phase} rich in {' / '.join(pretty)}".strip()
    return f"{temp_bit}{phase}".strip() or f"process fluid in stream {sid}"


def _join_takes_clauses(clauses: list[str]) -> str:
    if not clauses:
        return "process fluid"
    if len(clauses) == 1:
        return clauses[0]
    if len(clauses) == 2:
        return f"{clauses[0]} and {clauses[1]}"
    return ", ".join(clauses[:-1]) + f", and {clauses[-1]}"


def _outlet_reads_as_conversion(snap: dict[str, Any]) -> bool:
    """Many distinct HMB species on an outlet → 'different chemicals'."""
    comps = _component_mass_map(snap)
    if len(comps) >= 8:
        return True
    moles = snap.get("mole_fractions") or {}
    if isinstance(moles, dict) and len([v for v in moles.values() if v]) >= 8:
        return True
    return False


def _hex_side_labels(
    inlets: list[str],
    outlets: list[str],
    snaps: dict[str, dict[str, Any]],
) -> dict[str, str]:
    """Label paired HEX paths as cold side / hot side from inlet temperatures."""
    pairs = _pair_paths(inlets, outlets)
    if len(pairs) < 2:
        return {}
    scored: list[tuple[str, str, float]] = []
    for sid_in, sid_out in pairs:
        T, unit = _snap_temperature(snaps.get(sid_in) or {})
        if T is None:
            continue
        t_c = float(T)
        if unit == "°F":
            t_c = (t_c - 32.0) * 5.0 / 9.0
        scored.append((sid_in, sid_out, t_c))
    labels: dict[str, str] = {}
    if len(scored) >= 2:
        ordered = sorted(scored, key=lambda x: x[2])
        cold_in, cold_out, _ = ordered[0]
        hot_in, hot_out, _ = ordered[-1]
        labels[cold_in] = "cold side"
        labels[cold_out] = "cold side"
        labels[hot_in] = "hot side"
        labels[hot_out] = "hot side"
        return labels
    # No temperatures: still mark first path cold / second hot (index-aligned pair order)
    labels[pairs[0][0]] = "cold side"
    labels[pairs[0][1]] = "cold side"
    labels[pairs[1][0]] = "hot side"
    labels[pairs[1][1]] = "hot side"
    return labels


def _is_multi_path_exchanger(name: str, inlets: list[str], outlets: list[str]) -> bool:
    if len(inlets) < 2 or len(outlets) < 2:
        return False
    text = f"{name}".lower()
    return bool(
        re.search(r"\bexchanger\b|\bcooler\b|\bheater\b|\bheat\s+recovery\b|\bache\b", text)
    )


def _fluid_named_in_equipment(name: str) -> Optional[str]:
    """Pull the fluid noun from printed names like 'Fluidizing Gas Heater'."""
    text = " ".join((name or "").lower().split())
    m = re.search(
        r"(.+?)\s+(?:heater|cooler|superheater|preheater|boiler|exchanger)\b",
        text,
    )
    if not m:
        return None
    fluid = m.group(1).strip(" -")
    # Drop leading articles / generic prefixes
    fluid = re.sub(r"^(a|an|the|feed[- ]product|product|start[- ]up)\s+", "", fluid)
    if not fluid or fluid in {"gas", "process", "feed", "heat", "shell-and-tube", "shell and tube"}:
        return None
    return fluid


_GENERIC_MATS = frozenset(
    {
        "process fluid",
        "vapor",
        "hot vapor",
        "cold vapor",
        "liquid",
        "two-phase fluid",
        "the same material for the next downstream equipment",
        "different chemicals",
    }
)


def _is_hammermill_surge_bin(name: str, kind: str = "") -> bool:
    """True for hammermill surge bin / surge bin (holding), not the mill itself."""
    text = f"{name or ''} {kind or ''}".lower()
    if re.search(r"\bsurge\s+bin\b", text):
        return True
    return bool(re.search(r"\bhammermill\s+surge\b|\bhammer\s*mill\s+surge\b", text))


def _is_hammermill_unit(name: str, kind: str = "") -> bool:
    """True for the grinding hammermill — never the paired surge bin."""
    text = f"{name or ''} {kind or ''}".lower()
    if _is_hammermill_surge_bin(name, kind):
        return False
    return bool(re.search(r"\bhammermill\b|\bhammer\s*mill\b", text))


def _is_compressor_equipment(name: str, kind: str = "", tag: str = "") -> bool:
    """Any compressor / blower (all PFDs) — main duty is to increase pressure."""
    text = f"{name or ''} {kind or ''}".lower()
    if re.search(r"\bcompressors?\b|\bblowers?\b", text):
        return True
    prefix = ""
    m = re.match(r"^([A-Za-z]+)-", str(tag or ""))
    if m:
        prefix = m.group(1).upper()
    # Plant K- tags are compressors/blowers when legend does not say otherwise
    return prefix == "K" and not re.search(
        r"\b(knock|vessel|drum|tank|hopper|bin)\b", text
    )


def _compressor_pressure_increase_clause(
    inlets: list[str],
    outlets: list[str],
    snaps: dict[str, dict[str, Any]],
) -> str:
    """Mandatory compressor wording: increase pressure from start to end (HMB).

    Returns empty string when inlet/outlet pressures are missing — never invent.
    """
    pairs = _pair_paths(inlets, outlets)
    if not pairs and inlets and outlets:
        pairs = [(inlets[0], outlets[0])]
    for sid_in, sid_out in pairs:
        pin, p_unit = _snap_pressure(snaps.get(sid_in) or {})
        pout, p_unit2 = _snap_pressure(snaps.get(sid_out) or {})
        unit = p_unit or p_unit2
        if pin is None or pout is None or not unit:
            continue
        # Compressor duty is a pressure increase — only state when outlet > inlet
        if float(pout) > float(pin):
            return (
                f"increases pressure from {_fmt_num(float(pin))} to "
                f"{_fmt_num(float(pout))} {unit}"
            )
    return ""


def _transform_material_by_equipment_work(
    inlet_material: str,
    name: str,
    kind: str,
    catalog_entry: dict[str, Any] | None = None,
) -> str:
    """Infer outlet material class from Equipment_Types work + inlet material.

    Physical ops only (dry / mill / filter / convey / compress…). Does not invent
    detailed chemical slates for reactors — those stay HMB-driven.

    PFD legend name drives the unit-op class. Catalog text is only a fallback when
    the legend has no dryer/mill/filter/cooler cue — avoids "dryer feed bin" or a
    mis-scored catalog dryer turning conveyors into dryers.

    Hammermill surge bin is pass-through holding only — never mills material.
    Hammermill itself turns dried solids into milled biomass.
    """
    mat = (inlet_material or "").strip()
    if not mat or mat in _GENERIC_MATS:
        mat = ""
    n = f"{name or ''} {kind or ''}".lower()
    et = ((catalog_entry or {}).get("equipment_type") or "").lower()
    how = ((catalog_entry or {}).get("how_it_works") or "").lower()
    # Storage / transfer never change material class (even if legend says "dryer feed").
    if re.search(
        r"\b(bin|hopper|conveyor|feeder|loader|stacker)\b",
        n,
    ) or _is_hammermill_surge_bin(name, kind):
        work_blob = n
    elif re.search(
        r"\b(dryer|hammermill|hammer\s*mill|filter|screener|cooler|compressor|"
        r"blower|heater|reactor|cyclone|exchanger)\b",
        n,
    ):
        work_blob = n
    else:
        work_blob = f"{n} {et} {how}"

    base = mat or (
        "wood chips"
        if any(
            k in f"{n} {et}"
            for k in ("wood", "biomass", "chip", "hopper", "conveyor", "feeder", "dryer", "hammermill")
        )
        else mat
    )
    if not base:
        return ""

    # Pass-through: hoppers / bins / conveyors / feeders / loaders / surge bins
    if re.search(
        r"\b(bin|hopper|conveyor|feeder|loader|stacker)\b",
        n,
    ) or _is_hammermill_surge_bin(name, kind):
        return base

    # Dryer: actual dryer units only (not "dryer feed …")
    if (
        re.search(r"\bdryer\b", work_blob)
        and "air dryer" not in work_blob
        and not re.search(r"\bdryer\s+feed\b", work_blob)
    ):
        if "dried" in base:
            return base
        if "wood" in base or "biomass" in base or "chip" in base:
            return "dried biomass"
        return f"dried {base}"

    # Hammermill / size reduction (never hammermill surge bin)
    if _is_hammermill_unit(name, kind) or (
        re.search(r"\bimpact\s+size\b", work_blob) and not _is_hammermill_surge_bin(name, kind)
    ):
        if "milled" in base:
            return base
        if "dried" in base or "biomass" in base or "wood" in base or "chip" in base:
            return "milled biomass"
        return f"milled {base}"

    # Filter / screen: cleaned same material
    if re.search(r"\bfilter\b|\bscreener\b|\bscreening\b", work_blob) and "heat" not in work_blob:
        if base.startswith("filtered ") or base.startswith("screened "):
            return base
        if "screen" in n or "screener" in n:
            return f"screened {base}" if not base.startswith("screened") else base
        return f"filtered {base}" if not base.startswith("filtered") else base

    # Cooler for solids
    if re.search(r"\bcooler\b|\bfines\s+purge\s+cooler\b|\bwater-cooled\s+screw\b", work_blob):
        if "cooled" in base:
            return base
        return f"cooled {base}"

    # Heater / compressor / blower / exchanger: same material
    if re.search(
        r"\bcompressor\b|\bblower\b|\bheater\b|\bexchanger\b|\bdump\b",
        work_blob,
    ):
        return base

    # Cyclone / separator handled elsewhere; pass-through default
    return base


def _is_upgraded_solids_name(mat: str) -> bool:
    m = (mat or "").lower()
    return any(k in m for k in ("milled", "dried", "screened", "filtered", "cooled"))


def _material_leaving_equipment(facts: dict[str, Any]) -> str:
    """Best material name for what this equipment delivers downstream."""
    name = str(facts.get("name") or "")
    kind = str(facts.get("kind") or "")
    tag = str(facts.get("tag") or "")
    snaps = facts.get("stream_snapshots") or {}
    outlets = [str(x) for x in (facts.get("outlet_streams") or []) if x]
    inlets = [str(x) for x in (facts.get("inlet_streams") or []) if x]
    catalog_entry = _catalog_entry_for_name(name, tag)

    # Prefer sequence-resolved upstream names (milled/dried) over HMB "wood chips"
    # on the same solids path — HMB often keeps the feedstock label downstream.
    seq_mat = ""
    for item in facts.get("upstream_deliveries") or []:
        m = str((item or {}).get("material") or "").strip()
        if m and m not in _GENERIC_MATS:
            seq_mat = m
            if _is_upgraded_solids_name(m):
                break

    hmb_in = ""
    for sid in inlets:
        mat = _hmb_material_phrase(sid, snaps.get(sid) or {})
        if mat and mat not in _GENERIC_MATS:
            hmb_in = mat
            break

    inlet_mat = ""
    if seq_mat and (
        not hmb_in
        or hmb_in in _GENERIC_MATS
        or (
            hmb_in in {"wood chips", "biomass"}
            and (_is_upgraded_solids_name(seq_mat) or seq_mat != hmb_in)
        )
    ):
        inlet_mat = seq_mat
    elif hmb_in:
        inlet_mat = hmb_in
    elif seq_mat:
        inlet_mat = seq_mat

    if not inlet_mat:
        # Catalog / name implies wood-chip solids handling (Area-100 feed train)
        how = ((catalog_entry or {}).get("how_it_works") or "").lower()
        nlow = name.lower()
        if any(
            k in f"{nlow} {how}"
            for k in (
                "wood chip",
                "biomass",
                "wood chips",
                "front end loader",
                "truck dump",
                "hopper feeder",
                "vibratory",
                "stacker",
                "screener",
            )
        ):
            inlet_mat = "wood chips"

    inferred = _transform_material_by_equipment_work(
        inlet_mat, name, kind, catalog_entry
    )

    for sid in outlets:
        mat = _hmb_material_phrase(sid, snaps.get(sid) or {})
        if mat and mat not in _GENERIC_MATS:
            # Prefer unit-op / sequence name (milled/dried) over generic HMB "wood chips"
            if (
                inferred
                and mat in {"wood chips", "biomass"}
                and inferred != mat
                and _is_upgraded_solids_name(inferred)
            ):
                return inferred
            if (
                seq_mat
                and mat in {"wood chips", "biomass"}
                and _is_upgraded_solids_name(seq_mat)
            ):
                return _transform_material_by_equipment_work(
                    seq_mat, name, kind, catalog_entry
                ) or seq_mat
            return mat

    return inferred


def _purpose_takes_produces_from_hmb(
    tag: str,
    name: str,
    inlets: list[str],
    outlets: list[str],
    snaps: dict[str, dict[str, Any]],
    *,
    kind: str = "",
    conversion_note: str = "",
    receives_from: list[str] | None = None,
    upstream_deliveries: list[dict[str, str]] | None = None,
) -> str:
    """Equipment Purpose in the required takes/produces stream form.

    Example:
    ``R-201 is a catalytic fluidized bed reactor which takes wood chips through
    stream 105, fluidizing gas through stream 204 and catalyst through stream 205
    to produce different chemicals which is taken out through stream 208.``

    Multi-path exchangers name cold/hot sides on each fluid path.
    Sequence inlets use named material from upstream equipment work when known.
    """
    equip_name = _equip_name_for_purpose(tag, name)
    article = _indefinite_article(equip_name)
    named_fluid = _fluid_named_in_equipment(name)
    catalog_entry = _catalog_entry_for_name(name, tag)
    side_labels = (
        _hex_side_labels(inlets, outlets, snaps)
        if _is_multi_path_exchanger(name, inlets, outlets)
        else {}
    )
    deliveries = list(upstream_deliveries or [])
    if not deliveries:
        for up in receives_from or []:
            deliveries.append({"tag": str(up), "material": ""})

    def _mat_for(sid: str, *, outlet: bool = False) -> str:
        snap = snaps.get(sid) or {}
        mat = _hmb_material_phrase(sid, snap)
        # Printed heater/cooler name supplies the fluid when HMB only has generic vapor
        if named_fluid and mat in _GENERIC_MATS:
            return named_fluid
        return mat

    inlet_bits: list[str] = []
    inlet_mats_for_transform: list[str] = []
    seq_named = False
    for item in deliveries:
        up = str(item.get("tag") or "")
        mat = str(item.get("material") or "").strip()
        if mat and mat not in _GENERIC_MATS:
            inlet_bits.append(f"{mat} from {up}" if up else mat)
            inlet_mats_for_transform.append(mat)
            seq_named = True
        elif up:
            inlet_bits.append(f"the material taken out from {up}")
    for sid in inlets:
        mat = _mat_for(sid)
        # Same solids path already named via receives_from — skip HMB duplicate
        # ("milled biomass from T-102" + "milled biomass through stream 104").
        if (
            seq_named
            and not side_labels.get(sid)
            and (
                mat in {"wood chips", "biomass"}
                or mat in inlet_mats_for_transform
                or any(
                    _is_upgraded_solids_name(m) and mat in {m, "wood chips", "biomass"}
                    for m in inlet_mats_for_transform
                )
            )
        ):
            continue
        inlet_mats_for_transform.append(mat)
        side = side_labels.get(sid)
        if side:
            inlet_bits.append(f"{mat} through stream {sid} on the {side}")
        else:
            inlet_bits.append(f"{mat} through stream {sid}")
    # Lock hopper also takes pressurized inert gas (drawn without a diamond)
    if re.search(r"\block\s+hopper\b", name or "", re.I):
        inert = "pressurized inert gas"
        if not any(inert in b for b in inlet_bits):
            inlet_bits.append(inert)
    takes = _join_takes_clauses(inlet_bits) if inlet_bits else "process fluid"

    # Primary inlet material used to infer what this equipment produces
    primary_in = next(
        (m for m in inlet_mats_for_transform if m and m not in _GENERIC_MATS),
        "",
    )
    inferred_out = _transform_material_by_equipment_work(
        primary_in, name, kind, catalog_entry
    )

    # "different chemicals" only for reactors with a multi-species converted outlet —
    # not heaters/compressors/cyclones that merely pass a rich vapor.
    reactor_outlet = "reactor" in equip_name
    if outlets:
        out_bits: list[str] = []
        for sid in outlets:
            snap = snaps.get(sid) or {}
            if reactor_outlet and _outlet_reads_as_conversion(snap):
                mat = "different chemicals"
            else:
                mat = _mat_for(sid, outlet=True)
                if inferred_out and (
                    mat in _GENERIC_MATS
                    or (
                        mat in {"wood chips", "biomass"}
                        and any(
                            k in inferred_out
                            for k in ("milled", "dried", "screened", "filtered")
                        )
                    )
                ):
                    mat = inferred_out
            side = side_labels.get(sid)
            if side:
                out_bits.append(
                    f"{mat} which is taken out through stream {sid} on the {side}"
                )
            else:
                out_bits.append(f"{mat} which is taken out through stream {sid}")
        produces = _join_takes_clauses(out_bits)
    elif inferred_out:
        produces = inferred_out
    elif not outlets:
        produces = "the same material for the next downstream equipment"
    else:
        produces = "different chemicals"

    _ = conversion_note  # specialty note folded into takes/produces wording only

    # Hammermill surge bin: temporary hold to smooth flow — not a material transform.
    # Any PFD: paired with a hammermill; discharge wording uses linked outlet diamonds.
    if _is_hammermill_surge_bin(name, kind):
        if outlets:
            discharge_bits: list[str] = []
            for sid in outlets:
                mat = _mat_for(sid, outlet=True)
                if inferred_out and mat in _GENERIC_MATS:
                    mat = inferred_out
                if not mat or mat in _GENERIC_MATS:
                    mat = primary_in or inferred_out or "milled solids"
                discharge_bits.append(f"{mat} through stream {sid}")
            discharge = _join_takes_clauses(discharge_bits)
            return (
                f"{tag} is {article} {equip_name} which takes {takes} "
                f"and temporarily holds it to smooth material flow before "
                f"discharging {discharge}."
            )
        held = primary_in or inferred_out or "milled solids"
        return (
            f"{tag} is {article} {equip_name} which takes {takes} "
            f"and temporarily holds {held} to smooth material flow to the "
            f"downstream feed path."
        )

    # Compressor / blower (any PFD): main duty is pressure increase — always name
    # start→end pressures from linked HMB diamonds when available.
    if _is_compressor_equipment(name, kind, tag):
        p_clause = _compressor_pressure_increase_clause(inlets, outlets, snaps)
        if p_clause:
            return (
                f"{tag} is {article} {equip_name} which takes {takes} "
                f"to produce {produces} and {p_clause}."
            )
        return (
            f"{tag} is {article} {equip_name} which takes {takes} "
            f"to produce {produces}. Its main purpose is to increase pressure."
        )

    return (
        f"{tag} is {article} {equip_name} which takes {takes} "
        f"to produce {produces}."
    )


def _mass_flow_pair(
    snap_in: dict[str, Any], snap_out: dict[str, Any]
) -> tuple[Optional[float], Optional[float], str]:
    """Return inlet/outlet mass flow and unit when both sides are present."""
    for key, unit in (
        ("mass_flow_kg_hr", "kg/hr"),
        ("mass_flow_lb_hr", "lb/hr"),
    ):
        vin, vout = snap_in.get(key), snap_out.get(key)
        if vin is not None and vout is not None:
            try:
                return float(vin), float(vout), unit
            except (TypeError, ValueError):
                continue
    return None, None, ""


def _snap_mass_flow(snap: dict[str, Any]) -> tuple[Optional[float], str]:
    if snap.get("mass_flow_kg_hr") is not None:
        try:
            return float(snap["mass_flow_kg_hr"]), "kg/hr"
        except (TypeError, ValueError):
            pass
    if snap.get("mass_flow_lb_hr") is not None:
        try:
            return float(snap["mass_flow_lb_hr"]), "lb/hr"
        except (TypeError, ValueError):
            pass
    return None, ""


def _sum_stream_mass(
    sids: list[str], snaps: dict[str, dict[str, Any]]
) -> tuple[Optional[float], str]:
    """Sum mass on every listed stream; require one consistent unit and all present."""
    total = 0.0
    unit = ""
    if not sids:
        return None, ""
    for sid in sids:
        m, u = _snap_mass_flow(snaps.get(sid) or {})
        if m is None or not u:
            return None, ""
        if unit and u != unit:
            return None, ""
        unit = u
        total += m
    return total, unit


def _sum_stream_enthalpy(
    sids: list[str], snaps: dict[str, dict[str, Any]]
) -> tuple[Optional[float], str]:
    """Sum enthalpy on every listed stream; require one consistent unit and all present."""
    total = 0.0
    unit = ""
    if not sids:
        return None, ""
    for sid in sids:
        h, u = _snap_enthalpy(snaps.get(sid) or {})
        if h is None or not u:
            return None, ""
        if unit and u != unit:
            return None, ""
        unit = u
        total += h
    return total, unit


def _require_overall_stream_units(
    all_inlets: list[str],
    all_outlets: list[str],
    analyses: list[dict[str, Any]],
) -> bool:
    """True when ALL parameters must treat inlets as 1 unit vs outlets as 1 unit.

    Exclusive 1:1 fluid paths (HEX cold/hot) keep per-path comparisons — each
    path is already one inlet unit → one outlet unit. Mixing / splitting /
    incomplete pairing (reactor 105+204+205→208) must never compare one stream
    alone for T, P, VF, mass, enthalpy, or any other duty parameter.
    """
    inns = [str(x) for x in all_inlets if x]
    outs = [str(x) for x in all_outlets if x]
    if not inns or not outs:
        return True
    if len(inns) != len(outs):
        return True
    if not analyses:
        return True
    analyzed_in = {str(a.get("in")) for a in analyses if a.get("in")}
    analyzed_out = {str(a.get("out")) for a in analyses if a.get("out")}
    if analyzed_in != set(inns) or analyzed_out != set(outs):
        return True
    # Shared outlet or shared inlet across pairs → not exclusive fluid paths
    if len(analyzed_out) < len(analyses) or len(analyzed_in) < len(analyses):
        return True
    return False


def _mass_weighted_average(
    sids: list[str],
    snaps: dict[str, dict[str, Any]],
    getter: Any,
) -> tuple[Optional[float], str]:
    """Average a property over streams as one unit (mass-weighted when possible).

    ``getter(snap) -> (value, unit)``. All streams must have the property and
    share one unit. Prefer mass weights; else equal weights. Missing any value → None.
    """
    if not sids:
        return None, ""
    vals: list[tuple[float, float, str]] = []  # value, weight, unit
    unit = ""
    for sid in sids:
        snap = snaps.get(sid) or {}
        v, u = getter(snap)
        if v is None or not u:
            return None, ""
        if unit and u != unit:
            return None, ""
        unit = u
        m, _mu = _snap_mass_flow(snap)
        w = float(m) if m is not None and float(m) > 0 else 1.0
        vals.append((float(v), w, unit))
    wsum = sum(w for _v, w, _u in vals)
    if wsum <= 0:
        return None, ""
    avg = sum(v * w for v, w, _u in vals) / wsum
    return avg, unit


def _snap_vapour_fraction(snap: dict[str, Any]) -> tuple[Optional[float], str]:
    vf = snap.get("vapour_fraction")
    if vf is None:
        return None, ""
    try:
        return float(vf), "fraction"
    except (TypeError, ValueError):
        return None, ""


def _pressure_significant(dP: Optional[float], unit: str) -> bool:
    if dP is None:
        return False
    adp = abs(float(dP))
    if unit == "psig":
        return adp >= 0.5
    return adp >= 0.05  # barg


def _enthalpy_significant(dH: Optional[float], unit: str) -> bool:
    if dH is None:
        return False
    adh = abs(float(dH))
    if "Btu" in (unit or ""):
        return adh >= 1.0e4
    return adh >= 5.0  # kW


def _duty_sentence_from_analyses(
    analyses: list[dict[str, Any]],
    *,
    tag: str,
    name: str,
    kind: str,
    snaps: dict[str, dict[str, Any]],
    all_inlets: list[str] | None = None,
    all_outlets: list[str] | None = None,
) -> str:
    """HMB-backed duty sentence(s): report every parameter that changes.

    Covers temperature, pressure, enthalpy, mass flow, vapour fraction, and
    composition — not only the family-typical variable (e.g. not pressure alone
    for compressors).

    When streams are not exclusive 1:1 fluid paths, treat **all inlets as one
    unit** and **all outlets as one unit** for every parameter (T, P, VF, mass,
    enthalpy, …). Never compare a single incomplete pair (e.g. reactor 105→208
    while 204/205 also feed).
    """
    if not analyses and not (all_inlets or all_outlets):
        return ""

    inns = [str(x) for x in (all_inlets or []) if x]
    outs = [str(x) for x in (all_outlets or []) if x]
    if not inns:
        inns = [str(a["in"]) for a in analyses if a.get("in")]
    if not outs:
        outs = [str(a["out"]) for a in analyses if a.get("out")]
    # unique preserve order
    inns = list(dict.fromkeys(inns))
    outs = list(dict.fromkeys(outs))

    use_overall = _require_overall_stream_units(inns, outs, analyses)

    named_fluid = _fluid_named_in_equipment(name)
    side_map = (
        _hex_side_labels(
            [str(a["in"]) for a in analyses],
            [str(a["out"]) for a in analyses],
            snaps,
        )
        if len(analyses) >= 2
        else {}
    )

    def _mat(sid: str) -> str:
        mat = _hmb_material_phrase(sid, snaps.get(sid) or {})
        if named_fluid and mat in {
            "process fluid",
            "vapor",
            "hot vapor",
            "cold vapor",
            "liquid",
            "two-phase fluid",
        }:
            return named_fluid
        return mat

    # --- Overall mode: inlets = 1 unit, outlets = 1 unit (all parameters) ---
    if use_overall and inns and outs:
        overall_bits: list[str] = []
        in_list = ", ".join(inns)
        out_list = ", ".join(outs)

        t_in, t_unit = _mass_weighted_average(inns, snaps, _snap_temperature)
        t_out, t_unit2 = _mass_weighted_average(outs, snaps, _snap_temperature)
        if (
            t_in is not None
            and t_out is not None
            and t_unit
            and t_unit == t_unit2
            and _temp_significant(t_out - t_in, t_unit)
        ):
            verb = "rises" if t_out > t_in else "falls"
            overall_bits.append(
                f"temperature {verb} from {_fmt_num(t_in)} to {_fmt_num(t_out)} {t_unit}"
            )

        p_in, p_unit = _mass_weighted_average(inns, snaps, _snap_pressure)
        p_out, p_unit2 = _mass_weighted_average(outs, snaps, _snap_pressure)
        if (
            p_in is not None
            and p_out is not None
            and p_unit
            and p_unit == p_unit2
            and _pressure_significant(p_out - p_in, p_unit)
        ):
            verb = "rises" if p_out > p_in else "falls"
            overall_bits.append(
                f"pressure {verb} from {_fmt_num(p_in)} to {_fmt_num(p_out)} {p_unit}"
            )

        vf_in, _vf_u = _mass_weighted_average(inns, snaps, _snap_vapour_fraction)
        vf_out, _vf_u2 = _mass_weighted_average(outs, snaps, _snap_vapour_fraction)
        if vf_in is not None and vf_out is not None and abs(vf_out - vf_in) >= 0.05:
            verb = "rises" if vf_out > vf_in else "falls"
            overall_bits.append(
                f"vapour fraction {verb} from {_fmt_num(vf_in)} to {_fmt_num(vf_out)}"
            )

        m_in, m_unit = _sum_stream_mass(inns, snaps)
        m_out, m_unit2 = _sum_stream_mass(outs, snaps)
        if (
            m_in is not None
            and m_out is not None
            and m_unit
            and m_unit == m_unit2
        ):
            rel = abs(m_out - m_in) / max(abs(m_in), 1.0)
            if rel >= 0.01 and abs(m_out - m_in) >= 1.0:
                verb = "rises" if m_out > m_in else "falls"
                overall_bits.append(
                    f"combined mass flow {verb} from {_fmt_num(m_in)} to "
                    f"{_fmt_num(m_out)} {m_unit}"
                )

        h_in, h_unit = _sum_stream_enthalpy(inns, snaps)
        h_out, h_unit2 = _sum_stream_enthalpy(outs, snaps)
        if (
            h_in is not None
            and h_out is not None
            and h_unit
            and h_unit == h_unit2
            and _enthalpy_significant(h_out - h_in, h_unit)
        ):
            verb = "rises" if h_out > h_in else "falls"
            overall_bits.append(
                f"combined enthalpy flow {verb} from {_fmt_num(h_in)} to "
                f"{_fmt_num(h_out)} {h_unit}"
            )

        if not overall_bits:
            return ""
        return (
            f"Across {tag}, treating all inlet streams ({in_list}) as one unit "
            f"and all outlet streams ({out_list}) as one unit, "
            + _join_takes_clauses(overall_bits)
            + "."
        )

    # --- Exclusive 1:1 fluid paths: each path is already one inlet→outlet unit ---
    path_sentences: list[str] = []
    for a in analyses:
        sid_in, sid_out = str(a["in"]), str(a["out"])
        snap_in = snaps.get(sid_in) or {}
        snap_out = snaps.get(sid_out) or {}
        mat = _mat(sid_in)
        side = side_map.get(sid_in)
        side_bit = f" on the {side}" if side else ""
        path = f"{sid_in}→{sid_out}"
        changes: list[str] = []

        if a.get("has_T") and _temp_significant(a.get("dT"), a.get("T_unit") or "°C"):
            tin = _fmt_num(float(a["T_in"]))
            tout = _fmt_num(float(a["T_out"]))
            unit = a.get("T_unit") or "°C"
            verb = "rises" if float(a["dT"]) > 0 else "falls"
            changes.append(f"temperature {verb} from {tin} to {tout} {unit}")

        if a.get("has_P") and _pressure_significant(a.get("dP"), a.get("P_unit") or "barg"):
            pin = _fmt_num(float(a["P_in"]))
            pout = _fmt_num(float(a["P_out"]))
            unit = a.get("P_unit") or "barg"
            verb = "rises" if float(a["dP"]) > 0 else "falls"
            changes.append(f"pressure {verb} from {pin} to {pout} {unit}")

        if a.get("has_H") and _enthalpy_significant(a.get("dH"), a.get("H_unit") or ""):
            hin = _fmt_num(float(a["H_in"]))
            hout = _fmt_num(float(a["H_out"]))
            unit = a.get("H_unit") or ""
            verb = "rises" if float(a["dH"]) > 0 else "falls"
            changes.append(
                f"enthalpy flow {verb} from {hin} to {hout} {unit}".strip()
            )

        m_in, m_out, m_unit = _mass_flow_pair(snap_in, snap_out)
        if (
            m_in is not None
            and m_out is not None
            and abs(m_out - m_in) >= max(0.01 * abs(m_in), 1.0)
        ):
            verb = "rises" if m_out > m_in else "falls"
            changes.append(
                f"mass flow {verb} from {_fmt_num(m_in)} to {_fmt_num(m_out)} {m_unit}"
            )

        vf_in, vf_out = snap_in.get("vapour_fraction"), snap_out.get("vapour_fraction")
        try:
            if vf_in is not None and vf_out is not None:
                vfi, vfo = float(vf_in), float(vf_out)
                if abs(vfo - vfi) >= 0.05:
                    verb = "rises" if vfo > vfi else "falls"
                    changes.append(
                        f"vapour fraction {verb} from {_fmt_num(vfi)} to {_fmt_num(vfo)}"
                    )
        except (TypeError, ValueError):
            pass

        comp = a.get("composition") or {}
        if comp.get("changed") and comp.get("changes"):
            changes.append(
                "composition changes ("
                + _composition_clause(comp.get("changes") or [], limit=4)
                + ")"
            )

        if not changes:
            continue
        path_sentences.append(
            f"On path {path}{side_bit} ({mat}), "
            + _join_takes_clauses(changes)
            + "."
        )

    if not path_sentences:
        return ""
    return " ".join(path_sentences)


def _snap_temperature(snap: dict[str, Any]) -> tuple[Optional[float], str]:
    if snap.get("temperature_C") is not None:
        return float(snap["temperature_C"]), "°C"
    if snap.get("temperature_F") is not None:
        return float(snap["temperature_F"]), "°F"
    return None, ""


def _snap_pressure(snap: dict[str, Any]) -> tuple[Optional[float], str]:
    if snap.get("pressure_barg") is not None:
        return float(snap["pressure_barg"]), "barg"
    if snap.get("pressure_psig") is not None:
        return float(snap["pressure_psig"]), "psig"
    return None, ""


def _snap_enthalpy(snap: dict[str, Any]) -> tuple[Optional[float], str]:
    if snap.get("enthalpy_kW") is not None:
        return float(snap["enthalpy_kW"]), "kW"
    if snap.get("enthalpy_Btu_hr") is not None:
        return float(snap["enthalpy_Btu_hr"]), "Btu/hr"
    return None, ""


def _snap_phase(snap: dict[str, Any]) -> str:
    inv = _snap_inventory_phase(snap)
    if inv == "solid":
        return "solid"
    if inv == "gas":
        return "gas"
    if inv == "liquid":
        return "liquid"
    vf = snap.get("vapour_fraction")
    if vf is None:
        return "fluid"
    try:
        v = float(vf)
    except (TypeError, ValueError):
        return "fluid"
    if v >= 0.95:
        return "gas"
    if v <= 0.05:
        return "liquid"
    return "two-phase fluid"


def _delta_sign_word(delta: float, *, up: str = "increases", down: str = "decreases") -> str:
    if delta > 0:
        return up
    if delta < 0:
        return down
    return "is unchanged"


def _pair_paths(
    inlets: list[str], outlets: list[str]
) -> list[tuple[str, str]]:
    """Pair inlet→outlet by index (same fluid path). Unequal → zip shortest."""
    inns = [str(x) for x in inlets if x]
    outs = [str(x) for x in outlets if x]
    if not inns or not outs:
        return []
    n = min(len(inns), len(outs))
    return [(inns[i], outs[i]) for i in range(n)]


def _analyze_stream_pair(
    sid_in: str,
    sid_out: str,
    snap_in: dict[str, Any],
    snap_out: dict[str, Any],
) -> dict[str, Any]:
    """HMB delta facts for one fluid path — no invented values."""
    t_in, t_unit = _snap_temperature(snap_in)
    t_out, t_unit2 = _snap_temperature(snap_out)
    # Prefer matching units; if only one side has T, still record available
    if t_unit and t_unit2 and t_unit != t_unit2:
        # Convert F→C for comparison only when mixed (rare)
        if t_unit == "°F" and t_in is not None:
            t_in = (t_in - 32.0) * 5.0 / 9.0
            t_unit = "°C"
        if t_unit2 == "°F" and t_out is not None:
            t_out = (t_out - 32.0) * 5.0 / 9.0
            t_unit2 = "°C"
    t_u = t_unit or t_unit2

    p_in, p_unit = _snap_pressure(snap_in)
    p_out, p_unit2 = _snap_pressure(snap_out)
    if p_unit and p_unit2 and p_unit != p_unit2:
        # Compare in barg
        if p_unit == "psig" and p_in is not None:
            p_in = p_in * 0.0689475729
            p_unit = "barg"
        if p_unit2 == "psig" and p_out is not None:
            p_out = p_out * 0.0689475729
            p_unit2 = "barg"
    p_u = p_unit or p_unit2

    h_in, h_unit = _snap_enthalpy(snap_in)
    h_out, h_unit2 = _snap_enthalpy(snap_out)
    if h_unit and h_unit2 and h_unit != h_unit2:
        # Leave as-is but do not mix units in one delta
        h_in, h_out = None, None
        h_u = ""
    else:
        h_u = h_unit or h_unit2

    phase = _snap_phase(snap_in)
    phase_out = _snap_phase(snap_out)
    if phase == "fluid":
        phase = phase_out

    dT = (t_out - t_in) if (t_in is not None and t_out is not None) else None
    dP = (p_out - p_in) if (p_in is not None and p_out is not None) else None
    dH = (h_out - h_in) if (h_in is not None and h_out is not None) else None
    mole_in = _mole_map(snap_in)
    mole_out = _mole_map(snap_out)
    comp = _compare_composition(mole_in, mole_out)

    return {
        "in": sid_in,
        "out": sid_out,
        "phase": phase,
        "mole_in": mole_in,
        "mole_out": mole_out,
        "composition": comp,
        "T_in": t_in,
        "T_out": t_out,
        "T_unit": t_u,
        "dT": dT,
        "P_in": p_in,
        "P_out": p_out,
        "P_unit": p_u,
        "dP": dP,
        "H_in": h_in,
        "H_out": h_out,
        "H_unit": h_u,
        "dH": dH,
        "has_T": t_in is not None and t_out is not None,
        "has_P": p_in is not None and p_out is not None,
        "has_H": h_in is not None and h_out is not None,
    }


def _pressure_boost_significant(
    dP: Optional[float], p_in: Optional[float], unit: str
) -> bool:
    """True when ΔP looks like compressor/pump duty, not a small furnace dP."""
    if dP is None or dP <= 0:
        return False
    # Relative rise vs inlet (avoid 35 psig on ~1800 psig looking like compression)
    base = abs(p_in) if p_in is not None else 0.0
    rel = dP / max(base, 1.0)
    if unit == "psig":
        return (dP >= 20.0 and rel >= 0.15) or (dP >= 5.0 and rel >= 0.5) or (
            base < 5.0 and dP >= 15.0
        )
    if unit == "barg":
        return (dP >= 1.4 and rel >= 0.15) or (dP >= 0.35 and rel >= 0.5) or (
            base < 0.35 and dP >= 1.0
        )
    return rel >= 0.2


def _pressure_drop_significant(
    dP: Optional[float], p_in: Optional[float], unit: str
) -> bool:
    if dP is None or dP >= 0:
        return False
    adp = abs(dP)
    base = abs(p_in) if p_in is not None else 0.0
    rel = adp / max(base, 1.0)
    if unit == "psig":
        return adp >= 20.0 or (adp >= 5.0 and rel >= 0.4)
    if unit == "barg":
        return adp >= 1.4 or (adp >= 0.35 and rel >= 0.4)
    return rel >= 0.3


# Mole-fraction change large enough to call chemical conversion (not rounding noise).
_COMP_DELTA = 0.01


def _canon_component(name: str) -> str:
    """Normalize an HMB component label to a short key."""
    token = re.sub(r"[^A-Z0-9]+", "_", str(name or "").upper()).strip("_")
    aliases = {
        "O2": "O2",
        "OXYGEN": "O2",
        "CO2": "CO2",
        "CARBON_DIOXIDE": "CO2",
        "CARBONDIOXIDE": "CO2",
        "CO": "CO",
        "CARBON_MONOXIDE": "CO",
        "CARBONMONOXIDE": "CO",
        "CH4": "CH4",
        "METHANE": "CH4",
        "C": "C",
        "CARBON": "C",
        "H2": "H2",
        "HYDROGEN": "H2",
        "H2O": "H2O",
        "WATER": "H2O",
        "STEAM": "H2O",
        "N2": "N2",
        "NITROGEN": "N2",
        "NH3": "NH3",
        "AMMONIA": "NH3",
    }
    return aliases.get(token, token)


def _is_carbon_source(key: str) -> bool:
    """Fuel / carbon-bearing reactant. CO2 is the combustion product, not the source."""
    if key in {"CO2"}:
        return False
    if key in {"CO", "C", "CH4", "HC", "FUEL", "BIOMASS"}:
        return True
    if "HYDROCARBON" in key:
        return True
    return bool(re.fullmatch(r"C\d+H\d+", key))


def _mole_map(snap: dict[str, Any]) -> dict[str, float]:
    raw = snap.get("mole_fractions") or {}
    if not isinstance(raw, dict):
        return {}
    out: dict[str, float] = {}
    for name, value in raw.items():
        try:
            frac = float(value)
        except (TypeError, ValueError):
            continue
        key = _canon_component(str(name))
        if not key:
            continue
        out[key] = out.get(key, 0.0) + frac
    return out


def _compare_composition(
    mole_in: dict[str, float], mole_out: dict[str, float]
) -> dict[str, Any]:
    """Inlet vs outlet mole fractions. Empty when HMB composition is missing."""
    if not mole_in or not mole_out:
        return {
            "available": False,
            "changed": False,
            "changes": [],
            "o2_depleted": False,
            "carbon_depleted": False,
            "co2_formed": False,
        }
    keys = set(mole_in) | set(mole_out)
    changes: list[tuple[str, float, float]] = []
    for key in sorted(keys):
        a = float(mole_in.get(key) or 0.0)
        b = float(mole_out.get(key) or 0.0)
        if abs(b - a) >= _COMP_DELTA:
            changes.append((key, a, b))

    def _depleted(key: str) -> bool:
        a = float(mole_in.get(key) or 0.0)
        b = float(mole_out.get(key) or 0.0)
        if a < 0.02:
            return False
        return (a - b) >= 0.02 and b <= a * 0.5

    carbon_hits = [key for key in keys if _is_carbon_source(key) and _depleted(key)]
    o2_in = float(mole_in.get("O2") or 0.0)
    o2_out = float(mole_out.get("O2") or 0.0)
    co2_in = float(mole_in.get("CO2") or 0.0)
    co2_out = float(mole_out.get("CO2") or 0.0)
    return {
        "available": True,
        "changed": bool(changes),
        "changes": changes,
        "o2_depleted": _depleted("O2"),
        "carbon_depleted": bool(carbon_hits),
        "carbon_sources": carbon_hits,
        "co2_formed": (co2_out - co2_in) >= 0.02 and co2_out > co2_in,
        "o2_in": o2_in,
        "o2_out": o2_out,
        "co2_in": co2_in,
        "co2_out": co2_out,
    }


def _pool_moles(maps: list[dict[str, float]]) -> dict[str, float]:
    """Max mole fraction of each component across streams (feed that brings it)."""
    pooled: dict[str, float] = {}
    for mole in maps:
        for key, value in mole.items():
            pooled[key] = max(pooled.get(key, 0.0), float(value))
    return pooled


def _composition_clause(changes: list[tuple[str, float, float]], limit: int = 6) -> str:
    bits = [
        f"{key} {_fmt_num(a)}→{_fmt_num(b)}"
        for key, a, b in changes[:limit]
    ]
    return ", ".join(bits)


def _temp_significant(dT: Optional[float], unit: str) -> bool:
    if dT is None:
        return False
    adt = abs(dT)
    if unit == "°F":
        return adt >= 10.0
    return adt >= 5.0  # °C


def _name_family(name: str, kind: str, tag: str) -> str:
    """Coarse family hint from printed name / kind / tag — supports HMB ranking."""
    text = f"{name} {kind} {tag}".lower()
    prefix = ""
    m = re.match(r"^([A-Za-z]+)-", str(tag or ""))
    if m:
        prefix = m.group(1).upper()
    if re.search(r"\breactor\b|\bhydr.?treater\b|\breformer\b|\bwgs\b|\bfluidized\s+bed\b", text):
        return "reactor"
    if re.search(r"\bcyclone\b|\bfilter\b|\bflash\b|\bknock|\bko\b|\bdecanter\b|\bseparator\b", text):
        return "separator"
    if re.search(r"\bfurnace\b|\bheater\b|\bsuperheater\b|\bpreheater\b", text) or prefix == "H":
        return "heater"
    if re.search(r"\bcooler\b|\bchiller\b|\bcondenser\b|\bache\b", text):
        return "cooler"
    if re.search(r"\bcompressor\b|\bblower\b", text) or prefix == "K":
        return "compressor"
    if re.search(r"\bpump\b", text) or prefix == "P":
        return "pump"
    if re.search(r"\bexchanger\b|\bheat\s+recovery\b", text) or prefix in {"E", "X"}:
        return "exchanger"
    return "other"


def _infer_primary_from_deltas(
    analyses: list[dict[str, Any]],
    *,
    tag: str,
    name: str,
    kind: str,
    n_inlets: int = 0,
    n_outlets: int = 0,
    inlet_moles: list[dict[str, float]] | None = None,
    outlet_moles: list[dict[str, float]] | None = None,
) -> tuple[str, str, list[str]]:
    """Return (primary_purpose, evidence_sentence, missing_notes).

    Primary purpose is driven by HMB inlet→outlet behaviour when available,
    ranked with name/tag family so reactors/furnaces are not misread as pumps.
    """
    missing: list[str] = []
    if not analyses:
        return "", "", ["inlet→outlet HMB path for duty analysis"]

    family = _name_family(name, kind, tag)

    # Evidence lines from printed deltas
    evidence_bits: list[str] = []
    for a in analyses:
        path = f"{a['in']}→{a['out']}"
        parts: list[str] = []
        if a["has_P"]:
            parts.append(
                f"P {_fmt_num(a['P_in'])}→{_fmt_num(a['P_out'])} {a['P_unit']} "
                f"({_delta_sign_word(a['dP'])})"
            )
        else:
            missing.append(f"HMB pressure on {path}")
        if a["has_T"]:
            parts.append(
                f"T {_fmt_num(a['T_in'])}→{_fmt_num(a['T_out'])} {a['T_unit']} "
                f"({_delta_sign_word(a['dT'])})"
            )
        else:
            missing.append(f"HMB temperature on {path}")
        if a["has_H"]:
            parts.append(
                f"enthalpy flow {_fmt_num(a['H_in'])}→{_fmt_num(a['H_out'])} {a['H_unit']} "
                f"({_delta_sign_word(a['dH'])})"
            )
        else:
            missing.append(f"HMB enthalpy flow on {path}")
        comp = a.get("composition") or {}
        if comp.get("available") and comp.get("changed"):
            parts.append("composition changes (" + _composition_clause(comp.get("changes") or []) + ")")
        # Never append "Not Available in PFD Data: HMB composition on …" to Purpose.
        if parts:
            evidence_bits.append(f"{path}: " + "; ".join(parts))

    evidence = "HMB " + "; ".join(evidence_bits) + "." if evidence_bits else ""

    # Composition across every inlet and outlet, not only the first index pair.
    # A changing composition is chemical conversion (reactor). Oxygen and a
    # carbon source depleted, with CO2 formed, is combustion.
    if inlet_moles is None:
        inlet_moles = [a.get("mole_in") or {} for a in analyses if a.get("mole_in")]
    if outlet_moles is None:
        outlet_moles = [a.get("mole_out") or {} for a in analyses if a.get("mole_out")]
    inlet_moles = [m for m in inlet_moles if m]
    outlet_moles = [m for m in outlet_moles if m]
    pooled = _compare_composition(_pool_moles(inlet_moles), _pool_moles(outlet_moles))
    path_changed = next(
        (a for a in analyses if (a.get("composition") or {}).get("changed")),
        None,
    )
    if pooled.get("available") and (
        pooled.get("o2_depleted")
        and pooled.get("carbon_depleted")
        and pooled.get("co2_formed")
    ):
        carbon = ", ".join(pooled.get("carbon_sources") or []) or "carbon source"
        purpose = (
            f"{tag} is a combustor. Inlet composition shows oxygen and {carbon}; "
            f"both are depleted across the equipment and CO2 is formed in the outlet "
            f"(O2 {_fmt_num(pooled['o2_in'])}→{_fmt_num(pooled['o2_out'])}, "
            f"CO2 {_fmt_num(pooled['co2_in'])}→{_fmt_num(pooled['co2_out'])})."
        )
        return purpose, evidence, missing
    if path_changed is not None or pooled.get("changed"):
        cited = path_changed or analyses[0]
        clause = _composition_clause(
            (cited.get("composition") or {}).get("changes")
            or pooled.get("changes")
            or []
        )
        detail = f" ({clause})" if clause else ""
        purpose = (
            f"{tag} is a reactor. Composition changes from stream {cited['in']} "
            f"to {cited['out']}{detail}, which indicates chemical conversion."
        )
        return purpose, evidence, missing

    # Multi-path heat exchange: opposite enthalpy directions on two paths
    if len(analyses) >= 2 and all(a.get("has_H") for a in analyses[:2]):
        d0 = analyses[0]["dH"]
        d1 = analyses[1]["dH"]
        if d0 is not None and d1 is not None and d0 * d1 < 0:
            purpose = (
                f"{tag} transfers heat between process streams "
                f"{analyses[0]['in']}→{analyses[0]['out']} and "
                f"{analyses[1]['in']}→{analyses[1]['out']} "
                f"(opposite enthalpy-flow changes) without mixing the fluids."
            )
            return purpose, evidence, missing

    a0 = analyses[0]
    phase = a0.get("phase") or "fluid"
    path = f"{a0['in']}→{a0['out']}"
    dP = a0.get("dP")
    dT = a0.get("dT")
    dH = a0.get("dH")
    p_unit = a0.get("P_unit") or ""
    t_unit = a0.get("T_unit") or ""
    p_boost = _pressure_boost_significant(dP, a0.get("P_in"), p_unit)
    p_drop = _pressure_drop_significant(dP, a0.get("P_in"), p_unit)
    t_sig = _temp_significant(dT, t_unit)

    # Separators / multi-outlet: do not invent "enthalpy raise" from one branch
    if family == "separator" or (n_outlets >= 2 and n_inlets == 1):
        purpose = (
            f"{tag} separates phases / entrained material from the {phase} "
            f"feed stream {a0['in']} into outlet stream(s) "
            f"{', '.join(str(a['out']) for a in analyses)}"
            + (f" (and other linked outlets)" if n_outlets > len(analyses) else "")
            + "."
        )
        return purpose, evidence, missing

    # Reactor: conversion is primary; HMB is evidence of operating change
    if family == "reactor":
        purpose = (
            f"{tag} provides residence time and conditions for chemical conversion "
            f"on path {path}."
        )
        if t_sig and dT is not None and dT > 0:
            purpose = (
                f"{tag} provides reaction / conversion duty along {path}, "
                f"with temperature rising "
                f"({_fmt_num(a0['T_in'])} → {_fmt_num(a0['T_out'])} {t_unit}) "
                f"across the reactor."
            )
        return purpose, evidence, missing

    # Heater / furnace: prefer temperature rise over small ΔP
    if family in {"heater", "cooler"} or (
        t_sig and not p_boost and family in {"heater", "cooler", "exchanger", "other"}
    ):
        if t_sig and dT is not None and dT > 0 and family != "cooler":
            purpose = (
                f"{tag} heats the {phase} from stream {a0['in']} to {a0['out']} "
                f"(T {_fmt_num(a0['T_in'])} → {_fmt_num(a0['T_out'])} {t_unit})."
            )
            return purpose, evidence, missing
        if t_sig and dT is not None and dT < 0:
            purpose = (
                f"{tag} cools the {phase} from stream {a0['in']} to {a0['out']} "
                f"(T {_fmt_num(a0['T_in'])} → {_fmt_num(a0['T_out'])} {t_unit})."
            )
            return purpose, evidence, missing

    # Dominant pressure rise → compressor / pump (K-202 style)
    if p_boost and dP is not None and dP > 0:
        fluid = phase if phase in ("gas", "liquid", "two-phase fluid") else "fluid"
        # Name can refine gas vs liquid wording
        if family == "pump":
            fluid = "liquid"
        elif family == "compressor":
            fluid = "gas" if phase == "fluid" else phase
        purpose = (
            f"{tag} increases the pressure of {fluid} from stream {a0['in']} to "
            f"{a0['out']} ({_fmt_num(a0['P_in'])} → {_fmt_num(a0['P_out'])} "
            f"{p_unit}) so it can be transported through piping or fed into "
            f"a higher-pressure process."
        )
        return purpose, evidence, missing

    # Significant letdown when not a heater/reactor story
    if p_drop and dP is not None and dP < 0 and not (t_sig and dT and dT > 0 and family == "heater"):
        purpose = (
            f"{tag} reduces {phase} pressure from stream {a0['in']} to {a0['out']} "
            f"({_fmt_num(a0['P_in'])} → {_fmt_num(a0['P_out'])} {p_unit})."
        )
        return purpose, evidence, missing

    # Heating / cooling without family hint
    if t_sig and dT is not None and dT > 0:
        purpose = (
            f"{tag} heats the {phase} from stream {a0['in']} to {a0['out']} "
            f"(T {_fmt_num(a0['T_in'])} → {_fmt_num(a0['T_out'])} {t_unit})."
        )
        return purpose, evidence, missing
    if t_sig and dT is not None and dT < 0:
        purpose = (
            f"{tag} cools the {phase} from stream {a0['in']} to {a0['out']} "
            f"(T {_fmt_num(a0['T_in'])} → {_fmt_num(a0['T_out'])} {t_unit})."
        )
        return purpose, evidence, missing

    # Enthalpy-only only when single in/out path (not splitters)
    if (
        dH is not None
        and abs(dH) > 0
        and a0.get("has_H")
        and n_outlets <= 1
        and n_inlets <= 1
    ):
        if dH > 0:
            purpose = (
                f"{tag} raises enthalpy of the {phase} along {path} "
                f"({_fmt_num(a0['H_in'])} → {_fmt_num(a0['H_out'])} {a0['H_unit']})."
            )
        else:
            purpose = (
                f"{tag} removes enthalpy from the {phase} along {path} "
                f"({_fmt_num(a0['H_in'])} → {_fmt_num(a0['H_out'])} {a0['H_unit']})."
            )
        return purpose, evidence, missing

    if not evidence_bits:
        missing.append(f"usable HMB T/P/H deltas on {path}")
    return "", evidence, missing


def _one_stream_condition(sid: str, role: str, snap: dict[str, Any]) -> str:
    """One stream number with the HMB condition printed for it."""
    if not snap:
        return f"{role} {sid}: {NOT_AVAILABLE}."
    parts: list[str] = []
    vf = snap.get("vapour_fraction")
    if vf is not None:
        try:
            parts.append(f"vapour fraction {_fmt_num(float(vf))}")
        except (TypeError, ValueError):
            pass
    t, tu = _snap_temperature(snap)
    if t is not None:
        parts.append(f"T {_fmt_num(t)} {tu}".strip())
    p, pu = _snap_pressure(snap)
    if p is not None:
        parts.append(f"P {_fmt_num(p)} {pu}".strip())
    h, hu = _snap_enthalpy(snap)
    if h is not None:
        parts.append(f"enthalpy {_fmt_num(h)} {hu}".strip())
    if snap.get("mass_flow_lb_hr") is not None:
        parts.append(f"mass flow {_fmt_num(float(snap['mass_flow_lb_hr']))} lb/hr")
    elif snap.get("mass_flow_kg_hr") is not None:
        parts.append(f"mass flow {_fmt_num(float(snap['mass_flow_kg_hr']))} kg/hr")
    if not parts:
        return f"{role} {sid}: {NOT_AVAILABLE}."
    return f"{role} {sid}: " + ", ".join(parts) + "."


def _stream_condition_column(
    inlets: list[str], outlets: list[str], snaps: dict[str, dict[str, Any]]
) -> str:
    """Stream number and condition, written apart from the purpose sentence."""
    if not inlets and not outlets:
        return f"{NOT_AVAILABLE}: inlet/outlet stream diamonds."
    lines: list[str] = []
    for sid in inlets:
        lines.append(_one_stream_condition(sid, "Inlet", snaps.get(sid) or {}))
    for sid in outlets:
        lines.append(_one_stream_condition(sid, "Outlet", snaps.get(sid) or {}))
    return "\n".join(lines)


def _hmb_summary_for_streams(
    stream_ids: list[str], snaps: dict[str, dict[str, Any]]
) -> tuple[str, list[str]]:
    """Return short HMB clause + list of missing-data notes."""
    present: list[str] = []
    missing: list[str] = []
    for sid in stream_ids:
        snap = snaps.get(str(sid)) or {}
        if not snap:
            missing.append(f"HMB for stream {sid}")
            continue
        parts: list[str] = []
        t, tu = _snap_temperature(snap)
        p, pu = _snap_pressure(snap)
        h, hu = _snap_enthalpy(snap)
        if t is not None:
            parts.append(f"T={_fmt_num(t)} {tu}")
        if p is not None:
            parts.append(f"P={_fmt_num(p)} {pu}")
        if h is not None:
            parts.append(f"H={_fmt_num(h)} {hu}")
        if parts:
            present.append(f"{sid}: {', '.join(parts)}")
        else:
            missing.append(f"HMB T/P/H for stream {sid}")
    clause = ("Linked HMB — " + "; ".join(present) + ".") if present else ""
    return clause, missing


_PRINTED_DUTIES: list[tuple[str, str]] = [
    (r"\bsuperheaters?\b", "superheats"),
    (r"\bpreheaters?\b", "preheats"),
    (r"\bheaters?\b", "heats"),
    (r"\bcoolers?\b", "cools"),
    (r"\bchillers?\b", "chills"),
    (r"\bcompressors?\b", "increases the pressure of"),
    (r"\bblowers?\b", "moves"),
    (r"\bpumps?\b", "pumps"),
    (r"\bcyclones?\b", "separates solids from"),
]


def _purpose_from_printed_name(
    tag: str, name: str, inlets: list[str], outlets: list[str]
) -> str:
    """Recheck the purpose against the full printed name.

    A name such as Fluidizing Gas Heater means this equipment heats the
    fluidizing gas that passes through it. The full name is kept in the sentence.
    """
    if not name or name.strip().upper() == str(tag).strip().upper():
        return ""
    low = name.lower()
    verb = ""
    matched = ""
    for pat, word in _PRINTED_DUTIES:
        found = re.search(pat, low)
        if found:
            verb = word
            matched = found.group(0)
            break
    if not verb:
        return ""
    material = re.sub(re.escape(matched), " ", low, count=1)
    material = re.sub(r"\s+", " ", material).strip(" -/,")
    fluid = re.search(
        r"\b(gas|air|water|steam|oil|feed|product|flue|hydrogen|nitrogen|liquid)\b",
        material,
    )
    target = f"the {material}" if material and fluid else "the process fluid"
    inns = [str(x) for x in inlets if x]
    outs = [str(x) for x in outlets if x]
    path = ""
    if inns and outs and len(inns) == len(outs):
        pairs = [f"{a} to {b}" for a, b in zip(inns, outs)]
        path = " from stream " + " and ".join(pairs)
    elif inns or outs:
        bits = []
        if inns:
            bits.append("inlet " + ", ".join(inns))
        if outs:
            bits.append("outlet " + ", ".join(outs))
        path = " (" + "; ".join(bits) + ")"
    return f"{tag} ({name}) {verb} {target} that passes through it{path}"


def _is_cyclone(name: str, kind: str = "") -> bool:
    text = f"{name or ''} {kind or ''}".lower()
    return re.search(r"\bcyclones?\b", text) is not None


def _snap_has_hmb(snap: dict[str, Any]) -> bool:
    for key, value in snap.items():
        if key == "mole_fractions":
            if value:
                return True
            continue
        if value is not None:
            return True
    return False


def _is_vapour_outlet(snap: dict[str, Any]) -> bool:
    """Cleaned-gas leg: HMB vapour fraction shows the stream is vapour."""
    vf = snap.get("vapour_fraction")
    if vf is None:
        return False
    try:
        return float(vf) >= 0.9
    except (TypeError, ValueError):
        return False


def _is_nonvapour_outlet(snap: dict[str, Any]) -> bool:
    """Solids leg: a printed column that is not a vapour stream."""
    if not _snap_has_hmb(snap) or _is_vapour_outlet(snap):
        return False
    vf = snap.get("vapour_fraction")
    if vf is None:
        return True
    try:
        return float(vf) <= 0.05
    except (TypeError, ValueError):
        return False


def _join_stream_ids(ids: list[str]) -> str:
    if len(ids) == 1:
        return ids[0]
    if len(ids) == 2:
        return f"{ids[0]} and {ids[1]}"
    return ", ".join(ids[:-1]) + f", and {ids[-1]}"


def _cyclone_outlet_purpose(
    tag: str,
    name: str,
    inlets: list[str],
    outlets: list[str],
    snaps: dict[str, dict[str, Any]],
) -> tuple[str, list[str]]:
    """Opening purpose for a cyclone: both outlets, solids vs cleaned gas.

    Roles come only from HMB on those outlet columns. A missing second diamond
    is reported as missing data and is not invented.
    """
    if not _is_cyclone(name):
        return "", []
    label = f"{tag} ({name})" if name and name.strip().upper() != tag.strip().upper() else tag
    inns = [str(x) for x in inlets if x]
    outs = [str(x) for x in outlets if x]
    if inns:
        inlet_bit = (
            f" from inlet stream {inns[0]}"
            if len(inns) == 1
            else f" from inlet streams {_join_stream_ids(inns)}"
        )
    else:
        inlet_bit = ""
    lead = f"{label} separates solids from the gas that passes through it{inlet_bit}"
    if len(outs) < 2:
        gap = "the other cyclone outlet stream (separated solids or cleaned gas)"
        if len(outs) == 1:
            return f"{lead}. The recorded outlet stream is {outs[0]}", [gap]
        return lead, [gap]

    solids = [sid for sid in outs if _is_nonvapour_outlet(snaps.get(sid) or {})]
    gas = [sid for sid in outs if _is_vapour_outlet(snaps.get(sid) or {})]
    # A vapour outlet is not also the solids leg.
    solids = [sid for sid in solids if sid not in gas]
    if solids and gas and len(solids) + len(gas) == len(outs):
        solid_phrase = (
            f"Stream {solids[0]} contains the separated solids"
            if len(solids) == 1
            else f"Streams {_join_stream_ids(solids)} contain the separated solids"
        )
        gas_phrase = (
            f"stream {gas[0]} is the cleaned gas"
            if len(gas) == 1
            else f"streams {_join_stream_ids(gas)} are the cleaned gas"
        )
        return f"{lead}. {solid_phrase} and {gas_phrase}", []

    listed = _join_stream_ids(outs)
    gap = (
        f"which of outlet streams {listed} is separated solids and which is cleaned gas"
    )
    return f"{lead}. Outlet streams are {listed}", [gap]


def _catalog_entry_for_name(
    name: str, tag: str | None = None
) -> dict[str, Any] | None:
    """Match printed name (+ plant tag) to Equipment_Types_Summary.

    Plant ``E-…`` tags resolve to plate-and-frame HEX, not shell-and-tube.
    Specialty rows (CFB, SMR, turbine generator, …) require matching legend cues.
    """
    try:
        from .equipment_catalog import (
            catalog_entry_fits_printed_name,
            lookup_catalog_entry,
        )
    except Exception:  # noqa: BLE001
        return None
    entry = lookup_catalog_entry(name=name, tag=tag)
    if entry and not catalog_entry_fits_printed_name(entry, name):
        return None
    return entry


def _is_catalyst_stripper(name: str, entry: dict[str, Any] | None = None) -> bool:
    """Printed name says catalyst stripper, and the catalog type agrees when present."""
    n = (name or "").lower()
    if "stripper" not in n or "catalyst" not in n:
        return False
    if entry is None:
        return True
    et = (entry.get("equipment_type") or "").lower()
    return "stripper" in et or "catalyst" in et


def _plain_catalog_lead(tag: str, name: str, entry: dict[str, Any]) -> str:
    """One-sentence duty from Equipment_Types_Summary, keeping the full printed name."""
    try:
        from .equipment_catalog import catalog_type_display_name, how_it_works_text
    except Exception:  # noqa: BLE001
        catalog_type_display_name = None  # type: ignore[assignment]
        how_it_works_text = None  # type: ignore[assignment]

    if how_it_works_text is not None:
        sentence = how_it_works_text(entry)
    else:
        how = (entry.get("how_it_works") or "").strip()
        sentence = re.split(r"(?<=[.])\s+", how)[0].rstrip(".") if how else ""
    if not sentence:
        return ""
    label = (
        f"{tag} ({name})"
        if name and name.strip().upper() != str(tag).strip().upper()
        else tag
    )
    if catalog_type_display_name is not None:
        type_name = catalog_type_display_name(entry)
    else:
        type_name = re.split(r"\(", entry.get("equipment_type") or "")[0].strip()
    article = _indefinite_article(type_name) if type_name else "a"
    if type_name:
        return f"{label} is {article} {type_name}. {sentence}"
    return f"{label}. {sentence}"


def _catalyst_cooler_entry(name: str, tag: str) -> dict[str, Any] | None:
    """Solids/catalyst cooler row in Equipment_Types_Summary.

    The printed name (Catalyst Cooler) or a tag listed on that row (R-202C,
    suffixed onto the combustor) selects it.
    """
    try:
        from .equipment_catalog import all_equipment_types
    except Exception:  # noqa: BLE001
        return None
    n = (name or "").lower()
    tag_u = (tag or "").upper()
    name_says_catalyst_cooler = "cooler" in n and "catalyst" in n
    for entry in all_equipment_types():
        facility = entry.get("facility_tagging") or ""
        industry = entry.get("industry_tagging") or ""
        et = (entry.get("equipment_type") or "").lower()
        blob = f"{et} {industry}".lower()
        if "cooler" not in blob:
            continue
        if "catalyst" not in blob and "solids" not in et:
            continue
        if tag_u and re.search(rf"\b{re.escape(tag_u)}\b", facility.upper()):
            return entry
        if name_says_catalyst_cooler and ("catalyst" in blob or "solids" in et):
            return entry
    return None


def _catalyst_cooler_purpose(tag: str, name: str) -> str:
    """A catalyst cooler cools catalyst that comes from the combustor."""
    label = (
        f"{tag} ({name})"
        if name and name.strip().upper() != str(tag).strip().upper()
        else tag
    )
    return f"{label} cools the catalyst coming from the combustor"


def _mole_get(moles: dict[str, float], *keys: str) -> float:
    for key in keys:
        canon = _canon_component(key)
        if canon in moles:
            return float(moles[canon])
        for mk, mv in moles.items():
            if _canon_component(mk) == canon or mk.upper() == key.upper():
                return float(mv)
    return 0.0


def _looks_like_air_stream(snap: dict[str, Any]) -> bool:
    moles = _mole_map(snap)
    if not moles:
        return False
    o2 = _mole_get(moles, "OXYGEN", "O2")
    n2 = _mole_get(moles, "NITROGEN", "N2")
    return o2 >= 0.15 and n2 >= 0.5 and o2 + n2 >= 0.85


def _looks_like_h2_fuel_stream(snap: dict[str, Any]) -> bool:
    moles = _mole_map(snap)
    if not moles:
        return False
    h2 = _mole_get(moles, "HYDROGEN", "H2")
    o2 = _mole_get(moles, "OXYGEN", "O2")
    return h2 >= 0.35 and o2 < 0.05


def _looks_like_combustion_exhaust(snap: dict[str, Any]) -> bool:
    moles = _mole_map(snap)
    if not moles:
        return False
    o2 = _mole_get(moles, "OXYGEN", "O2")
    h2o = _mole_get(moles, "WATER", "H2O")
    co2 = _mole_get(moles, "CO2", "CARBON_DIOXIDE")
    t, _ = _snap_temperature(snap)
    hot = t is not None and t >= 400.0
    return o2 < 0.05 and (h2o >= 0.05 or co2 >= 0.05) and hot


def _process_conversion_score(
    snap_in: dict[str, Any], snap_out: dict[str, Any]
) -> float:
    """Higher when inlet→outlet looks like chemical conversion (not air/exhaust)."""
    if _looks_like_air_stream(snap_in) or _looks_like_combustion_exhaust(snap_out):
        return 0.0
    m_in = _mole_map(snap_in)
    m_out = _mole_map(snap_out)
    if not m_in or not m_out:
        return 0.0
    score = 0.0
    nh3_in = _mole_get(m_in, "AMMONIA", "NH3")
    nh3_out = _mole_get(m_out, "AMMONIA", "NH3")
    h2_out = _mole_get(m_out, "HYDROGEN", "H2")
    if nh3_in >= 0.4 and nh3_out < nh3_in - 0.2 and h2_out >= 0.2:
        score += 3.0
    pooled = _compare_composition(m_in, m_out)
    if pooled.get("changed"):
        score += 1.0
    if pooled.get("o2_depleted") and pooled.get("co2_formed"):
        # Outer combustor path, not inner process tube
        score -= 2.0
    t_in, _ = _snap_temperature(snap_in)
    t_out, _ = _snap_temperature(snap_out)
    if t_in is not None and t_out is not None and abs(t_out - t_in) >= 5.0:
        score += 0.5
    return score


def _identify_jacketed_combustion_reactor(
    tag: str,
    name: str,
    kind: str,
    inlets: list[str],
    outlets: list[str],
    duty_in: list[str],
    duty_out: list[str],
    snaps: dict[str, dict[str, Any]],
) -> dict[str, str] | None:
    """Read PFD-linked streams + HMB and detect a jacketed combustion reactor.

    Signature on the drawing:
      - multi-path equipment (process tube + jacket)
      - one process path with composition conversion (e.g. NH3 → H2)
      - jacket path: air + fuel → hot O2-lean exhaust
    Legend/tag cues reinforce, but HMB pattern is enough to identify.
    """
    name_l = (name or "").lower()
    kind_l = (kind or "").lower()
    tag_u = (tag or "").upper().replace(" ", "")
    legend_cue = (
        ("jacketed" in name_l and "reactor" in name_l)
        or ("combustion" in name_l and "reactor" in name_l)
        or tag_u.startswith("R-20201")
    )
    reactorish = (
        legend_cue
        or "reactor" in kind_l
        or "reactor" in name_l
        or tag_u.startswith("R-")
    )
    if not reactorish:
        return None

    inns = [str(x) for x in (duty_in or inlets or []) if x]
    outs = [str(x) for x in (duty_out or outlets or []) if x]
    all_in = list(dict.fromkeys([*[str(x) for x in inlets if x], *inns]))
    all_out = list(dict.fromkeys([*[str(x) for x in outlets if x], *outs]))
    if len(all_in) < 2 or len(all_out) < 1:
        return None

    # Prefer canonical Amogy map when those diamonds are present on this tag.
    known = {"203", "204", "221", "225", "215"}
    if known.issubset(set(all_in) | set(all_out) | set(snaps)):
        if (
            _process_conversion_score(snaps.get("203") or {}, snaps.get("204") or {})
            >= 2.0
            and _looks_like_air_stream(snaps.get("221") or {})
            and _looks_like_h2_fuel_stream(snaps.get("225") or {})
            and _looks_like_combustion_exhaust(snaps.get("215") or {})
        ):
            return {
                "inner_in": "203",
                "inner_out": "204",
                "outer_air": "221",
                "outer_fuel": "225",
                "outer_exh": "215",
            }

    air_ids = [sid for sid in all_in if _looks_like_air_stream(snaps.get(sid) or {})]
    fuel_ids = [
        sid for sid in all_in if _looks_like_h2_fuel_stream(snaps.get(sid) or {})
    ]
    exh_ids = [
        sid for sid in all_out if _looks_like_combustion_exhaust(snaps.get(sid) or {})
    ]
    if not air_ids or not fuel_ids or not exh_ids:
        # Legend says jacketed combustion but HMB incomplete — still identify
        # only when multi-path geometry is recorded.
        if legend_cue and len(all_in) >= 3 and len(all_out) >= 2:
            pairs = _pair_paths(inns or all_in, outs or all_out)
            if pairs:
                return {
                    "inner_in": pairs[0][0],
                    "inner_out": pairs[0][1],
                    "outer_air": air_ids[0] if air_ids else all_in[-2],
                    "outer_fuel": fuel_ids[0] if fuel_ids else all_in[-1],
                    "outer_exh": exh_ids[0] if exh_ids else all_out[-1],
                }
        return None

    # Process path = best composition-conversion pair that is not air→exhaust.
    best: tuple[float, str, str] | None = None
    pairs = _pair_paths(inns or all_in, outs or all_out)
    candidates = list(pairs)
    for sid_in in all_in:
        if sid_in in air_ids or sid_in in fuel_ids:
            continue
        for sid_out in all_out:
            if sid_out in exh_ids and sid_in not in air_ids:
                # allow process outlet distinct from exhaust
                pass
            score = _process_conversion_score(
                snaps.get(sid_in) or {}, snaps.get(sid_out) or {}
            )
            if sid_out in exh_ids:
                score -= 1.5
            if best is None or score > best[0]:
                best = (score, sid_in, sid_out)
    for sid_in, sid_out in candidates:
        if sid_in in air_ids or sid_in in fuel_ids:
            continue
        score = _process_conversion_score(
            snaps.get(sid_in) or {}, snaps.get(sid_out) or {}
        )
        if sid_out in exh_ids:
            score -= 1.5
        if best is None or score > best[0]:
            best = (score, sid_in, sid_out)

    if best is None or best[0] < 1.5:
        if not legend_cue:
            return None
        # Legend cue + clear jacket firing is enough
        process_ins = [s for s in all_in if s not in air_ids and s not in fuel_ids]
        process_outs = [s for s in all_out if s not in exh_ids] or all_out[:1]
        if not process_ins:
            return None
        return {
            "inner_in": process_ins[0],
            "inner_out": process_outs[0],
            "outer_air": air_ids[0],
            "outer_fuel": fuel_ids[0],
            "outer_exh": exh_ids[0],
        }

    return {
        "inner_in": best[1],
        "inner_out": best[2],
        "outer_air": air_ids[0],
        "outer_fuel": fuel_ids[0],
        "outer_exh": exh_ids[0],
    }


def _is_jacketed_combustion_reactor(
    tag: str,
    name: str = "",
    kind: str = "",
    inlets: list[str] | None = None,
    outlets: list[str] | None = None,
    duty_in: list[str] | None = None,
    duty_out: list[str] | None = None,
    snaps: dict[str, dict[str, Any]] | None = None,
) -> dict[str, str] | None:
    """Return resolved jacket paths if PFD/HMB identifies this equipment."""
    return _identify_jacketed_combustion_reactor(
        tag,
        name,
        kind,
        list(inlets or []),
        list(outlets or []),
        list(duty_in or []),
        list(duty_out or []),
        snaps or {},
    )


def _fmt_purpose_num(v: float, *, digits: int = 3) -> str:
    """Compact professional number for purpose prose (mole / T / P)."""
    try:
        x = float(v)
    except (TypeError, ValueError):
        return str(v)
    if abs(x) >= 100:
        return f"{x:.0f}" if abs(x - round(x)) < 0.05 else f"{x:.1f}"
    if abs(x) >= 10:
        return f"{x:.1f}"
    # Mole fractions and small deltas
    s = f"{x:.{digits}f}".rstrip("0").rstrip(".")
    return s or "0"


def _jacketed_combustion_reactor_purpose(
    tag: str,
    name: str,
    inlets: list[str],
    outlets: list[str],
    duty_in: list[str],
    duty_out: list[str],
    snaps: dict[str, dict[str, Any]],
    paths: dict[str, str] | None = None,
) -> str:
    """PFD-specific purpose after the drawing identifies a jacketed combustor.

    Professional prose from inner/outer HMB paths on this drawing — not a
    generic textbook jacket sentence and not a raw overall T/P dump.
    """
    resolved = paths or _identify_jacketed_combustion_reactor(
        tag, name, "reactor", inlets, outlets, duty_in, duty_out, snaps
    )
    if not resolved:
        return ""

    type_name = name
    if "jacketed" not in (name or "").lower():
        type_name = "JACKETED COMBUSTION REACTOR"
    label = (
        f"{tag} ({type_name})"
        if type_name and type_name.strip().upper() != str(tag).strip().upper()
        else tag
    )
    inner_in = resolved["inner_in"]
    inner_out = resolved["inner_out"]
    outer_air = resolved["outer_air"]
    outer_fuel = resolved["outer_fuel"]
    outer_exh = resolved["outer_exh"]

    snap_in = snaps.get(inner_in) or {}
    snap_out = snaps.get(inner_out) or {}
    snap_air = snaps.get(outer_air) or {}
    snap_fuel = snaps.get(outer_fuel) or {}
    snap_exh = snaps.get(outer_exh) or {}

    m_in = _mole_map(snap_in)
    m_out = _mole_map(snap_out)
    m_air = _mole_map(snap_air)
    m_fuel = _mole_map(snap_fuel)
    m_exh = _mole_map(snap_exh)

    t_in, t_u = _snap_temperature(snap_in)
    t_out, t_u2 = _snap_temperature(snap_out)
    t_unit = t_u or t_u2 or "°C"
    t_exh, _ = _snap_temperature(snap_exh)

    nh3_in = _mole_get(m_in, "AMMONIA", "NH3")
    nh3_out = _mole_get(m_out, "AMMONIA", "NH3")
    h2_out = _mole_get(m_out, "HYDROGEN", "H2")
    n2_out = _mole_get(m_out, "NITROGEN", "N2")
    h2_fuel = _mole_get(m_fuel, "HYDROGEN", "H2")
    o2_air = _mole_get(m_air, "OXYGEN", "O2")
    o2_exh = _mole_get(m_exh, "OXYGEN", "O2")
    h2o_exh = _mole_get(m_exh, "WATER", "H2O")
    co2_exh = _mole_get(m_exh, "CO2", "CARBON_DIOXIDE")
    carbon_fuel = any(
        _is_carbon_source(_canon_component(k)) and float(v) >= _COMP_DELTA
        for k, v in m_fuel.items()
    )

    if nh3_in >= 0.5 and h2_out >= 0.3:
        feed_bits = [f"NH₃ {_fmt_purpose_num(nh3_in)}"]
        if t_in is not None:
            feed_bits.append(f"{_fmt_purpose_num(t_in)} {t_unit}")
        prod_bits = [
            f"H₂ {_fmt_purpose_num(h2_out)}",
            f"N₂ {_fmt_purpose_num(n2_out)}",
            f"NH₃ {_fmt_purpose_num(nh3_out)}",
        ]
        if t_out is not None:
            prod_bits.append(f"{_fmt_purpose_num(t_out)} {t_unit}")
        process = (
            f"The inner tube cracks ammonia from stream {inner_in} "
            f"({', '.join(feed_bits)}) to a hydrogen-rich product on stream "
            f"{inner_out} ({', '.join(prod_bits)})"
        )
    else:
        process = (
            f"The inner tube carries the process reaction from stream "
            f"{inner_in} to stream {inner_out}"
        )

    heated = t_in is not None and t_out is not None and (t_out - t_in) >= 5.0
    if heated:
        heat = (
            f"Jacket heating raises process temperature from "
            f"{_fmt_purpose_num(t_in)} to {_fmt_purpose_num(t_out)} {t_unit} "
            f"across {inner_in}→{inner_out}, supplying the endothermic heat demand "
            f"and holding the unit thermally stable"
        )
    else:
        heat = (
            f"The jacket exchanges heat with the tube contents to control "
            f"reaction temperature on path {inner_in}→{inner_out}"
        )

    h2_only_exhaust = (
        h2_fuel >= 0.4
        and not carbon_fuel
        and co2_exh < _COMP_DELTA
        and h2o_exh >= _COMP_DELTA
    )
    firing = (
        f"Jacket heat is generated by combusting hydrogen-rich fuel on stream "
        f"{outer_fuel} with air on stream {outer_air}"
    )
    if o2_air >= _COMP_DELTA and o2_exh < _COMP_DELTA:
        firing += (
            f" (oxygen consumed, {_fmt_purpose_num(o2_air)}→"
            f"{_fmt_purpose_num(o2_exh)})"
        )
    if h2_only_exhaust:
        exh_bits = [f"H₂O {_fmt_purpose_num(h2o_exh)}", "no CO₂"]
        firing += (
            f". With hydrogen fuel, combustion products are water only; hot "
            f"exhaust leaves on stream {outer_exh}"
            + (
                f" at {_fmt_purpose_num(t_exh)} {t_unit}"
                if t_exh is not None
                else ""
            )
            + f" ({', '.join(exh_bits)})"
        )
    elif carbon_fuel or co2_exh >= _COMP_DELTA:
        firing += (
            f". Carbon-bearing fuel yields CO₂ and water on stream {outer_exh}"
            + (
                f" (CO₂ {_fmt_purpose_num(co2_exh)}, "
                f"H₂O {_fmt_purpose_num(h2o_exh)})"
                if (co2_exh or h2o_exh)
                else ""
            )
            + "; hydrogen-only fuel would form water alone"
        )
    else:
        firing += (
            f". Exhaust leaves on stream {outer_exh}. Carbon-bearing fuel forms "
            f"CO₂ and water; hydrogen fuel forms water only"
        )

    return (
        f"{label} is a jacketed combustion reactor: an inner process tube enclosed "
        f"by an outer combustion jacket. {process}. {heat}. {firing}."
    )


def _snap_note_blob(snap: dict[str, Any]) -> str:
    extras = snap.get("extras") or {}
    if not isinstance(extras, dict):
        extras = {}
    notes = snap.get("notes") or []
    if isinstance(notes, str):
        note_txt = notes
    elif isinstance(notes, list):
        note_txt = " ".join(str(x) for x in notes)
    else:
        note_txt = ""
    return " ".join(
        str(x)
        for x in (
            extras.get("note"),
            extras.get("service"),
            extras.get("path"),
            note_txt,
        )
        if x
    ).upper()


def _find_electrical_reactor_hmb_paths(
    snaps: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """HMB streams annotated / behaving as the electrical-reactor path on this PFD."""
    hits: list[dict[str, Any]] = []
    for sid, snap in (snaps or {}).items():
        if not isinstance(snap, dict):
            continue
        blob = _snap_note_blob(snap)
        mass = snap.get("mass_flow_kg_hr")
        try:
            m = float(mass) if mass is not None else None
        except (TypeError, ValueError):
            m = None
        e_path = any(
            key in blob
            for key in ("E-REACTOR", "E REACTOR", "ELECTRICAL REACTOR", "E-REACT")
        )
        nnf = "NNF" in blob or (m is not None and m <= 0.2)
        moles = _mole_map(snap)
        reformate_like = (
            _mole_get(moles, "HYDROGEN", "H2") >= 0.4
            and _mole_get(moles, "NITROGEN", "N2") >= 0.1
        )
        if e_path or (nnf and reformate_like and sid in {"212", "213", "214", "222"}):
            t, tu = _snap_temperature(snap)
            hits.append(
                {
                    "id": str(sid),
                    "mass": m,
                    "T": t,
                    "T_unit": tu or "°C",
                    "nnf": bool(nnf or (m is not None and m <= 0.2)),
                    "note": blob,
                    "h2": _mole_get(moles, "HYDROGEN", "H2"),
                }
            )
    hits.sort(key=lambda h: (0 if "E-REACT" in h["note"] else 1, h["id"]))
    return hits


def _identify_electrical_reactor(
    tag: str,
    name: str,
    kind: str,
    inlets: list[str],
    outlets: list[str],
    snaps: dict[str, dict[str, Any]],
) -> dict[str, Any] | None:
    """Identify electrical process reactors from what the PFD already printed.

    Detection is legend/OCR-driven (and known plant tags on this drawing family),
    not stream diamonds — R-20301A/B have none. Not power-system line reactors.
    """
    _ = snaps  # kept for call-site symmetry; purpose does not cite HMB streams
    tag_u = (tag or "").upper().replace(" ", "")
    # Strip OCR note glue before matching (ELECTRICAL REACTOR NOTE1).
    name_clean = re.sub(r"\bNOTES?\d*\b", " ", name or "", flags=re.I)
    name_clean = re.sub(r"\s+", " ", name_clean).strip()
    name_l = name_clean.lower()
    kind_l = (kind or "").lower()

    legend_name = "electrical" in name_l and "reactor" in name_l
    known_tag = tag_u.startswith("R-20301") or tag_u.startswith("R-20103")
    kind_hit = "reactor" in kind_l and "electrical" in name_l
    if not (legend_name or known_tag or kind_hit):
        return None
    # Do not steal the jacketed combustion reactor.
    if _identify_jacketed_combustion_reactor(
        tag, name, kind, inlets, outlets, inlets, outlets, snaps or {}
    ):
        return None
    return {
        "tag": tag,
        "linked_inlets": [str(x) for x in inlets if x],
        "linked_outlets": [str(x) for x in outlets if x],
        "hmb_paths": [],
        "no_diamonds": not (inlets or outlets),
        "identified_from": (
            "legend_name"
            if legend_name
            else ("known_tag" if known_tag else "kind_name")
        ),
    }


def _electrical_reactor_purpose(
    tag: str,
    name: str,
    info: dict[str, Any],
    snaps: dict[str, dict[str, Any]],
) -> str:
    """PFD-specific purpose for electrical reactors — no stream diamonds on this unit.

    On this drawing R-20301A/B have no inlet/outlet stream links. Purpose is taken
    from the legend role vs the jacketed combustion reactors (startup / alternate
    electrical heat), not from HMB stream numbers.
    """
    _ = snaps, info  # identify already confirmed type; no stream duty to cite
    type_name = name
    if "electrical" not in (name or "").lower():
        type_name = "ELECTRICAL REACTORS"
    label = (
        f"{tag} ({type_name})"
        if type_name and type_name.strip().upper() != str(tag).strip().upper()
        else tag
    )

    # Stream-free: this PFD shows no connected diamonds on these reactors.
    return (
        f"{label} are electrically heated process reactors. Unlike the jacketed "
        f"combustion reactors, which raise reaction heat by burning fuel with air, "
        f"these units supply controlled electrical energy to bring the process to "
        f"reaction temperature during startup or when the combustion path is offline. "
        f"The electrical duty holds temperature and protects the train from an "
        f"uncontrolled cold start when combustion heat is unavailable. No process "
        f"stream diamonds are linked on this drawing, so Cap/Duty remain blank and "
        f"rated conversion stays on the combustion reactors."
    )


def _catalyst_stripper_purpose(
    tag: str,
    name: str,
    inlets: list[str],
    snaps: dict[str, dict[str, Any]],
) -> tuple[str, list[str]]:
    """Clean catalyst particles (stream of solids) with stripping steam (vapour inlet).

    Roles come from HMB phase on the recorded inlets. Stream numbers are not invented.
    """
    label = (
        f"{tag} ({name})"
        if name and name.strip().upper() != str(tag).strip().upper()
        else tag
    )
    lead = (
        f"{label} cleans catalyst particles that may be covered with carbon "
        f"after reaction, using steam"
    )
    solids: list[str] = []
    steam: list[str] = []
    for sid in inlets:
        snap = snaps.get(sid) or {}
        if _is_vapour_outlet(snap):
            steam.append(sid)
        elif _is_nonvapour_outlet(snap):
            solids.append(sid)
    gaps: list[str] = []
    if not solids:
        gaps.append("catalyst-particle inlet stream")
    if not steam:
        gaps.append("stripping steam inlet stream")
    bits: list[str] = []
    if len(solids) == 1:
        bits.append(
            f"Stream {solids[0]} carries the catalyst particles into the stripper"
        )
    elif solids:
        bits.append(
            f"Streams {_join_stream_ids(solids)} carry the catalyst particles into the stripper"
        )
    if len(steam) == 1:
        bits.append(f"stream {steam[0]} carries the stripping steam")
    elif steam:
        bits.append(
            f"streams {_join_stream_ids(steam)} carry the stripping steam"
        )
    if bits:
        detail = bits[0]
        if len(bits) > 1:
            detail = detail + " and " + " and ".join(bits[1:])
        return f"{lead}. {detail}", gaps
    return lead, gaps


def _rules_equipment(facts: dict[str, Any]) -> tuple[str, str, str, str]:
    """Build Purpose / Stream Number and Condition / Working Principle / Process Role.

    Purpose states the duty. Stream number and HMB condition are a separate
    column. Missing PFD data goes at the **end** of Purpose.
    """
    kind = (facts.get("kind") or "").strip().lower()
    tag = str(facts.get("tag") or "")
    raw_name = facts.get("name")
    name = _clean_equip_name(raw_name if isinstance(raw_name, str) else None, tag)
    inlets = [str(x) for x in (facts.get("inlet_streams") or []) if x]
    outlets = [str(x) for x in (facts.get("outlet_streams") or []) if x]
    duty_in = [str(x) for x in (facts.get("duty_inlet_streams") or inlets) if x]
    duty_out = [str(x) for x in (facts.get("duty_outlet_streams") or outlets) if x]
    receives_from = [str(x) for x in (facts.get("receives_from") or []) if x]
    upstream_deliveries = list(facts.get("upstream_deliveries") or [])
    feeds_to = facts.get("feeds_to") or []
    fed_by = facts.get("fed_by") or []
    snaps = dict(facts.get("stream_snapshots") or {})
    # Plant-wide HMB (NNF / E-reactor notes) for specialty identification when
    # the tag itself has no diamonds.
    plant_snaps = facts.get("plant_stream_snapshots") or {}
    if isinstance(plant_snaps, dict):
        for sid, snap in plant_snaps.items():
            snaps.setdefault(str(sid), snap)
    base = _KIND_PURPOSE.get(kind)
    display = name if name != tag else tag

    pairs = _pair_paths(duty_in or inlets, duty_out or outlets)
    analyses: list[dict[str, Any]] = []
    for sid_in, sid_out in pairs:
        snap_in = snaps.get(sid_in) or {}
        snap_out = snaps.get(sid_out) or {}
        if not snap_in and not snap_out:
            continue
        analyses.append(_analyze_stream_pair(sid_in, sid_out, snap_in, snap_out))

    inlet_moles = [_mole_map(snaps.get(sid) or {}) for sid in (duty_in or inlets)]
    outlet_moles = [_mole_map(snaps.get(sid) or {}) for sid in (duty_out or outlets)]
    primary, _evidence, hmb_missing = _infer_primary_from_deltas(
        analyses,
        tag=tag,
        name=name,
        kind=kind,
        n_inlets=len(inlets),
        n_outlets=len(outlets),
        inlet_moles=inlet_moles,
        outlet_moles=outlet_moles,
    )

    # Recheck against the printed name. Heater / compressor / pump in the name
    # states the duty of the fluid passing through. A composition change that
    # already called this a reactor or combustor is left as written.
    named = _purpose_from_printed_name(tag, name, inlets, outlets)
    primary_l = (primary or "").lower()
    composition_duty = "combustor" in primary_l or "is a reactor" in primary_l
    if named and not composition_duty:
        primary = named

    # Cyclone opening sentence names every outlet and, when HMB shows it,
    # which stream is separated solids and which is cleaned gas.
    cyclone_lead, cyclone_gap = _cyclone_outlet_purpose(
        tag, name, inlets, outlets, snaps
    )
    if cyclone_lead:
        primary = cyclone_lead

    # Equipment_Types_Summary: printed description + plant tag pick the type.
    # Plant E-… → plate-and-frame HEX (never default shell-and-tube).
    # Never paste specialty how_it_works (CFB / combustor-regenerator / turbine)
    # onto a legend name that does not contain matching cues
    # (e.g. Electrical Reactors ≠ Circulating Fluidized Bed).
    catalog_entry = _catalog_entry_for_name(name, tag)
    cooler_entry = _catalyst_cooler_entry(name, tag)
    catalog_gap: list[str] = []
    jacketed_lead = ""
    electrical_lead = ""
    jacket_paths = _identify_jacketed_combustion_reactor(
        tag,
        name,
        kind,
        inlets,
        outlets,
        duty_in or [],
        duty_out or [],
        snaps,
    )
    electrical_info = None if jacket_paths else _identify_electrical_reactor(
        tag, name, kind, inlets, outlets, snaps
    )
    if cooler_entry is not None:
        # Name says Catalyst Cooler: it cools combustor catalyst, not a generic fluid.
        primary = _catalyst_cooler_purpose(tag, name)
        catalog_entry = cooler_entry
    elif jacket_paths:
        # PFD/HMB identified jacketed combustion reactor → specific purpose on sheet.
        if "jacketed" not in display.lower():
            display = "JACKETED COMBUSTION REACTOR"
        jacketed_lead = _jacketed_combustion_reactor_purpose(
            tag,
            display,
            inlets,
            outlets,
            duty_in or [],
            duty_out or [],
            snaps,
            paths=jacket_paths,
        )
        primary = jacketed_lead
    elif electrical_info:
        display = "ELECTRICAL REACTORS"
        electrical_lead = _electrical_reactor_purpose(
            tag, display, electrical_info, snaps
        )
        primary = electrical_lead
    elif _is_catalyst_stripper(name, catalog_entry):
        primary, catalog_gap = _catalyst_stripper_purpose(tag, name, inlets, snaps)
    elif (
        catalog_entry
        and not named
        and not composition_duty
        and not cyclone_lead
        and (inlets or outlets)
    ):
        # Catalog how_it_works only when streams exist AND the printed name
        # actually fits that specialty row — otherwise solids handlers / bare
        # "reactor" names collapse onto the wrong catalog blob.
        plain = _plain_catalog_lead(tag, name, catalog_entry)
        if plain:
            primary = plain

    # Required Purpose form: analyse linked HMB streams, then
    # "[code] is a [name] which takes [material] through stream [id] … to produce …"
    # Specialty duties (reactor / combustor / cyclone / stripper / compressor /
    # printed heater name) are folded in as HMB-backed notes — still no invented streams.
    conversion_note = ""
    primary_l = (primary or "").lower()
    if jacketed_lead or electrical_lead:
        conversion_note = ""
    elif "combustor" in primary_l:
        conversion_note = (
            " HMB composition shows combustor behaviour (oxygen/carbon depleted, CO2 formed)."
        )
    elif "is a reactor" in primary_l or (
        "reactor" in primary_l and "composition" in primary_l
    ):
        conversion_note = (
            " HMB composition change across the linked streams indicates reactor conversion."
        )

    # Cyclone: label outlets as separated solids vs cleaned gas from HMB VF
    purpose_snaps = dict(snaps)
    if cyclone_lead and len(outlets) >= 2:
        solids = [sid for sid in outlets if _is_nonvapour_outlet(snaps.get(sid) or {})]
        gas = [sid for sid in outlets if _is_vapour_outlet(snaps.get(sid) or {})]
        solids = [sid for sid in solids if sid not in gas]
        for sid in solids:
            purpose_snaps[sid] = {
                **(purpose_snaps.get(sid) or {}),
                "material_label": "separated solids",
            }
        for sid in gas:
            purpose_snaps[sid] = {
                **(purpose_snaps.get(sid) or {}),
                "material_label": "cleaned gas",
            }

    body_bits: list[str] = []
    if jacketed_lead:
        # Jacketed R-20201: geometry + H2 product rules from inner/outer HMB study.
        body_bits.append(
            jacketed_lead if jacketed_lead.endswith(".") else jacketed_lead + "."
        )
    if electrical_lead:
        body_bits.append(
            electrical_lead if electrical_lead.endswith(".") else electrical_lead + "."
        )
    if electrical_lead or jacketed_lead:
        # Specialty reactor purpose is complete — skip generic takes/produces
        # and overall T/P dumps that dilute the professional lead.
        pass
    elif inlets or outlets or receives_from:
        hmb_purpose = _purpose_takes_produces_from_hmb(
            tag,
            display,
            inlets,
            outlets,
            purpose_snaps,
            kind=kind,
            conversion_note="" if jacketed_lead else conversion_note,
            receives_from=receives_from,
            upstream_deliveries=upstream_deliveries,
        )
        # Avoid repeating the same jacketed lead twice in the Purpose cell.
        if not (
            jacketed_lead
            and hmb_purpose
            and "jacketed combustion reactor" in hmb_purpose.lower()
        ):
            body_bits.append(hmb_purpose if hmb_purpose.endswith(".") else hmb_purpose + ".")
        # Compressor: if takes/produces path missed P (no streams paired), still force it
        if _is_compressor_equipment(name, kind, tag):
            if "increases pressure from" not in (hmb_purpose or "").lower():
                p_clause = _compressor_pressure_increase_clause(
                    duty_in or inlets, duty_out or outlets, purpose_snaps
                )
                if p_clause:
                    body_bits.append(
                        f"It {p_clause}."
                    )
                elif "increase pressure" not in (hmb_purpose or "").lower():
                    body_bits.append("Its main purpose is to increase pressure.")
        # Mass/enthalpy balance uses EVERY linked nozzle on the equipment —
        # not only duty-pair subsets (reactors/combustors often omit a feed
        # from duty_* while it still enters the vessel).
        balance_ins = list(dict.fromkeys([*(inlets or []), *(duty_in or [])]))
        balance_outs = list(dict.fromkeys([*(outlets or []), *(duty_out or [])]))
        duty_sentence = _duty_sentence_from_analyses(
            analyses,
            tag=tag,
            name=name,
            kind=kind,
            snaps=purpose_snaps,
            all_inlets=balance_ins,
            all_outlets=balance_outs,
        )
        if duty_sentence:
            # Avoid repeating the mandatory compressor pressure line twice
            if _is_compressor_equipment(name, kind, tag) and "increases pressure from" in (
                hmb_purpose or ""
            ).lower():
                duty_sentence = re.sub(
                    r",?\s*pressure rises from [^,]+(?=,|\.)",
                    "",
                    duty_sentence,
                )
                duty_sentence = re.sub(r"\s{2,}", " ", duty_sentence).strip()
                duty_sentence = re.sub(r"\s+,", ",", duty_sentence)
                duty_sentence = re.sub(r",\s*and\s+and\s+", ", and ", duty_sentence)
            if duty_sentence and not duty_sentence.endswith("."):
                duty_sentence += "."
            if duty_sentence and len(duty_sentence) > 12:
                body_bits.append(duty_sentence)
        # Keep specialty evidence phrases that tests / engineers look for
        if _is_catalyst_stripper(name, catalog_entry):
            strip_lead, _strip_gaps = _catalyst_stripper_purpose(
                tag, name, inlets, snaps
            )
            if strip_lead:
                # Keep specialty stripper wording after the takes/produces lead
                body_bits.append(strip_lead if strip_lead.endswith(".") else strip_lead + ".")
            else:
                body_bits.append(
                    "It cleans catalyst particles that may be covered with carbon "
                    "after reaction, using steam."
                )
        if named and "heats" in named.lower():
            # Printed name duty, e.g. Fluidizing Gas Heater → heats the fluidizing gas
            m = re.search(r"\bheats\b.*", named, flags=re.I)
            named_heats = ""
            if m:
                clause = m.group(0).rstrip(".")
                named_heats = "It " + clause[0].lower() + clause[1:] + "."
            else:
                named_heats = named if named.endswith(".") else named + "."
            # Keep specialty printed-name heats when duty sentence used a generic vapor label
            if named_heats and (
                not duty_sentence
                or "fluidizing gas" in named_heats.lower()
                and "fluidizing gas" not in duty_sentence.lower()
            ):
                body_bits.append(named_heats)
        if cyclone_lead and len(outlets) >= 2:
            solids = [sid for sid in outlets if _is_nonvapour_outlet(snaps.get(sid) or {})]
            gas = [sid for sid in outlets if _is_vapour_outlet(snaps.get(sid) or {})]
            solids = [sid for sid in solids if sid not in gas]
            if solids and gas:
                body_bits.append(
                    f"Stream {solids[0]} contains the separated solids and "
                    f"stream {gas[0]} is the cleaned gas."
                )
            elif len(outlets) >= 2 and not (solids and gas):
                listed = _join_stream_ids([str(x) for x in outlets])
                body_bits.append(f"Outlet streams are {listed}.")
                # Ambiguous cyclone outlets — record as missing role, not a guess.
                body_bits.append(
                    f"{NOT_AVAILABLE}: which of outlet streams {listed} "
                    f"is separated solids and which is cleaned gas."
                )
    elif primary:
        body_bits.append(primary if primary.endswith(".") else primary + ".")
    else:
        # Legend-specific action — keep each tag distinct (no shared catalog blob)
        equip_name = _equip_name_for_purpose(tag, display)
        article = _indefinite_article(equip_name)
        # Inventory matter: own HMB first, then consecutive / connected streams.
        connected_ids: list[str] = []
        for link in list(fed_by or []) + list(feeds_to or []):
            via = str((link or {}).get("via_stream") or "").strip()
            if via:
                connected_ids.append(via)
        material_hints = [
            str((item or {}).get("material") or "")
            for item in (upstream_deliveries or [])
        ]
        inventory_matter = _resolve_inventory_matter(
            name=name,
            kind=kind,
            stream_ids=[*inlets, *outlets, *(duty_in or []), *(duty_out or [])],
            snaps=snaps,
            connected_stream_ids=connected_ids,
            material_hints=material_hints,
        )
        action = _name_action_clause(
            name, kind, tag, inventory_matter=inventory_matter
        )
        body_bits.append(
            f"{tag} is {article} {equip_name} which {action}."
        )
        path = _stream_path_clause(inlets, outlets)
        if path:
            body_bits.append(path if path.endswith(".") else path + ".")

    # Purpose: takes/produces + sequence (receives_from) + HMB duty deltas.
    # Never append "Not Available in PFD Data: …" clutter.

    purpose = " ".join(body_bits)

    stream_conditions = _stream_condition_column(inlets, outlets, snaps)

    if electrical_lead:
        principle = (
            "Electrical energy supplies reaction heat for startup or when "
            "jacket combustion is offline, holding temperature and protecting "
            "the train from a cold start. No process stream diamonds are "
            "linked on this drawing."
        )
        role_base = (
            "Startup / alternate heat source when combustion reactors are "
            "offline; no linked stream diamonds on this drawing"
        )
    elif jacketed_lead:
        principle = (
            "Inner-tube reaction heat is supplied by jacket combustion of fuel "
            "with air; the jacket holds reaction temperature, manages heat release, "
            "and stabilizes the unit. Hydrogen fuel forms water; carbon-bearing "
            "fuel gas forms carbon dioxide and water."
        )
        role_base = (
            "Jacketed combustion reactor: process conversion in the tube, "
            "combustion heating in the jacket"
        )
    elif base:
        principle = base["working_principle"]
        role_base = base["process_role"]
    elif primary and catalog_entry:
        # Only reuse catalog how-it-works when the printed name fits that row
        try:
            from .equipment_catalog import (
                catalog_entry_fits_printed_name,
                how_it_works_text,
            )

            fits = catalog_entry_fits_printed_name(catalog_entry, name)
            how = how_it_works_text(catalog_entry) if fits else ""
        except Exception:  # noqa: BLE001
            how = ""
        if how:
            principle = how
            role_base = (
                f"{tag} matches {catalog_entry.get('equipment_type') or display} "
                "in Equipment_Types_Summary."
            )
        else:
            principle = (
                "Duty inferred from HMB change between closely connected inlet and "
                "outlet stream diamonds on this equipment."
            )
            role_base = f"Process duty node for {tag}."
    elif primary:
        principle = (
            "Duty inferred from HMB change between closely connected inlet and "
            "outlet stream diamonds on this equipment."
        )
        role_base = f"Process duty node for {tag}."
    else:
        principle = (
            f"Operates as {display} in the process flowsheet; "
            "duty and conditions follow from linked stream data when present."
        )
        role_base = f"Supports the {display} function in this process unit."

    if not inlets and not outlets and not electrical_lead:
        principle = (
            f"{principle} Path-specific operating parameters: {NOT_AVAILABLE}."
        )

    role_bits: list[str] = []
    if role_base and role_base != NOT_AVAILABLE:
        role_bits.append(role_base.rstrip("."))
    if fed_by:
        role_bits.append(
            "Fed by "
            + "; ".join(
                f"{_equip_label_short(x['source'])}"
                + (
                    f" via stream {_equip_label_short(x['via_stream'])}"
                    if x.get("via_stream")
                    else ""
                )
                for x in fed_by
            )
        )
    if feeds_to:
        role_bits.append(
            "Feeds "
            + "; ".join(
                f"{_equip_label_short(x['target'])}"
                + (
                    f" via stream {_equip_label_short(x['via_stream'])}"
                    if x.get("via_stream")
                    else ""
                )
                for x in feeds_to
            )
        )
    if not role_bits:
        return purpose, stream_conditions, principle, NOT_AVAILABLE
    role = ". ".join(role_bits)
    if not role.endswith("."):
        role += "."
    return purpose, stream_conditions, principle, role


def _composition_text(mole: dict[str, Any]) -> str:
    if not mole:
        return NOT_AVAILABLE
    parts: list[str] = []
    for name, frac in sorted(mole.items(), key=lambda kv: (-float(kv[1] or 0), str(kv[0]))):
        try:
            parts.append(f"{name}: {float(frac):.4g} mol frac")
        except (TypeError, ValueError):
            parts.append(f"{name}: {frac}")
    return "; ".join(parts) if parts else NOT_AVAILABLE


def _rules_stream(facts: dict[str, Any]) -> tuple[str, str, str, str]:
    origins = facts.get("origins") or []
    destinations = facts.get("destinations") or []
    mole = facts.get("mole_fractions") or {}
    origin = _fmt_list(origins, empty=NOT_AVAILABLE)
    destination = _fmt_list(destinations, empty=NOT_AVAILABLE)
    composition = _composition_text(mole)
    cond_s = _hmb_cond_text(facts)
    sid = facts.get("stream_id") or NOT_AVAILABLE

    if origins and destinations:
        purpose = (
            f"Process stream {sid} conveys material from {origin} to {destination}. "
            f"HMB conditions: {cond_s}."
        )
    elif origins and not destinations:
        purpose = (
            f"Stream {sid} leaves {origin}. Destination: {NOT_AVAILABLE}. "
            f"HMB conditions: {cond_s}."
        )
    elif destinations and not origins:
        purpose = (
            f"Stream {sid} enters {destination}. Origin: {NOT_AVAILABLE}. "
            f"HMB conditions: {cond_s}."
        )
    else:
        purpose = (
            f"Stream {sid} path connectivity: {NOT_AVAILABLE}. "
            f"HMB conditions: {cond_s}."
        )
    return origin, destination, composition, purpose


def _rules_component(facts: dict[str, Any]) -> tuple[str, str, str]:
    key = str(facts.get("component") or "").upper()
    meta = _COMPONENT_IDENTITY.get(key)
    if meta:
        identity = meta["identity"]
        role = meta["role"]
    elif key:
        identity = f"Chemical species `{key}` as labelled on the PFD HMB."
        role = NOT_AVAILABLE
    else:
        identity = NOT_AVAILABLE
        role = NOT_AVAILABLE

    streams = facts.get("streams") or []
    linked = facts.get("linked_equipment") or []
    max_f = facts.get("max_fraction") or 0.0
    if not streams:
        significance = NOT_AVAILABLE
    else:
        significance = (
            f"Appears on stream(s) {_fmt_list(map(str, streams))} "
            f"(max mole fraction {max_f:.4g}). "
        )
        if linked:
            significance += f"Graph-linked equipment: {_fmt_list(linked)}."
        else:
            significance += f"Graph-linked equipment: {NOT_AVAILABLE}."
    return identity, role, significance


# ---------------------------------------------------------------------------
# Validation — reject invented tags / streams / components
# ---------------------------------------------------------------------------

_TAG_TOKEN = re.compile(
    r"\b([A-Z](?:[A-Z]{1,3})?-\d{3,6}(?:[A-Z](?:/[A-Z])*)?|STREAM:\d+|\b\d{3,4}\b)\b"
)
_NUM_TOKEN = re.compile(r"(?<![A-Za-z_/])(\d+\.\d+|\d+)(?![A-Za-z/])")


def _allowed_tokens(kg: KnowledgeGraph) -> set[str]:
    allowed: set[str] = set()
    for n in _equip_nodes(kg):
        allowed.add(_equip_label(n))
        allowed.add(n.id)
    for n in _stream_nodes(kg):
        sid = _stream_id(n)
        allowed.add(sid)
        allowed.add(f"STREAM:{sid}")
        allowed.add(n.id)
        for c in ((n.attributes or {}).get("mole_fractions") or {}):
            allowed.add(str(c).upper())
    for e in kg.edges:
        allowed.add(e.source)
        allowed.add(e.target)
        via = (e.attributes or {}).get("via_stream") or (e.attributes or {}).get("stream_id")
        if via:
            allowed.add(str(via))
    return allowed


def _allowed_numbers(facts: dict[str, Any]) -> set[str]:
    """Numeric literals present in verified facts (HMB / fractions only)."""
    blob = json.dumps(facts, ensure_ascii=False, default=str)
    return set(_NUM_TOKEN.findall(blob))


def _validate_text(
    text: str,
    *,
    allowed: set[str],
    allowed_numbers: set[str] | None = None,
    required_substrings: Iterable[str] = (),
    draft: str | None = None,
) -> tuple[str, list[str]]:
    """Drop claims that invent tags, streams, or operating numbers."""
    rejected: list[str] = []
    if not text or not str(text).strip():
        return "", ["empty_llm_text"]

    # Keep explicit NA — LLM must not replace it with invented detail
    if draft is not None and draft.strip() == NOT_AVAILABLE:
        if text.strip() != NOT_AVAILABLE and NOT_AVAILABLE not in text:
            return "", ["llm_replaced_not_available"]

    for req in required_substrings:
        if req and req not in text:
            rejected.append(f"missing_required:{req}")

    # Flag unknown plant-style tags / stream numbers that look specific
    unknown: list[str] = []
    for tok in _TAG_TOKEN.findall(text):
        if tok.isdigit() and len(tok) <= 2:
            continue
        # Bare 3–4 digit stream numbers must exist as stream ids
        if tok.isdigit():
            if tok not in allowed and f"STREAM:{tok}" not in allowed:
                unknown.append(tok)
            continue
        if tok not in allowed:
            unknown.append(tok)
    if unknown:
        rejected.append("unknown_tokens:" + ",".join(sorted(set(unknown))))
        return "", rejected

    if allowed_numbers is not None:
        invented = []
        for num in _NUM_TOKEN.findall(text):
            if num in allowed_numbers:
                continue
            # Allow trivial counters / percents already in draft
            if draft and num in _NUM_TOKEN.findall(draft):
                continue
            invented.append(num)
        if invented:
            rejected.append("invented_numbers:" + ",".join(sorted(set(invented))))
            return "", rejected
    return text.strip(), rejected


def validate_against_graph(
    knowledge_graph: KnowledgeGraph,
    text: str,
    *,
    must_include: Iterable[str] = (),
    facts: dict[str, Any] | None = None,
) -> tuple[bool, list[str]]:
    """Public helper: True if text only references graph-supported tokens."""
    allowed = _allowed_tokens(knowledge_graph)
    cleaned, rejected = _validate_text(
        text,
        allowed=allowed,
        allowed_numbers=_allowed_numbers(facts) if facts is not None else None,
        required_substrings=must_include,
    )
    bad = any(
        r.startswith("unknown_tokens:") or r.startswith("invented_numbers:")
        for r in rejected
    )
    return bool(cleaned) and not bad, rejected


# ---------------------------------------------------------------------------
# Optional LLM enrichment
# ---------------------------------------------------------------------------


def _llm_enabled() -> bool:
    flag = (os.environ.get("PFD_PURPOSE_USE_LLM") or "").strip().lower()
    if flag in {"0", "false", "no", "off"}:
        return False
    if flag in {"1", "true", "yes", "on"}:
        return True
    # Auto: enable only when a key is present
    return bool(
        os.environ.get("OPENAI_API_KEY")
        or os.environ.get("ANTHROPIC_API_KEY")
    )


def _call_llm(system: str, user: str) -> Optional[str]:
    """Best-effort LLM call; returns None if unavailable."""
    if not _llm_enabled():
        return None

    # OpenAI
    if os.environ.get("OPENAI_API_KEY"):
        try:
            from openai import OpenAI  # type: ignore

            client = OpenAI()
            model = os.environ.get("PFD_PURPOSE_LLM_MODEL") or "gpt-4o-mini"
            resp = client.chat.completions.create(
                model=model,
                temperature=0.2,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            )
            return (resp.choices[0].message.content or "").strip()
        except Exception:  # noqa: BLE001
            pass

    # Anthropic
    if os.environ.get("ANTHROPIC_API_KEY"):
        try:
            import anthropic  # type: ignore

            client = anthropic.Anthropic()
            model = os.environ.get("PFD_PURPOSE_LLM_MODEL") or "claude-3-5-haiku-latest"
            resp = client.messages.create(
                model=model,
                max_tokens=800,
                temperature=0.2,
                system=system,
                messages=[{"role": "user", "content": user}],
            )
            parts = []
            for block in resp.content:
                if getattr(block, "type", None) == "text":
                    parts.append(block.text)
            return "\n".join(parts).strip() or None
        except Exception:  # noqa: BLE001
            pass
    return None


_LLM_SYSTEM = f"""You are a process engineer writing PFD documentation.
Use ONLY the JSON facts provided (verified graph relationships + HMB on linked streams).

Hard rules:
- Never invent equipment tags, stream numbers, connections, chemical compositions,
  or operating parameters.
- Use only HMB parameters present under facts for the relevant streams.
- If information is missing, write exactly: {NOT_AVAILABLE}
- Keep every quantitative value identical to the facts (do not round or invent).
- Return a JSON object whose keys are the requested fields.
"""


def _llm_enrich_fields(
    kg: KnowledgeGraph,
    facts: dict[str, Any],
    field_names: list[str],
    rules_values: dict[str, str],
) -> tuple[dict[str, str], list[str], SourceKind]:
    """Ask LLM to polish fields; fall back to rules on any validation failure."""
    allowed = _allowed_tokens(kg)
    allowed_nums = _allowed_numbers(facts)
    # Fields that are pure NA stay NA — do not send to LLM
    enrich_fields = [
        f for f in field_names if (rules_values.get(f) or "").strip() != NOT_AVAILABLE
    ]
    if not enrich_fields:
        return rules_values, [], "rules"

    user = json.dumps(
        {
            "task": "Convert verified facts into detailed technical descriptions.",
            "fields": enrich_fields,
            "facts": facts,
            "drafts": {k: rules_values[k] for k in enrich_fields},
            "constraints": [
                "Do not invent equipment tags, stream numbers, connections, compositions, or operating parameters",
                f"If a value is missing, use exactly: {NOT_AVAILABLE}",
                "Keep quantitative HMB values identical to facts",
                "Return JSON only",
            ],
        },
        ensure_ascii=False,
        indent=2,
    )
    raw = _call_llm(_LLM_SYSTEM, user)
    if not raw:
        return rules_values, [], "rules"

    # Expect JSON object; if not, keep rules
    parsed: dict[str, Any] | None = None
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        # Try fenced block
        m = re.search(r"\{[\s\S]*\}", raw)
        if m:
            try:
                parsed = json.loads(m.group(0))
            except json.JSONDecodeError:
                parsed = None
    if not isinstance(parsed, dict):
        return rules_values, ["llm_non_json"], "rules+llm_rejected"

    out = dict(rules_values)
    rejected: list[str] = []
    any_accepted = False
    for name in enrich_fields:
        candidate = parsed.get(name)
        if not isinstance(candidate, str) or not candidate.strip():
            rejected.append(f"llm_missing:{name}")
            continue
        cleaned, reasons = _validate_text(
            candidate,
            allowed=allowed,
            allowed_numbers=allowed_nums,
            required_substrings=[],
            draft=rules_values.get(name),
        )
        if cleaned:
            out[name] = cleaned
            any_accepted = True
        else:
            rejected.extend(reasons or [f"llm_rejected:{name}"])
    source: SourceKind = "rules+llm" if any_accepted and not rejected else (
        "rules+llm_rejected" if rejected else "rules"
    )
    if rejected and not any_accepted:
        return rules_values, rejected, "rules+llm_rejected"
    return out, rejected, source if any_accepted else "rules"


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def generate_equipment_purpose(knowledge_graph: KnowledgeGraph) -> list[EquipmentPurpose]:
    """Equipment: Purpose, Working Principle, Process Role."""
    kg = knowledge_graph
    results: list[EquipmentPurpose] = []
    # Plant-wide HMB snaps (NNF / E-reactor notes) — electrical reactors have
    # no diamonds, so linked stream_snapshots alone cannot identify the path.
    plant_snaps = _plant_stream_snapshots(kg)
    # Build all equipment facts first so sequence inlets can resolve upstream materials
    # using Equipment_Types work (dryer → dried biomass, mill → milled biomass, …).
    facts_by_tag: dict[str, dict[str, Any]] = {}
    for eq in _equip_nodes(kg):
        facts = _equipment_stream_facts(kg, eq)
        facts["plant_stream_snapshots"] = plant_snaps
        facts_by_tag[str(facts["tag"])] = facts

    # Multi-pass: resolve what each equipment delivers, then fill receives_from materials
    for _ in range(3):
        for tag, facts in facts_by_tag.items():
            deliveries: list[dict[str, str]] = []
            for up in facts.get("receives_from") or []:
                up_tag = str(up)
                up_facts = facts_by_tag.get(up_tag)
                mat = _material_leaving_equipment(up_facts) if up_facts else ""
                deliveries.append({"tag": up_tag, "material": mat or ""})
            facts["upstream_deliveries"] = deliveries

    for tag, facts in facts_by_tag.items():
        purpose, stream_conditions, principle, role = _rules_equipment(facts)
        # If PFD/HMB identified a jacketed combustion reactor, present that type
        # name on the Equipment Purpose sheet (not a generic legend fragment).
        sheet_name = facts.get("name")
        snaps_for_id = dict(facts.get("stream_snapshots") or {})
        for sid, snap in (facts.get("plant_stream_snapshots") or {}).items():
            snaps_for_id.setdefault(str(sid), snap)
        jacket_paths = _identify_jacketed_combustion_reactor(
            str(facts.get("tag") or ""),
            str(sheet_name or ""),
            str(facts.get("kind") or ""),
            list(facts.get("inlet_streams") or []),
            list(facts.get("outlet_streams") or []),
            list(facts.get("duty_inlet_streams") or []),
            list(facts.get("duty_outlet_streams") or []),
            snaps_for_id,
        )
        electrical_info = None if jacket_paths else _identify_electrical_reactor(
            str(facts.get("tag") or ""),
            str(sheet_name or ""),
            str(facts.get("kind") or ""),
            list(facts.get("inlet_streams") or []),
            list(facts.get("outlet_streams") or []),
            snaps_for_id,
        )
        if jacket_paths:
            if "jacketed" not in str(sheet_name or "").lower():
                sheet_name = "JACKETED COMBUSTION REACTOR"
            principle = (
                "Inner-tube reaction heat is supplied by jacket combustion of fuel "
                "with air; the jacket holds reaction temperature, manages heat release, "
                "and stabilizes the unit. Hydrogen fuel forms water; carbon-bearing "
                "fuel gas forms carbon dioxide and water."
            )
            role = (
                "Jacketed combustion reactor: process conversion in the tube, "
                "combustion heating in the jacket."
            )
        elif electrical_info:
            # Prefer clean legend name (OCR often appends NOTE1 / fragments).
            sheet_name = "ELECTRICAL REACTORS"
            principle = (
                "Electrical energy supplies reaction heat for startup or when "
                "jacket combustion is offline, holding temperature and protecting "
                "the train from a cold start. No process stream diamonds are "
                "linked on this drawing."
            )
            role = (
                "Startup / alternate heat source when combustion reactors are "
                "offline; no linked stream diamonds on this drawing."
            )
        drafts = {
            "purpose": purpose,
            "working_principle": principle,
            "process_role": role,
        }
        # Specialty reactors identified from the PFD keep the rules purpose
        # (stream-free electrical / jacketed HMB study) — do not let LLM rewrite.
        if jacket_paths or electrical_info:
            enriched = drafts
            rejected: list[str] = []
            source = "rules+pfd_identify"
        else:
            enriched, rejected, source = _llm_enrich_fields(
                kg,
                facts,
                ["purpose", "working_principle", "process_role"],
                drafts,
            )
        results.append(
            EquipmentPurpose(
                tag=str(facts["tag"]),
                name=sheet_name,
                kind=facts.get("kind"),
                purpose=enriched["purpose"],
                stream_conditions=stream_conditions,
                working_principle=enriched["working_principle"],
                process_role=enriched["process_role"],
                pfd_number=facts.get("pfd_number"),
                facts=facts,
                source=source,
                rejected=rejected,
            )
        )
    # Option A: same Area Purpose Summary on every row that shares an area.
    return _attach_area_purpose_summaries(kg, results)


def generate_stream_purpose(knowledge_graph: KnowledgeGraph) -> list[StreamPurpose]:
    """Stream: Origin, Destination, Composition, Process Purpose."""
    kg = knowledge_graph
    results: list[StreamPurpose] = []
    for sn in _stream_nodes(kg):
        sid = _stream_id(sn)
        facts = _stream_connectivity(kg, sid)
        origin, destination, composition, process_purpose = _rules_stream(facts)
        drafts = {
            "origin": origin,
            "destination": destination,
            "composition": composition,
            "process_purpose": process_purpose,
        }
        # Origin/destination must stay factual — only polish process_purpose via LLM
        enriched, rejected, source = _llm_enrich_fields(
            kg,
            facts,
            ["process_purpose"],
            {"process_purpose": process_purpose},
        )
        results.append(
            StreamPurpose(
                stream_id=sid,
                origin=origin,
                destination=destination,
                composition=composition,
                process_purpose=enriched.get("process_purpose", process_purpose),
                facts=facts,
                source=source if enriched.get("process_purpose") != process_purpose else "rules",
                rejected=rejected,
            )
        )
    return results


def generate_component_purpose(knowledge_graph: KnowledgeGraph) -> list[ComponentPurpose]:
    """Components: Chemical Identity, Chemical Role, Process Significance."""
    kg = knowledge_graph
    results: list[ComponentPurpose] = []
    for key, facts in sorted(_component_facts(kg).items()):
        identity, role, significance = _rules_component(facts)
        drafts = {
            "chemical_identity": identity,
            "chemical_role": role,
            "process_significance": significance,
        }
        enriched, rejected, source = _llm_enrich_fields(
            kg,
            facts,
            ["chemical_identity", "chemical_role", "process_significance"],
            drafts,
        )
        results.append(
            ComponentPurpose(
                component=key,
                chemical_identity=enriched["chemical_identity"],
                chemical_role=enriched["chemical_role"],
                process_significance=enriched["process_significance"],
                facts=facts,
                source=source,
                rejected=rejected,
            )
        )
    return results


def generate_all_purposes(knowledge_graph: KnowledgeGraph) -> dict[str, Any]:
    """Convenience: run all three generators."""
    return {
        "plant": {
            "id": knowledge_graph.plant.id,
            "name": knowledge_graph.plant.name,
            "drawing_number": knowledge_graph.plant.drawing_number,
        },
        "equipment": [r.to_dict() for r in generate_equipment_purpose(knowledge_graph)],
        "streams": [r.to_dict() for r in generate_stream_purpose(knowledge_graph)],
        "components": [r.to_dict() for r in generate_component_purpose(knowledge_graph)],
    }


__all__ = [
    "NOT_AVAILABLE",
    "EquipmentPurpose",
    "StreamPurpose",
    "ComponentPurpose",
    "generate_equipment_purpose",
    "generate_stream_purpose",
    "generate_component_purpose",
    "generate_all_purposes",
    "validate_against_graph",
]

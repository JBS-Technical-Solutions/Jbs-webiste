"""Build equipment-list rows FROM the PFD knowledge graph (like pid-to-kg → inventory).

Reads Equipment + Stream nodes / HAS_INLET|HAS_OUTLET edges, rebuilds the
HMB lookup from Stream attributes, then applies the same filling rules.
"""

from __future__ import annotations

from typing import Any

from .kg_models import KnowledgeGraph
from .models import EquipmentItem, EquipmentListRow, HmbTable, PfdExtraction, StreamData
from .rules import build_rows, fill_row


def hmb_from_kg(kg: KnowledgeGraph) -> HmbTable:
    streams: dict[str, StreamData] = {}
    for n in kg.nodes_of("Stream"):
        sid = n.tag or n.label
        attrs: dict[str, Any] = dict(n.attributes or {})
        known = {f for f in StreamData.model_fields if f != "stream_id"}
        body = {k: v for k, v in attrs.items() if k in known}
        extras = {k: v for k, v in attrs.items() if k not in known}
        if extras:
            body["extras"] = extras
        streams[sid] = StreamData(stream_id=sid, **body)
    return HmbTable(streams=streams, notes=["Rebuilt from knowledge graph Stream nodes"])


def equipment_from_kg(kg: KnowledgeGraph) -> list[EquipmentItem]:
    items: list[EquipmentItem] = []
    for n in kg.nodes_of("Equipment"):
        attrs = n.attributes or {}
        items.append(
            EquipmentItem(
                tag=n.tag or n.id,
                name=n.name,
                kind=n.kind,
                parent_package=attrs.get("parent_package"),
                redundancy=attrs.get("redundancy"),
                inlet_streams=list(attrs.get("inlet_streams") or []),
                outlet_streams=list(attrs.get("outlet_streams") or []),
                duty_inlet_streams=list(attrs.get("duty_inlet_streams") or []),
                duty_outlet_streams=list(attrs.get("duty_outlet_streams") or []),
                notes=attrs.get("notes"),
                confidence=n.confidence,
            )
        )
    return items


def pfd_from_kg(kg: KnowledgeGraph) -> PfdExtraction:
    sheet = next(iter(kg.nodes_of("Sheet")), None)
    sheet_attrs = (sheet.attributes or {}) if sheet else {}
    stream_ids = [n.tag or n.label for n in kg.nodes_of("Stream")]
    return PfdExtraction(
        drawing_number=kg.plant.drawing_number
        or sheet_attrs.get("drawing_number"),
        title=kg.plant.title or kg.plant.name,
        revision=sheet_attrs.get("revision"),
        module_or_area=sheet_attrs.get("module_or_area"),
        page=sheet_attrs.get("page"),
        equipment=equipment_from_kg(kg),
        stream_ids=stream_ids,
        notes=["Materialized from knowledge graph"],
    )


def build_rows_from_kg(kg: KnowledgeGraph) -> list[EquipmentListRow]:
    """Equipment list is produced from the graph, not raw extract JSON."""
    return build_rows(pfd_from_kg(kg), hmb_from_kg(kg))


def fill_equipment_from_kg(kg: KnowledgeGraph, tag: str) -> EquipmentListRow | None:
    hmb = hmb_from_kg(kg)
    pfd = pfd_from_kg(kg)
    for eq in equipment_from_kg(kg):
        if eq.tag == tag:
            return fill_row(eq, hmb, module_or_area=pfd.module_or_area)
    return None

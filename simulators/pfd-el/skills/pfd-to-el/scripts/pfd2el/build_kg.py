"""Build a PFD knowledge graph from equipment extract + HMB streams.

Same idea as pid-to-kg ``build.py``, but PFD-scoped:
- Equipment nodes from tags on the drawing
- Stream nodes from HMB columns (process data as attributes)
- HAS_INLET / HAS_OUTLET from stream diamonds on the PFD
- FEEDS derived when one equipment's outlet stream is another's inlet
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from typing import Optional

from .kg_models import Edge, KnowledgeGraph, Node, PlantInfo
from .models import HmbTable, PfdExtraction, StreamData


def _stream_attrs(s: StreamData) -> dict:
    data = s.model_dump(exclude_none=True)
    data.pop("stream_id", None)
    extras = data.pop("extras", None) or {}
    data.update({k: v for k, v in extras.items() if v is not None})
    return data


def _eq_id(tag: str) -> str:
    return tag.strip()


def _st_id(stream_id: str) -> str:
    return f"STREAM:{stream_id.strip()}"


def build_pfd_kg(
    pfd: PfdExtraction,
    hmb: HmbTable,
    *,
    plant_id: str = "plant",
    plant_name: Optional[str] = None,
    source_file: Optional[str] = None,
    page: Optional[int] = None,
    scope_ids: bool = False,
    include_plant_node: bool = True,
    edge_id_start: int = 1,
) -> KnowledgeGraph:
    """Build a PFD knowledge graph from one sheet extract + its HMB.

    When ``scope_ids`` is True (multi-page combined plant), stream and equipment
    node ids are namespaced as ``P{page}:…`` so identical printed stream numbers
    on different sheets do not collide. Per-page graphs keep unscoped ids.
    """
    page_no = page if page is not None else pfd.page
    drawing = pfd.drawing_number or (f"PFD-p{page_no}" if page_no else "PFD")
    title = pfd.title or plant_name or drawing
    plant_name = plant_name or title

    def sid_key(sid: str) -> str:
        raw = str(sid).strip()
        if scope_ids and page_no is not None:
            return f"P{int(page_no)}:{raw}"
        return raw

    def eq_key(tag: str) -> str:
        raw = tag.strip()
        if scope_ids and page_no is not None:
            return f"P{int(page_no)}:{raw}"
        return raw

    nodes: list[Node] = []
    edges: list[Edge] = []
    issues: list[dict] = []
    edge_i = edge_id_start - 1

    def add_edge(
        source: str,
        target: str,
        etype: str,
        *,
        derived: bool = False,
        attrs: Optional[dict] = None,
        conf: float = 1.0,
    ) -> None:
        nonlocal edge_i
        edge_i += 1
        edges.append(
            Edge(
                id=f"E{edge_i:04d}",
                source=source,
                target=target,
                type=etype,
                derived=derived,
                confidence=conf,
                attributes=attrs or {},
            )
        )

    plant_nid = f"PLANT:{plant_id}"
    sheet_label = drawing if page_no is None else f"{drawing} (page {page_no})"
    sheet_nid = f"SHEET:{drawing}" if page_no is None else f"SHEET:P{page_no}:{drawing}"

    if include_plant_node:
        nodes.append(
            Node(
                id=plant_nid,
                type="Plant",
                label=plant_name,
                name=plant_name,
                attributes={"source_file": source_file} if source_file else {},
            )
        )
    nodes.append(
        Node(
            id=sheet_nid,
            type="Sheet",
            label=sheet_label,
            name=title,
            attributes={
                "drawing_number": drawing,
                "title": title,
                "revision": pfd.revision,
                "drawing_type": "pfd",
                "page": page_no,
                # Rule 3: title-block Area/Module → Equip List Module column
                "module_or_area": pfd.module_or_area,
            },
        )
    )
    add_edge(sheet_nid, plant_nid, "PART_OF")

    # Stream nodes — every HMB column + any stream id mentioned on equipment
    stream_ids: set[str] = set(hmb.streams.keys())
    stream_ids.update(pfd.stream_ids or [])
    for eq in pfd.equipment:
        stream_ids.update(eq.inlet_streams)
        stream_ids.update(eq.outlet_streams)

    for sid in sorted(stream_ids, key=lambda x: (len(x), x)):
        s = hmb.streams.get(sid)
        attrs = _stream_attrs(s) if s else {}
        if page_no is not None:
            attrs = {**attrs, "page": page_no, "printed_stream_id": sid}
        sk = sid_key(sid)
        nodes.append(
            Node(
                id=_st_id(sk),
                type="Stream",
                label=sk if scope_ids else sid,
                tag=sid,
                kind="process_stream",
                name=f"Stream {sid}" + (f" (page {page_no})" if page_no else ""),
                confidence=1.0 if s else 0.5,
                attributes=attrs,
            )
        )
        if s is None:
            issues.append(
                {
                    "level": "warning",
                    "code": "stream_missing_hmb",
                    "message": f"Stream {sid} linked on PFD but not in HMB"
                    + (f" (page {page_no})" if page_no else ""),
                }
            )

    # Equipment nodes + inlet/outlet edges
    producers: dict[str, list[str]] = defaultdict(list)  # stream key → equipment that outlets it
    consumers: dict[str, list[str]] = defaultdict(list)

    for eq in pfd.equipment:
        eid = eq_key(eq.tag)
        nodes.append(
            Node(
                id=eid,
                type="Equipment",
                label=eq.tag,
                tag=eq.tag,
                kind=eq.kind or "other",
                name=eq.name,
                confidence=eq.confidence,
                attributes={
                    "parent_package": eq.parent_package,
                    "redundancy": eq.redundancy,
                    "inlet_streams": list(eq.inlet_streams),
                    "outlet_streams": list(eq.outlet_streams),
                    "duty_inlet_streams": list(eq.duty_inlet_streams or []),
                    "duty_outlet_streams": list(eq.duty_outlet_streams or []),
                    "receives_from": list(getattr(eq, "receives_from", None) or []),
                    "notes": eq.notes,
                    "page": page_no,
                },
            )
        )
        add_edge(eid, sheet_nid, "PART_OF")

        if not eq.inlet_streams and not eq.outlet_streams:
            issues.append(
                {
                    "level": "info",
                    "code": "no_streams",
                    "message": f"{eq.tag}: no stream numbers — process params will stay blank"
                    + (f" (page {page_no})" if page_no else ""),
                }
            )

        for sid in eq.inlet_streams:
            sk = sid_key(sid)
            add_edge(eid, _st_id(sk), "HAS_INLET", attrs={"stream_id": sid, "page": page_no})
            consumers[sk].append(eid)
        for sid in eq.outlet_streams:
            sk = sid_key(sid)
            add_edge(eid, _st_id(sk), "HAS_OUTLET", attrs={"stream_id": sid, "page": page_no})
            producers[sk].append(eid)

    # Derived FEEDS: producer of stream → consumer of same stream (same page only)
    for sk, outs in producers.items():
        ins = consumers.get(sk) or []
        for src in outs:
            for tgt in ins:
                if src == tgt:
                    continue
                add_edge(
                    src,
                    tgt,
                    "FEEDS",
                    derived=True,
                    attrs={"via_stream": sk, "page": page_no},
                    conf=0.95,
                )

    by_type: dict[str, int] = defaultdict(int)
    for n in nodes:
        by_type[n.type] += 1
    by_etype: dict[str, int] = defaultdict(int)
    for e in edges:
        by_etype[e.type] += 1

    return KnowledgeGraph(
        generated_at=datetime.now(timezone.utc).isoformat(),
        plant=PlantInfo(
            id=plant_id,
            name=plant_name,
            source_file=source_file,
            drawing_number=drawing,
            title=title,
        ),
        nodes=nodes,
        edges=edges,
        stats={
            "node_count": len(nodes),
            "edge_count": len(edges),
            "nodes_by_type": dict(by_type),
            "edges_by_type": dict(by_etype),
            "page": page_no,
        },
        issues=issues,
    )


def merge_page_knowledge_graphs(
    page_graphs: list[KnowledgeGraph],
    *,
    plant_id: str = "plant",
    plant_name: Optional[str] = None,
    source_file: Optional[str] = None,
) -> KnowledgeGraph:
    """Combine per-page graphs into one plant graph (Plant node once)."""
    if not page_graphs:
        raise ValueError("merge_page_knowledge_graphs requires at least one page graph")
    if len(page_graphs) == 1:
        return page_graphs[0]

    plant_nid = f"PLANT:{plant_id}"
    name = plant_name or page_graphs[0].plant.name or plant_id
    nodes: list[Node] = [
        Node(
            id=plant_nid,
            type="Plant",
            label=name,
            name=name,
            attributes={"source_file": source_file, "page_count": len(page_graphs)}
            if source_file
            else {"page_count": len(page_graphs)},
        )
    ]
    edges: list[Edge] = []
    issues: list[dict] = []
    edge_i = 0
    drawings: list[str] = []

    for kg in page_graphs:
        issues.extend(kg.issues or [])
        if kg.plant.drawing_number:
            drawings.append(str(kg.plant.drawing_number))
        for n in kg.nodes:
            if n.type == "Plant":
                continue
            nodes.append(n)
        for e in kg.edges:
            # Retarget sheet→plant edges to the shared plant id
            src, tgt = e.source, e.target
            if tgt.startswith("PLANT:"):
                tgt = plant_nid
            if src.startswith("PLANT:"):
                src = plant_nid
            edge_i += 1
            edges.append(
                Edge(
                    id=f"E{edge_i:04d}",
                    source=src,
                    target=tgt,
                    type=e.type,
                    derived=e.derived,
                    confidence=e.confidence,
                    attributes=e.attributes or {},
                )
            )

    by_type: dict[str, int] = defaultdict(int)
    for n in nodes:
        by_type[n.type] += 1
    by_etype: dict[str, int] = defaultdict(int)
    for e in edges:
        by_etype[e.type] += 1

    return KnowledgeGraph(
        generated_at=datetime.now(timezone.utc).isoformat(),
        plant=PlantInfo(
            id=plant_id,
            name=name,
            source_file=source_file,
            drawing_number="+".join(dict.fromkeys(drawings)) if drawings else None,
            title=name,
        ),
        nodes=nodes,
        edges=edges,
        stats={
            "node_count": len(nodes),
            "edge_count": len(edges),
            "nodes_by_type": dict(by_type),
            "edges_by_type": dict(by_etype),
            "page_count": len(page_graphs),
        },
        issues=issues,
    )


def kg_summary_markdown(kg: KnowledgeGraph) -> str:
    lines = [
        f"# PFD knowledge graph — {kg.plant.name}",
        "",
        f"- Drawing: `{kg.plant.drawing_number or '-'}`",
        f"- Nodes: **{kg.stats.get('node_count', len(kg.nodes))}** "
        f"({kg.stats.get('nodes_by_type', {})})",
        f"- Edges: **{kg.stats.get('edge_count', len(kg.edges))}** "
        f"({kg.stats.get('edges_by_type', {})})",
        "",
        "## Equipment",
        "",
        "| Tag | Kind | Name | Inlets | Outlets |",
        "|---|---|---|---|---|",
    ]
    for n in sorted(kg.nodes_of("Equipment"), key=lambda x: x.id):
        attrs = n.attributes or {}
        ins = ",".join(attrs.get("inlet_streams") or []) or "-"
        outs = ",".join(attrs.get("outlet_streams") or []) or "-"
        lines.append(
            f"| {n.tag or n.id} | {n.kind or '-'} | {n.name or '-'} | {ins} | {outs} |"
        )

    feeds = kg.edges_of("FEEDS")
    if feeds:
        lines += ["", "## FEEDS (equipment → equipment via stream)", ""]
        for e in feeds:
            via = (e.attributes or {}).get("via_stream", "?")
            lines.append(f"- `{e.source}` → `{e.target}` via stream **{via}**")

    if kg.issues:
        lines += ["", "## Issues", ""]
        for iss in kg.issues:
            lines.append(f"- [{iss.get('level')}] {iss.get('message')}")

    lines.append("")
    return "\n".join(lines)

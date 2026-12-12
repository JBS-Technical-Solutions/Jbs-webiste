#!/usr/bin/env python3
"""Build Equipment List Excel from the PFD knowledge graph (fallback: extract JSON).

Main workflow (see ``pfd2el.workflow``)::

    knowledge_graph = create_knowledge_graph(pfd, hmb)   # or load kg/graph.json
    equipment_list = generate_equipment_list(knowledge_graph, ...)
    equipment_purpose = generate_equipment_purpose(knowledge_graph)
    stream_purpose = generate_stream_purpose(knowledge_graph)
    component_purpose = generate_component_purpose(knowledge_graph)
    add_purpose_sheets(output_file, equipment_purpose, stream_purpose, component_purpose)

Preferred path:
  work/kg/graph.json  →  Equip List + KG sheets + purpose sheets

Fallback when graph is missing and ``--from-extract``:
  extract JSON → Equip List only (no purpose sheets without a graph)
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))

from pfd2el.excel_generator import add_purpose_sheets  # noqa: E402
from pfd2el.excel_out import (  # noqa: E402
    rows_to_preview_dicts,
    write_equipment_list,
    write_multipage_equipment_lists,
)
from pfd2el.kg_models import KnowledgeGraph  # noqa: E402
from pfd2el.kg_to_el import build_rows_from_kg  # noqa: E402
from pfd2el.models import HmbTable, PfdExtraction, StreamData  # noqa: E402
from pfd2el.multipage import load_pages_index  # noqa: E402
from pfd2el.pfd_purpose_generator import (  # noqa: E402
    generate_component_purpose,
    generate_equipment_purpose,
    generate_stream_purpose,
)
from pfd2el.rules import build_rows  # noqa: E402
from pfd2el.workflow import (  # noqa: E402
    _append_system_purpose_sheet_safe,
    load_knowledge_graph,
    run_workbook_workflow,
    workflow_stats,
)


def load_hmb(path: Path) -> HmbTable:
    raw = json.loads(path.read_text(encoding="utf-8"))
    streams = {}
    for sid, data in (raw.get("streams") or {}).items():
        if isinstance(data, dict) and "stream_id" not in data:
            data = {**data, "stream_id": str(sid)}
        streams[str(sid)] = StreamData.model_validate(data)
    return HmbTable(
        schema_version=raw.get("schema_version", "1.0"),
        unit_system=raw.get("unit_system", "US customary as printed on PFD"),
        streams=streams,
        notes=raw.get("notes") or [],
    )


def default_out(work: Path) -> Path:
    # Prefer sibling project outputs/ when work is under "PFD to Knowledge Graph/work/..."
    candidates = [
        work.parent.parent / "outputs",
        work.parent / "outputs",
        SKILL / "outputs",
        work,
    ]
    for c in candidates:
        if c.name == "outputs" or (c / "outputs").exists():
            out_dir = c if c.name == "outputs" else (c / "outputs")
            out_dir.mkdir(parents=True, exist_ok=True)
            return out_dir / f"{work.name}_Equipment_List.xlsx"
    return work / f"{work.name}_Equipment_List.xlsx"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("work", type=Path, help="work directory with extract/")
    ap.add_argument(
        "--template",
        type=Path,
        default=SKILL / "templates" / "Equipment list template.xlsx",
    )
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--pfd-json", type=Path, default=None)
    ap.add_argument("--hmb-json", type=Path, default=None)
    ap.add_argument(
        "--from-extract",
        action="store_true",
        help="Skip knowledge graph; fill directly from extract JSON",
    )
    ap.add_argument(
        "--no-kg-sheets",
        action="store_true",
        help="Skip KG Nodes/Relationships sheets (purpose sheets still added when KG exists)",
    )
    ap.add_argument(
        "--system-purpose",
        action="store_true",
        help="Force-enable System Purpose sheet (default on via PFD2EL_SYSTEM_PURPOSE_SHEET=1)",
    )
    ap.add_argument(
        "--no-system-purpose",
        action="store_true",
        help="Disable System Purpose sheet step",
    )
    args = ap.parse_args()

    # System Purpose sheet on/off (env read by workflow / pipeline hook)
    if args.no_system_purpose:
        os.environ["PFD2EL_SYSTEM_PURPOSE_SHEET"] = "0"
    elif args.system_purpose:
        os.environ["PFD2EL_SYSTEM_PURPOSE_SHEET"] = "1"

    if not args.template.exists():
        print(f"error: missing template {args.template}", file=sys.stderr)
        return 2

    out = args.out or default_out(args.work)
    graph_path = args.work / "kg" / "graph.json"
    pages_index = load_pages_index(args.work)

    # --- Multi-page: one Equip List sheet per PFD page (from that page's KG + HMB) ---
    if (
        pages_index
        and int(pages_index.get("page_count") or 0) >= 1
        and not args.from_extract
    ):
        page_rows = []
        all_preview = []
        for row in pages_index.get("pages") or []:
            page_graph = args.work / Path(row.get("graph_json") or "")
            if not page_graph.exists():
                # fallback path
                page_graph = (
                    args.work / "kg" / "pages" / (row.get("page_key") or f"page_{int(row['page']):02d}") / "graph.json"
                )
            if not page_graph.exists():
                print(f"warning: missing page graph {page_graph}", file=sys.stderr)
                continue
            pkg = load_knowledge_graph(page_graph)
            rows = build_rows_from_kg(pkg)
            # HMB / stream-table companion pages have no equipment — they feed
            # design data into the PFD sheet only and must not become Excel tabs.
            if not rows:
                print(
                    f"page {row.get('page')}: skip Excel sheet "
                    "(HMB/companion page — no equipment)"
                )
                continue
            sheet_name = row.get("excel_sheet_name") or f"EL - page_{int(row['page']):02d}"
            drawing = row.get("drawing_number") or pkg.plant.drawing_number or "-"
            note = (
                f"Auto-filled from PDF page {row.get('page')} PFD + its HMB "
                f"({drawing}) — engineer review required"
            )
            page_rows.append(
                {
                    "sheet_name": sheet_name,
                    "rows": rows,
                    "note": note,
                    "pfd_number": drawing if drawing and drawing != "-" else None,
                }
            )
            print(
                f"page {row.get('page')}: sheet `{sheet_name}` — {len(rows)} equipment "
                f"(drawing {drawing})"
            )
            for d in rows_to_preview_dicts(rows):
                print(
                    f"  {d['Tag']:12} {d['Type']}{d['Mod']}-{d['Sys']}{d['No']:2}  "
                    f"OpP={d['OpP_barg']} barg  OpT={d['OpT_C']} C  {d['Description']}"
                )
                all_preview.append(d)

        if not page_rows:
            print("error: pages_index present but no page graphs found", file=sys.stderr)
            return 2

        combined_kg = None
        if graph_path.exists() and not args.no_kg_sheets:
            try:
                combined_kg = load_knowledge_graph(graph_path)
            except Exception as exc:  # noqa: BLE001
                print(f"warning: could not load combined graph: {exc}")

        write_multipage_equipment_lists(
            args.template,
            page_rows,
            out,
            kg=combined_kg,
        )

        # Purpose sheets from combined plant graph when available; else first page
        purpose_kg = combined_kg
        if purpose_kg is None:
            purpose_kg = load_knowledge_graph(
                args.work / Path((pages_index["pages"][0]).get("graph_json") or "kg/graph.json")
            )
        equipment_purpose = generate_equipment_purpose(purpose_kg)
        stream_purpose = generate_stream_purpose(purpose_kg)
        component_purpose = generate_component_purpose(purpose_kg)
        add_purpose_sheets(out, equipment_purpose, stream_purpose, component_purpose)
        try:
            _append_system_purpose_sheet_safe(out)
        except Exception as exc:  # noqa: BLE001
            print(f"system purpose sheet: skipped after error — {exc}")

        print(f"source: multipage knowledge graphs ({len(page_rows)} PFD sheets)")
        print(
            f"purpose sheets: Equipment={len(equipment_purpose)} "
            f"Streams={len(stream_purpose)} Components={len(component_purpose)}"
        )
        print(f"wrote {out}")
        # Equip List is already written; system-purpose failures must not fail the job
        return 0

    # --- Main workflow: KG → Equip List → purpose sheets ---
    if graph_path.exists() and not args.from_extract:
        knowledge_graph = load_knowledge_graph(graph_path)
        print(f"source: knowledge graph ({graph_path})")
        result = run_workbook_workflow(
            knowledge_graph,
            template=args.template,
            output_file=out,
            include_kg_sheets=not args.no_kg_sheets,
        )
        stats = workflow_stats(result)
        drawing = knowledge_graph.plant.drawing_number or "-"
        title = knowledge_graph.plant.title or knowledge_graph.plant.name or ""
        print(f"drawing: {drawing}  {title}")
        print(f"equipment rows: {stats['equipment_rows']}")
        for d in rows_to_preview_dicts(result.equipment_list):
            print(
                f"  {d['Tag']:12} {d['Type']}{d['Mod']}-{d['Sys']}{d['No']:2}  "
                f"OpP={d['OpP_barg']} barg  OpT={d['OpT_C']} C  {d['Description']}"
            )
        kg_stats = stats.get("kg_stats") or {}
        print(
            f"kg sheets: Nodes={kg_stats.get('node_count', len(knowledge_graph.nodes))} "
            f"Relationships={kg_stats.get('edge_count', len(knowledge_graph.edges))} "
            f"Issues={len(knowledge_graph.issues)}"
        )
        print(
            f"purpose sheets: Equipment={stats['equipment_purpose']} "
            f"Streams={stats['stream_purpose']} Components={stats['component_purpose']}"
        )
        print(f"wrote {out}")
        return 0

    # --- Fallback: extract JSON only (no purpose sheets without KG) ---
    pfd_path = args.pfd_json or (args.work / "extract" / "pfd_equipment.json")
    hmb_path = args.hmb_json or (args.work / "extract" / "hmb_streams.json")
    if not pfd_path.exists():
        print(f"error: missing {pfd_path}", file=sys.stderr)
        return 2
    if not hmb_path.exists():
        print(f"error: missing {hmb_path}", file=sys.stderr)
        return 2

    pfd = PfdExtraction.model_validate_json(pfd_path.read_text(encoding="utf-8"))
    hmb = load_hmb(hmb_path)

    missing = []
    for eq in pfd.equipment:
        for sid in list(eq.inlet_streams) + list(eq.outlet_streams):
            if sid not in hmb.streams:
                missing.append(f"{eq.tag}:{sid}")
    if missing:
        print("warning: streams referenced on PFD but missing in HMB JSON:")
        for m in missing:
            print(f"  - {m}")

    rows = build_rows(pfd, hmb)
    kg: KnowledgeGraph | None = None
    if graph_path.exists():
        try:
            kg = load_knowledge_graph(graph_path)
        except Exception as exc:  # noqa: BLE001
            print(f"warning: could not load graph for extra sheets: {exc}")

    if kg is not None:
        # Extract-driven Equip List stays as-is; only append purpose sheets from KG
        write_equipment_list(
            args.template,
            rows,
            out,
            kg=kg if not args.no_kg_sheets else None,
            pfd_number=pfd.drawing_number,
        )
        equipment_purpose = generate_equipment_purpose(kg)
        stream_purpose = generate_stream_purpose(kg)
        component_purpose = generate_component_purpose(kg)
        add_purpose_sheets(out, equipment_purpose, stream_purpose, component_purpose)
        try:
            _append_system_purpose_sheet_safe(out)
        except Exception as exc:  # noqa: BLE001
            print(f"system purpose sheet: skipped after error — {exc}")
        print("source: extract JSON (+ purpose sheets from KG)")
        print(f"drawing: {pfd.drawing_number or '-'}  {pfd.title or ''}")
        print(f"equipment rows: {len(rows)}")
        for d in rows_to_preview_dicts(rows):
            print(
                f"  {d['Tag']:12} {d['Type']}{d['Mod']}-{d['Sys']}{d['No']:2}  "
                f"OpP={d['OpP_barg']} barg  OpT={d['OpT_C']} C  {d['Description']}"
            )
        print(
            f"purpose sheets: Equipment={len(equipment_purpose)} "
            f"Streams={len(stream_purpose)} Components={len(component_purpose)}"
        )
        print(f"wrote {out}")
        return 0

    write_equipment_list(args.template, rows, out)
    print("source: extract JSON (no kg/graph.json)")
    print(f"drawing: {pfd.drawing_number or '-'}  {pfd.title or ''}")
    print(f"equipment rows: {len(rows)}")
    for d in rows_to_preview_dicts(rows):
        print(
            f"  {d['Tag']:12} {d['Type']}{d['Mod']}-{d['Sys']}{d['No']:2}  "
            f"OpP={d['OpP_barg']} barg  OpT={d['OpT_C']} C  {d['Description']}"
        )
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

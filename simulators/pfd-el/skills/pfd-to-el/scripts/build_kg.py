#!/usr/bin/env python3
"""Build PFD knowledge graph from extract JSON (like pid-to-kg build_kg).

Multi-page::
  extract/pages/page_NN/*.json  →  kg/pages/page_NN/graph.json
  combined plant                →  kg/graph.json

Single-page / legacy::
  extract/pfd_equipment.json + hmb_streams.json  →  kg/graph.json
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))

from build_equipment_list import load_hmb  # noqa: E402
from pfd2el.build_kg import (  # noqa: E402
    build_pfd_kg,
    kg_summary_markdown,
    merge_page_knowledge_graphs,
)
from pfd2el.connectors import (  # noqa: E402
    apply_connector_matches_to_kg,
    match_connectors,
    write_connector_matches,
)
from pfd2el.models import PfdExtraction  # noqa: E402
from pfd2el.multipage import iter_page_extract_dirs, load_pages_index  # noqa: E402


def _write_kg(kg, kg_dir: Path) -> None:
    kg_dir.mkdir(parents=True, exist_ok=True)
    graph_path = kg_dir / "graph.json"
    summary_path = kg_dir / "summary.md"
    graph_path.write_text(kg.model_dump_json(indent=2), encoding="utf-8")
    summary_path.write_text(kg_summary_markdown(kg), encoding="utf-8")
    print(f"wrote {graph_path}")
    print(
        f"  nodes={kg.stats.get('node_count')} {kg.stats.get('nodes_by_type')}  "
        f"edges={kg.stats.get('edge_count')} {kg.stats.get('edges_by_type')}"
    )
    print(f"wrote {summary_path}")
    if kg.issues:
        print(f"  issues: {len(kg.issues)}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("work", type=Path, help="Work folder with extract/")
    ap.add_argument("--plant-id", default=None)
    ap.add_argument("--plant-name", default=None)
    ap.add_argument("--source-file", default=None)
    args = ap.parse_args()

    work = args.work
    plant_id = args.plant_id or work.name
    plant_name = args.plant_name
    source_file = args.source_file

    idx = load_pages_index(work)
    page_refs = iter_page_extract_dirs(work) if idx else []

    # Prefer multipage when pages_index lists more than one page OR page dirs exist with JSON
    multi_refs = [
        r
        for r in page_refs
        if r.pfd_json.exists() and r.hmb_json.exists()
    ]

    if len(multi_refs) >= 1 and idx and int(idx.get("page_count") or 0) >= 1:
        page_graphs = []
        combined_parts = []
        page_pfds: list[PfdExtraction] = []
        for ref in multi_refs:
            pfd = PfdExtraction.model_validate_json(ref.pfd_json.read_text(encoding="utf-8"))
            hmb = load_hmb(ref.hmb_json)
            name = plant_name or pfd.title or work.name
            page_pfds.append(pfd)

            # Per-page graph (unscoped) — used for that page's Equip List
            page_kg = build_pfd_kg(
                pfd,
                hmb,
                plant_id=f"{plant_id}-p{ref.page}",
                plant_name=name,
                source_file=source_file,
                page=ref.page,
                scope_ids=False,
            )
            _write_kg(page_kg, ref.kg_dir)
            page_graphs.append(page_kg)

            # Scoped copy for combined plant (avoid stream-number collisions)
            scoped = build_pfd_kg(
                pfd,
                hmb,
                plant_id=plant_id,
                plant_name=name,
                source_file=source_file,
                page=ref.page,
                scope_ids=True,
                include_plant_node=False,
            )
            combined_parts.append(scoped)

        if len(combined_parts) == 1 and int(idx.get("page_count") or 1) == 1:
            # Single page: root kg = unscoped page graph (legacy-compatible)
            root_kg = page_graphs[0].model_copy(
                update={
                    "plant": page_graphs[0].plant.model_copy(update={"id": plant_id}),
                }
            )
        else:
            root_kg = merge_page_knowledge_graphs(
                combined_parts,
                plant_id=plant_id,
                plant_name=plant_name or work.name,
                source_file=source_file,
            )
            # Rule 5: link sheets via inlet/outlet connectors (PFD #, tag, stream)
            matches = match_connectors(page_pfds)
            if matches:
                path = write_connector_matches(work, matches)
                print(f"connector matches (rule 5): {len(matches)} → {path}")
                root_kg = apply_connector_matches_to_kg(
                    root_kg, matches, scoped_ids=True
                )
            else:
                print("connector matches (rule 5): 0")
        _write_kg(root_kg, work / "kg")
        return 0

    # Legacy single extract at extract/
    pfd_path = work / "extract" / "pfd_equipment.json"
    hmb_path = work / "extract" / "hmb_streams.json"
    if not pfd_path.exists() or not hmb_path.exists():
        print(
            "error: need extract/pfd_equipment.json and extract/hmb_streams.json "
            "(or extract/pages/page_*/…)",
            file=sys.stderr,
        )
        return 2

    pfd = PfdExtraction.model_validate_json(pfd_path.read_text(encoding="utf-8"))
    hmb = load_hmb(hmb_path)
    name = plant_name or pfd.title or work.name

    kg = build_pfd_kg(
        pfd,
        hmb,
        plant_id=plant_id,
        plant_name=name,
        source_file=source_file,
        page=pfd.page,
    )
    _write_kg(kg, work / "kg")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

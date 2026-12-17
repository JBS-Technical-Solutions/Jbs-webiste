"""Main PFD → Knowledge Graph → Excel workflow.

Technical implementation
------------------------
* **Reuse** an existing Knowledge Graph (``kg/graph.json``). Do not re-extract
  the PFD when generating purpose sheets.
* Hybrid: deterministic engineering rules supply verified facts; optional LLM
  turns those facts into detailed technical descriptions.
* Missing data → exact phrase ``Not Available in PFD Data``.
* ``generate_equipment_list`` writes Equip List (columns/format preserved from
  the template fill path). ``add_purpose_sheets`` only appends the three purpose
  sheets and never overwrites Equip List.

Sequence::

    knowledge_graph = load_knowledge_graph(graph_path)  # reuse existing KG
    equipment_list = generate_equipment_list(knowledge_graph, ...)
    equipment_purpose = generate_equipment_purpose(knowledge_graph)
    stream_purpose = generate_stream_purpose(knowledge_graph)
    component_purpose = generate_component_purpose(knowledge_graph)
    add_purpose_sheets(output_file, equipment_purpose, stream_purpose, component_purpose)
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from .build_kg import build_pfd_kg
from .excel_generator import add_purpose_sheets
from .excel_out import write_equipment_list
from .kg_models import KnowledgeGraph
from .kg_to_el import build_rows_from_kg
from .models import EquipmentListRow, HmbTable, PfdExtraction
from .pfd_purpose_generator import (
    ComponentPurpose,
    EquipmentPurpose,
    StreamPurpose,
    generate_component_purpose,
    generate_equipment_purpose,
    generate_stream_purpose,
)


@dataclass
class WorkflowResult:
    knowledge_graph: KnowledgeGraph
    equipment_list: list[EquipmentListRow]
    equipment_purpose: list[EquipmentPurpose]
    stream_purpose: list[StreamPurpose]
    component_purpose: list[ComponentPurpose]
    output_file: Path


def create_knowledge_graph(
    pfd: PfdExtraction,
    hmb: HmbTable | None = None,
    *,
    plant_id: str = "plant",
    plant_name: Optional[str] = None,
    source_file: Optional[str] = None,
) -> KnowledgeGraph:
    """Build a PFD knowledge graph from extract + HMB (verified links only).

    Prefer ``load_knowledge_graph`` when ``kg/graph.json`` already exists —
    purpose generation must not re-extract the PFD.
    """
    return build_pfd_kg(
        pfd,
        hmb or HmbTable(),
        plant_id=plant_id,
        plant_name=plant_name,
        source_file=source_file,
    )


def load_knowledge_graph(graph_path: str | Path) -> KnowledgeGraph:
    """Load an existing ``kg/graph.json`` (no PFD extraction)."""
    path = Path(graph_path)
    if not path.exists():
        raise FileNotFoundError(
            f"Knowledge graph not found: {path}. "
            "Build the graph once, then reuse it for purpose sheets."
        )
    return KnowledgeGraph.model_validate_json(path.read_text(encoding="utf-8"))


def generate_equipment_list(
    knowledge_graph: KnowledgeGraph,
    *,
    template: str | Path,
    output_file: str | Path,
    include_kg_sheets: bool = True,
) -> list[EquipmentListRow]:
    """Fill Equip List (and optional KG sheets) into ``output_file``.

    Does not write purpose sheets — call ``add_purpose_sheets`` afterward so
    Equip List columns / formatting / data are not disturbed by purpose export.
    """
    rows = build_rows_from_kg(knowledge_graph)
    write_equipment_list(
        Path(template),
        rows,
        Path(output_file),
        kg=knowledge_graph if include_kg_sheets else None,
    )
    return rows


def append_purpose_sheets_from_graph(
    knowledge_graph: KnowledgeGraph,
    output_file: str | Path,
) -> WorkflowResult:
    """Reuse KG only: generate purposes and append sheets to an existing Excel.

    Does **not** regenerate Equip List and does **not** extract the PFD.
    """
    output_path = Path(output_file)
    if not output_path.exists():
        raise FileNotFoundError(
            f"Excel workbook not found: {output_path}. "
            "Generate the Equipment List first, then append purpose sheets."
        )

    equipment_purpose = generate_equipment_purpose(knowledge_graph)
    stream_purpose = generate_stream_purpose(knowledge_graph)
    component_purpose = generate_component_purpose(knowledge_graph)
    add_purpose_sheets(
        output_path,
        equipment_purpose,
        stream_purpose,
        component_purpose,
    )
    _append_system_purpose_sheet_safe(output_path)
    return WorkflowResult(
        knowledge_graph=knowledge_graph,
        equipment_list=[],  # Equip List left untouched — not regenerated
        equipment_purpose=equipment_purpose,
        stream_purpose=stream_purpose,
        component_purpose=component_purpose,
        output_file=output_path,
    )



def _append_system_purpose_sheet_safe(output_path: Path) -> None:
    """Optional System Purpose sheet (Steps 1–13). Failures never break EL output.

    Toggle with env ``PFD2EL_SYSTEM_PURPOSE_SHEET`` (default ``1`` / on).
    """
    try:
        # Prefer vendored / sibling ``system_purpose`` (website Docker: /app/system_purpose)
        here = Path(__file__).resolve()
        candidates = [
            Path("/app/system_purpose"),
            # workflow.py → …/pfd-el/skills/pfd-to-el/scripts/pfd2el → parents[4]=pfd-el
            here.parents[4] / "system_purpose",
            here.parents[5] / "system_purpose",
        ]
        for i in range(2, min(8, len(here.parents))):
            candidates.append(here.parents[i] / "system_purpose")
            candidates.append(here.parents[i] / "system purpose")
            candidates.append(
                here.parents[i] / "PFD to Knowledge Graph" / "system purpose"
            )
        sp_dir = next(
            (p for p in candidates if (p / "run_system_purpose_pipeline.py").exists()),
            None,
        )
        if sp_dir is None:
            print("system purpose sheet: skipped — pipeline not found in image")
            return
        import sys

        if str(sp_dir) not in sys.path:
            sys.path.insert(0, str(sp_dir))
        from run_system_purpose_pipeline import append_system_purpose_sheet_safe

        result = append_system_purpose_sheet_safe(Path(output_path))
        if result.get("skipped"):
            return
        if result.get("ok"):
            print(f"system purpose sheet: ok ({', '.join(result.get('steps_ok') or [])})")
        else:
            print(f"system purpose sheet: skipped after error — {result.get('error')}")
    except (Exception, SystemExit) as exc:  # noqa: BLE001
        # SystemExit can leak from gather_system_data when sheet name ≠ "Equip List"
        print(f"system purpose sheet: skipped after error — {exc}")


def run_workbook_workflow(
    knowledge_graph: KnowledgeGraph,
    *,
    template: str | Path,
    output_file: str | Path,
    include_kg_sheets: bool = True,
) -> WorkflowResult:
    """Full Excel workflow on a **provided** knowledge graph (no PFD extract).

    1. ``generate_equipment_list(knowledge_graph)`` → Equip List (+ optional KG sheets)
    2. purpose generators from the same graph
    3. ``add_purpose_sheets(output_file, ...)`` — Equip List untouched
    """
    output_path = Path(output_file)

    # Existing workflow
    equipment_list = generate_equipment_list(
        knowledge_graph,
        template=template,
        output_file=output_path,
        include_kg_sheets=include_kg_sheets,
    )

    # New workflow — reuse the same knowledge_graph
    equipment_purpose = generate_equipment_purpose(knowledge_graph)
    stream_purpose = generate_stream_purpose(knowledge_graph)
    component_purpose = generate_component_purpose(knowledge_graph)

    # Add new sheets to existing Excel
    add_purpose_sheets(
        output_path,
        equipment_purpose,
        stream_purpose,
        component_purpose,
    )

    # After Equip List + purpose sheets, before file is treated as final
    _append_system_purpose_sheet_safe(output_path)

    return WorkflowResult(
        knowledge_graph=knowledge_graph,
        equipment_list=equipment_list,
        equipment_purpose=equipment_purpose,
        stream_purpose=stream_purpose,
        component_purpose=component_purpose,
        output_file=output_path,
    )


def run_from_work_dir(
    work: str | Path,
    *,
    template: str | Path,
    output_file: str | Path | None = None,
    include_kg_sheets: bool = True,
    append_only: bool = False,
) -> WorkflowResult:
    """Reuse ``work/kg/graph.json`` only — never re-extract the PFD.

    Raises ``FileNotFoundError`` if the knowledge graph is missing.
    """
    work_path = Path(work)
    graph_path = work_path / "kg" / "graph.json"
    out = Path(output_file) if output_file else work_path / f"{work_path.name}_Equipment_List.xlsx"

    knowledge_graph = load_knowledge_graph(graph_path)

    if append_only:
        return append_purpose_sheets_from_graph(knowledge_graph, out)

    return run_workbook_workflow(
        knowledge_graph,
        template=template,
        output_file=out,
        include_kg_sheets=include_kg_sheets,
    )


def workflow_stats(result: WorkflowResult) -> dict[str, Any]:
    return {
        "output_file": str(result.output_file),
        "equipment_rows": len(result.equipment_list),
        "equipment_purpose": len(result.equipment_purpose),
        "stream_purpose": len(result.stream_purpose),
        "component_purpose": len(result.component_purpose),
        "kg_stats": result.knowledge_graph.stats,
    }


__all__ = [
    "WorkflowResult",
    "create_knowledge_graph",
    "load_knowledge_graph",
    "generate_equipment_list",
    "generate_equipment_purpose",
    "generate_stream_purpose",
    "generate_component_purpose",
    "add_purpose_sheets",
    "append_purpose_sheets_from_graph",
    "run_workbook_workflow",
    "run_from_work_dir",
    "workflow_stats",
]

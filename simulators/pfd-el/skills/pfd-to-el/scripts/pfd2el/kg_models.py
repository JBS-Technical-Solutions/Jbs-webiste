"""PFD knowledge-graph models (mirrors pid-to-kg node-link shape).

PFD graph is process-level (not instrument/loop detail):
  Plant → Sheet → Equipment ↔ Stream (HMB) → derived FEEDS between equipment.
"""

from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field

GRAPH_SCHEMA_VERSION = "pfd-kg-1.0"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Node(_Strict):
    id: str
    type: str  # Plant | Sheet | Equipment | Stream
    label: str
    tag: Optional[str] = None
    kind: Optional[str] = None
    name: Optional[str] = None
    confidence: float = 1.0
    attributes: dict[str, Any] = Field(default_factory=dict)


class Edge(_Strict):
    id: str
    source: str
    target: str
    type: str  # PART_OF | HAS_INLET | HAS_OUTLET | FEEDS | SAME_STREAM
    confidence: float = 1.0
    derived: bool = False
    attributes: dict[str, Any] = Field(default_factory=dict)


class PlantInfo(_Strict):
    id: str
    name: str
    source_file: Optional[str] = None
    drawing_number: Optional[str] = None
    title: Optional[str] = None


class KnowledgeGraph(_Strict):
    schema_version: str = GRAPH_SCHEMA_VERSION
    generator: str = "pfd-to-el"
    generated_at: str = ""
    plant: PlantInfo
    nodes: list[Node] = Field(default_factory=list)
    edges: list[Edge] = Field(default_factory=list)
    stats: dict[str, Any] = Field(default_factory=dict)
    issues: list[dict[str, Any]] = Field(default_factory=list)

    def nodes_of(self, typ: str) -> list[Node]:
        return [n for n in self.nodes if n.type == typ]

    def node_by_id(self, nid: str) -> Optional[Node]:
        for n in self.nodes:
            if n.id == nid:
                return n
        return None

    def edges_of(self, typ: str) -> list[Edge]:
        return [e for e in self.edges if e.type == typ]

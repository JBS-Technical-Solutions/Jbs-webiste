"""Inter-PFD inlet/outlet connectors — rule 5.

When a facility has multiple PFDs, off-page connectors link them. Match using:
  a. PFD / drawing number (where the stream comes from or goes to)
  b. Equipment tag (from / to)
  c. Stream numbers on both sides (must agree for a confident process-flow link)

Matched pairs become inter-sheet ``FEEDS`` edges on the combined plant KG.
Same-page FEEDS rules are unchanged.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional, Sequence

from .kg_models import Edge, KnowledgeGraph, Node
from .models import PfdExtraction, SheetConnector

# FROM PFD_201 / E-20101 / STREAM 203   |   TO DWG 005-140-003-PFD_202 STREAM 14
_CONN_LINE = re.compile(
    r"\b(?P<dir>FROM|TO|CONT(?:'|&apos;)?D(?:\s+ON)?|CONTINUE(?:S)?\s+(?:ON|TO)|"
    r"CONTINUED(?:\s+ON)?)\b"
    r"\s*(?:(?:DWG|DRAWING|PFD|SHEET)\s*[#:]?\s*)?"
    r"(?P<pfd>[A-Z0-9][A-Z0-9._/-]{2,48})?"
    r"(?:[^A-Z0-9]{0,40}?(?P<eq>[A-Z]-\d{3,6}(?:[A-Z](?:/[A-Z])*)?|[A-Z]{2,4}-\d{3,5}))?"
    r"(?:[^0-9]{0,40}?(?:STREAM|STR\.?|S)\s*[#:]?\s*(?P<stream>\d{1,4}[A-Z]?))?",
    re.I,
)

_STREAM_NEAR = re.compile(
    r"(?:STREAM|STR\.?)\s*[#:]?\s*(\d{1,4}[A-Z]?)",
    re.I,
)
_EQ_NEAR = re.compile(
    r"\b([A-Z]-\d{3,6}(?:[A-Z](?:/[A-Z])*)?|[A-Z]{2,4}-\d{3,5})\b"
)
_PFD_NEAR = re.compile(
    r"\b((?:\d{3}-\d{3}-\d{3}-)?PFD[_-]?[A-Z0-9]+|\d{3}-\d{3}-\d{3}-[A-Z0-9_]+)\b",
    re.I,
)


def _norm_pfd_key(value: Optional[str]) -> str:
    if not value:
        return ""
    s = re.sub(r"[\s]+", "", str(value).upper())
    s = s.replace("_", "-")
    # Prefer trailing PFD_xxx token when present
    m = re.search(r"(PFD-?[A-Z0-9]+)$", s)
    if m:
        return m.group(1).replace("PFD", "PFD-").replace("PFD--", "PFD-")
    return s


def _norm_tag(value: Optional[str]) -> str:
    return re.sub(r"\s+", "", (value or "").upper())


def _norm_stream(value: Optional[str]) -> str:
    s = (value or "").strip().upper()
    if re.fullmatch(r"\d+\.0+", s):
        return str(int(float(s)))
    return s


def _direction_from_token(tok: str) -> str:
    t = tok.upper()
    if t.startswith("FROM"):
        return "in"  # stream arriving from remote PFD
    return "out"  # TO / CONTINUED ON → leaving toward remote


def parse_connectors_from_text(text: str) -> list[SheetConnector]:
    """Heuristic parse of off-page connector callouts from PDF text."""
    if not text:
        return []
    flat = re.sub(r"[ \t]+", " ", text)
    found: list[SheetConnector] = []
    seen: set[tuple[str, str, str, str]] = set()

    for m in _CONN_LINE.finditer(flat):
        direction = _direction_from_token(m.group("dir") or "TO")
        window = flat[m.start() : m.start() + 160]
        pfd = m.group("pfd")
        eq = m.group("eq")
        stream = m.group("stream")
        if not pfd:
            pm = _PFD_NEAR.search(window)
            pfd = pm.group(1) if pm else None
        if not eq:
            em = _EQ_NEAR.search(window)
            eq = em.group(1) if em else None
        if not stream:
            sm = _STREAM_NEAR.search(window)
            stream = sm.group(1) if sm else None
        if not stream:
            continue  # rule 5c — stream id required to track process flow
        key = (direction, _norm_stream(stream), _norm_pfd_key(pfd), _norm_tag(eq))
        if key in seen:
            continue
        seen.add(key)
        found.append(
            SheetConnector(
                direction=direction,
                stream_id=_norm_stream(stream),
                remote_pfd=pfd,
                remote_equipment=eq,
                local_equipment=None,
                label=window.strip()[:120],
                confidence=0.75 if pfd else 0.55,
            )
        )
    return found


def extract_connectors_for_page(text: str, pfd: PfdExtraction) -> PfdExtraction:
    """Attach text-parsed connectors; keep any connectors already on the extract."""
    parsed = parse_connectors_from_text(text)
    if not parsed and not pfd.connectors:
        return pfd
    # Prefer existing (vision) connectors; add text ones that don't duplicate stream+dir
    existing_keys = {
        (c.direction, _norm_stream(c.stream_id), _norm_pfd_key(c.remote_pfd))
        for c in (pfd.connectors or [])
    }
    merged = list(pfd.connectors or [])
    for c in parsed:
        key = (c.direction, _norm_stream(c.stream_id), _norm_pfd_key(c.remote_pfd))
        if key in existing_keys:
            continue
        # If local equipment missing, try stream ownership on this sheet
        if not c.local_equipment:
            c = c.model_copy(update={"local_equipment": _guess_local_equipment(pfd, c)})
        merged.append(c)
        existing_keys.add(key)
    notes = list(pfd.notes or [])
    if merged:
        notes.append(f"Inter-PFD connectors recorded: {len(merged)} (rule 5).")
    return pfd.model_copy(update={"connectors": merged, "notes": notes})


def _guess_local_equipment(pfd: PfdExtraction, conn: SheetConnector) -> Optional[str]:
    sid = _norm_stream(conn.stream_id)
    for eq in pfd.equipment:
        outs = {_norm_stream(s) for s in (eq.outlet_streams or [])}
        ins = {_norm_stream(s) for s in (eq.inlet_streams or [])}
        if conn.direction == "out" and sid in outs:
            return eq.tag
        if conn.direction == "in" and sid in ins:
            return eq.tag
    return None


@dataclass
class ConnectorMatch:
    stream_id: str
    from_page: Optional[int]
    to_page: Optional[int]
    from_drawing: Optional[str]
    to_drawing: Optional[str]
    from_equipment: Optional[str]
    to_equipment: Optional[str]
    from_connector: SheetConnector
    to_connector: SheetConnector
    confidence: float
    match_reasons: list[str]


def _drawing_aliases(pfd: PfdExtraction) -> set[str]:
    keys = {_norm_pfd_key(pfd.drawing_number), _norm_pfd_key(pfd.title)}
    if pfd.page is not None:
        keys.add(f"PAGE{int(pfd.page)}")
        keys.add(f"P{int(pfd.page)}")
    return {k for k in keys if k}


def _points_to(conn: SheetConnector, other: PfdExtraction) -> bool:
    """True if connector's remote_pfd refers to ``other`` sheet (rule 5a)."""
    remote = _norm_pfd_key(conn.remote_pfd)
    if not remote:
        return False
    aliases = _drawing_aliases(other)
    if remote in aliases:
        return True
    # Substring soft match: PFD_201 inside 005-140-003-PFD_201
    for a in aliases:
        if remote in a or a in remote:
            return True
    return False


def _equipment_agree(
    out_conn: SheetConnector,
    in_conn: SheetConnector,
    from_pfd: PfdExtraction,
    to_pfd: PfdExtraction,
) -> tuple[bool, list[str], Optional[str], Optional[str]]:
    """Rule 5b: equipment tags on connectors / stream ownership."""
    reasons: list[str] = []
    from_eq = _norm_tag(out_conn.local_equipment) or _guess_local_equipment(
        from_pfd, out_conn
    )
    to_eq = _norm_tag(in_conn.local_equipment) or _guess_local_equipment(to_pfd, in_conn)
    if from_eq:
        from_eq = _norm_tag(from_eq)
    if to_eq:
        to_eq = _norm_tag(to_eq)

    # Cross-check remote tags when printed
    if out_conn.remote_equipment and to_eq:
        if _norm_tag(out_conn.remote_equipment) == to_eq:
            reasons.append("out.remote_equipment == in.local_equipment")
        else:
            return False, ["equipment tag mismatch (out→in)"], from_eq, to_eq
    if in_conn.remote_equipment and from_eq:
        if _norm_tag(in_conn.remote_equipment) == from_eq:
            reasons.append("in.remote_equipment == out.local_equipment")
        else:
            return False, ["equipment tag mismatch (in→out)"], from_eq, to_eq

    if from_eq or to_eq:
        reasons.append("equipment tags resolved")
    return True, reasons, from_eq or None, to_eq or None


def match_connectors(
    pages: Sequence[PfdExtraction],
) -> list[ConnectorMatch]:
    """Match out↔in connectors across PFD sheets (rule 5a–c)."""
    sheets = [p for p in pages if p is not None]
    matches: list[ConnectorMatch] = []
    used: set[tuple[int, int, str]] = set()  # from_idx, to_idx, stream

    for i, src in enumerate(sheets):
        outs = [c for c in (src.connectors or []) if c.direction == "out"]
        for out_c in outs:
            sid = _norm_stream(out_c.stream_id)
            if not sid:
                continue
            for j, dst in enumerate(sheets):
                if i == j:
                    continue
                # 5a: remote PFD points at destination (or destination points back)
                if out_c.remote_pfd and not _points_to(out_c, dst):
                    # still allow if dst has matching in-connector pointing at src
                    pass
                ins = [
                    c
                    for c in (dst.connectors or [])
                    if c.direction == "in" and _norm_stream(c.stream_id) == sid
                ]
                for in_c in ins:
                    # 5c: stream numbers already equal by filter
                    reasons = [f"stream_id match ({sid})"]
                    a_ok = (not out_c.remote_pfd) or _points_to(out_c, dst)
                    b_ok = (not in_c.remote_pfd) or _points_to(in_c, src)
                    if out_c.remote_pfd or in_c.remote_pfd:
                        if not (a_ok or b_ok):
                            continue
                        if a_ok:
                            reasons.append("PFD number match (out→remote)")
                        if b_ok:
                            reasons.append("PFD number match (in→remote)")
                    else:
                        reasons.append("PFD number not printed — stream-only link")

                    eq_ok, eq_reasons, from_eq, to_eq = _equipment_agree(
                        out_c, in_c, src, dst
                    )
                    if not eq_ok:
                        continue
                    reasons.extend(eq_reasons)

                    key = (i, j, sid)
                    if key in used:
                        continue
                    used.add(key)

                    conf = 0.55
                    if "stream_id match" in reasons[0]:
                        conf += 0.2
                    if any("PFD number match" in r for r in reasons):
                        conf += 0.15
                    if any("equipment" in r for r in reasons):
                        conf += 0.1
                    conf = min(conf, 0.98)

                    matches.append(
                        ConnectorMatch(
                            stream_id=sid,
                            from_page=src.page,
                            to_page=dst.page,
                            from_drawing=src.drawing_number,
                            to_drawing=dst.drawing_number,
                            from_equipment=from_eq,
                            to_equipment=to_eq,
                            from_connector=out_c,
                            to_connector=in_c,
                            confidence=conf,
                            match_reasons=reasons,
                        )
                    )
    return matches


def _scoped_eq_id(tag: str, page: Optional[int], *, scoped: bool) -> str:
    t = tag.strip()
    if scoped and page is not None:
        return f"P{int(page)}:{t}"
    return t


def apply_connector_matches_to_kg(
    kg: KnowledgeGraph,
    matches: Sequence[ConnectorMatch],
    *,
    scoped_ids: bool = True,
) -> KnowledgeGraph:
    """Add inter-sheet FEEDS (+ optional STREAM_LINKS note edges) for matched connectors."""
    if not matches:
        return kg

    edges = list(kg.edges)
    issues = list(kg.issues or [])
    edge_i = len(edges)
    node_ids = {n.id for n in kg.nodes}

    def add_feeds(src: str, tgt: str, m: ConnectorMatch) -> None:
        nonlocal edge_i
        if src not in node_ids or tgt not in node_ids:
            issues.append(
                {
                    "level": "warning",
                    "code": "connector_equipment_missing",
                    "message": (
                        f"Connector stream {m.stream_id}: equipment `{src}` → `{tgt}` "
                        "not both in graph — FEEDS skipped"
                    ),
                }
            )
            return
        # Avoid duplicate FEEDS
        for e in edges:
            if (
                e.type == "FEEDS"
                and e.source == src
                and e.target == tgt
                and (e.attributes or {}).get("via_stream_printed") == m.stream_id
            ):
                return
        edge_i += 1
        edges.append(
            Edge(
                id=f"E{edge_i:04d}",
                source=src,
                target=tgt,
                type="FEEDS",
                derived=True,
                confidence=m.confidence,
                attributes={
                    "via_stream": m.stream_id,
                    "via_stream_printed": m.stream_id,
                    "inter_sheet": True,
                    "from_page": m.from_page,
                    "to_page": m.to_page,
                    "from_drawing": m.from_drawing,
                    "to_drawing": m.to_drawing,
                    "match_reasons": list(m.match_reasons),
                    "rule": "5",
                },
            )
        )

    for m in matches:
        if not m.from_equipment or not m.to_equipment:
            issues.append(
                {
                    "level": "info",
                    "code": "connector_partial",
                    "message": (
                        f"Matched stream {m.stream_id} across PFDs but equipment "
                        f"tag incomplete (from={m.from_equipment}, to={m.to_equipment})"
                    ),
                }
            )
            continue
        src = _scoped_eq_id(m.from_equipment, m.from_page, scoped=scoped_ids)
        tgt = _scoped_eq_id(m.to_equipment, m.to_page, scoped=scoped_ids)
        add_feeds(src, tgt, m)

        # Also link the two page-scoped stream nodes when present
        if scoped_ids and m.from_page is not None and m.to_page is not None:
            s_from = f"STREAM:P{int(m.from_page)}:{m.stream_id}"
            s_to = f"STREAM:P{int(m.to_page)}:{m.stream_id}"
            if s_from in node_ids and s_to in node_ids:
                edge_i += 1
                edges.append(
                    Edge(
                        id=f"E{edge_i:04d}",
                        source=s_from,
                        target=s_to,
                        type="SAME_STREAM",
                        derived=True,
                        confidence=m.confidence,
                        attributes={
                            "printed_stream_id": m.stream_id,
                            "inter_sheet": True,
                            "rule": "5c",
                        },
                    )
                )

    # refresh stats
    from collections import defaultdict

    by_type: dict[str, int] = defaultdict(int)
    for n in kg.nodes:
        by_type[n.type] += 1
    by_etype: dict[str, int] = defaultdict(int)
    for e in edges:
        by_etype[e.type] += 1
    stats = dict(kg.stats or {})
    stats.update(
        {
            "node_count": len(kg.nodes),
            "edge_count": len(edges),
            "nodes_by_type": dict(by_type),
            "edges_by_type": dict(by_etype),
            "connector_matches": len(matches),
        }
    )
    return kg.model_copy(update={"edges": edges, "issues": issues, "stats": stats})


def write_connector_matches(work: Path, matches: Sequence[ConnectorMatch]) -> Path:
    work = Path(work)
    out = work / "extract" / "connector_matches.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": "1.0",
        "rule": "5",
        "match_count": len(matches),
        "matches": [
            {
                "stream_id": m.stream_id,
                "from_page": m.from_page,
                "to_page": m.to_page,
                "from_drawing": m.from_drawing,
                "to_drawing": m.to_drawing,
                "from_equipment": m.from_equipment,
                "to_equipment": m.to_equipment,
                "confidence": m.confidence,
                "match_reasons": m.match_reasons,
                "from_connector": m.from_connector.model_dump(),
                "to_connector": m.to_connector.model_dump(),
            }
            for m in matches
        ],
        "notes": [
            "Inter-PFD connectors matched by PFD number, equipment tag, and stream id (rule 5).",
        ],
    }
    out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return out

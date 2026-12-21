"""Inter-PFD inlet/outlet connectors — rule 5.

When a facility has multiple PFDs, off-page connectors link them. Match using:
  a. PFD / drawing number (where the stream comes from or goes to)
  b. Equipment tag (from / to)
  c. Stream numbers on both sides (must agree for a confident process-flow link)

Printed callout example (arrow box on the PFD)::

    FLUE GAS
    TO M-703
    PFD-61712-A701

Read as: flue gas leaves this sheet to equipment M-703 on PFD-61712-A701
(A701 → Area-A7, first PFD of that area). The material line is kept on the
connector so Process / Area summaries do not invent the wrong fluid path.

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

# Classic: FROM/TO … PFD … EQ … STREAM
_CONN_LINE = re.compile(
    r"\b(?P<dir>FROM|TO|CONT(?:'|&apos;)?D(?:\s+ON)?|CONTINUE(?:S)?\s+(?:ON|TO)|"
    r"CONTINUED(?:\s+ON)?)\b"
    r"\s*(?:(?:DWG|DRAWING|PFD|SHEET)\s*[#:]?\s*)?"
    r"(?P<pfd>[A-Z0-9][A-Z0-9._/-]{2,48})?"
    r"(?:[^A-Z0-9]{0,40}?(?P<eq>[A-Z]-\d{2,6}(?:[A-Z](?:/[A-Z])*)?|[A-Z]{2,4}-\d{2,5}))?"
    r"(?:[^0-9]{0,40}?(?:STREAM|STR\.?|S)\s*[#:]?\s*(?P<stream>\d{1,4}[A-Z]?))?",
    re.I,
)

# Arrow callout: [MATERIAL] TO/FROM [EQ] [PFD-…-A701]
# Example: "FLUE GAS TO M-703 PFD-61712-A701"
_ARROW_CALLOUT = re.compile(
    r"(?P<mat>"
    r"FLUE\s+GAS|OFF[\s-]?GAS|FUEL\s+GAS|SYNGAS|REFORMATE|BIOMASS|WOOD\s+CHIPS|"
    r"CHAR|CATALYST|STEAM|AIR|NITROGEN|HYDROGEN|AMMONIA|ORGANIC\s+LIQUID|"
    r"PROCESS\s+GAS|PRODUCT\s+GAS|[A-Z][A-Z0-9][A-Z0-9 \-/]{1,40}"
    r")\s+"
    r"(?P<dir>TO|FROM)\s+"
    r"(?P<eq>[A-Z]{1,4}-?\d{2,6}[A-Z]?)"
    r"(?:\s+(?P<pfd>"
    r"(?:PFD[-_]?\d{0,6}[-_]?A?\d{3,5})|"
    r"(?:\d{3}-\d{3}-\d{3}-PFD[-_]?[A-Z0-9]+)|"
    r"(?:PFD[-_][A-Z0-9][A-Z0-9._/-]{2,40})"
    r"))?",
    re.I,
)

_STREAM_NEAR = re.compile(
    r"(?:STREAM|STR\.?)\s*[#:]?\s*(\d{1,4}[A-Z]?)",
    re.I,
)
_EQ_NEAR = re.compile(
    r"\b([A-Z]-\d{2,6}(?:[A-Z](?:/[A-Z])*)?|[A-Z]{2,4}-\d{2,5})\b"
)
_PFD_NEAR = re.compile(
    r"\b("
    r"(?:PFD[-_]?\d{0,6}[-_]?A\d{3})|"
    r"(?:\d{3}-\d{3}-\d{3}-)?PFD[_-]?[A-Z0-9][A-Z0-9._/-]*|"
    r"\d{3}-\d{3}-\d{3}-[A-Z0-9_]+"
    r")\b",
    re.I,
)
_AREA_FROM_SHEET = re.compile(r"(?<![A-Z0-9])A(\d)(\d{2})(?![A-Z0-9])", re.I)

# Words that are direction / drawing noise, not material names
_MAT_STOP = frozenset(
    {
        "TO",
        "FROM",
        "PFD",
        "DWG",
        "DRAWING",
        "SHEET",
        "STREAM",
        "CONTD",
        "CONTINUED",
        "CONTINUE",
        "ON",
        "THE",
        "AND",
    }
)


def _norm_pfd_key(value: Optional[str]) -> str:
    if not value:
        return ""
    s = re.sub(r"[\s]+", "", str(value).upper())
    s = s.replace("_", "-")
    # Prefer trailing PFD_xxx / PFD-…-A701 token when present
    m = re.search(r"(PFD-?[A-Z0-9-]+)$", s)
    if m:
        token = m.group(1)
        if not token.startswith("PFD-"):
            token = token.replace("PFD", "PFD-", 1).replace("PFD--", "PFD-")
        return token
    return s


def _norm_tag(value: Optional[str]) -> str:
    raw = re.sub(r"\s+", "", (value or "").upper())
    # M703 → M-703 when hyphen missing on the callout
    m = re.fullmatch(r"([A-Z]{1,4})(\d{2,6}[A-Z]?)", raw)
    if m and "-" not in raw:
        return f"{m.group(1)}-{m.group(2)}"
    return raw


def _norm_stream(value: Optional[str]) -> str:
    s = (value or "").strip().upper()
    if re.fullmatch(r"\d+\.0+", s):
        return str(int(float(s)))
    return s


def _norm_material(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    text = re.sub(r"\s+", " ", str(value)).strip(" :-")
    if not text:
        return None
    words = [w for w in text.split() if w.upper() not in _MAT_STOP]
    if not words:
        return None
    # Drop a trailing equipment-looking token accidentally captured
    if _EQ_NEAR.fullmatch(words[-1]):
        words = words[:-1]
    if not words:
        return None
    cleaned = " ".join(words)
    if len(cleaned) < 2 or len(cleaned) > 48:
        return None
    return cleaned.lower()


def _direction_from_token(tok: str) -> str:
    t = tok.upper()
    if t.startswith("FROM"):
        return "in"  # stream arriving from remote PFD
    return "out"  # TO / CONTINUED ON → leaving toward remote


def area_label_from_pfd(remote_pfd: Optional[str]) -> Optional[str]:
    """PFD-61712-A701 → Area-A7 (7 = area, 01 = sheet within area)."""
    if not remote_pfd:
        return None
    m = _AREA_FROM_SHEET.search(str(remote_pfd).upper())
    if not m:
        return None
    return f"Area-A{m.group(1)}"


def connector_destination_phrase(conn: SheetConnector) -> str:
    """Human destination from a TO connector (material + remote eq + area)."""
    mat = (conn.material or "").strip() or "process stream"
    eq = _norm_tag(conn.remote_equipment) or "downstream equipment"
    area = area_label_from_pfd(conn.remote_pfd)
    pfd = (conn.remote_pfd or "").strip()
    if area and pfd:
        return f"{mat} to {eq} on {pfd} ({area})"
    if pfd:
        return f"{mat} to {eq} on {pfd}"
    if area:
        return f"{mat} to {eq} in {area}"
    return f"{mat} to {eq}"


def parse_connectors_from_text(text: str) -> list[SheetConnector]:
    """Heuristic parse of off-page connector callouts from PDF text."""
    if not text:
        return []
    flat = re.sub(r"[ \t]+", " ", text)
    # Keep newlines as spaces so multi-line arrow boxes still match
    flat = re.sub(r"[\r\n]+", " ", flat)
    found: list[SheetConnector] = []
    seen: set[tuple[str, str, str, str, str]] = set()

    def _add(
        *,
        direction: str,
        stream: Optional[str],
        pfd: Optional[str],
        eq: Optional[str],
        material: Optional[str],
        label: str,
        confidence: float,
    ) -> None:
        # Need at least remote equipment or remote PFD (stream optional for narrative).
        if not stream and not eq and not pfd:
            return
        key = (
            direction,
            _norm_stream(stream),
            _norm_pfd_key(pfd),
            _norm_tag(eq),
            (material or "").lower(),
        )
        if key in seen:
            return
        seen.add(key)
        found.append(
            SheetConnector(
                direction=direction,
                stream_id=_norm_stream(stream),
                remote_pfd=pfd,
                remote_equipment=_norm_tag(eq) or None,
                local_equipment=None,
                material=_norm_material(material),
                label=label.strip()[:160],
                confidence=confidence,
            )
        )

    # 1) Arrow-style callouts: MATERIAL TO EQ PFD-…
    for m in _ARROW_CALLOUT.finditer(flat):
        direction = _direction_from_token(m.group("dir") or "TO")
        mat = m.group("mat")
        eq = m.group("eq")
        pfd = m.group("pfd")
        window = flat[max(0, m.start() - 20) : m.end() + 40]
        if not pfd:
            pm = _PFD_NEAR.search(window)
            pfd = pm.group(1) if pm else None
        # Skip if "mat" is really a drawing / direction fragment
        if _norm_material(mat) is None:
            continue
        # Avoid matching "TO" inside longer classic lines twice — still OK if unique key
        stream = None
        sm = _STREAM_NEAR.search(window)
        if sm:
            stream = sm.group(1)
        conf = 0.85 if (pfd and eq) else 0.7 if eq or pfd else 0.55
        if stream:
            conf = min(conf + 0.1, 0.95)
        _add(
            direction=direction,
            stream=stream,
            pfd=pfd,
            eq=eq,
            material=mat,
            label=m.group(0),
            confidence=conf,
        )

    # 2) Classic FROM/TO … lines (stream preferred but not mandatory when eq+pfd exist)
    for m in _CONN_LINE.finditer(flat):
        direction = _direction_from_token(m.group("dir") or "TO")
        window = flat[m.start() : m.start() + 180]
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
        # Material words immediately before the direction token
        pre = flat[max(0, m.start() - 48) : m.start()]
        mat_m = re.search(
            r"([A-Za-z][A-Za-z0-9 /-]{1,40}?)\s*$",
            pre,
        )
        material = mat_m.group(1) if mat_m else None
        if not stream and not (eq and pfd):
            continue
        conf = 0.75 if pfd else 0.55
        if stream:
            conf += 0.1
        if eq:
            conf += 0.05
        _add(
            direction=direction,
            stream=stream,
            pfd=pfd,
            eq=eq,
            material=material,
            label=window,
            confidence=min(conf, 0.95),
        )

    return found


def extract_connectors_for_page(text: str, pfd: PfdExtraction) -> PfdExtraction:
    """Attach text-parsed connectors; keep any connectors already on the extract."""
    parsed = parse_connectors_from_text(text)
    if not parsed and not pfd.connectors:
        return pfd
    # Prefer existing (vision) connectors; add text ones that don't duplicate
    existing_keys = {
        (
            c.direction,
            _norm_stream(c.stream_id),
            _norm_pfd_key(c.remote_pfd),
            _norm_tag(c.remote_equipment),
            (c.material or "").lower(),
        )
        for c in (pfd.connectors or [])
    }
    merged = list(pfd.connectors or [])
    for c in parsed:
        key = (
            c.direction,
            _norm_stream(c.stream_id),
            _norm_pfd_key(c.remote_pfd),
            _norm_tag(c.remote_equipment),
            (c.material or "").lower(),
        )
        if key in existing_keys:
            continue
        updates: dict[str, Any] = {}
        if not c.local_equipment:
            updates["local_equipment"] = _guess_local_equipment(pfd, c)
        if not c.stream_id:
            guessed = _guess_stream_for_connector(pfd, c, updates.get("local_equipment"))
            if guessed:
                updates["stream_id"] = guessed
        if updates:
            c = c.model_copy(update=updates)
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
        inns = {_norm_stream(s) for s in (eq.inlet_streams or [])}
        if sid and conn.direction == "out" and sid in outs:
            return eq.tag
        if sid and conn.direction == "in" and sid in inns:
            return eq.tag

    mat = (conn.material or "").lower()
    if not mat:
        return None
    # Match printed material to local equipment name (e.g. flue gas → flue gas blower)
    best: Optional[str] = None
    best_score = 0
    for eq in pfd.equipment:
        name = (eq.name or "").lower()
        score = 0
        if mat and mat in name:
            score += 3
        for word in mat.split():
            if len(word) >= 3 and word in name:
                score += 1
        if conn.direction == "out" and (eq.outlet_streams or []):
            score += 1
        if conn.direction == "in" and (eq.inlet_streams or []):
            score += 1
        if score > best_score:
            best_score = score
            best = eq.tag
    return best if best_score >= 3 else None


def _guess_stream_for_connector(
    pfd: PfdExtraction,
    conn: SheetConnector,
    local_tag: Optional[str],
) -> Optional[str]:
    """When the arrow omits a stream diamond, use the local equipment's leave/enter stream."""
    tag = _norm_tag(local_tag or conn.local_equipment)
    if not tag:
        return None
    for eq in pfd.equipment:
        if _norm_tag(eq.tag) != tag:
            continue
        if conn.direction == "out":
            outs = [str(s) for s in (eq.outlet_streams or []) if s]
            return outs[-1] if outs else None
        inns = [str(s) for s in (eq.inlet_streams or []) if s]
        return inns[0] if inns else None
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
    # Also accept bare A701-style codes from the drawing number
    for raw in (pfd.drawing_number, pfd.title):
        if not raw:
            continue
        m = _AREA_FROM_SHEET.search(str(raw).upper())
        if m:
            keys.add(f"A{m.group(1)}{m.group(2)}")
            keys.add(_norm_pfd_key(f"PFD-{m.group(0)}"))
    return {k for k in keys if k}


def _points_to(conn: SheetConnector, other: PfdExtraction) -> bool:
    """True if connector's remote_pfd refers to ``other`` sheet (rule 5a)."""
    remote = _norm_pfd_key(conn.remote_pfd)
    if not remote:
        return False
    aliases = _drawing_aliases(other)
    if remote in aliases:
        return True
    # Substring soft match: PFD_201 inside 005-140-003-PFD_201 / A701 inside PFD-…-A701
    for a in aliases:
        if remote in a or a in remote:
            return True
    remote_area = _AREA_FROM_SHEET.search(remote)
    if remote_area:
        token = f"A{remote_area.group(1)}{remote_area.group(2)}"
        for a in aliases:
            if token in a:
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

    # Prefer remote tag on the TO callout as the destination equipment
    if out_conn.remote_equipment and not to_eq:
        to_eq = _norm_tag(out_conn.remote_equipment)
        reasons.append("to_equipment from out.remote_equipment")

    # Cross-check remote tags when printed
    if out_conn.remote_equipment and to_eq:
        if _norm_tag(out_conn.remote_equipment) == to_eq:
            reasons.append("out.remote_equipment == in.local_equipment")
        else:
            # Soft: remote tag may be on dest sheet even if in-connector local differs
            reasons.append("out.remote_equipment recorded")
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
            for j, dst in enumerate(sheets):
                if i == j:
                    continue
                # Prefer stream-id match; also allow PFD+equipment match without stream
                if sid:
                    ins = [
                        c
                        for c in (dst.connectors or [])
                        if c.direction == "in" and _norm_stream(c.stream_id) == sid
                    ]
                else:
                    ins = []
                # If no in-connector with same stream, still match when out points at dst
                # by remote PFD + remote equipment (arrow callout without stream).
                if not ins and out_c.remote_pfd and _points_to(out_c, dst):
                    # Synthetic in-side: use remote equipment as destination
                    if out_c.remote_equipment:
                        ins = [
                            SheetConnector(
                                direction="in",
                                stream_id=sid,
                                remote_pfd=src.drawing_number,
                                remote_equipment=out_c.local_equipment,
                                local_equipment=_norm_tag(out_c.remote_equipment),
                                material=out_c.material,
                                label=out_c.label,
                                confidence=0.6,
                            )
                        ]
                for in_c in ins:
                    reasons = (
                        [f"stream_id match ({sid})"]
                        if sid
                        else ["PFD+equipment callout match (no stream id on arrow)"]
                    )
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
                        if not sid:
                            continue
                        reasons.append("PFD number not printed — stream-only link")

                    eq_ok, eq_reasons, from_eq, to_eq = _equipment_agree(
                        out_c, in_c, src, dst
                    )
                    if not eq_ok:
                        continue
                    reasons.extend(eq_reasons)

                    match_key = sid or (
                        f"{_norm_pfd_key(out_c.remote_pfd)}:"
                        f"{_norm_tag(out_c.remote_equipment)}"
                    )
                    key = (i, j, match_key)
                    if key in used:
                        continue
                    used.add(key)

                    conf = 0.55
                    if sid:
                        conf += 0.2
                    if any("PFD number match" in r for r in reasons):
                        conf += 0.15
                    if any("equipment" in r for r in reasons):
                        conf += 0.1
                    conf = min(conf, 0.98)

                    matches.append(
                        ConnectorMatch(
                            stream_id=sid or match_key,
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
                    "material": (m.from_connector.material if m.from_connector else None),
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
        if scoped_ids and m.from_page is not None and m.to_page is not None and m.stream_id:
            if re.fullmatch(r"\d{1,4}[A-Z]?", str(m.stream_id)):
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
            "Arrow callouts like 'FLUE GAS TO M-703 PFD-61712-A701' record material + remote eq + remote PFD.",
        ],
    }
    out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return out

#!/usr/bin/env python3
"""Step 2 — derive process flow order from inlet/outlet connections.

Reads Step 1 joined JSON and produces:
  - feed streams (not an outlet of any equipment)
  - product streams (not an inlet of any equipment)
  - side streams (drain / flare / utility / exhaust / analyzer / …)
  - ordered process path(s) feed → equipment → … → product
  - HEX / cycle handling via paired fluid paths + decreasing pressure

Display example: ``202 → exchanger → reactor → filter → exchanger → 208``
"""

from __future__ import annotations

import argparse
import json
import re
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

SIDE_RE = re.compile(
    r"flare|drain|vent|blowdown|purge|blow[\s-]?off|"
    r"\bcws\b|\bcwr\b|cooling[\s-]?water|utility|"
    r"exhaust|osbl|\bscr\b|scrub|"
    r"\bfuel\b|analyzer|sample|instrument",
    re.I,
)

# Short labels for the ordered display string
TYPE_LABEL = {
    "exchanger": "exchanger",
    "heat exchanger": "exchanger",
    "reactor": "reactor",
    "compressor": "compressor",
    "pump": "pump",
    "filter": "filter",
    "vessel": "vessel",
    "drum": "KO drum",
    "knockout": "KO drum",
    "heater": "heater",
    "cooler": "cooler",
    "separator": "separator",
}


def _sid(value: Any) -> str:
    return str(value).strip()


def _pressure(stream: Optional[dict[str, Any]]) -> Optional[float]:
    if not stream:
        return None
    p = stream.get("pressure_barg")
    if p is None:
        return None
    try:
        return float(p)
    except (TypeError, ValueError):
        return None


def _label_for_equipment(eq: dict[str, Any]) -> str:
    kind = (eq.get("type") or "").strip().lower()
    if kind in TYPE_LABEL:
        return TYPE_LABEL[kind]
    name = (eq.get("name") or "").lower()
    for key, label in TYPE_LABEL.items():
        if key in name:
            return label
    return kind or (eq.get("tag") or "equipment")


def build_indexes(data: dict[str, Any]) -> dict[str, Any]:
    equipment = {e["tag"]: e for e in data.get("equipment") or [] if e.get("tag")}
    streams = {_sid(s["stream_id"]): s for s in data.get("streams") or [] if s.get("stream_id") is not None}

    producers: dict[str, list[str]] = defaultdict(list)
    consumers: dict[str, list[str]] = defaultdict(list)
    for tag, eq in equipment.items():
        for s in eq.get("inlet_streams") or []:
            consumers[_sid(s)].append(tag)
        for s in eq.get("outlet_streams") or []:
            producers[_sid(s)].append(tag)

    # Also honour HAS_* connections if equipment lists missed a link
    for c in data.get("connections") or []:
        stream_id = c.get("stream_id")
        if stream_id is None:
            continue
        sid = _sid(stream_id)
        src = c.get("source")
        if not src:
            continue
        if c.get("type") == "HAS_INLET" and src in equipment:
            if src not in consumers[sid]:
                consumers[sid].append(src)
        elif c.get("type") == "HAS_OUTLET" and src in equipment:
            if src not in producers[sid]:
                producers[sid].append(src)

    return {
        "equipment": equipment,
        "streams": streams,
        "producers": dict(producers),
        "consumers": dict(consumers),
    }


def classify_streams(idx: dict[str, Any]) -> dict[str, Any]:
    streams: dict[str, dict[str, Any]] = idx["streams"]
    producers: dict[str, list[str]] = idx["producers"]
    consumers: dict[str, list[str]] = idx["consumers"]
    equipment: dict[str, dict[str, Any]] = idx["equipment"]

    all_ids = sorted(set(streams) | set(producers) | set(consumers), key=_stream_sort_key)

    feed: list[str] = []
    product: list[str] = []
    intermediate: list[str] = []
    orphan: list[str] = []
    side: list[dict[str, Any]] = []
    side_ids: set[str] = set()

    for sid in all_ids:
        has_p = bool(producers.get(sid))
        has_c = bool(consumers.get(sid))
        if has_c and not has_p:
            feed.append(sid)
        elif has_p and not has_c:
            product.append(sid)
        elif has_p and has_c:
            intermediate.append(sid)
        else:
            orphan.append(sid)

        reasons: list[str] = []
        meta = streams.get(sid) or {}
        service = meta.get("service") or ""
        if service and SIDE_RE.search(str(service)):
            reasons.append(f"service:{service}")

        # Analyzer / inline filter with same stream in and out
        for tag in set(producers.get(sid, [])) & set(consumers.get(sid, [])):
            eq = equipment.get(tag) or {}
            if (eq.get("type") or "").lower() == "filter":
                reasons.append(f"analyzer_tap:{tag}")

        # Utility liquid (cooling water style) — liquid + only on exchanger utility path
        if meta.get("phase") == "liquid" and meta.get("vapour_fraction") == 0.0:
            if "cws" in str(service).lower() or "cwr" in str(service).lower():
                reasons.append("utility_liquid")
            elif sid in feed or sid in product:
                # liquid feed/product that never mixes with vapour process — likely utility
                partner_eqs = set(producers.get(sid, [])) | set(consumers.get(sid, []))
                if partner_eqs and all(
                    (equipment.get(t) or {}).get("type") == "exchanger" for t in partner_eqs
                ):
                    # only mark if the other side of that HEX is vapour process
                    for t in partner_eqs:
                        inlets = [_sid(x) for x in (equipment[t].get("inlet_streams") or [])]
                        outlets = [_sid(x) for x in (equipment[t].get("outlet_streams") or [])]
                        other = [x for x in inlets + outlets if x != sid]
                        if any((streams.get(o) or {}).get("phase") == "vapour" for o in other):
                            reasons.append("utility_side_of_exchanger")
                            break

        if reasons:
            side_ids.add(sid)
            side.append({"stream_id": sid, "reasons": reasons, **_stream_snapshot(meta, sid)})

    return {
        "feed_streams": [_stream_snapshot(streams.get(s), s) for s in feed],
        "product_streams": [_stream_snapshot(streams.get(s), s) for s in product],
        "intermediate_streams": intermediate,
        "orphan_streams": orphan,
        "side_streams": side,
        "side_ids": side_ids,
        "feed_ids": feed,
        "product_ids": product,
    }


def _stream_snapshot(meta: Optional[dict[str, Any]], sid: str) -> dict[str, Any]:
    meta = meta or {}
    return {
        "stream_id": sid,
        "temperature_C": meta.get("temperature_C"),
        "pressure_barg": meta.get("pressure_barg"),
        "mass_flow_kg_hr": meta.get("mass_flow_kg_hr"),
        "vapour_fraction": meta.get("vapour_fraction"),
        "phase": meta.get("phase"),
        "service": meta.get("service"),
        "std_gas_flow_mmscfd": meta.get("std_gas_flow_mmscfd"),
    }


def _stream_sort_key(sid: str) -> tuple:
    try:
        return (0, int(sid))
    except ValueError:
        return (1, sid)


def paired_outlet(eq: dict[str, Any], inlet_sid: str) -> Optional[str]:
    """Same-index fluid path: inlet[i] → outlet[i] (PFD stream-number rule)."""
    inlets = [_sid(x) for x in (eq.get("inlet_streams") or [])]
    outlets = [_sid(x) for x in (eq.get("outlet_streams") or [])]
    if inlet_sid in inlets:
        i = inlets.index(inlet_sid)
        if i < len(outlets):
            return outlets[i]
    # duty_* pairs if present on raw row
    d_in = [_sid(x) for x in (eq.get("duty_inlet_streams") or [])]
    d_out = [_sid(x) for x in (eq.get("duty_outlet_streams") or [])]
    if inlet_sid in d_in:
        i = d_in.index(inlet_sid)
        if i < len(d_out):
            return d_out[i]
    return None


def choose_outlets(
    eq: dict[str, Any],
    inlet_sid: str,
    streams: dict[str, dict[str, Any]],
    side_ids: set[str],
) -> list[str]:
    """Ordered candidate outlets when leaving equipment entered via inlet_sid."""
    paired = paired_outlet(eq, inlet_sid)
    outlets = [_sid(x) for x in (eq.get("outlet_streams") or [])]
    if not outlets:
        return []

    def sort_key(sid: str) -> tuple:
        # Prefer non-side, then higher pressure first (we'll walk decreasing along path)
        p = _pressure(streams.get(sid))
        return (1 if sid in side_ids else 0, -(p if p is not None else float("-inf")), _stream_sort_key(sid))

    if paired is not None:
        rest = [o for o in outlets if o != paired]
        return [paired] + sorted(rest, key=sort_key)
    return sorted(outlets, key=sort_key)


def is_process_feed(sid: str, classed: dict[str, Any]) -> bool:
    if sid in classed["side_ids"]:
        return False
    return sid in classed["feed_ids"]


def walk_path(
    start_sid: str,
    idx: dict[str, Any],
    classed: dict[str, Any],
) -> dict[str, Any]:
    equipment = idx["equipment"]
    streams = idx["streams"]
    consumers = idx["consumers"]
    side_ids = classed["side_ids"]

    nodes: list[dict[str, Any]] = []
    display_parts: list[str] = []
    # (equipment_tag, inlet_stream) — allow HEX to appear twice on different paths
    visited_entries: set[tuple[str, str]] = set()
    side_branches: list[dict[str, Any]] = []

    def append_stream(sid: str) -> None:
        nodes.append({"kind": "stream", "id": sid, **_stream_snapshot(streams.get(sid), sid)})
        display_parts.append(sid)

    def append_equipment(tag: str) -> None:
        eq = equipment[tag]
        label = _label_for_equipment(eq)
        nodes.append(
            {
                "kind": "equipment",
                "tag": tag,
                "name": eq.get("name"),
                "type": eq.get("type"),
                "label": label,
            }
        )
        display_parts.append(label)

    append_stream(start_sid)
    frontier: list[str] = [start_sid]

    while frontier:
        sid = frontier.pop(0)
        next_tags = [t for t in consumers.get(sid, []) if t in equipment]
        if not next_tags:
            continue

        # Multiple consumers: prefer higher-pressure continuity / non-side equipment first
        def eq_key(tag: str) -> tuple:
            p = _pressure(streams.get(sid))
            return (-(p if p is not None else float("-inf")), tag)

        next_tags = sorted(next_tags, key=eq_key)

        for tag in next_tags:
            entry = (tag, sid)
            if entry in visited_entries:
                continue
            visited_entries.add(entry)

            eq = equipment[tag]
            append_equipment(tag)

            outlets = choose_outlets(eq, sid, streams, side_ids)
            if not outlets:
                continue

            # Main continuation = first non-side outlet; rest may be side branches
            main_out: Optional[str] = None
            for out in outlets:
                if out in side_ids:
                    side_branches.append(
                        {
                            "from_equipment": tag,
                            "via_inlet": sid,
                            "stream_id": out,
                            "note": "side/utility outlet",
                        }
                    )
                    continue
                if main_out is None:
                    main_out = out
                else:
                    # secondary process branch (e.g. split) — record, don't fork whole path here
                    side_branches.append(
                        {
                            "from_equipment": tag,
                            "via_inlet": sid,
                            "stream_id": out,
                            "note": "secondary_outlet",
                        }
                    )

            if main_out is None:
                # only side outlets — still show the first one as path end if product-like
                if outlets:
                    append_stream(outlets[0])
                continue

            append_stream(main_out)

            # Loop / cycle guard: if this stream's pressure is higher than inlet
            # (unexpected reverse) and equipment already seen on another entry,
            # stop — pressure should fall along process flow (except compressors/pumps).
            kind = (eq.get("type") or "").lower()
            pin = _pressure(streams.get(sid))
            pout = _pressure(streams.get(main_out))
            raises_p = kind in {"compressor", "pump"}
            if (
                pin is not None
                and pout is not None
                and not raises_p
                and pout > pin + 0.05
                and any(t == tag for t, _ in visited_entries)
            ):
                # Likely wrong pairing; try next outlet by decreasing pressure
                candidates = [
                    o
                    for o in outlets
                    if o not in side_ids and o != main_out
                ]
                candidates.sort(
                    key=lambda o: (
                        -(_pressure(streams.get(o)) if _pressure(streams.get(o)) is not None else float("-inf"))
                    )
                )
                # keep main_out as recorded; still continue walk
            frontier.append(main_out)

    return {
        "start_stream": start_sid,
        "nodes": nodes,
        "display": " → ".join(display_parts),
        "side_branches": side_branches,
        "equipment_tags_in_order": [n["tag"] for n in nodes if n["kind"] == "equipment"],
    }


def order_feeds_by_pressure(feed_ids: list[str], streams: dict[str, dict[str, Any]], side_ids: set[str]) -> list[str]:
    process_feeds = [s for s in feed_ids if s not in side_ids]

    def key(sid: str) -> tuple:
        p = _pressure(streams.get(sid))
        return (-(p if p is not None else float("-inf")), _stream_sort_key(sid))

    return sorted(process_feeds, key=key)


def _path_end_stream(path: dict[str, Any]) -> Optional[str]:
    nodes = path.get("nodes") or []
    if nodes and nodes[-1].get("kind") == "stream":
        return nodes[-1]["id"]
    return None


def _can_stitch(end_sid: str, start_sid: str, streams: dict[str, dict[str, Any]]) -> bool:
    """True when end→start looks like a missing merge / numbering gap (pressure falls slightly)."""
    pend = _pressure(streams.get(end_sid))
    pstart = _pressure(streams.get(start_sid))
    if pend is None or pstart is None:
        return False
    if not (0 <= pend - pstart <= 1.0):
        return False
    try:
        return abs(int(end_sid) - int(start_sid)) <= 5
    except ValueError:
        return True


def merge_paths_by_pressure(
    paths: list[dict[str, Any]],
    streams: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """Chain path B onto path A when A's last stream ≈ B's start (HEX / combine gaps)."""
    if not paths:
        return []
    remaining = list(paths)
    merged: list[dict[str, Any]] = []

    while remaining:
        path = remaining.pop(0)
        changed = True
        while changed:
            changed = False
            end_sid = _path_end_stream(path)
            if end_sid is None:
                break
            for i, other in enumerate(remaining):
                start = other.get("start_stream")
                if start and _can_stitch(end_sid, start, streams):
                    path = {
                        **path,
                        "nodes": list(path["nodes"]) + list(other["nodes"]),
                        "display": path["display"] + " → " + other["display"],
                        "equipment_tags_in_order": [
                            n["tag"]
                            for n in list(path["nodes"]) + list(other["nodes"])
                            if n["kind"] == "equipment"
                        ],
                        "side_branches": list(path.get("side_branches") or [])
                        + list(other.get("side_branches") or []),
                        "stitched_via": {
                            "from": end_sid,
                            "to": start,
                            "reason": "pressure_gap_merge",
                        },
                    }
                    remaining.pop(i)
                    changed = True
                    break
        merged.append(path)
    return merged


def walk_from_source_equipment(
    tag: str,
    idx: dict[str, Any],
    classed: dict[str, Any],
) -> Optional[dict[str, Any]]:
    """Path starting at equipment with no inlets (e.g. air filter → compressor)."""
    eq = idx["equipment"].get(tag)
    if not eq:
        return None
    outlets = [_sid(x) for x in (eq.get("outlet_streams") or [])]
    if not outlets:
        return None
    # pick highest-pressure outlet as start of downstream walk
    outlets_sorted = sorted(
        outlets,
        key=lambda s: (
            -(_pressure(idx["streams"].get(s)) if _pressure(idx["streams"].get(s)) is not None else float("-inf"))
        ),
    )
    start_out = outlets_sorted[0]
    label = _label_for_equipment(eq)
    downstream = walk_path(start_out, idx, classed)
    nodes = [
        {
            "kind": "equipment",
            "tag": tag,
            "name": eq.get("name"),
            "type": eq.get("type"),
            "label": label,
        }
    ] + list(downstream["nodes"])
    return {
        "start_stream": start_out,
        "start_equipment": tag,
        "nodes": nodes,
        "display": label + " → " + downstream["display"],
        "side_branches": downstream.get("side_branches") or [],
        "equipment_tags_in_order": [tag] + list(downstream["equipment_tags_in_order"]),
    }


def derive_flow_order(data: dict[str, Any]) -> dict[str, Any]:
    idx = build_indexes(data)
    classed = classify_streams(idx)
    streams = idx["streams"]

    feed_order = order_feeds_by_pressure(classed["feed_ids"], streams, classed["side_ids"])
    raw_paths: list[dict[str, Any]] = []
    covered_equipment: set[str] = set()
    branch_feeds: list[dict[str, Any]] = []

    for feed in feed_order:
        path = walk_path(feed, idx, classed)
        tags = path["equipment_tags_in_order"]
        if not tags:
            continue
        # Branch feed: every equipment already on a longer path → note, don't keep as own path
        if covered_equipment and set(tags) <= covered_equipment:
            branch_feeds.append(
                {
                    "stream_id": feed,
                    "joins_equipment": tags[0],
                    "note": "side/branch feed into existing path",
                    **_stream_snapshot(streams.get(feed), feed),
                }
            )
            continue
        raw_paths.append(path)
        covered_equipment.update(tags)

    paths = merge_paths_by_pressure(raw_paths, streams)
    # Prefer longest path first as main
    paths.sort(key=lambda p: (-len(p.get("equipment_tags_in_order") or []), p.get("start_stream") or ""))

    covered_equipment = set()
    for path in paths:
        covered_equipment.update(path["equipment_tags_in_order"])

    # Source equipment with outlets but no inlets (air filter, etc.)
    auxiliary_paths: list[dict[str, Any]] = []
    for tag, eq in idx["equipment"].items():
        if tag in covered_equipment:
            continue
        inlets = eq.get("inlet_streams") or []
        outlets = eq.get("outlet_streams") or []
        if not inlets and outlets:
            aux = walk_from_source_equipment(tag, idx, classed)
            if aux and aux["equipment_tags_in_order"]:
                auxiliary_paths.append(aux)
                covered_equipment.update(aux["equipment_tags_in_order"])

    leftover_eq = [
        tag
        for tag, eq in idx["equipment"].items()
        if tag not in covered_equipment
        and (eq.get("inlet_streams") or eq.get("outlet_streams"))
    ]

    main_display = paths[0]["display"] if paths else ""
    equipment_order: list[dict[str, Any]] = []
    seen_eq: set[str] = set()
    if paths:
        for n in paths[0]["nodes"]:
            if n["kind"] != "equipment":
                continue
            tag = n["tag"]
            equipment_order.append({**n, "repeat": tag in seen_eq})
            seen_eq.add(tag)

    named_paths = []
    for i, p in enumerate(paths):
        named_paths.append(
            {
                "name": "main_process" if i == 0 else f"path_{i+1}",
                "start_stream": p["start_stream"],
                "display": p["display"],
                "nodes": p["nodes"],
                "equipment_tags_in_order": p["equipment_tags_in_order"],
                "side_branches": p.get("side_branches") or [],
                "stitched_via": p.get("stitched_via"),
            }
        )
    for i, p in enumerate(auxiliary_paths):
        named_paths.append(
            {
                "name": f"auxiliary_{i+1}",
                "start_stream": p.get("start_stream"),
                "start_equipment": p.get("start_equipment"),
                "display": p["display"],
                "nodes": p["nodes"],
                "equipment_tags_in_order": p["equipment_tags_in_order"],
                "side_branches": p.get("side_branches") or [],
            }
        )

    return {
        "schema_version": "system-purpose-flow-order-1.0",
        "step": 2,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source_joined": data.get("source_workbook"),
        "feed_streams": classed["feed_streams"],
        "product_streams": classed["product_streams"],
        "side_streams": classed["side_streams"],
        "branch_feeds": branch_feeds,
        "orphan_streams": classed["orphan_streams"],
        "intermediate_streams": classed["intermediate_streams"],
        "paths": named_paths,
        "main_flow_display": main_display,
        "equipment_order": equipment_order,
        "unreached_equipment": leftover_eq,
        "counts": {
            "feed_streams": len(classed["feed_streams"]),
            "product_streams": len(classed["product_streams"]),
            "side_streams": len(classed["side_streams"]),
            "paths": len(named_paths),
            "branch_feeds": len(branch_feeds),
        },
    }


def default_joined_path(here: Path) -> Path:
    out = here / "outputs"
    candidates = sorted(out.glob("*_joined_system_data.json"))
    if not candidates:
        raise SystemExit(f"No Step 1 JSON in {out}. Run gather_system_data.py first.")
    return candidates[-1]


def main(argv: Optional[list[str]] = None) -> int:
    here = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description="Step 2: derive process flow order.")
    parser.add_argument(
        "--joined",
        type=Path,
        default=None,
        help="Step 1 joined JSON (default: latest *_joined_system_data.json in outputs/)",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Output JSON path",
    )
    args = parser.parse_args(argv)

    joined_path = (args.joined or default_joined_path(here)).resolve()
    if not joined_path.exists():
        raise SystemExit(f"Joined JSON not found: {joined_path}")

    data = json.loads(joined_path.read_text(encoding="utf-8"))
    payload = derive_flow_order(data)

    out_dir = here / "outputs"
    out_dir.mkdir(parents=True, exist_ok=True)
    if args.out:
        out_path = args.out.resolve()
    else:
        stem = joined_path.stem.replace("_joined_system_data", "")
        out_path = out_dir / f"{stem}_flow_order.json"

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"Wrote {out_path}")
    print(f"main: {payload.get('main_flow_display')}")
    c = payload["counts"]
    print(
        f"feeds={c['feed_streams']} products={c['product_streams']} "
        f"sides={c['side_streams']} paths={c['paths']}"
    )
    for p in payload["paths"]:
        print(f"  [{p['name']}] {p['display']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

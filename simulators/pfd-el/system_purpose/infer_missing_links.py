#!/usr/bin/env python3
"""Step 3 — find missing links (probable valve / letdown).

Between numbered streams, equipment-list gaps (valves, etc.) look like a
broken chain: same mass flow, but pressure has dropped, and no equipment
connects the two streams.

Such pairs are recorded as **inferred** links
(``probable_valve_letdown``) — not confirmed PFD facts.
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

# mass-flow equality: absolute or relative
FLOW_ABS_TOL = 0.05  # kg/hr
FLOW_REL_TOL = 0.002  # 0.2 %

# ignore tiny noise drops; require a real pressure drop
MIN_DP_BAR = 0.05

# valve / letdown should not jump temperature (HEX would)
MAX_DT_C = 15.0

# prefer nearby stream numbers; wide jumps need orphan→orphan only + still capped
MAX_STREAM_NUM_GAP = 15


def _sid(value: Any) -> str:
    return str(value).strip()


def _f(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _flow_equal(a: float, b: float) -> bool:
    if abs(a - b) <= FLOW_ABS_TOL:
        return True
    denom = max(abs(a), abs(b), 1e-12)
    return abs(a - b) / denom <= FLOW_REL_TOL


def _stream_sort_key(sid: str) -> tuple:
    try:
        return (0, int(sid))
    except ValueError:
        return (1, sid)


def build_indexes(data: dict[str, Any]) -> dict[str, Any]:
    equipment = {e["tag"]: e for e in data.get("equipment") or [] if e.get("tag")}
    streams = {
        _sid(s["stream_id"]): s
        for s in data.get("streams") or []
        if s.get("stream_id") is not None
    }
    producers: dict[str, list[str]] = {}
    consumers: dict[str, list[str]] = {}
    for tag, eq in equipment.items():
        for s in eq.get("inlet_streams") or []:
            consumers.setdefault(_sid(s), []).append(tag)
        for s in eq.get("outlet_streams") or []:
            producers.setdefault(_sid(s), []).append(tag)

    for c in data.get("connections") or []:
        stream_id = c.get("stream_id")
        src = c.get("source")
        if stream_id is None or not src:
            continue
        sid = _sid(stream_id)
        if c.get("type") == "HAS_INLET" and src in equipment:
            consumers.setdefault(sid, [])
            if src not in consumers[sid]:
                consumers[sid].append(src)
        elif c.get("type") == "HAS_OUTLET" and src in equipment:
            producers.setdefault(sid, [])
            if src not in producers[sid]:
                producers[sid].append(src)

    return {
        "equipment": equipment,
        "streams": streams,
        "producers": producers,
        "consumers": consumers,
    }


def known_stream_edges(idx: dict[str, Any]) -> set[tuple[str, str]]:
    """Direct stream→stream links that already go through listed equipment."""
    edges: set[tuple[str, str]] = set()
    for tag, eq in idx["equipment"].items():
        inlets = [_sid(x) for x in (eq.get("inlet_streams") or [])]
        outlets = [_sid(x) for x in (eq.get("outlet_streams") or [])]
        # paired paths (same index) + all inlet×outlet as known (equipment bridges them)
        n = min(len(inlets), len(outlets))
        for i in range(n):
            if inlets[i] and outlets[i] and inlets[i] != outlets[i]:
                edges.add((inlets[i], outlets[i]))
        # if unequal counts, still mark every inlet→outlet as known through this tag
        if len(inlets) != len(outlets) or n == 0:
            for inn in inlets:
                for out in outlets:
                    if inn and out and inn != out:
                        edges.add((inn, out))
    return edges


def classify_roles(idx: dict[str, Any]) -> dict[str, str]:
    """feed / product / intermediate / orphan for each stream id."""
    roles: dict[str, str] = {}
    all_ids = set(idx["streams"]) | set(idx["producers"]) | set(idx["consumers"])
    for sid in all_ids:
        has_p = bool(idx["producers"].get(sid))
        has_c = bool(idx["consumers"].get(sid))
        if has_c and not has_p:
            roles[sid] = "feed"
        elif has_p and not has_c:
            roles[sid] = "product"
        elif has_p and has_c:
            roles[sid] = "intermediate"
        else:
            roles[sid] = "orphan"
    return roles


def _snapshot(sid: str, streams: dict[str, dict[str, Any]], role: str) -> dict[str, Any]:
    s = streams.get(sid) or {}
    return {
        "stream_id": sid,
        "role": role,
        "temperature_C": s.get("temperature_C"),
        "pressure_barg": s.get("pressure_barg"),
        "mass_flow_kg_hr": s.get("mass_flow_kg_hr"),
        "vapour_fraction": s.get("vapour_fraction"),
        "phase": s.get("phase"),
        "service": s.get("service"),
    }


def is_broken_endpoint(role: str) -> bool:
    """Stream can sit on either side of a missing valve gap."""
    return role in {"feed", "product", "orphan"}


def find_missing_links(data: dict[str, Any]) -> dict[str, Any]:
    idx = build_indexes(data)
    streams = idx["streams"]
    roles = classify_roles(idx)
    known = known_stream_edges(idx)

    ids = sorted(streams.keys(), key=_stream_sort_key)
    inferred: list[dict[str, Any]] = []
    skipped_known: list[dict[str, Any]] = []

    for a in ids:
        sa = streams[a]
        fa = _f(sa.get("mass_flow_kg_hr"))
        pa = _f(sa.get("pressure_barg"))
        if fa is None or pa is None:
            continue
        if fa == 0.0:
            continue
        role_a = roles.get(a, "orphan")
        if not is_broken_endpoint(role_a):
            # intermediate already tied into equipment both sides — not a gap end
            continue

        for b in ids:
            if a == b:
                continue
            sb = streams[b]
            fb = _f(sb.get("mass_flow_kg_hr"))
            pb = _f(sb.get("pressure_barg"))
            if fb is None or pb is None:
                continue
            if not _flow_equal(fa, fb):
                continue
            dp = pa - pb
            if dp < MIN_DP_BAR:
                continue

            ta = _f(sa.get("temperature_C"))
            tb = _f(sb.get("temperature_C"))
            if ta is not None and tb is not None and abs(ta - tb) > MAX_DT_C:
                continue

            role_b = roles.get(b, "orphan")
            if not is_broken_endpoint(role_b):
                continue

            # Prefer forward process: product/orphan → feed/orphan
            # Allow orphan→orphan chains (letdown banks)
            pair_ok = False
            if role_a in {"product", "orphan"} and role_b in {"feed", "orphan"}:
                pair_ok = True
            if not pair_ok:
                continue

            # Skip reverse of compressor suction/discharge style already known elsewhere
            if (a, b) in known or (b, a) in known:
                skipped_known.append(
                    {
                        "from": a,
                        "to": b,
                        "reason": "already_linked_via_equipment",
                        "delta_P_bar": round(dp, 6),
                    }
                )
                continue

            # Avoid matching through a stream that is only "broken" because
            # both are feeds or both are products with no orphan bridge sense:
            # product→product or feed→feed without orphan is weak — keep orphan chains
            if role_a == "feed" and role_b == "feed":
                continue
            if role_a == "product" and role_b == "product":
                continue

            try:
                num_gap = abs(int(a) - int(b))
            except ValueError:
                num_gap = None
            if num_gap is not None and num_gap > MAX_STREAM_NUM_GAP:
                continue

            confidence = "medium"
            # Stronger when classic dangling product → dangling feed
            if role_a == "product" and role_b == "feed":
                confidence = "high"
            elif role_a == "orphan" and role_b == "orphan":
                confidence = "medium"
            elif role_a == "orphan" and role_b == "feed":
                confidence = "high"
            elif role_a == "product" and role_b == "orphan":
                confidence = "medium"

            # Stream-number proximity boosts confidence
            if num_gap is not None and num_gap <= 3:
                if confidence == "medium":
                    confidence = "high"
            elif num_gap is not None and num_gap > 10:
                if confidence == "high":
                    confidence = "medium"

            evidence = [
                "same_mass_flow",
                "pressure_drop",
                "no_equipment_link_in_list",
                f"roles:{role_a}->{role_b}",
            ]
            if ta is not None and tb is not None:
                evidence.append(f"similar_temperature_dT={round(abs(ta - tb), 3)}")

            inferred.append(
                {
                    "id": f"INFERRED:{a}->{b}",
                    "type": "probable_valve_letdown",
                    "inferred": True,
                    "confirmed_fact": False,
                    "confidence": confidence,
                    "from_stream": _snapshot(a, streams, role_a),
                    "to_stream": _snapshot(b, streams, role_b),
                    "mass_flow_kg_hr": fa,
                    "delta_P_bar": round(dp, 6),
                    "delta_T_C": (
                        round(abs(ta - tb), 6) if ta is not None and tb is not None else None
                    ),
                    "pressure_from_barg": pa,
                    "pressure_to_barg": pb,
                    "evidence": evidence,
                    "note": (
                        "Inferred missing link (probable valve / letdown). "
                        "Not a confirmed PFD/equipment-list fact."
                    ),
                }
            )

    # Greedy: for each from_stream keep best (smallest |num gap|, then smallest dP among high conf)
    # so one dangling product does not fan out to every same-flow lower-P stream.
    best_by_from: dict[str, dict[str, Any]] = {}
    extras: list[dict[str, Any]] = []
    for link in sorted(
        inferred,
        key=lambda L: (
            0 if L["confidence"] == "high" else 1,
            _num_gap(L),
            L["delta_P_bar"],
            L["to_stream"]["stream_id"],
        ),
    ):
        src = link["from_stream"]["stream_id"]
        dst = link["to_stream"]["stream_id"]
        if src not in best_by_from:
            best_by_from[src] = link
        else:
            # allow a second high-confidence orphan chain hop if destination unused
            extras.append(link)

    primary = list(best_by_from.values())
    # Also keep unique high-confidence links whose destination is not already targeted
    used_to = {L["to_stream"]["stream_id"] for L in primary}
    used_from = set(best_by_from)
    for link in extras:
        dst = link["to_stream"]["stream_id"]
        src = link["from_stream"]["stream_id"]
        if link["confidence"] != "high":
            continue
        if dst in used_to or src in used_from:
            continue
        # only if neither end already in a primary link
        primary.append(link)
        used_to.add(dst)
        used_from.add(src)

    primary.sort(key=lambda L: (_stream_sort_key(L["from_stream"]["stream_id"]), L["delta_P_bar"]))

    return {
        "schema_version": "system-purpose-missing-links-1.0",
        "step": 3,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source_joined": data.get("source_workbook"),
        "rule": {
            "same_mass_flow_tol_abs": FLOW_ABS_TOL,
            "same_mass_flow_tol_rel": FLOW_REL_TOL,
            "min_delta_P_bar": MIN_DP_BAR,
            "max_delta_T_C": MAX_DT_C,
            "max_stream_number_gap": MAX_STREAM_NUM_GAP,
            "mark_as": "inferred probable_valve_letdown (not confirmed fact)",
        },
        "inferred_links": primary,
        "all_candidates_before_greedy": inferred,
        "skipped_already_known": skipped_known,
        "counts": {
            "inferred_links": len(primary),
            "all_candidates": len(inferred),
            "skipped_known": len(skipped_known),
        },
    }


def _num_gap(link: dict[str, Any]) -> int:
    try:
        return abs(int(link["from_stream"]["stream_id"]) - int(link["to_stream"]["stream_id"]))
    except ValueError:
        return 10**9


def default_joined_path(here: Path) -> Path:
    out = here / "outputs"
    candidates = sorted(out.glob("*_joined_system_data.json"))
    if not candidates:
        raise SystemExit(f"No Step 1 JSON in {out}. Run gather_system_data.py first.")
    return candidates[-1]


def main(argv: Optional[list[str]] = None) -> int:
    here = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(
        description="Step 3: infer missing valve/letdown links between streams."
    )
    parser.add_argument(
        "--joined",
        type=Path,
        default=None,
        help="Step 1 joined JSON (default: latest *_joined_system_data.json)",
    )
    parser.add_argument("--out", type=Path, default=None, help="Output JSON path")
    args = parser.parse_args(argv)

    joined_path = (args.joined or default_joined_path(here)).resolve()
    if not joined_path.exists():
        raise SystemExit(f"Joined JSON not found: {joined_path}")

    data = json.loads(joined_path.read_text(encoding="utf-8"))
    payload = find_missing_links(data)

    out_dir = here / "outputs"
    out_dir.mkdir(parents=True, exist_ok=True)
    if args.out:
        out_path = args.out.resolve()
    else:
        stem = joined_path.stem.replace("_joined_system_data", "")
        out_path = out_dir / f"{stem}_missing_links.json"

    out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"Wrote {out_path}")
    print(f"inferred_links={payload['counts']['inferred_links']} "
          f"(candidates={payload['counts']['all_candidates']})")
    for link in payload["inferred_links"]:
        a = link["from_stream"]["stream_id"]
        b = link["to_stream"]["stream_id"]
        print(
            f"  {a} → {b}  dP={link['delta_P_bar']} bar  "
            f"flow={link['mass_flow_kg_hr']}  [{link['confidence']}]  inferred=True"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

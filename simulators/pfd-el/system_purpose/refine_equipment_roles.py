#!/usr/bin/env python3
"""Step 6 — refine equipment roles with a type + stream-change rules engine.

Not type-only: each rule has conditions on deltas / flow context + a role.
Evidence templates are filled with real numbers from Step 4.
If several rules match, the most specific wins.
If none match → role \"unknown\" and flag in Assumptions.
"""

from __future__ import annotations

import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional


def _load(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _norm(text: str) -> str:
    t = text.strip().lower().replace("_", " ").replace("-", " ")
    return re.sub(r"\s+", " ", t)


def _sid(value: Any) -> str:
    return str(value).strip()


def build_type_index(rules_doc: dict[str, Any]) -> dict[str, str]:
    index: dict[str, str] = {}
    for canon, aliases in (rules_doc.get("type_aliases") or {}).items():
        index[_norm(canon)] = canon
        for a in aliases:
            index[_norm(a)] = canon
    # also map rule types
    for rule in rules_doc.get("rules") or []:
        t = rule.get("type")
        if t:
            index[_norm(str(t))] = str(t)
    return index


def resolve_canonical_type(eq: dict[str, Any], type_index: dict[str, str]) -> Optional[str]:
    raw = eq.get("type")
    if raw:
        key = type_index.get(_norm(str(raw)))
        if key:
            return key
        # substring on type only
        norm = _norm(str(raw))
        for alias, canon in sorted(type_index.items(), key=lambda kv: -len(kv[0])):
            if alias and alias in norm:
                return canon
    return None


def collect_flow_context(flow: dict[str, Any], joined: dict[str, Any]) -> dict[str, Any]:
    product_ids = {str(s["stream_id"]) for s in (flow.get("product_streams") or []) if s.get("stream_id") is not None}
    feed_ids = {str(s["stream_id"]) for s in (flow.get("feed_streams") or []) if s.get("stream_id") is not None}
    side_ids = {str(s["stream_id"]) for s in (flow.get("side_streams") or []) if s.get("stream_id") is not None}

    consumers: dict[str, list[str]] = {}
    for eq in joined.get("equipment") or []:
        tag = eq.get("tag")
        if not tag:
            continue
        for s in eq.get("inlet_streams") or []:
            consumers.setdefault(_sid(s), []).append(tag)

    return {
        "product_ids": product_ids,
        "feed_ids": feed_ids,
        "side_ids": side_ids,
        "consumers": consumers,
    }


def path_temp_dirs(paths: list[dict[str, Any]]) -> list[str]:
    dirs = []
    for p in paths:
        d = (p.get("temperature") or {}).get("direction")
        if d:
            dirs.append(d)
    return dirs


def primary_path(paths: list[dict[str, Any]]) -> Optional[dict[str, Any]]:
    """Prefer vapour/process path (skip obvious liquid utility if mixed)."""
    if not paths:
        return None
    for p in paths:
        phase = (p.get("inlet") or {}).get("phase") or (p.get("outlet") or {}).get("phase")
        if phase == "vapour":
            return p
    return paths[0]


def build_fact_bag(
    delta: dict[str, Any],
    flow_ctx: dict[str, Any],
    canonical_type: Optional[str],
) -> dict[str, Any]:
    paths = list(delta.get("paths") or [])
    prim = primary_path(paths)
    temp_dirs = path_temp_dirs(paths)
    press_dirs = [
        (p.get("pressure") or {}).get("direction")
        for p in paths
        if (p.get("pressure") or {}).get("direction")
    ]

    outlets = [_sid(s) for s in (delta.get("outlet_streams") or [])]
    downstream_tags: list[str] = []
    outlet_is_product = False
    for o in outlets:
        for tag in flow_ctx["consumers"].get(o, []):
            if tag != delta.get("tag"):
                downstream_tags.append(tag)
        if o in flow_ctx["product_ids"]:
            outlet_is_product = True
    # unique preserve order
    seen = set()
    downstream_tags = [t for t in downstream_tags if not (t in seen or seen.add(t))]

    phase_split = False
    phase_in = phase_out = None
    for p in paths:
        ph = p.get("phase") or {}
        if ph.get("changed"):
            phase_split = True
            phase_in = ph.get("inlet_phase")
            phase_out = ph.get("outlet_phase")
            break
        # also treat vapour in + liquid out unpaired utility? only changed flag

    # exchanger patterns
    heated = [p for p in paths if (p.get("temperature") or {}).get("direction") == "increased"]
    cooled = [p for p in paths if (p.get("temperature") or {}).get("direction") == "decreased"]
    one_up_one_down = len(heated) >= 1 and len(cooled) >= 1

    process_cooled_utility_heated = False
    proc = util = None
    if one_up_one_down:
        # utility often liquid; process vapour
        for c in cooled:
            for h in heated:
                c_phase = (c.get("inlet") or {}).get("phase")
                h_phase = (h.get("inlet") or {}).get("phase")
                if c_phase == "vapour" and h_phase == "liquid":
                    process_cooled_utility_heated = True
                    proc, util = c, h
                    break
            if process_cooled_utility_heated:
                break
        if not process_cooled_utility_heated:
            # still heat recovery if any up+down
            proc, util = cooled[0], heated[0]

    tin = tout = pin = pout = None
    in_stream = out_stream = None
    if prim:
        tin = (prim.get("temperature") or {}).get("inlet_C")
        tout = (prim.get("temperature") or {}).get("outlet_C")
        pin = (prim.get("pressure") or {}).get("inlet_barg")
        pout = (prim.get("pressure") or {}).get("outlet_barg")
        in_stream = (prim.get("inlet") or {}).get("stream_id")
        out_stream = (prim.get("outlet") or {}).get("stream_id")

    hot = heated[0] if heated else None
    cold = cooled[0] if cooled else None

    return {
        "canonical_type": canonical_type,
        "paths": paths,
        "temperature_increased": "increased" in temp_dirs,
        "temperature_decreased": "decreased" in temp_dirs,
        "pressure_increased": "increased" in press_dirs,
        "pressure_decreased": "decreased" in press_dirs,
        "outlet_has_downstream_equipment": bool(downstream_tags),
        "outlet_is_product_stream": outlet_is_product,
        "phase_split": phase_split,
        # heat-recovery = mutual process exchange; exclude utility cooler pattern
        "exchanger_one_path_heated_one_cooled": (
            one_up_one_down
            and canonical_type == "exchanger"
            and not process_cooled_utility_heated
        ),
        "exchanger_process_cooled_utility_heated": process_cooled_utility_heated
        and canonical_type == "exchanger",
        "downstream_tags": downstream_tags,
        "template_vars": {
            "t_in": tin,
            "t_out": tout,
            "p_in": pin,
            "p_out": pout,
            "in_stream": in_stream,
            "out_stream": out_stream,
            "phase_in": phase_in,
            "phase_out": phase_out,
            "downstream_tags": ", ".join(downstream_tags) if downstream_tags else None,
            "hot_path_in": ((hot or {}).get("inlet") or {}).get("stream_id") if hot else None,
            "hot_path_out": ((hot or {}).get("outlet") or {}).get("stream_id") if hot else None,
            "hot_t_in": ((hot or {}).get("temperature") or {}).get("inlet_C") if hot else None,
            "hot_t_out": ((hot or {}).get("temperature") or {}).get("outlet_C") if hot else None,
            "cold_path_in": ((cold or {}).get("inlet") or {}).get("stream_id") if cold else None,
            "cold_path_out": ((cold or {}).get("outlet") or {}).get("stream_id") if cold else None,
            "cold_t_in": ((cold or {}).get("temperature") or {}).get("inlet_C") if cold else None,
            "cold_t_out": ((cold or {}).get("temperature") or {}).get("outlet_C") if cold else None,
            "proc_in": ((proc or {}).get("inlet") or {}).get("stream_id") if proc else None,
            "proc_out": ((proc or {}).get("outlet") or {}).get("stream_id") if proc else None,
            "proc_t_in": ((proc or {}).get("temperature") or {}).get("inlet_C") if proc else None,
            "proc_t_out": ((proc or {}).get("temperature") or {}).get("outlet_C") if proc else None,
            "util_in": ((util or {}).get("inlet") or {}).get("stream_id") if util else None,
            "util_out": ((util or {}).get("outlet") or {}).get("stream_id") if util else None,
            "util_t_in": ((util or {}).get("temperature") or {}).get("inlet_C") if util else None,
            "util_t_out": ((util or {}).get("temperature") or {}).get("outlet_C") if util else None,
        },
    }


def condition_holds(name: str, facts: dict[str, Any]) -> bool:
    if name not in facts:
        return False
    val = facts[name]
    return bool(val)


def rule_matches(rule: dict[str, Any], facts: dict[str, Any]) -> bool:
    if rule.get("type") != facts.get("canonical_type"):
        return False
    for cond in rule.get("conditions") or []:
        if not condition_holds(cond, facts):
            return False
    return True


def fill_templates(templates: list[str], variables: dict[str, Any]) -> list[str]:
    filled: list[str] = []
    for tmpl in templates:
        try:
            # missing keys → leave placeholder visible only if None replaced with "?"
            class _Safe(dict):
                def __missing__(self, key: str) -> str:
                    return "?"

            safe = _Safe({k: ("?" if v is None else v) for k, v in variables.items()})
            filled.append(tmpl.format_map(safe))
        except Exception:  # noqa: BLE001
            filled.append(tmpl)
    return filled


def pick_best_rule(
    rules: list[dict[str, Any]],
    facts: dict[str, Any],
) -> tuple[Optional[dict[str, Any]], list[dict[str, Any]]]:
    matched = [r for r in rules if rule_matches(r, facts)]
    if not matched:
        return None, []
    # most specific wins; tie-break: more conditions, then id
    matched.sort(
        key=lambda r: (
            int(r.get("specificity") or 0),
            len(r.get("conditions") or []),
            str(r.get("id") or ""),
        ),
        reverse=True,
    )
    return matched[0], matched


def refine_roles(
    deltas: dict[str, Any],
    flow: dict[str, Any],
    joined: dict[str, Any],
    rules_doc: dict[str, Any],
) -> dict[str, Any]:
    type_index = build_type_index(rules_doc)
    rules = list(rules_doc.get("rules") or [])
    flow_ctx = collect_flow_context(flow, joined)

    delta_by = {d["tag"]: d for d in (deltas.get("equipment_deltas") or []) if d.get("tag")}
    joined_by = {e["tag"]: e for e in (joined.get("equipment") or []) if e.get("tag")}

    results: list[dict[str, Any]] = []
    assumptions: list[str] = []

    # process-order tags first if available
    order_tags: list[str] = []
    seen: set[str] = set()
    for p in flow.get("paths") or []:
        if p.get("name") == "main_process":
            for tag in p.get("equipment_tags_in_order") or []:
                if tag not in seen:
                    order_tags.append(tag)
                    seen.add(tag)
            break
    for tag in delta_by:
        if tag not in seen:
            order_tags.append(tag)
            seen.add(tag)
    for tag in joined_by:
        if tag not in seen:
            order_tags.append(tag)
            seen.add(tag)

    for tag in order_tags:
        delta = delta_by.get(tag) or {
            "tag": tag,
            "name": (joined_by.get(tag) or {}).get("name"),
            "type": (joined_by.get(tag) or {}).get("type"),
            "paths": [],
            "inlet_streams": (joined_by.get(tag) or {}).get("inlet_streams") or [],
            "outlet_streams": (joined_by.get(tag) or {}).get("outlet_streams") or [],
            "status": "missing_delta",
        }
        eq = joined_by.get(tag) or {}
        canon = resolve_canonical_type(
            {"type": delta.get("type") or eq.get("type"), "name": delta.get("name") or eq.get("name")},
            type_index,
        )
        facts = build_fact_bag(delta, flow_ctx, canon)
        best, matched = pick_best_rule(rules, facts)

        if best is None:
            role = "unknown"
            evidence: list[str] = []
            flag = True
            assumption = (
                f"{tag}: no role rule matched "
                f"(type={delta.get('type')!r}, canonical={canon!r}) — flagged in Assumptions."
            )
            assumptions.append(assumption)
            row = {
                "tag": tag,
                "name": delta.get("name") or eq.get("name"),
                "type_raw": delta.get("type") or eq.get("type"),
                "canonical_type": canon,
                "role": role,
                "rule_id": None,
                "specificity": None,
                "matched_conditions": [],
                "evidence": evidence,
                "all_matched_rule_ids": [],
                "flag_unknown": True,
                "assumption": assumption,
            }
        else:
            evidence = fill_templates(
                list(best.get("evidence_templates") or []),
                facts["template_vars"],
            )
            row = {
                "tag": tag,
                "name": delta.get("name") or eq.get("name"),
                "type_raw": delta.get("type") or eq.get("type"),
                "canonical_type": canon,
                "role": best.get("role"),
                "rule_id": best.get("id"),
                "specificity": best.get("specificity"),
                "matched_conditions": list(best.get("conditions") or []),
                "evidence": evidence,
                "all_matched_rule_ids": [m.get("id") for m in matched],
                "flag_unknown": False,
                "assumption": None,
            }
            flag = False

        # context for debugging / later LLM
        row["context"] = {
            "temperature_increased": facts["temperature_increased"],
            "temperature_decreased": facts["temperature_decreased"],
            "pressure_increased": facts["pressure_increased"],
            "pressure_decreased": facts["pressure_decreased"],
            "outlet_has_downstream_equipment": facts["outlet_has_downstream_equipment"],
            "outlet_is_product_stream": facts["outlet_is_product_stream"],
            "phase_split": facts["phase_split"],
            "exchanger_one_path_heated_one_cooled": facts["exchanger_one_path_heated_one_cooled"],
            "downstream_tags": facts["downstream_tags"],
            "delta_status": delta.get("status"),
        }
        results.append(row)

    return {
        "schema_version": "system-purpose-refined-roles-1.0",
        "step": 6,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "method": "rules_engine_type_plus_stream_changes",
        "rules_file": "config/equipment_role_rules.json",
        "equipment_roles": results,
        "assumptions": assumptions,
        "counts": {
            "equipment": len(results),
            "matched": sum(1 for r in results if not r["flag_unknown"]),
            "unknown": sum(1 for r in results if r["flag_unknown"]),
            "assumptions": len(assumptions),
        },
    }


def resolve_default(out_dir: Path, suffix: str) -> Path:
    cands = sorted(out_dir.glob(f"*_{suffix}.json"))
    if not cands:
        raise SystemExit(f"Missing *_{suffix}.json in {out_dir}")
    return cands[-1]


def main(argv: Optional[list[str]] = None) -> int:
    here = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(
        description="Step 6: refine equipment roles (type + stream-change rules)."
    )
    parser.add_argument("--deltas", type=Path, default=None)
    parser.add_argument("--flow", type=Path, default=None)
    parser.add_argument("--joined", type=Path, default=None)
    parser.add_argument("--rules", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args(argv)

    out_dir = here / "outputs"
    deltas_path = (args.deltas or resolve_default(out_dir, "equipment_deltas")).resolve()
    flow_path = (args.flow or resolve_default(out_dir, "flow_order")).resolve()
    joined_path = (args.joined or resolve_default(out_dir, "joined_system_data")).resolve()
    from load_config import default_config_arg

    rules_path = (args.rules or default_config_arg("equipment_role_rules")).resolve()

    for p in (deltas_path, flow_path, joined_path, rules_path):
        if not p.exists():
            raise SystemExit(f"Not found: {p}")

    payload = refine_roles(
        deltas=_load(deltas_path),
        flow=_load(flow_path),
        joined=_load(joined_path),
        rules_doc=_load(rules_path),
    )
    payload["sources"] = {
        "deltas": str(deltas_path),
        "flow": str(flow_path),
        "joined": str(joined_path),
        "rules": str(rules_path),
    }

    stem = deltas_path.stem.replace("_equipment_deltas", "")
    out_path = (args.out or (out_dir / f"{stem}_refined_roles.json")).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"Wrote {out_path}")
    print(
        f"matched={payload['counts']['matched']} "
        f"unknown={payload['counts']['unknown']} "
        f"assumptions={payload['counts']['assumptions']}"
    )
    for row in payload["equipment_roles"]:
        if row["flag_unknown"]:
            print(f"  {row['tag']}: UNKNOWN — {row['assumption']}")
        else:
            print(
                f"  {row['tag']}: [{row['rule_id']}|spec={row['specificity']}] {row['role']}"
            )
            for ev in row["evidence"]:
                print(f"      evidence: {ev}")
    if payload["assumptions"]:
        print("Assumptions:")
        for a in payload["assumptions"]:
            print(f"  - {a}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

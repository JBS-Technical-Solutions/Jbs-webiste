#!/usr/bin/env python3
"""Step 11 — compute system-purpose confidence (no LLM).

Factors:
  1. Pattern match score (Step 7)
  2. Average KG equipment confidence (KG Nodes)
  3. How many equipment roles stayed unknown (Step 6)
  4. How many missing / inferred links (Step 3)

Combined into High / Medium / Low with a short rationale.
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional


def _load(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _f(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def resolve_default(out_dir: Path, suffix: str) -> Path:
    cands = sorted(out_dir.glob(f"*_{suffix}.json"))
    if not cands:
        raise SystemExit(f"Missing *_{suffix}.json in {out_dir}")
    return cands[-1]


def read_kg_equipment_confidence(excel_path: Path) -> dict[str, Any]:
    from openpyxl import load_workbook

    wb = load_workbook(excel_path, data_only=True)
    if "KG Nodes" not in wb.sheetnames:
        return {"items": [], "average": None, "count": 0}

    ws = wb["KG Nodes"]
    items: list[dict[str, Any]] = []
    for row in ws.iter_rows(min_row=2, values_only=True):
        if not row or row[1] != "Equipment":
            continue
        tag = str(row[3]) if len(row) > 3 and row[3] is not None else str(row[0])
        conf = _f(row[6]) if len(row) > 6 else None
        items.append({"tag": tag, "confidence": conf})

    vals = [i["confidence"] for i in items if i["confidence"] is not None]
    avg = (sum(vals) / len(vals)) if vals else None
    return {"items": items, "average": avg, "count": len(items), "with_value": len(vals)}


def level_from_score(score: float, thresholds: dict[str, Any]) -> str:
    high = float(thresholds.get("High") or 0.75)
    medium = float(thresholds.get("Medium") or 0.50)
    if score >= high:
        return "High"
    if score >= medium:
        return "Medium"
    return "Low"


def count_phrase(n: int, singular: str, plural: str) -> str:
    if n == 1:
        return f"1 {singular}"
    return f"{n} {plural}"


def _override_matches(
    when: dict[str, Any],
    *,
    unknown_eq: int,
    total_eq: int,
    inferred_n: int,
    pattern_confirmed: bool,
) -> bool:
    if "pattern_confirmed" in when and bool(when["pattern_confirmed"]) != pattern_confirmed:
        return False
    if "inferred_links_at_least" in when and inferred_n < int(when["inferred_links_at_least"]):
        return False
    min_unknown = when.get("unknown_roles_at_least")
    frac = when.get("unknown_roles_fraction_at_least")
    if min_unknown is not None or frac is not None:
        need = int(min_unknown or 0)
        if frac is not None:
            need = max(need, int(total_eq * float(frac) + 1e-9) if total_eq else need)
            # match previous behaviour: max(2, total//2) when both present
            if min_unknown is not None and frac is not None:
                need = max(int(min_unknown), int(total_eq * float(frac)))
        if unknown_eq < need:
            return False
    return True


def compute_confidence(
    *,
    system_type: dict[str, Any],
    roles: dict[str, Any],
    missing: dict[str, Any],
    kg_conf: dict[str, Any],
    rules_doc: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    if rules_doc is None:
        try:
            from load_config import load_config

            rules_doc = load_config("confidence_rules")
        except Exception:  # noqa: BLE001
            rules_doc = {}

    weights = dict(
        rules_doc.get("weights")
        or {
            "pattern_match": 0.35,
            "kg_equipment_confidence": 0.25,
            "known_roles": 0.25,
            "link_quality": 0.15,
        }
    )
    thresholds = dict(rules_doc.get("level_thresholds") or {"High": 0.75, "Medium": 0.50})
    defaults = dict(rules_doc.get("defaults") or {})
    missing_kg = float(defaults.get("missing_kg_confidence") or 0.5)
    unconfirmed_cap = float(defaults.get("unconfirmed_pattern_score_cap") or 0.49)
    low_kg_below = float((rules_doc.get("rationale") or {}).get("low_kg_confidence_below") or 0.7)

    match = system_type.get("match") or {}
    pattern_score = _f(match.get("score"))
    if pattern_score is None:
        pattern_score = 0.0
    pattern_confirmed = bool(match.get("confirmed"))

    # If not confirmed, cap pattern contribution
    pattern_component = (
        pattern_score if pattern_confirmed else min(pattern_score, unconfirmed_cap)
    )

    kg_avg = _f(kg_conf.get("average"))
    kg_component = kg_avg if kg_avg is not None else missing_kg

    role_rows = list(roles.get("equipment_roles") or [])
    total_eq = len(role_rows)
    unknown_eq = sum(1 for r in role_rows if r.get("flag_unknown"))
    known_eq = total_eq - unknown_eq
    known_role_fraction = (known_eq / total_eq) if total_eq else 0.0

    inferred_links = list(missing.get("inferred_links") or [])
    inferred_n = len(inferred_links)
    # link quality: fewer inferred is better; scale vs equipment count
    denom = max(total_eq, 1)
    inferred_ratio = min(1.0, inferred_n / denom)
    link_component = 1.0 - inferred_ratio

    components = {
        "pattern_match": pattern_component,
        "kg_equipment_confidence": kg_component,
        "known_roles": known_role_fraction,
        "link_quality": link_component,
    }
    composite = sum(components[k] * float(weights.get(k) or 0.0) for k in weights)

    level = level_from_score(composite, thresholds)
    applied_overrides: list[str] = []
    for ov in rules_doc.get("overrides") or []:
        when = ov.get("when") or {}
        if not _override_matches(
            when,
            unknown_eq=unknown_eq,
            total_eq=total_eq,
            inferred_n=inferred_n,
            pattern_confirmed=pattern_confirmed,
        ):
            continue
        applied_overrides.append(str(ov.get("id") or "override"))
        if ov.get("force_level"):
            level = str(ov["force_level"])
        elif ov.get("cap_level") and level == "High":
            level = str(ov["cap_level"])
        if ov.get("cap_score") is not None:
            composite = min(composite, float(ov["cap_score"]))

    # Rationale (English)
    why_parts: list[str] = []
    if pattern_confirmed:
        why_parts.append(
            f"pattern match score {pattern_score:.3f} ({match.get('system_type_name') or match.get('system_display_name') or 'matched'})"
        )
    else:
        why_parts.append(
            f"system type not confirmed (best score {pattern_score:.3f})"
        )

    if kg_avg is not None:
        why_parts.append(f"KG equipment confidence average {kg_avg:.3f}")
    else:
        why_parts.append("KG equipment confidence missing")

    if unknown_eq == 0:
        why_parts.append("all equipment roles known")
    else:
        why_parts.append(
            f"{count_phrase(unknown_eq, 'equipment role unknown', 'equipment roles unknown')} "
            f"({unknown_eq}/{total_eq})"
        )

    if inferred_n == 0:
        why_parts.append("no inferred/missing links")
    else:
        why_parts.append(
            f"{count_phrase(inferred_n, 'link inferred', 'links inferred')}"
        )

    # Short headline like: "Low: 2 equipment roles unknown, 1 link inferred."
    headline_bits: list[str] = []
    if not pattern_confirmed:
        headline_bits.append("system type unconfirmed")
    if unknown_eq:
        headline_bits.append(
            count_phrase(unknown_eq, "equipment role unknown", "equipment roles unknown")
        )
    if inferred_n:
        headline_bits.append(
            count_phrase(inferred_n, "link inferred", "links inferred")
        )
    if kg_avg is not None and kg_avg < low_kg_below:
        headline_bits.append(f"low KG confidence ({kg_avg:.2f})")
    if not headline_bits and level == "High":
        headline_bits.append("strong pattern match, roles known, few/no inferred links")

    rationale_short = f"{level}: " + ", ".join(headline_bits) + "."
    rationale_full = "; ".join(why_parts) + "."

    return {
        "schema_version": "system-purpose-confidence-1.0",
        "step": 11,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "method": "rules_weighted_blend_no_llm",
        "rules_schema_version": rules_doc.get("schema_version"),
        "level": level,
        "score": composite,
        "rationale": rationale_short,
        "rationale_detail": rationale_full,
        "applied_overrides": applied_overrides,
        "factors": {
            "pattern_match": {
                "score": pattern_score,
                "confirmed": pattern_confirmed,
                "system_type_id": match.get("system_type_id"),
                "system_display_name": match.get("system_display_name")
                or match.get("system_type_name"),
                "component": pattern_component,
                "weight": weights["pattern_match"],
            },
            "kg_equipment_confidence": {
                "average": kg_avg,
                "count": kg_conf.get("count"),
                "with_value": kg_conf.get("with_value"),
                "component": kg_component,
                "weight": weights["kg_equipment_confidence"],
                "items": kg_conf.get("items"),
            },
            "unknown_roles": {
                "unknown_count": unknown_eq,
                "total_equipment": total_eq,
                "known_fraction": known_role_fraction,
                "unknown_tags": [
                    r.get("tag") for r in role_rows if r.get("flag_unknown")
                ],
                "component": known_role_fraction,
                "weight": weights["known_roles"],
            },
            "inferred_links": {
                "inferred_count": inferred_n,
                "inferred_ids": [x.get("id") for x in inferred_links],
                "inferred_ratio_vs_equipment": inferred_ratio,
                "component": link_component,
                "weight": weights["link_quality"],
            },
        },
        "weights": weights,
        "thresholds": {
            "High": thresholds.get("High"),
            "Medium": thresholds.get("Medium"),
            "Low": f"<{thresholds.get('Medium')}",
        },
    }


def main(argv: Optional[list[str]] = None) -> int:
    here = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description="Step 11: compute confidence High/Medium/Low.")
    parser.add_argument("--system-type", type=Path, default=None)
    parser.add_argument("--roles", type=Path, default=None)
    parser.add_argument("--missing", type=Path, default=None)
    parser.add_argument("--excel", type=Path, default=None)
    parser.add_argument("--joined", type=Path, default=None, help="Used to locate source workbook")
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args(argv)

    out_dir = here / "outputs"
    system_type_path = (args.system_type or resolve_default(out_dir, "system_type")).resolve()
    roles_path = (args.roles or resolve_default(out_dir, "refined_roles")).resolve()
    missing_path = (args.missing or resolve_default(out_dir, "missing_links")).resolve()

    excel = args.excel
    if excel is None:
        joined_path = args.joined
        if joined_path is None:
            try:
                joined_path = resolve_default(out_dir, "joined_system_data")
            except SystemExit:
                joined_path = None
        if joined_path and Path(joined_path).exists():
            joined = _load(Path(joined_path))
            src = joined.get("source_workbook")
            if src:
                excel = Path(src)
    if excel is None:
        raise SystemExit("Provide --excel (needed for KG equipment confidence).")
    excel_path = Path(excel).resolve()
    if not excel_path.exists():
        raise SystemExit(f"Excel not found: {excel_path}")

    system_type = _load(system_type_path)
    roles = _load(roles_path)
    missing = _load(missing_path)
    kg_conf = read_kg_equipment_confidence(excel_path)

    payload = compute_confidence(
        system_type=system_type,
        roles=roles,
        missing=missing,
        kg_conf=kg_conf,
    )
    payload["sources"] = {
        "system_type": str(system_type_path),
        "roles": str(roles_path),
        "missing": str(missing_path),
        "excel": str(excel_path),
    }

    stem = roles_path.stem.replace("_refined_roles", "")
    out_path = (args.out or (out_dir / f"{stem}_confidence.json")).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"Wrote {out_path}")
    print(f"confidence={payload['level']} score={payload['score']:.3f}")
    print(f"rationale: {payload['rationale']}")
    print(f"detail: {payload['rationale_detail']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

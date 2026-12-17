#!/usr/bin/env python3
"""Step 5 — assign base role from equipment type (rules table, no LLM).

Rules (see equipment_type_roles.json):
  heater     → temperature badhata hai
  exchanger  → do streams ke beech heat transfer
  ko_drum    → gas se liquid alag karta hai
  pump       → liquid ka pressure badhata hai
  compressor → gas ka pressure badhata hai

Anything else → base_role \"unknown\" and flagged for later.
"""

from __future__ import annotations

import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional


def load_rules(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def build_alias_index(rules: dict[str, Any]) -> dict[str, str]:
    """Map normalized alias / key → canonical type key."""
    index: dict[str, str] = {}
    for key, spec in (rules.get("roles") or {}).items():
        index[_norm(key)] = key
        for alias in spec.get("aliases") or []:
            index[_norm(alias)] = key
    return index


def _norm(text: str) -> str:
    t = text.strip().lower()
    t = t.replace("_", " ").replace("-", " ")
    t = re.sub(r"\s+", " ", t)
    return t


def resolve_type(
    eq: dict[str, Any],
    alias_index: dict[str, str],
) -> tuple[Optional[str], str, list[str]]:
    """Return (canonical_key_or_None, matched_from, evidence).

    Prefer the ``type`` field. Name is only used when type is missing —
    otherwise \"Air Compressor Filter\" would wrongly match compressor.
    """
    raw_type = eq.get("type")
    name = eq.get("name")
    aliases_by_len = sorted(alias_index.keys(), key=len, reverse=True)

    def match_text(text: str, source: str) -> Optional[tuple[str, str, list[str]]]:
        norm = _norm(text)
        if norm in alias_index:
            return alias_index[norm], source, [f"{source}={text}"]
        for alias in aliases_by_len:
            if alias and alias in norm:
                return (
                    alias_index[alias],
                    source,
                    [f"{source} contains '{alias}' ({text})"],
                )
        return None

    if raw_type:
        hit = match_text(str(raw_type), "type_field")
        if hit:
            return hit
        # Type present but not in table → unknown (do not guess from name)
        return None, "type_field_unlisted", [f"type={raw_type!r}", f"name={name!r}"]

    if name:
        hit = match_text(str(name), "name_field")
        if hit:
            return hit

    return None, "none", [f"type={raw_type!r}", f"name={name!r}"]


def assign_base_roles(data: dict[str, Any], rules: dict[str, Any]) -> dict[str, Any]:
    alias_index = build_alias_index(rules)
    unknown_spec = rules.get("unknown") or {
        "base_role": "unknown",
        "short": "unknown",
        "note": "Type not in rules table — flag for later review.",
    }
    roles_spec = rules.get("roles") or {}

    assigned: list[dict[str, Any]] = []
    unknown_flags: list[dict[str, Any]] = []

    for eq in data.get("equipment") or []:
        tag = eq.get("tag")
        canon, matched_from, evidence = resolve_type(eq, alias_index)
        if canon is None:
            row = {
                "tag": tag,
                "name": eq.get("name"),
                "type_raw": eq.get("type"),
                "canonical_type": None,
                "base_role": unknown_spec.get("base_role", "unknown"),
                "base_role_short": unknown_spec.get("short", "unknown"),
                "in_rules_table": False,
                "flag_unknown": True,
                "matched_from": matched_from,
                "evidence": evidence,
                "flag_note": unknown_spec.get("note"),
            }
            unknown_flags.append(
                {
                    "tag": tag,
                    "name": eq.get("name"),
                    "type_raw": eq.get("type"),
                    "reason": "equipment_type_not_in_rules_table",
                    "review_later": True,
                }
            )
        else:
            spec = roles_spec[canon]
            row = {
                "tag": tag,
                "name": eq.get("name"),
                "type_raw": eq.get("type"),
                "canonical_type": canon,
                "base_role": spec.get("base_role"),
                "base_role_short": spec.get("short"),
                "in_rules_table": True,
                "flag_unknown": False,
                "matched_from": matched_from,
                "evidence": evidence,
            }
        assigned.append(row)

    return {
        "schema_version": "system-purpose-base-roles-1.0",
        "step": 5,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source_joined": data.get("source_workbook"),
        "rules_file": "config/equipment_type_roles.json",
        "method": "rules_table_only_no_llm",
        "equipment_roles": assigned,
        "unknown_flags": unknown_flags,
        "counts": {
            "equipment": len(assigned),
            "known": sum(1 for r in assigned if not r["flag_unknown"]),
            "unknown": len(unknown_flags),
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
    parser = argparse.ArgumentParser(
        description="Step 5: assign base roles from equipment-type rules table."
    )
    parser.add_argument("--joined", type=Path, default=None)
    parser.add_argument(
        "--rules",
        type=Path,
        default=None,
        help="Rules JSON (default: system purpose/equipment_type_roles.json)",
    )
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args(argv)

    from load_config import default_config_arg

    rules_path = (args.rules or default_config_arg("equipment_type_roles")).resolve()
    if not rules_path.exists():
        raise SystemExit(f"Rules file not found: {rules_path}")

    joined_path = (args.joined or default_joined_path(here)).resolve()
    if not joined_path.exists():
        raise SystemExit(f"Joined JSON not found: {joined_path}")

    rules = load_rules(rules_path)
    data = json.loads(joined_path.read_text(encoding="utf-8"))
    payload = assign_base_roles(data, rules)
    payload["rules_file"] = str(rules_path)

    out_dir = here / "outputs"
    out_dir.mkdir(parents=True, exist_ok=True)
    if args.out:
        out_path = args.out.resolve()
    else:
        stem = joined_path.stem.replace("_joined_system_data", "")
        out_path = out_dir / f"{stem}_base_roles.json"

    out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"Wrote {out_path}")
    print(
        f"known={payload['counts']['known']} "
        f"unknown={payload['counts']['unknown']} "
        f"(total={payload['counts']['equipment']})"
    )
    for row in payload["equipment_roles"]:
        if row["flag_unknown"]:
            print(f"  {row['tag']}: UNKNOWN (flag) type={row['type_raw']!r}")
        else:
            print(
                f"  {row['tag']}: [{row['canonical_type']}] {row['base_role_short']}"
            )
    if payload["unknown_flags"]:
        print("Flagged for later:")
        for u in payload["unknown_flags"]:
            print(f"  - {u['tag']} type={u['type_raw']!r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

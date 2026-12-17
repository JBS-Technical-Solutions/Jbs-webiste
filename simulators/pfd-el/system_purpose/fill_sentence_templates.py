#!/usr/bin/env python3
"""Step 9 — fill sentence templates for the matched system pattern.

Uses:
  - Step 7 system type (+ Step 8 display name)
  - Step 6 refined roles
  - Step 2 flow order / feed-product-side streams
  - Step 4 deltas (outcomes)
  - Step 3 inferred links (optional lines)
  - joined equipment redundancy

No invented numbers — missing values become \"?\".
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


def _fmt(value: Any) -> str:
    if value is None or value == "":
        return "?"
    return str(value)


def _safe_format(template: str, variables: dict[str, Any]) -> str:
    class _Safe(dict):
        def __missing__(self, key: str) -> str:
            return "?"

    # Keep empty strings (e.g. optional service_suffix); only missing/None → "?"
    safe = _Safe({k: ("?" if v is None else v) for k, v in variables.items()})
    try:
        return template.format_map(safe)
    except Exception:  # noqa: BLE001
        return template


def resolve_default(out_dir: Path, suffix: str) -> Path:
    cands = sorted(out_dir.glob(f"*_{suffix}.json"))
    if not cands:
        raise SystemExit(f"Missing *_{suffix}.json in {out_dir}")
    return cands[-1]


def pick_primary_feed(flow: dict[str, Any], side_ids: set[str]) -> Optional[dict[str, Any]]:
    feeds = [s for s in (flow.get("feed_streams") or []) if str(s.get("stream_id")) not in side_ids]
    if not feeds:
        feeds = list(flow.get("feed_streams") or [])
    if not feeds:
        return None

    def key(s: dict[str, Any]) -> tuple:
        try:
            p = float(s["pressure_barg"]) if s.get("pressure_barg") is not None else float("-inf")
        except (TypeError, ValueError):
            p = float("-inf")
        return (-p, str(s.get("stream_id")))

    return sorted(feeds, key=key)[0]


def pick_primary_product(flow: dict[str, Any], side_ids: set[str]) -> Optional[dict[str, Any]]:
    products = [
        s
        for s in (flow.get("product_streams") or [])
        if str(s.get("stream_id")) not in side_ids
    ]
    if not products:
        products = list(flow.get("product_streams") or [])
    if not products:
        return None

    # Prefer last stream on main display if present
    main = flow.get("main_flow_display") or ""
    ids = re.findall(r"\b(\d{2,4})\b", main)
    if ids:
        last = ids[-1]
        for s in products:
            if str(s.get("stream_id")) == last:
                return s
    return products[-1]


def destination_from_product(product: Optional[dict[str, Any]], default: str) -> str:
    """Qualitative destination only (no stream ids / measured values)."""
    if not product:
        return default
    service = (product.get("service") or "").strip()
    if service:
        return service
    return default


def outcome_from_delta(delta: Optional[dict[str, Any]]) -> str:
    """Qualitative outcome for process summary — no measured figures."""
    if not delta:
        return ""
    if delta.get("status") == "no_stream_numbers":
        return ""
    paths = delta.get("paths") or []
    if not paths:
        return ""

    temp_dirs: list[str] = []
    press_dirs: list[str] = []
    phase_bits: list[str] = []
    for path in paths:
        temp = path.get("temperature") or {}
        press = path.get("pressure") or {}
        direction_t = temp.get("direction")
        direction_p = press.get("direction")
        if direction_t in {"increased", "decreased"} and direction_t not in temp_dirs:
            temp_dirs.append(direction_t)
        if direction_p in {"increased", "decreased"} and direction_p not in press_dirs:
            press_dirs.append(direction_p)
        phase = path.get("phase") or {}
        if phase.get("changed"):
            pin = phase.get("inlet_phase") or "inlet phase"
            pout = phase.get("outlet_phase") or "outlet phase"
            phase_bits.append(f"the phase changes from {pin} to {pout}")

    bits: list[str] = []
    if "increased" in temp_dirs and "decreased" in temp_dirs:
        bits.append("temperature rises on one path and falls on another")
    elif "increased" in temp_dirs:
        bits.append("stream temperature increases")
    elif "decreased" in temp_dirs:
        bits.append("stream temperature decreases")

    if "increased" in press_dirs and "decreased" in press_dirs:
        bits.append("pressure rises on one path and falls on another")
    elif "increased" in press_dirs:
        bits.append("stream pressure increases")
    elif "decreased" in press_dirs:
        bits.append("stream pressure decreases")

    bits.extend(phase_bits)
    if not bits:
        return ""
    if len(bits) == 1:
        text = bits[0]
    elif len(bits) == 2:
        text = f"{bits[0]}, and {bits[1]}"
    else:
        text = "; ".join(bits[:-1]) + f"; and {bits[-1]}"
    return "As a result, " + text + "."


def _clean_role_clause(role: str) -> str:
    """Role text as a relative clause after ``which`` (no trailing period)."""
    text = (role or "performs its process duty").strip()
    text = re.sub(r"^(which|that)\s+", "", text, flags=re.IGNORECASE)
    return text.rstrip(" .")


_MINOR_TOKENS = (
    "filter",
    "strainer",
    "conveyor",
    "feeder",
    "hopper",
    "bin",
    "loader",
    "screen",
    "magnet",
    "pulley",
    "stacker",
    "valve",
    "orifice",
    "instrument",
    "trap",
    "silencer",
    "muffler",
    "nozzle",
    "fitting",
)
_MAJOR_TOKENS = (
    "reactor",
    "combustion",
    "reformer",
    "compressor",
    "exchanger",
    "heater",
    "cooler",
    "furnace",
    "boiler",
    "drum",
    "separator",
    "column",
    "tower",
    "pump",
    "turbine",
    "blower",
    "fan",
    "superheater",
    "condenser",
)
_MAJOR_CANONICAL = {
    "heater",
    "exchanger",
    "ko_drum",
    "pump",
    "compressor",
    "reactor",
}
_MAX_MAJOR_IN_SUMMARY = 8


def _title_equipment_name(name: Optional[str], tag: str) -> str:
    raw = (name or "").strip()
    if not raw:
        return tag
    if raw.isupper() or raw.islower():
        return raw.title()
    return raw


def is_major_equipment(
    *,
    tag: str,
    name: Optional[str] = None,
    kind: Optional[str] = None,
    canonical_type: Optional[str] = None,
) -> bool:
    """Process summary revolves around major process equipment only."""
    blob = " ".join(
        x for x in (tag or "", name or "", kind or "", canonical_type or "") if x
    ).lower()
    if any(tok in blob for tok in _MINOR_TOKENS):
        return False
    if (canonical_type or "").strip().lower() in _MAJOR_CANONICAL:
        return True
    return any(tok in blob for tok in _MAJOR_TOKENS)


def build_major_process_sentence(
    *,
    index: int,
    tag: str,
    name: Optional[str],
    role: str,
    first_tmpl: Optional[str],
    next_tmpl: Optional[str],
) -> str:
    """One narrative sentence for a major item in the process train."""
    role_clause = _clean_role_clause(role)
    display_name = _title_equipment_name(name, tag)
    display = f"{display_name} ({tag})" if name else tag
    tmpl = (
        (first_tmpl or "{display} {role}.")
        if index == 0
        else (next_tmpl or "Next, {display} {role}.")
    )
    sentence = _safe_format(
        tmpl,
        {
            "display": display,
            "name": display_name,
            "tag": tag,
            "role": role_clause,
        },
    ).strip()
    if sentence and not sentence.endswith("."):
        sentence += "."
    return sentence


def build_equipment_sentence(
    *,
    tag: str,
    role: str,
    equip_tmpl: Optional[str],
    arrival_tmpl: Optional[str],
    role_tmpl: Optional[str],
) -> tuple[str, str, str]:
    """Return (combined_or_arrival, role_sentence, display_block_arrival).

    Prefers one professional ``equipment_sentence``; falls back to arrival + role.
    Kept for optional / legacy use; process summary uses major narrative instead.
    """
    role_clause = _clean_role_clause(role)
    if equip_tmpl:
        sentence = _safe_format(equip_tmpl, {"tag": tag, "role": role_clause}).strip()
        if sentence and not sentence.endswith("."):
            sentence += "."
        return sentence, "", sentence

    arrival = _safe_format(arrival_tmpl or "The process stream enters {tag}.", {"tag": tag})
    role_sentence = _safe_format(
        role_tmpl or "{tag} {role}.",
        {"tag": tag, "role": role_clause},
    )
    if arrival and not arrival.endswith("."):
        arrival += "."
    if role_sentence and not role_sentence.endswith("."):
        role_sentence += "."
    return arrival, role_sentence, arrival


def stream_line(template: str, stream: dict[str, Any]) -> str:
    service = stream.get("service")
    service_suffix = f", service={service}" if service else ""
    return _safe_format(
        template,
        {
            "stream_id": stream.get("stream_id"),
            "p_barg": stream.get("pressure_barg"),
            "t_C": stream.get("temperature_C"),
            "flow_kg_hr": stream.get("mass_flow_kg_hr"),
            "service_suffix": service_suffix,
            "phase": stream.get("phase"),
            "service": service,
        },
    )


def _is_equipment_display_tag(tag: str) -> bool:
    """Reject long drawing-number blobs mistaken for equipment tags."""
    if not tag or not str(tag).strip():
        return False
    t = str(tag).strip()
    if re.search(r"\d{3}-\d{3}-\d{3}", t):
        return False
    if re.match(r"^\d{2,}-\d+", t):
        return False
    if "PFD_" in t.upper() and "--" in t:
        return False
    return True


def equipment_order_tags(flow: dict[str, Any], roles: dict[str, Any]) -> list[str]:
    tags: list[str] = []
    seen: set[str] = set()
    for p in flow.get("paths") or []:
        if p.get("name") == "main_process":
            for tag in p.get("equipment_tags_in_order") or []:
                if tag not in seen and _is_equipment_display_tag(tag):
                    tags.append(tag)
                    seen.add(tag)
            break
    # unique path order may repeat HEX — keep first-pass unique for summary sentences
    # then append remaining role tags
    for r in roles.get("equipment_roles") or []:
        tag = r.get("tag")
        if tag and tag not in seen and _is_equipment_display_tag(tag):
            tags.append(tag)
            seen.add(tag)
    return tags


def fill_templates(
    *,
    templates_doc: dict[str, Any],
    system_type: dict[str, Any],
    keywords: dict[str, Any],
    roles: dict[str, Any],
    flow: dict[str, Any],
    deltas: dict[str, Any],
    joined: dict[str, Any],
    missing: dict[str, Any],
) -> dict[str, Any]:
    match = system_type.get("match") or {}
    pattern_id = match.get("system_type_id")
    if not match.get("confirmed") or not pattern_id:
        pattern_id = "generic_process_system"

    patterns = templates_doc.get("patterns") or {}
    pattern = patterns.get(pattern_id) or patterns.get("generic_process_system") or {}
    defaults = templates_doc.get("defaults") or {}
    optional_lib = {
        o["id"]: o for o in (templates_doc.get("optional_line_library") or []) if o.get("id")
    }

    side_ids = {str(s.get("stream_id")) for s in (flow.get("side_streams") or [])}
    feed = pick_primary_feed(flow, side_ids)
    product = pick_primary_product(flow, side_ids)

    system_name = (
        match.get("system_display_name")
        or keywords.get("suggested_system_display_name")
        or match.get("system_type_name")
        or "Process system"
    )
    destination = destination_from_product(product, pattern.get("default_destination") or "destination")

    overall_vars = {
        "system_name": system_name,
        "main_goal": pattern.get("main_goal"),
        "destination": destination,
    }
    overall = _safe_format(
        pattern.get("overall") or defaults.get("overall") or "",
        overall_vars,
    )

    role_by = {r["tag"]: r for r in (roles.get("equipment_roles") or []) if r.get("tag")}
    eq_by = {e["tag"]: e for e in (joined.get("equipment") or []) if e.get("tag")}
    # deltas remain an input for API compatibility / future outcome lines
    _ = deltas

    ps = pattern.get("process_summary") or defaults.get("process_summary") or {}
    first_tmpl = ps.get("first_major_sentence") or defaults.get("first_major_sentence")
    next_tmpl = ps.get("next_major_sentence") or defaults.get("next_major_sentence")
    lead_tmpl = ps.get("lead") or defaults.get("process_summary_lead") or ""

    process_sentences: list[dict[str, Any]] = []
    process_summary_parts: list[str] = []
    major_index = 0
    for tag in equipment_order_tags(flow, roles):
        role_row = role_by.get(tag) or {}
        eq_row = eq_by.get(tag) or {}
        name = role_row.get("name") or eq_row.get("name")
        kind = role_row.get("type_raw") or eq_row.get("type") or eq_row.get("kind")
        canonical = role_row.get("canonical_type")
        if not is_major_equipment(
            tag=tag,
            name=name,
            kind=kind if isinstance(kind, str) else None,
            canonical_type=canonical if isinstance(canonical, str) else None,
        ):
            continue
        if major_index >= _MAX_MAJOR_IN_SUMMARY:
            break

        role = role_row.get("role") or "performs its process duty"
        sentence = build_major_process_sentence(
            index=major_index,
            tag=tag,
            name=name if isinstance(name, str) else None,
            role=role,
            first_tmpl=first_tmpl,
            next_tmpl=next_tmpl,
        )
        block = {
            "tag": tag,
            "name": name,
            "major": True,
            "arrival": sentence,
            "role_sentence": "",
            "outcome_sentence": "",
            "role": _clean_role_clause(role),
            "outcome": "",
        }
        process_sentences.append(block)
        process_summary_parts.append(sentence)
        major_index += 1

    # If no major item was classified, fall back to the first few flow items
    # so Process summary is never blank.
    if not process_summary_parts:
        for tag in equipment_order_tags(flow, roles)[:4]:
            role_row = role_by.get(tag) or {}
            eq_row = eq_by.get(tag) or {}
            name = role_row.get("name") or eq_row.get("name")
            role = role_row.get("role") or "performs its process duty"
            sentence = build_major_process_sentence(
                index=len(process_summary_parts),
                tag=tag,
                name=name if isinstance(name, str) else None,
                role=role,
                first_tmpl=first_tmpl,
                next_tmpl=next_tmpl,
            )
            process_sentences.append(
                {
                    "tag": tag,
                    "name": name,
                    "major": False,
                    "arrival": sentence,
                    "role_sentence": "",
                    "outcome_sentence": "",
                    "role": _clean_role_clause(role),
                    "outcome": "",
                }
            )
            process_summary_parts.append(sentence)

    if lead_tmpl and process_summary_parts:
        lead = _safe_format(
            lead_tmpl,
            {
                "system_name": system_name,
                "destination": destination,
            },
        ).strip()
        if lead:
            process_summary_parts.insert(0, lead if lead.endswith(".") else lead + ".")

    input_tmpl = defaults.get("input_line")
    output_tmpl = defaults.get("output_line")
    inputs = [stream_line(input_tmpl, s) for s in (flow.get("feed_streams") or [])]
    outputs = [stream_line(output_tmpl, s) for s in (flow.get("product_streams") or [])]
    # also list side streams under outputs section as labeled side
    side_lines = []
    for s in flow.get("side_streams") or []:
        line = stream_line(output_tmpl, s).replace("Output stream", "Side stream")
        side_lines.append(line)

    # Optional lines
    optional_lines: list[dict[str, Any]] = []
    # redundancy per equipment
    for tag, eq in eq_by.items():
        red = eq.get("redundancy")
        if red:
            opt = optional_lib.get("redundancy_standby")
            if opt and "redundancy_standby" in (pattern.get("optional_line_ids") or []):
                optional_lines.append(
                    {
                        "id": "redundancy_standby",
                        "condition": "has_redundancy",
                        "text": _safe_format(
                            opt["template"],
                            {"tag": tag, "redundancy": red},
                        ),
                        "ref": tag,
                    }
                )

    # liquid side streams
    for s in flow.get("side_streams") or []:
        if (s.get("phase") or "").lower() != "liquid":
            continue
        opt = optional_lib.get("liquid_side_stream")
        if not opt or "liquid_side_stream" not in (pattern.get("optional_line_ids") or []):
            continue
        dest = s.get("service") or "utility / drain destination"
        optional_lines.append(
            {
                "id": "liquid_side_stream",
                "condition": "has_liquid_side_stream",
                "text": _safe_format(
                    opt["template"],
                    {
                        "side_stream": s.get("stream_id"),
                        "destination": dest,
                    },
                ),
                "ref": s.get("stream_id"),
            }
        )

    # inferred letdown
    if "inferred_letdown" in (pattern.get("optional_line_ids") or []):
        opt = optional_lib.get("inferred_letdown")
        for link in missing.get("inferred_links") or []:
            if not opt:
                break
            optional_lines.append(
                {
                    "id": "inferred_letdown",
                    "condition": "has_inferred_letdown",
                    "text": _safe_format(
                        opt["template"],
                        {
                            "from_stream": (link.get("from_stream") or {}).get("stream_id"),
                            "to_stream": (link.get("to_stream") or {}).get("stream_id"),
                            "delta_P_bar": link.get("delta_P_bar"),
                        },
                    ),
                    "ref": link.get("id"),
                }
            )

    # unknown roles
    if "unknown_equipment_role" in (pattern.get("optional_line_ids") or []):
        opt = optional_lib.get("unknown_equipment_role")
        for r in roles.get("equipment_roles") or []:
            if not r.get("flag_unknown"):
                continue
            if not opt:
                break
            optional_lines.append(
                {
                    "id": "unknown_equipment_role",
                    "condition": "has_unknown_role",
                    "text": _safe_format(opt["template"], {"tag": r.get("tag")}),
                    "ref": r.get("tag"),
                }
            )

    return {
        "schema_version": "system-purpose-filled-sentences-1.0",
        "step": 9,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "pattern_id": pattern_id,
        "system_name": system_name,
        "system_type_confirmed": bool(match.get("confirmed")),
        "overall_purpose": overall,
        "overall_variables": overall_vars,
        "process_summary": " ".join(process_summary_parts),
        "process_summary_sentences": process_sentences,
        "inputs": inputs,
        "outputs": outputs,
        "side_streams": side_lines,
        "optional_lines": optional_lines,
        "templates_used": {
            "overall": pattern.get("overall"),
            "process_summary": ps,
            "optional_line_ids": pattern.get("optional_line_ids"),
        },
        "counts": {
            "process_equipment_sentences": len(process_sentences),
            "major_equipment_in_summary": sum(
                1 for row in process_sentences if row.get("major")
            ),
            "inputs": len(inputs),
            "outputs": len(outputs),
            "side_streams": len(side_lines),
            "optional_lines": len(optional_lines),
        },
    }


def main(argv: Optional[list[str]] = None) -> int:
    here = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description="Step 9: fill sentence templates.")
    parser.add_argument("--templates", type=Path, default=None)
    parser.add_argument("--system-type", type=Path, default=None)
    parser.add_argument("--keywords", type=Path, default=None)
    parser.add_argument("--roles", type=Path, default=None)
    parser.add_argument("--flow", type=Path, default=None)
    parser.add_argument("--deltas", type=Path, default=None)
    parser.add_argument("--joined", type=Path, default=None)
    parser.add_argument("--missing", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args(argv)

    out_dir = here / "outputs"
    from load_config import default_config_arg

    templates_path = (args.templates or default_config_arg("sentence_templates")).resolve()
    system_type_path = (args.system_type or resolve_default(out_dir, "system_type")).resolve()
    keywords_path = args.keywords
    if keywords_path is None:
        try:
            keywords_path = resolve_default(out_dir, "keywords")
        except SystemExit:
            keywords_path = None
    roles_path = (args.roles or resolve_default(out_dir, "refined_roles")).resolve()
    flow_path = (args.flow or resolve_default(out_dir, "flow_order")).resolve()
    deltas_path = (args.deltas or resolve_default(out_dir, "equipment_deltas")).resolve()
    joined_path = (args.joined or resolve_default(out_dir, "joined_system_data")).resolve()
    missing_path = args.missing
    if missing_path is None:
        try:
            missing_path = resolve_default(out_dir, "missing_links")
        except SystemExit:
            missing_path = None

    payload = fill_templates(
        templates_doc=_load(templates_path),
        system_type=_load(system_type_path),
        keywords=_load(keywords_path) if keywords_path and Path(keywords_path).exists() else {},
        roles=_load(roles_path),
        flow=_load(flow_path),
        deltas=_load(deltas_path),
        joined=_load(joined_path),
        missing=_load(missing_path) if missing_path and Path(missing_path).exists() else {},
    )
    payload["sources"] = {
        "templates": str(templates_path),
        "system_type": str(system_type_path),
        "keywords": str(keywords_path) if keywords_path else None,
        "roles": str(roles_path),
        "flow": str(flow_path),
        "deltas": str(deltas_path),
        "joined": str(joined_path),
        "missing": str(missing_path) if missing_path else None,
    }

    stem = joined_path.stem.replace("_joined_system_data", "")
    out_path = (args.out or (out_dir / f"{stem}_filled_sentences.json")).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"Wrote {out_path}")
    print(f"pattern={payload['pattern_id']} system_name={payload['system_name']!r}")
    print(f"overall: {payload['overall_purpose']}")
    print("--- process summary ---")
    print(payload["process_summary"][:500] + ("..." if len(payload["process_summary"]) > 500 else ""))
    print(f"inputs={payload['counts']['inputs']} outputs={payload['counts']['outputs']} "
          f"optional={payload['counts']['optional_lines']}")
    if payload["optional_lines"]:
        print("optional:")
        for line in payload["optional_lines"][:8]:
            print(f"  - {line['text']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

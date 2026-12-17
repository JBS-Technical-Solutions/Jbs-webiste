#!/usr/bin/env python3
"""Step 7 — identify system type via pattern library scoring.

Each pattern has required + optional signals.
Required miss → pattern disqualified (score 0).
Otherwise score = earned_weight / max_weight.
Highest score wins. Below ``match_threshold`` →
\"System type not confirmed\" + generic summary.
"""

from __future__ import annotations

import argparse
import json
import re
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional


def _load(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _norm(text: Any) -> str:
    if text is None:
        return ""
    t = str(text).strip().lower().replace("_", " ").replace("-", " ")
    return re.sub(r"\s+", " ", t)


def _sid(v: Any) -> str:
    return str(v).strip()


def build_signal_context(
    *,
    joined: dict[str, Any],
    flow: dict[str, Any],
    roles: dict[str, Any],
    deltas: dict[str, Any],
    missing: Optional[dict[str, Any]] = None,
    drawing: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    equipment = list(joined.get("equipment") or [])
    names = [_norm(e.get("name")) for e in equipment]
    types = [_norm(e.get("type")) for e in equipment]
    tags = [e.get("tag") for e in equipment]

    role_rows = list(roles.get("equipment_roles") or [])
    canon_types = {_norm(r.get("canonical_type")) for r in role_rows if r.get("canonical_type")}
    role_texts = [_norm(r.get("role")) for r in role_rows]

    delta_rows = list(deltas.get("equipment_deltas") or [])

    # name / service blobs
    name_blob = " | ".join(names)
    type_blob = " | ".join(types)
    service_bits: list[str] = []
    for bucket in ("feed_streams", "product_streams", "side_streams"):
        for s in flow.get(bucket) or []:
            if s.get("service"):
                service_bits.append(_norm(s.get("service")))
    for e in equipment:
        if e.get("notes"):
            service_bits.append(_norm(e.get("notes")))
    service_blob = " | ".join(service_bits)

    drawing = drawing or {}
    drawing_blob = _norm(
        " ".join(
            str(x)
            for x in (
                drawing.get("name"),
                drawing.get("number"),
                drawing.get("plant_name"),
                drawing.get("title"),
            )
            if x
        )
    )
    # also try plant-ish fields from joined source filename
    source_wb = _norm(joined.get("source_workbook") or "")

    # flow order last equipment on main path
    main = None
    for p in flow.get("paths") or []:
        if p.get("name") == "main_process":
            main = p
            break
    if main is None and (flow.get("paths") or []):
        main = flow["paths"][0]
    order_tags = list((main or {}).get("equipment_tags_in_order") or [])
    last_tag = order_tags[-1] if order_tags else None
    last_type = None
    last_canon = None
    if last_tag:
        for e in equipment:
            if e.get("tag") == last_tag:
                last_type = _norm(e.get("type"))
                break
        for r in role_rows:
            if r.get("tag") == last_tag:
                last_canon = _norm(r.get("canonical_type"))
                break

    # pressure trend on main path streams (decreasing overall?)
    stream_by = {
        str(s["stream_id"]): s
        for s in (joined.get("streams") or [])
        if s.get("stream_id") is not None
    }
    main_display = (main or {}).get("display") or flow.get("main_flow_display") or ""
    stream_ids_in_main: list[str] = re.findall(r"\b(\d{2,4})\b", main_display)
    pressures: list[float] = []
    for sid in stream_ids_in_main:
        p = (stream_by.get(sid) or {}).get("pressure_barg")
        try:
            if p is not None:
                pressures.append(float(p))
        except (TypeError, ValueError):
            pass
    pressure_decreasing = False
    if len(pressures) >= 2:
        # net drop from first to last process-ish point
        pressure_decreasing = pressures[-1] < pressures[0] - 0.05

    # compressor path pressure increase
    compressor_raises = False
    for d in delta_rows:
        if _norm(d.get("type")) == "compressor":
            for path in d.get("paths") or []:
                if (path.get("pressure") or {}).get("direction") == "increased":
                    compressor_raises = True

    # phase split in deltas
    phase_split = any(
        (path.get("phase") or {}).get("changed")
        for d in delta_rows
        for path in (d.get("paths") or [])
    )

    liquid_phase = any(
        (s.get("phase") == "liquid")
        for s in (joined.get("streams") or [])
    )

    has_inferred_letdown = bool((missing or {}).get("inferred_links"))

    def has_type(*keys: str) -> bool:
        want = {_norm(k) for k in keys}
        return bool(want & set(types)) or bool(want & canon_types)

    def name_has(keyword: str) -> bool:
        return _norm(keyword) in name_blob

    def service_has(keyword: str) -> bool:
        return _norm(keyword) in service_blob

    def drawing_has(keyword: str) -> bool:
        return _norm(keyword) in drawing_blob or _norm(keyword) in source_wb

    has_ko = has_type("ko_drum", "knockout") or name_has("ko drum") or name_has("knockout")
    has_separator = has_type("separator") or name_has("separator")
    has_vessel = has_type("vessel", "drum") or name_has("vessel") or name_has("drum")
    has_heater = has_type("heater") or name_has("heater")
    has_exchanger = has_type("exchanger") or name_has("heat exchanger")
    has_compressor = has_type("compressor")
    has_pump = has_type("pump")
    has_reactor = has_type("reactor")
    has_filter = has_type("filter")

    heat_recovery = any("heat recovery" in rt for rt in role_texts)
    cooling_exchanger = any(
        ("cool" in rt)
        or ("heats the utility" in rt)
        or (("utility" in rt) and ("heat" in rt))
        for rt in role_texts
    ) or any("cooler" in n for n in names)

    last_is_heater = last_canon == "heater" or last_type == "heater" or (
        last_tag
        and any(
            e.get("tag") == last_tag and "heater" in _norm(e.get("name"))
            for e in equipment
        )
    )

    product_services = " | ".join(
        _norm(s.get("service"))
        for s in (flow.get("product_streams") or [])
        if s.get("service")
    )

    ctx = {
        "equipment_tags": tags,
        "equipment_names": names,
        "equipment_types": types,
        "canonical_types": sorted(canon_types),
        "main_flow_display": main_display,
        "order_tags": order_tags,
        "last_equipment_tag": last_tag,
        "pressures_along_main": pressures,
        "signals": {
            "pressure_trend_decreasing": pressure_decreasing,
            "pressure_trend_increasing_on_compressor_path": compressor_raises,
            "has_ko_drum": has_ko,
            "has_separator_or_ko_drum": has_ko or has_separator,
            "has_vessel_or_ko_drum": has_vessel or has_ko,
            "has_heater": has_heater,
            "last_equipment_is_heater": last_is_heater,
            "has_exchanger": has_exchanger,
            "has_compressor": has_compressor,
            "has_pump": has_pump,
            "has_reactor": has_reactor,
            "has_filter": has_filter,
            "has_heat_recovery_exchanger": heat_recovery,
            "has_cooler_or_cooling_exchanger": cooling_exchanger,
            "phase_split_observed": phase_split,
            "liquid_phase_present": liquid_phase,
            "has_inferred_letdown": has_inferred_letdown,
            "name_blob": name_blob,
            "service_blob": service_blob,
            "drawing_blob": drawing_blob,
            "product_services": product_services,
        },
        "helpers": {
            "name_has": name_has,
            "service_has": service_has,
            "drawing_has": drawing_has,
        },
    }
    return ctx


def eval_signal(spec: str, ctx: dict[str, Any]) -> tuple[bool, str]:
    """Return (hit, detail)."""
    signals = ctx["signals"]
    helpers = ctx["helpers"]

    if spec.startswith("name_keyword:"):
        kw = spec.split(":", 1)[1]
        hit = helpers["name_has"](kw)
        return hit, f"name_keyword:{kw}={'yes' if hit else 'no'}"

    if spec.startswith("service_keyword:"):
        kw = spec.split(":", 1)[1]
        hit = helpers["service_has"](kw)
        return hit, f"service_keyword:{kw}={'yes' if hit else 'no'}"

    if spec.startswith("drawing_keyword:"):
        kw = spec.split(":", 1)[1]
        hit = helpers["drawing_has"](kw)
        return hit, f"drawing_keyword:{kw}={'yes' if hit else 'no'}"

    if spec.startswith("product_service_keyword:"):
        kw = _norm(spec.split(":", 1)[1])
        hit = kw in _norm(signals.get("product_services"))
        return hit, f"product_service_keyword:{kw}={'yes' if hit else 'no'}"

    if spec in signals:
        hit = bool(signals[spec])
        return hit, f"{spec}={'yes' if hit else 'no'}"

    return False, f"unknown_signal:{spec}"


def keyword_bonus_capacity(dictionary: Optional[dict[str, Any]]) -> dict[str, float]:
    """Max possible keyword bonus per pattern from the dictionary."""
    caps: dict[str, float] = defaultdict(float)
    if not dictionary:
        return caps
    for entry in dictionary.get("entries") or []:
        for pid, w in (entry.get("pattern_bonuses") or {}).items():
            try:
                caps[str(pid)] += float(w)
            except (TypeError, ValueError):
                continue
    return caps


def score_pattern(
    pattern: dict[str, Any],
    ctx: dict[str, Any],
    *,
    keyword_bonus: float = 0.0,
    keyword_bonus_cap: float = 0.0,
) -> dict[str, Any]:
    required = list(pattern.get("required") or [])
    optional = list(pattern.get("optional") or [])

    req_hits: list[dict[str, Any]] = []
    opt_hits: list[dict[str, Any]] = []
    required_ok = True
    earned = 0.0
    maximum = 0.0

    for item in required:
        sig = item["signal"]
        w = float(item.get("weight") or 1.0)
        maximum += w
        hit, detail = eval_signal(sig, ctx)
        req_hits.append(
            {
                "signal": sig,
                "weight": w,
                "hit": hit,
                "detail": detail,
                "note": item.get("note"),
                "required": True,
            }
        )
        if hit:
            earned += w
        else:
            required_ok = False

    for item in optional:
        sig = item["signal"]
        w = float(item.get("weight") or 1.0)
        maximum += w
        hit, detail = eval_signal(sig, ctx)
        opt_hits.append(
            {
                "signal": sig,
                "weight": w,
                "hit": hit,
                "detail": detail,
                "note": item.get("note"),
                "required": False,
            }
        )
        if hit:
            earned += w

    # Step 8 keyword bonuses (optional capacity from dictionary; clip earned)
    kcap = max(0.0, float(keyword_bonus_cap or 0.0))
    kb_raw = max(0.0, float(keyword_bonus or 0.0))
    kb = min(kb_raw, kcap) if kcap > 0 else kb_raw
    earned_with_kw = earned + kb
    maximum_with_kw = maximum + kcap

    if not required_ok:
        score = 0.0
        status = "disqualified_missing_required"
    elif maximum_with_kw <= 0:
        score = 0.0
        status = "no_signals"
    else:
        score = earned_with_kw / maximum_with_kw
        status = "scored"

    return {
        "pattern_id": pattern.get("id"),
        "pattern_name": pattern.get("name"),
        "generic_summary": pattern.get("generic_summary"),
        "is_fallback_only": bool(pattern.get("is_fallback_only")),
        "required_ok": required_ok,
        "status": status,
        "earned_weight": earned_with_kw,
        "max_weight": maximum_with_kw,
        "structural_earned": earned,
        "structural_max": maximum,
        "keyword_bonus": kb,
        "keyword_bonus_cap": kcap,
        "score": score,
        "required_signals": req_hits,
        "optional_signals": opt_hits,
    }


def match_system_type(
    library: dict[str, Any],
    ctx: dict[str, Any],
    *,
    keywords: Optional[dict[str, Any]] = None,
    dictionary: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    threshold = float(library.get("match_threshold") or 0.55)
    bonus_weights = (keywords or {}).get("pattern_bonus_weights") or {}
    caps = keyword_bonus_capacity(dictionary)

    scored = []
    for p in library.get("patterns") or []:
        if p.get("is_fallback_only"):
            continue
        pid = str(p.get("id"))
        scored.append(
            score_pattern(
                p,
                ctx,
                keyword_bonus=float(bonus_weights.get(pid) or 0.0),
                keyword_bonus_cap=float(caps.get(pid) or 0.0),
            )
        )
    scored.sort(key=lambda r: (r["score"], r["earned_weight"]), reverse=True)

    winner = scored[0] if scored else None
    confirmed = bool(winner and winner["score"] >= threshold and winner["required_ok"])

    fallback = None
    for p in library.get("patterns") or []:
        if p.get("is_fallback_only"):
            fallback = p
            break

    suggested_name = (keywords or {}).get("suggested_system_display_name")
    messages = library.get("messages") or {}

    if confirmed and winner:
        display = suggested_name or winner["pattern_name"]
        msg_tmpl = messages.get("confirmed") or "System type: {display}"
        result = {
            "confirmed": True,
            "message": msg_tmpl.format(display=display),
            "system_type_id": winner["pattern_id"],
            "system_type_name": winner["pattern_name"],
            "system_display_name": display,
            "score": winner["score"],
            "summary": winner["generic_summary"],
            "winner": winner,
            "keyword_suggested_name": suggested_name,
        }
    else:
        best = winner
        summary = (fallback or {}).get("generic_summary") or messages.get(
            "unconfirmed_summary_fallback"
        ) or (
            "General process system; specialized type could not be confirmed from signals."
        )
        result = {
            "confirmed": False,
            "message": messages.get("unconfirmed") or "System type not confirmed",
            "system_type_id": None,
            "system_type_name": None,
            "system_display_name": suggested_name,
            "score": best["score"] if best else 0.0,
            "summary": summary,
            "best_candidate": best,
            "winner": None,
            "threshold": threshold,
            "keyword_suggested_name": suggested_name,
        }

    result["threshold"] = threshold
    result["all_scores"] = [
        {
            "pattern_id": s["pattern_id"],
            "pattern_name": s["pattern_name"],
            "score": s["score"],
            "status": s["status"],
            "earned_weight": s["earned_weight"],
            "max_weight": s["max_weight"],
            "keyword_bonus": s.get("keyword_bonus"),
            "required_ok": s["required_ok"],
        }
        for s in scored
    ]
    return result


def read_drawing_meta(excel_path: Optional[Path]) -> dict[str, Any]:
    if not excel_path or not excel_path.exists():
        return {}
    try:
        from openpyxl import load_workbook

        wb = load_workbook(excel_path, data_only=True)
        if "KG Summary" not in wb.sheetnames:
            return {}
        ws = wb["KG Summary"]
        meta: dict[str, Any] = {}
        for row in ws.iter_rows(min_row=2, values_only=True):
            if not row or row[0] is None:
                continue
            meta[str(row[0]).strip()] = row[1] if len(row) > 1 else None
        return {
            "name": meta.get("title") or meta.get("plant_name"),
            "number": meta.get("drawing_number"),
            "plant_name": meta.get("plant_name"),
            "title": meta.get("title"),
        }
    except Exception:  # noqa: BLE001
        return {}


def resolve_default(out_dir: Path, suffix: str) -> Path:
    cands = sorted(out_dir.glob(f"*_{suffix}.json"))
    if not cands:
        raise SystemExit(f"Missing *_{suffix}.json in {out_dir}")
    return cands[-1]


def main(argv: Optional[list[str]] = None) -> int:
    here = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description="Step 7: match system type pattern.")
    parser.add_argument("--joined", type=Path, default=None)
    parser.add_argument("--flow", type=Path, default=None)
    parser.add_argument("--roles", type=Path, default=None, help="Step 6 refined roles JSON")
    parser.add_argument("--deltas", type=Path, default=None)
    parser.add_argument("--missing", type=Path, default=None)
    parser.add_argument("--library", type=Path, default=None)
    parser.add_argument(
        "--keywords",
        type=Path,
        default=None,
        help="Step 8 keywords JSON (bonus scores + suggested system name)",
    )
    parser.add_argument(
        "--dictionary",
        type=Path,
        default=None,
        help="Keyword dictionary (for bonus capacity). Default: keyword_dictionary.json",
    )
    parser.add_argument("--excel", type=Path, default=None, help="Optional workbook for drawing name")
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args(argv)

    out_dir = here / "outputs"
    joined_path = (args.joined or resolve_default(out_dir, "joined_system_data")).resolve()
    flow_path = (args.flow or resolve_default(out_dir, "flow_order")).resolve()
    roles_path = (args.roles or resolve_default(out_dir, "refined_roles")).resolve()
    deltas_path = (args.deltas or resolve_default(out_dir, "equipment_deltas")).resolve()
    missing_path = args.missing
    if missing_path is None:
        try:
            missing_path = resolve_default(out_dir, "missing_links")
        except SystemExit:
            missing_path = None
    else:
        missing_path = missing_path.resolve()

    from load_config import default_config_arg

    library_path = (args.library or default_config_arg("system_pattern_library")).resolve()
    dict_path = (args.dictionary or default_config_arg("keyword_dictionary")).resolve()

    keywords_path = args.keywords
    if keywords_path is None:
        try:
            keywords_path = resolve_default(out_dir, "keywords")
        except SystemExit:
            keywords_path = None
    else:
        keywords_path = keywords_path.resolve()
        if not str(keywords_path):
            keywords_path = None

    joined = _load(joined_path)
    flow = _load(flow_path)
    roles = _load(roles_path)
    deltas = _load(deltas_path)
    missing = _load(missing_path) if missing_path and Path(missing_path).exists() else {}
    library = _load(library_path)
    dictionary = _load(dict_path) if dict_path.exists() else {}
    keywords = (
        _load(keywords_path)
        if keywords_path and Path(keywords_path).exists()
        else {}
    )

    excel = args.excel
    if excel is not None and not str(excel).strip():
        excel = None
    if excel is None and joined.get("source_workbook"):
        excel = Path(joined["source_workbook"])
    drawing = read_drawing_meta(Path(excel) if excel else None)

    ctx = build_signal_context(
        joined=joined,
        flow=flow,
        roles=roles,
        deltas=deltas,
        missing=missing,
        drawing=drawing,
    )
    match = match_system_type(
        library,
        ctx,
        keywords=keywords or None,
        dictionary=dictionary or None,
    )

    # strip helpers from exported context
    export_ctx = {
        "equipment_tags": ctx["equipment_tags"],
        "equipment_names": ctx["equipment_names"],
        "equipment_types": ctx["equipment_types"],
        "canonical_types": ctx["canonical_types"],
        "main_flow_display": ctx["main_flow_display"],
        "order_tags": ctx["order_tags"],
        "last_equipment_tag": ctx["last_equipment_tag"],
        "pressures_along_main": ctx["pressures_along_main"],
        "signals": {k: v for k, v in ctx["signals"].items() if k not in {"name_blob", "service_blob", "drawing_blob"}},
        "name_blob": ctx["signals"]["name_blob"],
        "service_blob": ctx["signals"]["service_blob"],
        "drawing_blob": ctx["signals"]["drawing_blob"],
    }

    payload = {
        "schema_version": "system-purpose-system-type-1.0",
        "step": 7,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "method": "pattern_library_scoring",
        "drawing": drawing,
        "match": match,
        "signal_context": export_ctx,
        "sources": {
            "joined": str(joined_path),
            "flow": str(flow_path),
            "roles": str(roles_path),
            "deltas": str(deltas_path),
            "missing": str(missing_path) if missing_path else None,
            "library": str(library_path),
            "keywords": str(keywords_path) if keywords_path else None,
            "dictionary": str(dict_path) if dict_path.exists() else None,
        },
    }

    stem = joined_path.stem.replace("_joined_system_data", "")
    out_path = (args.out or (out_dir / f"{stem}_system_type.json")).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"Wrote {out_path}")
    print(f"result: {match['message']}")
    if match.get("confirmed"):
        print(
            f"  type={match['system_type_name']} "
            f"display={match.get('system_display_name')!r} "
            f"score={match['score']:.3f}"
        )
        print(f"  summary={match['summary']}")
    else:
        cand = match.get("best_candidate") or {}
        print(
            f"  best_candidate={cand.get('pattern_name')} "
            f"score={cand.get('score', 0):.3f} (threshold={match['threshold']})"
        )
        print(f"  generic_summary={match['summary']}")
        if match.get("system_display_name"):
            print(f"  keyword_suggested_name={match.get('system_display_name')!r}")
    print("scores:")
    for s in match.get("all_scores") or []:
        print(
            f"  {s['pattern_id']}: {s['score']:.3f} "
            f"[{s['status']}] earned={s['earned_weight']}/{s['max_weight']} "
            f"kw_bonus={s.get('keyword_bonus')}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

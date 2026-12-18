#!/usr/bin/env python3
"""Run System Purpose Steps 1–13 against an Equipment List workbook.

Safe for pipeline integration:
  - Controlled by ``enabled`` / env ``PFD2EL_SYSTEM_PURPOSE_SHEET`` (default on).
  - Any failure is caught; Equip List / other sheets remain as-is.
"""

from __future__ import annotations

import argparse
import os
import sys
import traceback
from pathlib import Path
from typing import Any, Optional

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))


def system_purpose_enabled(flag: Optional[bool] = None) -> bool:
    if flag is not None:
        return bool(flag)
    env = (os.environ.get("PFD2EL_SYSTEM_PURPOSE_SHEET") or "1").strip().lower()
    return env not in {"0", "false", "no", "off"}


def run_system_purpose_pipeline(
    excel_path: Path,
    *,
    enabled: Optional[bool] = None,
    artifacts_dir: Optional[Path] = None,
) -> dict[str, Any]:
    """Execute gather→…→validation→System Purpose sheet. Never raises to caller."""
    result: dict[str, Any] = {
        "enabled": system_purpose_enabled(enabled),
        "ok": False,
        "excel": str(excel_path),
        "steps_ok": [],
        "error": None,
    }
    if not result["enabled"]:
        result["skipped"] = True
        result["ok"] = True
        return result

    excel_path = Path(excel_path)
    if not excel_path.exists():
        result["error"] = f"Excel not found: {excel_path}"
        return result

    out_dir = Path(artifacts_dir or (HERE / "outputs"))
    out_dir.mkdir(parents=True, exist_ok=True)

    try:
        from gather_system_data import gather_from_workbook, default_output_path
        from derive_flow_order import derive_flow_order
        from infer_missing_links import find_missing_links
        from calculate_equipment_deltas import calculate_equipment_deltas
        from refine_equipment_roles import refine_roles
        from match_system_pattern import (
            build_signal_context,
            match_system_type,
            read_drawing_meta,
        )
        from extract_keywords import extract_keywords, read_drawing_meta as kw_drawing
        from compose_process_summary import compose_engineer_process_summary
        from compose_per_pfd_summaries import compose_per_pfd_process_summaries
        from fill_sentence_templates import fill_templates
        from calculate_sentence_numbers import (
            compute_numbers,
            build_number_sentences,
            inject_into_sentences,
            load_mmscfd_from_excel,
            load_mmscfd_from_hmb,
            find_hmb_near_excel,
        )
        from compute_confidence import compute_confidence, read_kg_equipment_confidence
        from validate_output import validate
        from write_system_purpose_sheet import (
            build_sheet_payload,
            write_system_purpose_sheet,
        )
        from build_area_purpose_summaries import (
            build_area_purpose_summaries,
            build_facility_purpose_summary,
        )
        import json

        # Step 1
        joined = gather_from_workbook(excel_path)
        joined_path = default_output_path(excel_path, out_dir)
        joined_path.write_text(json.dumps(joined, indent=2, ensure_ascii=False), encoding="utf-8")
        result["steps_ok"].append("1_gather")

        # Step 2
        flow = derive_flow_order(joined)
        flow_path = out_dir / f"{joined_path.stem.replace('_joined_system_data', '')}_flow_order.json"
        flow_path.write_text(json.dumps(flow, indent=2, ensure_ascii=False), encoding="utf-8")
        result["steps_ok"].append("2_flow_order")

        # Step 3
        missing = find_missing_links(joined)
        miss_path = out_dir / f"{joined_path.stem.replace('_joined_system_data', '')}_missing_links.json"
        miss_path.write_text(json.dumps(missing, indent=2, ensure_ascii=False), encoding="utf-8")
        result["steps_ok"].append("3_missing_links")

        # Step 4
        deltas = calculate_equipment_deltas(joined)
        deltas_path = out_dir / f"{joined_path.stem.replace('_joined_system_data', '')}_equipment_deltas.json"
        deltas_path.write_text(json.dumps(deltas, indent=2, ensure_ascii=False), encoding="utf-8")
        result["steps_ok"].append("4_deltas")

        from load_config import load_config, config_versions

        # Step 6 refined roles (type+delta rules) — skip old step5-only base roles
        rules_doc = load_config("equipment_role_rules")
        roles = refine_roles(deltas, flow, joined, rules_doc)
        roles_path = out_dir / f"{joined_path.stem.replace('_joined_system_data', '')}_refined_roles.json"
        roles_path.write_text(json.dumps(roles, indent=2, ensure_ascii=False), encoding="utf-8")
        result["steps_ok"].append("6_refined_roles")

        # Step 8 keywords (before pattern rematch bonuses)
        dictionary = load_config("keyword_dictionary")
        drawing = kw_drawing(excel_path)
        keywords = extract_keywords(joined, dictionary, drawing)
        kw_path = out_dir / f"{joined_path.stem.replace('_joined_system_data', '')}_keywords.json"
        kw_path.write_text(json.dumps(keywords, indent=2, ensure_ascii=False), encoding="utf-8")
        result["steps_ok"].append("8_keywords")

        # Step 7 system type (+ keyword bonuses)
        library = load_config("system_pattern_library")
        ctx = build_signal_context(
            joined=joined,
            flow=flow,
            roles=roles,
            deltas=deltas,
            missing=missing,
            drawing=drawing or read_drawing_meta(excel_path),
        )
        match = match_system_type(
            library, ctx, keywords=keywords, dictionary=dictionary
        )
        system_type = {
            "schema_version": "system-purpose-system-type-1.0",
            "step": 7,
            "drawing": drawing,
            "match": match,
            "config_versions": config_versions(),
            "signal_context": {
                "main_flow_display": ctx.get("main_flow_display"),
                "order_tags": ctx.get("order_tags"),
            },
        }
        st_path = out_dir / f"{joined_path.stem.replace('_joined_system_data', '')}_system_type.json"
        st_path.write_text(json.dumps(system_type, indent=2, ensure_ascii=False), encoding="utf-8")
        result["steps_ok"].append("7_system_type")

        # Step 9 sentences
        templates = load_config("sentence_templates")
        filled = fill_templates(
            templates_doc=templates,
            system_type=system_type,
            keywords=keywords,
            roles=roles,
            flow=flow,
            deltas=deltas,
            joined=joined,
            missing=missing,
        )
        # One Process Summary per PFD page (Layout A). Keep a single-string
        # process_summary for validators / fallbacks = first PFD only (not a merge).
        per_pfd = compose_per_pfd_process_summaries(
            excel_path=excel_path,
            joined=joined,
            roles=roles,
            system_name=filled.get("system_name"),
        )
        if not per_pfd:
            narrative = compose_engineer_process_summary(
                excel_path=excel_path,
                flow=flow,
                joined=joined,
                roles=roles,
                system_name=filled.get("system_name"),
            )
            per_pfd = [
                {
                    "label": filled.get("system_name") or "Process",
                    "process_summary": narrative.get("process_summary") or "",
                    "major_tags": narrative.get("major_tags") or [],
                    "method": narrative.get("method"),
                }
            ]
        filled["process_summary_by_pfd"] = per_pfd
        first = per_pfd[0] if per_pfd else {}
        filled["process_summary"] = first.get("process_summary") or filled.get(
            "process_summary"
        )
        filled["process_summary_sentences"] = filled.get("process_summary_sentences") or []
        filled["process_summary_segments"] = [
            {"text": first.get("process_summary") or "", "tag": None}
        ]
        filled["process_summary_method"] = first.get("method") or "layman_process_narrative"
        filled["process_summary_major_tags"] = first.get("major_tags") or []
        counts = dict(filled.get("counts") or {})
        counts["major_equipment_in_summary"] = len(
            filled.get("process_summary_major_tags") or []
        )
        counts["pfd_process_summaries"] = len(per_pfd)
        filled["counts"] = counts
        filled_path = out_dir / f"{joined_path.stem.replace('_joined_system_data', '')}_filled_sentences.json"
        filled_path.write_text(json.dumps(filled, indent=2, ensure_ascii=False), encoding="utf-8")
        result["steps_ok"].append("9_sentences")

        # Step 10 numbers
        mmscfd = {}
        mmscfd.update(load_mmscfd_from_hmb(find_hmb_near_excel(excel_path)))
        mmscfd.update(load_mmscfd_from_excel(excel_path))
        numbers = compute_numbers(flow=flow, joined=joined, mmscfd_map=mmscfd)
        number_templates = load_config("number_sentence_templates")
        number_sentences = build_number_sentences(numbers, templates_doc=number_templates)
        with_nums = inject_into_sentences(
            filled, number_sentences, numbers, templates_doc=number_templates
        )
        nums_path = out_dir / f"{joined_path.stem.replace('_joined_system_data', '')}_sentences_with_numbers.json"
        nums_path.write_text(json.dumps(with_nums, indent=2, ensure_ascii=False), encoding="utf-8")
        result["steps_ok"].append("10_numbers")

        # Step 11 confidence
        kg_conf = read_kg_equipment_confidence(excel_path)
        confidence = compute_confidence(
            system_type=system_type,
            roles=roles,
            missing=missing,
            kg_conf=kg_conf,
            rules_doc=load_config("confidence_rules"),
        )
        conf_path = out_dir / f"{joined_path.stem.replace('_joined_system_data', '')}_confidence.json"
        conf_path.write_text(json.dumps(confidence, indent=2, ensure_ascii=False), encoding="utf-8")
        result["steps_ok"].append("11_confidence")

        # Step 12 validation
        prior = list(roles.get("assumptions") or [])
        for name in (numbers.get("unavailable") or []):
            prior.append(f"Calculated number unavailable: {name}.")
        validation = validate(
            sentences=with_nums,
            roles=roles,
            joined=joined,
            prior_assumptions=prior,
            rules_doc=load_config("validation_rules"),
        )
        validation["sheet_ready"] = {
            "overall_purpose": with_nums.get("overall_purpose"),
            "process_summary": with_nums.get("process_summary"),
            "process_summary_segments": with_nums.get("process_summary_segments") or [],
            "process_summary_by_pfd": with_nums.get("process_summary_by_pfd") or [],
            "inputs": with_nums.get("inputs"),
            "outputs": with_nums.get("outputs"),
            "side_streams": with_nums.get("side_streams"),
            "optional_lines": with_nums.get("optional_lines"),
            "calculated_number_sentences": with_nums.get("calculated_number_sentences"),
            "confidence": {
                "level": confidence.get("level"),
                "score": confidence.get("score"),
                "rationale": confidence.get("rationale"),
            },
            "Assumptions": validation.get("Assumptions") or [],
            "system_name": with_nums.get("system_name")
            or (match.get("system_display_name") if isinstance(match, dict) else None),
        }
        val_path = out_dir / f"{joined_path.stem.replace('_joined_system_data', '')}_validation.json"
        val_path.write_text(json.dumps(validation, indent=2, ensure_ascii=False), encoding="utf-8")
        result["steps_ok"].append("12_validation")

        # Step 13 sheet — Area Purpose = sequenced combine of that area's PFD Process Summaries
        area_summaries = build_area_purpose_summaries(
            excel_path,
            process_summaries_by_pfd=list(
                with_nums.get("process_summary_by_pfd")
                or filled.get("process_summary_by_pfd")
                or per_pfd
                or []
            ),
            joined=joined,
        )
        facility_purpose = build_facility_purpose_summary(area_summaries)
        payload = build_sheet_payload(
            validation=validation,
            sentences=with_nums,
            roles=roles,
            confidence=confidence,
            system_type=system_type,
            area_purpose_summaries=area_summaries,
            facility_purpose=facility_purpose,
        )
        write_system_purpose_sheet(excel_path, payload)
        result["steps_ok"].append("13_sheet")
        if area_summaries:
            result["area_columns"] = [a.get("area") for a in area_summaries]
        if facility_purpose:
            result["facility_purpose_chars"] = len(facility_purpose)
        result["ok"] = True
        result["sheet"] = "System Purpose"
        return result

    except Exception as exc:  # noqa: BLE001
        result["error"] = f"{type(exc).__name__}: {exc}"
        result["traceback"] = traceback.format_exc()
        result["ok"] = False
        return result


def append_system_purpose_sheet_safe(
    excel_path: Path,
    *,
    enabled: Optional[bool] = None,
) -> dict[str, Any]:
    """Pipeline hook: run full system-purpose flow; never raise."""
    return run_system_purpose_pipeline(excel_path, enabled=enabled)


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Run System Purpose Steps 1–13.")
    parser.add_argument("--excel", type=Path, required=True)
    parser.add_argument("--artifacts-dir", type=Path, default=None)
    parser.add_argument(
        "--off",
        action="store_true",
        help="Disable (same as PFD2EL_SYSTEM_PURPOSE_SHEET=0)",
    )
    args = parser.parse_args(argv)
    result = run_system_purpose_pipeline(
        args.excel,
        enabled=False if args.off else True,
        artifacts_dir=args.artifacts_dir,
    )
    print(json_dumps := __import__("json").dumps(
        {k: v for k, v in result.items() if k != "traceback"},
        indent=2,
        ensure_ascii=False,
    ))
    if result.get("traceback"):
        print(result["traceback"], file=sys.stderr)
    # Always 0 so equipment-list pipeline is not failed by this optional step
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

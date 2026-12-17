#!/usr/bin/env python3
"""Step 12 — validate system-purpose output before sheet write.

Checks:
  1. Har equipment ka role bhara hai
  2. Koi placeholder {...} bina bhare nahi
  3. Sentence ke tags input me maujood hain
  4. Numbers asli data se match karte hain
  5. Koi section khaali nahi

Fail → Assumptions me likho; program mat roko (exit 0).
"""

from __future__ import annotations

import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

PLACEHOLDER_RE = re.compile(r"\{[^{}]+\}")
# Equipment-like tags: C-20501, E-20101A/B/C/D/E/F, R-20201A/B, F-20402A/B
TAG_RE = re.compile(
    r"\b([A-Z]{1,3}-\d{2,6}(?:[A-Z](?:/[A-Z])*)?)\b"
)
# Numbers that look intentional (avoid years etc. lightly)
NUM_RE = re.compile(
    r"(?<![A-Za-z])(-?\d+(?:\.\d+)?)(?:\s*(?:barg|bar|°C|C|MMSCFD|kg/h|kg/hr))?",
    re.I,
)


def _load(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _f(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def resolve_default(out_dir: Path, suffix: str) -> Optional[Path]:
    cands = sorted(out_dir.glob(f"*_{suffix}.json"))
    return cands[-1] if cands else None


def collect_text_blobs(sentences: dict[str, Any]) -> list[tuple[str, str]]:
    blobs: list[tuple[str, str]] = []

    def add(section: str, value: Any) -> None:
        if value is None:
            return
        if isinstance(value, str):
            blobs.append((section, value))
        elif isinstance(value, list):
            for i, item in enumerate(value):
                if isinstance(item, str):
                    blobs.append((f"{section}[{i}]", item))
                elif isinstance(item, dict):
                    for k, v in item.items():
                        if isinstance(v, str):
                            blobs.append((f"{section}[{i}].{k}", v))

    add("overall_purpose", sentences.get("overall_purpose"))
    add("process_summary", sentences.get("process_summary"))
    add("inputs", sentences.get("inputs"))
    add("outputs", sentences.get("outputs"))
    add("side_streams", sentences.get("side_streams"))
    add("optional_lines", [x.get("text") if isinstance(x, dict) else x for x in (sentences.get("optional_lines") or [])])
    add("calculated_number_sentences", sentences.get("calculated_number_sentences"))
    for i, block in enumerate(sentences.get("process_summary_sentences") or []):
        if not isinstance(block, dict):
            continue
        for k in ("arrival", "role_sentence", "outcome_sentence"):
            if block.get(k):
                blobs.append((f"process_summary_sentences[{i}].{k}", str(block[k])))
    return blobs


def check_roles(
    roles: dict[str, Any],
    joined: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[str]]:
    findings: list[dict[str, Any]] = []
    assumptions: list[str] = []
    role_by = {r.get("tag"): r for r in (roles.get("equipment_roles") or []) if r.get("tag")}
    tags = [e.get("tag") for e in (joined.get("equipment") or []) if e.get("tag")]

    for tag in tags:
        row = role_by.get(tag)
        if row is None:
            msg = f"Validation: equipment {tag} has no role in Step 6 output."
            findings.append({"check": "role_filled", "ok": False, "tag": tag, "message": msg})
            assumptions.append(msg)
            continue
        role = (row.get("role") or "").strip()
        if not role:
            msg = f"Validation: equipment {tag} has an empty role."
            findings.append({"check": "role_filled", "ok": False, "tag": tag, "message": msg})
            assumptions.append(msg)
        else:
            findings.append(
                {
                    "check": "role_filled",
                    "ok": True,
                    "tag": tag,
                    "role": role,
                    "flag_unknown": bool(row.get("flag_unknown")),
                }
            )
            if row.get("flag_unknown"):
                assumptions.append(
                    f"Validation note: {tag} role is 'unknown' (filled, but not specific)."
                )

    # roles without joined equipment
    for tag, row in role_by.items():
        if tag not in tags:
            msg = f"Validation: role tag {tag} is not in the joined equipment list."
            findings.append({"check": "role_tag_in_input", "ok": False, "tag": tag, "message": msg})
            assumptions.append(msg)

    return findings, assumptions


def check_placeholders(blobs: list[tuple[str, str]]) -> tuple[list[dict[str, Any]], list[str]]:
    findings: list[dict[str, Any]] = []
    assumptions: list[str] = []
    for section, text in blobs:
        hits = PLACEHOLDER_RE.findall(text or "")
        if hits:
            msg = (
                f"Validation: section '{section}' still has unfilled "
                f"placeholder(s) {hits}."
            )
            findings.append(
                {"check": "no_placeholders", "ok": False, "section": section, "placeholders": hits, "message": msg}
            )
            assumptions.append(msg)
        else:
            findings.append({"check": "no_placeholders", "ok": True, "section": section})
    return findings, assumptions


def _tag_allowed(tag: str, allowed_upper: set[str]) -> bool:
    """Exact match, or truncated form of a listed tag (E-20101 ⊂ E-20101A/B/...)."""
    t = tag.upper()
    if t in allowed_upper:
        return True
    # service text often shortens parallel tags
    for a in allowed_upper:
        if a == t or a.startswith(t) or t.startswith(a.split("/")[0]):
            # require same equipment letter+system stem, e.g. E-20101
            stem = re.match(r"^([A-Z]{1,3}-\d+)", t)
            astem = re.match(r"^([A-Z]{1,3}-\d+)", a)
            if stem and astem and stem.group(1) == astem.group(1):
                return True
    return False


def check_tags_in_sentences(
    blobs: list[tuple[str, str]],
    allowed_tags: set[str],
) -> tuple[list[dict[str, Any]], list[str]]:
    findings: list[dict[str, Any]] = []
    assumptions: list[str] = []
    # normalize allowed
    allowed_upper = {t.upper() for t in allowed_tags}
    found_tags: set[str] = set()
    for section, text in blobs:
        for m in TAG_RE.finditer(text or ""):
            tag = m.group(1)
            found_tags.add(tag)
            if not _tag_allowed(tag, allowed_upper):
                msg = (
                    f"Validation: tag {tag} in section '{section}' was not found "
                    f"in the input equipment list."
                )
                findings.append(
                    {
                        "check": "tags_exist_in_input",
                        "ok": False,
                        "section": section,
                        "tag": tag,
                        "message": msg,
                    }
                )
                assumptions.append(msg)
            else:
                findings.append(
                    {
                        "check": "tags_exist_in_input",
                        "ok": True,
                        "section": section,
                        "tag": tag,
                    }
                )
    findings.append(
        {
            "check": "tags_scanned",
            "ok": True,
            "tags_found_in_sentences": sorted(found_tags),
            "allowed_tags": sorted(allowed_tags),
        }
    )
    return findings, assumptions


def _near(a: float, b: float, tol: float = 1e-6) -> bool:
    return abs(a - b) <= max(tol, abs(b) * 1e-9)


def check_numbers_match(
    sentences: dict[str, Any],
    joined: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[str]]:
    findings: list[dict[str, Any]] = []
    assumptions: list[str] = []
    numbers = sentences.get("calculated_numbers") or {}
    allowed: set[float] = set()

    def add_num(v: Any) -> None:
        fv = _f(v)
        if fv is not None:
            allowed.add(fv)

    for key in (
        "total_pressure_drop_bar",
        "pressure_in_barg",
        "pressure_out_barg",
        "total_temperature_rise_C",
        "temperature_in_C",
        "temperature_out_C",
        "gas_flow_mmscfd",
        "liquid_separated_kg_hr",
    ):
        add_num(numbers.get(key))

    for s in joined.get("streams") or []:
        add_num(s.get("temperature_C"))
        add_num(s.get("pressure_barg"))
        add_num(s.get("mass_flow_kg_hr"))
        add_num(s.get("std_gas_flow_mmscfd"))
        add_num(s.get("vapour_fraction"))

    # also path stream ids as ints for context (not required as float match)
    text_blobs = collect_text_blobs(sentences)
    # Focus on calculated_number_sentences + overall (where Step 10 injects)
    focus = [
        (sec, txt)
        for sec, txt in text_blobs
        if sec.startswith("calculated_number_sentences")
        or sec == "overall_purpose"
    ]

    for section, text in focus:
        # Extract numbers that appear with units / key phrases
        for m in re.finditer(
            r"(-?\d+(?:\.\d+)?)\s*(barg|bar|°C|MMSCFD|kg/h|kg/hr)",
            text or "",
            flags=re.I,
        ):
            val = _f(m.group(1))
            if val is None:
                continue
            ok = any(_near(val, a) for a in allowed)
            if not ok:
                msg = (
                    f"Validation: section '{section}' number {val} {m.group(2)} "
                    f"does not match calculated/source data."
                )
                findings.append(
                    {
                        "check": "numbers_match_source",
                        "ok": False,
                        "section": section,
                        "value": val,
                        "unit": m.group(2),
                        "message": msg,
                    }
                )
                assumptions.append(msg)
            else:
                findings.append(
                    {
                        "check": "numbers_match_source",
                        "ok": True,
                        "section": section,
                        "value": val,
                        "unit": m.group(2),
                    }
                )

    # Cross-check key calculated fields against first/last streams if present
    streams = {
        str(s.get("stream_id")): s
        for s in (joined.get("streams") or [])
        if s.get("stream_id") is not None
    }
    first = numbers.get("first_stream")
    last = numbers.get("last_stream")
    if first and last and first in streams and last in streams:
        pin = _f(streams[first].get("pressure_barg"))
        pout = _f(streams[last].get("pressure_barg"))
        tin = _f(streams[first].get("temperature_C"))
        tout = _f(streams[last].get("temperature_C"))
        dP = numbers.get("total_pressure_drop_bar")
        dT = numbers.get("total_temperature_rise_C")
        if pin is not None and pout is not None and dP is not None:
            expected = pin - pout
            if not _near(float(dP), expected, tol=1e-9):
                msg = (
                    f"Validation: total_pressure_drop_bar {dP} != "
                    f"{first}−{last} pressures ({pin}-{pout}={expected})."
                )
                findings.append({"check": "numbers_match_source", "ok": False, "message": msg})
                assumptions.append(msg)
            else:
                findings.append({"check": "numbers_match_source", "ok": True, "field": "total_pressure_drop_bar"})
        if tin is not None and tout is not None and dT is not None:
            expected = tout - tin
            if not _near(float(dT), expected, tol=1e-9):
                msg = (
                    f"Validation: total_temperature_rise_C {dT} != "
                    f"{last}−{first} temperatures ({tout}-{tin}={expected})."
                )
                findings.append({"check": "numbers_match_source", "ok": False, "message": msg})
                assumptions.append(msg)
            else:
                findings.append({"check": "numbers_match_source", "ok": True, "field": "total_temperature_rise_C"})

    return findings, assumptions


def check_sections_not_empty(
    sentences: dict[str, Any],
    *,
    required_names: Optional[list[str]] = None,
    message_tmpl: Optional[str] = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    findings: list[dict[str, Any]] = []
    assumptions: list[str] = []
    if required_names is None:
        names = [
            "overall_purpose",
            "process_summary",
            "inputs",
            "outputs",
            "calculated_number_sentences",
        ]
    else:
        names = list(required_names)
    tmpl = message_tmpl or "Validation: section '{section}' is empty."
    for name in names:
        value = sentences.get(name)
        empty = False
        if value is None:
            empty = True
        elif isinstance(value, str) and not value.strip():
            empty = True
        elif isinstance(value, list) and len(value) == 0:
            empty = True
        if empty:
            msg = tmpl.format(section=name)
            findings.append({"check": "section_not_empty", "ok": False, "section": name, "message": msg})
            assumptions.append(msg)
        else:
            findings.append({"check": "section_not_empty", "ok": True, "section": name})
    return findings, assumptions


def _load_validation_rules() -> dict[str, Any]:
    try:
        from load_config import load_config

        return load_config("validation_rules")
    except Exception:  # noqa: BLE001
        return {}


def _check_enabled(rules: dict[str, Any], name: str) -> bool:
    checks = rules.get("checks") or {}
    entry = checks.get(name)
    if entry is None:
        return True
    if isinstance(entry, dict):
        return bool(entry.get("enabled", True))
    return bool(entry)


def validate(
    *,
    sentences: dict[str, Any],
    roles: dict[str, Any],
    joined: dict[str, Any],
    prior_assumptions: Optional[list[str]] = None,
    rules_doc: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    rules = rules_doc if rules_doc is not None else _load_validation_rules()
    assumptions: list[str] = list(prior_assumptions or [])
    all_findings: list[dict[str, Any]] = []

    if _check_enabled(rules, "role_filled"):
        f, a = check_roles(roles, joined)
        all_findings.extend(f)
        assumptions.extend(a)

    blobs = collect_text_blobs(sentences)
    if _check_enabled(rules, "no_placeholders"):
        f, a = check_placeholders(blobs)
        all_findings.extend(f)
        assumptions.extend(a)

    if _check_enabled(rules, "tags_in_input"):
        allowed_tags = {e.get("tag") for e in (joined.get("equipment") or []) if e.get("tag")}
        f, a = check_tags_in_sentences(blobs, allowed_tags)
        all_findings.extend(f)
        assumptions.extend(a)

    if _check_enabled(rules, "numbers_match_data"):
        f, a = check_numbers_match(sentences, joined)
        all_findings.extend(f)
        assumptions.extend(a)

    if _check_enabled(rules, "sections_not_empty"):
        msgs = rules.get("messages") or {}
        req = rules.get("required_sections")
        f, a = check_sections_not_empty(
            sentences,
            required_names=list(req) if isinstance(req, list) else None,
            message_tmpl=msgs.get("section_empty"),
        )
        all_findings.extend(f)
        assumptions.extend(a)

    # de-dupe assumptions preserve order
    seen: set[str] = set()
    uniq_assumptions: list[str] = []
    for msg in assumptions:
        if msg in seen:
            continue
        seen.add(msg)
        uniq_assumptions.append(msg)

    failed = [x for x in all_findings if x.get("ok") is False]
    passed = [x for x in all_findings if x.get("ok") is True]

    return {
        "schema_version": "system-purpose-validation-1.0",
        "step": 12,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "rules_schema_version": rules.get("schema_version"),
        "passed": len(failed) == 0,
        "counts": {
            "checks_ok": len(passed),
            "checks_failed": len(failed),
            "assumptions": len(uniq_assumptions),
        },
        "failed_checks": failed,
        "findings": all_findings,
        "Assumptions": uniq_assumptions,
        "note": (
            "Validation failures are recorded under Assumptions; "
            "pipeline continues (program does not stop)."
        ),
    }


def main(argv: Optional[list[str]] = None) -> int:
    here = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(
        description="Step 12: validate output; failures → Assumptions (do not abort)."
    )
    parser.add_argument("--sentences", type=Path, default=None, help="Step 10 sentences_with_numbers.json")
    parser.add_argument("--roles", type=Path, default=None)
    parser.add_argument("--joined", type=Path, default=None)
    parser.add_argument("--refined-assumptions", type=Path, default=None, help="Optional Step 6 refined_roles for prior assumptions")
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args(argv)

    out_dir = here / "outputs"
    sentences_path = args.sentences or resolve_default(out_dir, "sentences_with_numbers")
    if sentences_path is None:
        # fallback to filled_sentences
        sentences_path = resolve_default(out_dir, "filled_sentences")
    if sentences_path is None:
        print("No sentences JSON found — recording assumption, continuing.")
        payload = {
            "schema_version": "system-purpose-validation-1.0",
            "step": 12,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "passed": False,
            "Assumptions": [
                "Validation: sentences output file missing — sheet write should treat content as incomplete."
            ],
            "note": "Program did not stop.",
        }
        out_path = (args.out or (out_dir / "validation_missing_sentences.json")).resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"Wrote {out_path}")
        return 0

    sentences_path = Path(sentences_path).resolve()
    roles_path = Path(args.roles or resolve_default(out_dir, "refined_roles")).resolve()
    joined_path = Path(args.joined or resolve_default(out_dir, "joined_system_data")).resolve()

    prior: list[str] = []
    # carry forward Step 6 assumptions if present
    if roles_path.exists():
        roles_doc = _load(roles_path)
        prior.extend(roles_doc.get("assumptions") or [])
    # Step 10 unavailable metrics
    sentences = _load(sentences_path)
    for name in (sentences.get("calculated_numbers") or {}).get("unavailable") or []:
        prior.append(f"Calculated number unavailable: {name}.")

    roles = _load(roles_path) if roles_path.exists() else {"equipment_roles": []}
    joined = _load(joined_path) if joined_path.exists() else {"equipment": [], "streams": []}

    payload = validate(
        sentences=sentences,
        roles=roles,
        joined=joined,
        prior_assumptions=prior,
    )
    payload["sources"] = {
        "sentences": str(sentences_path),
        "roles": str(roles_path),
        "joined": str(joined_path),
    }

    # Also write a sheet-ready package fragment
    payload["sheet_ready"] = {
        "overall_purpose": sentences.get("overall_purpose"),
        "process_summary": sentences.get("process_summary"),
        "inputs": sentences.get("inputs"),
        "outputs": sentences.get("outputs"),
        "side_streams": sentences.get("side_streams"),
        "optional_lines": sentences.get("optional_lines"),
        "calculated_number_sentences": sentences.get("calculated_number_sentences"),
        "confidence": None,  # filled below if available
        "Assumptions": payload["Assumptions"],
    }

    conf_path = resolve_default(out_dir, "confidence")
    if conf_path and conf_path.exists():
        conf = _load(conf_path)
        payload["sheet_ready"]["confidence"] = {
            "level": conf.get("level"),
            "score": conf.get("score"),
            "rationale": conf.get("rationale"),
        }

    stem = sentences_path.stem.replace("_sentences_with_numbers", "").replace(
        "_filled_sentences", ""
    )
    out_path = (args.out or (out_dir / f"{stem}_validation.json")).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"Wrote {out_path}")
    print(
        f"passed={payload['passed']} "
        f"failed={payload['counts']['checks_failed']} "
        f"assumptions={payload['counts']['assumptions']}"
    )
    if payload["failed_checks"]:
        print("Failed checks (also in Assumptions):")
        for item in payload["failed_checks"][:20]:
            print(f"  - {item.get('message')}")
    else:
        print("All checks passed.")
    print("Continuing (exit 0) — program not stopped.")
    return 0  # never abort


if __name__ == "__main__":
    raise SystemExit(main())

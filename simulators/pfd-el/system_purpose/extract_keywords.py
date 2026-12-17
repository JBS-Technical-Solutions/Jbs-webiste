#!/usr/bin/env python3
"""Step 8 — extract keywords from PFD names, sheet title, and notes.

Uses ``config/keyword_dictionary.json`` to map hits to meanings, suggested system
display names, and pattern-matching bonus weights for Step 7.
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
    t = str(text).lower().replace("_", " ").replace("-", " ")
    t = re.sub(r"\s+", " ", t)
    return t.strip()


def read_drawing_meta(excel_path: Optional[Path]) -> dict[str, Any]:
    if not excel_path or not excel_path.exists():
        return {}
    try:
        from openpyxl import load_workbook

        wb = load_workbook(excel_path, data_only=True)
        meta: dict[str, Any] = {}
        if "KG Summary" in wb.sheetnames:
            ws = wb["KG Summary"]
            for row in ws.iter_rows(min_row=2, values_only=True):
                if not row or row[0] is None:
                    continue
                meta[str(row[0]).strip()] = row[1] if len(row) > 1 else None
        return {
            "name": meta.get("title") or meta.get("plant_name"),
            "number": meta.get("drawing_number"),
            "plant_name": meta.get("plant_name"),
            "title": meta.get("title"),
            "source_file": meta.get("source_file"),
        }
    except Exception:  # noqa: BLE001
        return {}


def collect_text_sources(
    joined: dict[str, Any],
    drawing: dict[str, Any],
) -> list[dict[str, str]]:
    """List of {source, ref, text} snippets to scan."""
    snippets: list[dict[str, str]] = []

    for key in ("title", "name", "plant_name", "number"):
        val = drawing.get(key)
        if val:
            snippets.append(
                {"source": "sheet_title", "ref": key, "text": str(val)}
            )

    for eq in joined.get("equipment") or []:
        tag = str(eq.get("tag") or "")
        if eq.get("name"):
            snippets.append(
                {"source": "equipment_name", "ref": tag, "text": str(eq["name"])}
            )
        if eq.get("notes"):
            snippets.append(
                {"source": "equipment_notes", "ref": tag, "text": str(eq["notes"])}
            )

    for s in joined.get("streams") or []:
        if s.get("service"):
            snippets.append(
                {
                    "source": "stream_service",
                    "ref": str(s.get("stream_id")),
                    "text": str(s["service"]),
                }
            )

    return snippets


def build_term_list(dictionary: dict[str, Any]) -> list[dict[str, Any]]:
    """Expand entries with aliases; longest keywords first (greedy)."""
    terms: list[dict[str, Any]] = []
    for entry in dictionary.get("entries") or []:
        keys = [entry.get("keyword"), *(entry.get("aliases") or [])]
        for k in keys:
            if not k:
                continue
            terms.append({"needle": _norm(k), "entry": entry, "matched_as": k})
    terms.sort(key=lambda t: len(t["needle"]), reverse=True)
    return terms


def extract_keywords(
    joined: dict[str, Any],
    dictionary: dict[str, Any],
    drawing: dict[str, Any],
) -> dict[str, Any]:
    snippets = collect_text_sources(joined, drawing)
    terms = build_term_list(dictionary)

    hits: list[dict[str, Any]] = []
    seen_pair: set[tuple[str, str, str]] = set()

    for snip in snippets:
        text_n = _norm(snip["text"])
        if not text_n:
            continue
        matched_spans: list[tuple[int, int]] = []
        for term in terms:
            needle = term["needle"]
            if not needle:
                continue
            start = text_n.find(needle)
            if start < 0:
                continue
            end = start + len(needle)
            # avoid overlapping shorter hits inside already-matched longer span
            if any(start >= a and end <= b for a, b in matched_spans):
                continue
            matched_spans.append((start, end))
            entry = term["entry"]
            key = (entry.get("keyword"), snip["source"], snip["ref"])
            if key in seen_pair:
                continue
            seen_pair.add(key)
            hits.append(
                {
                    "keyword": entry.get("keyword"),
                    "matched_as": term["matched_as"],
                    "meaning": entry.get("meaning"),
                    "label": entry.get("label"),
                    "system_display_name": entry.get("system_display_name"),
                    "pattern_bonuses": entry.get("pattern_bonuses") or {},
                    "source": snip["source"],
                    "ref": snip["ref"],
                    "excerpt": snip["text"][:200],
                }
            )

    # Aggregate bonuses by pattern id — each keyword counts once (not per source hit)
    bonus_totals: dict[str, float] = defaultdict(float)
    bonus_parts: dict[str, list[dict[str, Any]]] = defaultdict(list)
    counted: set[tuple[str, str]] = set()  # (pattern_id, keyword)
    for h in hits:
        for pattern_id, w in (h.get("pattern_bonuses") or {}).items():
            key = (str(pattern_id), str(h.get("keyword")))
            if key in counted:
                # still record sighting, but no extra weight
                bonus_parts[str(pattern_id)].append(
                    {
                        "keyword": h["keyword"],
                        "weight": 0.0,
                        "source": h["source"],
                        "ref": h["ref"],
                        "note": "duplicate_keyword_no_extra_bonus",
                    }
                )
                continue
            counted.add(key)
            try:
                ww = float(w)
            except (TypeError, ValueError):
                continue
            bonus_totals[str(pattern_id)] += ww
            bonus_parts[str(pattern_id)].append(
                {
                    "keyword": h["keyword"],
                    "weight": ww,
                    "source": h["source"],
                    "ref": h["ref"],
                }
            )

    # Suggested system name: prefer system_name meaning hits, else highest bonus pattern's display name
    name_votes: dict[str, float] = defaultdict(float)
    for h in hits:
        name = h.get("system_display_name")
        if not name:
            continue
        # system_name meaning weighs more
        weight = 3.0 if h.get("meaning") == "system_name" else 1.0
        # title hits weigh more
        if h.get("source") == "sheet_title":
            weight += 2.0
        name_votes[name] += weight

    suggested_name = None
    if name_votes:
        suggested_name = sorted(name_votes.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]

    meanings_present = sorted({h["meaning"] for h in hits if h.get("meaning")})

    return {
        "schema_version": "system-purpose-keywords-1.0",
        "step": 8,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "drawing": drawing,
        "hits": hits,
        "meanings_present": meanings_present,
        "pattern_bonus_weights": dict(sorted(bonus_totals.items(), key=lambda kv: -kv[1])),
        "pattern_bonus_details": {k: bonus_parts[k] for k in bonus_totals},
        "suggested_system_display_name": suggested_name,
        "name_votes": dict(name_votes),
        "counts": {
            "hits": len(hits),
            "unique_keywords": len({h["keyword"] for h in hits}),
            "patterns_with_bonus": len(bonus_totals),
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
        description="Step 8: extract keywords from names/title/notes."
    )
    parser.add_argument("--joined", type=Path, default=None)
    parser.add_argument("--dictionary", type=Path, default=None)
    parser.add_argument("--excel", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument(
        "--rematch",
        action="store_true",
        help="Also re-run Step 7 matcher with keyword bonuses applied",
    )
    args = parser.parse_args(argv)

    out_dir = here / "outputs"
    joined_path = (args.joined or resolve_default(out_dir, "joined_system_data")).resolve()
    from load_config import default_config_arg

    dict_path = (args.dictionary or default_config_arg("keyword_dictionary")).resolve()
    joined = _load(joined_path)
    dictionary = _load(dict_path)

    excel = args.excel
    if excel is None and joined.get("source_workbook"):
        excel = Path(joined["source_workbook"])
    drawing = read_drawing_meta(Path(excel) if excel else None)

    payload = extract_keywords(joined, dictionary, drawing)
    payload["sources"] = {
        "joined": str(joined_path),
        "dictionary": str(dict_path),
        "excel": str(excel) if excel else None,
    }

    stem = joined_path.stem.replace("_joined_system_data", "")
    out_path = (args.out or (out_dir / f"{stem}_keywords.json")).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"Wrote {out_path}")
    print(
        f"hits={payload['counts']['hits']} "
        f"keywords={payload['counts']['unique_keywords']} "
        f"suggested_name={payload.get('suggested_system_display_name')!r}"
    )
    print("pattern bonuses:")
    for pid, w in (payload.get("pattern_bonus_weights") or {}).items():
        print(f"  {pid}: +{w}")
    print("hits:")
    for h in payload["hits"]:
        print(
            f"  [{h['meaning']}] {h['keyword']!r} "
            f"via {h['source']}:{h['ref']} — {h['label']}"
        )

    if args.rematch:
        # local import to avoid circularity at module load
        from match_system_pattern import main as match_main

        rematch_argv = [
            "--joined",
            str(joined_path),
            "--keywords",
            str(out_path),
            "--dictionary",
            str(dict_path),
        ]
        if excel:
            rematch_argv.extend(["--excel", str(excel)])
        rc = match_main(rematch_argv)
        if rc:
            return rc
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

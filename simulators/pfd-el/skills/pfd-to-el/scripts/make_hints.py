#!/usr/bin/env python3
"""Collect candidate API-14C-like tags from PDF text (hints only)."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import pypdfium2 as pdfium

TAG_RE = re.compile(r"\b([A-Z][A-Z]{1,3}-?\d{3,5}(?:\s*/\s*\d{2,5})?)\b")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("work", type=Path)
    args = ap.parse_args()

    manifest_path = args.work / "manifest.json"
    if not manifest_path.exists():
        print(f"error: missing {manifest_path} — run render_pfd.py first", file=sys.stderr)
        return 2
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    pdf_path = Path(manifest["source_pdf"])
    if not pdf_path.exists():
        # fallback: any pdf copied into work
        pdfs = list(args.work.glob("*.pdf"))
        if not pdfs:
            print("error: source PDF not found", file=sys.stderr)
            return 2
        pdf_path = pdfs[0]

    pdf = pdfium.PdfDocument(str(pdf_path))
    tags: dict[str, dict] = {}
    for i in range(len(pdf)):
        text = pdf[i].get_textpage().get_text_range() or ""
        for m in TAG_RE.finditer(text.upper().replace(" ", "")):
            # re-scan original-ish
            pass
        for m in TAG_RE.finditer(text):
            t = m.group(1).upper().replace(" ", "")
            tags.setdefault(t, {"tag": t, "pages": []})
            if (i + 1) not in tags[t]["pages"]:
                tags[t]["pages"].append(i + 1)
    pdf.close()

    hints_dir = args.work / "hints"
    hints_dir.mkdir(exist_ok=True)
    out = {
        "source": "pdf_text_layer",
        "tags": sorted(tags.values(), key=lambda x: x["tag"]),
        "notes": [
            "Hints only — verify every tag on the drawing before putting it in extract JSON."
        ],
    }
    path = hints_dir / "tags.json"
    path.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(f"{len(tags)} candidate tags -> {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

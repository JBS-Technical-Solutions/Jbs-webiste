#!/usr/bin/env python3
"""Render a PFD PDF to overview (+ HMB band crop) for agent extraction.

Supports page batches (``--pages 1-20``), JPEG overviews for disk savings,
and frees each page image before the next render (low peak RAM).
"""

from __future__ import annotations

import argparse
import gc
import json
import sys
from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))

from pfd2el.multipage import parse_pages_arg  # noqa: E402


def _rotate(img: Image.Image, rotation: int) -> Image.Image:
    rot = rotation % 360
    if rot == 0:
        return img
    # PIL rotate is counter-clockwise; user passes clockwise degrees
    return img.rotate(-rot, expand=True)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("pdf", type=Path)
    ap.add_argument("--work", type=Path, required=True)
    ap.add_argument(
        "--long-edge",
        type=int,
        default=3000,
        help="Long-edge pixels (default 3000; use 4500 for max OCR detail)",
    )
    ap.add_argument(
        "--rotation",
        type=int,
        default=0,
        help="Clockwise rotation in degrees (0/90/180/270)",
    )
    ap.add_argument("--pages", type=str, default=None, help="e.g. 1 or 1-20 or 1,3,5-7")
    ap.add_argument(
        "--format",
        choices=("png", "jpeg", "jpg"),
        default="jpeg",
        help="Overview image format (jpeg saves disk; png for max fidelity)",
    )
    ap.add_argument(
        "--jpeg-quality",
        type=int,
        default=85,
        help="JPEG quality 1–95 when --format=jpeg (default 85)",
    )
    ap.add_argument(
        "--skip-existing",
        action="store_true",
        help="Skip pages that already have an overview image",
    )
    args = ap.parse_args()

    if not args.pdf.exists():
        print(f"error: {args.pdf} not found", file=sys.stderr)
        return 2

    fmt = "jpeg" if args.format in {"jpeg", "jpg"} else "png"
    overview_name = "overview.jpg" if fmt == "jpeg" else "overview.png"

    args.work.mkdir(parents=True, exist_ok=True)
    pages_dir = args.work / "pages"
    pages_dir.mkdir(exist_ok=True)
    (args.work / "extract").mkdir(exist_ok=True)

    # Keep a copy reference of the source PDF in the work dir when practical
    try:
        dest_pdf = args.work / args.pdf.name
        if args.pdf.resolve() != dest_pdf.resolve():
            import shutil

            shutil.copy2(args.pdf, dest_pdf)
    except OSError:
        pass

    pdf = pdfium.PdfDocument(str(args.pdf))
    n_pages = len(pdf)
    page_set = parse_pages_arg(args.pages, n_pages=n_pages)

    # Merge into existing manifest when batching
    manifest_path = args.work / "manifest.json"
    prev_pages: dict[int, dict] = {}
    if manifest_path.exists():
        try:
            prev = json.loads(manifest_path.read_text(encoding="utf-8"))
            for row in prev.get("pages") or []:
                prev_pages[int(row["page"])] = row
        except Exception:  # noqa: BLE001
            prev_pages = {}

    manifest = {
        "source_pdf": str(args.pdf.resolve()),
        "skill": "pfd-to-el",
        "rotation_clockwise": args.rotation,
        "long_edge": args.long_edge,
        "overview_format": fmt,
        "pages": [],
    }

    rendered = 0
    skipped = 0
    for i in range(n_pages):
        page_no = i + 1
        if page_set is not None and page_no not in page_set:
            continue
        page_dir = pages_dir / f"page_{page_no:02d}"
        page_dir.mkdir(exist_ok=True)
        overview_path = page_dir / overview_name
        # Also treat alternate format as existing for --skip-existing
        alt = page_dir / ("overview.png" if fmt == "jpeg" else "overview.jpg")
        if args.skip_existing and (overview_path.exists() or alt.exists()):
            skipped += 1
            if page_no in prev_pages:
                prev_pages[page_no] = prev_pages[page_no]
            print(f"page {page_no}: skip existing overview -> {page_dir}")
            continue

        page = pdf[i]
        w, h = page.get_size()
        scale = args.long_edge / max(w, h)
        img = page.render(scale=scale).to_pil().convert("RGB")
        img = _rotate(img, args.rotation)

        if fmt == "jpeg":
            img.save(overview_path, format="JPEG", quality=max(1, min(95, args.jpeg_quality)), optimize=True)
            # Remove stale PNG if switching formats
            stale = page_dir / "overview.png"
            if stale.exists():
                stale.unlink()
        else:
            img.save(overview_path)
            stale = page_dir / "overview.jpg"
            if stale.exists():
                stale.unlink()

        view = img.copy()
        view.thumbnail((1600, 1200))
        view.save(page_dir / "overview_view.png")
        view.close()

        bw, bh = img.size
        hmb = img.crop((int(bw * 0.02), int(bh * 0.55), int(bw * 0.55), int(bh * 0.95)))
        hmb.save(page_dir / "hmb_band.png")
        hmb.close()

        tp = page.get_textpage()
        text = tp.get_text_range() or ""
        row = {
            "page": page_no,
            "width_pt": w,
            "height_pt": h,
            "text_chars": sum(1 for c in text if not c.isspace()),
            "render": str(overview_path),
            "hmb_band": str(page_dir / "hmb_band.png"),
        }
        prev_pages[page_no] = row
        rendered += 1
        print(f"page {page_no}: {img.size[0]}x{img.size[1]} -> {page_dir} ({fmt})")

        img.close()
        del img
        gc.collect()

    pdf.close()
    manifest["pages"] = [prev_pages[p] for p in sorted(prev_pages)]
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"manifest -> {manifest_path} (rendered={rendered}, skipped={skipped})")
    print(
        "Next: agent writes extract/pfd_equipment.json + extract/hmb_streams.json, "
        "then run build_equipment_list.py"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

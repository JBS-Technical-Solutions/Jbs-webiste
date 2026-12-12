#!/usr/bin/env python3
"""Crop a normalized bbox from a rendered PFD page (for zoomed reading)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PIL import Image


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("work", type=Path)
    ap.add_argument("--page", type=int, default=1)
    ap.add_argument(
        "--bbox",
        nargs=4,
        type=float,
        metavar=("X0", "Y0", "X1", "Y1"),
        required=True,
        help="Normalized 0–1 coordinates on overview.png",
    )
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args()

    overview = args.work / "pages" / f"page_{args.page:02d}" / "overview.png"
    if not overview.exists():
        print(f"error: missing {overview}", file=sys.stderr)
        return 2
    img = Image.open(overview)
    w, h = img.size
    x0, y0, x1, y1 = args.bbox
    box = (int(x0 * w), int(y0 * h), int(x1 * w), int(y1 * h))
    crop = img.crop(box)
    out = args.out or (
        args.work / "pages" / f"page_{args.page:02d}" / f"crop_{x0:.2f}_{y0:.2f}.png"
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    crop.save(out)
    print(f"wrote {out}  size={crop.size}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

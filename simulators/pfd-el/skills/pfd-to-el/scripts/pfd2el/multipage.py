"""Multi-page PFD PDF helpers: one sheet = one page + its on-page HMB.

Layout under a work folder::

    pages/page_01/overview.png (+ hmb_band.png)
    extract/pages/page_01/pfd_equipment.json
    extract/pages/page_01/hmb_streams.json
    extract/pages_index.json
    kg/pages/page_01/graph.json
    kg/graph.json                 # combined plant graph (all pages)

Excel: one Equip List sheet per page (single-page jobs keep the name ``Equip List``).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Sequence

import pypdfium2 as pdfium

from .models import HmbTable, PfdExtraction


@dataclass
class PageRef:
    """One rendered / extracted PFD page."""

    page: int  # 1-based
    page_key: str  # e.g. page_01
    pages_dir: Path  # work/pages/page_01
    extract_dir: Path  # work/extract/pages/page_01
    kg_dir: Path  # work/kg/pages/page_01
    overview: Path | None = None
    hmb_band: Path | None = None

    @property
    def pfd_json(self) -> Path:
        return self.extract_dir / "pfd_equipment.json"

    @property
    def hmb_json(self) -> Path:
        return self.extract_dir / "hmb_streams.json"

    @property
    def graph_json(self) -> Path:
        return self.kg_dir / "graph.json"


@dataclass
class PageExtractResult:
    page: PageRef
    pfd: PfdExtraction
    hmb: HmbTable
    excel_sheet_name: str
    notes: list[str] = field(default_factory=list)
    hmb_sources: list[str] = field(default_factory=list)  # rule 4: same_page | other_page | excel


def page_key(page: int) -> str:
    return f"page_{int(page):02d}"


def parse_pages_arg(spec: str | None, *, n_pages: int | None = None) -> set[int] | None:
    """Parse ``1``, ``1-20``, ``1,3,5-7`` into 1-based page numbers.

    Returns ``None`` when ``spec`` is empty (caller = all pages).
    When ``n_pages`` is set, values outside ``1..n_pages`` are dropped.
    """
    if spec is None or not str(spec).strip():
        return None
    page_set: set[int] = set()
    for part in str(spec).split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            lo, hi = int(a.strip()), int(b.strip())
            if lo > hi:
                lo, hi = hi, lo
            page_set.update(range(lo, hi + 1))
        else:
            page_set.add(int(part))
    if n_pages is not None:
        page_set = {p for p in page_set if 1 <= p <= int(n_pages)}
    return page_set


def find_page_overview(pages_dir: Path) -> Path | None:
    """Prefer PNG overview, then JPEG (disk-saving renders)."""
    pages_dir = Path(pages_dir)
    for name in ("overview.png", "overview.jpg", "overview.jpeg"):
        p = pages_dir / name
        if p.exists():
            return p
    return None


def page_render_complete(ref: PageRef) -> bool:
    return find_page_overview(ref.pages_dir) is not None


def page_extract_complete(ref: PageRef) -> bool:
    """True when per-page extract JSON already exists (resume skip)."""
    return ref.pfd_json.exists() and ref.hmb_json.exists()


def pdf_page_count(pdf_path: Path) -> int:
    pdf = pdfium.PdfDocument(str(pdf_path))
    try:
        return len(pdf)
    finally:
        pdf.close()


def pdf_page_texts(pdf_path: Path) -> list[str]:
    """Return text for every PDF page (1-based order preserved as list index 0 = page 1)."""
    pdf = pdfium.PdfDocument(str(pdf_path))
    parts: list[str] = []
    try:
        for i in range(len(pdf)):
            parts.append(pdf[i].get_textpage().get_text_range() or "")
    finally:
        pdf.close()
    return parts


def list_page_refs(work: Path, *, n_pages: int | None = None) -> list[PageRef]:
    """Build PageRef list from rendered pages/ or expected count."""
    work = Path(work)
    pages_root = work / "pages"
    found: list[int] = []
    if pages_root.exists():
        for d in sorted(pages_root.glob("page_*")):
            if not d.is_dir():
                continue
            m = re.fullmatch(r"page_(\d+)", d.name)
            if m:
                found.append(int(m.group(1)))
    if not found and n_pages:
        found = list(range(1, int(n_pages) + 1))
    if not found:
        found = [1]

    refs: list[PageRef] = []
    for p in found:
        key = page_key(p)
        pages_dir = pages_root / key
        overview = find_page_overview(pages_dir)
        hmb_band = pages_dir / "hmb_band.png"
        refs.append(
            PageRef(
                page=p,
                page_key=key,
                pages_dir=pages_dir,
                extract_dir=work / "extract" / "pages" / key,
                kg_dir=work / "kg" / "pages" / key,
                overview=overview,
                hmb_band=hmb_band if hmb_band.exists() else None,
            )
        )
    return refs


def ensure_page_dirs(ref: PageRef) -> None:
    ref.extract_dir.mkdir(parents=True, exist_ok=True)
    ref.kg_dir.mkdir(parents=True, exist_ok=True)


def safe_excel_sheet_name(name: str, *, used: set[str] | None = None) -> str:
    """Excel sheet title: ≤31 chars, no : \\ / ? * [ ]."""
    cleaned = re.sub(r'[:\\/?*\[\]]', "-", (name or "").strip()) or "Equip List"
    cleaned = cleaned[:31]
    used = used if used is not None else set()
    base = cleaned
    n = 2
    while cleaned.lower() in {u.lower() for u in used}:
        suffix = f"_{n}"
        cleaned = (base[: 31 - len(suffix)] + suffix)[:31]
        n += 1
    used.add(cleaned)
    return cleaned


def equip_list_sheet_name(
    pfd: PfdExtraction,
    *,
    page: int,
    multi: bool,
    used: set[str] | None = None,
) -> str:
    """Single-page jobs keep ``Equip List``; multi-page → PDF page label only.

    Sheet tabs refer to the **PDF page number** (e.g. ``Page 1``, ``Page 3``),
    not drawing / equipment code names (no ``PFD-61712-A101`` in the tab).
    ``pfd`` is kept for call-site compatibility; drawing_number is not used here.
    """
    if not multi:
        return safe_excel_sheet_name("Equip List", used=used)
    # Excel sheet title ≤31 chars — plain PDF page reference
    candidate = f"Page {int(page)}"
    return safe_excel_sheet_name(candidate, used=used)


def page_result_to_index_row(
    work: Path, item: PageExtractResult
) -> dict[str, Any]:
    work = Path(work)
    pfd = item.pfd
    hmb = item.hmb
    ref = item.page
    return {
        "page": ref.page,
        "page_key": ref.page_key,
        "extract_dir": str(ref.extract_dir.relative_to(work)).replace("\\", "/"),
        "kg_dir": str(ref.kg_dir.relative_to(work)).replace("\\", "/"),
        "drawing_number": pfd.drawing_number,
        "title": pfd.title,
        "equipment_count": len(pfd.equipment),
        "hmb_stream_count": len(hmb.streams),
        "hmb_sources": list(item.hmb_sources or []),
        "excel_sheet_name": item.excel_sheet_name,
        "pfd_json": str(ref.pfd_json.relative_to(work)).replace("\\", "/"),
        "hmb_json": str(ref.hmb_json.relative_to(work)).replace("\\", "/"),
        "graph_json": str(ref.graph_json.relative_to(work)).replace("\\", "/"),
    }


def write_pages_index(work: Path, pages: Sequence[PageExtractResult | dict[str, Any]]) -> Path:
    work = Path(work)
    extract = work / "extract"
    extract.mkdir(parents=True, exist_ok=True)
    rows: list[dict[str, Any]] = []
    for item in pages:
        if isinstance(item, PageExtractResult):
            rows.append(page_result_to_index_row(work, item))
        else:
            rows.append(dict(item))

    doc = {
        "schema_version": "1.0",
        "page_count": len(rows),
        "pages": rows,
        "notes": [
            "Each PDF page is treated as one PFD sheet.",
            "HMB stream data may come from the same page, another PDF page, or Excel (rule 4).",
            "Equipment List Excel has one Equip List sheet per page.",
            "pages_index supports batch upsert (resume merges by page number).",
        ],
    }
    path = extract / "pages_index.json"
    path.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    return path


def load_pages_index(work: Path) -> dict[str, Any] | None:
    path = Path(work) / "extract" / "pages_index.json"
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def iter_page_extract_dirs(work: Path) -> list[PageRef]:
    """Prefer pages_index; else discover extract/pages/page_*."""
    work = Path(work)
    idx = load_pages_index(work)
    if idx and idx.get("pages"):
        refs: list[PageRef] = []
        for row in idx["pages"]:
            p = int(row["page"])
            key = row.get("page_key") or page_key(p)
            pages_dir = work / "pages" / key
            overview = find_page_overview(pages_dir)
            hmb_band = pages_dir / "hmb_band.png"
            refs.append(
                PageRef(
                    page=p,
                    page_key=key,
                    pages_dir=pages_dir,
                    extract_dir=work / "extract" / "pages" / key,
                    kg_dir=work / "kg" / "pages" / key,
                    overview=overview,
                    hmb_band=hmb_band if hmb_band.exists() else None,
                )
            )
        return refs
    return list_page_refs(work)


def upsert_pages_index(
    work: Path, pages: Sequence[PageExtractResult | dict[str, Any]]
) -> Path:
    """Merge page rows into ``pages_index.json`` by page number (batch resume)."""
    work = Path(work)
    existing = load_pages_index(work) or {}
    by_page: dict[int, dict[str, Any]] = {}
    for row in existing.get("pages") or []:
        try:
            by_page[int(row["page"])] = dict(row)
        except (KeyError, TypeError, ValueError):
            continue
    for item in pages:
        if isinstance(item, PageExtractResult):
            row = page_result_to_index_row(work, item)
        else:
            row = dict(item)
        by_page[int(row["page"])] = row
    ordered = [by_page[p] for p in sorted(by_page)]
    return write_pages_index(work, ordered)


def load_other_page_hmbs_from_disk(
    work: Path, *, exclude_page: int
) -> list[HmbTable]:
    """Load sibling page HMB JSON from disk (streaming — not held from prior loop)."""
    from .hmb_fill import load_hmb_file

    work = Path(work)
    out: list[HmbTable] = []
    extract_pages = work / "extract" / "pages"
    if not extract_pages.exists():
        return out
    for d in sorted(extract_pages.glob("page_*")):
        if not d.is_dir():
            continue
        m = re.fullmatch(r"page_(\d+)", d.name)
        if not m:
            continue
        p = int(m.group(1))
        if p == exclude_page:
            continue
        hmb_path = d / "hmb_streams.json"
        if not hmb_path.exists():
            continue
        try:
            out.append(load_hmb_file(hmb_path))
        except Exception:  # noqa: BLE001
            continue
    return out


def cleanup_page_overview(ref: PageRef, *, keep_hmb_band: bool = True) -> list[str]:
    """Delete large overview raster after OCR to free disk (optional)."""
    removed: list[str] = []
    for name in ("overview.png", "overview.jpg", "overview.jpeg", "overview_view.png"):
        p = ref.pages_dir / name
        if p.exists():
            p.unlink()
            removed.append(p.name)
    if not keep_hmb_band:
        band = ref.pages_dir / "hmb_band.png"
        if band.exists():
            band.unlink()
            removed.append(band.name)
    return removed


def scope_stream_id(page: int, stream_id: str) -> str:
    """Namespace stream ids when merging pages into one plant KG."""
    sid = str(stream_id).strip()
    return f"P{int(page)}:{sid}"


def unscope_stream_id(scoped: str) -> str:
    m = re.match(r"^P\d+:(.+)$", scoped)
    return m.group(1) if m else scoped

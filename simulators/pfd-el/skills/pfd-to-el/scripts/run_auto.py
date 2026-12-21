#!/usr/bin/env python3
"""One-shot / batched: render → per-page extract → HMB OCR → KG → Equipment List.

Multi-page PDFs: each page is one PFD sheet with its own on-page HMB. Outputs:

  extract/pages/page_NN/{pfd_equipment,hmb_streams}.json
  extract/pages_index.json
  kg/pages/page_NN/graph.json
  kg/graph.json                 (combined plant)
  Excel with one Equip List sheet per page

Scaling flags for large PDFs (100+ pages)::

  --pages 1-20          process only this batch
  --resume              skip pages that already have extract JSON
  --cleanup-overview    delete large overview rasters after OCR (keep hmb_band)
  --incremental-excel   append/update Equip List sheet after each page
  --long-edge / --format  passed through to render (disk/RAM)
"""

from __future__ import annotations

import argparse
import gc
import shutil
import subprocess
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
SKILL = SCRIPTS.parent
sys.path.insert(0, str(SCRIPTS))

from pfd2el.extract_auto import (  # noqa: E402
    apply_verified_stream_links_pfd201,
    auto_extract_page_text,
    looks_like_pfd201,
    merge_stream_links,
    pdf_page_text,
)
from pfd2el.extract_hmb_ocr import (  # noqa: E402
    extract_hmb_ocr,
    ocr_available,
    ocr_image_to_text,
    repair_hmb_ocr_values,
    snap_std_vapor_using_mass,
)
from pfd2el.excel_out import upsert_equip_list_sheet  # noqa: E402
from pfd2el.hmb_fill import (  # noqa: E402
    apply_bundled_stream_links,
    enrich_hmb,
    hmb_fill_count,
    load_hmb_file,
    merge_hmb,
    parse_drawing_number,
)
from pfd2el.hmb_ocr_repair import (  # noqa: E402
    BOUNDS_L_MIN,
    accept_ocr_numeric,
    expected_l_min,
)
from pfd2el.hmb_sources import (  # noqa: E402
    find_hmb_excel_files,
    load_hmb_from_excel,
    resolve_hmb_sources,
)
from pfd2el.kg_to_el import build_rows_from_kg  # noqa: E402
from pfd2el.legend_ocr import (  # noqa: E402
    apply_legend_extract,
    clear_all_equipment_names,
    sanitize_bad_legend_names,
)
from pfd2el.models import HmbTable, PfdExtraction, StreamData  # noqa: E402
from pfd2el.multipage import (  # noqa: E402
    PageExtractResult,
    PageRef,
    cleanup_page_overview,
    equip_list_sheet_name,
    ensure_page_dirs,
    find_page_overview,
    iter_page_extract_dirs,
    list_page_refs,
    load_other_page_hmbs_from_disk,
    page_extract_complete,
    parse_pages_arg,
    pdf_page_count,
    upsert_pages_index,
)
from pfd2el.stream_link_ocr import apply_overview_spatial_ocr  # noqa: E402
from pfd2el.workflow import load_knowledge_graph  # noqa: E402


def _safe_print(msg: str) -> None:
    try:
        print(msg)
    except UnicodeEncodeError:
        print(msg.encode("ascii", "replace").decode("ascii"))


def _merge_ocr_into_hmb(hmb: HmbTable, ocr_hmb: HmbTable) -> tuple[HmbTable, int, int]:
    """Merge OCR HMB into skeleton; accept L/min only after digit-repair validation."""
    accepted = 0
    rejected = 0
    for sid, s in ocr_hmb.streams.items():
        if sid not in hmb.streams:
            hmb.streams[sid] = s
            accepted += 1
            continue
        cur_s = hmb.streams[sid]
        cur = cur_s.model_dump()
        don = s.model_dump()
        mw = None
        extras = cur.get("extras") or {}
        if extras.get("average_MW") is not None:
            try:
                mw = float(extras["average_MW"])
            except (TypeError, ValueError):
                mw = None
        expected = expected_l_min(cur.get("mass_flow_kg_hr"), mw)
        new_lmin = accept_ocr_numeric(
            don.get("std_vapor_volume_l_min"),
            cur.get("std_vapor_volume_l_min"),
            bounds=BOUNDS_L_MIN,
            expected=expected,
        )
        if new_lmin is not None and new_lmin != cur.get("std_vapor_volume_l_min"):
            cur["std_vapor_volume_l_min"] = new_lmin
            from pfd2el.units import mmscfd_from_std_vapor_l_min

            cur["std_gas_flow_mmscfd"] = mmscfd_from_std_vapor_l_min(new_lmin)
            accepted += 1
        elif don.get("std_vapor_volume_l_min") is not None and new_lmin == cur.get(
            "std_vapor_volume_l_min"
        ):
            rejected += 1
        for k in (
            "vapour_fraction",
            "temperature_C",
            "temperature_F",
            "pressure_barg",
            "pressure_psig",
            "mass_flow_kg_hr",
            "mass_flow_lb_hr",
            "enthalpy_kW",
            "enthalpy_Btu_hr",
            "mass_density_kg_m3",
            "mass_density_lb_ft3",
            "std_vapor_volume_l_min",
            "std_gas_flow_mmscfd",
            "volumetric_flow_m3_hr",
        ):
            if cur.get(k) is None and don.get(k) is not None:
                cur[k] = don[k]
                accepted += 1
        if don.get("extras"):
            cur["extras"] = {**(cur.get("extras") or {}), **don["extras"]}
        hmb.streams[sid] = StreamData.model_validate(cur)
    return hmb, accepted, rejected


def _best_page_raster(
    ref: PageRef, *, prefer_hmb_band: bool = False, for_streams: bool = False
) -> Path | None:
    """Pick the richest raster for OCR (largest file among overview / band / view)."""
    cands: list[Path] = []
    pages_dir = ref.pages_dir
    for name in (
        "hmb_band.png",
        "overview.jpg",
        "overview.jpeg",
        "overview.png",
        "overview_view.png",
    ):
        p = pages_dir / name
        if p.exists() and p.stat().st_size > 0:
            cands.append(p)
    if ref.overview and ref.overview.exists():
        cands.append(ref.overview)
    if ref.hmb_band and ref.hmb_band.exists():
        cands.append(ref.hmb_band)
    # de-dupe by resolved path
    uniq: dict[str, Path] = {}
    for p in cands:
        uniq[str(p.resolve())] = p
    paths = list(uniq.values())
    if not paths:
        return None
    if for_streams:
        # Stream diamonds live on the full sheet. The HMB crop and the
        # thumbnail have no (or unreadable) diamonds, and a large PNG crop
        # used to win over the overview and leave Cap/Duty blank.
        full = [
            p
            for p in paths
            if p.name.lower().startswith("overview") and "view" not in p.name.lower()
        ]
        if full:
            return max(full, key=lambda p: p.stat().st_size)
    if prefer_hmb_band:
        bands = [p for p in paths if "hmb_band" in p.name.lower()]
        if bands:
            return max(bands, key=lambda p: p.stat().st_size)
    return max(paths, key=lambda p: p.stat().st_size)


def _ocr_page_hmb(overview: Path | None, hmb: HmbTable) -> HmbTable:
    if overview is None or not overview.exists():
        _safe_print("  No overview image for this page — skip HMB OCR.")
        return hmb
    if not ocr_available():
        _safe_print("  OCR not available (winocr/rapidocr) — skip HMB OCR.")
        return hmb
    try:
        ocr_hmb = extract_hmb_ocr(overview)
        ocr_hmb = repair_hmb_ocr_values(ocr_hmb)
        hmb, accepted, rejected = _merge_ocr_into_hmb(hmb, ocr_hmb)
        n_filled = hmb_fill_count(hmb)
        n_lmin = sum(
            1 for s in hmb.streams.values() if s.std_vapor_volume_l_min is not None
        )
        _safe_print(
            f"  OCR HMB: {n_filled} streams with process data "
            f"({n_lmin} with std vapor L/min; accepted={accepted}, "
            f"kept_existing={rejected}) from {overview.name}"
        )
    except Exception as exc:  # noqa: BLE001
        _safe_print(f"  OCR HMB skipped: {exc}")
    return hmb


def _attach_companion_hmb_and_relink(
    work: Path,
    *,
    skip_stream_ocr: bool = False,
    skip_bundled: bool = False,
) -> None:
    """Pair PFD page N with HMB-only page N+1, then re-link diamonds.

    Many facility PDFs alternate: odd page = PFD + legend, even page = HMB table.
    Skipping HMB OCR on even pages left Cap/Duty blank on the following/prior PFD.

    ``skip_bundled=True`` skips curated stream-link / HMB packs (pure OCR test).
    """
    work = Path(work)
    refs = sorted(iter_page_extract_dirs(work), key=lambda r: r.page)
    if not refs:
        return
    by_page = {r.page: r for r in refs}

    # 1) Ensure HMB-only pages are OCR'd (previously skipped when equipment_count=0).
    for ref in refs:
        if not ref.pfd_json.exists():
            continue
        try:
            pfd = PfdExtraction.model_validate_json(
                ref.pfd_json.read_text(encoding="utf-8")
            )
        except Exception:  # noqa: BLE001
            continue
        hmb = (
            load_hmb_file(ref.hmb_json)
            if ref.hmb_json.exists()
            else HmbTable(streams={})
        )
        if pfd.equipment:
            continue
        if hmb_fill_count(hmb) > 0:
            continue
        # Full-page HMB sheets keep stream headers at the TOP — do NOT prefer
        # lower-left hmb_band.png (that crop is for PFD corner tables only).
        tried: list[str] = []
        for prefer_band in (False, True):
            src = _best_page_raster(ref, prefer_hmb_band=prefer_band)
            if src is None or str(src.resolve()) in tried:
                continue
            tried.append(str(src.resolve()))
            _safe_print(
                f"page {ref.page}: companion HMB OCR on equipment-empty sheet "
                f"({src.name})"
            )
            hmb = _ocr_page_hmb(src, hmb)
            if hmb_fill_count(hmb) > 0:
                break
        ref.extract_dir.mkdir(parents=True, exist_ok=True)
        ref.hmb_json.write_text(hmb.model_dump_json(indent=2), encoding="utf-8")

    # 2) Merge N+1 HMB into N when N has equipment and N+1 does not.
    used_names: set[str] = set()
    for ref in refs:
        if not ref.pfd_json.exists():
            continue
        try:
            pfd = PfdExtraction.model_validate_json(
                ref.pfd_json.read_text(encoding="utf-8")
            )
        except Exception:  # noqa: BLE001
            continue
        if not pfd.equipment:
            continue
        hmb = (
            load_hmb_file(ref.hmb_json)
            if ref.hmb_json.exists()
            else HmbTable(streams={})
        )
        sources = ["same_page"] if hmb_fill_count(hmb) > 0 else []
        companion = by_page.get(ref.page + 1)
        if companion and companion.pfd_json.exists() and companion.hmb_json.exists():
            try:
                c_pfd = PfdExtraction.model_validate_json(
                    companion.pfd_json.read_text(encoding="utf-8")
                )
                c_hmb = load_hmb_file(companion.hmb_json)
            except Exception:  # noqa: BLE001
                c_pfd, c_hmb = None, None
            if (
                c_pfd is not None
                and c_hmb is not None
                and not c_pfd.equipment
                and hmb_fill_count(c_hmb) > 0
            ):
                before = hmb_fill_count(hmb)
                hmb = merge_hmb(
                    hmb,
                    c_hmb,
                    note=(
                        f"Merged companion HMB from PDF page {companion.page} "
                        "(HMB-only sheet after this PFD)."
                    ),
                )
                sources.append(f"companion_page:{companion.page}")
                _safe_print(
                    f"page {ref.page}: merged companion HMB page {companion.page} "
                    f"({before}→{hmb_fill_count(hmb)} filled streams)"
                )

        # Also pull any other-page gaps (now that companions are OCR'd).
        others = load_other_page_hmbs_from_disk(work, exclude_page=ref.page)
        hmb, more_sources = resolve_hmb_sources(
            pfd, hmb, other_page_hmbs=others, excel_hmb=None
        )
        for s in more_sources:
            if s not in sources and s != "none":
                sources.append(s)
        del others

        # Curated diamonds for known drawings (WGS / PSA late sheets, etc.).
        if not skip_bundled:
            try:
                before_b = sum(
                    1 for e in pfd.equipment if e.inlet_streams or e.outlet_streams
                )
                pfd = apply_bundled_stream_links(pfd)
                after_b = sum(
                    1 for e in pfd.equipment if e.inlet_streams or e.outlet_streams
                )
                if after_b > before_b:
                    _safe_print(
                        f"page {ref.page}: bundled diamonds → "
                        f"{after_b}/{len(pfd.equipment)}"
                    )
            except Exception as exc:  # noqa: BLE001
                _safe_print(f"page {ref.page}: bundled stream links skipped: {exc}")
        else:
            _safe_print(f"page {ref.page}: bundled packs skipped (pure OCR)")

        # Re-link diamonds using HMB stream ids as proximity hints.
        n_before = sum(
            1 for e in pfd.equipment if e.inlet_streams or e.outlet_streams
        )
        if not skip_stream_ocr:
            overview = _best_page_raster(ref, for_streams=True)
            if overview is not None:
                try:
                    pfd = apply_overview_spatial_ocr(
                        overview,
                        pfd,
                        hmb_ids=set(hmb.streams.keys()),
                        discover_tags=False,
                        link_streams=True,
                    )
                except Exception as exc:  # noqa: BLE001
                    _safe_print(
                        f"page {ref.page}: companion re-link skipped: {exc}"
                    )
        n_after = sum(
            1 for e in pfd.equipment if e.inlet_streams or e.outlet_streams
        )
        if n_after != n_before:
            _safe_print(
                f"page {ref.page}: diamonds after companion HMB "
                f"{n_after}/{len(pfd.equipment)} (was {n_before})"
            )

        hmb, msgs = enrich_hmb(pfd, hmb, use_bundled=not skip_bundled)
        hmb = snap_std_vapor_using_mass(hmb)
        for m in msgs:
            _safe_print(f"page {ref.page}: {m}")

        ref.pfd_json.write_text(pfd.model_dump_json(indent=2), encoding="utf-8")
        ref.hmb_json.write_text(hmb.model_dump_json(indent=2), encoding="utf-8")
        sheet_name = equip_list_sheet_name(
            pfd, page=ref.page, multi=len(refs) > 1, used=used_names
        )
        upsert_pages_index(
            work,
            [
                PageExtractResult(
                    page=ref,
                    pfd=pfd,
                    hmb=hmb,
                    excel_sheet_name=sheet_name,
                    hmb_sources=sources or ["none"],
                )
            ],
        )


def _load_excel_hmb(work: Path, explicit: Path | None) -> HmbTable | None:
    excel_hmb: HmbTable | None = None
    excel_files = find_hmb_excel_files(work, explicit=explicit)
    if excel_files:
        try:
            excel_hmb = load_hmb_from_excel(excel_files[0])
            for extra in excel_files[1:]:
                excel_hmb = merge_hmb(
                    excel_hmb,
                    load_hmb_from_excel(extra),
                    note=f"Merged additional HMB Excel {extra.name}",
                )
            _safe_print(
                f"HMB Excel (rule 4): {hmb_fill_count(excel_hmb)} filled streams "
                f"from {', '.join(p.name for p in excel_files)}"
            )
            (work / "extract" / "hmb_from_excel.json").write_text(
                excel_hmb.model_dump_json(indent=2), encoding="utf-8"
            )
        except Exception as exc:  # noqa: BLE001
            _safe_print(f"HMB Excel load skipped: {exc}")
            return None
        return excel_hmb

    cached = work / "extract" / "hmb_from_excel.json"
    if cached.exists():
        try:
            excel_hmb = load_hmb_file(cached)
            _safe_print(
                f"HMB Excel cache: {hmb_fill_count(excel_hmb)} streams "
                f"from {cached.name}"
            )
        except Exception as exc:  # noqa: BLE001
            _safe_print(f"HMB Excel cache skipped: {exc}")
    return excel_hmb


def _upsert_page_excel(
    *,
    out_xlsx: Path,
    template: Path,
    ref: PageRef,
    pfd: PfdExtraction,
    sheet_name: str,
) -> None:
    """Build rows from page KG if present, else skip until final build."""
    if not ref.graph_json.exists():
        return
    try:
        pkg = load_knowledge_graph(ref.graph_json)
        rows = build_rows_from_kg(pkg)
    except Exception as exc:  # noqa: BLE001
        _safe_print(f"page {ref.page}: incremental Excel skipped (KG): {exc}")
        return
    drawing = pfd.drawing_number or "-"
    note = (
        f"Auto-filled from PDF page {ref.page} PFD + its HMB "
        f"({drawing}) — engineer review required"
    )
    upsert_equip_list_sheet(
        out_xlsx,
        template,
        sheet_name=sheet_name,
        rows=rows,
        note=note,
        pfd_number=drawing if drawing != "-" else None,
    )
    _safe_print(f"page {ref.page}: upserted Excel sheet `{sheet_name}` ({len(rows)} rows)")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("pdf", type=Path, nargs="?", default=None)
    ap.add_argument("--work", type=Path, required=True)
    ap.add_argument("--skip-render", action="store_true")
    ap.add_argument("--keep-hmb", action="store_true")
    ap.add_argument("--skip-ocr", action="store_true", help="Do not OCR HMB band")
    ap.add_argument(
        "--pages",
        type=str,
        default=None,
        help="Batch of PDF pages to process, e.g. 1-20 or 1,3,5-7",
    )
    ap.add_argument(
        "--resume",
        action="store_true",
        help="Skip pages that already have extract/pages/page_NN JSON",
    )
    ap.add_argument(
        "--cleanup-overview",
        action="store_true",
        help="After OCR, delete large overview rasters (keep hmb_band.png)",
    )
    ap.add_argument(
        "--long-edge",
        type=int,
        default=3000,
        help="Render long-edge px (default 3000; pass to render_pfd)",
    )
    ap.add_argument(
        "--format",
        choices=("png", "jpeg", "jpg"),
        default="jpeg",
        help="Overview format for render (jpeg saves disk)",
    )
    ap.add_argument(
        "--jpeg-quality",
        type=int,
        default=93,
        help="JPEG quality passed to render (higher keeps stream-diamond digits)",
    )
    ap.add_argument(
        "--incremental-excel",
        action="store_true",
        help="After each page KG, upsert that Equip List sheet into --out",
    )
    ap.add_argument(
        "--hmb-excel",
        type=Path,
        default=None,
        help="HMB stream workbook (rule 4). Also auto-detects work/*hmb*.xlsx",
    )
    ap.add_argument(
        "--skip-verified-links",
        action="store_true",
        help="Do not apply verified PFD_201 diamond map (all streams stay empty)",
    )
    ap.add_argument(
        "--skip-bundled",
        action="store_true",
        help=(
            "Skip curated stream-link + HMB example packs "
            "(pure OCR / agent test — no fed cache for known drawings)"
        ),
    )
    ap.add_argument(
        "--skip-legend-ocr",
        action="store_true",
        help="Skip top-legend column OCR for equipment names (no LLM; OCR only)",
    )
    ap.add_argument(
        "--skip-stream-ocr",
        action="store_true",
        help="Skip stream-diamond proximity OCR linking",
    )
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument(
        "--skip-kg",
        action="store_true",
        help="Only extract/OCR this batch; skip combined KG + final Excel",
    )
    args = ap.parse_args()

    args.work.mkdir(parents=True, exist_ok=True)
    (args.work / "extract").mkdir(exist_ok=True)

    pdf = args.pdf
    if pdf is None:
        pdfs = list(args.work.glob("*.pdf"))
        if not pdfs:
            print("error: provide pdf or place one in work/", file=sys.stderr)
            return 2
        pdf = pdfs[0]

    n_pdf_pages = pdf_page_count(pdf)
    page_set = parse_pages_arg(args.pages, n_pages=n_pdf_pages)
    if page_set is None:
        want_pages = list(range(1, n_pdf_pages + 1))
    else:
        want_pages = sorted(page_set)

    if not args.skip_render:
        render_cmd = [
            sys.executable,
            str(SCRIPTS / "render_pfd.py"),
            str(pdf),
            "--work",
            str(args.work),
            "--long-edge",
            str(args.long_edge),
            "--format",
            args.format,
            "--jpeg-quality",
            str(args.jpeg_quality),
            "--skip-existing",
        ]
        if args.pages:
            render_cmd += ["--pages", args.pages]
        r = subprocess.run(render_cmd, check=False)
        if r.returncode:
            return r.returncode

    page_refs = list_page_refs(args.work, n_pages=n_pdf_pages)
    ref_by_page = {ref.page: ref for ref in page_refs}
    # Ensure refs exist for wanted pages even if not rendered yet
    for p in want_pages:
        if p not in ref_by_page:
            for ref in list_page_refs(args.work, n_pages=max(want_pages)):
                ref_by_page[ref.page] = ref
            break

    multi = n_pdf_pages > 1 or len(want_pages) > 1
    _safe_print(
        f"PDF pages: {n_pdf_pages} → batch {want_pages[0]}-{want_pages[-1]} "
        f"({len(want_pages)} sheet(s))"
        if want_pages
        else f"PDF pages: {n_pdf_pages} → empty batch"
    )

    excel_hmb = _load_excel_hmb(args.work, args.hmb_excel)
    template = SKILL / "templates" / "Equipment list template.xlsx"
    out_xlsx = args.out
    used_sheet_names: set[str] = set()
    # Lightweight checkpoint only — full PFD/HMB stay on disk (streaming)
    processed_pages: list[int] = []

    # --- Memory streaming: one page at a time ---
    for page_no in want_pages:
        ref = ref_by_page.get(page_no)
        if ref is None:
            key = f"page_{page_no:02d}"
            ref = PageRef(
                page=page_no,
                page_key=key,
                pages_dir=args.work / "pages" / key,
                extract_dir=args.work / "extract" / "pages" / key,
                kg_dir=args.work / "kg" / "pages" / key,
                overview=find_page_overview(args.work / "pages" / key),
                hmb_band=(args.work / "pages" / key / "hmb_band.png")
                if (args.work / "pages" / key / "hmb_band.png").exists()
                else None,
            )
        ensure_page_dirs(ref)
        ref.overview = find_page_overview(ref.pages_dir)

        if args.resume and page_extract_complete(ref):
            _safe_print(f"page {page_no}: resume skip (extract JSON exists)")
            try:
                pfd = PfdExtraction.model_validate_json(
                    ref.pfd_json.read_text(encoding="utf-8")
                )
                hmb = load_hmb_file(ref.hmb_json)
                sheet_name = equip_list_sheet_name(
                    pfd, page=page_no, multi=multi, used=used_sheet_names
                )
                upsert_pages_index(
                    args.work,
                    [
                        PageExtractResult(
                            page=ref,
                            pfd=pfd,
                            hmb=hmb,
                            excel_sheet_name=sheet_name,
                            hmb_sources=["resume"],
                        )
                    ],
                )
                processed_pages.append(page_no)
                del pfd, hmb
                gc.collect()
                continue
            except Exception as exc:  # noqa: BLE001
                _safe_print(f"page {page_no}: resume load failed, re-extracting: {exc}")

        text = pdf_page_text(pdf, page_no)
        pfd, hmb = auto_extract_page_text(
            text,
            page=page_no,
            apply_verified_links=not args.skip_verified_links,
        )
        del text

        # Image-only / thin text layers: OCR overview whenever few tags found.
        if len(pfd.equipment) < 5:
            ocr_src = None
            if ref.overview and ref.overview.exists():
                ocr_src = ref.overview
            elif ref.hmb_band and ref.hmb_band.exists():
                ocr_src = ref.hmb_band
            elif (ref.pages_dir / "hmb_band.png").exists():
                ocr_src = ref.pages_dir / "hmb_band.png"
            if ocr_src is not None:
                try:
                    ocr_text = ocr_image_to_text(ocr_src, max_width=1800)
                    if ocr_text.strip():
                        pfd_ocr, hmb_ocr = auto_extract_page_text(
                            ocr_text,
                            page=page_no,
                            apply_verified_links=not args.skip_verified_links,
                        )
                        if len(pfd_ocr.equipment) > len(pfd.equipment):
                            notes = list(pfd_ocr.notes) + [
                                f"Equipment tags recovered via OCR of {ocr_src.name}."
                            ]
                            pfd = pfd_ocr.model_copy(update={"notes": notes})
                            hmb = hmb_ocr
                            _safe_print(
                                f"page {page_no}: OCR fallback found "
                                f"{len(pfd.equipment)} equipment tags "
                                f"from {ocr_src.name}"
                            )
                        del pfd_ocr, hmb_ocr
                    del ocr_text
                except Exception as exc:  # noqa: BLE001
                    _safe_print(f"page {page_no}: overview OCR fallback skipped: {exc}")

        # Drop tag-lookalike names; then wipe all names — only top legend may refill.
        pfd = sanitize_bad_legend_names(pfd)

        # Top equipment-list band: add missing tags + printed names (column OCR + lexicon).
        if (
            not args.skip_legend_ocr
            and ref.overview
            and ref.overview.exists()
        ):
            try:
                before = len(pfd.equipment)
                pfd = apply_legend_extract(ref.overview, pfd)
                n_named = sum(1 for e in pfd.equipment if e.name)
                _safe_print(
                    f"page {page_no}: legend-only names → "
                    f"{len(pfd.equipment)} tags ({before}→{len(pfd.equipment)}), "
                    f"{n_named} named (+ lexicon repair)"
                )
            except Exception as exc:  # noqa: BLE001
                _safe_print(f"page {page_no}: legend OCR skipped: {exc}")
                pfd = clear_all_equipment_names(pfd)
        else:
            # Policy: never keep process/full-page OCR text as Description.
            pfd = clear_all_equipment_names(pfd)

        # One fast process-band OCR: stream diamonds (no tiled passes).
        # Prefer richest raster — some late pages have empty text layers / thin overview.
        if not args.skip_stream_ocr:
            overview_for_streams = _best_page_raster(ref, for_streams=True)
            if overview_for_streams is not None:
                try:
                    before = len(pfd.equipment)
                    # Do NOT discover new tags from process OCR — that invents extras
                    # (false tag reads). Tags come from text/legend only; OCR only links diamonds.
                    pfd = apply_overview_spatial_ocr(
                        overview_for_streams,
                        pfd,
                        discover_tags=False,
                        link_streams=True,
                    )
                    _safe_print(
                        f"page {page_no}: spatial OCR ({overview_for_streams.name}) → "
                        f"{len(pfd.equipment)} tags ({before}→{len(pfd.equipment)}), "
                        f"diamonds "
                        f"{sum(1 for e in pfd.equipment if e.inlet_streams or e.outlet_streams)}"
                        f"/{len(pfd.equipment)}"
                    )
                except Exception as exc:  # noqa: BLE001
                    _safe_print(f"page {page_no}: spatial OCR skipped: {exc}")
            else:
                _safe_print(f"page {page_no}: spatial OCR skipped (no page raster)")

        # Known drawings: fill missing diamonds + drawing id from curated packs.
        if not args.skip_bundled:
            try:
                before_links = sum(
                    1 for e in pfd.equipment if e.inlet_streams or e.outlet_streams
                )
                pfd = apply_bundled_stream_links(pfd)
                if not pfd.drawing_number:
                    guessed = parse_drawing_number(
                        pfd.title,
                        *(pfd.notes or []),
                        *(e.notes or "" for e in pfd.equipment),
                    )
                    if guessed:
                        pfd = pfd.model_copy(update={"drawing_number": guessed})
                after_links = sum(
                    1 for e in pfd.equipment if e.inlet_streams or e.outlet_streams
                )
                if after_links > before_links or pfd.drawing_number:
                    _safe_print(
                        f"page {page_no}: bundled links → "
                        f"{after_links}/{len(pfd.equipment)} "
                        f"(drawing {pfd.drawing_number or '-'})"
                    )
            except Exception as exc:  # noqa: BLE001
                _safe_print(f"page {page_no}: bundled stream links skipped: {exc}")
        else:
            _safe_print(f"page {page_no}: bundled packs skipped (pure OCR)")

        # Re-apply verified PFD_201 diamonds AFTER legend OCR (tags appear late).
        # Missing topology used to leave Cap/Duty blank forever on website PFD-2.
        if not args.skip_verified_links and looks_like_pfd201(pfd):
            try:
                before_v = sum(
                    1 for e in pfd.equipment if e.inlet_streams or e.outlet_streams
                )
                pfd = apply_verified_stream_links_pfd201(pfd)
                after_v = sum(
                    1 for e in pfd.equipment if e.inlet_streams or e.outlet_streams
                )
                _safe_print(
                    f"page {page_no}: verified PFD_201 diamonds → "
                    f"{after_v}/{len(pfd.equipment)} (was {before_v})"
                )
            except Exception as exc:  # noqa: BLE001
                _safe_print(f"page {page_no}: verified PFD_201 links skipped: {exc}")

        if ref.pfd_json.exists():
            try:
                prior = PfdExtraction.model_validate_json(
                    ref.pfd_json.read_text(encoding="utf-8")
                )
                pfd = merge_stream_links(pfd, prior)
                del prior
            except Exception as exc:  # noqa: BLE001
                _safe_print(f"page {page_no}: prior extract merge skipped: {exc}")

        n_linked = sum(1 for e in pfd.equipment if e.inlet_streams or e.outlet_streams)
        _safe_print(
            f"page {page_no}: equipment with stream diamonds: "
            f"{n_linked}/{len(pfd.equipment)}"
        )

        if ref.hmb_json.exists():
            old = load_hmb_file(ref.hmb_json)
            if hmb_fill_count(old) > 0 or args.keep_hmb:
                hmb = merge_hmb(hmb, old, note="Preserved previously filled HMB cells.")
                _safe_print(
                    f"page {page_no}: merged existing HMB "
                    f"({hmb_fill_count(old)} filled streams)"
                )
            del old

        # Always OCR HMB when an image exists — including HMB-only sheets that
        # have no equipment tags (those tables feed the previous PFD page).
        # HMB-only pages: prefer full overview (stream headers at top).
        # PFD pages: prefer hmb_band / lower crop first.
        if not args.skip_ocr:
            prefer_band_first = bool(pfd.equipment)
            tried_src: list[str] = []
            for prefer_band in (
                (True, False) if prefer_band_first else (False, True)
            ):
                hmb_src = _best_page_raster(ref, prefer_hmb_band=prefer_band)
                if hmb_src is None or str(hmb_src.resolve()) in tried_src:
                    continue
                tried_src.append(str(hmb_src.resolve()))
                hmb = _ocr_page_hmb(hmb_src, hmb)
                if hmb_fill_count(hmb) > 0:
                    break
            if not tried_src:
                _safe_print(f"page {page_no}: HMB OCR skipped (no page raster)")
        else:
            _safe_print(f"page {page_no}: HMB OCR skipped (--skip-ocr)")

        others = load_other_page_hmbs_from_disk(args.work, exclude_page=page_no)
        hmb, hmb_sources = resolve_hmb_sources(
            pfd, hmb, other_page_hmbs=others, excel_hmb=excel_hmb
        )
        del others
        _safe_print(f"page {page_no}: HMB sources → {', '.join(hmb_sources)}")

        hmb, msgs = enrich_hmb(pfd, hmb, use_bundled=not args.skip_bundled)
        hmb = snap_std_vapor_using_mass(hmb)

        pfd = pfd.model_copy(update={"page": page_no})
        ref.pfd_json.write_text(pfd.model_dump_json(indent=2), encoding="utf-8")
        ref.hmb_json.write_text(hmb.model_dump_json(indent=2), encoding="utf-8")
        _safe_print(
            f"page {page_no}: wrote extract "
            f"({len(pfd.equipment)} equipment, "
            f"{hmb_fill_count(hmb)}/{len(hmb.streams)} HMB streams filled)"
        )
        for m in msgs:
            _safe_print(f"page {page_no}: {m}")

        if args.cleanup_overview:
            removed = cleanup_page_overview(ref, keep_hmb_band=True)
            if removed:
                _safe_print(f"page {page_no}: cleaned {', '.join(removed)}")
            ref.overview = None

        sheet_name = equip_list_sheet_name(
            pfd, page=page_no, multi=multi, used=used_sheet_names
        )
        upsert_pages_index(
            args.work,
            [
                PageExtractResult(
                    page=ref,
                    pfd=pfd,
                    hmb=hmb,
                    excel_sheet_name=sheet_name,
                    hmb_sources=hmb_sources,
                )
            ],
        )
        processed_pages.append(page_no)

        # Drop page payloads before next iteration (JSON already on disk)
        del pfd, hmb
        gc.collect()

    if not processed_pages and want_pages:
        _safe_print("warning: no pages processed in this batch")

    # Pair PFD↔following HMB page and re-link diamonds before KG / Excel.
    # MUST run on the website path too (--skip-kg): otherwise Cap/Duty stay blank
    # even when the even-page HMB tables OCR'd correctly.
    if processed_pages or list(iter_page_extract_dirs(args.work)):
        _safe_print("companion HMB pass: attach page N+1 tables → page N PFDs")
        try:
            _attach_companion_hmb_and_relink(
                args.work,
                skip_stream_ocr=bool(args.skip_stream_ocr),
                skip_bundled=bool(args.skip_bundled),
            )
        except Exception as exc:  # noqa: BLE001
            _safe_print(f"companion HMB pass skipped: {exc}")

    if processed_pages:
        first = processed_pages[0]
        first_ref = ref_by_page.get(first) or list_page_refs(args.work, n_pages=first)[-1]
        # Resolve first page paths directly
        key = f"page_{first:02d}"
        pfd_json = args.work / "extract" / "pages" / key / "pfd_equipment.json"
        hmb_json = args.work / "extract" / "pages" / key / "hmb_streams.json"
        if pfd_json.exists() and hmb_json.exists():
            shutil.copy2(pfd_json, args.work / "extract" / "pfd_equipment.json")
            shutil.copy2(hmb_json, args.work / "extract" / "hmb_streams.json")
        if multi:
            _safe_print(
                f"root extract mirrors page {first}; "
                f"see extract/pages/ + pages_index.json"
            )
        del first_ref

    _safe_print(f"wrote {args.work / 'extract' / 'pages_index.json'}")

    if args.skip_kg:
        _safe_print(
            "skip-kg: extract + companion HMB done "
            "(agent / build_kg will create the Excel)"
        )
        return 0

    kg_rc = subprocess.run(
        [
            sys.executable,
            str(SCRIPTS / "build_kg.py"),
            str(args.work),
            "--plant-id",
            args.work.name,
            "--source-file",
            str(pdf),
        ],
        check=False,
    )
    if kg_rc.returncode:
        return kg_rc.returncode

    if args.incremental_excel and out_xlsx and template.exists():
        from pfd2el.multipage import load_pages_index

        idx = load_pages_index(args.work) or {}
        for row in idx.get("pages") or []:
            p = int(row["page"])
            if p not in processed_pages:
                continue
            key = row.get("page_key") or f"page_{p:02d}"
            ref = PageRef(
                page=p,
                page_key=key,
                pages_dir=args.work / "pages" / key,
                extract_dir=args.work / "extract" / "pages" / key,
                kg_dir=args.work / "kg" / "pages" / key,
            )
            try:
                pfd = PfdExtraction.model_validate_json(
                    ref.pfd_json.read_text(encoding="utf-8")
                )
            except Exception:  # noqa: BLE001
                pfd = PfdExtraction(page=p)
            _upsert_page_excel(
                out_xlsx=out_xlsx,
                template=template,
                ref=ref,
                pfd=pfd,
                sheet_name=str(row.get("excel_sheet_name") or f"Page {p}"),
            )
            del pfd
            gc.collect()

    cmd = [sys.executable, str(SCRIPTS / "build_equipment_list.py"), str(args.work)]
    if out_xlsx:
        cmd += ["--out", str(out_xlsx)]
    return subprocess.run(cmd, check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())

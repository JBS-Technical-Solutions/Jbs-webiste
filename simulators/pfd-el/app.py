"""PFD → Equipment List — Streamlit app.

Upload a Process Flow Diagram PDF → build knowledge graph → download Excel sheet.
"""

from __future__ import annotations

import importlib
import json
import re
import subprocess
import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parent
# Deploy layout: app.py sits next to skills/pfd-to-el (see simulators/pfd-el).
SKILL = ROOT / "skills" / "pfd-to-el"
SKILL_SCRIPTS = SKILL / "scripts"
OUTPUTS = ROOT / "outputs"
WORK_ROOT = ROOT / "work"
LOGO = ROOT / "static" / "logo.png"
ICON = ROOT / "static" / "icon.png"
JBS_HOME = "https://jbstechservices.com/engineering-workflow"
JBS_CONTACT = "https://jbstechservices.com/contact"

sys.path.insert(0, str(SKILL_SCRIPTS))

from build_equipment_list import load_hmb  # noqa: E402
from pfd2el.excel_out import rows_to_preview_dicts  # noqa: E402
from pfd2el.kg_models import KnowledgeGraph  # noqa: E402
from pfd2el import kg_to_el as kg_to_el_mod  # noqa: E402
from pfd2el import rules as rules_mod  # noqa: E402
from pfd2el.models import PfdExtraction  # noqa: E402

st.set_page_config(
    page_title="PFD to Equipment List | JBS Technical Solutions",
    page_icon=str(ICON) if ICON.exists() else ":material/account_tree:",
    layout="centered",
    initial_sidebar_state="collapsed",
)

OUTPUTS.mkdir(parents=True, exist_ok=True)
WORK_ROOT.mkdir(parents=True, exist_ok=True)

for key, default in (
    ("last_excel", None),
    ("last_rows", None),
    ("last_kg_stats", None),
    ("last_work", None),
    ("log", ""),
):
    if key not in st.session_state:
        st.session_state[key] = default


def _safe_slug(name: str) -> str:
    s = re.sub(r"[^\w\-]+", "-", name.strip(), flags=re.UNICODE)
    return (s.strip("-") or "pfd-job")[:60]


def run_cmd(args: list[str]) -> tuple[bool, str]:
    try:
        proc = subprocess.run(args, capture_output=True, text=True, check=False)
    except OSError as exc:
        return False, str(exc)
    out = ((proc.stdout or "") + (proc.stderr or "")).strip()
    return proc.returncode == 0, out


def extract_ready(work: Path) -> tuple[bool, Path, Path]:
    pfd = work / "extract" / "pfd_equipment.json"
    hmb = work / "extract" / "hmb_streams.json"
    return pfd.exists() and hmb.exists(), pfd, hmb


def pages_index_path(work: Path) -> Path:
    return work / "extract" / "pages_index.json"


def load_pages_index_doc(work: Path) -> dict | None:
    path = pages_index_path(work)
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


def build_excel(work: Path) -> tuple[Path, list[dict], int, dict | None]:
    """Write Excel via subprocess (fresh rules), then preview from KG."""
    out = OUTPUTS / f"{work.name}_Equipment_List.xlsx"
    ok, msg = run_cmd(
        [
            sys.executable,
            str(SKILL_SCRIPTS / "build_equipment_list.py"),
            str(work),
            "--out",
            str(out),
        ]
    )
    if not ok:
        raise RuntimeError(msg or "build_equipment_list failed")

    importlib.reload(rules_mod)
    importlib.reload(kg_to_el_mod)

    graph_path = work / "kg" / "graph.json"
    kg_stats = None
    preview_rows: list = []
    idx = load_pages_index_doc(work)

    if idx and int(idx.get("page_count") or 0) >= 1:
        for page_row in idx.get("pages") or []:
            page_graph = work / Path(page_row.get("graph_json") or "")
            if not page_graph.exists():
                page_graph = (
                    work
                    / "kg"
                    / "pages"
                    / (page_row.get("page_key") or f"page_{int(page_row['page']):02d}")
                    / "graph.json"
                )
            if not page_graph.exists():
                continue
            pkg = KnowledgeGraph.model_validate_json(page_graph.read_text(encoding="utf-8"))
            for r in kg_to_el_mod.build_rows_from_kg(pkg):
                preview_rows.append(r)
        if graph_path.exists():
            kg = KnowledgeGraph.model_validate_json(graph_path.read_text(encoding="utf-8"))
            kg_stats = {
                **(kg.stats or {}),
                "page_count": idx.get("page_count"),
                "equip_list_sheets": [
                    p.get("excel_sheet_name") for p in (idx.get("pages") or [])
                ],
            }
    elif graph_path.exists():
        kg = KnowledgeGraph.model_validate_json(graph_path.read_text(encoding="utf-8"))
        preview_rows = kg_to_el_mod.build_rows_from_kg(kg)
        kg_stats = kg.stats
    else:
        ok_ex, pfd_path, hmb_path = extract_ready(work)
        if not ok_ex:
            raise FileNotFoundError("Extract JSON missing — run Generate first")
        pfd = PfdExtraction.model_validate_json(pfd_path.read_text(encoding="utf-8"))
        hmb = load_hmb(hmb_path)
        preview_rows = rules_mod.build_rows(pfd, hmb)

    filled = sum(
        1
        for r in preview_rows
        if r.operating_pressure_barg is not None or r.operating_temperature_C is not None
    )
    return out, rows_to_preview_dicts(preview_rows), filled, kg_stats


def preview_columns() -> dict:
    return {
        "Tag": st.column_config.TextColumn("Tag", width="small"),
        "Type": st.column_config.TextColumn("Type", width="medium"),
        "Mod": None,
        "Sys": None,
        "No": None,
        "Description": st.column_config.TextColumn("Description", width="large"),
        "Capacity": st.column_config.TextColumn("Capacity"),
        "Duty_kW": st.column_config.NumberColumn("Duty (kW)"),
        "dP_bar": st.column_config.TextColumn("dP (bar)"),
        "OpP_barg": st.column_config.TextColumn("Op P (barg)"),
        "OpT_C": st.column_config.TextColumn("Op T (°C)"),
        "DesP_barg": st.column_config.NumberColumn("Des P (barg)"),
        "DesT_C": st.column_config.NumberColumn("Des T (°C)"),
        "Motor_kW": st.column_config.NumberColumn("Motor (kW)"),
    }


# ── UI ──────────────────────────────────────────────────────────────────────

# Site-style header: Menu | centered JBS brand | Contact
nav_l, brand, nav_r = st.columns([1, 2.2, 1], vertical_alignment="center", gap="medium")
with nav_l:
    st.link_button(
        "Menu",
        JBS_HOME,
        icon=":material/menu:",
        type="tertiary",
        width="content",
    )
with brand:
    if LOGO.exists():
        with st.container(horizontal=True, horizontal_alignment="center"):
            st.image(
                str(LOGO),
                width=320,
                alt="JBS Technical Solutions — Intelligence behind the process",
            )
    else:
        st.markdown(
            "**JBS Technical Solutions**",
            text_alignment="center",
        )
        st.caption(
            ":orange[INTELLIGENCE BEHIND THE PROCESS]",
            text_alignment="center",
        )
with nav_r:
    with st.container(horizontal=True, horizontal_alignment="right"):
        st.link_button(
            "Contact us",
            JBS_CONTACT,
            type="primary",
            width="content",
        )

st.space("large")
st.title("From PFD to a finished sheet")
st.markdown(
    "Upload a process flow diagram. Equipment, stream diamonds, and HMB values "
    "are :orange[**mirrored**] into a knowledge graph — then filled into an "
    "equipment list Excel sheet ready for engineer review."
)

st.space("medium")

step1, step2, step3 = st.columns(3, gap="medium")
with step1:
    with st.container(border=True, height="stretch", gap="small"):
        st.markdown(":material/upload_file:  ·  **Upload**")
        st.caption("Drop your PFD PDF. Multi-page drawings are supported.")
with step2:
    with st.container(border=True, height="stretch", gap="small"):
        st.markdown(":material/account_tree:  ·  **Extract**")
        st.caption("Tags, diamonds, and HMB build the knowledge graph.")
with step3:
    with st.container(border=True, height="stretch", gap="small"):
        st.markdown(":material/download:  ·  **Download**")
        st.caption("Preview the table, then take the Excel sheet.")

st.space("large")
st.header("Generate your sheet", icon=":material/manufacturing:")
st.caption("One PDF in → equipment list Excel out.")

with st.form("generate_form", border=True):
    uploaded = st.file_uploader(
        "PFD PDF",
        type=["pdf"],
        accept_multiple_files=False,
        key="pfd_upload",
        help="Each page with an on-sheet HMB becomes one Equip List sheet.",
    )
    job_name = st.text_input(
        "Job name",
        value="my-pfd",
        key="job_name",
        help="Used as the work folder and Excel file name.",
        placeholder="e.g. fuel-gas-unit",
    )
    with st.expander("Large PDF options (batch / resume / disk)", expanded=False):
        st.caption(
            "For 20+ pages: run batches (e.g. 1-15 then 16-30) with Resume on. "
            "JPEG + cleanup keeps disk/RAM low."
        )
        pages_batch = st.text_input(
            "Pages batch",
            value="",
            key="pages_batch",
            placeholder="e.g. 1-15 or 16-30 (blank = all pages)",
            help="Only these PDF pages are rendered and extracted this run.",
        )
        resume_job = st.checkbox(
            "Resume — skip pages that already have extract JSON",
            value=True,
            key="resume_job",
        )
        cleanup_overview = st.checkbox(
            "Cleanup overview images after OCR (keep HMB band)",
            value=True,
            key="cleanup_overview",
        )
        incremental_excel = st.checkbox(
            "Incremental Excel — upsert each page sheet as it finishes",
            value=True,
            key="incremental_excel",
        )
        long_edge = st.select_slider(
            "Render long-edge (px)",
            options=[2000, 2500, 3000, 3500, 4500],
            value=3000,
            key="long_edge",
            help="Lower = less RAM/disk; 4500 = max OCR detail.",
        )
        overview_format = st.selectbox(
            "Overview format",
            options=["jpeg", "png"],
            index=0,
            key="overview_format",
            help="JPEG uses much less disk than PNG.",
        )
    submitted = st.form_submit_button(
        "Generate equipment list",
        type="primary",
        icon=":material/arrow_forward:",
        width="stretch",
    )

if submitted:
    if uploaded is None:
        st.error("Upload a PFD PDF first.", title="Nothing to generate")
    elif not SKILL_SCRIPTS.joinpath("run_auto.py").exists():
        st.error(
            f"Pipeline scripts not found at `{SKILL_SCRIPTS}`.",
            title="Setup error",
        )
    else:
        logs: list[str] = []
        try:
            work = WORK_ROOT / _safe_slug(job_name or Path(uploaded.name).stem)
            work.mkdir(parents=True, exist_ok=True)
            (work / "extract").mkdir(exist_ok=True)
            pdf_for_run = work / uploaded.name
            pdf_for_run.write_bytes(uploaded.getvalue())

            status = st.status(
                "Running PFD → extract → knowledge graph → Excel…",
                expanded=True,
            )
            with status:
                batch_label = (pages_batch or "").strip() or "all pages"
                st.write(
                    f"1. Auto-extract ({batch_label}"
                    f"{', resume' if resume_job else ''}"
                    f", {overview_format} @ {long_edge}px)"
                )
                out_xlsx = OUTPUTS / f"{work.name}_Equipment_List.xlsx"
                cmd = [
                    sys.executable,
                    str(SKILL_SCRIPTS / "run_auto.py"),
                    str(pdf_for_run),
                    "--work",
                    str(work),
                    "--out",
                    str(out_xlsx),
                    "--long-edge",
                    str(int(long_edge)),
                    "--format",
                    str(overview_format),
                ]
                if (pages_batch or "").strip():
                    cmd += ["--pages", pages_batch.strip()]
                if resume_job:
                    cmd.append("--resume")
                if cleanup_overview:
                    cmd.append("--cleanup-overview")
                if incremental_excel:
                    cmd.append("--incremental-excel")
                ok, msg = run_cmd(cmd)
                logs.append(msg)
                ready, _, _ = extract_ready(work)
                if not ok and not ready and not (work / "kg" / "graph.json").exists():
                    raise RuntimeError(msg or "Auto-extract failed")

                st.write("2. Rebuild equipment list Excel from the graph")
                out, rows, n_proc, kg_stats = build_excel(work)
                st.session_state.last_excel = str(out)
                st.session_state.last_rows = rows
                st.session_state.last_kg_stats = kg_stats
                st.session_state.last_work = str(work)
                st.session_state.log = "\n".join(logs)[-6000:]
                idx = load_pages_index_doc(work)
                if idx:
                    st.session_state.last_page_count = idx.get("page_count")
                status.update(
                    label=f"Done — {len(rows)} equipment rows",
                    state="complete",
                    expanded=False,
                )

            st.toast(
                f"Sheet ready — {len(rows)} equipment rows",
                icon=":material/check_circle:",
            )
            st.success(
                f"{len(rows)} equipment rows "
                f"({n_proc} with operating P/T).",
                title="Sheet created",
                icon=":material/check_circle:",
            )
            if n_proc == 0:
                st.warning(
                    "Process columns are empty because HMB numbers were not found on "
                    "linked stream diamonds. Engineer review still required.",
                    title="HMB still empty",
                    icon=":material/warning:",
                )
        except Exception as exc:  # noqa: BLE001
            st.error(str(exc), title="Generate failed", icon=":material/error:")
            if logs:
                with st.expander("Run log", icon=":material/terminal:"):
                    st.code("\n".join(logs)[-3000:])

# ── Results ─────────────────────────────────────────────────────────────────

has_results = bool(st.session_state.last_rows or st.session_state.last_excel)
work_path = Path(st.session_state.last_work) if st.session_state.last_work else None

st.space("large")

if not has_results:
    with st.container(border=True, gap="small"):
        st.markdown(":material/hourglass_empty:  **Waiting for a PFD**")
        st.caption(
            "Upload a drawing above and generate. "
            "Your preview table and Excel download will show up here."
        )
else:
    st.header("Your equipment list", icon=":material/table_chart:")
    st.caption("Graph-backed preview — download when ready.")

    stats = st.session_state.last_kg_stats or {}
    sheets = stats.get("equip_list_sheets") or []
    row_count = len(st.session_state.last_rows or [])

    m1, m2, m3, m4 = st.columns(4, gap="medium")
    m1.metric(
        "Equipment",
        str(row_count),
        border=True,
        icon=":material/precision_manufacturing:",
    )
    m2.metric(
        "Graph nodes",
        str(stats.get("node_count", "—")),
        border=True,
        icon=":material/hub:",
    )
    m3.metric(
        "PFD pages",
        str(stats.get("page_count", "1")),
        border=True,
        icon=":material/description:",
    )
    m4.metric(
        "Excel sheets",
        str(len(sheets) or 1),
        border=True,
        icon=":material/grid_on:",
    )

    if st.session_state.last_excel:
        excel_path = Path(st.session_state.last_excel)
        if excel_path.exists():
            st.space("small")
            with st.container(border=True, gap="small"):
                st.markdown("**Ready to download**")
                with st.container(
                    horizontal=True,
                    gap="medium",
                    vertical_alignment="center",
                ):
                    st.download_button(
                        "Download Excel sheet",
                        data=excel_path.read_bytes(),
                        file_name=excel_path.name,
                        mime=(
                            "application/vnd.openxmlformats-officedocument"
                            ".spreadsheetml.sheet"
                        ),
                        icon=":material/download:",
                        type="primary",
                        key="btn_dl",
                    )
                    st.caption(excel_path.name)

    if st.session_state.last_rows:
        st.space("small")
        tabs = st.tabs(
            [
                ":material/table: Equipment list",
                ":material/hub: Graph summary",
                ":material/terminal: Run log",
            ],
            on_change="rerun",
        )
        if tabs[0].open:
            with tabs[0]:
                st.dataframe(
                    st.session_state.last_rows,
                    width="stretch",
                    hide_index=True,
                    alt="Preview of filled equipment list rows",
                    column_config=preview_columns(),
                    height=460,
                )
                st.caption(f"{row_count} rows from the knowledge graph")
        if tabs[1].open:
            with tabs[1]:
                summary = (
                    work_path / "kg" / "summary.md"
                    if work_path is not None
                    else None
                )
                if summary is not None and summary.exists():
                    st.markdown(summary.read_text(encoding="utf-8"))
                else:
                    st.caption("No graph summary available for this run.")
        if tabs[2].open:
            with tabs[2]:
                if st.session_state.log:
                    st.code(st.session_state.log)
                else:
                    st.caption("No run log for this session.")

st.space("xlarge")
with st.container(border=True, gap="small"):
    st.caption(
        "Design params use only closely connected stream diamonds → HMB. "
        "Equipment with no stream numbers stays blank on Cap / Duty / dP / Op–Des. "
        "Engineer review required before design or procurement use."
    )
    st.caption(
        f"[jbstechservices.com]({JBS_HOME})  ·  Greater Houston, Texas  ·  "
        "Data science, digital twins and process engineering"
    )

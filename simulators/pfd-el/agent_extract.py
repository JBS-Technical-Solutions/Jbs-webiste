"""Local Cursor agent: read PFD pages and write equipment JSON only.

Excel is built later by build_kg.py and build_equipment_list.py.
The agent bills the Cursor account that owns CURSOR_API_KEY (the current plan).
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

LOCK_NAME = "_agent.lock"
STALE_LOCK_S = 3 * 60 * 60


def _hydrate_env() -> None:
    """Pick up CURSOR_API_KEY from the website env files when the API process has none."""
    if (os.environ.get("CURSOR_API_KEY") or "").strip():
        return
    here = Path(__file__).resolve().parent
    candidates = [
        here.parent.parent / ".env.local",
        here.parent.parent / ".env",
        here / ".env",
    ]
    wanted = {"CURSOR_API_KEY", "PFD_EL_AGENT_MODEL"}
    for path in candidates:
        if not path.is_file():
            continue
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for line in lines:
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in stripped:
                continue
            name, value = stripped.split("=", 1)
            name = name.strip()
            if name not in wanted:
                continue
            value = value.strip().strip('"').strip("'")
            if value and not (os.environ.get(name) or "").strip():
                os.environ[name] = value


def agent_api_key() -> str:
    _hydrate_env()
    key = (os.environ.get("CURSOR_API_KEY") or "").strip()
    if not key:
        raise RuntimeError(
            "CURSOR_API_KEY is not set. Create an API key on the same Cursor "
            "account as your current plan (Dashboard → Integrations) and put it "
            "in the pfd-el service environment. Agent runs use that plan's usage."
        )
    return key


def agent_model() -> str:
    _hydrate_env()
    return (os.environ.get("PFD_EL_AGENT_MODEL") or "composer-2.5").strip() or "composer-2.5"


def _page_overviews(work: Path) -> list[str]:
    pages = work / "pages"
    if not pages.exists():
        return []
    found: list[str] = []
    for page_dir in sorted(p for p in pages.iterdir() if p.is_dir()):
        for name in ("overview.jpg", "overview.jpeg", "overview.png", "overview_view.png"):
            if (page_dir / name).exists():
                found.append(f"{page_dir.name}/{name}")
                break
    return found


def _prompt(work: Path) -> str:
    images = _page_overviews(work)
    image_lines = "\n".join(f"- pages/{rel}" for rel in images) or "- (no rendered pages found)"
    return f"""You are reading one uploaded PFD job. The working directory is this job folder only.

Rendered pages:
{image_lines}

For every PDF page, open its overview image and update ONLY:
extract/pages/<page_key>/pfd_equipment.json

Rules:
- Record equipment from the printed legend and symbols: tag, name, and stream diamonds on lines that touch that equipment.
- inlet_streams and outlet_streams are the numbers inside stream diamonds on the connected lines. duty_inlet_streams and duty_outlet_streams are the same pairs, index by index, when you can see the direction.
- Stream diamonds matter for EVERY page type (reactors, exchangers, AND solids / conveyors / hoppers / feeders). Zoom in on each nozzle line and read the diamond number when it is printed.
- Capacity, duty, operating T/P, and design T/P in Excel are filled ONLY from these stream links + HMB. Empty inlet/outlet lists leave those design columns blank — so read every visible diamond you can.
- A stream id is the diamond number, never the equipment tag. M-103 is not stream 103.
- If you cannot read a diamond, leave that list empty. Do not invent tags, names, or numbers.
- A page that is only an HMB table has an empty equipment list.
- Read the title block into drawing_number, title, revision, and module_or_area when they are printed (Area-100 style).
- Replace OCR equipment that you cannot see on the drawing.
- Keep schema_version "1.0". Each equipment object needs tag, name, kind (or null), inlet_streams, outlet_streams, duty_inlet_streams, duty_outlet_streams.
- Do not edit hmb_streams.json. HMB numbers are already extracted.
- Do not create, edit, or fill any .xlsx file.
- Do not run build_equipment_list.py, build_kg.py, or any Excel writer. The server builds the workbook after you finish.
- When every page JSON is saved, stop.
"""


@asynccontextmanager
async def agent_lock(work_root: Path, on_wait) -> AsyncIterator[None]:
    """One local agent at a time, across API worker processes."""
    work_root.mkdir(parents=True, exist_ok=True)
    lock_path = work_root / LOCK_NAME
    announced = False
    while True:
        try:
            if lock_path.exists() and (time.time() - lock_path.stat().st_mtime) > STALE_LOCK_S:
                lock_path.unlink(missing_ok=True)
            fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            break
        except FileExistsError:
            if not announced:
                on_wait()
                announced = True
            await asyncio.sleep(3)
    try:
        yield
    finally:
        lock_path.unlink(missing_ok=True)


async def _model_for_plan(client, model_id: str):
    """Plus only runs included models when their fixed variant settings are sent."""
    from cursor_sdk import ModelSelection

    models = await client.list_models()
    chosen = next((item for item in models if item.id == model_id), None)
    if chosen is None:
        chosen = next((item for item in models if item.id == "composer-2.5"), None)
    if chosen is None and models:
        chosen = models[0]
    if chosen is None:
        return model_id
    default = next((variant for variant in chosen.variants if variant.is_default), None)
    params = tuple(default.params) if default is not None else ()
    return ModelSelection(id=chosen.id, params=params)


async def fill_equipment_json(work: Path) -> str:
    """Run one local agent. Returns the assistant's final text."""
    try:
        from cursor_sdk import AsyncClient, CursorAgentError, LocalAgentOptions
    except ImportError as exc:
        raise RuntimeError(
            "cursor-sdk is not installed in the pfd-el environment. "
            "Install the requirements.txt that includes cursor-sdk."
        ) from exc

    key = agent_api_key()
    model = agent_model()
    prompt = _prompt(work)
    started = time.time()
    try:
        async with await AsyncClient.launch_bridge(workspace=str(work)) as client:
            selection = await _model_for_plan(client, model)
            create = getattr(client, "create_agent", None) or client.agents.create
            async with await create(
                model=selection,
                api_key=key,
                name="pfd-equipment-extract",
                local=LocalAgentOptions(cwd=str(work)),
            ) as agent:
                run = await agent.send(prompt)
                result = await run.wait()
    except CursorAgentError as exc:
        retry = " Retry shortly." if getattr(exc, "is_retryable", False) else ""
        raise RuntimeError(
            f"Cursor agent did not start ({exc}). "
            "This uses your current plan's usage via CURSOR_API_KEY. "
            "If the plan allowance is finished, turn on on-demand usage or wait for the reset."
            + retry
        ) from exc

    status = getattr(result, "status", None)
    text = getattr(result, "result", None) or ""
    if status != "finished":
        code = getattr(result, "error_code", None) or ""
        message = getattr(result, "error_message", None) or ""
        raise RuntimeError(
            f"Cursor agent ended with status {status}. {code} {message} {str(text)[:1500]}".strip()
        )
    _require_valid_extracts(work, started)
    _sync_pages_index(work)
    return str(text)


def _require_valid_extracts(work: Path, started: float) -> None:
    import sys

    scripts = Path(__file__).resolve().parent / "skills" / "pfd-to-el" / "scripts"
    if str(scripts) not in sys.path:
        sys.path.insert(0, str(scripts))
    from pfd2el.models import PfdExtraction

    files = sorted((work / "extract" / "pages").glob("page_*/pfd_equipment.json"))
    if not files:
        raise RuntimeError("Cursor agent finished without writing pfd_equipment.json.")
    fresh = [path for path in files if path.stat().st_mtime >= started - 2]
    if not fresh:
        raise RuntimeError(
            "Cursor agent finished without updating pfd_equipment.json. "
            "The Excel was not built from an unread drawing."
        )
    for path in files:
        PfdExtraction.model_validate_json(path.read_text(encoding="utf-8"))


def _sync_pages_index(work: Path) -> None:
    """Copy drawing fields the agent wrote into pages_index for the Excel note."""
    index_path = work / "extract" / "pages_index.json"
    if not index_path.exists():
        return
    try:
        doc = json.loads(index_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return
    for row in doc.get("pages") or []:
        rel = row.get("pfd_json")
        if not rel:
            continue
        path = work / rel
        if not path.exists():
            continue
        try:
            pfd = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        row["drawing_number"] = pfd.get("drawing_number")
        row["title"] = pfd.get("title")
        row["equipment_count"] = len(pfd.get("equipment") or [])
    index_path.write_text(json.dumps(doc, indent=2), encoding="utf-8")

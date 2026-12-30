"""Cursor agent reader for the four HAZOP uploads."""

from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Any, Callable


def _pfd_el_agent():
    root = Path(__file__).resolve().parents[2] / "pfd-el"
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    import agent_extract
    return agent_extract


def agent_ready() -> bool:
    try:
        return bool(_pfd_el_agent().agent_api_key())
    except Exception:
        return False


def _prompt(rendered: dict[str, list[str]]) -> str:
    lines = []
    for kind, files in rendered.items():
        lines.append(f"{kind}:")
        for rel in files:
            lines.append(f"- {rel}")
    listing = "\n".join(lines)
    return f"""You are reading every uploaded document for one HAZOP study. The working directory is this job folder only.

Open and read every rendered document:
{listing}

Update ONLY extract/hazop_extract.json and the PFD equipment JSON files under pfd/extract/pages/<page>/pfd_equipment.json.
A draft of extract/hazop_extract.json is already there. Keep the same JSON structure.

Read:
- PFD: equipment tags and names, streams, inlet and outlet connectors, valves.
- P&ID: equipment, valves, instruments, lines, and the design pressure and design temperature printed under each equipment name.
- Colour-coded nodes on the P&ID: see below.
- Piping specification: each piping class with service, rating, material, design temperature and design pressure.
- Risk matrix: the numeric risk for each consequence and likelihood.

Colour-coded nodes (section color_nodes):
- An engineer may mark HAZOP nodes by drawing over P&ID lines with a colour. One colour is one node. Only use markings that are on the drawing. Never make up a node.
- If pid_nodes images are listed, the program found markings and color_nodes.nodes holds a draft for each colour. Check every draft against those images and correct it.
- If there are no pid_nodes images, look at the pid images. If a sheet does carry node markings, add a node for each colour with the same fields. If there is no marking, leave color_nodes.nodes empty. The server then builds the nodes itself.
- For each node list everything the marking runs through, on every sheet: equipment, valves (manual, check, control, shutdown and PSV), instruments and lines. Remove items that sit only on unmarked lines, such as an unmarked bypass or utility line. Add items the draft missed.
- Follow the marking across sheets. Where it reaches an off-page connector, find the same stream number on the sheet named in the connector and record it in connections as {{"from_page", "to_page", "number", "service"}}. If the marking stops there or the partner sheet is not marked, say so in review.
- Item fields: tag, page (page number in the uploaded P&ID), and x, y if already given. For a valve also set equipment (tag of the equipment it serves), side (inlet or outlet of that equipment), role (isolation, control, check, psv, bypass, drain or vent), fail (open or closed) and normally_closed when the drawing shows them. For an instrument also set alarms, a list of the marks printed beside its symbol (HH, H, L, LL).
- fail and normally_closed are different things. FC (fail closed) and FO (fail open) say where a valve goes when it loses air or power, and set only fail. normally_closed is true only when the valve stays shut in normal operation: the drawing prints NC, NNF, CSC, LC or "normally closed" beside that valve, or the valve sits on a bypass, drain or vent. Leave normally_closed false on control valves, check valves and every other valve that carries the normal flow.
- Keep color, hex, sheets and connectors. Put anything you could not read in review as a short sentence, and delete review sentences you have resolved.

Rules:
- Do not invent tags or values. Leave a value empty if you cannot read it.
- Keep interpreter "agent".
- Keep the pfd, pid, spec, matrix, paths and color_nodes sections. Do not copy coloured nodes into paths.nodes; the server does that.
- In paths.nodes, keep the inlet-to-outlet paths. Put P&ID design conditions in each path's pid.designs.
- Do not build the knowledge graph. The server builds kg/hazop_kg.json after you finish.
- Do not create or edit any .xlsx file.
- Do not run any pipeline script.
- When extract/hazop_extract.json is saved, stop.
"""


def run_agent(work: Path, rendered: dict[str, list[str]], progress: Callable[[str], None]) -> str:
    agent_extract = _pfd_el_agent()
    key = agent_extract.agent_api_key()
    model = agent_extract.agent_model()
    kg_path = work / "extract" / "hazop_extract.json"
    started = time.time()

    async def _go() -> str:
        from cursor_sdk import AsyncClient, CursorAgentError, LocalAgentOptions

        prompt = _prompt(rendered)
        try:
            async with await AsyncClient.launch_bridge(workspace=str(work)) as client:
                selection = await agent_extract._model_for_plan(client, model)
                create = getattr(client, "create_agent", None) or client.agents.create
                async with await create(
                    model=selection,
                    api_key=key,
                    name="hazop-document-kg",
                    local=LocalAgentOptions(cwd=str(work)),
                ) as agent:
                    run = await agent.send(prompt)
                    result = await run.wait()
        except CursorAgentError as exc:
            raise RuntimeError(f"Cursor agent did not start ({exc}).") from exc
        status = getattr(result, "status", None)
        text = getattr(result, "result", None) or ""
        if status != "finished":
            code = getattr(result, "error_code", None) or ""
            message = getattr(result, "error_message", None) or ""
            raise RuntimeError(f"Cursor agent ended with status {status}. {code} {message} {str(text)[:800]}".strip())
        return str(text)

    async def _locked() -> str:
        async with agent_extract.agent_lock(work.parent, lambda: progress("Waiting for the Cursor agent.")):
            progress("Cursor agent is reading the PFD, P&ID, piping specification and risk matrix.")
            return await _go()

    text = asyncio.run(_locked())
    if not kg_path.exists() or kg_path.stat().st_mtime < started - 2:
        raise RuntimeError("Cursor agent finished without updating extract/hazop_extract.json.")
    kg = json.loads(kg_path.read_text(encoding="utf-8"))
    if not isinstance(kg.get("pfd"), dict) or not (kg.get("pfd") or {}).get("equipment"):
        raise RuntimeError("Cursor agent wrote an extract with no PFD equipment.")
    kg["interpreter"] = "agent"
    kg_path.write_text(json.dumps(kg, indent=2, ensure_ascii=False), encoding="utf-8")
    pfd_pages = sorted((work / "pfd" / "extract" / "pages").glob("page_*/pfd_equipment.json"))
    if pfd_pages and not any(path.stat().st_mtime >= started - 2 for path in pfd_pages):
        raise RuntimeError("Cursor agent finished without updating the PFD equipment extract.")
    return text

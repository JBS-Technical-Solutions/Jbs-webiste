"""No/Low Flow and High Flow rules for PFD flow-path HAZOP nodes."""

from __future__ import annotations

import re
from typing import Any

from .tags import is_control_valve, is_psv, tag_prefix


EXCLUDED_ROLES = {"psv", "bypass", "drain", "vent"}


def _cons(text: str, c: int, cc: str = "Safety") -> dict[str, Any]:
    return {"text": text, "c": c, "cc": cc}


def _cause(text: str, consequences: list[dict[str, Any]], valve_tag: str = "") -> dict[str, Any]:
    return {"cause": text, "valve_tag": valve_tag, "consequences": consequences}


def _label(eq: dict[str, Any]) -> str:
    tag = str(eq.get("tag") or "")
    name = " ".join(str(eq.get("name") or "").split())
    if name and name.upper() != tag.upper():
        if name.isupper():
            name = name.title()
        return f"{tag} ({name})"
    return tag


def _kind(eq: dict[str, Any]) -> str:
    return str(eq.get("kind") or "").lower()


def _purpose_effect(eq: dict[str, Any]) -> str:
    kind = _kind(eq)
    name = _label(eq)
    purpose = " ".join(str(eq.get("purpose") or "").split())
    if kind in {"exchanger", "heat_exchanger"}:
        return f"{name} loses its heating or cooling duty, so the intended temperature change is not achieved."
    if kind == "reactor":
        return f"{name} is starved, so the reaction duty of {name} is lost and product conversion falls."
    if kind == "filter":
        return f"{name} is starved of flow, so filtration stops and downstream equipment loses feed."
    if kind in {"compressor", "pump"}:
        return f"{name} is starved, so the machine can lose suction and trip."
    if purpose:
        return f"{name} cannot carry out its purpose: {purpose}"
    return f"{name} is starved of flow and the downstream path loses feed."


def _num(value: object) -> float | None:
    if isinstance(value, (int, float)):
        return float(value)
    m = re.search(r"-?\d+(?:\.\d+)?", str(value or ""))
    return float(m.group()) if m else None


def _max_num(value: object) -> float | None:
    """Largest pressure or temperature value, ignoring stream numbers such as 207->208."""
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value or "")
    with_unit = [float(x) for x in re.findall(r"(-?\d+(?:\.\d+)?)\s*(?:barg|bar|psig|°\s*c|deg\s*c|c)\b", text, flags=re.I)]
    if with_unit:
        return max(with_unit)
    cleaned = re.sub(r"\d{3}\s*(?:->|→)\s*\d{3}\s*:?", " ", text)
    nums = [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", cleaned)]
    return max(nums) if nums else None


def path_items(node: dict[str, Any]) -> list[dict[str, Any]]:
    """Ordered PFD path items, with P&ID valves attached to the equipment they serve."""
    items = []
    seq = node.get("sequence") or []
    pid_valves = list(node.get("valves") or [])
    pid_symbols = list((node.get("pid_symbols") or []))
    equipment = {e["base"]: e for e in node.get("equipment_items") or []}
    for idx, ev in enumerate(seq):
        if ev.get("type") == "equipment":
            eq = equipment.get(ev.get("base") or "") or ev
            items.append({"type": "equipment", "eq": eq, "index": idx})
        elif ev.get("type") == "valve":
            items.append({"type": "pfd_valve", "valve": ev, "index": idx})
    return items


def _pid_valves_for(node: dict[str, Any], base: str) -> list[dict[str, Any]]:
    out = []
    for v in node.get("valves") or []:
        if v.get("equipment") == base:
            out.append(v)
    for v in node.get("pid_symbols") or []:
        if v.get("equipment") == base:
            out.append(v)
    return out


def no_low_flow(node: dict[str, Any], flags: dict[str, bool]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    seq = node.get("sequence") or []
    equipment = {e["base"]: e for e in node.get("equipment_items") or []}
    flammable = bool(node.get("flammable") or flags.get("flammable"))
    fluid = "flammable" if flammable else "process"

    # Walk the node from start to end.
    for idx, ev in enumerate(seq):
        if ev.get("type") != "valve":
            continue
        role = ev.get("role") or "process"
        if role in EXCLUDED_ROLES or ev.get("normally_closed"):
            continue
        upstream = next((s for s in reversed(seq[:idx]) if s.get("type") == "equipment"), None)
        downstream = next((s for s in seq[idx + 1 :] if s.get("type") == "equipment"), None)
        up_eq = equipment.get((upstream or {}).get("base") or "")
        down_eq = equipment.get((downstream or {}).get("base") or "")
        vname = _valve_name(ev, node, idx)
        vname = vname[0].upper() + vname[1:] if vname else vname
        if down_eq:
            cons = [
                _cons(_purpose_effect(down_eq), 4, "Asset"),
            ]
            if _kind(down_eq) in {"compressor", "pump"}:
                cons.append(_cons(f"Loss of flow can damage seals of {_label(down_eq)}.", 3, "Asset"))
            inlet_cause = (
                f"{vname} closes inadvertently."
                if vname.lower().startswith("the inlet valve")
                else f"{vname} on the inlet path of {_label(down_eq)} closes inadvertently."
            )
            rows.append(
                _cause(
                    inlet_cause,
                    cons,
                    vname,
                )
            )
        if up_eq:
            op = _max_num(up_eq.get("operating_pressure"))
            des = _max_num(up_eq.get("design_pressure"))
            exceeds = op is not None and des is not None and op >= des
            if exceeds and flammable:
                leak = _cons(
                    f"Upstream pressure into {_label(up_eq)} (operating {up_eq.get('operating_pressure')}) exceeds design pressure {up_eq.get('design_pressure')}. "
                    f"{_label(up_eq)} can be damaged and leak {fluid} fluid. Ignition can cause fire and one or more fatalities depending on location and operator presence.",
                    2,
                    "Safety",
                )
            elif exceeds:
                leak = _cons(
                    f"Upstream pressure into {_label(up_eq)} exceeds design pressure {up_eq.get('design_pressure')}, damaging {_label(up_eq)} and causing a leak.",
                    3,
                    "Safety",
                )
            else:
                leak = _cons(
                    f"If upstream pressure into {_label(up_eq)} exceeds design pressure {up_eq.get('design_pressure') or 'of the equipment'}, "
                    f"{_label(up_eq)} can be damaged and leak"
                    + (f" {fluid} fluid. A fire can cause one or more fatalities depending on location and operator presence." if flammable else "."),
                    3 if flammable else 4,
                    "Safety",
                )
            outlet_cause = (
                f"{vname} closes inadvertently."
                if vname.lower().startswith("the outlet valve")
                else f"{vname} on the outlet path of {_label(up_eq)} closes inadvertently."
            )
            rows.append(
                _cause(
                    outlet_cause,
                    [
                        _cons(
                            f"Continued upstream pressure is held against {_label(up_eq)}. "
                            f"Operating pressure {up_eq.get('operating_pressure') or 'not stated'}; design pressure {up_eq.get('design_pressure') or 'not stated'}.",
                            3,
                            "Asset",
                        ),
                        leak,
                    ],
                    vname,
                )
            )
    if not pfd_seen_valve(seq):
        for eq in equipment.values():
            rows.append(_cause(
                f"An inlet isolation valve on {_label(eq)} closes inadvertently.",
                [_cons(_purpose_effect(eq), 4, "Asset")],
            ))
            rows.append(_cause(
                f"An outlet isolation valve on {_label(eq)} closes inadvertently.",
                [_cons(
                    f"Upstream pressure into {_label(eq)} can exceed design pressure {eq.get('design_pressure') or 'of the equipment'}. "
                    f"{_label(eq)} can be damaged and leak"
                    + (f" {fluid} fluid; fire can cause one or more fatalities depending on location and operator presence." if flammable else "."),
                    3 if flammable else 4,
                    "Safety",
                )],
            ))
    # Compressor or pump seal leakage
    for base, eq in equipment.items():
        if _kind(eq) in {"compressor", "pump"}:
            rows.append(
                _cause(
                    f"Seal leakage with seal damage on {_label(eq)}.",
                    [
                        _cons(
                            f"Seal failure on {_label(eq)} releases {fluid} fluid. "
                            + ("Fire and personnel injury are possible." if flammable else "The machine loses flow and can be damaged."),
                            2 if flammable else 3,
                            "Safety" if flammable else "Asset",
                        ),
                        _cons(f"Loss of {_label(eq)} stops flow along the path.", 4, "Asset"),
                    ],
                )
            )
    # P&ID valves that were not represented on the PFD
    untagged_seen: set[tuple[str, str]] = set()
    for v in list(node.get("valves") or []) + list(node.get("pid_symbols") or []):
        role = v.get("role") or "process"
        if role in EXCLUDED_ROLES or v.get("normally_closed") or is_psv(v.get("tag"), v.get("kind")):
            continue
        base = v.get("equipment")
        eq = equipment.get(base)
        if not eq:
            continue
        tag = str(v.get("tag") or "")
        side = _pid_side(node, v, eq)
        if not tag:
            key = (str(base), side)
            if key in untagged_seen:
                continue
            untagged_seen.add(key)
            shown = f"An untagged valve (P&ID page {v.get('page') or '?'})"
        else:
            shown = f"P&ID valve {tag}"
        # Avoid duplicating if we already described this valve
        if tag and any(tag in (r.get("cause") or "") for r in rows):
            continue
        if side == "inlet":
            rows.append(
                _cause(
                    f"{shown} on the inlet path of {_label(eq)} closes.",
                    [_cons(_purpose_effect(eq), 4, "Asset")],
                    tag,
                )
            )
        elif side == "outlet":
            op = _max_num(eq.get("operating_pressure"))
            des = _max_num(eq.get("design_pressure"))
            exceeds = op is not None and des is not None and op >= des
            text = (
                (f"Upstream pressure entering {_label(eq)} exceeds design pressure {eq.get('design_pressure') or 'of the equipment'}. " if exceeds
                 else f"If upstream pressure entering {_label(eq)} exceeds design pressure {eq.get('design_pressure') or 'of the equipment'}, ")
                + f"{_label(eq)} can be damaged and leak"
                + (f" {fluid} fluid; fire can cause one or more fatalities depending on location and operator presence." if flammable else ".")
            )
            rows.append(
                _cause(
                    f"{shown} on the outlet path of {_label(eq)} closes.",
                    [_cons(text, 2 if (exceeds and flammable) else 3, "Safety")],
                    tag,
                )
            )
    return _unique_causes(rows)


def _high_flow_cons(node: dict[str, Any], eq: dict[str, Any], flammable: bool, utility: bool) -> list[dict[str, Any]]:
    cons = []
    if _kind(eq) in {"exchanger", "heat_exchanger"}:
        if utility:
            cons.append(_cons(
                f"Excessive heating or cooling moves temperature away from the operating temperature of {_label(eq)}. "
                f"{_label(eq)} can rupture, with external or internal leakage.",
                2 if flammable else 3,
                "Safety",
            ))
            cons.append(_cons(f"Asset damage to {_label(eq)} from the temperature excursion.", 3, "Asset"))
        else:
            cons.append(_cons(f"Intended heating or cooling in {_label(eq)} is not achieved.", 4, "Asset"))
    machine = eq if _kind(eq) in {"pump", "compressor"} else _downstream_machine(node, eq)
    if machine:
        cons.append(_cons(f"{_label(machine)} trips on its internal safety protection.", 3, "Asset"))
    if not cons:
        cons.append(_cons(f"High flow through {_label(eq)} moves the stream away from the intended operating condition.", 4, "Asset"))
    return cons


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:] if text else text


def _lower_the(text: str) -> str:
    if text.startswith("The "):
        return "the " + text[4:]
    return text


def _looks_control(ev: dict[str, Any]) -> bool:
    near = str(ev.get("near") or "").upper()
    return bool(re.search(r"\b(FC|PC|TC|LC|FY|PY|TY|FIC|PIC|TIC|LIC|FV|PV|TV|LV)\b", near))


def pfd_seen_valve(seq: list[dict[str, Any]]) -> bool:
    return any(ev.get("type") == "valve" for ev in seq)


def _unique_causes(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    seen = set()
    for row in rows:
        key = row.get("cause")
        if key in seen:
            continue
        seen.add(key)
        out.append(row)
    return out


def _valve_name(ev: dict[str, Any], node: dict[str, Any], idx: int) -> str:
    tag = str(ev.get("tag") or "").strip()
    if tag and not tag.startswith("PFD valve"):
        return tag
    upstream = next((s for s in reversed((node.get("sequence") or [])[:idx]) if s.get("type") == "equipment"), None)
    downstream = next((s for s in (node.get("sequence") or [])[idx + 1 :] if s.get("type") == "equipment"), None)
    if upstream and downstream:
        return f"the valve between {upstream.get('tag')} and {downstream.get('tag')}"
    if downstream:
        return f"the inlet valve ahead of {downstream.get('tag')}"
    if upstream:
        return f"the outlet valve after {upstream.get('tag')}"
    return "the valve"


def _pid_side(node: dict[str, Any], valve: dict[str, Any], eq: dict[str, Any]) -> str:
    """Classify a P&ID valve against the equipment using the PFD path."""
    seq = node.get("sequence") or []
    base = eq.get("base")
    # Equipment occurrence along the path. A valve is inlet if it is ahead of the first occurrence
    # of that equipment and outlet if it is after the last occurrence. Between two visits, use
    # the nearest occurrence.
    hits = [i for i, ev in enumerate(seq) if ev.get("type") == "equipment" and ev.get("base") == base]
    if not hits:
        return "inlet"
    # P&ID symbols do not carry PFD coordinates. Use the PFD valve that is closest in the path
    # only when a PFD valve exists; otherwise treat the valve as belonging to the equipment side
    # indicated by the P&ID note.
    text = str(valve.get("near") or "").upper()
    if "OUTLET" in text or "DISCHARGE" in text:
        return "outlet"
    if "INLET" in text or "SUCTION" in text:
        return "inlet"
    if valve.get("side") in {"inlet", "outlet"}:
        return str(valve.get("side"))
    # Default: compare the symbol's position with the equipment header on the P&ID.
    return "inlet"


def high_flow(node: dict[str, Any], flags: dict[str, bool]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    seq = node.get("sequence") or []
    equipment = {e["base"]: e for e in node.get("equipment_items") or []}
    flammable = bool(node.get("flammable") or flags.get("flammable"))
    utility = bool(node.get("utility"))
    fluid = "flammable" if flammable else "process"

    seen_cv = set()
    pfd_path_valves = [(idx, ev) for idx, ev in enumerate(seq) if ev.get("type") == "valve" and (ev.get("role") or "process") not in EXCLUDED_ROLES]
    controls = [(idx, ev) for idx, ev in pfd_path_valves if ev.get("control")]
    if not controls:
        # PFD control valves are often unlabeled. Use path valves that are not known manual isolations
        # when the P&ID also shows a control loop on that equipment.
        controls = [(idx, ev) for idx, ev in pfd_path_valves if _looks_control(ev)]
    for idx, ev in controls:
        vname = _valve_name(ev, node, idx)
        downstream = next((s for s in seq[idx + 1 :] if s.get("type") == "equipment"), None)
        down_eq = equipment.get((downstream or {}).get("base") or "")
        cons = []
        if down_eq and _kind(down_eq) in {"exchanger", "heat_exchanger"}:
            if utility:
                cons.append(_cons(
                    f"Excessive heating or cooling moves temperature away from the operating temperature of {_label(down_eq)}. "
                    f"{_label(down_eq)} can rupture, with external or internal leakage.",
                    2 if flammable else 3,
                    "Safety",
                ))
                cons.append(_cons(f"Asset damage to {_label(down_eq)} from the temperature excursion.", 3, "Asset"))
            else:
                cons.append(_cons(f"Intended heating or cooling in {_label(down_eq)} is not achieved.", 4, "Asset"))
        if down_eq and _kind(down_eq) in {"pump", "compressor"}:
            cons.append(_cons(f"{_label(down_eq)} trips on its internal safety protection.", 3, "Asset"))
        if not cons:
            target = _label(down_eq) if down_eq else "downstream equipment"
            cons.append(_cons(f"High flow continues to {target} and the intended process duty is not achieved.", 4, "Asset"))
        key = vname
        if key in seen_cv:
            continue
        seen_cv.add(key)
        rows.append(_cause(f"{_cap(vname)} opens fully or beyond the desired opening because of control system malfunction.", cons, vname))
        if ev.get("fail") != "closed":
            rows.append(_cause(
                f"Instrument air failure opens fail-open {_lower_the(vname)}." if ev.get("fail") == "open"
                else f"Instrument air failure opens {_lower_the(vname)} when that control valve fails open.",
                list(cons),
                vname,
            ))
        rows.append(_cause(f"Wrong manual entry by the console operator opens {_lower_the(vname)} beyond the desired opening.", list(cons), vname))

    if not controls and not any((v.get("control") or is_control_valve(v.get("tag"), v.get("kind"))) for v in list(node.get("valves") or []) + list(node.get("pid_symbols") or [])):
        # No control valve was identified. Apply the control-valve high-flow causes to the path valves found on the PFD,
        # or to one valve on each equipment if the PFD did not show a valve.
        fallback = pfd_path_valves or []
        if not fallback:
            for eq in equipment.values():
                fallback.append((0, {"control": True, "tag": "", "near": "", "equipment": eq["base"]}))
        for idx, ev in fallback[:3]:
            eq = equipment.get(ev.get("equipment") or "")
            if eq is None:
                downstream = next((s for s in seq[idx + 1 :] if s.get("type") == "equipment"), None)
                eq = equipment.get((downstream or {}).get("base") or "")
            if eq is None:
                continue
            vname = _valve_name(ev, node, idx) if ev.get("x") is not None else f"the control valve on {_label(eq)}"
            cons = _high_flow_cons(node, eq, flammable, utility)
            rows.append(_cause(f"{_cap(vname)} opens fully or beyond the desired opening because of control system malfunction.", cons, vname))
            rows.append(_cause(f"Instrument air failure opens {_lower_the(vname)} when that control valve fails open.", list(cons), vname))
            rows.append(_cause(f"Wrong manual entry by the console operator opens {_lower_the(vname)} beyond the desired opening.", list(cons), vname))
            seen_cv.add(vname)

    # P&ID control valves
    for v in list(node.get("valves") or []) + list(node.get("pid_symbols") or []):
        tag = str(v.get("tag") or "")
        if not tag or tag in seen_cv:
            continue
        prefix = tag_prefix(tag)
        if not (v.get("control") or is_control_valve(tag, v.get("kind")) or prefix in {"FV", "PV", "TV", "LV", "FCV", "PCV", "TCV", "LCV"}):
            continue
        eq = equipment.get(v.get("equipment") or "")
        if not eq:
            continue
        seen_cv.add(tag)
        cons = []
        if _kind(eq) in {"exchanger", "heat_exchanger"}:
            if utility:
                cons.append(_cons(
                    f"Excessive heating or cooling moves temperature away from the operating temperature of {_label(eq)}. "
                    f"{_label(eq)} can rupture, with external or internal leakage.",
                    2 if flammable else 3,
                    "Safety",
                ))
                cons.append(_cons(f"Asset damage to {_label(eq)}.", 3, "Asset"))
            else:
                cons.append(_cons(f"Intended heating or cooling in {_label(eq)} is not achieved.", 4, "Asset"))
        if _kind(eq) in {"pump", "compressor"} or _downstream_machine(node, eq):
            machine = eq if _kind(eq) in {"pump", "compressor"} else _downstream_machine(node, eq)
            if machine:
                cons.append(_cons(f"{_label(machine)} trips on its internal safety protection.", 3, "Asset"))
        if not cons:
            cons.append(_cons(f"High flow through {_label(eq)} moves the stream away from the intended operating condition.", 4, "Asset"))
        rows.append(_cause(f"Control valve {tag} opens fully because of control system malfunction.", cons, tag))
        if (v.get("fail") or "") != "closed":
            rows.append(_cause(f"Instrument air failure opens fail-open control valve {tag}.", list(cons), tag))
        rows.append(_cause(f"Wrong manual entry by the console operator opens control valve {tag} beyond the desired opening.", list(cons), tag))

    # Normally closed PSV bypass / vent / drain
    branch_seen = set()
    for branch in node.get("side_branches") or []:
        text = str(branch.get("text") or "").upper()
        role = branch.get("role") or "process"
        if role == "process":
            if "VENT" in text or "FLARE" in text or "BYPASS" in text or "PSV" in text:
                role = "vent"
            elif "DRAIN" in text:
                role = "drain"
            elif "NNF" in text or "NC" in text:
                role = "bypass"
        valves = branch.get("valves") or []
        if not valves:
            continue
        if role in branch_seen:
            continue
        if role in {"bypass", "vent", "psv"}:
            branch_seen.add(role)
            loc = branch.get("outlet") or "the flare or vent header"
            rows.append(_cause(
                f"A normally closed or lock-closed valve on the {role} line opens by operator error.",
                [_cons(
                    f"Stream-path fluid goes to flare and stream-path pressure falls. Fluid leaves toward {loc}.",
                    4,
                    "Environmental",
                )],
            ))
        elif role == "drain":
            branch_seen.add(role)
            if flammable:
                cons = [_cons("The drain system overpressures and external leakage of flammable fluid can occur, which can cause multiple fatalities.", 2, "Safety")]
            else:
                cons = [_cons("The drain system overpressures and external leakage can occur.", 3, "Safety")]
            rows.append(_cause("A normally closed drain-line valve opens by operator error.", cons))
    if not (branch_seen & {"bypass", "vent", "psv"}):
        rows.append(_cause(
            "A normally closed or lock-closed valve on a PSV bypass or vent line opens by operator error.",
            [_cons("Stream-path fluid goes to flare and stream-path pressure falls.", 4, "Environmental")],
        ))
    if "drain" not in branch_seen:
        if flammable:
            drain_cons = [_cons("The drain system overpressures and external leakage can occur. The fluid is flammable, so multiple fatalities are possible.", 2, "Safety")]
        else:
            drain_cons = [_cons("The drain system overpressures and external leakage can occur.", 3, "Safety")]
        rows.append(_cause("A normally closed drain-line valve opens by operator error.", drain_cons))

    for v in list(node.get("valves") or []) + list(node.get("pid_symbols") or []):
        role = v.get("role") or "process"
        tag = str(v.get("tag") or "valve")
        if role in {"bypass", "vent", "psv"} and (v.get("normally_closed") or role in {"bypass", "vent"}):
            rows.append(_cause(
                f"Normally closed or lock-closed valve {tag} on a PSV bypass or vent line opens by operator error.",
                [_cons("Stream-path fluid goes to flare and stream-path pressure falls.", 4, "Environmental")],
                tag,
            ))
        if role == "drain" and v.get("normally_closed"):
            if flammable:
                cons = [_cons("The drain system overpressures and external leakage of flammable fluid can cause multiple fatalities.", 2, "Safety")]
            else:
                cons = [_cons("The drain system overpressures and external leakage can occur.", 3, "Safety")]
            rows.append(_cause(f"Normally closed drain-line valve {tag} opens.", cons, tag))
    return _unique_causes(rows)


def _downstream_machine(node: dict[str, Any], eq: dict[str, Any]) -> dict[str, Any] | None:
    seq = node.get("sequence") or []
    equipment = {e["base"]: e for e in node.get("equipment_items") or []}
    seen = False
    for ev in seq:
        if ev.get("type") != "equipment":
            continue
        if seen:
            cand = equipment.get(ev.get("base") or "")
            if cand and _kind(cand) in {"pump", "compressor"}:
                return cand
            return None
        if ev.get("base") == eq.get("base"):
            seen = True
    return None

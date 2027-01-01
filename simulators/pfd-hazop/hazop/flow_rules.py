"""No/Low Flow and High Flow rules for PFD flow-path HAZOP nodes."""

from __future__ import annotations

import re
from typing import Any

from . import reference_rules as ref
from .detail import has_quantity, purpose_lost, system_name
from .reference import CONTROL_PREFIXES, Context, causes, consequences, join, opened, train_tags
from .tags import is_complete_loop_tag, is_control_valve, is_psv, tag_prefix


EXCLUDED_ROLES = {"psv", "bypass", "drain", "vent"}
_OVERLOAD = "Overloading of {}, leading to operation beyond its design capacity, with potential for equipment damage."


def _cons(text: str, c: int, cc: str = "Safety") -> dict[str, Any]:
    return {"text": text, "c": c, "cc": cc}


def _cause(text: str, consequences: list[dict[str, Any]], valve_tag: str = "") -> dict[str, Any]:
    return {"cause": text, "valve_tag": valve_tag, "consequences": consequences}


def _filter_plugs(node: dict[str, Any], eq: dict[str, Any]) -> dict[str, Any]:
    """One filter of a parallel bank plugs. All of them plugging together is less likely."""
    tag = str(eq.get("tag") or eq.get("base") or "")
    ctx = Context(node, eq)
    if len(ctx.letters) < 2:
        return _cause(
            f"{ctx.range_tag} plugs.",
            consequences(ctx, ref.NO, "plug") or [
                _cons(_purpose_effect(eq), 4, "Asset"),
                _cons(f"High differential pressure across {_label(eq)}, leading to reduced flow downstream, with potential for filter element damage.", 3, "Asset"),
            ],
            tag,
        )
    letters = "/".join(ctx.letters)
    bank = f"{ctx.base}{letters}"
    cause = (
        f"One of the filters {bank} plugs. Plugging of all the filters at the same time is less likely. "
        "Of the parallel trains, only the one with the same letter is affected."
    )
    found: list[dict[str, Any]] = []
    reactor = _train_unit(node, "reactor", ctx.letters)
    exchanger = _upstream_exchanger(node, eq, ctx.letters)
    if reactor:
        found.extend(_one_leg(consequences(Context(node, reactor, trains=ctx.letters[:1]), ref.NO, "starve")[:1], node, letters))
    if exchanger:
        found.extend(_one_leg(consequences(Context(node, exchanger, trains=ctx.letters[:1]), ref.NO, "starve")[:1], node, letters))
        found.append(_cons(
            f"One of the exchangers {exchanger.get('base')}{letters} is pressurized, because the plugged filter blocks the outlet of that leg, "
            "leading to potential overpressure of that exchanger.",
            3,
            "Asset",
        ))
    found.append(_plugged_leg(node, letters))
    return _cause(cause, join(found), tag)


def _train_unit(node: dict[str, Any], kind: str, letters: list[str]) -> dict[str, Any] | None:
    for item in node.get("equipment_items") or []:
        if _kind(item) != kind:
            continue
        own = Context(node, item).letters
        if own and set(letters) <= set(own):
            return item
    return None


def _upstream_exchanger(node: dict[str, Any], eq: dict[str, Any], letters: list[str]) -> dict[str, Any] | None:
    items = node.get("equipment_items") or []
    here = next((i for i, item in enumerate(items) if item.get("base") == eq.get("base")), len(items))
    found = None
    for item in items[:here]:
        if _kind(item) not in {"exchanger", "heat_exchanger"}:
            continue
        own = Context(node, item).letters
        if own and set(letters) <= set(own):
            found = item
    return found


def _one_leg(rows: list[dict[str, Any]], node: dict[str, Any], letters: str) -> list[dict[str, Any]]:
    kinds = {str(item.get("base") or ""): _kind(item) for item in node.get("equipment_items") or []}
    words = {"reactor": "reactors", "exchanger": "exchangers", "heat_exchanger": "exchangers", "filter": "filters"}
    out = []
    for row in rows:
        text = str(row.get("text") or "")

        def name(match: re.Match[str]) -> str:
            base = match.group(1)
            before = text[max(0, match.start() - 24) : match.start()]
            if "one of the " in before:
                return match.group(0)
            return f"one of the {words.get(kinds.get(base, ''), 'units')} {base}{letters}"

        text = re.sub(r"\b([A-Z]{1,5}-\d{3,6})[A-Z]\b", name, text)
        text = text.replace(
            "Release of ammonia into the combustion jacket, with potential for fire and personnel injury.",
            "Release of ammonia and hydrogen into the combustion jacket, which can raise the temperature much higher than the design temperature, with potential for external leakage to atmosphere and external fire.",
        )
        out.append({**row, "text": text})
    return out


def _plugged_leg(node: dict[str, Any], letters: str) -> dict[str, Any]:
    tags = [str(item.get("tag") or "") for item in node.get("instruments") or []]
    meter = next((tag for tag in tags if re.fullmatch(r"FIC-\d+", tag)), "") or "the total flow controller"
    banks = []
    for item in node.get("equipment_items") or []:
        kind = _kind(item)
        base = str(item.get("base") or "")
        blob = " ".join(str(item.get(key) or "") for key in ("tag", "name", "purpose"))
        if kind in {"exchanger", "reactor", "heat_exchanger"} and base and re.search(rf"{re.escape(base)}[A-Z]", blob):
            banks.append(f"{base}{letters}")
    path = f" through {' and '.join(banks)}" if banks else ""
    return _cons(
        f"Flow stops in the leg where the filter is plugged. Flow in the other legs may rise so that {meter} still passes the same total flow, "
        f"with higher flow{path} in those legs. Otherwise the other legs keep the same flow and the effect stays in the plugged leg.",
        4,
        "Asset",
    )


def _label(eq: dict[str, Any]) -> str:
    tag = str(eq.get("tag") or "")
    name = " ".join(str(eq.get("name") or "").split())
    if name and name.upper() != tag.upper():
        if name.isupper():
            name = re.sub(r"\b(Hp|Lp|Mp|Ko|Nh3|N2|H2|Co2)\b", lambda m: m.group().upper(), name.title())
        return f"{tag} ({name})"
    return tag


def _kind(eq: dict[str, Any]) -> str:
    return str(eq.get("kind") or "").lower()


def _purpose_effect(eq: dict[str, Any]) -> str:
    kind = _kind(eq)
    name = _label(eq)
    purpose = " ".join(str(eq.get("purpose") or "").split())
    if kind in {"exchanger", "heat_exchanger"}:
        return f"Loss of flow through {name}, leading to loss of heating or cooling duty, with potential for production loss."
    if kind == "reactor":
        return f"Loss of feed to {name}, leading to loss of conversion, with potential for production loss."
    if kind == "filter":
        return f"Loss of flow through {name}, leading to loss of feed to downstream equipment, with potential for production loss."
    if kind in {"compressor", "pump"}:
        return f"Loss of suction flow to {name}, leading to loss of delivery, with potential for production loss."
    purpose = re.split(r"(?<=[a-z)])\.\s+", purpose, maxsplit=1)[0]
    if purpose and not has_quantity(purpose):
        return f"Loss of flow through {name}, leading to loss of its function ({purpose.rstrip('.')}), with potential for production loss."
    return f"Loss of flow through {name}, leading to loss of feed to downstream equipment, with potential for production loss."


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


def _elsewhere(node: dict[str, Any], eq: dict[str, Any], valve: str, *, below: str, above: str, deviation: str = ref.NO, trains: list[str] | None = None) -> list[dict[str, Any]]:
    """The worst effect of the same cause on each heater, reactor and machine further along or back on the path.

    below and above name what happens to a machine after and before the valve. Heaters and reactors lose or gain flow in both cases.
    """
    items = node.get("equipment_items") or []
    here = next((i for i, item in enumerate(items) if item.get("base") == eq.get("base")), 0)
    out = []
    for i, item in enumerate(items):
        ctx = Context(node, item, valve=valve, trains=trains)
        if i == here or ctx.family not in {"heater", "reactor", "pump", "compressor"}:
            continue
        happened = above if i < here and ctx.family in {"pump", "compressor"} else below
        serious = [c for c in consequences(ctx, deviation, happened) if c["cc"] == "Safety"]
        if serious:
            out.append(min(serious, key=lambda c: c["c"]))
    return out


def _starved(node: dict[str, Any], eq: dict[str, Any], valve: str = "", *, slow: bool = False, trains: list[str] | None = None) -> list[dict[str, Any]]:
    """Flow into the equipment stops. slow=True when a low flow is also possible, not only a full stop."""
    known = consequences(Context(node, eq, valve=valve, trains=trains), ref.NO, "starve lowflow" if slow else "starve")
    further = _elsewhere(node, eq, valve, below="starve", above="blocked", trains=trains)
    if known:
        return join(further, known)
    cons = [_cons(_purpose_effect(eq), 4, "Asset")]
    if _kind(eq) in {"compressor", "pump"}:
        cons.append(_cons(f"Dry running of {_label(eq)}, leading to seal overheating, with potential for equipment damage.", 3, "Asset"))
    return join(further, cons)


def _blocked(node: dict[str, Any], eq: dict[str, Any], flammable: bool, fluid: str, valve: str = "", trains: list[str] | None = None) -> list[dict[str, Any]]:
    """The outlet of the equipment is closed."""
    ctx = Context(node, eq, side="outlet", valve=valve, trains=trains)
    own = join(consequences(ctx, ref.NO, "blocked"), consequences(ctx, ref.MORE_P, "blocked"))
    return join(own, _elsewhere(node, eq, valve, below="starve", above="blocked", trains=trains)) or _outlet_consequences(eq, flammable, fluid)


def _opened(node: dict[str, Any], eq: dict[str, Any], valve: str, side: str) -> list[dict[str, Any]]:
    """A control valve on the equipment opens too far."""
    cons = opened(Context(node, eq, side=side, valve=valve))
    machine = _downstream_machine(node, eq)
    if cons and machine and _kind(eq) not in {"pump", "compressor"}:
        cons.append(_cons(_OVERLOAD.format(_label(machine)), 3, "Asset"))
    return join(cons, _elsewhere(node, eq, valve, below="open", above="", deviation=ref.HIGH)) if cons else []


def _node_stops(node: dict[str, Any]) -> list[dict[str, Any]]:
    """The feed of the whole node stops: what the system, the area and the facility lose."""
    items = node.get("equipment_items") or []
    if not items or node.get("utility"):
        return []
    first, last = Context(node, items[0]), Context(node, items[-1], side="outlet").words()
    lost = purpose_lost(node, [first.fluid, last["product"]])
    if first.fire_side or not lost:
        return []
    return [_cons(f"Loss of {last['product']} supply to {last['next']}, leading to shutdown of {system_name(node)}. {lost}", 4, "Asset")]


def _all_trains(node: dict[str, Any], eq: dict[str, Any], bank: list[dict[str, Any]], side: str, flammable: bool, fluid: str) -> dict[str, Any] | None:
    """Every valve of a parallel bank closes at the same time. None when the bank does not serve parallel trains."""
    tags = sorted(str(v.get("tag")) for v in bank)
    trains = [tag[-1] for tag in tags]
    ctx = Context(node, eq, side=side, trains=trains)
    if len(tags) < 2 or ctx.trains != trains:
        return None
    names = train_tags(tags)[0]
    whole = ctx.trains == ctx.letters
    cons = _blocked(node, eq, flammable, fluid, names, trains) if side == "outlet" else _starved(node, eq, names, trains=trains)
    worst = min((c for c in cons if c["cc"] == "Safety" and c["c"] <= 3), key=lambda c: c["c"], default=None)
    if worst:
        # Three or more units fail together, so the event is one rank more severe than in one train.
        hit = "both trains" if len(tags) == 2 else "all trains" if whole else "these trains"
        more = {**worst, "c": max(1, worst["c"] - int(len(tags) > 2)), "text": f"{worst['text']} Simultaneous occurrence in {hit} increases the scale of the event."}
        cons = [more if c is worst else c for c in cons]
    last = Context(node, (node.get("equipment_items") or [eq])[-1], side="outlet").words()
    product, place = last["product"], last["next"]
    end = ", with potential for production loss."
    if ctx.fire_side or node.get("utility"):
        stop = f"leading to shutdown of the unit{end}" if whole else f"leading to overloading of the remaining trains{end}"
    elif whole:
        lost = purpose_lost(node, [ctx.fluid, product])
        stop = f"leading to loss of {product} supply to {place} and shutdown of {system_name(node)}" + (f". {lost}" if lost else end)
    else:
        stop = f"leading to reduced {product} supply to {place}{end}"
    cons = join(cons, [{
        **_cons(f"Simultaneous loss of {'all parallel trains' if whole else 'trains ' + '/'.join(trains)}, {stop}", 3, "Asset"),
        "recommend": [f"Confirm which single faults, such as instrument-air loss or a shared trip signal, can close {names} together."],
    }])
    if whole and side == "inlet":
        cons = join(cons, [{
            **_cons(f"Blockage of all {ctx.fluid} flow paths, leading to pressure build-up upstream of {names} up to the shut-in pressure of the source, with potential for damage to the supply line.", 4, "Asset"),
            "recommend": [f"Confirm that the line ahead of {names} is rated for the shut-in pressure of the source."],
        }])
    air = all(v.get("fail") == "closed" for v in bank)
    example = "loss of instrument air or a shared trip signal" if air else "a shared trip signal or control-system fault"
    return _cause(f"All of {names} close at the same time, for example on {example}.", cons, tags[-1])


def _on_header(node: dict[str, Any], eq: dict[str, Any], tag: str) -> bool:
    """A valve without a train letter ahead of the first equipment carries the whole feed."""
    first = next(iter(node.get("equipment_items") or []), {})
    return eq.get("base") == first.get("base") and not re.search(r"\d[A-Z]$", tag)


def no_low_flow(node: dict[str, Any], flags: dict[str, bool]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    equipment = {e["base"]: e for e in node.get("equipment_items") or []}
    flammable = bool(node.get("flammable") or flags.get("flammable"))
    fluid = "flammable" if flammable else "process"
    placed = _placed_valves(node)
    written: set[str] = set()
    banks: dict[tuple[str, str, str], list[dict[str, Any]]] = {}

    for valve in placed:
        role = valve.get("role") or "process"
        if role in EXCLUDED_ROLES or valve.get("normally_closed") or is_psv(valve.get("tag"), valve.get("kind")):
            continue
        tag = str(valve.get("tag") or "")
        if not is_complete_loop_tag(tag) or tag in written:
            continue
        eq = _equipment_for_valve(equipment, valve)
        if not eq:
            continue
        side = _pid_side(node, valve, eq)
        prefix = tag_prefix(tag)
        written.add(tag)
        if prefix in {"CK", "NRV"} or role == "check":
            rows.append(_cause(
                f"{tag} sticks closed.",
                _blocked(node, eq, flammable, fluid, tag) if side == "outlet" else join(_starved(node, eq, tag), _node_stops(node) if _on_header(node, eq, tag) else []),
                tag,
            ))
            continue
        if re.search(r"\d[A-Z]$", tag) and prefix in CONTROL_PREFIXES | {"XV", "SDV", "AV", "MOV"}:
            banks.setdefault((tag[:-1], str(eq.get("base") or ""), side), []).append(valve)
        if side == "outlet":
            rows.append(_cause(
                _closure_cause(tag, valve, node, eq, side="outlet"),
                _blocked(node, eq, flammable, fluid, tag),
                tag,
            ))
            continue
        cause = _closure_cause(tag, valve, node, eq, side="inlet")
        rows.append(_cause(cause, join(_starved(node, eq, tag, slow=is_control_valve(tag)), _node_stops(node) if _on_header(node, eq, tag) else []), tag))

    for (_stem, base, side), bank in banks.items():
        together = _all_trains(node, equipment[base], bank, side, flammable, fluid) if base in equipment else None
        if together:
            rows.append(together)

    # Equipment-specific causes that do not depend on a valve tag.
    feed = " ".join(str(node.get("feed") or "feed").split()) or "feed"
    rows.append(_cause(
        f"Loss of {node.get('supply') or f'{feed} supply from the header'}.",
        join(_starved(node, next(iter(equipment.values())), slow=True), _node_stops(node))
        if equipment
        else [_cons("Loss of feed to the node, leading to loss of flow through downstream equipment, with potential for production loss.", 4, "Asset")],
    ))
    for eq in equipment.values():
        kind = _kind(eq)
        if kind == "filter" or str(eq.get("base") or "").startswith("F-"):
            rows.append(_filter_plugs(node, eq))
        if kind in {"compressor", "pump"}:
            rows.append(_cause(
                f"{_label(eq)} trips.",
                consequences(Context(node, eq), ref.NO, "trip") or [
                    _cons(f"Loss of {_label(eq)}, leading to loss of flow to downstream equipment, with potential for production loss.", 4, "Asset"),
                    _cons(f"Sudden stop of {_label(eq)} under pressure, leading to reverse flow or pressure surge, with potential for equipment damage.", 3, "Asset"),
                ],
                str(eq.get("tag") or ""),
            ))
            rows.append(_cause(
                f"Seal leakage with seal damage on {_label(eq)}.",
                [
                    _cons(
                        f"Seal failure on {_label(eq)}. {Context(node, eq).words()['loc_own']}" if flammable
                        else f"Seal failure on {_label(eq)}, leading to reduced delivery, with potential for equipment damage.",
                        2 if flammable else 3,
                        "Safety" if flammable else "Asset",
                    ),
                    _cons(f"Loss of {_label(eq)}, leading to loss of flow to downstream equipment, with potential for production loss.", 4, "Asset"),
                ],
            ))

    for eq in equipment.values():
        ctx = Context(node, eq)
        for mode, text in causes(ctx, ref.NO):
            rows.append(_cause(text, consequences(ctx, ref.NO, mode), str(eq.get("tag") or "")))

    items = node.get("equipment_items") or []
    if items:
        last = items[-1]
        outlet_tags = [
            str(v.get("tag"))
            for v in placed
            if _same_equipment(v, last) and _pid_side(node, v, last) == "outlet" and is_complete_loop_tag(v.get("tag"))
        ]
        if not outlet_tags:
            rows.append(_cause(
                f"Outlet of {_label(last)} is blocked.",
                _blocked(node, last, flammable, fluid),
            ))
    return _unique_causes(rows)


def distinguish_outlets(node: dict[str, Any], causes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """A valve ahead of a branch can block the whole outlet. A valve past that branch cannot."""
    branches = list(node.get("branch_valves") or (node.get("color_node") or {}).get("branch_valves") or [])
    if not branches:
        return causes
    valves = {str(v.get("tag") or ""): v for v in [*(node.get("valves") or []), *(node.get("pid_symbols") or [])]}
    equipment = {str(e.get("base") or ""): e for e in node.get("equipment_items") or []}
    spots = {str(e.get("base") or e.get("tag") or ""): e for e in (node.get("color_node") or {}).get("equipment") or []}
    out = []
    for cause in causes:
        tag = str(cause.get("valve_tag") or "")
        said = str(cause.get("cause") or "").lower()
        valve = valves.get(tag) or {}
        eq = equipment.get(str(valve.get("equipment") or ""))
        closing = "closure" in said or "fails closed" in said or "closes" in said
        # An upstream cause can name the valve that blocks the path. Its consequences stay on that upstream equipment.
        if "path from" in said and "is blocked" in said:
            out.append(cause)
            continue
        if not closing or not eq or _pid_side(node, valve, eq) != "outlet" or valve.get("x") is None:
            out.append(cause)
            continue
        branch = _open_branch(valve, eq, spots.get(str(eq.get("base") or "")), branches)
        if branch:
            out.append({**cause, "consequences": [_alternate_path(node, eq, branch)]})
            continue
        if _branch_after(valve, eq, spots.get(str(eq.get("base") or "")), branches):
            out.append({**cause, "consequences": _whole_outlet(node, eq, tag, cause.get("consequences") or [])})
            continue
        out.append(cause)
    return out


def _xy(item: dict[str, Any] | None) -> tuple[float, float] | None:
    if not item or item.get("x") is None or item.get("y") is None:
        return None
    return float(item["x"]), float(item["y"])


def _open_branch(valve: dict[str, Any], eq: dict[str, Any], spot: dict[str, Any] | None, branches: list[dict[str, Any]]) -> str:
    """The first branch valve the flow can still reach when this outlet valve is closed."""
    ahead = _branches_before(valve, eq, spot, branches)
    return str(ahead[0].get("tag") or "") if ahead else ""


def _branch_after(valve: dict[str, Any], eq: dict[str, Any], spot: dict[str, Any] | None, branches: list[dict[str, Any]]) -> bool:
    here = _xy(valve)
    origin = _xy(spot) or _xy(eq)
    if not here or not origin:
        return False
    direction = 1 if here[0] >= origin[0] else -1
    for branch in branches:
        point = _xy(branch)
        if not point or int(branch.get("page") or 0) != int(valve.get("page") or 0):
            continue
        if abs(point[1] - here[1]) < 80:
            continue
        if (point[0] - here[0]) * direction > 0:
            return True
    return False


def _branches_before(valve: dict[str, Any], eq: dict[str, Any], spot: dict[str, Any] | None, branches: list[dict[str, Any]]) -> list[dict[str, Any]]:
    here = _xy(valve)
    origin = _xy(spot) or _xy(eq)
    if not here or not origin:
        return []
    direction = 1 if here[0] >= origin[0] else -1
    found = []
    for branch in branches:
        point = _xy(branch)
        if not point or int(branch.get("page") or 0) != int(valve.get("page") or 0):
            continue
        if abs(float(branch.get("line_y") or here[1]) - here[1]) > 25:
            continue
        past_equipment = (point[0] - origin[0]) * direction > 8
        before_valve = (here[0] - point[0]) * direction > 0
        if past_equipment and before_valve:
            found.append(branch)
    found.sort(key=lambda b: abs(float(b["x"]) - origin[0]))
    return found


def _alternate_path(node: dict[str, Any], eq: dict[str, Any], branch: str) -> dict[str, Any]:
    fluid = Context(node, eq, side="outlet").fluid or "process"
    reactor = _reactor_name(node)
    trip = f" and {reactor} does not trip on high pressure" if reactor else ""
    return _cons(
        f"Closure of this valve stops flow on the main path from {_label(eq)}. {fluid[:1].upper() + fluid[1:]} flow can still go through {branch}, "
        f"so the outlet is not completely blocked{trip}.",
        4,
        "Asset",
    )


def _whole_outlet(node: dict[str, Any], eq: dict[str, Any], tag: str, consequences: list[dict[str, Any]]) -> list[dict[str, Any]]:
    kept = [c for c in consequences if re.search(r"pressure|overpressure", str(c.get("text") or ""), re.I)]
    fluid = Context(node, eq, side="outlet").fluid or "process"
    reactor = _reactor_name(node)
    trip = f" and {reactor}" if reactor else ""
    ending = f"leading to a high-pressure trip of the reactor." if reactor else "leading to high pressure upstream."
    kept.append(_cons(
        f"Closure of {tag} blocks the complete {fluid} flow from {_label(eq)}. Pressure rises back through {_label(eq)}{trip}, {ending}",
        4,
        "Asset",
    ))
    return kept or consequences


def _reactor_name(node: dict[str, Any]) -> str:
    for item in node.get("equipment_items") or []:
        if _kind(item) == "reactor":
            return Context(node, item).range_tag
    return ""


def _high_flow_cons(node: dict[str, Any], eq: dict[str, Any], flammable: bool, utility: bool, *, own_only: bool = False) -> list[dict[str, Any]]:
    """General consequences of high flow, for equipment that the reference workbook does not cover."""
    cons = []
    if _kind(eq) in {"exchanger", "heat_exchanger"}:
        if utility:
            cons.append(_cons(f"Excess heating or cooling in {_label(eq)}, leading to a temperature excursion and potential rupture. {Context(node, eq).words()['loc']}", 2 if flammable else 3, "Safety"))
            cons.append(_cons(f"Temperature excursion in {_label(eq)}, leading to thermal stress, with potential for equipment damage.", 3, "Asset"))
        else:
            cons.append(_cons(f"Excess flow through {_label(eq)}, leading to insufficient heating or cooling, with potential for off-spec product.", 4, "Asset"))
    machine = eq if _kind(eq) in {"pump", "compressor"} else None if own_only else _downstream_machine(node, eq)
    if machine:
        cons.append(_cons(_OVERLOAD.format(_label(machine)), 3, "Asset"))
    if not cons:
        cons.append(_cons(f"Excess flow through {_label(eq)}, leading to operation outside the intended conditions, with potential for off-spec product.", 4, "Asset"))
    return cons


def _fluid_at(node: dict[str, Any], equipment: dict[str, dict[str, Any]], valve: dict[str, Any]) -> str:
    return Context(node, _equipment_for_valve(equipment, valve) or next(iter(equipment.values()), {})).fluid


def review_notes(node: dict[str, Any]) -> list[str]:
    """What the P&ID did not show for this node. These notes go to the review list and stay out of the worksheet rows."""
    items = node.get("equipment_items") or []
    if node.get("kind") != "path" or not items:
        return []
    placed = _placed_valves(node)
    notes = []
    for eq, side, where in ((items[0], "inlet", "Inlet isolation valve tag ahead of"), (items[-1], "outlet", "Outlet isolation valve tag after")):
        if not any(_same_equipment(v, eq) and _pid_side(node, v, eq) == side for v in placed):
            notes.append(f"{where} {_label(eq)} was not read on the P&ID. Check whether one exists.")
    controls = [v for v in placed if tag_prefix(v.get("tag")) in CONTROL_PREFIXES or (v.get("control") and tag_prefix(v.get("tag")) not in {"XV", "HV", "CK", "NRV", "PSV", "PRV"})]
    on_pfd = any(ev.get("type") == "valve" and ev.get("control") and tag_prefix(ev.get("tag")) in CONTROL_PREFIXES for ev in node.get("sequence") or [])
    if not controls and not on_pfd:
        notes.append(f"No control valve tag was read on the P&ID for {_label(items[0])}. High Flow is assessed without a valve tag.")
    unread = [str(v.get("tag")) for v in controls if not v.get("fail")]
    if unread:
        notes.append(f"Fail position of {', '.join(train_tags(unread))} was not read on the P&ID. Check it against the instrument air failure rows.")
    if not any((v.get("role") in {"vent", "psv"}) or (v.get("role") in {"bypass", "drain"} and v.get("normally_closed")) for v in placed):
        notes.append("No bypass, vent or drain valve tag was read on the P&ID. Check for normally closed branch valves that could be opened in error.")
    return notes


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


_CAUSE_TAG = re.compile(r"\b([A-Z]{1,5}-\d{3,5}[A-Z]?)\b")


def _base_of(tag: object) -> str:
    m = re.match(r"^([A-Z]{1,4}-\d{3,5})", str(tag or "").upper().replace(" ", ""))
    return m.group(1) if m else ""


def _flow_ranks(node: dict[str, Any]) -> dict[str, int]:
    """Place of each valve and equipment along the node, from the feed to the outlet."""
    ranks: dict[str, int] = {}
    step = 1
    valves = [v for v in list(node.get("valves") or []) + list(node.get("pid_symbols") or []) if v.get("tag")]

    def place(tag: object, rank: int) -> None:
        text = str(tag or "").upper().replace(" ", "")
        if text and text not in ranks:
            ranks[text] = rank
        base = _base_of(text)
        if base and base not in ranks:
            ranks[base] = rank

    occurrences = [ev for ev in node.get("sequence") or [] if ev.get("type") == "equipment"]
    if not occurrences:
        occurrences = [{"base": e.get("base"), "tag": e.get("tag")} for e in node.get("equipment_items") or []]
    last_at = {str(ev.get("base") or ""): i for i, ev in enumerate(occurrences)}
    placed: set[str] = set()

    def along(valve: dict[str, Any]) -> tuple:
        return (int(valve.get("page") or 0), float(valve.get("x") or 0), float(valve.get("y") or 0), str(valve.get("tag") or ""))

    def in_drawing_order(group: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Left to right, or top to bottom when the valves sit in a vertical bank."""
        if len(group) < 2:
            return list(group)
        xs = [float(v.get("x") or 0) for v in group]
        ys = [float(v.get("y") or 0) for v in group]
        # A parallel bank shares one place on the line. A long run of valves does not.
        vertical = (max(xs) - min(xs)) <= 40 and (max(ys) - min(ys)) > (max(xs) - min(xs))

        def key(valve: dict[str, Any]) -> tuple:
            axis = float(valve.get("y") or 0) if vertical else float(valve.get("x") or 0)
            other = float(valve.get("x") or 0) if vertical else float(valve.get("y") or 0)
            return (int(valve.get("page") or 0), axis, other, str(valve.get("tag") or ""))

        ordered = sorted(group, key=key)
        # Parallel trains of one loop stay together, A then B then C.
        out: list[dict[str, Any]] = []
        used: set[str] = set()
        for valve in ordered:
            tag = str(valve.get("tag") or "")
            if tag in used:
                continue
            train = re.match(r"^(.+\d)([A-Z])$", tag)
            mates = [
                other for other in ordered
                if train and re.match(r"^" + re.escape(train.group(1)) + r"[A-Z]$", str(other.get("tag") or ""))
            ]
            if train and len(mates) > 1:
                for mate in sorted(mates, key=lambda m: str(m.get("tag") or "")):
                    out.append(mate)
                    used.add(str(mate.get("tag") or ""))
            else:
                out.append(valve)
                used.add(tag)
        return out

    seen_in: set[str] = set()
    for i, ev in enumerate(occurrences):
        base = str(ev.get("base") or "")
        if base and base not in seen_in:
            inlet = [v for v in valves if _base_of(v.get("equipment")) == base and str(v.get("side") or "inlet") != "outlet"]
            for valve in in_drawing_order(inlet):
                tag = str(valve.get("tag") or "")
                if tag in placed:
                    continue
                place(tag, step)
                placed.add(tag)
                step += 1
            seen_in.add(base)
        place(ev.get("tag") or base, step)
        place(base, step)
        step += 1
        if base and last_at.get(base) == i:
            outlet = [v for v in valves if _base_of(v.get("equipment")) == base and str(v.get("side") or "") == "outlet"]
            for valve in in_drawing_order(outlet):
                tag = str(valve.get("tag") or "")
                if tag in placed:
                    continue
                place(tag, step)
                placed.add(tag)
                step += 1
    for valve in in_drawing_order(valves):
        tag = str(valve.get("tag") or "")
        if tag not in placed:
            place(tag, step)
            placed.add(tag)
            step += 1
    return ranks


def order_valves(node: dict[str, Any]) -> None:
    """Put node valves in flow order so the first causes use the valves the flow meets first."""
    ranks = _flow_ranks(node)
    valves = list(node.get("valves") or [])
    valves.sort(key=lambda v: ranks.get(str(v.get("tag") or "").upper().replace(" ", ""), 10_000))
    node["valves"] = valves


def order_causes(node: dict[str, Any], causes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Causes in the order the flow meets each valve or equipment. Same item keeps its own cause order."""
    ranks = _flow_ranks(node)
    end = (max(ranks.values()) if ranks else 0) + 1

    def rank_of(cause: dict[str, Any]) -> int:
        tag = str(cause.get("valve_tag") or "").upper().replace(" ", "")
        if tag in ranks:
            return ranks[tag]
        base = _base_of(tag)
        if base in ranks:
            return ranks[base]
        text = str(cause.get("cause") or "")
        found = [_CAUSE_TAG.search(text.upper())]
        hit = found[0].group(1) if found[0] else ""
        if hit in ranks:
            return ranks[hit]
        if _base_of(hit) in ranks:
            return ranks[_base_of(hit)]
        low = text.lower()
        if low.startswith("loss of") or " ahead of " in low or low.startswith("inlet "):
            return 0
        return end

    return [cause for _i, cause in sorted(enumerate(causes), key=lambda pair: (rank_of(pair[1]), pair[0]))]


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
    if is_complete_loop_tag(tag):
        return tag
    return ""


def _placed_valves(node: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    seen = set()
    for valve in list(node.get("valves") or []) + list(node.get("pid_symbols") or []):
        tag = str(valve.get("tag") or "")
        if not is_complete_loop_tag(tag) or tag in seen:
            continue
        if _off_node_service(node, valve):
            continue
        seen.add(tag)
        out.append(valve)
    return out


def _off_node_service(node: dict[str, Any], valve: dict[str, Any]) -> bool:
    if node.get("color"):
        return False  # The marking on the P&ID already decided what is in the node.
    near = str(valve.get("near") or "").upper()
    service = f"{node.get('feed') or ''} {node.get('outlet') or ''}".upper()
    nitrogen_node = "NITROGEN" in service or bool(re.search(r"\bN2\b", service))
    cooling_node = bool(re.search(r"\bCWS\b|\bCWR\b|COOLING", service))
    if not nitrogen_node and (valve.get("service") == "nitrogen" or re.search(r"NITROGEN|\bN2\b", near)):
        return True
    if not nitrogen_node and not cooling_node and "A1G-NI" in near and not re.search(r"\bCWS\b|\bCWR\b", near):
        return True
    if cooling_node and not re.search(r"\bCWS\b|\bCWR\b|COOLING", near):
        return True
    if not cooling_node and re.search(r"\bCWS\b|\bCWR\b", near):
        return True
    return False


def _same_equipment(valve: dict[str, Any], eq: dict[str, Any]) -> bool:
    base = str(eq.get("base") or "")
    owned = str(valve.get("equipment") or "")
    return bool(base) and (owned == base or owned.startswith(base) or base.startswith(owned))


def _equipment_for_valve(equipment: dict[str, dict[str, Any]], valve: dict[str, Any]) -> dict[str, Any] | None:
    owned = str(valve.get("equipment") or "")
    if owned in equipment:
        return equipment[owned]
    for base, eq in equipment.items():
        if owned == base or owned.startswith(base) or base.startswith(owned):
            return eq
    return None


def _bypass_tags(node: dict[str, Any], eq: dict[str, Any], exclude: str) -> list[str]:
    tags = []
    for valve in _placed_valves(node):
        tag = str(valve.get("tag") or "")
        if tag == exclude or not _same_equipment(valve, eq):
            continue
        role = valve.get("role") or "process"
        if role == "bypass" or valve.get("normally_closed"):
            tags.append(tag)
    return tags


def _closure_cause(tag: str, valve: dict[str, Any], node: dict[str, Any], eq: dict[str, Any], *, side: str) -> str:
    prefix = tag_prefix(tag)
    if prefix in {"FV", "PV", "TV", "LV", "FCV", "PCV", "TCV", "LCV"} or valve.get("role") == "control":
        text = f"{tag} fails closed."
    elif side == "outlet":
        text = f"Inadvertent closure of {tag} on the outlet of {_label({**eq, 'tag': Context(node, eq, valve=tag).tag})}."
    else:
        text = f"Inadvertent closure of {tag}."
    if side == "inlet" and prefix in {"XV", "HV", "AV", "SDV", "MOV"}:
        bypass = _bypass_tags(node, eq, tag)
        main = _main_inlet_isolation(node, eq)
        if bypass and tag == main:
            joined = " and ".join(bypass)
            text = f"Inadvertent closure of {tag} while the bypass through {joined} is isolated."
    return text


def _main_inlet_isolation(node: dict[str, Any], eq: dict[str, Any]) -> str:
    bypass = [v for v in _placed_valves(node) if _same_equipment(v, eq) and (v.get("role") == "bypass")]
    candidates = [
        v for v in _placed_valves(node)
        if _same_equipment(v, eq)
        and (v.get("role") or "") != "bypass"
        and tag_prefix(v.get("tag")) in {"XV", "HV", "AV", "SDV", "MOV"}
        and _pid_side(node, v, eq) == "inlet"
    ]
    if not candidates:
        return ""
    if not bypass:
        return str(candidates[0].get("tag") or "")
    bx = sum(float(v.get("x") or 0) for v in bypass) / len(bypass)
    by = sum(float(v.get("y") or 0) for v in bypass) / len(bypass)
    best = min(candidates, key=lambda v: (float(v.get("x") or 0) - bx) ** 2 + (float(v.get("y") or 0) - by) ** 2)
    return str(best.get("tag") or "")


def _outlet_consequences(eq: dict[str, Any], flammable: bool, fluid: str) -> list[dict[str, Any]]:
    op = _max_num(eq.get("operating_pressure"))
    des = _max_num(eq.get("design_pressure"))
    exceeds = op is not None and des is not None and op >= des
    harm = "fire and personnel injury" if flammable else "personnel injury"
    rise = "leading to pressure above the design pressure and" if exceeds else "leading to potential overpressure and"
    return [
        _cons(f"Pressure build-up in {_label(eq)} with no outlet, leading to sustained upstream pressure on the equipment, with potential for equipment damage.", 3, "Asset"),
        _cons(f"Continued supply to {_label(eq)}, {rise} rupture. Loss of containment of {fluid} fluid, with potential for {harm}.", (2 if exceeds else 3) + (0 if flammable else 1), "Safety"),
    ]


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


def _air_failure(tag: str, fail: str) -> str:
    if fail == "open":
        return f"Instrument air failure opens fail-open control valve {tag}."
    return f"Instrument air failure opens control valve {tag}, if it is a fail-open valve."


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
        if not vname or tag_prefix(vname) not in {"FV", "PV", "TV", "LV", "FCV", "PCV", "TCV", "LCV"}:
            continue
        downstream = next((s for s in seq[idx + 1 :] if s.get("type") == "equipment"), None)
        down_eq = equipment.get((downstream or {}).get("base") or "")
        cons = _high_flow_cons(node, down_eq, flammable, utility, own_only=True) if down_eq else [
            _cons("Excess flow to downstream equipment, leading to operation outside the intended conditions, with potential for off-spec product.", 4, "Asset")]
        if vname in seen_cv:
            continue
        seen_cv.add(vname)
        on_pid = next((v for v in _placed_valves(node) if v.get("tag") == vname), {})
        owner = _equipment_for_valve(equipment, on_pid) if on_pid else None
        if owner:
            cons = _opened(node, owner, vname, _pid_side(node, on_pid, owner)) or cons
        elif down_eq:
            cons = _opened(node, down_eq, vname, "inlet") or cons
        fail = on_pid.get("fail") or ev.get("fail") or ""
        rows.append(_cause(f"Control valve {vname} opens fully because of control system malfunction.", cons, vname))
        if fail != "closed":
            rows.append(_cause(_air_failure(vname, fail), list(cons), vname))
        rows.append(_cause(f"Wrong manual entry by the console operator opens control valve {vname} beyond the desired opening.", list(cons), vname))

    # P&ID control valves
    for v in _placed_valves(node):
        tag = str(v.get("tag") or "")
        if not tag or tag in seen_cv:
            continue
        prefix = tag_prefix(tag)
        if prefix not in {"FV", "PV", "TV", "LV", "FCV", "PCV", "TCV", "LCV"} and not v.get("control"):
            continue
        if prefix in {"XV", "HV", "CK", "NRV", "PSV", "PRV"}:
            continue
        eq = _equipment_for_valve(equipment, v)
        if not eq:
            continue
        seen_cv.add(tag)
        cons = _opened(node, eq, tag, _pid_side(node, v, eq)) or _high_flow_cons(node, eq, flammable, utility)
        rows.append(_cause(f"Control valve {tag} opens fully because of control system malfunction.", cons, tag))
        if (v.get("fail") or "") != "closed":
            rows.append(_cause(_air_failure(tag, v.get("fail") or ""), list(cons), tag))
        rows.append(_cause(f"Wrong manual entry by the console operator opens control valve {tag} beyond the desired opening.", list(cons), tag))

    if not seen_cv:
        # Without a control valve tag the deviation is still assessed, at the first equipment.
        first = next(iter(equipment.values()), None)
        if first:
            rows.append(_cause(
                f"Feed flow to {_label(first)} is higher than intended.",
                consequences(Context(node, first), ref.HIGH, "open") or _high_flow_cons(node, first, flammable, utility),
                str(first.get("tag") or ""),
            ))

    for eq in equipment.values():
        ctx = Context(node, eq)
        for mode, text in causes(ctx, ref.HIGH):
            rows.append(_cause(text, consequences(ctx, ref.HIGH, mode), str(eq.get("tag") or "")))

    for v in _placed_valves(node):
        role = v.get("role") or "process"
        tag = str(v.get("tag") or "")
        if role in {"bypass", "vent", "psv"} and (v.get("normally_closed") or role in {"vent", "psv"}):
            rows.append(_cause(
                f"Normally closed or lock-closed valve {tag} on a PSV bypass or vent line opens by operator error.",
                [_cons(f"Diversion of {_fluid_at(node, equipment, v)} through {tag} to the flare or vent system, with potential for emissions to atmosphere.", 4, "Environmental")],
                tag,
            ))
        if role == "drain" and v.get("normally_closed"):
            owner = _equipment_for_valve(equipment, v) or next(iter(equipment.values()), {})
            cons = [_cons(f"Gas blow-by or excess flow through {tag}, leading to overpressure of the drain system. {Context(node, owner).words()['loc_own']}", 2 if flammable else 3, "Safety")]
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

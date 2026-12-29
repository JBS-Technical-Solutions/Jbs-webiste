"""What makes a consequence specific to one equipment item.

The reference workbook says what can happen to a type of equipment. This module adds what the uploaded
documents say about this item: its job, flow, duty and normal conditions (equipment list and equipment
purpose), the step it does in the process (PFD purpose), and what is lost when the node stops (area and
facility purpose). A sentence is written only when every value in it was read. Nothing is assumed.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from . import reference_rules as ref

if TYPE_CHECKING:
    from .reference import Context

NO, HIGH, REV = ref.NO, ref.HIGH, ref.REV
MORE_P, LESS_P, MORE_T, LESS_T, LEVEL = ref.MORE_P, ref.LESS_P, ref.MORE_T, ref.LESS_T, ref.LEVEL

_HOLDS = "It normally holds {fluid} at {t_in} and {p_in}."
_DROP = "The normal pressure drop is {dp}."
_INLET_P = "The normal inlet pressure is {p_in}."

# (family, deviation, workbook line) to (modes, conditions, sentence). The first one that fits and has all its values is used.
DETAILS: dict[tuple[str, str, int], list[tuple[str, str, str]]] = {
    ("exchanger", NO, 1): [
        ("", "cold !series", "Normally the {other} is cooled from {o_t_in} to {o_t_out}{duty_note}. Without {fluid} it can leave at up to {o_t_in}."),
        ("", "", "{job}"),
    ],
    ("exchanger", NO, 0): [("", "", "{job}")],
    ("exchanger", NO, 3): [
        ("", "cold series", "As the duty falls, the {fluid} leaves below its normal {t_out}."),
        ("", "cold", "As the duty falls, the {other} leaves above its normal {o_t_out}."),
        ("", "hot", "As the duty falls, the {fluid} leaves above its normal {t_out}."),
    ],
    ("exchanger", HIGH, 2): [("", "", "The normal pressure drop is {dp} at {flow}{each}, and it rises with about the square of the flow.")],
    ("exchanger", HIGH, 3): [
        ("", "cold series", "The normal outlet is {t_out}, and more flow over the same surface lowers it."),
        ("", "cold", "The {other} normally leaves at {o_t_out}."),
        ("", "hot", "The normal outlet is {t_out}. With too much flow it moves towards the inlet temperature ({t_in})."),
    ],
    ("exchanger", REV, 1): [("", "sides", "The normal pressures are {hp_p} on the {hp_fluid} side and {lp_p} on the {lp_fluid} side.")],
    ("exchanger", REV, 2): [("", "", "The duty that is lost is {duty}{each}.")],
    ("exchanger", MORE_P, 1): [
        ("internal", "sides mixed", "The {hp_fluid} side normally runs {dp_sides} higher, which drives the leak."),
        ("internal", "", "The {hp_fluid} holds {hp_mix}, which ignites easily."),
    ],
    ("exchanger", MORE_P, 2): [("", "", "The {fluid} holds {mix}, which ignites easily.")],
    ("exchanger", MORE_P, 0): [("", "", "The {other} enters at {o_t_in}, and the {fluid} normally enters at {t_in}.")],
    ("exchanger", LESS_P, 0): [("", "", "{job} " + _INLET_P), ("", "", "{job}")],
    ("exchanger", MORE_T, 2): [("", "", "The metal works between {t_low} and {t_high}.")],
    ("exchanger", MORE_T, 3): [("", "", "Normally it enters at {hot_t_in} and leaves at {hot_t_out}{duty_note}. When the cooling is lost it can leave at up to {hot_t_in}.")],
    ("exchanger", LESS_T, 0): [("", "", "The normal outlet is {t_out}.")],
    ("exchanger", LESS_T, 1): [("ambient overcool", "", "The cooling water normally enters at {water_t}.")],
    ("exchanger", LESS_T, 2): [("", "", _HOLDS)],
    ("exchanger", LEVEL, 1): [("leak", "sides", "The {hp_fluid} side normally runs {dp_sides} higher, so the leak goes into the {lp_fluid}.")],
    ("exchanger", LEVEL, 2): [("", "", _DROP)],

    ("heater", NO, 1): [("", "", "{job} {margin}"), ("", "", "{job}")],
    ("heater", NO, 0): [("", "", "{job}")],
    ("heater", NO, 2): [("", "", "Each unit normally burns {fuel_flow} of fuel with {air_flow} of air, so unburned fuel collects as soon as the air stops.")],
    ("heater", NO, 3): [("", "", "The burner also supplies the {duty} that {conversion} needs{each}, so {next} receives unconverted {tube_fluid}.")],
    ("heater", HIGH, 1): [
        ("", "", "The normal fuel flow is {fuel_flow}{each}. The exhaust already leaves at {exhaust_t}, above the tube design temperature ({tube_des_t})."),
        ("", "", "The normal fuel flow is {fuel_flow}{each}, with exhaust at {exhaust_t}."),
    ],
    ("heater", HIGH, 2): [("", "", "Normally {flow}{each} is converted and the outlet still holds {slip}.")],
    ("heater", HIGH, 0): [("", "", "The normal air flow is {air_flow}{each}.")],
    ("heater", REV, 1): [
        ("", "", "The {product} there is at {t_out} and {p_out} and holds {mix_out}."),
        ("", "", "The {product} there is at {t_out} and {p_out}."),
    ],
    ("heater", REV, 0): [("", "", "The exhaust normally leaves at {exhaust_t}.")],
    ("heater", REV, 2): [("", "", "The normal fuel pressure is {fuel_p}.")],
    ("heater", MORE_P, 2): [("", "", "The fire side normally runs at {exhaust_p}, with exhaust at {exhaust_t}.")],
    ("heater", LESS_P, 1): [("", "", "The normal fuel pressure is {fuel_p}.")],
    ("heater", LESS_P, 0): [
        ("airlow", "", "The normal air pressure is {air_p}."),
        ("loss vent", "", "{job} " + _INLET_P),
        ("loss vent", "", "{job}"),
    ],
    ("heater", MORE_T, 1): [("", "", "{margin}")],
    ("heater", LESS_T, 2): [
        ("", "", "This step normally needs {duty}{each}. With less heat, more than the normal {slip} stays in the {product}."),
        ("", "", "This step normally needs {duty}{each}."),
    ],
    ("heater", LEVEL, 1): [("", "", "The normal fuel flow is {fuel_flow}{each}.")],

    ("reactor", NO, 0): [("", "", "{job}")],
    ("reactor", NO, 1): [("", "", "{job}")],
    ("reactor", HIGH, 1): [("", "", "{job}")],
    ("reactor", MORE_T, 1): [("", "", "{margin}")],
    ("reactor", LESS_T, 1): [("", "", "The normal outlet is {t_out}.")],
    ("reactor", LESS_P, 1): [("", "", _INLET_P)],

    ("separator", NO, 0): [("plug", "", "{job} " + _DROP), ("", "", "{job}")],
    ("separator", NO, 1): [("", "", "{job}")],
    ("separator", HIGH, 1): [("", "", "{job}")],
    ("separator", HIGH, 2): [("", "", "The normal pressure drop is {dp} at {flow}{each}.")],
    ("separator", REV, 2): [("", "", _HOLDS)],
    ("separator", MORE_P, 2): [("", "", _HOLDS)],
    ("separator", LESS_P, 0): [("", "", _INLET_P)],
    ("separator", LESS_P, 1): [("", "", _INLET_P)],
    ("separator", MORE_T, 1): [("", "", "{margin}")],
    ("separator", LESS_T, 0): [("", "", "The normal temperature is {t_in}.")],
    ("separator", LESS_T, 1): [("", "", "The normal temperature is {t_in}.")],
    ("separator", LESS_T, 2): [("", "", _HOLDS)],
    ("separator", LEVEL, 0): [("fouling wrong", "", _DROP)],

    ("pump", NO, 0): [("", "", "{job}")],
    ("pump", NO, 1): [("", "", "{job}")],
    ("pump", NO, 2): [("", "", "{job}")],
    ("pump", HIGH, 2): [("", "", "{job}")],
    ("pump", MORE_P, 1): [("", "", "The normal discharge pressure is {p_out}.")],
    ("pump", LESS_P, 1): [("", "", "The normal suction pressure is {p_in}.")],
    ("pump", MORE_T, 1): [("", "", "The normal suction temperature is {t_in}.")],
    ("compressor", NO, 0): [("", "", "{job}")],
    ("compressor", NO, 1): [("", "", "{job}")],
    ("compressor", REV, 1): [("", "", "The discharge normally runs at {p_out} and the suction at {p_in}.")],
    ("compressor", MORE_P, 1): [("", "", "The normal discharge pressure is {p_out}.")],
    ("compressor", LESS_P, 1): [("loss valve", "", "The normal suction pressure is {p_in}.")],
    ("compressor", MORE_T, 1): [("", "", "The normal discharge temperature is {t_out}.")],
    ("compressor", LESS_T, 1): [("", "", "The normal suction temperature is {t_in}.")],
    ("column", NO, 1): [("", "", "{job}")],
    ("column", HIGH, 1): [("", "", "{job}")],
    ("column", LESS_P, 2): [("", "", _INLET_P)],
    ("storage", NO, 0): [("", "", "{job}")],
    ("storage", HIGH, 1): [("", "", "{job}")],
    ("storage", LESS_P, 0): [("", "", _INLET_P)],
    ("solids", NO, 0): [("", "", "{job}")],
    ("valve", LESS_P, 1): [("", "", "{fail}")],
}


def _fmt(value: float, unit: str) -> str:
    digits = 0 if unit.startswith("°") or abs(value) >= 1000 else 1 if abs(value) >= 1 else 2
    text = f"{value:.{digits}f}"
    text = text.rstrip("0").rstrip(".") if "." in text else text
    return f"{'0' if text in {'-0', ''} else text} {unit}"


def _number(value: object) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _share(mix: dict[str, Any], name: str) -> float:
    return float((mix or {}).get(name) or 0)


def _percent(share: float, name: str) -> str:
    return f"{share * 100:.0f}% {name}" if share >= 0.1 else f"{share * 100:.1f}% {name}"


def _burner(ctx: Context) -> dict[str, dict[str, Any]]:
    """Fuel, air and exhaust streams of a fired unit, from the stream numbers in its equipment purpose."""
    purpose = str(ctx.eq.get("purpose") or "")
    streams = ctx.node.get("stream_data") or {}
    found = {}
    for name, pattern in (("fuel", r"fuel on stream (\d+)"), ("air", r"\bair on stream (\d+)"), ("exhaust", r"exhaust leaves on stream (\d+)")):
        m = re.search(pattern, purpose, re.I)
        if m and streams.get(m.group(1)):
            found[name] = streams[m.group(1)]
    return found


def _mass_flow(stream: dict[str, Any]) -> str:
    kg, lb = _number(stream.get("mass_flow_kg_hr")), _number(stream.get("mass_flow_lb_hr"))
    if kg:
        return _fmt(kg, "kg/h")
    return _fmt(lb, "lb/h") if lb else ""


def _verb(ctx: Context) -> str:
    """The duty in the equipment purpose, as a passive: cracks ammonia gives is cracked."""
    purpose = str(ctx.eq.get("purpose") or "")
    for pattern, said in ((r"\bcrack", "is cracked"), (r"\breform(s|ing)\b", "is reformed"), (r"\bconver(t|s)", "is converted"), (r"\boxidi", "is oxidised")):
        if re.search(pattern, purpose, re.I):
            return said
    return "reacts" if ctx.family == "reactor" else "is heated"


def _process_step(ctx: Context) -> str:
    """The sentence of the PFD process summary that names this equipment. Used when the PFD gives no stream values."""
    name = " ".join(re.sub(r"[^a-z ]", " ", str(ctx.eq.get("name") or "").lower()).split())
    if len(name.split()) < 2:
        return ""
    summary = str((ctx.node.get("system") or {}).get("process") or "")
    hits = [s for s in re.split(r"(?<=[a-z]\.)\s+", summary) if name in " ".join(re.sub(r"[^a-z ]", " ", s.lower()).split())]
    step = next((s for s in hits if s.startswith("Inside")), hits[0] if hits else "")
    return "" if "PFD_" in step or len(step) > 260 else step


def _fail_text(ctx: Context) -> str:
    """What the fail position printed on the P&ID means when instrument air is lost."""
    tags: list[str] = []
    for part in ctx.valve.split(", "):
        m = re.match(r"^(.*\d)([A-Z](?:/[A-Z])*)$", part)
        tags += [m.group(1) + letter for letter in m.group(2).split("/")] if m else [part]
    valves = {str(v.get("tag")): v for v in ctx.node.get("valves") or []}
    known = [valves[t] for t in tags if t in valves]
    marks = {str(v.get("fail") or "") for v in known}
    read = marks - {""}
    if len(known) != len(tags) or len(read) != 1:
        return ""
    from .reference import train_tags

    mark = read.pop()
    marked = " and ".join(train_tags([str(v["tag"]) for v in known if v.get("fail")]))
    unread = " and ".join(train_tags([str(v["tag"]) for v in known if not v.get("fail")]))
    outlet = all(v.get("side") == "outlet" for v in known)
    if mark == "closed":
        through = "them" if "/" in marked or " and " in marked else "it"
        effect = f"the outlet of {ctx.tag} is blocked" if outlet else f"the {ctx.fluid} flow through {through} stops"
    else:
        effect = f"the {ctx.fluid} flow through {ctx.tag} goes to its maximum"
    note = f" The fail position of {unread} was not read." if unread else ""
    return f"The P&ID marks {marked} fail {mark}, so {effect}.{note}"


def facts(ctx: Context) -> dict[str, str]:
    """Values for the sentences. A value that was not read is left out."""
    visit, other = ctx.visit, ctx.other_visit
    unit_t, unit_p = ctx.unit_t, ctx.unit_p
    out: dict[str, str] = {}

    def put(key: str, value: float | None, unit: str) -> None:
        if value is not None:
            out[key] = _fmt(value, unit)

    t_in, t_out, p_in, p_out = (_number(visit.get(k)) for k in ("t_in", "t_out", "p_in", "p_out"))
    o_in, o_out = _number(other.get("t_in")), _number(other.get("t_out"))
    for key, value in (("t_in", t_in), ("t_out", t_out), ("o_t_in", o_in), ("o_t_out", o_out)):
        put(key, value, unit_t)
    put("p_in", p_in, unit_p)
    put("p_out", p_out, unit_p)
    bar = "bar" if unit_p.startswith("bar") else unit_p.rstrip("g")
    if p_in is not None and p_out is not None and p_in - p_out >= 0.02:
        put("dp", p_in - p_out, bar)
    if ctx.p_here is not None and ctx.p_other is not None and ctx.p_here != ctx.p_other:
        put("dp_sides", abs(ctx.p_here - ctx.p_other), bar)

    # The flow is for one unit when the whole feed is that flow times the number of units.
    flow, total, units = _number(visit.get("flow")), _number(visit.get("flow_source")), len(ctx.letters)
    each = bool(flow and total and units > 1 and abs(total - units * flow) <= 0.05 * total)
    out["each"] = " in each unit" if each else ""
    if flow:
        out["flow"] = f"{_fmt(flow, str(visit.get('flow_unit') or 'kg/h'))} of {ctx.fluid}"

    duty = _number(ctx.eq.get("duty")) if ctx.family == "exchanger" else None
    if duty is None:
        duty = _number(visit.get("heat"))
    if duty and abs(duty) >= 0.05:
        put("duty", abs(duty), "kW")
    out["duty_note"] = f" ({out['duty']}{out['each']})" if "duty" in out else ""

    if ctx.family == "exchanger":
        hot = (t_in, t_out) if ctx.temp_side == "hot" else (o_in, o_out) if ctx.temp_side == "cold" else (None, None)
        if hot[0] is not None and hot[1] is not None and hot[0] > hot[1]:
            put("hot_t_in", hot[0], unit_t)
            put("hot_t_out", hot[1], unit_t)
        temps = [t for t in (t_in, t_out, o_in, o_out) if t is not None]
        if len(temps) == 4:
            put("t_low", min(temps), unit_t)
            put("t_high", max(temps), unit_t)
        put("water_t", next((_number(v.get("t_in")) for v in (visit, other) if v.get("fluid") == "cooling water"), None), unit_t)

    mix_in, mix_out = visit.get("mix_in") or {}, visit.get("mix_out") or {}
    if _share(mix_in, "HYDROGEN") >= 0.1:
        out["mix"] = _percent(_share(mix_in, "HYDROGEN"), "hydrogen")
    if _share(mix_out, "HYDROGEN") >= 0.1:
        out["mix_out"] = _percent(_share(mix_out, "HYDROGEN"), "hydrogen")
    high = visit if (ctx.p_here or 0) >= (ctx.p_other or 0) else other
    if _share(high.get("mix_in") or {}, "HYDROGEN") >= 0.1:
        out["hp_mix"] = _percent(_share(high["mix_in"], "HYDROGEN"), "hydrogen")
    feed = max(mix_in, key=lambda k: _share(mix_in, k), default="")
    if feed and 0 < _share(mix_out, feed) < 0.5 * _share(mix_in, feed):
        out["slip"] = _percent(_share(mix_out, feed), feed.lower())

    # Distance of the hottest normal temperature from the design temperature.
    hottest = max((t for t in (t_in, t_out, o_in if ctx.family == "exchanger" else None) if t is not None), default=None)
    if hottest is not None and ctx.des_t is not None and not ctx.estimated and not ctx.fire_side and ctx.des_t > hottest:
        gap = ctx.des_t - hottest
        out["margin"] = f"{ctx.tag} normally runs at up to {_fmt(hottest, unit_t)}, {'only ' if gap < 100 else ''}{_fmt(gap, unit_t)} below the design temperature ({_fmt(ctx.des_t, unit_t)})."

    if ctx.type in ref.FIRED:
        burner = _burner(ctx)
        for name in ("fuel", "air", "exhaust"):
            stream = burner.get(name) or {}
            if _mass_flow(stream):
                out[f"{name}_flow"] = _mass_flow(stream)
            put(f"{name}_p", _number(stream.get("pressure_barg")), "barg")
            put(f"{name}_t", _number(stream.get("temperature_C")), "°C")
        exhaust_t = _number((burner.get("exhaust") or {}).get("temperature_C"))
        if exhaust_t and ctx.des_t and not ctx.estimated and unit_t == "°C" and exhaust_t > ctx.des_t:
            put("tube_des_t", ctx.des_t, unit_t)
        # On the air or fuel side the tube fluid is the other stream.
        out["tube_fluid"] = ctx.other if ctx.fire_side and ctx.other else ctx.fluid

    job = _job(ctx, out)
    if job:
        out["job"] = job
    if ctx.valve:
        fail = _fail_text(ctx)
        if fail:
            out["fail"] = fail
    return out


def _job(ctx: Context, known: dict[str, str]) -> str:
    """The normal duty of the equipment with its flow and conditions, or its step in the PFD purpose."""
    flow, each = known.get("flow"), known["each"]
    if not flow or ctx.fire_side:
        return _process_step(ctx)
    start = f"Normally {flow}{each}"
    t_in, t_out, p_in, p_out = (known.get(k) for k in ("t_in", "t_out", "p_in", "p_out"))
    nxt = ctx._neighbour("next")
    duty = known.get("duty")
    if ctx.family == "exchanger" and ctx.temp_side and t_in and t_out:
        verb = "heated" if ctx.temp_side == "cold" else "cooled"
        return f"{start} is {verb} from {t_in} to {t_out}{f' ({duty})' if duty else ''} before it goes to {nxt}."
    if ctx.family in {"heater", "reactor"} and t_in and t_out:
        # Only a unit that heats its fluid takes heat from the burner or the elements.
        heat = f" and takes up {duty} from {_heat_source(ctx)}" if duty and ctx.family == "heater" and _number(ctx.visit.get("heat")) and ctx.visit["heat"] > 0 else ""
        return f"{start} {_verb(ctx)} between {t_in} and {t_out}{heat} before it goes to {nxt}."
    if ctx.family in {"pump", "compressor"} and p_in and p_out:
        return f"{start} is raised from {p_in} to {p_out} for {nxt}."
    if ctx.family == "separator" and t_in and p_in:
        done = "is filtered" if ctx.type == ref.FILTER else "is separated"
        return f"{start} {done} at {t_in} and {p_in} before it goes to {nxt}."
    if t_in and p_in:
        return f"{start} passes at {t_in} and {p_in} to {nxt}."
    return _process_step(ctx)


def _heat_source(ctx: Context) -> str:
    if ctx.type == ref.ELECTRIC:
        return "the heating elements"
    return "the combustion jacket" if "jacket" in f"{ctx.eq.get('name')} {ctx.eq.get('purpose')}".lower() else "the burners"


def specifics(ctx: Context, family: str, deviation: str, rule: ref.Rule, happened: set[str], words: dict[str, str]) -> str:
    """The sentence that ties one workbook line to this equipment, or nothing when its values were not read."""
    options = DETAILS.get((family, deviation, rule.line))
    if not options:
        return ""
    values = {**words, **facts(ctx)}
    active = happened & set(rule.modes)
    for modes, when, text in options:
        if modes and not active & set(modes.split()) or not all(ctx.has(word) for word in when.split()):
            continue
        try:
            said = text.format(**values).strip()
        except KeyError:
            continue
        return said[:1].upper() + said[1:]
    return ""


# --- What the node is for ------------------------------------------------------------------------

def _first_sentence(text: str) -> str:
    return re.split(r"(?<=[a-z)])\.\s+", " ".join(str(text or "").split()), maxsplit=1)[0].rstrip(".")


def _area_purpose(node: dict[str, Any]) -> str:
    """Purpose of the area this node is in. With several areas, only the one named for the node equipment is used."""
    areas = {k: v for k, v in ((node.get("system") or {}).get("areas") or {}).items() if v}
    named = {str(e.get("area") or "").strip().lower() for e in node.get("equipment_items") or []} - {""}
    hits = [(k, v) for k, v in areas.items() if k.strip().lower() in named] or (list(areas.items()) if len(areas) == 1 else [])
    if len(hits) != 1:
        return ""
    label, text = hits[0]
    text = _first_sentence(text)
    if text.lower().startswith(label.lower()):
        text = text[len(label):].strip(" :-")
    # The summary reads "<area> preheats and converts ...". Another form is not used.
    return text if re.match(r"[a-z]+(s|es)\b", text) else ""


def _facility_purpose(node: dict[str, Any]) -> str:
    text = _first_sentence((node.get("system") or {}).get("facility") or "")
    m = re.match(r"This facility\s+(.+)$", text)
    return m.group(1) if m else ""


def _pfd_purpose(node: dict[str, Any]) -> str:
    text = _first_sentence((node.get("system") or {}).get("overall") or "")
    return text if re.match(r"The [A-Z][\w -]* (System|Unit|Section)\b", text) else ""


def system_name(node: dict[str, Any]) -> str:
    """The system on the PFD, such as the Reformer System."""
    m = re.match(r"\s*([A-Z][\w &/-]*?(?:System|Unit|Section))\b", str((node.get("system") or {}).get("title") or ""))
    return f"the {m.group(1)}" if m else "the unit"


def purpose_lost(node: dict[str, Any], fluids: list[str]) -> str:
    """What the area and the facility can no longer do when the node stops. Empty when they do not mention its fluids."""
    names = [f.lower() for f in fluids if f and f not in {"process fluid", "air", "cooling water"}]
    serves = lambda text: bool(text) and any(n in text.lower() for n in names)  # noqa: E731
    area, facility, pfd = _area_purpose(node), _facility_purpose(node), _pfd_purpose(node)
    said = []
    if serves(area):
        said.append(f"The job of this area stops: it {area}.")
    elif serves(pfd):
        said.append(f"The purpose of this PFD is then lost: {pfd[:1].lower() + pfd[1:]}.")
    if serves(facility):
        said.append(f"The facility loses this output too: it {facility}.")
    return " ".join(said)

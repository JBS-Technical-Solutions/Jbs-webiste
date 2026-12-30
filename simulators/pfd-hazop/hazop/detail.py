"""What makes a consequence specific to one equipment item.

The reference workbook says what can happen to a type of equipment. This module ties that to the item at hand:
its job (equipment list and equipment purpose), what the upset does to the equipment after it, and what is lost
when the node stops (PFD, area and facility purpose). Flows, pressures, temperatures and compositions decide
which wording fits, but the numbers themselves stay out of the text. They belong to the design conditions.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from . import reference_rules as ref

if TYPE_CHECKING:
    from .reference import Context

_HYDROCARBON = re.compile(r"hydrocarbon|crude|\boil\b|natural gas|fuel gas|buyback|process gas|methane|ethane|propane|butane|lpg|naphtha|condensate|sour|diesel|gasoline", re.I)
_CLEAN_GAS = re.compile(r"ammonia|\bnh3\b|reformate|hydrogen|\bh2\b|syngas|nitrogen|\bn2\b|\bair\b", re.I)


def _share(mix: dict[str, Any], name: str) -> float:
    return float((mix or {}).get(name) or 0)


def rich(mix: dict[str, Any], fluid: str) -> bool:
    """Hydrogen-rich, and not already called hydrogen."""
    return _share(mix, "HYDROGEN") >= 0.4 and "hydrogen" not in fluid.lower()


def clean_gas(fluid: str, mix: dict[str, Any] | None = None) -> bool:
    """A light gas without hydrocarbons, so wax, coke, H2S and hydrates do not apply to it."""
    if any(re.search(r"METHANE|ETHANE|PROPANE|BUTANE|SULFIDE|SULPHIDE|H2S|CH4", k.upper()) and _share(mix or {}, k) > 0.01 for k in mix or {}):
        return False
    return bool(_CLEAN_GAS.search(fluid)) and not _HYDROCARBON.search(fluid)


def _blob(eq: dict[str, Any]) -> str:
    return " ".join(str(eq.get(k) or "") for k in ("name", "purpose", "process_role")).lower()


def reaction(eq: dict[str, Any]) -> str:
    """The reaction named in the equipment purpose."""
    blob = _blob(eq)
    for pattern, said in ((r"\bcrack", "cracking"), (r"\breform(s|ing|er)\b", "reforming"), (r"\boxidi", "oxidation"), (r"\bhydrogenat", "hydrogenation")):
        if re.search(pattern, blob):
            return said
    return "conversion"


def reacts(ctx: Context) -> bool:
    return ctx.family == "reactor" or ctx.type == ref.FIRED_REACTOR


def made(ctx: Context, product: str) -> str:
    """The product of a reactor, with its main component when the PFD gives it."""
    return f"hydrogen-rich {product}" if rich(ctx.visit.get("mix_out") or {}, product) else product


def after(ctx: Context, visit: dict[str, Any]) -> Context | None:
    """The equipment that the stream of this pass goes to next, seen from that stream."""
    from .reference import Context

    base = str(visit.get("next_base") or "")
    item = next((e for e in ctx.node.get("equipment_items") or [] if base and e.get("base") == base and base != ctx.base), None)
    if not item:
        return None
    fluid = visit.get("fluid_out") or visit.get("fluid")
    visits = item.get("visits") or []
    side = "outlet" if len(visits) > 1 and visits[-1].get("fluid") == fluid and visits[0].get("fluid") != fluid else "inlet"
    return Context(ctx.node, item, side=side, trains=ctx.trains or None)


def _before(ctx: Context) -> Context | None:
    from .reference import Context

    base = str(ctx.visit.get("prev_base") or "")
    item = next((e for e in ctx.node.get("equipment_items") or [] if base and e.get("base") == base and base != ctx.base), None)
    return Context(ctx.node, item) if item else None


_DEFAULT_END = {"cold": "off-spec product and production loss", "hot": "damage to downstream equipment", "lost": "production loss", "dirty": "fouling of downstream equipment"}


def _ends(nxt: Context | None) -> dict[str, str]:
    """What an upset in its feed does to the equipment downstream, from that equipment's own job."""
    if nxt is None:
        return {}
    tag, fluid = nxt.tag, nxt.fluid
    product = made(nxt, str(nxt.visit.get("fluid_out") or fluid))
    if nxt.fire_side:
        return {"lost": f"loss of heat input to {tag} and production loss"}
    if reacts(nxt):
        job = reaction(nxt.eq)
        return {
            "cold": f"reduced {job} in {tag} and high {fluid} slip",
            "hot": f"overheating of {tag}",
            "lost": f"reduced {product} production in {tag}",
            "dirty": f"plugging of the catalyst in {tag}",
        }
    if nxt.family == "heater" and not nxt.fire_side:
        return {"cold": f"higher firing demand on {tag}", "hot": f"overheating of {tag}"}
    if nxt.family == "exchanger":
        out = {"dirty": f"plugging of the {'channels' if nxt.type == ref.PLATE else 'passages'} of {tag} and loss of heat transfer"}
        if nxt.temp_side == "hot":
            out["hot"] = f"overloading of {tag} and high downstream temperature"
        elif nxt.temp_side == "cold":
            out["cold"] = f"insufficient heating in {tag} and low downstream temperature"
        return out
    if nxt.family == "compressor":
        return {"hot": f"reduced capacity and high discharge temperature of {tag}", "lost": f"starvation of {tag} and production loss", "dirty": f"erosion or fouling of {tag} internals"}
    if nxt.family == "pump":
        return {"hot": f"cavitation of {tag}", "lost": f"starvation of {tag} and production loss", "dirty": f"erosion of the impeller and seal of {tag}"}
    if nxt.family == "column":
        return {"lost": f"upset of separation in {tag} and production loss"}
    if nxt.type == ref.FILTER:
        return {"dirty": f"faster loading of {tag}"}
    return {}


def _slip_to(ctx: Context, default: str) -> str:
    """Where unconverted feed ends up. Filters and exchangers pass it on, other equipment is where it stops."""
    here, end = ctx, ""
    for _ in range(8):
        nxt = after(here, here.visit)
        if nxt is None:
            end = "" if here.visit.get("next_base") else str(here.visit.get("next") or "")
            break
        end = nxt.tag
        if not (nxt.family == "exchanger" or nxt.type == ref.FILTER):
            break
        here = nxt
    return end or default


def _fail_text(ctx: Context) -> str:
    """What the fail position printed on the P&ID means when instrument air is lost."""
    general = f"Movement of {ctx.valve} to the fail position, leading to upset of flow through {ctx.tag}"
    tags: list[str] = []
    for part in ctx.valve.split(", "):
        m = re.match(r"^(.*\d)([A-Z](?:/[A-Z])*)$", part)
        tags += [m.group(1) + letter for letter in m.group(2).split("/")] if m else [part]
    valves = {str(v.get("tag")): v for v in ctx.node.get("valves") or []}
    known = [valves[t] for t in tags if t in valves]
    read = {str(v.get("fail") or "") for v in known} - {""}
    if len(known) != len(tags) or len(read) != 1:
        return general
    from .reference import train_tags

    marked = " and ".join(train_tags([str(v["tag"]) for v in known if v.get("fail")]))
    outlet = all(v.get("side") == "outlet" for v in known)
    if read.pop() == "closed":
        effect = f"blockage of the outlet of {ctx.tag}" if outlet else f"loss of {ctx.fluid} flow to {ctx.tag}"
        return f"Closure of {marked}, leading to {effect}"
    return f"Full opening of {marked}, leading to excess {ctx.fluid} flow through {ctx.tag}"


def _chemistry(ctx: Context) -> dict[str, str]:
    """Contaminants and deposits that fit the fluid."""
    fluid, mix = ctx.fluid, ctx.visit.get("mix_in") or {}
    clean = clean_gas(fluid, mix)
    prev = _before(ctx)
    if prev is not None and reacts(prev):
        solids = "catalyst fines"
    elif clean:
        solids = "particulates and scale"
    elif re.search(r"water", fluid, re.I):
        solids = "scale and suspended solids"
    elif _HYDROCARBON.search(fluid):
        solids = "solids or scale" if "gas" in fluid.lower() else "solids, wax or scale"
    else:
        solids = "solids or deposits"
    if re.search(r"ammonia|\bnh3\b", fluid, re.I):
        corrosive, corrosion, poison = "Oxygen contamination", "stress corrosion cracking", "Sulphur, chlorine or oil carryover"
    elif clean:
        corrosive, corrosion, poison = "Moisture or oxygen contamination", "corrosion", "Catalyst poisons"
    elif re.search(r"water", fluid, re.I):
        corrosive, corrosion, poison = "Chlorides or dissolved oxygen", "pitting and stress corrosion cracking", "Catalyst poisons"
    elif fluid == "process fluid":
        corrosive, corrosion, poison = "Corrosive contaminants", "corrosion", "Catalyst poisons"
    else:
        corrosive, corrosion, poison = "Chlorides, H2S, CO2 or oxygen", "pitting and stress corrosion cracking", "Sulphur, chlorides, water or oxygen"
    if _HYDROCARBON.search(fluid):
        deposit = "hydrates or ice" if "gas" in fluid.lower() else "hydrates, wax or ice"
    elif re.search(r"water|steam", fluid, re.I):
        deposit = "ice"
    elif clean or re.search(r"\bair\b", fluid, re.I):
        deposit = "ice or condensate"
    else:
        deposit = "ice, hydrates or solids"
    foulant = "Catalyst poisoning or fouling" if clean and reacts(ctx) else "Fouling" if clean else "Fouling, coking or catalyst poisoning"
    aging = "catalyst sintering" if clean else "catalyst coking or sintering"
    return {"solids": solids, "corrosive": corrosive, "corrosion": corrosion, "poison": poison, "deposit": deposit, "foulant": foulant, "aging": aging, "debris": "Catalyst dust or debris" if clean else "Catalyst dust, coke or debris"}


def specifics(ctx: Context, words: dict[str, str]) -> dict[str, str]:
    """Phrases that tie a workbook line to this equipment and to the equipment after it."""
    product = words["product"]
    here, there = _ends(after(ctx, ctx.visit)), _ends(after(ctx, ctx.other_visit))
    # On the coolant side of an exchanger the upset reaches the process side.
    coolant = ctx.family == "exchanger" and ctx.temp_side == "cold" and not ctx.series
    main = there if coolant else here
    out = {f"{key}_end": main.get(key, default) for key, default in _DEFAULT_END.items()}
    if ctx.family == "exchanger":
        if ctx.temp_side == "cold":
            out["hot_end"] = there.get("hot", _DEFAULT_END["hot"])
        elif ctx.temp_side == "hot" and not ctx.series:
            out["cold_end"] = there.get("cold", _DEFAULT_END["cold"])
        if coolant and "hot" in there:
            out["lost_end"] = there["hot"]
    out["feed_end"] = (there if coolant else here).get("cold", _DEFAULT_END["cold"])
    out["foul_end"] = out["cold_end"] if ctx.temp_side == "cold" and ctx.series else out["hot_end"] if ctx.temp_side else "reduced throughput"
    out["hot_risk"] = f"{out['hot_end']}, loss of containment and personnel injury" if "hot" in there else "overheating of downstream equipment, loss of containment and personnel injury"

    if reacts(ctx) and not ctx.fire_side:
        out["reactant"] = f"{ctx.fluid} conversion"
        out["slip_to"] = _slip_to(ctx, words["next"])
        out["slip"] = f"high {ctx.fluid} slip in the {product}. Off-spec {product} supplied" if product != ctx.fluid else f"high {ctx.fluid} slip. Off-spec product supplied"
        out["slip_end"] = f"high {ctx.fluid} slip and production loss"
    elif reacts(ctx):
        out.update(reactant=f"{ctx.other or 'feed'} conversion", slip_to=words["other_next"], slip="off-spec product supplied", slip_end="off-spec product and production loss")
    else:
        out.update(reactant=f"{ctx.fluid} heating", slip_to=words["next"], slip=f"low-temperature {product} supplied", slip_end=here.get("cold", _DEFAULT_END["cold"]))
    out["air_fail"] = _fail_text(ctx) if ctx.valve else f"Movement of control valves to their fail position, leading to upset of flow through {ctx.tag}"
    out.update(_chemistry(ctx))
    return out


# --- What the node is for ------------------------------------------------------------------------

# A measured value: a number with a unit, a percentage or a fraction.
_QUANTITY = re.compile(r"\d\s*(?:%|°|deg\b|bar|psi|kpa|mpa|kw|mw|kj|kg|lb|t/|tpd|tph|m3|m³|nm3|gpm|bpd|mmscf|scfm|mol)|\b\d*\.\d+\b", re.I)


def has_quantity(text: str) -> bool:
    return bool(_QUANTITY.search(text or ""))


def _first_sentence(text: str) -> str:
    said = re.split(r"(?<=[a-z)])\.\s+", " ".join(str(text or "").split()), maxsplit=1)[0].rstrip(".")
    return "" if has_quantity(said) else said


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
        said.append(f"loss of the function of this area, which {area}")
    elif serves(pfd):
        said.append("loss of the function of " + re.sub(r" (System|Unit|Section) ", r" \1, which ", pfd[:1].lower() + pfd[1:], count=1))
    if serves(facility):
        said.append(f"{'and of' if said else 'loss of'} the output of the facility, which {facility}")
    return "Interruption of production, with " + ", ".join(said) + "." if said else ""

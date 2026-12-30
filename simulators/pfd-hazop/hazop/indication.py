"""Safety Indication of one cause: S (safety), A (asset) and € (environment).

Each category gets its own consequence rank on the scale of the risk matrix (1 catastrophic ... 6 incidental).
Every category ranked major or worse is shown. When none is, the most severe one is shown.
"""

from __future__ import annotations

import re
from typing import Any

from .reference import Context, _phase

ORDER = ("S", "A", "€")
TIE = ("S", "€", "A")
MAJOR = 3

# --- What a release of a fluid does to the surroundings -----------------------------------------

_TOXIC_GAS = re.compile(r"ammonia|\bnh3\b|h2s|sulph?ide|sour|acid gas|chlorine|phosgene|sulph?ur dioxide|\bso2\b", re.I)
_SPILL = re.compile(r"crude|\boil\b|diesel|gasoline|naphtha|kerosene|condensate|produced water|oily|slop|solvent|amine|glycol|caustic|\bacid\b|methanol|chemical|benzene|toluene", re.I)
_FUEL_GAS = re.compile(r"fuel|methane|ethane|propane|butane|\blpg\b|natural gas|process gas|buyback|hydrocarbon|flare gas|lift gas|recycle gas|vent gas|flammable", re.I)
_MIX_TOXIC = re.compile(r"AMMONIA|NH3|SULFIDE|SULPHIDE|H2S|CHLORINE|CL2|SO2|SULFUR DIOXIDE", re.I)
_MIX_FUEL = re.compile(r"METHANE|ETHANE|PROPANE|BUTANE|PENTANE|HEXANE|ETHENE|ETHYLENE|PROPENE|PROPYLENE|CH4|C2H|C3H|C4H", re.I)


def pollutant(fluid: str, mix: dict[str, Any] | None = None, vapour: object = None) -> str:
    """toxic, spill or fuel when a release of this fluid harms the surroundings, else empty."""
    fluid = fluid.lower()
    share = lambda pattern: sum(float(v or 0) for k, v in (mix or {}).items() if pattern.search(k) and isinstance(v, (int, float)))  # noqa: E731
    if mix:
        if share(_MIX_TOXIC) >= 0.1:
            return "toxic"
        if share(_MIX_FUEL) >= 0.3:
            return "spill" if _phase(fluid, vapour) == "liquid" else "fuel"
        return ""
    if re.search(r"hydrogen-rich|steam condensate|boiler feed|demin|cooling water|chilled water", fluid):
        return ""
    if _TOXIC_GAS.search(fluid):
        return "toxic"
    if _SPILL.search(fluid):
        return "spill"
    if _FUEL_GAS.search(fluid):
        return "spill" if _phase(fluid, vapour) == "liquid" and "lpg" not in fluid else "fuel"
    return ""


class Fluids:
    """The fluids of a node, so the one a consequence names can be judged with its composition and flow."""

    def __init__(self, items: list[Context]) -> None:
        self.known: dict[str, tuple[str, float | None]] = {}
        self.main: dict[str, tuple[str, float | None]] = {}
        for ctx in items:
            here = self._add(ctx.fluid, ctx.visit.get("mix_in"), ctx.visit)
            out = str(ctx.visit.get("fluid_out") or "")
            if out:
                self._add(out, ctx.visit.get("mix_out"), ctx.visit)
            there = self._add(ctx.other, ctx.other_visit.get("mix_in"), ctx.other_visit) if ctx.other else ("", None)
            self.main[ctx.base] = here if here[0] or not there[0] else there
        self.default = next(iter(self.main.values()), ("", None))

    def _add(self, fluid: str, mix: dict[str, Any] | None, visit: dict[str, Any]) -> tuple[str, float | None]:
        flow = visit.get("flow")
        found = (pollutant(fluid, mix, visit.get("vapour")), float(flow) if isinstance(flow, (int, float)) else None)
        self.known.setdefault(fluid.lower(), found)
        return found

    def of(self, named: str, base: str) -> tuple[str, float | None]:
        name = named.lower().strip()
        if not name or name in {"process fluid", "flammable fluid"}:
            return self.main.get(base, self.default)
        return self.known.get(name) or (pollutant(name), self.main.get(base, self.default)[1])


# --- One consequence -----------------------------------------------------------------------------

_RELEASE = re.compile(r"(?:loss of containment of|release of|backflow of)\s+([a-z0-9 -]+?)(?:,| through| from| into| at | while|\.)", re.I)
_INSIDE = re.compile(r"into the (?:firebox|combustion jacket)|in the (?:firebox|combustion jacket)|burner|flame|flare or vent|to the flare|unburned fuel", re.I)
_SMALL = re.compile(r"open vent or drain|pinhole|seal failure|seal leak|leakage|gasket failure|gasket or|flange failure|flange or|seals and|trapped|blocked-in|passing", re.I)
_OUT = re.compile(r"loss of containment|release of|spill|overflow|boilover|rainout|opened for maintenance", re.I)
_BURN = re.compile(r"\bfire\b|explosion|boilover|rainout|ignition", re.I)
_SERIOUS = re.compile(r"\bfire\b|explosion|explosive|toxic|fatal|asphyxiat|chemical burns|rupture|burst|loss of containment|ejection|runaway|flame|radiation", re.I)
_WRECK = re.compile(
    r"rupture|burst|brittle fracture|explosion|explosive|runaway|buckling|collapse of the|shell collapse|vessel collapse|vessel failure|burnout|"
    r"failure of (?:the )?(?:tubes|heating elements|rotor|blades|shell|lining|equipment)|casing or cylinder failure|failure of the rotor|"
    r"seizure|rapid failure of bearings|damage to|equipment damage|turbine damage|overheating of (?:upstream|downstream)|structural damage|"
    r"escalation|cracking of|tube bowing|dislodgement|failed or depressured tube|reverse rotation|surge", re.I)
_LIGHT = re.compile(r"gasket failure|seal failure|pinhole|ejection of|opened for maintenance|potential overpressure(?: of|\.)", re.I)
_MINOR_ASSET = re.compile(r"off-spec|reduced throughput|fouling of|reduced (?:\w+ )?(?:efficiency|duty)|damage to media", re.I)
_HEAVY_ASSET = re.compile(r"shutdown|rupture|collapse|buckling|cracking of|structural|catalyst damage|tube bowing|plate pack|equipment damage|damage to downstream|element failure|rotor|bearing", re.I)


def _environment(text: str, c: int, kind: str, flow: float | None) -> int | None:
    if not kind or _INSIDE.search(text) or not (_OUT.search(text) or (_BURN.search(text) and "escalation" in text.lower())):
        return None
    if "opened for maintenance" in text.lower():
        return 5
    small = bool(_SMALL.search(text)) and not re.search(r"rupture|burst|brittle fracture|shell", text, re.I)
    if kind == "fuel":
        # A gas release harms the surroundings when it burns on a large scale.
        if not _BURN.search(text) or small:
            return 5
        rank = max(c, 3) if c <= 2 else 4
        if flow is not None and flow < 1000:
            rank = 4
    elif kind == "spill":
        rank = max(c + 1, 4) if small else c
    else:
        rank = max(c + 1, 4) if small else max(c, 3)
    return min(rank, 6)


def ranks(cons: dict[str, Any], fluids: Fluids | None = None) -> dict[str, int]:
    """Consequence rank of each category that one consequence touches."""
    text = " ".join(str(cons.get("text") or "").split())
    c = int(cons.get("c") or 4)
    cc = str(cons.get("cc") or "Safety").strip().lower()
    out: dict[str, int] = {}
    if cc in {"asset", "a"}:
        minor = _MINOR_ASSET.search(text) and not _HEAVY_ASSET.search(text)
        out["A"] = max(c, 4) if minor else c
        return out
    if cc.startswith("env"):
        out["€"] = c
        return out

    harmless = "from the pressure release" in text and not re.search(r"rupture|burst|explosion|fatal", text, re.I)
    out["S"] = max(c, 4) if harmless or (c >= 3 and not _SERIOUS.search(text) and not re.search(r"burns|overpressure", text)) else c

    if _WRECK.search(text) and not (_LIGHT.search(text) and not re.search(r"rupture|burst|explosion|damage", text, re.I)):
        out["A"] = max(c, 3) if c < 3 else c
    elif re.search(r"loss of containment", text, re.I):
        out["A"] = max(c, 4)

    if fluids is not None:
        m = _RELEASE.search(text)
        base = (re.search(r"\b([A-Z]{1,4}-\d{1,5})", text) or [None, ""])[1]
        kind, flow = fluids.of(m.group(1) if m else "", base)
        env = _environment(text, c, kind, flow)
        if env is not None:
            out["€"] = env
    return out


def safety_indication(consequences: list[dict[str, Any]], fluids: Fluids | None = None) -> str:
    worst: dict[str, int] = {}
    for cons in consequences:
        for symbol, rank in ranks(cons, fluids).items():
            worst[symbol] = min(rank, worst.get(symbol, 9))
    if not worst:
        return ""
    major = [s for s in ORDER if worst.get(s, 9) <= MAJOR]
    return " ".join(major) if major else min(TIE, key=lambda s: worst.get(s, 9))

"""Consequences, causes and recommendations from the equipment reference workbook.

equipment_reference.json holds the workbook (see build_reference.py). reference_rules.py says which of its
lines apply to which equipment and cause. This module finds the reference type of each equipment item and
fills the lines with the tags, fluids and limits of the node.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable

from . import reference_rules as ref
from .detail import clean_gas, made, reaction, reacts, rich, specifics
from .tags import norm_tag, tag_prefix

DATA = Path(__file__).resolve().parent / "reference" / "equipment_reference.json"
CONTROL_PREFIXES = {"FV", "PV", "TV", "LV", "FCV", "PCV", "TCV", "LCV"}


@lru_cache(maxsize=1)
def library() -> dict[str, Any]:
    return json.loads(DATA.read_text(encoding="utf-8"))


# --- Which reference type an equipment item is -------------------------------------------------

_NAME_TYPES: tuple[tuple[str, str], ...] = (
    (r"steam (methane )?reformer|\bsmr\b|(combustion|fired|reform)\w*[ -]+(tubular )?reactor|ammonia cracker", ref.FIRED_REACTOR),
    (r"fluidi[sz]ed.?bed.*(cooler|exchanger)", ref.BED_COOLER),
    (r"plate.?(and|&).?frame|plate (heat )?exchanger|\bphe\b", ref.PLATE),
    (r"air.?cooled|air cooler|fin.?fan|\bache\b", ref.AIR),
    (r"double.?pipe|hairpin", ref.HAIRPIN),
    (r"cooling tower", ref.TOWER),
    (r"chiller|refrigerat", ref.CHILLER),
    (r"electric\w*.*heater|immersion heater|circulation heater", ref.ELECTRIC),
    (r"boiler|steam generator", ref.BOILER),
    (r"thermal oxidi|\brto\b", ref.RTO),
    (r"fired heater|furnace", ref.FURNACE),
    (r"exchanger|condenser|reboiler|preheater|intercooler|aftercooler|\bcooler\b", ref.SHELL),
    (r"stirred|agitated|\bcstr\b", ref.CSTR),
    (r"fluidi[sz]ed|\bcfb\b|\bfcc\b|regenerator", ref.CFB),
    (r"plug.?flow|tubular reactor", ref.PFR),
    (r"reactor|converter", ref.FIXED),
    (r"pressure swing|\bpsa\b", ref.PSA),
    (r"quench", ref.QUENCH),
    (r"flue.?gas scrubber|wet scrubber|exhaust scrubber", ref.WET_SCRUBBER),
    (r"absorber|stripper|contactor|packed", ref.PACKED),
    (r"distillation|fractionat|\bcolumn\b", ref.TRAY),
    (r"three.?phase|free.?water|\bfwko\b", ref.THREE_PHASE),
    (r"desalter|electrostatic|treater", ref.TREATER),
    (r"knock.?out|\bk\.?o\.? ?drum|scrubber|suction drum", ref.KO),
    (r"cyclone", ref.CYCLONE),
    (r"centrifuge", ref.CENTRIFUGE),
    (r"clarifier|belt press|thickener", ref.CLARIFIER),
    (r"sand filter|media filter|multimedia", ref.SAND),
    (r"reverse osmosis|\bro unit\b|\bro skid\b", ref.RO),
    (r"electrodeioni|\bedi\b|ion.?exchange|demineral", ref.EDI),
    (r"(air|gas) dryer|desiccant", ref.DRYER),
    (r"filter|coalescer|strainer", ref.FILTER),
    (r"separator", ref.TWO_PHASE),
    (r"submersible|\besp\b", ref.ESP),
    (r"reciprocating pump|plunger|diaphragm pump|metering pump|dosing pump", ref.PD_PUMP),
    (r"(gear|screw|lobe) pump", ref.ROTARY),
    (r"ejector|vacuum pump|liquid.?ring", ref.EJECTOR),
    (r"\bpump", ref.PUMP),
    (r"gas turbine|expander", ref.GAS_TURBINE),
    (r"steam turbine", ref.STEAM_TURBINE),
    (r"reciprocating compressor", ref.RECIP),
    (r"screw compressor", ref.SCREW),
    (r"compressor|blower|\bfan\b", ref.COMP),
    (r"pig (launcher|receiver)|scraper trap", ref.PIG),
    (r"loading rack", ref.RACK),
    (r"sphere|bullet", ref.SPHERE),
    (r"\bbin\b|\bsilo\b|hopper", ref.BIN),
    (r"storage tank|atmospheric tank|\btank\b", ref.TANK),
    (r"water.?cooled screw", ref.COOLED_SCREW),
    (r"screw conveyor|auger", ref.AUGER),
    (r"conveyor", ref.BELT),
    (r"vibrat", ref.VIBRATORY),
    (r"truck dump|weigh", ref.TRUCK),
    (r"magnet", ref.MAGNET),
    (r"loader", ref.LOADER),
    (r"\bdryer\b", ref.SOLIDS_DRYER),
    (r"mill\b|crusher|grinder", ref.MILL),
    (r"mixer", ref.MIXER),
    (r"flare", ref.FLARE),
    (r"drum|accumulator|deaerator|vessel|receiver", ref.DRUM),
)

# Reference families a drawing kind can belong to, and the type used when the name says no more.
_KIND_FAMILIES = {
    "exchanger": ({"exchanger"}, ref.SHELL),
    "heat_exchanger": ({"exchanger"}, ref.SHELL),
    "heater": ({"heater", "exchanger"}, ref.FURNACE),
    "reactor": ({"reactor", "heater"}, ref.FIXED),
    "filter": ({"separator"}, ref.FILTER),
    "compressor": ({"compressor"}, ref.COMP),
    "pump": ({"pump", "compressor"}, ref.PUMP),
    "separator": ({"separator", "column"}, ref.TWO_PHASE),
    "column": ({"column"}, ref.TRAY),
    "tank": ({"storage"}, ref.TANK),
    "ko_drum": ({"separator"}, ref.KO),
    "drum": ({"separator", "storage"}, ref.DRUM),
    "vessel": ({"separator", "storage", "column", "reactor"}, ref.DRUM),
}
# Short prefixes that several sheets share. The other prefixes come from the workbook.
_PREFIX_TYPES = {"V": ref.DRUM, "D": ref.DRUM, "T": ref.TRAY, "TK": ref.TANK, "S": ref.KO, "H": ref.FURNACE, "B": ref.BOILER, "M": ref.MIXER}


@lru_cache(maxsize=1)
def _tag_types() -> dict[str, str]:
    """Tag prefix to reference type, from the two tagging-convention fields of the workbook."""
    found: dict[str, str] = {}
    for field in ("api_14c_tag", "other_tags"):
        for name, item in library()["equipment"].items():
            for prefix in re.findall(r"\b([A-Z]{1,4})-(?:[Xx]{2,}|\d)", item[field]):
                found.setdefault(prefix, name)
    return {**found, **_PREFIX_TYPES}


def match_type(eq: dict[str, Any]) -> str:
    """Reference type of an equipment item, from its name and purpose, then its kind, then its tag."""
    families, default = _KIND_FAMILIES.get(str(eq.get("kind") or "").lower(), (None, ""))
    equipment = library()["equipment"]
    name = " ".join(str(eq.get("name") or "").split())
    purpose = " ".join(str(eq.get("purpose") or "").split())
    for text in (f"{name}. {re.split(r'(?<=[a-z])[.:]', purpose)[0]}", purpose[:400]):
        for pattern, kind in _NAME_TYPES:
            if families and equipment[kind]["family"] not in families:
                continue
            if re.search(pattern, text, re.I):
                return kind
    return default or _tag_types().get(tag_prefix(eq.get("tag") or eq.get("base")), "")


# --- Fluids ------------------------------------------------------------------------------------

_GAS_WORDS = re.compile(r"vapou?r|\bgas\b|\bair\b|nitrogen|\bn2\b|\bh2\b|hydrogen|reformate|syngas|steam|exhaust|methane", re.I)
_LIQUID_WORDS = re.compile(r"liquid|water|\bcw[sr]\b|\boil\b|crude|condensate|slurry|amine|glycol|solvent|caustic|\blpg\b", re.I)
_FLAMMABLE = re.compile(r"ammonia|\bnh3\b|hydrogen|\bh2\b|reformate|syngas|fuel|methane|hydrocarbon|\blpg\b|natural gas|process gas|buyback|crude|\boil\b|methanol|propane|butane|naphtha", re.I)
_TOXIC = re.compile(r"ammonia|\bnh3\b|h2s|sour|chlorine|carbon monoxide|\bco\b|\bacid\b|phosgene", re.I)
_CONDENSABLE = re.compile(r"\bair\b|wet|natural gas|fuel gas|hydrocarbon|crude|steam", re.I)


_NAMED_FLUID = re.compile(
    r"\b((?:fuel|natural|buyback|process|sour|acid|vent|flare|lift|seal|recycle) gas|instrument air|plant air|nitrogen|ammonia|steam|cooling water|"
    r"produced water|condensate|crude(?: oil)?|lube oil|glycol|amine|hydrogen|methanol|syngas|reformate|lpg)\b",
    re.I,
)


def named_fluid(text: object) -> str:
    """The fluid named in an equipment name or a place, such as fuel gas in HP FUEL GAS KO DRUM."""
    m = _NAMED_FLUID.search(str(text or ""))
    return m.group(1).lower() if m else ""


def _phase(fluid: str, vapour: object) -> str:
    if isinstance(vapour, (int, float)):
        return "gas" if vapour >= 0.5 else "liquid"
    if _LIQUID_WORDS.search(fluid):
        return "liquid"
    return "gas" if _GAS_WORDS.search(fluid) else ""


_INERT = re.compile(r"nitrogen|\bn2\b|argon|carbon dioxide|\bco2\b", re.I)
_AMMONIA = re.compile(r"ammonia|\bnh3\b", re.I)
_CORROSIVE = re.compile(r"caustic|\bacid\b(?! gas)", re.I)


def _celsius(value: float | None, unit: str) -> float | None:
    return (value - 32) / 1.8 if value is not None and "f" in unit.lower() else value


def _released(fluid: str, mix: dict[str, Any] | None = None) -> str:
    return "hydrogen-rich gas" if rich(mix or {}, fluid) else fluid


def _harm(fluid: str, mix: dict[str, Any] | None = None, temp: float | None = None, *, flammable: bool = False) -> str:
    """What a release of this fluid does to people. temp in °C decides whether burns are named."""
    mix = mix or {}
    share = lambda *names: sum(float(v or 0) for k, v in mix.items() if any(n in k.upper() for n in names))  # noqa: E731
    toxic = bool(_TOXIC.search(fluid)) or share("SULFIDE", "SULPHIDE", "H2S") > 0.0001 or share("MONOXIDE") > 0.01
    burns = temp is not None and temp >= 60 or bool(re.search(r"steam|exhaust|flue|hot oil", fluid, re.I))
    if _CORROSIVE.search(fluid):
        return "chemical burns and personnel injury"
    if toxic:
        also = ", fire" if _FLAMMABLE.search(fluid) and not _AMMONIA.search(fluid) else ""
        return f"toxic exposure{also} and personnel injury"
    if _FLAMMABLE.search(fluid) or rich(mix, fluid) or (flammable and fluid == "process fluid"):
        return "fire, burns and personnel injury" if burns and _phase(fluid, None) == "liquid" else "fire and personnel injury"
    if _INERT.search(fluid):
        return "asphyxiation and personnel injury"
    if burns:
        return "burns and personnel injury"
    return "personnel injury" if fluid == "process fluid" else "personnel injury from the pressure release"


def _loss(fluid: str, harm: str) -> str:
    return f"Loss of containment of {fluid}, with potential for {harm}."


# --- Context of one equipment item in one node -------------------------------------------------

def _num(value: object) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _parts(value: object, unit: str) -> tuple[list[float], str]:
    """The numbers of a design or operating value, without PFD stream numbers, and its unit."""
    if _num(value) is not None:
        return [float(value)], unit
    text = re.sub(r"\d{3,4}\s*(?:->|→)\s*\d{3,4}\s*:?", " ", str(value or ""))
    named = re.search(r"\b(barg|bara|bar|psig|psia|psi|kpag)\b|(°\s*f|\bdeg f\b)", text, re.I)
    if named:
        unit = "°F" if named.group(2) else named.group(1).lower()
    return [float(n) for n in re.findall(r"(?<![\w.])-?\d+(?:\.\d+)?", text)], unit


def _letters(node: dict[str, Any], eq: dict[str, Any]) -> list[str]:
    base = str(eq.get("base") or "")
    marked = [str(e.get("tag") or "") for e in (node.get("color_node") or {}).get("equipment") or []]
    found = {t[len(base):] for t in marked if base and t.startswith(base) and re.fullmatch(r"[A-Z]", t[len(base):])}
    for text in (str(eq.get("purpose") or ""), norm_tag(eq.get("tag"))):
        m = re.match(re.escape(base) + r"([A-Z](?:/[A-Z])+)", text) if base else None
        if m:
            found.update(m.group(1).split("/"))
    return sorted(found)


def _range(base: str, letters: list[str]) -> str:
    if len(letters) < 2:
        return base + "".join(letters)
    run = [chr(ord(letters[0]) + i) for i in range(len(letters))]
    return f"{base}{letters[0]}–{letters[-1]}" if letters == run and len(run) > 2 else base + "/".join(letters)


def _valve_train(node: dict[str, Any], letters: list[str], valve: str) -> list[str]:
    """The train a valve serves. XV-20408A on a cooler that all trains share does not belong to train A."""
    m = re.search(r"\d([A-Z])$", valve)
    if not m or m.group(1) not in letters:
        return []
    placed = [*(node.get("valves") or []), *(node.get("pid_symbols") or [])]
    owner = next((str(v.get("equipment") or "") for v in placed if v.get("tag") == valve), "")
    item = next((e for e in node.get("equipment_items") or [] if owner and owner.startswith(str(e.get("base") or "-"))), None)
    return [m.group(1)] if item is None or m.group(1) in _letters(node, item) else []


def _burner_pass(eq: dict[str, Any], visit: dict[str, Any]) -> str:
    """air or fuel when this pass goes through the burner side of a fired unit. Reformate can be the fuel, so the stream numbers decide."""
    streams = [str(s) for s in visit.get("streams") or []] + ["", ""]
    purpose = str(eq.get("purpose") or "")
    named = lambda pattern: (re.search(pattern, purpose, re.I) or [None, None])[1]  # noqa: E731
    if streams[0] and streams[0] == named(r"fuel on stream (\d+)"):
        return "fuel"
    if streams[0] and streams[0] == named(r"\bair on stream (\d+)"):
        return "air"
    out = str(visit.get("fluid_out") or "")
    if (streams[1] and streams[1] == named(r"exhaust leaves on stream (\d+)")) or re.search(r"exhaust|flue", out, re.I):
        return "air" if re.search(r"\bair\b", str(visit.get("fluid") or ""), re.I) else "fuel"
    return ""


class Context:
    """What the reference lines need to know about one equipment item, at one pass of the flow."""

    def __init__(self, node: dict[str, Any], eq: dict[str, Any], *, side: str = "inlet", valve: str = "", trains: list[str] | None = None) -> None:
        self.node, self.eq, self.side, self.valve = node, eq, side, valve
        self.type = match_type(eq)
        self.family = library()["equipment"].get(self.type, {}).get("family", "")
        self.base = str(eq.get("base") or eq.get("tag") or "this equipment")
        visits = eq.get("visits") or []
        self.visit = (visits[-1] if side == "outlet" else visits[0]) if visits else {}
        self.letters = _letters(node, eq)
        self.trains = [t for t in trains if t in self.letters] if trains else _valve_train(node, self.letters, valve)

        self.fluid = str(self.visit.get("fluid") or eq.get("fluid") or named_fluid(eq.get("name")) or "process fluid")
        self.phase = _phase(self.fluid, self.visit.get("vapour"))
        self._other_side()
        # Air and fuel go to the burner side of a fired unit, not through its tubes.
        burner = re.search(r"\bair\b|\bfuel\b", self.fluid, re.I) if self.type in ref.FIRED else None
        # A heater can also warm fuel gas in its tubes, so fuel counts as burner fuel only when the tube-side fluid is known.
        self.fire_side = burner.group().lower() if burner and (self.other or burner.group().lower() == "air") else ""
        if self.type in ref.FIRED and not self.fire_side:
            self.fire_side = _burner_pass(eq, self.visit)
        self._limits()

    # Sides of an exchanger

    def _other_side(self) -> None:
        eq = self.eq
        others = [v for v in [*(eq.get("visits") or []), *(eq.get("other_visits") or [])] if v.get("fluid") and v["fluid"] != self.fluid]
        self.other_visit = others[0] if others else {}
        self.other = str(self.other_visit.get("fluid") or "")
        # A feed/product exchanger carries the same stream on both sides, so both sides stop together.
        self.series = any(v is self.other_visit for v in eq.get("visits") or [])
        t_in, t_out = _num(self.visit.get("t_in")), _num(self.visit.get("t_out"))
        self.temp_side = ""
        if self.family == "exchanger" and t_in is not None and t_out is not None and t_in != t_out:
            self.temp_side = "cold" if t_out > t_in else "hot"
        self.p_here, self.p_other = _num(self.visit.get("p_in")), _num(self.other_visit.get("p_in"))

    def _limits(self) -> None:
        eq = self.eq
        unit_p, unit_t = str(eq.get("unit_p") or "barg"), str(eq.get("unit_t") or "°C")
        # Two design values are written hot / cold for exchangers, process / burner for reactors, suction / discharge for machines.
        second = self.temp_side == "cold" or bool(self.fire_side) or self.family in {"compressor", "pump"}
        pick = lambda values: (values[1] if second and len(values) == 2 else values[0]) if values else None  # noqa: E731
        des_p, self.unit_p = _parts(eq.get("design_pressure"), unit_p)
        des_t, self.unit_t = _parts(eq.get("design_temperature"), unit_t)
        self.des_p = max(des_p) if des_p and re.search(r"\bto\b", str(eq.get("design_pressure")), re.I) else pick(des_p)
        # Heater rules speak of the tubes, whose design temperature is the first value also when the node is the air or fuel side.
        self.des_t = des_t[0] if self.fire_side and des_t else pick(des_t)
        self.estimated = bool(eq.get("design_estimated"))
        self.rated_p = min(des_p) if des_p and not self.estimated else None
        op_p = [p for p in (self.p_here, _num(self.visit.get("p_out"))) if p is not None] or _parts(eq.get("operating_pressure"), unit_p)[0][:1]
        op_t = [t for t in (_num(self.visit.get("t_in")), _num(self.visit.get("t_out"))) if t is not None] or _parts(eq.get("operating_temperature"), unit_t)[0][:1]
        self.op_p = max(op_p) if op_p else None
        self.op_t = max(op_t) if op_t else None
        upstream = _num(self.visit.get("p_source"))
        hottest = [t for t in (_num(self.visit.get("t_source")), _num(self.other_visit.get("t_in")), self.op_t) if t is not None]
        self.source_t = max(hottest) if hottest else None
        self.source_p = max(p for p in (upstream, self.op_p) if p is not None) if upstream is not None or self.op_p is not None else None

    @property
    def below_p(self) -> bool:
        """The PFD shows that the source stays under a design pressure that was read on the drawing."""
        return not self.estimated and self.source_p is not None and self.des_p is not None and self.source_p < self.des_p

    @property
    def below_t(self) -> bool:
        return not self.estimated and self.source_t is not None and self.des_t is not None and self.source_t < self.des_t

    # Names

    @property
    def tag(self) -> str:
        return _range(self.base, self.trains) if self.trains else self.range_tag

    @property
    def range_tag(self) -> str:
        return _range(self.base, self.letters) if self.letters else str(self.eq.get("tag") or self.base)

    def _neighbour(self, key: str) -> str:
        base = str(self.visit.get(f"{key}_base") or "")
        if base:
            item = next((e for e in self.node.get("equipment_items") or [] if e.get("base") == base), {"base": base})
            letters = _letters(self.node, item)
            return _range(base, [t for t in self.trains if t in letters] or letters)
        return str(self.visit.get(key) or self.eq.get(key) or ("the downstream system" if key == "next" else "the upstream system"))

    def _beyond(self, visit: dict[str, Any], fluid: str) -> str:
        base = str(visit.get("next_base") or "")
        if base:
            item = next((e for e in self.node.get("equipment_items") or [] if e.get("base") == base), {"base": base})
            return _range(base, _letters(self.node, item))
        return str(visit.get("next") or f"the {fluid} system downstream")

    def _burner_in_node(self) -> bool:
        """Causes on the air, fuel and exhaust lines belong only to a node that holds those lines."""
        if self.fire_side or any(_burner_pass(self.eq, v) or re.search(r"\bair\b", str(v.get("fluid") or ""), re.I) for v in self.eq.get("visits") or []):
            return True
        # A marked node can take in the burner lines beside its process path. Unmarked nodes read every label nearby, so theirs do not count.
        marked = self.node.get("color_node") or {}
        labels = [f"{c.get('service') or ''} {c.get('place') or ''}" for c in [*(marked.get("connectors") or []), *(marked.get("connections") or [])] if isinstance(c, dict)]
        return any(re.search(r"combustion|\bfuel|burner|flue|exhaust", label, re.I) for label in labels)

    # Conditions of the rules

    def has(self, word: str) -> bool:
        if word.startswith("!"):
            return not self.has(word[1:])
        blob = " ".join(str(self.eq.get(k) or "") for k in ("name", "purpose", "process_role", "working_principle"))
        both = f"{self.fluid} {self.other}"
        if word in {"hazard", "own hazard"} and self.fluid == "process fluid":
            return True  # An unknown fluid is not assumed to be harmless.
        if word == "hazard":
            return bool(self.node.get("flammable") or _FLAMMABLE.search(both) or _TOXIC.search(both))
        if word == "own hazard":
            return bool(_FLAMMABLE.search(self.fluid) or _TOXIC.search(self.fluid))
        if word == "pressurised":
            limit = 10 if self.unit_p.startswith("psi") else 0.7
            return self.source_p is None or self.source_p >= limit
        if word == "letdown":
            return self.source_p is None or self.source_p >= (150 if self.unit_p.startswith("psi") else 10)
        if word == "flammable":
            return bool(self.node.get("flammable") or _FLAMMABLE.search(both))
        if word in {"liquid", "gas"}:
            return self.phase in {word, ""}
        if word in {"cold", "hot"}:
            return self.temp_side == word
        if word == "series":
            return self.series
        if word == "coolant":
            return bool(re.search(r"cooling|chilled|\bwater\b|\bair\b", self.other, re.I)) or not self.other
        if word == "sides":
            return self.p_here is not None and self.p_other is not None and self.p_here != self.p_other
        if word in {"weak", "connected", "mixed"}:
            # Rated: each side of the exchanger can take the pressure of the other side.
            high, low = max(self.p_here or 0, self.p_other or 0), min(self.p_here or 0, self.p_other or 0)
            if self.rated_p is None or self.rated_p < high:
                return word == "weak"
            return word == ("connected" if high > 1.5 * low else "mixed")
        if word == "water":
            return bool(re.search(r"water|steam|condensate", both, re.I))
        if word == "condensing":
            return bool(re.search(r"condens|reboiler|steam", f"{blob} {both}", re.I))
        if word == "condensable":
            return self.phase == "liquid" or bool(_CONDENSABLE.search(self.fluid))
        if word == "exo":
            return not re.search(r"endotherm|crack|reform|dehydrogen", blob, re.I)
        if word == "hydrogen":
            return bool(re.search(r"hydrogen|\bh2\b|reformate|syngas", both, re.I))
        if word == "sulphur":
            return bool(re.search(r"sul(ph|f)ur|\bh2s\b|fuel oil|coal", f"{blob} {both}", re.I))
        if word == "lowside":
            return (self.p_here or 0) < (self.p_other or 0)
        if word == "clean":
            return clean_gas(self.fluid, self.visit.get("mix_in"))
        if word in {"veryhot", "chill"}:
            temps = [t for t in (_num(self.visit.get("t_in")), _num(self.visit.get("t_out"))) if t is not None] or ([self.op_t] if self.op_t is not None else [])
            coldest = _celsius(min(temps), self.unit_t) if temps else None
            if word == "veryhot":
                return coldest is not None and coldest >= 200
            # Brittle fracture needs a gas that cools when it expands, a real pressure drop and metal that is not far above ambient.
            h2 = bool(re.search(r"hydrogen|\bh2\b|reformate|syngas", self.fluid, re.I)) or rich(self.visit.get("mix_in") or {}, self.fluid)
            return not h2 and self.has("letdown") and (coldest is None or coldest < 150)
        if word == "burner":
            return self._burner_in_node()
        if word == "own":
            return self.family == "valve"
        raise ValueError(f"Unknown condition in reference_rules.py: {word}")

    # Text

    def words(self, *, trains: bool = False) -> dict[str, str]:
        """Values for the placeholders. trains=True names every train, for text that is the same for each of them."""
        tag = self.range_tag if trains else self.tag
        blob = f"{self.eq.get('name') or ''} {self.eq.get('purpose') or ''}"
        other = self.other or "other side"
        here_high = (self.p_here or 0) >= (self.p_other or 0)
        nxt, other_next = self._neighbour("next"), self._beyond(self.other_visit, other)
        hot_here = self.temp_side != "cold"
        # The values decide which wording fits. The wording itself carries no numbers.
        def over(below: bool, known: bool) -> str:
            if below:
                return "leading to potential overpressure (if shut-in pressure exceeds design) and"
            return "leading to pressure above the design pressure and" if known else "leading to potential overpressure and"

        known_p = not self.estimated and self.source_p is not None and self.des_p is not None
        over_p = over(self.below_p, known_p)
        over_t = "leading to potential exceedance of the design temperature and" if self.below_t else "leading to temperature above the design temperature and"
        over_down, self.down_below = over_p, self.below_p
        if self.side == "outlet":
            after = next((e for e in self.node.get("equipment_items") or [] if e.get("base") == self.visit.get("next_base")), None)
            limits = Context(self.node, after) if after else None
            known = bool(limits and limits.des_p is not None and not limits.estimated and self.source_p is not None)
            self.down_below = known and self.source_p < limits.des_p
            over_down = over(self.down_below, known)
        product = str(self.visit.get("fluid_out") or self.fluid)
        jacket = "jacket" in blob.lower()
        mix_in, mix_out, mix_other = self.visit.get("mix_in") or {}, self.visit.get("mix_out") or {}, self.other_visit.get("mix_in") or {}
        temp = _celsius(self.op_t, self.unit_t)
        others = [t for t in (_num(self.other_visit.get("t_in")), _num(self.other_visit.get("t_out"))) if t is not None]
        temp_other = _celsius(max(others), self.unit_t) if others else None
        flammable = bool(self.node.get("flammable"))
        own = (_released(self.fluid, mix_in), _harm(self.fluid, mix_in, temp, flammable=flammable))
        second = (_released(self.other, mix_other), _harm(self.other, mix_other, temp_other)) if self.other else own
        risky = lambda fluid: bool(_FLAMMABLE.search(fluid) or _TOXIC.search(fluid))  # noqa: E731
        worst = second if self.other and risky(self.other) and not risky(self.fluid) else own
        # What leaves through a burst tube is the fluid in the tubes, also when the node is the burner side.
        tube = second if self.fire_side and self.other else own
        high = own if here_high else second
        out = (_released(product, mix_out), _harm(product, mix_out, temp, flammable=flammable))
        firebox = "combustion jacket" if jacket else "firebox"

        def inside(fluid: str, harm: str) -> str:
            if self.type == ref.ELECTRIC:
                return _loss(fluid, harm)
            # Inside a fired enclosure even ammonia burns.
            end = "fire and personnel injury" if _FLAMMABLE.search(fluid) or "fire" in harm else harm
            return f"Release of {fluid} into the {firebox}, with potential for {end}."

        words = {
            "eq": tag,
            "fluid": self.fluid,
            "other": other,
            "other_side": f"{self.other} side" if self.other else "other side",
            "next": nxt,
            "prev": self._neighbour("prev"),
            "other_next": other_next,
            "down": nxt if self.side == "outlet" else tag,
            "valve": self.valve or "the control valve",
            "hp_fluid": self.fluid if here_high else other,
            "lp_fluid": other if here_high else self.fluid,
            "lp_next": other_next if here_high else nxt,
            "hot_fluid": self.fluid if hot_here else other,
            "hot_next": nxt if hot_here else other_next,
            "cold_fluid": other if self.temp_side == "cold" and self.other and not self.series else self.fluid,
            "cold_next": other_next if self.temp_side == "cold" and self.other and not self.series else nxt,
            "des_p": "the design pressure",
            "des_t": "the design temperature",
            "op_t": "the operating temperature",
            "over_p": over_p,
            "over_down": over_down,
            "over_t": over_t,
            "product": product,
            "loc": _loss(*worst),
            "loc_own": _loss(*own),
            "loc_hp": _loss(*high),
            "impact": f"with potential for {worst[1]}",
            "impact_own": f"with potential for {own[1]}",
            "impact_hp": f"with potential for {high[1]}",
            "inside": inside(*tube),
            "inside_out": inside(*out),
            "released": own[0],
            "worst": worst[0],
            "harm": own[1],
            "body": {ref.PLATE: "plate pack", ref.AIR: "header box"}.get(self.type, "shell"),
            "firebox": firebox,
            "firing": "with continued heating" if self.type == ref.ELECTRIC else "with continued burner firing",
            "heat_source": "the heating elements stay on" if self.type == ref.ELECTRIC else ("the jacket burner still fires" if jacket else "the burners still fire"),
            "heated": "the heating elements" if self.type == ref.ELECTRIC else "the tubes",
            "conversion": reaction(self.eq) if reacts(self) else "heating",
            "made": f"{made(self, product)} feed" if product not in {self.fluid, "process fluid"} else "feed",
        }
        for key in ("fluid", "hp_fluid", "lp_fluid", "hot_fluid", "conversion"):
            words[key[:1].upper() + key[1:]] = words[key][:1].upper() + words[key][1:]
        words.update(specifics(self, words))
        return words

    def write(self, text: str, *, trains: bool = False, words: dict[str, str] | None = None) -> str:
        out = text.format(**(words or self.words(trains=trains)))
        out = re.sub(r"(?<=[a-z0-9A-Z)]\. )([a-z])", lambda m: m.group(1).upper(), out)
        return out[:1].upper() + out[1:]


# --- Rows --------------------------------------------------------------------------------------

def _drawn(ctx: Context) -> list[dict[str, Any]]:
    """Everything the P&ID shows for the node, with the protection read beside it."""
    extra = [{"tag": r["tag"], "equipment": r["base"], "alarms": r["marks"], "duty": r.get("duty")} for r in ctx.node.get("protection") or []]
    read = {r["tag"] for r in extra}
    return [*(i for i in [*(ctx.node.get("instruments") or []), *(ctx.node.get("valves") or [])] if i.get("tag") not in read), *extra]


def _fitted(ctx: Context, prefixes: tuple[str, ...]) -> bool:
    """True when the P&ID shows one of these tags on this equipment."""
    if prefixes and prefixes[0] == "BSL" and any(r.get("duty") == "flame" or tag_prefix(r["tag"]) == "BI" for r in ctx.node.get("protection") or [] if r["base"] == ctx.base):
        return True
    for item in _drawn(ctx):
        if item.get("duty") in {"flame", "combustion"} and prefixes == ref.ANALYSER:
            continue
        owner = str(item.get("equipment") or "")
        if owner and not owner.startswith(ctx.base):
            continue
        if tag_prefix(item.get("tag")) in prefixes:
            return True
    return False


def _measured(ctx: Context, prefixes: tuple[str, ...], text: str) -> tuple[bool, list[str]]:
    """Whether a transmitter carries the alarm mark (HH, LL) of a switch, and the transmitters that could."""
    switch = re.fullmatch(r"(PD|[PTFL])S(H|L)[HL]?", prefixes[0])
    # A process transmitter says nothing about lube oil, instrument air, fuel or the burner.
    if not switch or re.search(r"lube|instrument-air|fuel pressure|firebox|sheath|bearing|combustion-air|exhaust|blanket", text):
        return False, []
    variable, level = switch.groups()
    names = ("PD", "DP") if variable == "PD" else (variable,)
    marks = {level * 2} if "trip" in text else {level, level * 2}
    tags = []
    for item in _drawn(ctx):
        owner, prefix = str(item.get("equipment") or ""), tag_prefix(item.get("tag"))
        if item.get("duty") == "flame":
            continue
        if owner and not owner.startswith(ctx.base) or not any(re.fullmatch(name + r"(I|T|IT|IC|ICA|E)", prefix) for name in names):
            continue
        if marks & set(item.get("alarms") or []):
            return True, []
        tags.append(str(item.get("tag")))
    return False, train_tags(tags)


def _recommendations(ctx: Context, rule: ref.Rule, words: dict[str, str] | None = None) -> list[str]:
    out = []
    for text, prefixes in rule.sg:
        if prefixes and _fitted(ctx, prefixes):
            continue
        said = text.format(**(words or ctx.words(trains=True)))
        marked, transmitters = _measured(ctx, prefixes, text) if prefixes else (False, [])
        if marked:
            continue
        if transmitters:
            out.append(f"Confirm that {' or '.join(transmitters[:3])} provides {said}. That function was not read on the P&ID.")
        elif prefixes:
            out.append(f"Consider {said}. It was not identified on the P&ID.")
        elif re.match(r"(a|an|two)\b", said):
            out.append(f"Confirm that {said} is provided." if not said.startswith("two") else f"Confirm that {said} are provided.")
        else:
            out.append(f"Confirm {said}.")
    return out


def consequences(ctx: Context, deviation: str, modes: str, *, family: str = "", kind: str = "") -> list[dict[str, Any]]:
    """Reference consequences of one cause. Empty when the workbook has no line for it."""
    family, kind = family or ctx.family, kind or ctx.type
    happened = set(modes.split())
    if ctx.fire_side and family == "heater":
        happened = {m for mode in happened for m in _FIRE_SIDE[ctx.fire_side].get((deviation, mode), "" if mode in _TUBE_MODES else mode).split()}
    out: list[dict[str, Any]] = []
    words = shared = None
    for rule in ref.RULES.get(family, {}).get(deviation, []):
        if not happened & set(rule.modes) or (rule.types and kind not in rule.types):
            continue
        if not all(ctx.has(word) for word in rule.when):
            continue
        c = rule.c
        if words is None:
            words = ctx.words()
            shared = ctx.words(trains=True) if ctx.trains else words
        if rule.cc == "Safety" and c > 1:
            # Not hazardous, or a pressure or temperature the PFD shows to stay below design: one rank less severe.
            below = {"{over_p}": ctx.below_p, "{over_down}": ctx.down_below, "{over_t}": ctx.below_t}
            own = family == "exchanger" and deviation == ref.MORE_P and "{loc_own}" in rule.text
            c += int(not ctx.has("own hazard" if own else "hazard")) + int(any(mark in rule.text and known for mark, known in below.items()))
        out.append({"text": ctx.write(rule.text, words=words), "c": min(c, 5), "cc": rule.cc, "recommend": _recommendations(ctx, rule, shared)})
    return out


# What a change of the air or fuel stream means for a fired unit. The other tube-side modes do not apply to it.
_TUBE_MODES = {"starve", "lowflow", "blocked", "open", "back", "loss", "vent", "cooling", "foreign", "fouling", "wrong", "heatloss"}
_FIRE_SIDE = {
    "air": {
        (ref.NO, "starve"): "airloss", (ref.HIGH, "open"): "airhigh", (ref.REV, "back"): "fireback",
        (ref.MORE_P, "blocked"): "firebox", (ref.LESS_P, "loss"): "airlow", (ref.LESS_P, "vent"): "airlow",
    },
    "fuel": {
        (ref.NO, "starve"): "fuelloss", (ref.HIGH, "open"): "fuelhigh", (ref.REV, "back"): "fireback fuellow",
        (ref.MORE_P, "blocked"): "firebox", (ref.LESS_P, "loss"): "fuellow", (ref.LESS_P, "vent"): "fuellow",
        (ref.LEVEL, "foreign"): "fuelliquid",
    },
}


def causes(ctx: Context, key: str) -> list[tuple[str, str]]:
    """(mode, cause) pairs of the workbook for this equipment, apart from valve tags."""
    return [
        (mode, ctx.write(text))
        for mode, text, types, when in ref.CAUSES.get(ctx.family, {}).get(key, [])
        if (not types or ctx.type in types) and all(ctx.has(word) for word in when.split())
        # The loss of the node's own air or fuel stream is already a cause of the node.
        and not (ctx.fire_side and ctx.family == "heater" and (mode in _TUBE_MODES or mode == f"{ctx.fire_side}loss"))
    ]


def join(*groups: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    out, seen = [], set()
    for cons in (c for group in groups for c in group):
        if cons["text"] not in seen:
            seen.add(cons["text"])
            out.append(cons)
    return out


_PLUG_TYPES = {ref.FILTER, ref.SAND, ref.RO, ref.EDI, ref.DRYER, ref.PLATE, ref.SHELL, ref.AIR, ref.HAIRPIN, ref.CHILLER, ref.BED_COOLER}


def _plug_item(eq: dict[str, Any]) -> bool:
    """Filters and exchangers can plug. A reactor tube blockage is already its own cause."""
    kind = str(eq.get("kind") or "").lower()
    return kind in {"filter", "exchanger", "heat_exchanger"} or match_type(eq) in _PLUG_TYPES


def _bank_name(ctx: Context) -> str:
    if len(ctx.letters) < 2:
        return ctx.range_tag
    noun = "filters" if ctx.type in {ref.FILTER, ref.SAND, ref.RO, ref.EDI, ref.DRYER} else "exchangers" if ctx.family == "exchanger" else "units"
    return f"one of the {noun} {ctx.base}{'/'.join(ctx.letters)}"


def _one_train(text: str, node: dict[str, Any]) -> str:
    """A plug in one parallel unit pressurises that unit, not the whole bank."""
    words = {"filter": "filters", "exchanger": "exchangers", "heat_exchanger": "exchangers", "reactor": "reactors"}
    for item in node.get("equipment_items") or []:
        ctx = Context(node, item)
        if len(ctx.letters) < 2 or ctx.range_tag not in text:
            continue
        noun = words.get(str(item.get("kind") or "").lower()) or ("filters" if ctx.type in {ref.FILTER, ref.SAND} else "exchangers" if ctx.family == "exchanger" else "reactors" if ctx.family in {"reactor", "heater"} else "units")
        text = text.replace(ctx.range_tag, f"one of the {noun} {ctx.base}{'/'.join(ctx.letters)}")
    return text


def _outlet_next(eq: dict[str, Any]) -> str:
    visits = eq.get("visits") or []
    return str((visits[-1] if visits else {}).get("next_base") or "")


def _after(node: dict[str, Any], eq: dict[str, Any]) -> list[dict[str, Any]]:
    items = {str(item.get("base") or ""): item for item in node.get("equipment_items") or []}
    seen = {str(eq.get("base") or "")}
    found: list[dict[str, Any]] = []
    base = _outlet_next(eq)
    while base and base not in seen and base in items:
        seen.add(base)
        found.append(items[base])
        base = _outlet_next(items[base])
    return found


def _spot(node: dict[str, Any], base: str) -> dict[str, Any] | None:
    for item in (node.get("color_node") or {}).get("equipment") or []:
        tag = str(item.get("base") or item.get("tag") or "")
        if tag == base or tag.startswith(base):
            return item
    return None


def _branch_before(valve: dict[str, Any], spot: dict[str, Any] | None, branches: list[dict[str, Any]]) -> bool:
    if not spot or valve.get("x") is None or spot.get("x") is None:
        return False
    here, origin = float(valve["x"]), float(spot["x"])
    direction = 1 if here >= origin else -1
    for branch in branches:
        if branch.get("x") is None or int(branch.get("page") or 0) != int(valve.get("page") or 0):
            continue
        line = float(branch.get("line_y") or valve.get("y") or 0)
        if abs(line - float(valve.get("y") or 0)) > 25:
            continue
        point = float(branch["x"])
        if (point - origin) * direction > 8 and (here - point) * direction > 0:
            return True
    return False


def _outlets_of(node: dict[str, Any], item: dict[str, Any]) -> list[dict[str, Any]]:
    base = str(item.get("base") or "")
    found = []
    for valve in node.get("valves") or []:
        owner = str(valve.get("equipment") or "")
        if not base or not owner.startswith(base) or str(valve.get("side") or "") != "outlet":
            continue
        if (valve.get("role") or "process") in {"psv", "bypass", "drain", "vent"}:
            continue
        if valve.get("normally_closed") or tag_prefix(valve.get("tag")) in {"PSV", "PRV", "TRV"} or not re.search(r"\d", str(valve.get("tag") or "")):
            continue
        found.append(valve)
    return found


def _blocking_valves(node: dict[str, Any], item: dict[str, Any]) -> list[dict[str, Any]]:
    """Outlet valves that stop the whole flow. A valve past an open branch does not."""
    valves = _outlets_of(node, item)
    if not valves:
        return []
    branches = list(node.get("branch_valves") or (node.get("color_node") or {}).get("branch_valves") or [])
    spot = _spot(node, str(item.get("base") or ""))
    if branches:
        return [valve for valve in valves if not _branch_before(valve, spot, branches)]
    placed = [valve for valve in valves if valve.get("x") is not None]
    if len(valves) > 1 and placed:
        same = [valve for valve in placed if spot and int(valve.get("page") or 0) == int(spot.get("page") or 0)] or placed
        origin = float(spot["x"]) if spot and spot.get("x") is not None else min(float(valve["x"]) for valve in same)
        return [min(same, key=lambda valve: abs(float(valve["x"]) - origin))]
    return valves


def _blocked_path(node: dict[str, Any], eq: dict[str, Any], out: Context) -> list[tuple[str, list[dict[str, Any]], str]]:
    """Name the valve closure or plug that blocks the outlet. A path is not blocked without a cause."""
    fluid = str(out.visit.get("fluid_out") or out.fluid or "process")
    if fluid == "process fluid":
        fluid = "process"
    start, nxt = out.range_tag, out._neighbour("next")
    tag = str(eq.get("tag") or out.base)
    whole = consequences(out, ref.MORE_P, "blocked")
    one = [{**row, "text": _one_train(str(row.get("text") or ""), node)} for row in whole]
    rows: list[tuple[str, list[dict[str, Any]], str]] = []
    seen: set[str] = set()

    def add(text: str, cons: list[dict[str, Any]]) -> None:
        if text not in seen and cons:
            seen.add(text)
            rows.append((text, cons, tag))

    after = _after(node, eq)
    for item in after:
        valves = _blocking_valves(node, item)
        if not valves:
            continue
        holder = Context(node, item).range_tag
        beside = str(item.get("base") or "") == str(out.visit.get("next_base") or "")
        for valve in valves:
            if beside:
                add(f"{valve.get('tag')} closes. {fluid[:1].upper() + fluid[1:]} cannot leave {holder}, so the path from {start} to {nxt} is blocked.", whole)
            else:
                add(f"{valve.get('tag')} closes. {fluid[:1].upper() + fluid[1:]} cannot leave {holder}, so the path from {start} is blocked.", whole)
        break
    if after and _plug_item(after[0]):
        ctx = Context(node, after[0])
        who = _bank_name(ctx)
        less = " Plugging of all the filters at the same time is less likely." if ctx.type in {ref.FILTER, ref.SAND, ref.RO, ref.EDI, ref.DRYER} and len(ctx.letters) > 1 else ""
        train = " on that train" if len(ctx.letters) > 1 else ""
        add(f"{who[0].upper() + who[1:]} plugs.{less} The {fluid} path from {start} to {nxt} is blocked{train}.", one if train else whole)
    if _plug_item(eq):
        who = _bank_name(out)
        less = " Plugging of all the filters at the same time is less likely." if out.type in {ref.FILTER, ref.SAND, ref.RO, ref.EDI, ref.DRYER} and len(out.letters) > 1 else ""
        train = " on that train" if len(out.letters) > 1 else ""
        add(f"{who[0].upper() + who[1:]} plugs.{less} The {fluid} path from {start} to {nxt} is blocked{train}.", one if train else whole)
    return rows


def _owned(node: dict[str, Any], ctx: Context) -> list[dict[str, Any]]:
    """Valves of this equipment. Drain, vent, bypass and relief valves do not carry the flow."""
    out = []
    for valve in node.get("valves") or []:
        owner = str(valve.get("equipment") or "")
        if owner and not owner.startswith(ctx.base) or (valve.get("role") or "process") in {"psv", "bypass", "drain", "vent"}:
            continue
        if valve.get("normally_closed") or tag_prefix(valve.get("tag")) in {"PSV", "PRV", "TRV"} or not re.search(r"\d", str(valve.get("tag") or "")):
            continue
        out.append(valve)
    return out


def scenarios(node: dict[str, Any], eq: dict[str, Any], deviation: str) -> list[dict[str, Any]] | None:
    """Causes and consequences of one deviation at one equipment item. None when its type is not in the workbook."""
    ctx = Context(node, eq)
    if not ctx.family:
        return None
    rows: list[dict[str, Any]] = []
    tag = str(eq.get("tag") or ctx.base)

    def add(text: str, cons: list[dict[str, Any]], cause_tag: str = tag) -> None:
        if cons:
            rows.append({"cause": text, "valve_tag": cause_tag, "consequences": cons})

    valves = _owned(node, ctx)
    checks = [v for v in valves if tag_prefix(v.get("tag")) in {"CK", "NRV"}]
    controls = [v for v in valves if tag_prefix(v.get("tag")) in CONTROL_PREFIXES]
    outlets = [v for v in valves if v.get("side") == "outlet"]

    def at(valve: dict[str, Any]) -> Context:
        side = "outlet" if tag_prefix(valve.get("tag")) in {"LV", "LCV"} else "inlet"
        return Context(node, eq, side=str(valve.get("side") or side), valve=str(valve.get("tag")))

    def listed(key: str, dev: str) -> None:
        for mode, text in causes(ctx, key):
            add(text, consequences(ctx, dev, mode))

    out = Context(node, eq, side="outlet")
    if deviation == ref.NO:
        for v in [v for v in valves if v not in outlets][:4]:
            here = at(v)
            add(f"{here.valve} closes ahead of {here.tag}.", consequences(here, ref.NO, "starve"), here.valve)
        add(ctx.write("{fluid} supply to {eq} is lost."), consequences(ctx, ref.NO, "starve lowflow"))
        if ctx.type in {ref.FILTER, ref.SAND, ref.RO, ref.EDI, ref.DRYER}:
            add(ctx.write("{eq} plugs."), consequences(ctx, ref.NO, "plug"))
        if ctx.family in {"pump", "compressor"}:
            add(ctx.write("{eq} trips."), consequences(ctx, ref.NO, "trip"))
        listed(ref.NO, ref.NO)
        add(ctx.write("The outlet of {eq} is blocked."), join(consequences(out, ref.NO, "blocked"), consequences(out, ref.MORE_P, "blocked")))
    elif deviation == ref.HIGH:
        for v in (controls or valves)[:4]:
            here = at(v)
            add(f"{here.valve} fails open or is left fully open.", opened(here), here.valve)
        if not valves:
            add(ctx.write("A bypass around {eq} is left open."), consequences(ctx, ref.HIGH, "open"))
        listed(ref.HIGH, ref.HIGH)
    elif deviation == ref.REV:
        for v in checks:
            here = at(v)
            add(f"{here.valve} sticks open and lets flow reverse through {here.tag}.", consequences(here, ref.REV, "back"), here.valve)
        add(ctx.write("Pressure ahead of {eq} falls below the pressure at {next} after a trip or depressuring."), consequences(ctx, ref.REV, "back"))
        listed(ref.REV, ref.REV)
    elif deviation == ref.MORE_P:
        for v in outlets:
            here = at(v)
            add(f"{here.valve} closes on the outlet of {here.tag}.", consequences(here, ref.MORE_P, "blocked"), here.valve)
        if not outlets:
            for text, cons, cause_tag in _blocked_path(node, eq, out):
                add(text, cons, cause_tag)
        listed(ref.MORE_P, ref.MORE_P)
        if ctx.has("flammable"):
            fire = consequences(ctx, ref.MORE_P, "fire") or [
                {
                    "text": ctx.write("External heating of {eq}, leading to pressure build-up and potential rupture. Loss of containment of {worst}, with potential for escalation of the fire and personnel injury."),
                    "c": 2,
                    "cc": "Safety",
                    "recommend": [] if _fitted(ctx, ref.RELIEF) else [ctx.write("Consider a relief valve (PSV) sized for fire on {eq}. It was not identified on the P&ID.", trains=True)],
                }
            ]
            add(ctx.write("External fire at {eq}."), fire)
    elif deviation == ref.LESS_P:
        add(ctx.write("{fluid} supply pressure to {eq} falls."), consequences(ctx, ref.LESS_P, "loss"))
        release = {
            "text": ctx.write("Release of {released} through the open vent or drain at {eq}, with potential for {harm}."),
            "c": 3 if ctx.has("own hazard") else 5,
            "cc": "Safety",
            "recommend": [ctx.write("Confirm that the vents and drains of {eq} are plugged, capped or locked closed.", trains=True)],
        }
        add(ctx.write("A vent or drain on {eq} is opened by mistake."), join([release], consequences(ctx, ref.LESS_P, "vent")))
        for v in [v for v in controls if v in outlets]:
            here = at(v)
            add(f"{here.valve} fails open and depressures {here.tag}.", consequences(here, ref.LESS_P, "valve"), here.valve)
        listed(ref.LESS_P, ref.LESS_P)
        if controls:
            names = train_tags([str(v.get("tag")) for v in controls])
            here = Context(node, eq, valve=", ".join(names))
            add(f"Instrument air to {here.valve} is lost.", consequences(here, ref.LESS_P, "airfail", family="valve", kind=ref.CONTROL), str(controls[0].get("tag")))
    elif deviation == ref.MORE_T:
        listed(ref.MORE_T, ref.MORE_T)
        for v in [v for v in controls if tag_prefix(v.get("tag")) in {"TV", "TCV"}]:
            here = at(v)
            add(f"{here.valve} fails and overheats {here.tag}.", consequences(here, ref.MORE_T, "heat"), here.valve)
    elif deviation == ref.LESS_T:
        listed(ref.LESS_T, ref.LESS_T)
        if ctx.phase == "gas" and ctx.has("chill") and not ctx.has("hydrogen"):  # Hydrogen-rich gas does not cool when it is throttled.
            for name in train_tags([str(v.get("tag")) for v in controls]):
                here = Context(node, eq, valve=name)
                first = next(str(v.get("tag")) for v in controls if str(v.get("tag")).startswith(name.split("/")[0]))
                add(f"{name} throttles across a large pressure drop.", consequences(here, ref.LESS_T, "letdown", family="valve", kind=ref.CONTROL), first)
    elif deviation.startswith("Composition"):
        listed("As Well As" if "As Well As" in deviation else "Other Than", ref.LEVEL)
    elif deviation in {"More Level", "Less Level"}:
        high = deviation == "More Level"
        cons = consequences(ctx, ref.LEVEL, "high" if high else "low")
        add(ctx.write("Flow into {eq} is higher than flow out." if high else "Flow out of {eq} is higher than flow in."), cons)
        add(ctx.write("Level control of {eq} fails and its liquid outlet stays " + ("closed." if high else "open.")), cons)
    return rows


def opened(ctx: Context) -> list[dict[str, Any]]:
    """Consequences of a control valve that opens too far: at the equipment, then of the valve itself."""
    if tag_prefix(ctx.valve) in {"LV", "LCV"}:
        drained = consequences(ctx, ref.LEVEL, "low")
        if drained:
            return drained
    return join(
        consequences(ctx, ref.HIGH, "open"),
        consequences(ctx, ref.HIGH, "open", family="valve", kind=ref.CONTROL) if ctx.family != "valve" else [],
    )


def train_tags(tags: list[str]) -> list[str]:
    """FV-20117A and FV-20117B become FV-20117A/B."""
    trains: dict[str, set[str]] = {}
    for tag in tags:
        m = re.match(r"^(.*\d)([A-Z])$", tag)
        trains.setdefault(m.group(1) if m else tag, set()).update({m.group(2)} if m else set())
    return [stem + "/".join(sorted(letters)) for stem, letters in trains.items()]

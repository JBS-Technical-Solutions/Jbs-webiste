"""Safeguards of one cause, chosen from what the P&ID shows.

A safeguard is listed only when it can detect or stop this cause or its consequences: it sits on the affected
equipment or flow path, acts in the right direction and is independent of the loop or valve that failed.
Indication alone, hand switches and isolation valves without a trip are not safeguards.
"""

from __future__ import annotations

import re
from typing import Any

from . import reference_rules as ref
from .flow_rules import _off_node_service, _pid_side
from .protection import RELIEF_PREFIXES
from .reference import CONTROL_PREFIXES, Context, _range, _valve_train
from .tags import loop_digits, norm_tag, tag_prefix

NONE_FOUND = "None identified on the P&ID."
SHARED = "Confirm that the credited alarms and interlocks are independent of the control functions, because a P&ID note puts both in one controller."
CONTROL, ALARM, TRIP, MECHANICAL, MITIGATION = range(5)
CREDIT = {CONTROL: 0, ALARM: 1, TRIP: 1, MECHANICAL: 1, MITIGATION: 0}
MOST = 4

_WORDS = {"P": "pressure", "T": "temperature", "F": "flow", "L": "level", "PD": "differential pressure", "A": "concentration", "V": "vibration", "S": "speed"}
_LEVELS = {"H": "High", "HH": "High-high", "L": "Low", "LL": "Low-low"}
_FUNC = re.compile(r"^(PD|DP|[PTFLABVS])(ICA|IC|C|IT|I|T|E|Y|A|S)?(HH|LL|H|L)?$")
CHECKS = {"CK", "NRV"}
DETECTORS = {"GD", "GT"}
_GAS_NAMES = {"NH3": "ammonia", "O2": "oxygen", "H2": "hydrogen", "H2S": "H2S", "CO": "CO", "CO2": "CO2", "NOx": "NOx"}
_GAS_FLUID = {"NH3": r"ammonia|nh3", "H2": r"hydrogen|\bh2\b", "H2S": r"h2s|sour|sulph?ide", "CO": r"carbon monoxide|\bco\b|syngas", "O2": r"oxygen|\bair\b", "CO2": r"co2|carbon dioxide"}


def _base(tag: object) -> str:
    m = re.match(r"^([A-Z]{1,4}-\d{1,5})", norm_tag(str(tag or "")))
    return m.group(1) if m else norm_tag(str(tag or ""))


def _expand(tag: object) -> list[str]:
    text = norm_tag(str(tag or ""))
    m = re.match(r"^([A-Z]{1,6}-\d{2,5})([A-Z](?:/[A-Z])+)$", text)
    if m:
        return [m.group(1) + letter for letter in m.group(2).split("/")]
    return [text] if re.fullmatch(r"[A-Z]{1,6}-\d{2,5}[A-Z]?\d?", text) else []


def _marks(value: object) -> set[str]:
    return set(re.findall(r"HH|LL|H|L", " ".join(map(str, value)) if isinstance(value, (list, tuple, set)) else str(value or "").upper()))


def _parse(tag: str) -> dict[str, Any] | None:
    prefix = tag_prefix(tag)
    if prefix in RELIEF_PREFIXES:
        return {"var": "PSV", "func": prefix, "marks": set()}
    if prefix in CHECKS:
        return {"var": "CK", "func": prefix, "marks": set()}
    if prefix in DETECTORS:
        return {"var": "GD", "func": prefix, "marks": set()}
    m = _FUNC.match(prefix)
    if not m or not m.group(2):
        return None
    var, func, level = m.groups()
    if func in {"A", "S"} and not level:
        return None
    return {"var": "PD" if var == "DP" else var, "func": func, "marks": {level} if level else set()}


def _loop(tag: str, var: str) -> str:
    return f"{var}-{tag.split('-', 1)[1]}"


def _short(tags: list[str]) -> str:
    """TI-20201, TI-20211, TI-20221 become TI-20201/211/221. FV-1A, FV-1B, FV-1C become FV-1A–C."""
    groups: dict[str, list[str]] = {}
    for tag in sorted(set(tags)):
        m = re.match(r"^(.*\d)([A-Z])$", tag)
        groups.setdefault(m.group(1) if m else tag, []).extend([m.group(2)] if m else [])
    names = [_range(stem, letters) for stem, letters in groups.items()]
    numbered: dict[str, list[str]] = {}
    for name in names:
        m = re.fullmatch(r"([A-Z]+-\d{2})\d{3}([A-Z]?)", name)
        numbered.setdefault(m.group(1) + m.group(2) if m else name, []).append(name)
    out = []
    for members in numbered.values():
        out.append(members[0] + "".join("/" + n.split("-")[1][2:] for n in members[1:]) if len(members) > 1 else members[0])
    return ", ".join(out[:4]) + (f" and {len(out) - 4} more" if len(out) > 4 else "")


# --- Protection available to a node --------------------------------------------------------------

def _inventory(pid: dict[str, Any], bases: list[str]) -> list[dict[str, Any]]:
    """Tags of the P&ID inventory that carry the number of an equipment item, as PSV-5870B does for HBG-5870."""
    by_number: dict[str, list[str]] = {}
    for base in bases:
        if len(loop_digits(base)) == 4:
            by_number.setdefault(loop_digits(base), []).append(base)
    out = []
    for item in [*(pid.get("instruments") or []), *(pid.get("valves") or [])]:
        tag = norm_tag(item.get("tag")) if isinstance(item, dict) else ""
        owners = by_number.get(loop_digits(tag)) or []
        kind = _parse(tag) if _expand(tag) else None
        # Without its place on the line, a check valve cannot be credited.
        if len(owners) == 1 and kind and kind["var"] != "CK":
            out.append({"tag": tag, "equipment": owners[0], "alarms": item.get("alarms") or []})
    return out


def attach(node: dict[str, Any], pid: dict[str, Any], items: list[dict[str, Any]]) -> None:
    """Give the node the protection drawn for its equipment, including loops outside the node boundary."""
    drawn = pid.get("protection") if isinstance(pid.get("protection"), dict) else {}
    loops = {norm_tag(r.get("tag")): r for r in drawn.get("loops") or [] if isinstance(r, dict)}
    bases = [_base(e.get("base") or e.get("tag")) for e in items]
    ctxs = {_base(e.get("base") or e.get("tag")): Context(node, e) for e in items}
    inside = {t for i in [*(node.get("instruments") or []), *(node.get("valves") or [])] for t in _expand(i.get("tag"))}

    found: dict[str, dict[str, Any]] = {}
    banks: dict[str, dict[str, Any]] = {}
    for tag, rec in loops.items():
        if rec.get("alarms") or rec.get("duty"):
            banks.setdefault(_bank(tag), rec)
    for item in [*(node.get("instruments") or []), *(node.get("valves") or [])]:
        for tag in _expand(item.get("tag")):
            kind = _parse(tag)
            if not kind:
                continue
            rec = loops.get(tag) or {}
            kin = banks.get(_bank(tag), {}) if not rec else {}
            marks = _marks(rec.get("alarms")) if rec else _marks(kin.get("alarms")) or _marks(item.get("alarms"))
            owner = _base(item.get("equipment")) if item.get("equipment") else (bases[0] if bases else "")
            found[tag] = {
                **kind, "tag": tag, "marks": kind["marks"] | marks, "base": owner if owner in ctxs or not bases else bases[0],
                "side": str(item.get("side") or ""), "page": item.get("page"), "x": item.get("x"), "y": item.get("y"),
                "interlock": bool(rec.get("interlock") or kin.get("interlock") or item.get("interlock")),
                "duty": rec.get("duty") or kin.get("duty") or "", "gas": rec.get("measures") or kin.get("measures") or "",
                "outside": False, "off": _off_node_service(node, item),
            }

    extra = [r for t, r in loops.items() if t not in inside]
    if not node.get("color_node") and not inside:
        extra += _inventory(pid, bases)
    for rec in extra:
        tag = norm_tag(rec.get("tag"))
        kind = _parse(tag)
        owner = _base(rec.get("equipment"))
        if not kind or owner not in ctxs or tag in found:
            continue
        marks = kind["marks"] | _marks(rec.get("alarms"))
        duty = rec.get("duty") or ""
        if rec.get("page") is not None:
            # Outside the boundary only what protects the body of the equipment itself counts.
            ctx = ctxs[owner]
            near = float(rec.get("reach") or 9999) <= 260
            body = ctx.family in {"heater", "reactor", "compressor", "pump", "column", "storage"} or (ctx.family == "separator" and ctx.type != ref.FILTER)
            wanted = kind["var"] in {"T", "B", "V", "S", "A", "L"} and (marks or duty or kind["var"] == "B" or kind["func"] in {"IC", "C", "ICA"})
            if not (near and body and wanted):
                continue
        found[tag] = {
            **kind, "tag": tag, "marks": marks, "base": owner, "side": "", "page": rec.get("page"), "x": rec.get("x"), "y": rec.get("y"),
            "interlock": bool(rec.get("interlock")), "duty": duty, "gas": rec.get("measures") or "", "outside": True, "off": False,
        }
    node["protection"] = [{**r, "marks": sorted(r["marks"])} for r in found.values()]
    node["shared_controller"] = bool(drawn.get("shared_controller"))


def _bank(tag: str) -> str:
    m = re.fullmatch(r"([A-Z]+-\d{3})\d(\d[A-Z]?)", tag)
    return f"{m.group(1)}x{m.group(2)}" if m else re.sub(r"(?<=\d)[A-Z]$", "", tag)


def _family_key(rec: dict[str, Any], per_train: bool) -> str:
    tag = rec["tag"]
    m = re.fullmatch(r"([A-Z]+-\d{3})\d(\d[A-Z]?)", tag)
    if m and per_train:
        return f"{m.group(1)}x{m.group(2)}"
    return re.sub(r"(?<=\d)[A-Z]\d?$", "", tag)


# --- What each cause disturbs --------------------------------------------------------------------

def _effects(text: str) -> list[tuple[str, str]]:
    """(variable, direction) pairs that show this consequence developing."""
    t = text.lower()
    out: list[tuple[str, str]] = []

    def add(var: str, way: str, pattern: str) -> None:
        if re.search(pattern, t) and (var, way) not in out:
            out.append((var, way))

    add("B", "L", r"flame-out|unburned fuel|unstable burner|flashback|pilot flame")
    add("A", "L", r"fuel-rich|over-firing")
    add("T", "H", r"overheat|high [\w -]*temperature|temperature above|above the design temperature|exceedance of the design temperature|runaway|hot spots|accelerated reaction|rapid temperature rise|tube metal temperature|over-firing|loss of cooling|insufficient cooling|excess heat|heating and vaporisation|thermal cracking|self-heating|boiling of")
    add("T", "L", r"low [\w -]*temperature|insufficient heat|overcooling|freezing|auto-refrigeration|minimum design metal|joule-thomson|chilling|loss of reaction|reduced [\w -]* (?:conversion|heating)|formation of (?:hydrates|ice)|hydrate")
    add("PD", "H", r"high differential pressure|increased (?:bed )?pressure drop|high pressure drop|plugging of (?:the catalyst|[a-z]+-\d)|flooding of the trays")
    add("L", "H", r"high (?:liquid )?level|liquid accumulation|overfilling|condensate build-up|liquid overflow")
    add("L", "L", r"low (?:liquid )?level|loss of liquid seal|gas blow-by|dry firing|exposure of heated|emptying")
    add("P", "H", r"pressure build-up|overpressure|full upstream pressure|high pressure|high backpressure|positive pressure|closed discharge|rise in (?:vapour )?pressure|pressurisation of isolated|high exhaust pressure|pressure surge")
    add("P", "L", r"vacuum|rapid depressurisation|air ingress|low pressure at|auto-refrigeration|high compression ratio|low reactant")
    add("V", "H", r"\bsurge in|to surge|vibration")
    add("S", "H", r"overspeed")
    add("A", "H", r"slip|breakthrough of|contamination|ingress of|cross-contamination|off-spec|impurities")
    return out


class Guard:
    """Chooses the safeguards for the causes of one node."""

    def __init__(self, node: dict[str, Any], items: list[dict[str, Any]]) -> None:
        self.node = node
        self.items = {_base(e.get("base") or e.get("tag")): e for e in items}
        self.ctx = {b: Context(node, e) for b, e in self.items.items()}
        seq = [_base(ev.get("base") or ev.get("tag")) for ev in node.get("sequence") or [] if ev.get("type") == "equipment"]
        self.path = [b for b in seq if b in self.items] or list(self.items)
        self.valves = {norm_tag(v.get("tag")): v for v in [*(node.get("valves") or []), *(node.get("pid_symbols") or [])] if v.get("tag")}
        self.loops = self._merge(node.get("protection") or [])
        self.used_outside: set[str] = set()
        self.lines: list[dict[str, str]] = []

    def _merge(self, records: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """One record per loop: the transmitter, indicator, switch and alarm of one measurement."""
        merged: dict[str, dict[str, Any]] = {}
        rank = {"S": 0, "A": 1, "I": 2, "IC": 3, "ICA": 3, "C": 3, "IT": 4, "T": 5, "E": 7, "Y": 8}
        for rec in records:
            if rec["func"] in {"E", "Y"} and not (rec["duty"] == "flame" and rec["func"] == "Y"):
                continue
            key = _loop(rec["tag"], rec["var"]) if rec["var"] not in {"PSV", "CK", "GD"} else rec["tag"]
            key = re.sub(r"(?<=[A-Z])\d$", "", key)
            old = merged.get(key)
            new = {**rec, "marks": set(rec["marks"]), "control": rec["tag"] if rec["func"] in {"IC", "ICA", "C"} else "",
                   "switch": {m for m in rec["marks"]} if rec["func"] == "S" else set(), "named": {m: rec["tag"] for m in rec["marks"]}}
            if old is None:
                merged[key] = new
                continue
            keep, other = (new, old) if rank.get(new["func"], 9) < rank.get(old["func"], 9) else (old, new)
            merged[key] = {
                **keep, "marks": keep["marks"] | other["marks"], "control": keep["control"] or other["control"],
                "switch": keep["switch"] | other["switch"], "named": {**other["named"], **keep["named"]},
                "interlock": keep["interlock"] or other["interlock"], "duty": keep["duty"] or other["duty"], "gas": keep["gas"] or other["gas"],
                "outside": keep["outside"] and other["outside"],
            }
        # A tag that lost its train letter repeats one of the lettered tags.
        stems = {re.sub(r"(?<=\d)[A-Z]$", "", k) for k in merged if re.search(r"\d[A-Z]$", k)}
        loops = [r for k, r in merged.items() if k not in stems]
        # An analyser that reads NOx or oxygen beside a fired unit watches the combustion.
        burning = {loop_digits(r["tag"]) for r in loops if r["duty"] == "combustion"}
        for r in loops:
            ctx = self.ctx.get(r["base"])
            if r["var"] == "A" and ctx and ctx.type in ref.FIRED and (loop_digits(r["tag"]) in burning or re.search(r"NOx|O2", r["gas"])):
                r["duty"] = "combustion"
            if r["var"] == "B":
                r["duty"] = "flame"
        counts: dict[str, set[str]] = {}
        for r in loops:
            m = re.fullmatch(r"([A-Z]+-\d{3})\d(\d[A-Z]?)", r["tag"])
            if m:
                counts.setdefault(f"{m.group(1)}x{m.group(2)}|{r['base']}", set()).add(r["tag"])
        for r in loops:
            ctx = self.ctx.get(r["base"])
            trains = len(ctx.letters) if ctx else 0
            key = _family_key(r, True)
            numbered = trains > 1 and "x" in key and 2 <= len(counts.get(f"{key}|{r['base']}", ())) <= trains
            r["bank"] = key if numbered else _family_key(r, False)
        sizes: dict[str, int] = {}
        for r in loops:
            sizes[r["bank"]] = sizes.get(r["bank"], 0) + 1
        # A master controller that sets the controllers of every train sees the whole flow.
        banks: dict[tuple, list[dict[str, Any]]] = {}
        for r in loops:
            banks.setdefault((r["bank"], r["base"]), []).append(r)
        for members in banks.values():
            ctx = self.ctx.get(members[0]["base"])
            if len(members) < 3 or not ctx or len(ctx.letters) < 2:
                continue
            common = {m for m in ("H", "HH", "L", "LL") if sum(m in r["marks"] for r in members) * 2 > len(members)}
            duty = next((r["duty"] for r in members if r["duty"]), "")
            for r in members:
                r["marks"] = r["marks"] | common
                r["duty"] = r["duty"] or duty
        for r in loops:
            ctx = self.ctx.get(r["base"])
            r["master"] = bool(r["control"]) and not re.search(r"\d[A-Z]$", r["tag"]) and any(
                o is not r and o["var"] == r["var"] and o["base"] == r["base"] and o["control"] and sizes[o["bank"]] > 1 for o in loops)
            r["train"] = bool(ctx and len(ctx.letters) > 1 and (sizes[r["bank"]] > 1 or _valve_train(self.node, ctx.letters, r["tag"])))
        return loops

    # Where things are

    def _at(self, base: str, side: str = "") -> float:
        hits = [i for i, b in enumerate(self.path) if b == base]
        if not hits:
            return 0.0
        return hits[-1] + 0.5 if side == "outlet" else hits[0] - 0.5 if side == "inlet" else float(hits[0])

    def _named(self, text: str) -> list[str]:
        found = []
        for m in re.finditer(r"\b([A-Z]{1,4}-\d{1,5})", text):
            if m.group(1) in self.items and m.group(1) not in found:
                found.append(m.group(1))
        return found

    def _label(self, base: str) -> str:
        ctx = self.ctx.get(base)
        return ctx.range_tag if ctx else base or "this equipment"

    def _where(self, rec: dict[str, Any]) -> str:
        base, ctx = rec["base"], self.ctx.get(rec["base"])
        name = self._label(base)
        if rec["var"] == "PD":
            return f"across {name}"
        if ctx and ctx.family in {"heater", "reactor"} and rec["var"] in {"T", "B", "A", "L"}:
            return f"on {name}"
        if rec["var"] in {"L", "V", "S", "PSV"} or not rec["side"] or not ctx:
            return f"on {name}"
        if rec["side"] == "inlet" and base == self.path[0] and not rec["train"] and rec["var"] in {"P", "F", "T"}:
            fluid = "" if ctx.fluid == "process fluid" else f"{ctx.fluid} "
            return f"on the {fluid}feed header"
        if rec["var"] == "P" and ctx.family in {"separator", "storage", "column"} and ctx.type != ref.FILTER:
            return f"on {name}"
        return f"at {name} {rec['side']}"

    @staticmethod
    def _ahead(a: dict[str, Any], b: dict[str, Any]) -> bool:
        """True when a is drawn clearly before b on the same horizontal run."""
        try:
            return a.get("page") == b.get("page") and abs(float(a["y"]) - float(b["y"])) < 70 and float(a["x"]) < float(b["x"]) - 25
        except (KeyError, TypeError, ValueError):
            return False

    # The cause

    def _cause(self, deviation: str, cause: dict[str, Any], cons: list[dict[str, Any]]) -> dict[str, Any]:
        text = " ".join(str(cause.get("cause") or "").split())
        low = text.lower()
        failed = [norm_tag(t) for t in cause.get("valve_tags") or [cause.get("valve_tag") or ""]]
        for m in re.finditer(r"\b[A-Z]{1,5}-\d{3,5}(?:[A-Z](?:/[A-Z])*)?", text):
            failed += _expand(m.group())
        failed = [t for t in dict.fromkeys(failed) if t and _base(t) not in self.items and t not in {norm_tag(e.get("tag")) for e in self.items.values()}]
        valve = next((self.valves[t] for t in failed if t in self.valves), {})
        named = self._named(text)
        base = _base(valve.get("equipment")) if valve.get("equipment") else ""
        if base not in self.items:
            own = _base(cause.get("valve_tag"))
            base = own if own in self.items else named[0] if named else ""
        # The valve may sit downstream. The blocked path starts at the equipment named after "path from".
        start = re.search(r"path from ([A-Z]{1,4}-\d{1,5})", text)
        held = bool(start and start.group(1) in self.items and "is blocked" in low)
        if held:
            base, valve = start.group(1), {}
        whole = not base
        if whole:
            base = (self.path[-1] if "outlet" in low else self.path[0]) if self.path else ""
        side = "outlet" if held else _pid_side(self.node, valve, self.items[base]) if valve and base in self.items else ""
        ctx = self.ctx.get(base)
        together = low.startswith("all of") or "instrument air" in low
        one = bool(ctx and failed and not together and _valve_train(self.node, ctx.letters, failed[0]))
        air = "instrument air" in low or "instrument-air" in low
        return {
            "text": low, "dev": deviation, "failed": failed, "valve": valve, "base": base, "side": side, "whole": whole,
            "one": one, "air": air, "together": together,
            "loops": {t.split("-", 1)[1] for t in failed if "-" in t and tag_prefix(t) in CONTROL_PREFIXES | {"AV", "CV"}}
            | {re.sub(r"(?<=\d)[A-Z]$", "", t.split("-", 1)[1]) for t in failed if "-" in t and tag_prefix(t) in CONTROL_PREFIXES},
            "at": -1.0 if whole and "outlet" not in low else self._at(base, side or ("outlet" if re.search(r"is blocked|outlet", low) else "")),
        }

    def _free(self, rec: dict[str, Any], c: dict[str, Any]) -> bool:
        """Independent of the failed loop, and able to see the failure."""
        number = rec["tag"].split("-", 1)[1]
        if rec["tag"] in c["failed"] or number in c["loops"] or re.sub(r"(?<=\d)[A-Z]$", "", number) in c["loops"]:
            return False
        if rec["master"] and any(tag_prefix(t)[:1] == rec["var"] and t.split("-")[0] in CONTROL_PREFIXES for t in c["failed"]):
            return False
        if c["one"] and not rec["train"] and rec["var"] in {"P", "F", "PD", "T"}:
            return False
        if c["one"] and rec["var"] == "CK":
            # A check valve of another train does not stop this reverse flow.
            return rec["tag"][-1] in {t[-1] for t in c["failed"]}
        return True

    def _find(self, var: str, way: str, c: dict[str, Any], bases: list[str] | None = None, *, test=None, burner: bool = False) -> list[dict[str, Any]]:
        out = []
        for r in self.loops:
            if r["var"] != var or (bases is not None and r["base"] not in bases) or not self._free(r, c):
                continue
            if r["off"] and var in {"P", "F", "PD", "CK"}:
                continue
            if (r["duty"] in {"flame", "combustion"}) != burner and var in {"T", "A"}:
                continue
            if test and not test(r):
                continue
            out.append(r)
        return out

    # Building the list

    def choose(self, deviation: str, cause: dict[str, Any], cons: list[dict[str, Any]]) -> tuple[str, str, int, list[str]]:
        """Safeguard text, tags, credits and advice for one cause."""
        c = self._cause(deviation, cause, cons)
        picks: list[tuple[int, str, str, list[dict[str, Any]]]] = []  # priority, way, role, loops

        def want(var: str, way: str, bases: list[str] | None = None, *, prio: int = 1, role: str = "protect", test=None, burner: bool = False) -> bool:
            groups: dict[tuple, list[dict[str, Any]]] = {}
            for r in self._find(var, way, c, bases, test=test, burner=burner):
                if role == "control":
                    if not r["control"] or c["air"]:
                        continue
                elif role == "protect" and not ({way, way * 2} & r["marks"]):
                    continue
                elif role == "warn" and (way not in r["marks"] or way in r["switch"]):
                    continue
                groups.setdefault((r["bank"], r["base"]), []).append(r)
            ranked = sorted(groups.values(), key=lambda g: (g[0]["outside"], g[0]["tag"]) if role == "control" and bases else self._score(g[0], way, c))[:1]
            for g in ranked:
                picks.append((prio, way, role, g))
            return bool(ranked)

        self._plan(c, cons, want)
        return self._write(picks, c)

    def _score(self, r: dict[str, Any], way: str, c: dict[str, Any]) -> tuple:
        """Lower is better: close to the cause, downstream of isolation, then the stronger function."""
        gap = abs(self._at(r["base"], r["side"]) - max(c["at"], -0.5))
        ctx = self.ctx.get(r["base"])
        if ctx and ctx.family in {"heater", "reactor"} and r["var"] == "T":
            gap = abs(self._at(r["base"]) - c["at"])
        # A measurement upstream of the inlet isolation is cut off from the node when that valve shuts.
        isolated = r["side"] == "inlet" and r["var"] in {"P", "T"} and any(
            _base(v.get("equipment")) == r["base"] and v.get("side") == "inlet" and tag_prefix(t) in {"XV", "SDV", "HV", "MOV", "AV"}
            and not v.get("normally_closed") and self._ahead(r, v) for t, v in self.valves.items())
        strong = way * 2 in r["marks"] or bool(r["switch"]) or r["interlock"]
        return (isolated, gap, r["duty"] != "metal", not strong, r["outside"], r["tag"])

    def _plan(self, c: dict[str, Any], cons: list[dict[str, Any]], want) -> None:
        dev, low, base = c["dev"], c["text"], c["base"]
        here = [base]
        ctx = self.ctx.get(base)
        said = " ".join(str(k.get("text") or "") for k in cons).lower()
        valve = c["valve"]
        after_valve = lambda r: not (valve and r["base"] == base and r["side"] == c["side"] and self._ahead(r, valve))  # noqa: E731
        before_valve = lambda r: not (valve and r["base"] == base and r["side"] == c["side"] and self._ahead(valve, r))  # noqa: E731
        downstream = lambda r: self._at(r["base"], r["side"]) >= c["at"] - 0.5 and after_valve(r)  # noqa: E731
        upstream = lambda r: self._at(r["base"], r["side"]) <= c["at"] + 0.5 and before_valve(r)  # noqa: E731
        # A blockage between two items raises the pressure in the whole section ahead of it.
        ahead_of = lambda r: self._at(r["base"], r["side"]) <= c["at"] + 0.5  # noqa: E731
        outlet = lambda r: r["side"] != "inlet" or (self.ctx.get(r["base"]) and self.ctx[r["base"]].family in {"heater", "reactor"})  # noqa: E731
        burner = bool(ctx and ctx.fire_side) or bool(re.search(r"combustion air|fuel to|fuel control|fuel pressure|fuel supply|exhaust path|fuel gas\.|draft", low))
        done: set[tuple[str, str, str]] = set()

        def once(var: str, way: str, bases: list[str] | None, **kw) -> bool:
            # One safeguard per parameter and direction, wherever it is measured.
            key = (var, way, kw.get("role", "protect"))
            if key in done:
                return True
            if want(var, way, bases, **kw):
                done.add(key)
                return True
            return False

        def cross(skip: set[tuple[str, str]] = frozenset(), only: set[str] | None = None) -> None:
            """Detection through another parameter, on the equipment that the consequence names."""
            for k in sorted(cons, key=lambda k: int(k.get("c") or 4)):
                text = str(k.get("text") or "")
                named = self._named(text)
                target = named[0] if named else base
                for var, way in _effects(text):
                    if (var, way) in skip or (only is not None and var not in only):
                        continue
                    self._cross(once, var, way, target, text, c, burner, outlet, downstream, upstream)

        if re.search(r"opened for|while it is still under pressure|while still", low):
            return
        if re.search(r"external fire|fire around|fire at", low):
            # An alarm warns the operator. A trip that shuts the feed in does not stop a fire.
            once("P", "H", here, prio=2, role="warn")
            once("PSV", "H", here, prio=0, role="device")
            return
        if re.search(r"lube|lubricat|seal leak|seal damage|bearing", low):
            once("V", "H", here)
            once("GD", "H", None, role="device")
            return
        if re.search(r"joins the high-pressure|leak into each other|tube leak|tube rupture", low):
            # The process side loses pressure at most. Protection belongs on the side that takes the leak.
            if "overpressure" in said and ctx and ctx.has("lowside"):
                once("P", "H", here)
                once("PSV", "H", here, prio=0, role="device")
            elif "overpressure" in said and ctx and not ctx.other:
                once("PSV", "H", here, prio=0, role="device")
            if not re.search(r"into the (?:cooling|chilled)? ?water side", said):
                cross(only={"A"})
            return
        if "corrosive" in low:
            return

        if dev == ref.NO:
            if re.search(r"plugs|high differential pressure", low):
                if not once("PD", "H", here, prio=0):
                    once("F", "L", None, test=downstream)
                return
            blocked = c["side"] == "outlet" or "outlet" in low and "blocked" in low
            if burner and ctx and ctx.type in ref.FIRED:
                cross()
                return
            if not blocked:
                # Pressure falls only beyond the closed valve.
                once("P", "L", None, prio=1, test=lambda r: downstream(r) and not (c["together"] and r["base"] == base and r["side"] == c["side"] and not r["train"]))
            once("F", "L", None, prio=2, test=None if blocked or c["whole"] else downstream)
            if blocked:
                once("P", "H", here, prio=3, test=upstream)
            cross(skip={("A", "H"), ("PD", "H"), ("T", "L")})
        elif dev == ref.HIGH:
            if re.search(r"psv bypass|vent line|drain-line", low):
                once("P", "L", here, prio=2)
                return
            if burner:
                cross()
                return
            if not re.search(r"control system|manual entry", low):
                once("F", "H", None, role="control", prio=4)
            once("F", "H", None, prio=1)
            cross(skip={("PD", "H"), ("T", "L")})
        elif dev == ref.REV:
            if "fuel pressure" not in low:
                once("CK", "H", here, prio=0, role="device")
            if burner:
                cross(only={"B", "A"})
            elif "blow-by" in said:
                once("L", "L", here)
        elif dev == ref.MORE_P:
            if burner:
                once("P", "H", here, prio=0)
                return
            trapped = "blocked in" in low or "thermal expansion" in low
            if not trapped:
                once("P", "H", here, role="control", prio=4, test=upstream)
                if not once("P", "H", here, prio=1, test=upstream) and "is blocked" in low:
                    once("P", "H", None, prio=1, test=ahead_of)
            once("PSV", "H", here, prio=0, role="device")
        elif dev == ref.LESS_P:
            if c["air"]:
                if "full opening" in said:
                    once("F", "H", None)
                else:
                    once("F", "L", None)
                return
            if burner:
                cross()
                return
            vent = "vent" in low or "drain" in low
            vacuum = bool(re.search(r"condenses|steam-out|vacuum", low))
            if not vacuum and not vent and not valve:
                once("P", "L", None, role="control", prio=4)
            seen = once("P", "L", here if vent or vacuum else None, prio=1)
            if not seen and not vent and not vacuum and not valve:
                once("F", "L", None, prio=2)
            if vent:
                once("GD", "H", None, role="device")
            if not vacuum:
                cross(skip={("P", "L"), ("A", "H"), ("T", "L"), ("L", "H")})
        elif dev == ref.MORE_T:
            if not re.search(r"control", low):
                once("T", "H", here, role="control", prio=4)
            hot = here
            if ctx and ctx.series and re.search(r"not cooled|hot stream", low):
                # The hot pass leaves toward the next equipment, so its outlet or that inlet sees the rise.
                nxt = str((ctx.eq.get("visits") or [{}])[-1].get("next_base") or "")
                hot = [base, nxt] if nxt in self.items else here
            if not once("T", "H", hot, prio=0, test=outlet):
                prev = str(ctx.visit.get("prev_base") or "") if ctx else ""
                if prev in self.items and "upset" in low:
                    once("T", "H", [prev], prio=1)
            if "flow to" in low and "falls" in low and ctx and ctx.family == "heater":
                once("F", "L", None, prio=2)
            cross(skip={("T", "H"), ("A", "H"), ("T", "L")})
        elif dev == ref.LESS_T:
            if not re.search(r"heat supply|depressured", low):
                once("T", "L", here, role="control", prio=4)
            cold = here
            if ctx and ctx.series and ctx.temp_side == "cold" and "depressured" not in low:
                nxt = str(ctx.visit.get("next_base") or "")
                cold = [base, nxt] if nxt in self.items else here
            once("T", "L", cold, prio=0, test=outlet)
            if "depressured" in low:
                once("P", "L", here, prio=2)
                return
            cross(skip={("T", "L"), ("T", "H"), ("P", "L")})
        elif dev in {"More Level", "Less Level"}:
            way = "H" if dev == "More Level" else "L"
            if "level control" not in low:
                once("L", way, here, role="control", prio=4)
            once("L", way, here, prio=0)
        else:
            cross()
            if ctx and ctx.type == ref.FILTER:
                once("PD", "H", here, prio=1)

    def _cross(self, once, var, way, target, text, c, burner, outlet, downstream, upstream) -> None:
        ctx = self.ctx.get(target)
        t = text.lower()
        here = [target]
        if var == "B":
            if not once("B", "L", here, prio=0, role="device"):
                once("T", "L", here, prio=0, role="flame", burner=True)
        elif var == "A":
            if burner or re.search(r"fuel-rich|over-firing", t):
                if way == "L":
                    once("A", "L", here, prio=1, burner=True)
                return
            if way == "L":
                return
            m = re.search(r"high ([a-z0-9 ]+?) slip|ingress of (?:high-pressure )?([a-z0-9 ]+?) into|breakthrough of unreacted ([a-z0-9 ]+?) to", t)
            what = next((g for g in m.groups() if g), "") if m else ""

            def reads(r: dict[str, Any]) -> bool:
                if self._at(r["base"], r["side"] or "outlet") < self._at(target):
                    return False
                if not r["gas"]:
                    return r["base"] == target and bool(what or "impurities" in t)
                return any(re.search(_GAS_FLUID.get(g, "$^"), what) for g in r["gas"].split("/"))

            once("A", "H", None, prio=2, test=reads)
        elif var == "T":
            bases = here
            if ctx and ctx.series and way == "L":
                bases = [target, *[b for b in self._named(text)[1:2]]]
            once("T", way, bases, prio=0 if way == "H" else 3, test=outlet)
        elif var == "P":
            if way == "H":
                # Overpressure beyond an opened outlet valve is seen only after that valve.
                beyond = c["dev"] == ref.HIGH and c["side"] == "outlet"
                test = downstream if beyond else upstream if c["dev"] == ref.NO else None
                once("P", "H", here, prio=2, test=test)
                if "blow-by" not in t:
                    once("PSV", "H", here, prio=1, role="device", test=test)
            else:
                once("P", "L", here, prio=2)
        else:
            once(var, way, here, prio=1)

    # Writing

    def _line(self, way: str, role: str, group: list[dict[str, Any]], c: dict[str, Any]) -> tuple[int, str, list[str], str]:
        r = group[0]
        var = r["var"]
        where = self._where(r)
        tags = [g["tag"] for g in group]
        if role == "control":
            tags = [g["control"] for g in group]
            return CONTROL, f"{_WORDS.get(var, 'process').capitalize()} control loop {_short(tags)} {where}.", tags, f"{var}{way}"
        if var == "PSV":
            kind = {"PSE": "Rupture disc", "TRV": "Thermal relief valve", "TSV": "Thermal relief valve", "PVRV": "Pressure/vacuum relief valve"}.get(r["func"], "Pressure relief valve")
            return MECHANICAL, f"{kind} {_short(tags)} {where}, relieving overpressure.", tags, "PH"
        if var == "CK":
            return MECHANICAL, f"Check valve {_short(tags)} {where}, preventing reverse flow.", tags, "R"
        if var == "GD":
            return MITIGATION, f"Gas detector {_short(tags)} near {self._label(r['base'])}, with operator response.", tags, "G"
        if var == "B" or role == "flame":
            what = "Flame detector" if var == "B" else "Flame-loss detection"
            return TRIP, f"{what} {_short(tags)} {where} (shutdown action to be confirmed).", tags, "B"

        mark = way * 2 if way * 2 in r["marks"] and role != "warn" else way
        tags = [g["named"].get(mark, g["tag"]) for g in group]
        trip = role != "warn" and (len(mark) == 2 or mark in r["switch"] or (r["interlock"] and not ({"HH", "LL"} & r["marks"])))
        word = _WORDS.get(var, "value")
        if var == "A" and r["gas"]:
            word = "/".join(_GAS_NAMES.get(g, g) for g in r["gas"].split("/")) + " concentration"
        if r["duty"] == "metal":
            word = "metal temperature"
        head = f"{_LEVELS[mark]}-{word}" if len(mark) == 1 and " " not in word else f"{_LEVELS[mark]} {word}"
        if trip:
            kind = "trip" if mark in r["switch"] else "interlock"
            return TRIP, f"{head} {kind} {_short(tags)} {where} ({kind} action to be confirmed).", tags, f"{var}{way}"
        return ALARM, f"{head} alarm {_short(tags)} {where}, with operator response.", tags, f"{var}{way}"

    def _write(self, picks, c) -> tuple[str, str, int, list[str]]:
        chosen: list[tuple[int, str, list[str], str]] = []
        used: set[str] = set()
        for _prio, way, role, group in sorted(picks, key=lambda p: p[0]):
            line = self._line(way, role, group, c)
            bank = f"{group[0]['bank']}|{group[0]['base']}"
            if bank in used or len(chosen) >= MOST:
                continue
            used.add(bank)
            chosen.append(line)
            self.used_outside |= {g["tag"] for g in group if g["outside"]}
        if not chosen:
            self.lines = [{"text": NONE_FOUND, "tag": "-"}]
            return NONE_FOUND, "-", 0, []
        chosen.sort(key=lambda line: line[0])
        self.lines = [{"text": line[1], "tag": _short(line[2])} for line in chosen]
        text = "\n".join(f"{i}. {line[1]}" for i, line in enumerate(chosen, 1))
        tags = ", ".join(_short(line[2]) for line in chosen)
        # Several layers on one parameter count once, and so do all operator alarms together.
        credit: dict[str, int] = {}
        for layer, _text, _tags, seen in chosen:
            key = "alarm" if layer == ALARM else seen
            credit[key] = max(credit.get(key, 0), CREDIT[layer])
        total = sum(credit.values())
        if "alarm" in credit and any(layer == TRIP and seen in {k[3] for k in chosen if k[0] == ALARM} for layer, _t, _g, seen in chosen):
            total -= 1
        advice = [SHARED] if self.node.get("shared_controller") and any(line[0] == TRIP for line in chosen) else []
        return text, tags, min(total, 2), advice

    def review(self) -> list[str]:
        if not self.used_outside or not self.node.get("color_node"):
            return []
        return [f"Protection outside the coloured node was credited for the same equipment: {_short(sorted(self.used_outside))}. Check that it acts on this node."]

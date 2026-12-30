"""Build HAZOP nodes and fill worksheet columns from the four study files."""

from __future__ import annotations

import re
from typing import Any

from .flow_rules import order_causes, order_valves, review_notes
from .matrix import action_for_risk, lookup_risk, risk_band_label
from .reference import named_fluid
from .reference import scenarios as reference_scenarios
from .reference import train_tags as _train_tags
from .repeats import merge_repeats
from .spec import lookup_spec
from .tags import (
    area_codes,
    expand_equipment_tag,
    is_complete_loop_tag,
    is_control_valve,
    is_psv,
    loop_numbers,
    norm_tag,
    tag_prefix,
)

VESSEL_KINDS = {"vessel", "separator", "drum", "tank", "column", "ko_drum"}
STANDARD_DEVIATIONS = [
    ("No / Low", "Flow", "No / Low Flow"),
    ("More", "Flow", "High Flow"),
    ("Reverse", "Flow", "Reverse Flow"),
    ("More", "Pressure", "More Pressure"),
    ("Less", "Pressure", "Less Pressure"),
    ("More", "Temperature", "More Temperature"),
    ("Less", "Temperature", "Less Temperature"),
    ("As Well As", "Composition", "Composition — As Well As"),
    ("Other Than", "Composition", "Composition — Other Than"),
]


KIND_LABEL = {
    "exchanger": "Heat Exchanger",
    "heat_exchanger": "Heat Exchanger",
    "filter": "Filter",
    "reactor": "Reactor",
    "compressor": "Compressor",
    "pump": "Pump",
    "vessel": "Vessel",
    "separator": "Separator",
    "drum": "Drum",
    "tank": "Tank",
    "column": "Column",
    "heater": "Heater",
}


def _usable_name(name: object, tag: object) -> str | None:
    text = " ".join(str(name or "").split()).strip(" -")
    if not text or text in {"-", "—"}:
        return None
    if norm_tag(text) == norm_tag(str(tag or "")):
        return None
    junk = {"FILTER", "GAS", "EXCHANGER SIGNAL", "SIGNAL", "EQUIPMENT", "RE FOR MATE"}
    upper = text.upper()
    if (
        upper in junk
        or upper.startswith(("DUTY:", "NOTE", "FROM ", "TO "))
        or "NOTES" in upper
        or "DELETED" in upper
        or upper[:1].isdigit()
    ):
        return None
    hints = (
        "EXCHANGER",
        "FILTER",
        "REACTOR",
        "COMPRESSOR",
        "COOLER",
        "HEATER",
        "PUMP",
        "VESSEL",
        "DRUM",
        "MIXER",
        "COLUMN",
        "SEPARATOR",
    )
    kindish = upper in {v.upper() for v in KIND_LABEL.values()}
    if not kindish and not any(h in upper for h in hints) and len(text.split()) < 2:
        return None
    letters = sum(ch.isalpha() for ch in text)
    if letters < 4:
        return None
    tokens = text.split()
    if sum(1 for tok in tokens if len(tok) <= 2) >= 2:
        return None
    if "RE FOR MATE" in text.upper():
        return None
    return text


_KEEP_UPPER = {"NH3", "N2", "H2", "CO", "CO2", "HP", "LP", "CWS", "CWR", "OSBL", "SCR", "PFD", "PSV", "KO", "LPG"}


def _pretty_name(name: str) -> str:
    text = " ".join(str(name or "").split())
    if not text.isupper():
        return text
    words = []
    for word in text.split():
        bare = word.strip(".,;:()")
        if bare in _KEEP_UPPER or re.fullmatch(r"[A-Z]{1,4}-\d+[A-Z/]*", bare):
            words.append(word)
        else:
            words.append(word[:1] + word[1:].lower() if word else word)
    return " ".join(words)


def _equipment_label(node: dict[str, Any]) -> str:
    name = _usable_name(node.get("name"), node.get("tag"))
    if name:
        return re.sub(r"\s+From\s+(?=\S)", " from the ", _pretty_name(name), count=1)
    kind = KIND_LABEL.get(str(node.get("kind") or "").lower())
    if kind:
        return kind
    return str(node.get("tag") or "this equipment")


def _resolve_name(eq: dict[str, Any], pid: dict[str, Any], pid_match: dict[str, Any] | None) -> str:
    tag = str(eq.get("tag") or "")
    siblings = {norm_tag(x) for x in expand_equipment_tag(tag)}
    candidates: list[str] = []
    for item in [pid_match, *(pid.get("equipment") or [])]:
        if not item:
            continue
        item_tag = norm_tag(item.get("tag"))
        sibling_hit = item_tag in siblings or any(item_tag.startswith(s) or s.startswith(item_tag) for s in siblings)
        if item is not pid_match and not sibling_hit:
            continue
        usable = _usable_name(item.get("name"), item.get("tag"))
        if usable:
            candidates.append(usable)
    pfd_name = _usable_name(eq.get("name"), tag)
    if pfd_name:
        candidates.append(pfd_name)
    if candidates:
        candidates.sort(key=lambda s: (len(s.split()), len(s)), reverse=True)
        return candidates[0]
    kind = KIND_LABEL.get(str((pid_match or {}).get("kind") or eq.get("kind") or "").lower())
    return kind or tag


def _related(items: list[dict[str, Any]], eq_tag: str) -> list[dict[str, Any]]:
    keys = loop_numbers(eq_tag)
    areas = area_codes(eq_tag)
    siblings = {norm_tag(x) for x in expand_equipment_tag(eq_tag)}
    eq = norm_tag(eq_tag)
    out = []
    seen = set()
    for item in items:
        tag = norm_tag(item.get("tag"))
        near = {norm_tag(x) for x in (item.get("near_equipment") or [])}
        loop_hit = bool(keys and (loop_numbers(item.get("tag")) & keys))
        near_hit = bool(siblings & near) or eq in near or any(
            eq.startswith(n) or n.startswith(eq.split("/")[0]) for n in near
        )
        area_hit = bool(areas and (area_codes(item.get("tag")) & areas))
        # Same-sheet proximity is useful, but only keep items from the same unit area.
        if (loop_hit or area_hit or (near_hit and area_hit)) and tag not in seen:
            seen.add(tag)
            out.append(item)
    return out


def _line_design(pid: dict[str, Any], spec: dict[str, Any], eq_tag: str) -> dict[str, Any]:
    keys = loop_numbers(eq_tag)
    best = None
    for line in pid.get("lines") or []:
        line_no = str(line.get("line_number") or "")
        # Prefer lines that mention the equipment loop, else first FG line with a spec.
        row = lookup_spec(spec, line.get("spec"))
        if not row:
            continue
        cand = {
            "line_number": line_no,
            "spec": row.get("spec"),
            "design_pressure_psig": row.get("design_pressure_psig"),
            "design_temp_f": row.get("design_temp_f"),
            "material": row.get("material"),
            "rating": row.get("rating"),
        }
        if keys & loop_numbers(line_no):
            return cand
        if best is None:
            best = cand
    return best or {}


def _tags_with_prefix(items: list[str], prefixes: tuple[str, ...]) -> list[str]:
    found = []
    ordered = tuple(sorted(prefixes, key=len, reverse=True))
    for tag in items:
        letters = tag_prefix(tag)
        if letters in ordered and tag not in found:
            found.append(tag)
    return found


def _join_tags(tags: list[str], limit: int = 3) -> str:
    return ", ".join(tags[:limit])


# Instruments that show each deviation. Used for coloured nodes, where every marked item is studied.
_FLOW_MONITORS = ("FI", "FT", "FIT", "XS", "HS")
_PRESSURE_MONITORS = ("PI", "PT", "PIT", "PDI", "PDT", "DPI", "DPT")
_TEMPERATURE_MONITORS = ("TI", "TT", "TIT", "TE", "TW", "TY")
_LEVEL_MONITORS = ("LI", "LT", "LIT", "LG")
_MONITORS = {
    "No / Low Flow": _FLOW_MONITORS,
    "High Flow": _FLOW_MONITORS,
    "More Pressure": _PRESSURE_MONITORS,
    "Less Pressure": _PRESSURE_MONITORS,
    "More Temperature": _TEMPERATURE_MONITORS,
    "Less Temperature": _TEMPERATURE_MONITORS,
    "More Level": _LEVEL_MONITORS,
    "Less Level": _LEVEL_MONITORS,
}


def _safeguards_for(
    deviation: str,
    instruments: list[dict[str, Any]],
    valves: list[dict[str, Any]],
    vessel: bool,
    equipment_name: str,
    every: bool = False,
) -> tuple[str, str, int]:
    """Safeguard text, tags and credits. every=True names all matching tags instead of the first three."""
    inst_tags = [norm_tag(i.get("tag")) for i in instruments if i.get("tag")]
    valve_tags = [norm_tag(v.get("tag")) for v in valves if v.get("tag")]
    all_tags = inst_tags + [t for t in valve_tags if t not in inst_tags]
    psvs = [norm_tag(v.get("tag")) for v in valves if is_psv(v.get("tag"), v.get("kind"))]
    psvs += [t for t in inst_tags if is_psv(t) and t not in psvs]
    notes: list[str] = []
    tags: list[str] = []
    credits = 0

    def add(found: list[str], sentence: str, credit: int) -> None:
        nonlocal credits
        if not found:
            return
        shown = found if every else found[:3]
        tags.extend(shown)
        notes.append(sentence.format(tags=", ".join(_train_tags(shown)) if every else _join_tags(found), name=equipment_name))
        credits += credit

    p_alarm = _tags_with_prefix(all_tags, ("PAHH", "PAH", "PALL", "PAL", "PSHH", "PSH", "PSLL", "PSL"))
    p_ctrl = _tags_with_prefix(all_tags, ("PIC", "PCV", "PV"))
    p_ind = _tags_with_prefix(all_tags, ("PI", "PT", "PIT", "PDI"))
    f_alarm = _tags_with_prefix(all_tags, ("FALL", "FAL", "FAHH", "FSLL", "FSL", "FSHH"))
    f_ctrl = _tags_with_prefix(all_tags, ("FIC", "FCV", "FV"))
    f_ind = _tags_with_prefix(all_tags, ("FI", "FT", "FIT"))
    t_alarm = _tags_with_prefix(all_tags, ("TAHH", "TAH", "TALL", "TAL"))
    t_ctrl = _tags_with_prefix(all_tags, ("TIC", "TCV", "TV"))
    t_ind = _tags_with_prefix(all_tags, ("TI", "TT", "TIT", "TE", "TW"))
    l_alarm = _tags_with_prefix(all_tags, ("LAHH", "LAH", "LALL", "LAL", "LSHH", "LSLL"))
    l_ctrl = _tags_with_prefix(all_tags, ("LIC", "LCV", "LV"))
    l_ind = _tags_with_prefix(all_tags, ("LI", "LT", "LIT", "LG"))
    xv = _tags_with_prefix(all_tags, ("XV", "SDV", "BDV"))
    checks = _tags_with_prefix(all_tags, ("CK", "NRV"))
    analyzers = _tags_with_prefix(all_tags, ("AIC", "AI", "AT", "AY"))

    if deviation == "More Pressure":
        add(psvs, "Overpressure on {name} is relieved by {tags}.", 2)
        add(p_alarm, "High-pressure alarm / trip {tags} is provided on {name}.", 2)
        add(p_ctrl, "Pressure on {name} is controlled by {tags}.", 1)
        if not notes:
            add(p_ind, "Pressure on {name} is indicated by {tags}. Confirm whether a high-pressure trip or PSV is also fitted.", 0)
        if not notes:
            notes.append(f"No PSV, high-pressure trip, or pressure control loop was identified on the P&ID for {equipment_name}. Confirm overpressure protection.")
    elif deviation == "Less Pressure":
        add(p_alarm, "Low-pressure alarm {tags} is provided on {name}.", 1)
        add(p_ctrl, "Pressure on {name} is controlled by {tags}.", 1)
        add(xv, "Isolation / shutdown valve {tags} can stop feed or isolate {name} on low pressure.", 1)
        if not notes:
            add(p_ind, "Pressure on {name} is indicated by {tags}. Confirm low-pressure response.", 0)
        if not notes:
            notes.append(f"No low-pressure alarm or pressure control was identified on the P&ID for {equipment_name}. Confirm the low-pressure response.")
    elif deviation == "No / Low Flow":
        add(f_alarm, "Low-flow alarm {tags} is provided on {name}.", 1)
        add(f_ctrl, "Flow through {name} is controlled by {tags}.", 1)
        add(xv, "Shutdown / isolation valve {tags} is available on the {name} path.", 1)
        if not notes:
            add(f_ind, "Flow through {name} is indicated by {tags}. Confirm the low-flow response.", 0)
        if not notes:
            notes.append(f"No low-flow alarm, flow control, or shutdown valve was identified on the P&ID for {equipment_name}. Confirm the low-flow response.")
    elif deviation == "High Flow":
        add(f_alarm, "High-flow alarm {tags} is provided on {name}.", 1)
        add(f_ctrl, "High flow through {name} is limited by {tags}.", 1)
        if not notes:
            add(f_ind, "Flow through {name} is indicated by {tags}. Confirm whether a high-flow trip is fitted.", 0)
        if not notes:
            notes.append(f"No flow control valve or high-flow alarm was identified on the P&ID for {equipment_name}. Confirm how high flow is limited.")
    elif deviation == "Reverse Flow":
        add(checks, "Check valve {tags} is installed to stop reverse flow through {name}.", 2)
        add(xv, "Isolation valve {tags} can be closed to stop reverse flow at {name}.", 1)
        if not notes:
            notes.append(f"No check valve was identified on the P&ID for {equipment_name}. Confirm reverse-flow protection.")
    elif deviation == "More Temperature":
        add(t_alarm, "High-temperature alarm / trip {tags} is provided on {name}.", 2)
        add(t_ctrl, "Temperature on {name} is controlled by {tags}.", 1)
        if not notes:
            add(t_ind, "Temperature on {name} is indicated by {tags}. Confirm whether a high-temperature trip is fitted.", 0)
        if not notes:
            notes.append(f"No temperature control or high-temperature alarm was identified on the P&ID for {equipment_name}. Confirm high-temperature protection.")
    elif deviation == "Less Temperature":
        add(t_alarm, "Low-temperature alarm {tags} is provided on {name}.", 1)
        add(t_ctrl, "Temperature on {name} is controlled by {tags}.", 1)
        if not notes:
            add(t_ind, "Temperature on {name} is indicated by {tags}. Confirm the low-temperature response.", 0)
        if not notes:
            notes.append(f"No temperature control or low-temperature alarm was identified on the P&ID for {equipment_name}. Confirm the low-temperature response.")
    elif deviation.startswith("Composition"):
        add(analyzers, "Composition on {name} is monitored by {tags}.", 1)
        if not notes:
            notes.append(f"No analyser was identified on the P&ID for {equipment_name}. Confirm composition monitoring.")
    elif deviation == "More Level":
        add(l_alarm, "High-level alarm {tags} is provided on {name}.", 1)
        add(l_ctrl, "Level in {name} is controlled by {tags}.", 1)
        if not notes:
            add(l_ind, "Level in {name} is indicated by {tags}. Confirm the high-level response.", 0)
        if not notes:
            notes.append(f"No level alarm or level control was identified on the P&ID for {equipment_name}. Confirm high-level protection.")
    elif deviation == "Less Level":
        add(l_alarm, "Low-level alarm {tags} is provided on {name}.", 1)
        add(l_ctrl, "Level in {name} is controlled by {tags}.", 1)
        if not notes:
            add(l_ind, "Level in {name} is indicated by {tags}. Confirm the low-level response.", 0)
        if not notes:
            notes.append(f"No level alarm or level control was identified on the P&ID for {equipment_name}. Confirm low-level protection.")
    else:
        notes.append(f"Review P&ID safeguards for {deviation} on {equipment_name}.")

    if vessel and deviation in {"More Level", "Less Level"} and not tags:
        add(l_ind, "Level in {name} is indicated by {tags}.", 0)
    if every:
        # Indication alone is not a barrier, so it is listed without credit.
        seen = _tags_with_prefix(inst_tags, _MONITORS.get(deviation, ()))
        add([t for t in seen if t not in tags], "Related instruments on the P&ID: {tags}.", 0)

    uniq: list[str] = []
    for t in tags:
        if t not in uniq:
            uniq.append(t)
    if every:
        uniq = _train_tags(uniq)
    text = " ".join(notes)
    return text, ", ".join(uniq) if uniq else "-", min(credits, 3)


_SAFETY_ORDER = ("S", "A", "€")


def _consequence_symbols(cons: dict[str, Any]) -> set[str]:
    """Map one consequence to S (safety), A (asset) and/or € (environment)."""
    cc = str(cons.get("cc") or "").strip().lower()
    text = str(cons.get("text") or "").lower()
    found: set[str] = set()
    if cc in {"asset", "a"}:
        found.add("A")
    elif cc in {"environment", "environmental", "env"}:
        found.add("€")
    elif cc in {"safety", "health", "s"}:
        found.add("S")

    if "S" in found:
        # Only a release to the surroundings also touches the environment.
        if any(word in text.replace("release of trapped pressure", "") for word in ("loss of containment", "release of", "spill", "emission")):
            found.add("€")
        if any(word in text for word in ("rupture", "equipment damage", "damage to", "collapse", "overheating")):
            found.add("A")
    if not found:
        found.add("S")
    return found


def _safety_indication(consequences: list[dict[str, Any]]) -> str:
    """Symbols for the safeguard that answers these consequences."""
    found: set[str] = set()
    for cons in consequences:
        found |= _consequence_symbols(cons)
    return " ".join(symbol for symbol in _SAFETY_ORDER if symbol in found)


def _fluid_flags(eq: dict[str, Any], pid: dict[str, Any]) -> dict[str, bool]:
    blob = " ".join(
        [
            str(eq.get("name") or ""),
            str(eq.get("kind") or ""),
            " ".join((eq.get("operating") or {}).get("fluids") or []),
            " ".join(str(l.get("service") or "") + " " + str(l.get("service_name") or "") for l in pid.get("lines") or []),
        ]
    ).lower()
    flammable = any(w in blob for w in ("fuel", "gas", "fg", "hydrocarbon", "lpg", "methanol", "oil"))
    return {"flammable": flammable, "hazardous": flammable or "acid" in blob or "toxic" in blob}


UTILITY_WORDS = ("CWS", "CWR", "COOLING WATER", "STEAM", "UTILITY", "AIR", "NITROGEN", "N2")
FLAMMABLE_WORDS = ("NH3", "AMMONIA", "HYDROGEN", "REFORMATE", "FUEL", "HYDROCARBON", "METHANE", "LPG", "GAS")


def _elist_eq(elist: dict[str, Any], tag: str) -> dict[str, Any]:
    from .equipment_list import lookup_equipment
    return lookup_equipment(elist, tag)


# A connector can start with the drawing it continues on, such as PFD-01 FROM GAS TRAIN.
_DRAWING_REF = re.compile(r"^\s*(?:PFD|P&?ID|DWG|SHEET|SHT)[-\s.]*\d+[A-Z]?\b[\s:.-]*(?=\S)", re.I)


def _clean_label(label: str) -> str:
    text = " ".join(str(label or "").split())
    text = " ".join(text.replace(">", " ").replace("<", " ").split())
    text = _DRAWING_REF.sub("", text)
    text = re.sub(r"\b(FROM|TO)(CWS|CWR)\b", r"\1 \2", text, flags=re.I)
    text = re.sub(r"\bOSBL\b", "", text, flags=re.I)
    text = re.sub(r"(?<![-\w])\d{3}(?![-\w])", "", text)
    return " ".join(text.split()).strip(" -")


def _feed_label(label: str, names: list[Any]) -> str:
    """The feed label with its fluid. FROM GAS TRAIN names only a place, so the fluid comes from the place or the equipment names."""
    text = _clean_label(label)
    m = re.match(r"FROM\s+(.+)$", text, re.I)
    if not m:
        return text
    # The first equipment on the path is closest to the feed. A heating or cooling medium in its name is not the feed.
    found = [f for f in map(named_fluid, names) if f and f not in {"steam", "cooling water", "glycol", "lube oil"}]
    generic = re.search(r"\b(gas|oil|water|air)\b", m.group(1), re.I)
    fluid = named_fluid(m.group(1)) or (found[0] if found else "") or (generic.group(1) if generic else "process fluid")
    return f"{fluid.upper()} FROM {m.group(1)}"


def _supply_text(feed: str) -> str:
    """Fluid and source of a feed label: FUEL GAS FROM GAS TRAIN gives fuel gas supply from the gas train."""
    if not re.search(r"\sFROM\s+\S", feed, re.I):
        return f"{feed or 'feed'} supply from the header"
    fluid = _fluid_name(feed)
    fluid = fluid if fluid.split()[0].upper() in _KEEP_UPPER else fluid[0].lower() + fluid[1:]
    source = re.split(r"\sFROM\s+", feed, maxsplit=1, flags=re.I)[1]
    return f"{fluid} supply from the {_place_words(source)}"


def _fmt_cond(value: object, unit: str) -> str:
    if value is None or _clean_text(value) in {"", "-", "—"}:
        return "not stated on the PFD"
    if isinstance(value, (int, float)):
        return f"{float(value):g} {unit}"
    text = _clean_text(value).replace("TO.", " to ")
    text = re.sub(r"\s*/\s*", " / ", text)
    text = re.sub(r"(\d)\s*C\b", r"\1 °C", text)
    if re.search(r"(barg|bar|psig|°c|deg c|\bc\b)", text, re.I):
        return text
    return f"{text} {unit}"


def _clean_text(value: object) -> str:
    return " ".join(str(value or "").split())


def _place_after(label: str) -> str:
    """Where a path ends, as a place: REFORMATE TO ENGINE/VENT GAS HEADER gives the engine/vent gas header."""
    m = re.search(r"\bTO\s+(.+)$", _clean_text(label), re.I)
    if not label:
        return "the downstream system"
    return f"the {_place_words(m.group(1))}" if m else _end_place(label)


def _flow_visits(path: dict[str, Any], base: str, streams: dict[str, Any]) -> list[dict[str, Any]]:
    """Each pass of the path through one equipment item: fluid, conditions, and what comes before and after."""
    seq = path.get("sequence") or []
    out = []
    for idx, ev in enumerate(seq):
        if ev.get("type") != "equipment" or (ev.get("base") or "") != base:
            continue
        before, after = seq[:idx], seq[idx + 1 :]
        inlet_id = next((str(s.get("id")) for s in reversed(before) if s.get("type") == "stream"), "")
        outlet_id = next((str(s.get("id")) for s in after if s.get("type") == "stream"), "")
        near = lambda events: next((str(s.get("base")) for s in events if s.get("type") == "equipment" and s.get("base") != base), "")  # noqa: E731
        visit = _stream_visit(inlet_id, outlet_id, streams)
        upstream = [streams.get(str(s.get("id"))) or {} for s in before if s.get("type") == "stream"]
        highest = lambda key: max((float(s[key]) for s in upstream if isinstance(s.get(key), (int, float))), default=None)  # noqa: E731
        out.append(
            {
                **visit,
                "p_source": highest("pressure_barg"),
                "t_source": highest("temperature_C"),
                "next_base": near(after),
                "prev_base": near(reversed(before)),
                "next": _place_after(_clean_label((path.get("outlet") or {}).get("label"))),
                "prev": _start_place(_clean_label((path.get("feed") or {}).get("label"))),
            }
        )
    return out


def _stream_visit(inlet_id: str, outlet_id: str, streams: dict[str, Any]) -> dict[str, Any]:
    inlet, outlet = streams.get(inlet_id) or {}, streams.get(outlet_id) or {}
    return {
        "streams": [inlet_id, outlet_id],
        "fluid": _stream_fluid(inlet) or _stream_fluid(outlet),
        "fluid_out": _stream_fluid(outlet),
        "vapour": inlet.get("vapour_fraction"),
        "t_in": inlet.get("temperature_C"),
        "t_out": outlet.get("temperature_C"),
        "p_in": inlet.get("pressure_barg"),
        "p_out": outlet.get("pressure_barg"),
        "mix_in": inlet.get("mole_fractions") or {},
        "mix_out": outlet.get("mole_fractions") or {},
    }


def _add_visits(item: dict[str, Any], path: dict[str, Any], paths: list[dict[str, Any]], streams: dict[str, Any], feed: str) -> None:
    """Give an equipment item its passes on this node and the streams on its other side."""
    base = str(item.get("base") or "")
    item["visits"] = _flow_visits(path, base, streams)
    for visit in item["visits"]:
        visit["fluid"] = visit["fluid"] or _duty_fluid(item, feed)
    known = {tuple(v["streams"]) for v in item["visits"]}
    elsewhere = {tuple(v["streams"]): v for other in paths if other is not path for v in _flow_visits(other, base, streams)}
    pairs = re.findall(r"(?<!\d)(\d{3,4})\s*(?:→|->)\s*(\d{3,4})(?!\d)", str(item.get("purpose") or ""))
    others: dict[tuple[str, ...], dict[str, Any]] = {}
    for pair in [*pairs, *elsewhere]:
        if pair in known or pair in others:
            continue
        visit = elsewhere.get(pair) or _stream_visit(*pair, streams)
        if visit["fluid"] == "cooling water" and not visit.get("next_base"):
            visit = {**visit, "next": "the cooling-water return header"}
        if visit["fluid"]:
            others[pair] = visit
    item["other_visits"] = list(others.values())


def build_path_nodes(pfd: dict[str, Any], pid: dict[str, Any], spec: dict[str, Any]) -> list[dict[str, Any]]:
    paths = (pfd.get("paths") or {}).get("nodes") or []
    elist = pfd.get("equipment_list") or {}
    system = elist.get("system") or {}
    header = (pfd.get("paths") or {}).get("header") or {}
    pid_eq = {norm_tag(e.get("tag")): e for e in pid.get("equipment") or []}
    nodes = []
    for i, path in enumerate(paths, start=1):
        names = []
        for ev in path.get("sequence") or []:
            if ev.get("type") == "equipment":
                base = ev.get("base") or str(ev.get("tag"))
                names += [_legend_name(pfd, base), _elist_eq(elist, base).get("name")]
                names += [e.get("name") for e in pfd.get("equipment") or [] if _base_tag(e.get("tag")) == base]
        feed = _feed_label((path.get("feed") or {}).get("label"), names)
        outlet = _clean_label((path.get("outlet") or {}).get("label"))
        equip_items = []
        seen_bases = []
        for ev in path.get("sequence") or []:
            if ev.get("type") != "equipment":
                continue
            base = ev.get("base") or str(ev.get("tag"))
            meta = _elist_eq(elist, base)
            pfd_eq = next((e for e in pfd.get("equipment") or [] if _base_tag(e.get("tag")) == base), {})
            name = _legend_name(pfd, base) or _usable_name(meta.get("name"), base) or _usable_name(pfd_eq.get("name"), base) or base
            kind = str(meta.get("kind") or pfd_eq.get("kind") or "").lower() or _kind_from_prefix(base)
            hdr = ((path.get("pid") or {}).get("designs") or {}).get(base) or header.get(base) or {}
            op_p = meta.get("operating_pressure")
            op_t = meta.get("operating_temperature")
            de_p = hdr.get("design_pressure") or meta.get("design_pressure")
            de_t = hdr.get("design_temperature") or meta.get("design_temperature")
            purpose = meta.get("purpose") or ""
            item = {
                "tag": ev.get("tag") or base,
                "base": base,
                "name": name,
                "kind": kind,
                "purpose": purpose,
                "process_role": meta.get("process_role") or "",
                "working_principle": meta.get("working_principle") or "",
                "area": meta.get("area") or "",
                "operating_pressure": op_p,
                "operating_temperature": op_t,
                "design_pressure": de_p,
                # The equipment list works out a design pressure from the operating pressure when no drawing states it.
                "design_estimated": bool(de_p) and not hdr.get("design_pressure"),
                "design_temperature": de_t,
                "header_design": hdr,
                "pid_pages": ((path.get("pid") or {}).get("equipment_pages") or {}).get(base) or [],
            }
            _add_visits(item, path, paths, pfd.get("streams") or {}, feed)
            if base not in seen_bases:
                seen_bases.append(base)
            equip_items.append(item)

        pid_info = path.get("pid") or {}
        pid_valves = pid_info.get("valves") or []
        pid_inst = pid_info.get("instruments") or []
        # Attach P&ID valves to the equipment they sit beside.
        valves = []
        instruments = []
        for v in pid_valves:
            if not is_complete_loop_tag(v.get("tag")):
                continue
            prefix = v.get("prefix") or tag_prefix(v.get("tag"))
            kind = "valve"
            if prefix in {"FV", "PV", "TV", "LV", "FCV", "PCV", "TCV", "LCV"}:
                kind = "control_valve"
            elif prefix in {"CK", "NRV"}:
                kind = "check_valve"
            elif prefix in {"PSV", "PRV"}:
                kind = "relief_valve"
            valves.append({**v, "prefix": prefix, "kind": kind})
        for inst in pid_inst:
            if is_complete_loop_tag(inst.get("tag")):
                instruments.append(dict(inst))
        # PFD valves along the path
        pfd_valves = []
        seq = path.get("sequence") or []
        _assign_pid_tags(seq, valves)
        for idx, ev in enumerate(seq):
            if ev.get("type") != "valve":
                continue
            upstream_eq = next((s for s in reversed(seq[:idx]) if s.get("type") == "equipment"), None)
            downstream_eq = next((s for s in seq[idx + 1 :] if s.get("type") == "equipment"), None)
            assigned = str(ev.get("tag") or "")
            pfd_valves.append(
                {
                    "tag": assigned if is_complete_loop_tag(assigned) else f"PFD valve {len(pfd_valves) + 1}",
                    "source": "P&ID" if is_complete_loop_tag(assigned) else "PFD",
                    "control": bool(ev.get("control")),
                    "normally_closed": bool(ev.get("normally_closed")),
                    "fail": ev.get("fail") or "",
                    "role": ev.get("role") or "process",
                    "near": ev.get("near") or "",
                    "upstream_equipment": (upstream_eq or {}).get("tag"),
                    "downstream_equipment": (downstream_eq or {}).get("tag"),
                    "x": ev.get("x"),
                    "y": ev.get("y"),
                }
            )
        node_id = f"NODE-{i}"
        names = []
        for eq in equip_items:
            label = f"{eq['tag']} ({_pretty_name(eq['name'])})" if eq.get("name") and eq["name"] != eq["tag"] else eq["tag"]
            if label not in names:
                names.append(label)
        route = _route_text(feed, seq, outlet)
        purposes = []
        for base in seen_bases:
            eq = next(e for e in equip_items if e["base"] == base)
            if eq.get("purpose"):
                purposes.append(eq["purpose"])
            else:
                purposes.append(f"{eq['tag']} {_pretty_name(eq['name'])}")
        description = _node_description(feed, outlet, equip_items, seen_bases, system, path)
        intent = _design_intent(feed, outlet, equip_items, seen_bases, system)
        conditions = _design_conditions(equip_items, seen_bases, path, pid_info)
        nodes.append(
            {
                "node_id": node_id,
                "tag": " → ".join(seen_bases) or feed,
                "name": feed or node_id,
                "kind": "path",
                "feed": feed,
                "supply": _supply_text(feed),
                "outlet": outlet,
                "side": (path.get("feed") or {}).get("side"),
                "path_text": route,
                "node_description": description,
                "design_intent": intent,
                "design_conditions": conditions,
                "design_conditions_text": _design_conditions_text(equip_items, seen_bases, path, pfd.get("streams") or {}),
                "equipment_items": _unique_equipment(equip_items),
                "sequence": seq,
                "streams": path.get("streams") or [],
                "equipment_bases": seen_bases,
            "valves": valves,
            "pfd_valves": pfd_valves,
            "pid_symbols": pid_info.get("symbols") or [],
            "instruments": instruments,
                "pid_lines": pid_info.get("lines") or [],
                "pid_connectors": pid_info.get("connectors") or [],
                "side_branches": path.get("side_branches") or [],
                "color": path.get("color") or "",
                "color_node": path.get("color_node") or {},
                "matched_pid": bool(pid_info.get("equipment_pages") and any((pid_info.get("equipment_pages") or {}).values())),
                "system": system,
                "utility": _is_utility(feed, path),
                "flammable": _is_flammable(feed, path, elist),
            }
        )
    return nodes


def _assign_pid_tags(seq: list[dict[str, Any]], valves: list[dict[str, Any]]) -> None:
    """Copy a drawing tag onto a PFD path valve when the P&ID valve sits on the same side."""
    unused = [v for v in valves if is_complete_loop_tag(v.get("tag"))]
    for idx, ev in enumerate(seq):
        if ev.get("type") != "valve":
            continue
        if is_complete_loop_tag(ev.get("tag")):
            continue
        upstream = next((s for s in reversed(seq[:idx]) if s.get("type") == "equipment"), None)
        downstream = next((s for s in seq[idx + 1 :] if s.get("type") == "equipment"), None)
        want_side = "inlet" if downstream and not upstream else ("outlet" if upstream and not downstream else "")
        bases = []
        if downstream:
            bases.append(str(downstream.get("base") or downstream.get("tag") or ""))
        if upstream:
            bases.append(str(upstream.get("base") or upstream.get("tag") or ""))
        bases = [b for b in bases if b]
        pick = None
        for valve in unused:
            base = str(valve.get("equipment") or "")
            if bases and base not in bases and not any(base.startswith(b) or b.startswith(base) for b in bases):
                # equipment on the node is stored as a base such as E-20101
                node_base = re.match(r"^([A-Z]{1,4}-\d{3,5})", base)
                if not node_base or node_base.group(1) not in {re.match(r"^([A-Z]{1,4}-\d{3,5})", b).group(1) if re.match(r"^([A-Z]{1,4}-\d{3,5})", b) else b for b in bases}:
                    continue
            if want_side and valve.get("side") not in {want_side, "", None}:
                continue
            role = valve.get("role") or "process"
            if role in {"psv", "drain", "vent", "bypass"}:
                continue
            if ev.get("control") and not (valve.get("control") or role == "control"):
                continue
            pick = valve
            break
        if pick is None:
            continue
        unused.remove(pick)
        ev["tag"] = pick.get("tag")
        ev["fail"] = pick.get("fail") or ev.get("fail") or ""
        ev["role"] = pick.get("role") or ev.get("role") or "process"
        ev["control"] = bool(ev.get("control") or pick.get("control") or pick.get("role") == "control")
        ev["normally_closed"] = bool(ev.get("normally_closed") or pick.get("normally_closed"))
        ev["near"] = pick.get("near") or ev.get("near") or ""


def _base_tag(tag: object) -> str:
    m = re.match(r"^([A-Z]{1,4}-\d{3,5})", norm_tag(str(tag or "")))
    return m.group(1) if m else norm_tag(str(tag or ""))


def _kind_from_prefix(tag: str) -> str:
    prefix = tag_prefix(tag)
    return {"E": "exchanger", "F": "filter", "R": "reactor", "C": "compressor", "P": "pump", "K": "compressor"}.get(prefix, "equipment")


def _legend_name(pfd: dict[str, Any], base: str) -> str:
    legend = (pfd.get("paths") or {}).get("legend") or {}
    name = _clean_text((legend.get(base) or {}).get("name"))
    return name


def _unique_equipment(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    seen = set()
    for item in items:
        if item["base"] in seen:
            continue
        seen.add(item["base"])
        out.append(item)
    return out


def _route_text(feed: str, seq: list[dict[str, Any]], outlet: str) -> str:
    bits = [feed] if feed else []
    for ev in seq:
        if ev.get("type") == "stream":
            bits.append(str(ev.get("id")))
        elif ev.get("type") == "equipment":
            bits.append(str(ev.get("tag")))
    if outlet:
        bits.append(outlet)
    return " → ".join(bits)


def _is_utility(feed: str, path: dict[str, Any]) -> bool:
    up = f"{feed} {(path.get('outlet') or {}).get('label') or ''}".upper()
    return any(w in up for w in ("CWS", "CWR", "COOLING", "STEAM", "UTILITY", "INSTRUMENT AIR"))


def _is_flammable(feed: str, path: dict[str, Any], elist: dict[str, Any]) -> bool:
    blob = f"{feed} {(path.get('outlet') or {}).get('label') or ''}".upper()
    streams = elist.get("streams") or {}
    for sid in path.get("streams") or []:
        blob += " " + str((streams.get(str(sid)) or {}).get("composition") or "").upper()
    if any(w in blob for w in ("AMMONIA", "NH3", "HYDROGEN", "REFORMATE", "FUEL", "METHANE", "HYDROCARBON", "LPG", "NATURAL GAS", "BUYBACK", "PROCESS GAS", "SOUR GAS", "SYNGAS")):
        return True
    return False


def _endpoint_phrase(label: str, side: str) -> str:
    text = _clean_text(label)
    up = text.upper()
    if "CWS" in up or "COOLING WATER" in up and "RETURN" not in up:
        return "cooling water from the CWS header" if side == "feed" else "the CWS header"
    if "CWR" in up:
        return "returns to the CWR header" if side == "outlet" else "Cooling water return"
    if side == "outlet":
        m = re.search(r"\bTO\s+(.+)$", up)
        if m:
            dest = m.group(1).strip()
            dest = dest.replace("/", " / ")
            words = []
            for word in dest.split():
                if word in _KEEP_UPPER or word == "/":
                    words.append(word)
                else:
                    words.append(word.lower())
            dest = " ".join(words).replace(" / ", "/")
            origin = up[: m.start()].strip()
            if origin.startswith("EXHAUST"):
                return f"exhaust leaves to {dest}"
            if origin:
                origin_words = []
                for word in origin.split():
                    origin_words.append(word if word in _KEEP_UPPER else word.lower())
                return f"leaves as {' '.join(origin_words)} to the {dest}"
            return f"leaves to the {dest}"
        return "leaves the node"
    words = []
    for word in up.split():
        words.append(word if word in _KEEP_UPPER else word.lower())
    phrase = " ".join(words)
    return phrase[:1].upper() + phrase[1:] if phrase else "The feed"


def _eq_short(eq: dict[str, Any]) -> str:
    tag = str(eq.get("tag") or eq.get("base") or "")
    name = _pretty_name(eq.get("name") or "")
    name = name.replace("Feed-product", "Feed-Product")
    if name and name.upper() != tag.upper():
        return f"{tag} ({name})"
    return tag


def _visit_duty(eq: dict[str, Any], inlet_stream: str, outlet_stream: str, feed: str) -> str:
    kind = str(eq.get("kind") or "").lower()
    purpose = _clean_text(eq.get("purpose")).lower()
    name = str(eq.get("name") or "").lower()
    feed_up = feed.upper()
    label = _eq_short(eq)
    if kind in {"exchanger", "heat_exchanger"}:
        if any(w in feed_up for w in ("CWS", "CWR", "COOLING")):
            return f"cools {label}"
        duty = ""
        if inlet_stream and outlet_stream:
            m = re.search(
                rf"on path {re.escape(inlet_stream)}\s*(?:→|->)\s*{re.escape(outlet_stream)}.{{0,80}}?temperature (rises|falls)",
                purpose,
            )
            if m:
                duty = "is heated in" if m.group(1) == "rises" else "is cooled in"
        if not duty:
            if "cooler" in name:
                duty = "is cooled in"
            elif "heater" in name or "preheat" in name:
                duty = "is heated in"
            else:
                duty = "exchanges heat in"
        return f"{duty} {label}"
    if kind == "reactor":
        if "AIR" in feed_up and "jacket" in purpose:
            return f"supplies combustion air to the jacket of {label}"
        return f"reacts in {label}"
    if kind == "filter":
        return f"is filtered in {label}"
    if kind == "compressor":
        return f"is compressed by {label}"
    if kind == "pump":
        return f"is pumped by {label}"
    if kind in {"vessel", "drum", "separator"}:
        return f"passes through {label}"
    return f"passes through {label}"


def _range_tag(tag: str) -> str:
    raw = norm_tag(tag)
    m = re.match(r"^([A-Z]{1,4}-\d{3,5})([A-Z])((?:/[A-Z])+)$", raw)
    if not m:
        return raw or tag
    letters = [m.group(2), *[part for part in m.group(3).split("/") if part]]
    if len(letters) > 1 and letters == [chr(ord(letters[0]) + i) for i in range(len(letters))]:
        return f"{m.group(1)}{letters[0]}–{letters[-1]}"
    return raw


def _section_tag(eq: dict[str, Any]) -> str:
    purpose = _clean_text(eq.get("purpose"))
    m = re.match(r"^([A-Z]{1,4}-\d{3,5}(?:[A-Z](?:/[A-Z])+)*)", purpose)
    if m:
        return _range_tag(m.group(1))
    return _range_tag(str(eq.get("tag") or eq.get("base") or ""))


def _join_list(items: list[str]) -> str:
    clean = [item for item in items if item]
    if not clean:
        return ""
    if len(clean) == 1:
        return clean[0]
    if len(clean) == 2:
        return f"{clean[0]} and {clean[1]}"
    return ", ".join(clean[:-1]) + " and " + clean[-1]


def _fluid_name(feed: str) -> str:
    up = feed.upper()
    if "NH3" in up or "AMMONIA" in up:
        return "NH3 feed"
    if "CWS" in up or "CWR" in up or "COOLING" in up:
        return "Cooling water"
    if up == "AIR" or up.startswith("AIR ") or " COMBUSTION AIR" in up:
        return "Air"
    if "NITROGEN" in up or re.search(r"\bN2\b", up):
        return "Nitrogen"
    words = []
    for word in re.split(r"\s+FROM\s+", feed, maxsplit=1, flags=re.I)[0].split():
        words.append(word if word.upper() in _KEEP_UPPER else word.lower())
    text = " ".join(words).strip()
    return text[:1].upper() + text[1:] if text else "The process fluid"


def _place_words(text: str) -> str:
    words = []
    for word in text.replace("/", " / ").split():
        bare = word.strip(".,;:()")
        if bare.upper() in _KEEP_UPPER or bare == "/":
            words.append(bare.upper() if bare != "/" else "/")
        elif bare.upper() == "SEP":
            words.append("separator")
        else:
            words.append(word.lower())
    return " ".join(words).replace(" / ", "/")


def _start_place(feed: str) -> str:
    text = _clean_text(feed)
    up = text.upper()
    if "CWS" in up:
        prefix = "HP " if "HP" in up else ""
        return f"the {prefix}cooling-water supply from the CWS header"
    if "CWR" in up:
        return "the cooling-water return"
    if "NH3" in up or "AMMONIA" in up:
        return "the NH3 feed"
    if up == "AIR" or up.startswith("AIR "):
        return "the air inlet"
    if "NITROGEN" in up or re.search(r"\bN2\b", up):
        return f"the {_place_words(text)}"
    source = re.search(r"(?:^|\s)FROM\s+(.+)$", text, re.I)
    label = _place_words(source.group(1) if source else text)
    return f"the {label}" if label else "the node inlet"


def _end_place(outlet: str) -> str:
    text = _clean_text(outlet)
    up = text.upper()
    if "CWR" in up:
        prefix = "HP " if "HP" in up else ""
        return f"the {prefix}cooling-water return to the CWR header"
    if "CWS" in up:
        return "the cooling-water supply"
    m = re.search(r"\bTO\s+(.+)$", up)
    if m:
        dest = _place_words(m.group(1))
        origin = _place_words(up[: m.start()].strip())
        dest_phrase = dest if dest.upper() in _KEEP_UPPER else f"the {dest}"
        if origin:
            return f"the {origin} to {dest_phrase}"
        return dest_phrase
    label = _place_words(text)
    return f"the {label}" if label else "the node outlet"


_PURPOSE_FLUIDS = (
    "cooling water return",
    "cooling water",
    "ammonia feed",
    "ammonia",
    "reformate",
    "combustion air",
    "air",
    "nitrogen",
    "exhaust",
    "fuel",
)


def _fluids_in(text: str) -> list[str]:
    low = text.lower()
    found = []
    for fluid in _PURPOSE_FLUIDS:
        if fluid in low and fluid not in found and not any(fluid in seen for seen in found):
            found.append(fluid)
    return found


def _duty_fluid(eq: dict[str, Any], feed: str) -> str:
    purpose = _clean_text(eq.get("purpose")).lower()
    name = str(eq.get("name") or "").lower()
    node_fluid = _fluid_name(feed).lower()
    aliases = {
        "nh3 feed": ("nh3", "ammonia"),
        "cooling water": ("cooling water", "cws", "cwr"),
        "air": ("air",),
        "nitrogen": ("nitrogen", "n2"),
    }
    keys = aliases.get(node_fluid, (node_fluid,))
    if any(key in purpose or key in name for key in keys):
        if node_fluid == "nh3 feed":
            return "ammonia feed"
        return node_fluid
    fluids = [f for f in _fluids_in(purpose) if f not in {"cooling water", "cooling water return", "process fluid"}]
    return fluids[0] if fluids else node_fluid


def _purpose_duty(eq: dict[str, Any], feed: str, visits: int) -> str:
    """One short duty from the equipment-list purpose. Stream numbers stay out."""
    purpose = _clean_text(eq.get("purpose"))
    role = _clean_text(eq.get("process_role"))
    kind = str(eq.get("kind") or "").lower()
    name = str(eq.get("name") or "").lower()
    blob = f"{purpose} {role} {name}".lower()
    feed_up = feed.upper()
    fluids = _fluids_in(purpose)
    fluid = _duty_fluid(eq, feed)

    if kind in {"exchanger", "heat_exchanger"}:
        if any(w in feed_up for w in ("CWS", "CWR", "COOLING")):
            process = next((f for f in fluids if f not in {"cooling water", "cooling water return"}), "process fluid")
            return f"removes heat from the {process} with cooling water"
        if visits > 1:
            hot = next((f for f in fluids if f in {"ammonia feed", "ammonia", "air", "nitrogen"}), fluid)
            cold = next((f for f in fluids if f not in {hot, "cooling water", "cooling water return"}), "product")
            return f"preheats the {hot} and cools the {cold}"
        side = ""
        for chunk in re.split(r"(?<=\.)\s+", purpose):
            if fluid.split()[0] in chunk.lower() or ("reformate" in fluid and "reformate" in chunk.lower()):
                side += " " + chunk.lower()
        heated = "heated" in side or "temperature rises" in side or ("heater" in name and "cooler" not in name)
        cooled = "cooled" in side or "temperature fall" in side or "cooler" in name
        if cooled and not heated:
            return f"cools the {fluid}"
        if heated and not cooled:
            return f"heats the {fluid}"
        if "temperature fall" in blob and "cooler" in name:
            return f"cools the {fluid}"
        return f"exchanges heat with the {fluid}"

    if kind == "reactor":
        if "AIR" in feed_up.split() or feed_up.startswith("AIR"):
            return "uses the combustion air in the jacket and discharges exhaust"
        if "electrical" in blob:
            return "cracks the feed with electrical heat"
        if "crack" in blob or "ammonia" in blob:
            return "cracks ammonia into hydrogen-rich reformate"
        return "reacts the feed"

    if kind == "filter":
        return f"filters the {fluid}"

    if kind in {"compressor", "pump"}:
        verb = "compresses" if kind == "compressor" else "pumps"
        return f"{verb} the {fluid}"

    if role and not re.search(r"\b\d{3}\b", role):
        return role[0].lower() + role[1:]
    return f"handles the {fluid}"


def _node_description(feed: str, outlet: str, equip_items: list[dict], bases: list[str], system: dict[str, Any], path: dict[str, Any]) -> str:
    """Node start and end, the fluid and major equipment, and each equipment duty."""
    by_base = {}
    for eq in equip_items:
        by_base.setdefault(eq.get("base"), eq)
    start = _start_place(feed)
    end = _end_place(outlet)
    fluid = _fluid_name(feed)
    tags = []
    duties = []
    for base in bases:
        eq = by_base.get(base)
        if not eq:
            continue
        tag = _section_tag(eq)
        if tag and tag not in tags:
            tags.append(tag)
        visits = sum(1 for item in equip_items if item.get("base") == base)
        duties.append(f"{tag} {_purpose_duty(eq, feed, visits)}.")
    first = f"This node starts at {start} and ends at {end}."
    if tags:
        second = f"{fluid} passes through {_join_list(tags)}."
    else:
        second = f"{fluid} passes through this section."
    return " ".join([first, second, *duties])


def _node_equipment(equip_items: list[dict], bases: list[str]) -> list[dict]:
    by_base = {}
    for eq in equip_items:
        by_base.setdefault(eq.get("base"), eq)
    return [by_base[base] for base in bases if base in by_base]


def _purpose_blob(items: list[dict]) -> str:
    parts = []
    for eq in items:
        parts.append(_clean_text(eq.get("purpose")))
        parts.append(_clean_text(eq.get("process_role")))
        parts.append(_clean_text(eq.get("name")))
    return " ".join(parts).lower()


def _delivery_name(outlet: str) -> str:
    up = _clean_text(outlet).upper()
    m = re.search(r"\bTO\s+(.+)$", up)
    if not m:
        return _place_words(outlet)
    dest = _place_words(m.group(1))
    return dest


def _without_stream_numbers(text: str) -> str:
    text = re.sub(r"\bstreams?\s+\d+(?:\s*(?:→|->)\s*\d+)?", "", text, flags=re.I)
    text = re.sub(r"\b\d{3}\s*(?:→|->)\s*\d{3}\b", "", text)
    return " ".join(text.split())


def _equipment_purpose_clause(eq: dict[str, Any], feed: str, visits: int) -> str:
    """Short purpose clause from the equipment-list purpose and process role."""
    tag = _section_tag(eq)
    duty = _without_stream_numbers(_purpose_duty(eq, feed, visits))
    role = _without_stream_numbers(_clean_text(eq.get("process_role")))
    role = re.sub(r"\s*Fed by .*$", "", role, flags=re.I)
    role = re.sub(r"\s*Feeds .*$", "", role, flags=re.I)
    if duty and not duty.startswith("handles "):
        return f"{tag} {duty}"
    if role and not re.search(r"\d", role):
        return f"{tag} {role[0].lower() + role[1:]}"
    purpose = _without_stream_numbers(_clean_text(eq.get("purpose")))
    purpose = re.sub(r"^[A-Z]{1,4}-\d{3,5}[A-Z/]*\s+", "", purpose)
    if purpose:
        sentence = purpose.split(".")[0].strip()
        sentence = re.sub(r"\b\d+(?:\.\d+)?\s*(?:barg|bar|°C|C|kg/h|kW)\b", "", sentence, flags=re.I)
        sentence = " ".join(sentence.split())
        if sentence:
            return f"{tag} {sentence[0].lower() + sentence[1:]}"
    return f"{tag} {duty}".strip()


def _design_intent(feed: str, outlet: str, equip_items: list[dict], bases: list[str], system: dict[str, Any]) -> str:
    """Summarize the node subsystem from each equipment purpose in the equipment list."""
    items = _node_equipment(equip_items, bases)
    clauses = []
    for eq in items:
        visits = sum(1 for item in equip_items if item.get("base") == eq.get("base"))
        clause = _equipment_purpose_clause(eq, feed, visits)
        if clause and clause not in clauses:
            clauses.append(clause)
    if not clauses:
        return f"Deliver the {_fluid_name(feed)} to {_end_place(outlet)}."
    summary = _join_list(clauses)
    return summary[:1].upper() + summary[1:] + "."


def _condition_values(value: object, unit: str, streams: set[str]) -> str:
    text = _fmt_cond(value, unit)
    parts = [p.strip() for p in re.split(r";", text) if p.strip()]
    kept = []
    for part in parts:
        m = re.match(r"(\d{3})\s*(?:->|→)\s*(\d{3})\s*:\s*(.+)", part)
        if m:
            if streams and m.group(1) not in streams and m.group(2) not in streams:
                continue
            kept.append(m.group(3).strip())
        else:
            kept.append(part)
    if not kept:
        kept = [re.sub(r"\d{3}\s*(?:->|→)\s*\d{3}\s*:\s*", "", p).strip() for p in parts]
    cleaned = []
    for item in kept:
        item = re.sub(r"\b\d{3}\s*(?:->|→)\s*\d{3}\s*:?\s*", "", item).strip()
        if item and item not in cleaned:
            cleaned.append(item)
    return " / ".join(cleaned) if cleaned else "not stated"


def _fmt_qty(value: object, unit: str) -> str:
    if value is None or _clean_text(value) == "":
        return ""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return _clean_text(value)
    text = f"{number:.2f}".rstrip("0").rstrip(".")
    return f"{text} {unit}"


def _stream_fluid(stream: dict[str, Any]) -> str:
    service = _clean_text(stream.get("service")).lower()
    moles = stream.get("mole_fractions") or {}
    if "ammonia" in service or float(moles.get("AMMONIA") or 0) > 0.5:
        return "ammonia"
    if "reformate" in service or float(moles.get("HYDROGEN") or 0) > 0.4:
        return "reformate"
    if "cooling" in service or "cws" in service or "cwr" in service or float(moles.get("WATER") or 0) > 0.5:
        return "cooling water"
    if "exhaust" in service:
        return "exhaust"
    if "air" in service or float(moles.get("OXYGEN") or 0) > 0.1:
        return "air"
    return ""


def _design_sides(eq: dict[str, Any]) -> str:
    pressure = _fmt_cond(eq.get("design_pressure"), "barg")
    temperature = _fmt_cond(eq.get("design_temperature"), "°C")
    pressure = pressure.replace("TO.", " to ").replace(" TO ", " to ")
    if pressure.startswith("not stated"):
        pressure = "not stated on the P&ID"
    if temperature.startswith("not stated"):
        temperature = "not stated on the P&ID"
    kind = str(eq.get("kind") or "").lower()
    p_bits = [b.strip() for b in re.split(r"\s*/\s*", re.sub(r"\s*(barg|bar|psig)\s*$", "", pressure, flags=re.I)) if b.strip()]
    t_bits = [b.strip() for b in re.split(r"\s*/\s*", re.sub(r"\s*°?C\s*$", "", temperature, flags=re.I)) if b.strip()]
    if len(p_bits) == 2 and len(t_bits) == 2:
        if kind in {"compressor", "pump"}:
            labels = ("suction", "discharge")
        elif kind == "reactor":
            labels = ("reformer side", "burner side")
        else:
            labels = ("hot side", "cold side")
        if p_bits[0] == p_bits[1] and t_bits[0] == t_bits[1]:
            return f"designed for {p_bits[0]} barg and {t_bits[0]} °C on both sides"
        return (
            f"designed for {p_bits[0]} barg and {t_bits[0]} °C on the {labels[0]} "
            f"and {p_bits[1]} barg and {t_bits[1]} °C on the {labels[1]}"
        )
    return f"designed for {pressure} and {temperature}"


def _equipment_visits(path: dict[str, Any], base: str) -> list[tuple[str, str]]:
    seq = path.get("sequence") or []
    visits = []
    for idx, ev in enumerate(seq):
        if ev.get("type") != "equipment" or (ev.get("base") or "") != base:
            continue
        inlet = next((str(s.get("id")) for s in reversed(seq[:idx]) if s.get("type") == "stream"), "")
        outlet = next((str(s.get("id")) for s in seq[idx + 1 :] if s.get("type") == "stream"), "")
        visits.append((inlet, outlet))
    return visits


def _across_text(inlet: dict[str, Any], outlet: dict[str, Any]) -> str:
    in_p = _fmt_qty(inlet.get("pressure_barg"), "barg")
    in_t = _fmt_qty(inlet.get("temperature_C"), "°C")
    out_p = _fmt_qty(outlet.get("pressure_barg"), "barg")
    out_t = _fmt_qty(outlet.get("temperature_C"), "°C")
    if in_p and in_t and out_p and out_t and (in_p, in_t) != (out_p, out_t):
        return f"from {in_p} and {in_t} to {out_p} and {out_t}"
    point_p = out_p or in_p
    point_t = out_t or in_t
    if point_p and point_t:
        return f"at {point_p} and {point_t}"
    return "at conditions not stated on the PFD"


def _design_conditions_text(equip_items: list[dict], bases: list[str], path: dict[str, Any], streams: dict[str, Any] | None = None) -> str:
    streams = streams or {}
    sentences = []
    for base in bases:
        eq = next(e for e in equip_items if e["base"] == base)
        tag = _section_tag(eq)
        visits = _equipment_visits(path, base)
        parts = []
        for inlet_id, outlet_id in visits:
            inlet = streams.get(inlet_id) or {}
            outlet = streams.get(outlet_id) or {}
            fluid = _stream_fluid(inlet) or _stream_fluid(outlet)
            if str(eq.get("kind") or "").lower() == "reactor":
                fluid = "burner" if fluid in {"air", "exhaust"} else "reformer"
            across = _across_text(inlet, outlet)
            if fluid and len(visits) > 1:
                parts.append(f"the {fluid} side operates {across}")
            elif fluid:
                parts.append(f"operates {across} on the {fluid} side")
            else:
                parts.append(f"operates {across}")
        if not parts:
            parts.append("operates at conditions not stated on the PFD")
        body = _join_list(parts)
        if body.startswith("the "):
            sentences.append(f"{tag}: {body}, and is {_design_sides(eq)}.")
        else:
            sentences.append(f"{tag} {body}, and is {_design_sides(eq)}.")
    if not sentences:
        return "Operating and design conditions are not stated on the PFD or P&ID."
    return " ".join(sentences)


def _design_conditions(equip_items: list[dict], bases: list[str], path: dict[str, Any], pid_info: dict[str, Any]) -> list[dict[str, str]]:
    rows = []
    for base in bases:
        eq = next(e for e in equip_items if e["base"] == base)
        rows.append(
            {
                "tag": str(eq["tag"]),
                "name": _pretty_name(eq.get("name") or base),
                "operating_pressure": _fmt_cond(eq.get("operating_pressure"), "bar"),
                "operating_temperature": _fmt_cond(eq.get("operating_temperature"), "°C"),
                "design_pressure": _fmt_cond(eq.get("design_pressure"), "bar"),
                "design_temperature": _fmt_cond(eq.get("design_temperature"), "°C"),
            }
        )
    return rows


def build_nodes(pfd: dict[str, Any], pid: dict[str, Any], spec: dict[str, Any]) -> list[dict[str, Any]]:
    if (pfd.get("paths") or {}).get("nodes"):
        return build_path_nodes(pfd, pid, spec)
    return _equipment_nodes(pfd, pid, spec)


def _equipment_nodes(pfd: dict[str, Any], pid: dict[str, Any], spec: dict[str, Any]) -> list[dict[str, Any]]:
    pid_eq = {norm_tag(e.get("tag")): e for e in pid.get("equipment") or []}
    nodes = []
    for i, eq in enumerate(pfd.get("equipment") or [], start=1):
        tag = str(eq.get("tag") or f"EQ-{i}")
        pid_match = pid_eq.get(norm_tag(tag))
        if not pid_match:
            for key, item in pid_eq.items():
                if loop_numbers(tag) & loop_numbers(key):
                    pid_match = item
                    break
        related_valves = _related(pid.get("valves") or [], tag)
        related_inst = _related(pid.get("instruments") or [], tag)
        design = _line_design(pid, spec, tag)
        op = eq.get("operating") or {}
        kind = eq.get("kind") or (pid_match or {}).get("kind") or ""
        name = _resolve_name(eq, pid, pid_match)
        pretty = _pretty_name(name) if _usable_name(name, tag) or name in KIND_LABEL.values() else name
        intent = (
            f"{pretty} processes inlet stream(s) {', '.join(eq.get('inlet_streams') or ['—'])} "
            f"and delivers outlet stream(s) {', '.join(eq.get('outlet_streams') or ['—'])}."
        )
        nodes.append(
            {
                "node_id": f"NODE-{i}",
                "tag": tag,
                "name": pretty,
                "kind": kind,
                "design_intent": intent,
                "inlet_streams": eq.get("inlet_streams") or [],
                "outlet_streams": eq.get("outlet_streams") or [],
                "operating_pressure_psig": op.get("pressure_psig"),
                "operating_temperature_F": op.get("temperature_F"),
                "design_pressure_psig": design.get("design_pressure_psig"),
                "design_temp_f": design.get("design_temp_f"),
                "design_line": design.get("line_number"),
                "design_spec": design.get("spec"),
                "valves": related_valves,
                "instruments": related_inst,
                "matched_pid": bool(pid_match),
            }
        )
    names = {n["tag"]: _equipment_label(n) for n in nodes}
    for node in nodes:
        ups: list[str] = []
        downs: list[str] = []
        for feed in pfd.get("feeds") or []:
            src = str(feed.get("from") or "")
            dst = str(feed.get("to") or "")
            if dst == node["tag"] and src in names and names[src] not in ups:
                ups.append(names[src])
            if src == node["tag"] and dst in names and names[dst] not in downs:
                downs.append(names[dst])
        node["upstream"] = ups
        node["downstream"] = downs
    return nodes


def _kind(node: dict[str, Any]) -> str:
    return str(node.get("kind") or "").lower()


def _join_names(items: list[str] | None, fallback: str) -> str:
    vals = [x for x in (items or []) if x]
    return ", ".join(vals) if vals else fallback


def _valve_sets(node: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    valves = [
        v
        for v in node.get("valves") or []
        if not is_psv(v.get("tag"), v.get("kind"))
        and "-" in str(v.get("tag") or "")
        and "VENT" not in str(v.get("tag") or "").upper()
        and "DRAIN" not in str(v.get("tag") or "").upper()
    ]
    process_valves = [v for v in valves if tag_prefix(v.get("tag")) not in {"CK", "NRV", "PSV", "PRV"}]
    control_valves = [v for v in valves if is_control_valve(v.get("tag"), v.get("kind"))]
    checks = [v for v in valves if tag_prefix(v.get("tag")) in {"CK", "NRV"}]
    return process_valves, control_valves, checks


def _cons(text: str, c: int, cc: str = "Safety") -> dict[str, Any]:
    return {"text": text, "c": c, "cc": cc}


def _cause(text: str, consequences: list[dict[str, Any]], valve_tag: str = "") -> dict[str, Any]:
    return {"cause": text, "valve_tag": valve_tag, "consequences": consequences}


def _scenarios(node: dict[str, Any], deviation: str, flags: dict[str, bool]) -> list[dict[str, Any]]:
    if node.get("kind") == "path" and deviation == "No / Low Flow":
        from .flow_rules import no_low_flow
        return no_low_flow(node, flags)
    if node.get("kind") == "path" and deviation == "High Flow":
        from .flow_rules import high_flow
        return high_flow(node, flags)
    if node.get("kind") == "path":
        rows: list[dict[str, Any]] = []
        level = deviation in {"More Level", "Less Level"}
        for eq in node.get("equipment_items") or []:
            if level and str(eq.get("kind") or "").lower() not in VESSEL_KINDS:
                continue
            known = reference_scenarios(node, eq, deviation)
            if known is not None:
                rows.extend(known)
                continue
            # Equipment that is not in the reference workbook keeps the general rules.
            local = {
                **node,
                "name": eq.get("name"),
                "tag": eq.get("tag"),
                "kind": eq.get("kind"),
                "operating_pressure_psig": eq.get("operating_pressure_psig"),
                "design_pressure_psig": eq.get("design_pressure_psig"),
                "operating_temperature_F": eq.get("operating_temperature_F"),
                "design_temp_f": eq.get("design_temp_f"),
            }
            rows.extend(_equipment_scenarios(local, deviation, flags))
        return rows
    return reference_scenarios(node, _node_item(node), deviation) or _equipment_scenarios(node, deviation, flags)


def _node_item(node: dict[str, Any]) -> dict[str, Any]:
    """A one-equipment node in the form the reference rules read."""
    return {
        "tag": node.get("tag"),
        "base": node.get("tag"),
        "name": node.get("name"),
        "kind": node.get("kind"),
        "fluid": node.get("fluid"),
        "next": _join_names(node.get("downstream"), "the downstream system"),
        "prev": _join_names(node.get("upstream"), "the upstream system"),
        "operating_pressure": node.get("operating_pressure_psig"),
        "design_pressure": node.get("design_pressure_psig"),
        "operating_temperature": node.get("operating_temperature_F"),
        "design_temperature": node.get("design_temp_f"),
        "unit_p": "psig",
        "unit_t": "°F",
    }


def _equipment_scenarios(node: dict[str, Any], deviation: str, flags: dict[str, bool]) -> list[dict[str, Any]]:
    name = _equipment_label(node)
    kind = _kind(node)
    process_valves, control_valves, checks = _valve_sets(node)
    upstream = _join_names(node.get("upstream"), "upstream equipment")
    downstream = _join_names(node.get("downstream"), "downstream equipment")
    op_p = node.get("operating_pressure_psig")
    des_p = node.get("design_pressure_psig")
    op_t = node.get("operating_temperature_F")
    des_t = node.get("design_temp_f")
    fluid = "flammable fluid" if flags.get("flammable") else "process fluid"
    harm = "fire and personnel injury" if flags.get("flammable") else "personnel injury"
    loc = f"Loss of containment of {fluid}, with potential for {harm}."
    over_p = isinstance(op_p, (int, float)) and isinstance(des_p, (int, float)) and op_p >= des_p
    over_t = isinstance(op_t, (int, float)) and isinstance(des_t, (int, float)) and op_t >= des_t
    rows: list[dict[str, Any]] = []

    if deviation == "No / Low Flow":
        starve = [
            _cons(f"Loss of feed to {downstream}, leading to upset of downstream operation, with potential for {harm}.", 4),
            _cons(f"Loss of design flow through {name}, leading to loss of its process duty and upset of dependent equipment, with potential for personnel injury.", 4),
        ]
        for v in process_valves[:4]:
            tag = str(v.get("tag"))
            rows.append(
                _cause(
                    f"Inadvertent closure of valve {tag} on the {name} path.",
                    [
                        _cons(f"Loss of flow through {name}, leading to upset of {downstream}, with potential for personnel injury.", 4),
                        _cons(
                            f"Pressure build-up in {name} with no outlet, leading to potential overpressure. {loc}",
                            3 if flags.get("flammable") else 4,
                        ),
                    ],
                    tag,
                )
            )
        rows.append(
            _cause(
                f"Loss of feed from {upstream} to {name} after an upstream trip or interruption.",
                starve
                + (
                    [_cons(f"Low flow through {name}, leading to surge or overheating and potential seal failure. {loc}", 3)]
                    if kind in {"compressor", "pump"}
                    else []
                ),
            )
        )
        if kind == "filter" or "FILTER" in name.upper():
            rows.append(
                _cause(
                    f"Blockage or high differential pressure across {name}.",
                    [
                        _cons(f"Plugging of {name}, leading to reduced flow and upset of {downstream}, with potential for personnel injury.", 4),
                        _cons(f"High differential pressure across {name}, leading to element failure and carryover of unfiltered {fluid}, with potential for {harm}.", 3),
                    ],
                )
            )
        listed = {str(v.get("tag")) for v in process_valves[:4]}
        leftover_cv = [v for v in control_valves if str(v.get("tag")) not in listed]
        if leftover_cv:
            tag = str(leftover_cv[0].get("tag"))
            rows.append(
                _cause(
                    f"Control valve {tag} fails closed on the {name} path.",
                    [
                        _cons(f"Loss of controlled flow at {name}, leading to upset of {downstream}, with potential for personnel injury.", 4),
                        _cons(f"Pressure build-up in {name} toward the upstream source pressure, leading to potential overpressure. {loc}", 3),
                    ],
                    tag,
                )
            )
        if not process_valves:
            rows.append(
                _cause(
                    f"Inlet or outlet of {name} is blocked by a closed isolation valve, blind, or plugged line.",
                    [
                        _cons(f"Loss of flow through {name}, leading to upset of {downstream}, with potential for personnel injury.", 4),
                        _cons(f"Exposure of blocked-in {name} to the pressure of {upstream}, leading to potential overpressure. {loc}", 3),
                    ],
                )
            )
        if kind in {"compressor", "pump"}:
            rows.append(
                _cause(
                    f"{name} trips or loses driver power.",
                    [
                        _cons(f"Loss of flow from {name}, leading to upset of {downstream}, with potential for personnel injury.", 4),
                        _cons(f"Sudden loss of {name}, leading to reverse flow or depressurisation of the downstream header, with potential for {harm}.", 3),
                    ],
                )
            )
        return rows

    if deviation == "High Flow":
        high_cons = [
            _cons(f"Reduced residence time in {name}, leading to incomplete processing and upset of downstream equipment, with potential for personnel injury.", 4),
            _cons(f"Excess {fluid} flow to {downstream}, leading to overloading of downstream equipment, with potential for {harm}.", 3 if flags.get("flammable") else 4),
        ]
        for v in (control_valves or process_valves)[:4]:
            tag = str(v.get("tag"))
            rows.append(
                _cause(
                    f"Valve {tag} on {name} fails open or is left fully open.",
                    high_cons,
                    tag,
                )
            )
        rows.append(
            _cause(
                f"Upstream pressure from {upstream} is higher than intended, so flow through {name} increases.",
                high_cons
                + [_cons(f"High velocity through {name}, leading to erosion, with potential for equipment damage.", 4, "Asset")],
            )
        )
        if not (control_valves or process_valves):
            rows.append(
                _cause(
                    f"A bypass around {name} is left open, or the restriction on the {name} path is missing.",
                    high_cons,
                )
            )
        if kind == "filter" or "FILTER" in name.upper():
            rows.append(
                _cause(
                    f"{name} element fails or a bypass is left open.",
                    [
                        _cons(f"Carryover of unfiltered {fluid} to {downstream}, leading to fouling or damage of downstream equipment, with potential for {harm}.", 3),
                        _cons(f"Carryover of solids through damaged {name}, leading to erosion of downstream piping, with potential for loss of containment and personnel injury.", 4),
                    ],
                )
            )
        return rows

    if deviation == "Reverse Flow":
        rev_cons = [
            _cons(f"Reverse flow of {fluid} from {name} or {downstream}, leading to contamination of {upstream}, with potential for {harm}.", 3 if flags.get("flammable") else 4),
            _cons(f"Backflow of {fluid} into equipment or a header not designed for that service, leading to potential overpressure. {loc}", 3),
        ]
        for v in checks[:3]:
            tag = str(v.get("tag"))
            rows.append(
                _cause(
                    f"Check valve {tag} sticks open or fails to seat, allowing reverse flow through {name}.",
                    rev_cons
                    + (
                        [_cons(f"Reverse rotation of {name}, leading to potential seal failure. {loc}", 3)]
                        if kind in {"compressor", "pump"}
                        else []
                    ),
                    tag,
                )
            )
        rows.append(
            _cause(
                f"Upstream pressure at {upstream} falls below {downstream} after a trip or depressuring.",
                rev_cons,
            )
        )
        rows.append(
            _cause(
                f"Wrong valve lineup leaves a reverse path open through {name}.",
                rev_cons,
            )
        )
        return rows

    if deviation == "More Pressure":
        p_cons = [
            _cons(
                f"Pressure build-up at {name}, leading to {'pressure above the design pressure and' if over_p else 'potential overpressure and'} rupture. {loc}",
                2 if flags.get("flammable") else 3,
            ),
            _cons(f"High pressure at {name}, leading to failure of flanges, instruments or {downstream}. {loc}", 3),
        ]
        for v in process_valves[:3]:
            tag = str(v.get("tag"))
            rows.append(
                _cause(
                    f"Blocked outlet at {tag} with continued upstream pressure into {name}.",
                    p_cons,
                    tag,
                )
            )
        rows.append(_cause(f"Blocked outlet or closed downstream path at {name}.", p_cons))
        rows.append(
            _cause(
                f"Thermal expansion of blocked-in liquid at {name}.",
                [
                    _cons(f"Thermal expansion of trapped liquid at {name}, leading to overpressure and potential rupture. {loc}", 2 if flags.get("flammable") else 3),
                    _cons(f"Overpressure of blocked-in {name}, leading to failure of the weakest joint. {loc}", 3),
                ],
            )
        )
        if flags.get("flammable"):
            rows.append(
                _cause(
                    f"External fire around {name}.",
                    [
                        _cons(f"External heating of {name}, leading to pressure build-up and potential rupture. {loc}", 2),
                        _cons(f"Escalation of the fire at {name} to nearby equipment, with potential for personnel injury.", 2),
                    ],
                )
            )
        return rows

    if deviation == "Less Pressure":
        low_p = [
            _cons(f"Low pressure at {name}, leading to loss of flow and upset of {downstream}, with potential for personnel injury.", 4),
            _cons(f"Low pressure at {name}, leading to air ingress or collapse of vapour handling, with potential for {harm}.", 4),
        ]
        rows.append(_cause(f"Loss of upstream feed from {upstream} reduces pressure at {name}.", low_p))
        rows.append(
            _cause(
                f"Inadvertent opening of a vent, drain, or depressuring path on {name}.",
                low_p
                + [_cons(f"Release of {fluid} from {name}, with potential for {harm}.", 3 if flags.get("flammable") else 4)],
            )
        )
        if kind in {"exchanger", "heat_exchanger"}:
            rows.append(
                _cause(
                    f"Tube leak or rupture in {name} lets the high-pressure side depress into the low-pressure side.",
                    [
                        _cons(f"Ingress of high-pressure fluid into the low-pressure side of {name}, leading to potential overpressure. {loc}", 2 if flags.get("flammable") else 3),
                        _cons(f"Cross-contamination in {name}, leading to contaminated fluid supplied to {downstream}, with potential for {harm}.", 3),
                    ],
                )
            )
        for v in control_valves[:2]:
            tag = str(v.get("tag"))
            rows.append(
                _cause(
                    f"Control valve {tag} fails open and depressures {name}.",
                    low_p,
                    tag,
                )
            )
        return rows

    if deviation == "More Temperature":
        hot = [
            _cons(
                f"High temperature at {name}, leading to {'temperature above the design temperature and' if over_t else 'potential'} failure of equipment or piping. {loc}",
                3,
            ),
            _cons(f"Hot {fluid} from {name} supplied to {downstream}, leading to overheating of downstream equipment, with potential for burns and personnel injury.", 3),
        ]
        rows.append(_cause(f"Loss of cooling at {name}.", hot))
        rows.append(_cause(f"Excess heat input to {name}.", hot))
        if kind in {"exchanger", "heat_exchanger"}:
            rows.append(
                _cause(
                    f"Cooling-side flow to {name} is lost or fouled, so heat is not removed.",
                    hot,
                )
            )
        if kind == "reactor" or "REACTOR" in name.upper():
            rows.append(
                _cause(
                    f"Reaction runaway or loss of temperature control at {name}.",
                    [
                        _cons(f"Rapid temperature rise in {name}, leading to temperature above the design temperature and potential vessel rupture. {loc}", 2),
                        _cons(f"Runaway reaction in {name}, leading to overpressure and carryover of hot {fluid} to {downstream}, with potential for {harm}.", 2),
                    ],
                )
            )
        for v in [v for v in control_valves if tag_prefix(v.get("tag")) in {"TV", "TCV"}][:2]:
            tag = str(v.get("tag"))
            rows.append(_cause(f"Temperature control valve {tag} fails and overheats {name}.", hot, tag))
        return rows

    if deviation == "Less Temperature":
        cold = [
            _cons(f"Low temperature at {name}, leading to freezing, hydrate formation or high viscosity, with potential for production loss.", 4, "Asset"),
            _cons(f"Cold fluid from {name} supplied to {downstream}, leading to potential brittle fracture of piping. {loc}", 4),
        ]
        rows.append(_cause(f"Loss of heat input to {name}.", cold))
        rows.append(_cause(f"Excess cooling at {name}.", cold))
        if kind in {"exchanger", "heat_exchanger"}:
            rows.append(_cause(f"Hot-side flow to {name} is lost, so the process stream is over-cooled.", cold))
        rows.append(
            _cause(
                f"Low ambient temperature or loss of tracing around {name}.",
                cold + [_cons(f"Freezing of the line at {name}, leading to blockage and potential overpressure. {loc}", 3)],
            )
        )
        return rows

    if deviation.startswith("Composition"):
        mix = [
            _cons(f"Unexpected composition at {name}, leading to formation of a hazardous or reactive mixture, with potential for {harm}.", 3 if flags.get("hazardous") else 4),
            _cons(f"Off-spec material from {name} supplied to {downstream}, leading to upset of downstream equipment, with potential for personnel injury.", 4),
        ]
        if "As Well As" in deviation:
            rows.append(_cause(f"Unexpected component enters {name} from {upstream}.", mix))
            rows.append(_cause(f"Wrong valve lineup sends an unintended stream into {name}.", mix))
            if kind in {"exchanger", "heat_exchanger"}:
                rows.append(
                    _cause(
                        f"Tube leak in {name} mixes the two process sides.",
                        [
                            _cons(f"Cross-contamination in {name}, leading to contaminated fluid supplied to {downstream}, with potential for {harm}.", 3),
                            _cons(f"Ingress of high-pressure fluid into the low-pressure side of {name}, leading to potential overpressure. {loc}", 2 if flags.get("flammable") else 3),
                        ],
                    )
                )
        else:
            rows.append(_cause(f"Off-spec or wrong feed enters {name} from {upstream}.", mix))
            rows.append(_cause(f"A required component is missing from the feed to {name}.", mix))
            rows.append(_cause(f"Air, nitrogen, or utility ingress changes the composition at {name}.", mix))
        return rows

    if deviation == "More Level":
        return [
            _cause(
                f"Inlet flow to {name} is higher than outlet flow.",
                [
                    _cons(f"High level in {name}, leading to liquid carryover into the vapour outlet, with potential for damage to downstream equipment and personnel injury.", 3),
                    _cons(f"Overfilling of {name}, leading to liquid overflow to {downstream}. {loc}", 3),
                ],
            ),
            _cause(
                f"Outlet valve on {name} is closed or restricted.",
                [
                    _cons(f"Overfilling of {name}, leading to overpressure or overflow. {loc}", 3),
                    _cons(f"Liquid carryover from {name} to {downstream}, leading to damage to downstream equipment, with potential for personnel injury.", 3),
                ],
            ),
        ]

    if deviation == "Less Level":
        return [
            _cause(
                f"Outlet flow from {name} is higher than inlet flow.",
                [
                    _cons(f"Low level in {name}, leading to exposure of heaters or loss of pump suction, with potential for equipment damage and personnel injury.", 3),
                    _cons(f"Gas blow-by from {name}, leading to overpressure of {downstream}. {loc}", 3),
                ],
            ),
            _cause(
                f"Loss of feed from {upstream} lowers the level in {name}.",
                [
                    _cons(f"Low level in {name}, leading to pump cavitation or heater overheating, with potential for equipment damage and personnel injury.", 3),
                    _cons(f"Emptying of {name}, leading to loss of feed and upset of {downstream}, with potential for personnel injury.", 4),
                ],
            ),
        ]

    return [
        _cause(
            f"{deviation} at {name}.",
            [_cons(f"{deviation} at {name}, leading to upset of {downstream}, with potential for personnel injury.", 5)],
        )
    ]


def _base_likelihood(deviation: str) -> int:
    if deviation == "High Flow":
        return 2  # occasional for CV full open
    if deviation in {"No / Low Flow", "Reverse Flow"}:
        return 4  # unlikely
    return 4


def draft_worksheet(
    *,
    pfd: dict[str, Any],
    pid: dict[str, Any],
    spec: dict[str, Any],
    matrix: dict[str, Any],
) -> dict[str, Any]:
    nodes = build_nodes(pfd, pid, spec)
    rows: list[dict[str, Any]] = []
    for node in nodes:
        flags = _fluid_flags(
            {"name": node.get("name"), "kind": node.get("kind"), "operating": {"fluids": []}},
            pid,
        )
        order_valves(node)
        node["review"] = review_notes(node)
        deviations = list(STANDARD_DEVIATIONS)
        kinds = {str(k or "").lower() for k in (node.get("kind"), *(e.get("kind") for e in node.get("equipment_items") or []))}
        if kinds & VESSEL_KINDS or "KO" in str(node.get("name") or "").upper():
            deviations.extend([("More", "Level", "More Level"), ("Less", "Level", "Less Level")])
        for guide, parameter, deviation in deviations:
            sg_text, sg_tags, credits = _safeguards_for(
                deviation,
                node.get("instruments") or [],
                node.get("valves") or [],
                str(node.get("kind") or "").lower() in VESSEL_KINDS,
                _equipment_label(node),
                every=bool(node.get("color_node")),
            )
            grouped: list[dict[str, Any]] = []
            by_cause: dict[str, dict[str, Any]] = {}
            for cause in order_causes(node, _scenarios(node, deviation, flags)):
                key = " ".join(str(cause.get("cause") or "").split())
                if key in by_cause:
                    existing = by_cause[key]
                    seen_texts = {" ".join(str(c.get("text") or "").split()) for c in existing.get("consequences") or []}
                    for cons in cause.get("consequences") or []:
                        text = " ".join(str(cons.get("text") or "").split())
                        if text and text not in seen_texts:
                            existing.setdefault("consequences", []).append(cons)
                            seen_texts.add(text)
                    continue
                item = {**cause, "consequences": list(cause.get("consequences") or [])}
                by_cause[key] = item
                grouped.append(item)
            for cause in merge_repeats(node, grouped):
                consequences = [c for c in (cause.get("consequences") or []) if str(c.get("text") or "").strip()]
                if not consequences:
                    continue
                span = len(consequences)
                indication = _safety_indication(consequences)
                for cons_i, cons in enumerate(consequences):
                    text = " ".join(str(cons.get("text") or "").split())
                    cons_text = f"{cons_i + 1}. {text}" if span > 1 else text
                    c_idx = int(cons.get("c") or 4)
                    cc = str(cons.get("cc") or "Safety")
                    base_l = _base_likelihood(deviation)
                    final_l = min(6, base_l + credits)
                    risk = lookup_risk(matrix, c_idx, final_l)
                    rec = ""
                    advice = list(cons.get("recommend") or [])
                    if isinstance(risk, int) and risk <= 5:
                        rec = action_for_risk(matrix, risk) or "Review safeguards and reduce risk."
                    elif sg_tags == "-" and not advice:
                        rec = f"Confirm whether {_equipment_label(node)} has an independent safeguard for {deviation}."
                    rows.append(
                        {
                            "node_id": node["node_id"],
                            "node": f"{node['node_id']} · {node['tag']} {node.get('name') or ''}".strip(),
                            "tag_eq": node["tag"],
                            "deviation": deviation,
                            "guideword": guide,
                            "parameter": parameter,
                            "causes": cause["cause"],
                            "consequences": cons_text,
                            "cause_span": span if cons_i == 0 else 0,
                            "cc": cc,
                            "safeguards": sg_text,
                            "tag": sg_tags,
                            "safety_indication": indication,
                            "c": c_idx,
                            "l": final_l,
                            "risk": risk,
                            "risk_display": f"{risk} {risk_band_label(risk)}".strip() if risk is not None else "",
                            "recommendation": rec,
                            "advice": advice,
                            "cause_valve": cause.get("valve_tag") or "",
                        }
                    )
    _number_rows(rows)
    _write_advice(rows)
    _refer_repeats(rows)
    return {"nodes": nodes, "rows": rows}


def _write_advice(rows: list[dict[str, Any]]) -> None:
    """Add the reference recommendations. One that repeats in a node points to the row that states it."""
    stated: dict[tuple[str, str], str] = {}
    for row in rows:
        number = str(row["consequences"]).split(" ", 1)[0].rstrip(".")
        parts = [row["recommendation"]] if row["recommendation"] else []
        earlier: list[str] = []
        for text in row.pop("advice"):
            key = (str(row["node_id"]), text)
            if key not in stated:
                stated[key] = number
                parts.append(text)
            elif stated[key] not in earlier:
                earlier.append(stated[key])
        if earlier:
            parts.append(f"See the recommendation in {' and '.join(earlier)}.")
        row["recommendation"] = " ".join(parts)


def _refer_repeats(rows: list[dict[str, Any]]) -> None:
    """Write a consequence once in a node. The same text further down refers to its serial number and keeps its own ranking."""
    stated: dict[tuple[str, str], str] = {}
    for row in rows:
        number = str(row["consequences"]).split(" ", 1)[0].rstrip(".")
        key = (str(row["node_id"]), _strip_serial(row["consequences"]))
        if key in stated:
            row["consequences"] = f"{number}. Refer to {stated[key]}."
        else:
            stated[key] = number


def _strip_serial(text: object) -> str:
    value = " ".join(str(text or "").split())
    return re.sub(r"^\d+(?:\.\d+)*\.\s+", "", value)


def _number_rows(rows: list[dict[str, Any]]) -> None:
    """Serial numbers per node: deviation 1, cause 1.1, consequence 1.1.1."""
    dev_no = 0
    cause_no = 0
    cons_no = 0
    prev_node = None
    prev_dev = None
    for row in rows:
        node_id = row.get("node_id")
        deviation = _strip_serial(row.get("deviation"))
        if node_id != prev_node:
            dev_no = 0
            prev_dev = None
            prev_node = node_id
        if deviation != prev_dev:
            dev_no += 1
            cause_no = 0
            prev_dev = deviation
        span = row.get("cause_span")
        if span is None or int(span) > 0:
            cause_no += 1
            cons_no = 0
        cons_no += 1
        row["deviation"] = f"{dev_no}. {deviation}"
        row["causes"] = f"{dev_no}.{cause_no}. {_strip_serial(row.get('causes'))}"
        row["consequences"] = f"{dev_no}.{cause_no}.{cons_no}. {_strip_serial(row.get('consequences'))}"

"""Valves with the same cause and the same consequences share one worksheet row, such as FV-20117A/B/C/D/E/F."""

from __future__ import annotations

import re
from typing import Any

from .reference import Context, train_tags

_TRAIN_TAG = re.compile(r"\b([A-Z]{1,5}-\d{3,5})([A-Z])\b(?![–/])")


def _split(tag: str) -> tuple[str, str]:
    m = re.match(r"^(.*\d)([A-Z])$", tag)
    return (m.group(1), m.group(2)) if m else (tag, "")


def _generic(text: object, tag: str) -> str:
    """The text without its valve tag (#) and without its train letter (~), so two valves can be compared."""
    letter = _split(tag)[1]
    out = re.sub(re.escape(tag) + r"(?![A-Z0-9])", "#", " ".join(str(text or "").split()))
    return _TRAIN_TAG.sub(lambda m: m.group(1) + "~" if m.group(2) == letter else m.group(), out) if letter else out


def _filled(text: str, tags: list[str]) -> str:
    names = train_tags(tags)
    joined = names[0] if len(names) == 1 else f"{', '.join(names[:-1])} or {names[-1]}"
    letters = "/".join(sorted({_split(tag)[1] for tag in tags} - {""}))
    return text.replace("#", joined).replace("~", letters)


def _filled_cause(text: str, tags: list[str], by_train: bool) -> str:
    note = ""
    if len(train_tags(tags)) == 1:
        # One valve of the bank fails. Only instrument air reaches all of them at once.
        if text.startswith("Instrument air failure"):
            text = text.replace("control valve #", "control valves #").replace("it is a fail-open valve", "they are fail-open valves")
        elif re.search(r"control valve #", text, re.I):
            text = re.sub(r"control valve #", "any one of control valves #", text, flags=re.I)
        else:
            text = text.replace("#", "any one of #", 1)
        if by_train and not text.startswith("Instrument air failure"):
            note = " Of the parallel trains, only the one with the same letter is affected."
    out = _filled(text, tags)
    return out[:1].upper() + out[1:] + note


def merge_repeats(node: dict[str, Any], causes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Join causes that differ only in the valve tag. The joined row keeps the place of its first valve."""
    valves = {str(v.get("tag") or "") for v in [*(node.get("valves") or []), *(node.get("pid_symbols") or [])]} - {""}
    groups: dict[tuple, list[int]] = {}
    for i, cause in enumerate(causes):
        tag = str(cause.get("valve_tag") or "")
        if tag not in valves or "#" not in _generic(cause.get("cause"), tag):
            continue
        said = tuple(
            (_generic(c.get("text"), tag), c.get("c"), c.get("cc"), tuple(_generic(r, tag) for r in c.get("recommend") or []))
            for c in cause.get("consequences") or []
        )
        groups.setdefault((_generic(cause.get("cause"), tag), said), []).append(i)

    joined: dict[int, dict[str, Any]] = {}
    dropped: set[int] = set()
    for (text, said), found in groups.items():
        banks: dict[str, list[int]] = {}
        for i in found:
            banks.setdefault(_split(str(causes[i]["valve_tag"]))[0], []).append(i)
        # Text that names train equipment is shared by two banks only when they serve the same trains.
        by_train = "~" in text + "".join(t + "".join(recs) for t, _c, _cc, recs in said)
        # Only a lettered bank is one cause. Different valve numbers stay separate, even on the same line.
        banks_to_join = [members for members in banks.values() if len(members) > 1 and all(_split(str(causes[i]["valve_tag"]))[1] for i in members)]
        for members in banks_to_join:
            tags = [str(causes[i]["valve_tag"]) for i in members]
            joined[members[0]] = {
                **causes[members[0]],
                "cause": _filled_cause(text, tags, by_train),
                "valve_tags": tags,
                "consequences": [
                    {**old, "text": _filled(t, tags), "recommend": [_filled(r, tags) for r in recs]}
                    for old, (t, _c, _cc, recs) in zip(causes[members[0]]["consequences"], said)
                ],
            }
            dropped.update(members[1:])
    out = [joined.get(i, cause) for i, cause in enumerate(causes) if i not in dropped]
    for cause in out:
        said = str(cause.get("cause") or "")
        if "only the one with the same letter is affected." not in said:
            continue
        kept = []
        for cons in cause.get("consequences") or []:
            text = _one_train(str(cons.get("text") or ""), node)
            # A closed valve stops that leg. Low velocity and fouling are not the consequence.
            if said.find("fails closed") >= 0 and text.startswith("Low velocity"):
                continue
            # One fully open leg valve raises the flow in that leg. It does not cut the throughput.
            if ("opens fully" in said or "beyond the desired opening" in said) and text.startswith("Increased pressure drop"):
                text = _open_leg(node)
            kept.append({**cons, "text": text})
        if "fails closed" in said:
            kept.append(_other_legs(node, said))
        cause["consequences"] = kept
    return out


_BANK = re.compile(r"\b([A-Z]{1,5}-\d{3,6})([A-Z](?:/[A-Z])+)\b")
_KIND = {"reactor": "reactors", "exchanger": "exchangers", "filter": "filters", "vessel": "vessels", "column": "columns"}
_JACKET = "Release of ammonia into the combustion jacket, with potential for fire and personnel injury."
_JACKET_H2 = (
    "Release of ammonia and hydrogen into the combustion jacket, which can raise the temperature much higher than the design temperature, "
    "with potential for external leakage to atmosphere and external fire."
)


def _one_train(text: str, node: dict[str, Any]) -> str:
    """One valve of a bank stops one train, so the consequence names one unit of that bank."""
    kinds = {str(item.get("base") or ""): str(item.get("kind") or "") for item in node.get("equipment_items") or []}

    def name(match: re.Match[str]) -> str:
        before = text[max(0, match.start() - 24) : match.start()]
        if re.search(r"one of the \w+ $", before, re.I):
            return match.group(0)
        word = _KIND.get(kinds.get(match.group(1), ""), "units")
        return f"one of the {word} {match.group(0)}"

    text = _BANK.sub(name, text)
    return text.replace(_JACKET, _JACKET_H2)


def _open_leg(node: dict[str, Any]) -> str:
    """One leg valve opens fully, so that leg takes more flow and the other leg valves open to hold their flow."""
    fluid = " ".join(str(node.get("feed") or "process").split()) or "process"
    if fluid.upper() in {"NH3 FEED", "NH3", "AMMONIA"}:
        fluid = "ammonia"
    reactors = []
    for item in node.get("equipment_items") or []:
        if str(item.get("kind") or "").lower() == "reactor":
            reactors.append(Context(node, item).range_tag)
    other = f" and the other reactors {', '.join(reactors)}" if reactors else " and the other reactors"
    return (
        f"The fully open control valve sends higher {fluid} flow to that leg. "
        f"Flow to the other legs{other} may fall. "
        "The control valves on the other legs open to maintain the flow, so the impact on those legs is small."
    )


def _other_legs(node: dict[str, Any], cause: str) -> dict[str, Any]:
    """One closed leg does not lower the velocity in the other legs."""
    tags = [str(item.get("tag") or "") for item in node.get("instruments") or []]
    total = next((tag for tag in tags if re.fullmatch(r"FIC-\d+", tag)), "")
    meter = total or "the total flow controller"
    found = re.search(r"\b([A-Z]{1,5}-\d{3,6})([A-Z](?:/[A-Z])+)\b", cause)
    letters = found.group(2) if found else ""
    banks = []
    for item in node.get("equipment_items") or []:
        kind = str(item.get("kind") or "")
        base = str(item.get("base") or "")
        blob = " ".join(str(item.get(key) or "") for key in ("tag", "name", "purpose"))
        if kind in {"exchanger", "reactor"} and base and letters and re.search(rf"{re.escape(base)}[A-Z]", blob):
            banks.append(f"{base}{letters}")
    path = f" through {' and '.join(banks)}" if banks else ""
    text = (
        f"Flow stops in the leg where the valve is closed. Flow in the other legs may rise so that {meter} still passes the same total flow, "
        f"with higher flow{path} in those legs. Otherwise the other legs keep the same flow and the effect stays in the closed leg."
    )
    return {
        "text": text,
        "c": 4,
        "cc": "Asset",
        "recommend": [f"Confirm whether {meter} increases the flow in the other legs when one leg is closed."],
    }

"""Valves with the same cause and the same consequences share one worksheet row, such as FV-20117A/B/C/D/E/F."""

from __future__ import annotations

import re
from typing import Any

from .reference import train_tags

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
        letters = {frozenset(_split(str(causes[i]["valve_tag"]))[1] for i in bank) for bank in banks.values()}
        for members in list(banks.values()) if by_train and len(letters) > 1 else [found]:
            if len(members) < 2:
                continue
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
    return [joined.get(i, cause) for i, cause in enumerate(causes) if i not in dropped]

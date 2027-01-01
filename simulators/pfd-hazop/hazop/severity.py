"""Consequence severity for the C column, from the consequence descriptions of the risk matrix.

The scale is 1 catastrophic ... 6 incidental. Safety, Health, Environment and Assets follow the wording of those
rows. A cost, a fatality count, or a major, severe or catastrophic asset scale is not invented: those ranks
are used only when the consequence itself states that scale.
"""

from __future__ import annotations

import re
from typing import Any

# Safety row. Public impact is one step less severe than the same harm to the workforce.
_FATAL = re.compile(r"\bfatal|\bfatalit", re.I)
_MANY_FATAL = re.compile(r"multiple fatalit", re.I)
_MASS_FATAL = re.compile(r"more than 50 fatalit|over 50 fatalit", re.I)
_SEVERE_INJURY = re.compile(
    r"\bfire\b|explosion|explosive|toxic|chemical burns|\bburns\b|asphyxiat|rupture|burst|brittle fracture|"
    r"ejection|flame|permanent|disabling|severe injur",
    re.I,
)
_INJURY = re.compile(r"personnel injury|\binjur", re.I)
_FIRST_AID = re.compile(r"first[- ]aid|minor injury", re.I)

# Health row: illness or chronic exposure, not an acute injury.
_HEALTH = re.compile(r"illness|chronic|life shortening|health effect|occupational", re.I)
_HEALTH_FATAL = re.compile(r"fatality or significant|resulting in fatality|life shortening", re.I)

# Environment row.
_ENV_LOCAL = re.compile(r"locali[sz]ed|short[- ]term|on site|within the (?:plant|facility)", re.I)
_ENV_WIDE = re.compile(r"widespread|off[- ]site|habitat|ecosystem|species", re.I)
_ENV_LASTING = re.compile(r"irreversible|persistent|long[- ]term", re.I)

# Assets row: facility damage, business interruption, loss of product.
# 1 total destruction or permanent loss of production. 2 severe loss or significant downtime.
# 3 major asset loss. 4 serious damage or downtime. 5 some loss or downtime. 6 negligible.
_ASSET_CATASTROPHIC = re.compile(r"total destruction|permanent loss of production", re.I)
_ASSET_SEVERE = re.compile(r"severe asset loss|significant downtime|appreciable economic", re.I)
_ASSET_MAJOR = re.compile(r"major asset loss|major damage to (?:the )?facility", re.I)
_ASSET_SERIOUS = re.compile(
    r"shutdown|loss of the function|interruption of production|structural damage|collapse|"
    r"equipment damage|damage to (?:the )?facility|rupture|burst|cracking of|element failure|plate pack|warping|buckling",
    re.I,
)
_ASSET_SOME = re.compile(
    r"production loss|reduced [\w -]*production|loss of [\w -]*production|off-spec|"
    r"damage to downstream|overloading|reduced throughput|fouling|reduced duty|reduced cracking|reduced [\w -]*flow",
    re.I,
)
_ASSET_NEGLIGIBLE = re.compile(r"negligible|minimal damage", re.I)

_ALL_TRAINS = re.compile(r"simultaneous occurrence in all trains", re.I)


def _safety(text: str) -> int:
    if _MASS_FATAL.search(text):
        return 1
    if _MANY_FATAL.search(text):
        return 2
    if _FATAL.search(text) or re.search(r"explosion|rupture|burst|ejection|brittle fracture|burnout|failure of the tubes|escalation of the fire", text, re.I):
        return 3
    if _SEVERE_INJURY.search(text):
        return 4
    if _FIRST_AID.search(text) and not _INJURY.search(text.replace("minor injury", "")):
        return 6
    if _INJURY.search(text):
        return 5
    return 6


def _health(text: str) -> int:
    if _MASS_FATAL.search(text):
        return 1
    if _MANY_FATAL.search(text):
        return 2
    if _HEALTH_FATAL.search(text) or _FATAL.search(text):
        return 3
    if re.search(r"serious|severe|high level of medical|hospital", text, re.I):
        return 4
    if re.search(r"mild|moderate|medically manageable", text, re.I):
        return 5
    return 6


def _environment(text: str) -> int:
    if re.search(r"loss of a significant portion|loss of effective ecosystem", text, re.I):
        return 1
    if re.search(r"persistent reduction|disruption of a sensitive", text, re.I):
        return 2
    if _ENV_WIDE.search(text) and _ENV_LASTING.search(text):
        return 3
    if _ENV_LASTING.search(text) or (_ENV_WIDE.search(text) and re.search(r"long[- ]term", text, re.I)):
        return 4
    if _ENV_WIDE.search(text) or re.search(r"long[- ]term degradation", text, re.I):
        return 5
    if _ENV_LOCAL.search(text):
        return 6
    return 5


def _asset(text: str) -> int:
    if _ASSET_CATASTROPHIC.search(text):
        return 1
    if _ASSET_SEVERE.search(text):
        return 2
    if _ASSET_MAJOR.search(text):
        return 3
    if _ASSET_SERIOUS.search(text):
        return 4
    if _ASSET_SOME.search(text):
        return 5
    if _ASSET_NEGLIGIBLE.search(text):
        return 6
    return 5


def severity(cons: dict[str, Any]) -> int:
    """C for one consequence: 1 catastrophic ... 6 incidental."""
    text = " ".join(str(cons.get("text") or "").split())
    cc = str(cons.get("cc") or "Safety").strip().lower()
    if cc in {"asset", "a"}:
        rank = _asset(text)
    elif cc.startswith("env"):
        rank = _environment(text)
    elif _HEALTH.search(text) and not _SEVERE_INJURY.search(text) and not _FATAL.search(text):
        rank = _health(text)
    else:
        rank = _safety(text)
    # All trains failing together is a larger event, but the matrix still needs a stated fatality count for C = 1.
    if _ALL_TRAINS.search(text) and rank <= 3:
        rank = max(2, rank - 1)
    return rank

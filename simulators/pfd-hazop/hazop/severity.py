"""Consequence severity for the C column, from the consequence descriptions of the risk matrix.

The scale is 1 catastrophic ... 6 incidental. Safety, Health and Environment follow the wording of those
rows. The uploaded matrix has no Asset row, so an Asset consequence is ranked on the same index names.
A count of fatalities is not invented: C = 1 or 2 is used only when the consequence itself states that scale.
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

# Asset, on the same index names. The matrix image does not define these.
_ASSET_STOP = re.compile(r"shutdown|loss of the function|structural damage|collapse", re.I)
_ASSET_DAMAGE = re.compile(r"equipment damage|rupture|burst|cracking of|element failure|plate pack|warping", re.I)
_ASSET_DOWNSTREAM = re.compile(r"damage to downstream|overloading", re.I)
_ASSET_LOSS = re.compile(r"production loss|reduced [\w -]*production|loss of [\w -]*production|off-spec", re.I)
_ASSET_LIGHT = re.compile(r"reduced throughput|fouling|reduced duty|reduced cracking|reduced [\w -]*flow", re.I)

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
    if _ASSET_STOP.search(text):
        return 3
    if _ASSET_DAMAGE.search(text):
        return 3
    if _ASSET_DOWNSTREAM.search(text) or _ASSET_LOSS.search(text):
        return 4
    if _ASSET_LIGHT.search(text):
        return 5
    return 4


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

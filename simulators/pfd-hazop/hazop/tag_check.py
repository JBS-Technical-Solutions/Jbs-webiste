"""Check the valve and instrument tags an agent added against the text on the P&ID.

An agent can take a controller for a valve and write FV-20114 where the drawing only shows FIC-20114.
A tag that neither the program nor the drawing text has is kept out of the worksheet and listed for review,
so a real valve that OCR missed is still reported.
"""

from __future__ import annotations

import re
from typing import Any, Iterable

from .tags import find_complete_tags, norm_tag

GROUPS = ("valves", "instruments")


def tags_on_drawing(pages: Iterable[list[dict[str, Any]]]) -> set[str]:
    """Every complete tag in the text of the P&ID pages."""
    found: set[str] = set()
    for items in pages:
        for item in items or []:
            found.update(norm_tag(tag) for tag in find_complete_tags(str(item.get("t") or "")))
    return found


def tags_in(*sources: Any) -> set[str]:
    """Valve and instrument tags of the program draft, which can hold readings that OCR alone does not show."""
    return {norm_tag(item.get("tag")) for source in sources for group in GROUPS for item in (source or {}).get(group) or [] if isinstance(item, dict)}


def _note(tag: str, on_drawing: set[str]) -> str:
    number = tag.split("-", 1)[-1]
    twins = sorted(t for t in on_drawing if t.split("-", 1)[-1] == number)
    seen = f"The drawing shows {' and '.join(twins)} with that number." if twins else "No tag with that number was read on the drawing."
    return f"{tag} was added by the agent but is not in the drawing text, so it is not used in the worksheet. {seen} Check the drawing."


def drop_unread_tags(section: dict[str, Any], known: set[str], on_drawing: set[str]) -> list[str]:
    """Remove tags the drawing does not show from one section, and return a review sentence for each."""
    notes = []
    for group in GROUPS:
        kept = []
        for item in section.get(group) or []:
            tag = norm_tag(item.get("tag")) if isinstance(item, dict) else ""
            # A tag without a number, or one written as a range, cannot be compared.
            if not re.fullmatch(r"[A-Z]{1,6}-\d{3,5}[A-Z]?", tag) or tag in known or tag in on_drawing:
                kept.append(item)
            else:
                notes.append(_note(tag, on_drawing))
        if group in section:
            section[group] = kept
    return notes

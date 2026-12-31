"""Parse an uploaded risk matrix from Excel, JSON, PDF, or image."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Optional

from openpyxl import load_workbook

_TEMPLATES: dict[str, list[Any]] | None = None
_IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".pdf"}

DEFAULT_MATRIX = {
    "source": "default-6x6",
    "likelihood": {
        "1": "Likely",
        "2": "Occasional",
        "3": "Seldom",
        "4": "Unlikely",
        "5": "Remote",
        "6": "Rare",
    },
    "consequence": {
        "1": "Catastrophic",
        "2": "Severe",
        "3": "Major",
        "4": "Moderate",
        "5": "Minor",
        "6": "Incidental",
    },
    "matrix": {
        str(l): {str(c): min(10, l + c - 1) if not (l == 6 and c == 6) else 10 for c in range(1, 7)}
        for l in range(1, 7)
    },
    "action_bands": {
        "1-4": "Short-term interim risk reduction required.",
        "5": "Additional long-term risk reduction required.",
        "6": "Tolerable if safeguards are confirmed.",
        "7-10": "Manage risk. Further reduction at team discretion.",
    },
}


def _as_int(value: object) -> Optional[int]:
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return int(value)
    m = re.search(r"-?\d+", str(value))
    return int(m.group()) if m else None


def load_matrix_json(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    data.setdefault("source", path.name)
    return data


def load_matrix_xlsx(path: Path) -> dict[str, Any]:
    wb = load_workbook(path, data_only=True)
    ws = wb[wb.sheetnames[0]]
    grid: list[list[Any]] = [[c for c in row] for row in ws.iter_rows(values_only=True)]
    wb.close()
    # Find a numeric block: header likelihood numbers, first column consequence numbers.
    header_row = None
    l_cols: list[tuple[int, int]] = []
    for r_i, row in enumerate(grid[:12]):
        nums = [(c_i, _as_int(v)) for c_i, v in enumerate(row) if _as_int(v) is not None]
        ints = [(c, n) for c, n in nums if n is not None and 1 <= n <= 8]
        if len(ints) >= 3:
            header_row = r_i
            l_cols = ints
            break
    if header_row is None:
        raise ValueError("Could not find likelihood numbers in the risk matrix workbook.")
    matrix: dict[str, dict[str, int]] = {str(l): {} for _, l in l_cols}
    consequences: dict[str, str] = {}
    for row in grid[header_row + 1 :]:
        c = _as_int(row[0] if row else None)
        if c is None:
            # sometimes C is in column 1 and label in 0
            c = _as_int(row[1] if len(row) > 1 else None)
            if c is None:
                continue
        consequences[str(c)] = str(row[0] or c)
        for col, l in l_cols:
            if col < len(row):
                risk = _as_int(row[col])
                if risk is not None:
                    matrix[str(l)][str(c)] = risk
    likelihood = {str(l): str(l) for _, l in l_cols}
    return {
        "source": path.name,
        "likelihood": likelihood,
        "consequence": consequences,
        "matrix": matrix,
        "action_bands": DEFAULT_MATRIX["action_bands"],
    }


def load_risk_matrix(path: Path, fallback_json: Path | None = None) -> dict[str, Any]:
    suffix = path.suffix.lower()
    if suffix == ".json":
        return load_matrix_json(path)
    if suffix in {".xlsx", ".xlsm"}:
        return load_matrix_xlsx(path)
    if suffix in _IMAGE_SUFFIXES:
        pictured = read_matrix_image(path)
        if pictured is not None:
            return pictured
        if fallback_json and fallback_json.exists():
            data = load_matrix_json(fallback_json)
            data["source"] = path.name
            data["note"] = "The uploaded risk matrix picture could not be read. Ranking uses the project 6x6 matrix."
            return data
    data = dict(DEFAULT_MATRIX)
    data["source"] = path.name
    data["note"] = "Uploaded matrix image/PDF stored; ranking uses the default 6x6 until an Excel matrix is provided."
    return data


def read_matrix_image(path: Path) -> dict[str, Any] | None:
    """Read the risk numbers and the C/L indices from an uploaded matrix picture."""
    gray = _gray_page(path)
    if gray is None:
        return None
    found = _risk_grid(gray)
    if found is None:
        return None
    rows, cols, values = found
    likelihoods = _axis_labels(gray, rows, cols, side="left")
    consequences = _axis_labels(gray, rows, cols, side="below")
    if likelihoods is None:
        likelihoods = _axis_labels(gray, rows, cols, side="right")
    if consequences is None:
        consequences = _axis_labels(gray, rows, cols, side="above")
    if likelihoods is None or consequences is None:
        likelihoods, consequences = _axes_from_layout(values)
    if likelihoods is None or consequences is None:
        return None
    matrix: dict[str, dict[str, int]] = {str(level): {} for level in likelihoods}
    for r, level in enumerate(likelihoods):
        for c, severity in enumerate(consequences):
            matrix[str(level)][str(severity)] = int(values[r][c])
    if any(len(row) != len(consequences) for row in matrix.values()):
        return None
    return {
        "source": path.name,
        "read_from": "image",
        "likelihood": {str(level): str(level) for level in likelihoods},
        "consequence": {str(level): str(level) for level in consequences},
        "matrix": matrix,
        "action_bands": DEFAULT_MATRIX["action_bands"],
        "note": "Risk ranking read from the uploaded risk matrix.",
    }


def _gray_page(path: Path):
    import numpy as np
    from PIL import Image

    if path.suffix.lower() == ".pdf":
        import pymupdf

        doc = pymupdf.open(path)
        try:
            if doc.page_count < 1:
                return None
            pix = doc[0].get_pixmap(matrix=pymupdf.Matrix(2, 2), alpha=False, colorspace=pymupdf.csGRAY)
            return np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width).copy()
        finally:
            doc.close()
    with Image.open(path) as image:
        return np.array(image.convert("L"))


def _templates() -> dict[str, list[Any]]:
    global _TEMPLATES
    if _TEMPLATES is None:
        import numpy as np

        raw = json.loads(Path(__file__).with_name("digit_templates.json").read_text(encoding="utf-8"))
        packed: dict[str, list[Any]] = {}
        for digit, items in raw.items():
            glyphs = []
            for hexed in items:
                bits = bin(int(hexed, 16))[2:].zfill(24 * 32)
                glyphs.append(np.array([1 if bit == "1" else 0 for bit in bits], dtype=np.uint8).reshape(32, 24))
            packed[digit] = glyphs
        _TEMPLATES = packed
    return _TEMPLATES


def _glyph(mask):
    import numpy as np
    from PIL import Image

    ys, xs = np.where(mask)
    if len(xs) < 4:
        return None
    cropped = mask[ys.min() : ys.max() + 1, xs.min() : xs.max() + 1]
    image = Image.fromarray(np.where(cropped, 0, 255).astype(np.uint8)).resize((24, 32), Image.Resampling.BILINEAR)
    return (np.array(image) < 128).astype(np.uint8)


def _classify(mask) -> tuple[str, float] | None:
    import numpy as np

    glyph = _glyph(mask)
    if glyph is None:
        return None
    best = None
    for digit, templates in _templates().items():
        score = min(float(np.mean(template != glyph)) for template in templates)
        if best is None or score < best[1]:
            best = (digit, score)
    return best


def _trim_ink(mask):
    while mask.shape[0] > 6 and float(mask[0].mean()) > 0.55:
        mask = mask[1:]
    while mask.shape[0] > 6 and float(mask[-1].mean()) > 0.55:
        mask = mask[:-1]
    while mask.shape[1] > 6 and float(mask[:, 0].mean()) > 0.55:
        mask = mask[:, 1:]
    while mask.shape[1] > 6 and float(mask[:, -1].mean()) > 0.55:
        mask = mask[:, :-1]
    return mask


def _read_number(cell, ink_limit: float = 0.34, max_score: float = 0.32) -> int | None:
    import numpy as np

    if cell is None or cell.size == 0:
        return None
    ink = _trim_ink(cell < 140)
    if ink.size == 0 or float(ink.mean()) > ink_limit:
        return None
    active = ink.mean(axis=0) > 0.06
    groups: list[tuple[int, int]] = []
    start = None
    for index, flag in enumerate([*active.tolist(), False]):
        if flag and start is None:
            start = index
        elif not flag and start is not None:
            if index - start >= 2:
                groups.append((start, index))
            start = None
    if not 1 <= len(groups) <= 2:
        return None
    digits: list[str] = []
    for left, right in groups:
        piece = ink[:, left:right]
        classified = _classify(piece)
        if classified is None:
            return None
        digit, score = classified
        ys, xs = np.where(piece)
        if len(xs) and (xs.max() - xs.min() + 1) / max(1, ys.max() - ys.min() + 1) <= 0.42:
            digit = "1"
        elif score > max_score:
            return None
        digits.append(digit)
    value = int("".join(digits))
    return value if 1 <= value <= 25 else None


def _line_positions(dark, axis: int, fraction: float) -> list[int]:
    import numpy as np

    score = dark.mean(axis=axis)
    hits = np.where(score > fraction)[0]
    groups: list[list[int]] = []
    for value in hits:
        if not groups or int(value) - groups[-1][-1] > 4:
            groups.append([int(value)])
        else:
            groups[-1].append(int(value))
    return [int(round(sum(group) / len(group))) for group in groups]


def _even_sequences(candidates: list[int], count: int) -> list[list[int]]:
    found: list[list[int]] = []
    for start_i, start in enumerate(candidates):
        for nxt in candidates[start_i + 1 :]:
            step = nxt - start
            if step < 12:
                continue
            sequence = [start, nxt]
            ok = True
            for step_i in range(2, count):
                want = start + step_i * step
                hit = min(candidates, key=lambda item: abs(item - want))
                if abs(hit - want) > max(6, step * 0.18) or hit <= sequence[-1]:
                    ok = False
                    break
                sequence.append(hit)
            if ok and sequence not in found:
                found.append(sequence)
    return found


def _close_edge(lines: list[int], edge: int) -> list[int]:
    """A grid drawn up to the picture edge may have no line on that edge."""
    if len(lines) < 2 or edge - lines[-1] < 12:
        return lines
    step = lines[-1] - lines[-2]
    if step > 0 and abs((edge - lines[-1]) - step) <= step * 0.28:
        return [*lines, edge]
    return lines


def _risk_grid(gray) -> tuple[list[int], list[int], list[list[int]]] | None:
    dark = gray < 110
    horizontal = _line_positions(dark, 1, 0.28)
    best = None
    for count in (7, 6):
        for rows in _even_sequences(horizontal, count):
            band = dark[rows[0] : rows[-1], :]
            if band.size == 0:
                continue
            vertical = _line_positions(band, 0, 0.28)
            vertical = _close_edge(vertical, gray.shape[1] - 1)
            for cols in _even_sequences(vertical, count):
                values: list[list[int]] = []
                complete = True
                for r in range(count - 1):
                    row: list[int] = []
                    top, bottom = rows[r] + 2, rows[r + 1] - 2
                    for c in range(count - 1):
                        number = _read_number(gray[top:bottom, cols[c] + 2 : cols[c + 1] - 2])
                        if number is None or number > 15:
                            complete = False
                            break
                        row.append(number)
                    if not complete:
                        break
                    values.append(row)
                if not complete:
                    continue
                area = (cols[-1] - cols[0]) * (rows[-1] - rows[0])
                key = (count, area)
                if best is None or key > best[0]:
                    best = (key, rows, cols, values)
        if best is not None and best[0][0] == count:
            break
    if best is None:
        return None
    return best[1], best[2], best[3]


def _axis_labels(gray, rows: list[int], cols: list[int], side: str) -> list[int] | None:
    size = len(rows) - 1
    labels: list[int] = []
    if side in {"left", "right"}:
        for r in range(size):
            band = gray[rows[r] + 2 : rows[r + 1] - 2, :]
            strip = band[:, : cols[0]] if side == "left" else band[:, cols[-1] + 1 :]
            number = _label_in_strip(strip)
            if number is None:
                return None
            labels.append(number)
    else:
        height = rows[-1] - rows[0]
        if side == "below":
            top = rows[-1] + 2
            bottom = min(gray.shape[0], rows[-1] + max(18, height // size))
            region_rows = _label_row_bounds(gray, top, min(gray.shape[0], rows[-1] + height // 2))
        else:
            bottom = rows[0] - 2
            top = max(0, rows[0] - max(18, height // size))
            region_rows = _label_row_bounds(gray, max(0, rows[0] - height // 2), bottom)
        if region_rows is None:
            region_rows = (top, bottom)
        for c in range(size):
            cell = gray[region_rows[0] : region_rows[1], cols[c] + 2 : cols[c + 1] - 2]
            number = _read_number(cell, max_score=0.36)
            if number is None or not 1 <= number <= 8:
                return None
            labels.append(number)
    if sorted(labels) != list(range(1, size + 1)):
        return None
    return labels


def _label_in_strip(strip) -> int | None:
    if strip.size == 0:
        return None
    ink = strip < 140
    active = ink.mean(axis=0) > 0.04
    groups: list[tuple[int, int]] = []
    start = None
    for index, flag in enumerate([*active.tolist(), False]):
        if flag and start is None:
            start = index
        elif not flag and start is not None:
            if index - start >= 2:
                groups.append((start, index))
            start = None
    found: list[tuple[int, int]] = []
    for left, right in groups:
        if right - left > max(8, strip.shape[0]):
            continue
        number = _read_number(strip[:, max(0, left - 2) : min(strip.shape[1], right + 2)], max_score=0.36)
        if number is not None and 1 <= number <= 8:
            found.append((left, number))
    if not found:
        return None
    # The index sits in its own narrow cell. Prefer the candidate nearest the grid.
    return found[-1][1] if strip.shape[1] else None


def _label_row_bounds(gray, top: int, bottom: int) -> tuple[int, int] | None:
    if bottom - top < 8:
        return None
    dark = gray[top:bottom] < 110
    lines = _line_positions(dark, 1, 0.35)
    bounds = [0, *lines, bottom - top]
    best = None
    for index in range(len(bounds) - 1):
        gap_top, gap_bottom = bounds[index] + 1, bounds[index + 1] - 1
        if gap_bottom - gap_top < 8:
            continue
        # Prefer the gap that actually contains a short dark mark, i.e. a digit.
        ink = float((gray[top + gap_top : top + gap_bottom] < 140).mean())
        if 0.002 < ink < 0.25 and (best is None or gap_bottom - gap_top > best[1] - best[0]):
            best = (top + gap_top, top + gap_bottom)
    return best


def _axes_from_layout(values: list[list[int]]) -> tuple[list[int] | None, list[int] | None]:
    """Use the printed layout when the index digits cannot be read.

    On this matrix the top row runs from the mildest consequence to the left and
    likelihood increases downward, so row 1 is L=1 and the left column is the
    highest consequence index.
    """
    size = len(values)
    if size < 5 or any(len(row) != size for row in values):
        return None, None
    top = values[0]
    left = [row[0] for row in values]
    if top != sorted(top, reverse=True) or left != sorted(left):
        return None, None
    return list(range(1, size + 1)), list(range(size, 0, -1))


def lookup_risk(matrix: dict[str, Any], consequence: int | None, likelihood: int | None) -> Optional[int]:
    if consequence is None or likelihood is None:
        return None
    cell = ((matrix.get("matrix") or {}).get(str(int(likelihood))) or {}).get(str(int(consequence)))
    return int(cell) if cell is not None else None


def action_for_risk(matrix: dict[str, Any], risk: int | None) -> str:
    if risk is None:
        return ""
    bands = matrix.get("action_bands") or {}
    if risk <= 4:
        return str(bands.get("1-4") or "")
    if risk == 5:
        return str(bands.get("5") or "")
    if risk == 6:
        return str(bands.get("6") or "")
    return str(bands.get("7-10") or "")


def risk_band_label(risk: int | None) -> str:
    if risk is None:
        return ""
    if risk <= 4:
        return "H"
    if risk == 5:
        return "M"
    if risk == 6:
        return "M"
    return "L"

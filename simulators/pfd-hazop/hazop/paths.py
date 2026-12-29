"""Trace PFD inlet-to-outlet process paths and match them on the P&ID."""

from __future__ import annotations

import math
import re
from collections import defaultdict, deque
from pathlib import Path
from typing import Any

from .drawing_marks import add_drawing_marks
from .tags import (
    dominant_loop_length,
    find_complete_tags,
    is_complete_loop_tag,
    keep_drawing_tag,
    stitch_positional_items,
    tag_area,
    tag_prefix,
)

LEGEND_TAG = re.compile(r"^([A-Z]{1,3})-(\d{3,5})(?:[A-Z](?:/[A-Z])*)?$")
DIAMOND = re.compile(r"^\d{3,4}$")

OUTLET_WORDS = ("TO ",)
INLET_HINTS = ("FEED", "OSBL", "FROM ")


def _base(tag: str) -> str:
    m = re.match(r"^([A-Z]{1,3}-\d{3,5})", str(tag or "").upper())
    return m.group(1) if m else str(tag or "").upper()


def _black(color: Any) -> bool:
    return color in ((0.0, 0.0, 0.0), None) or (
        isinstance(color, (tuple, list)) and len(color) >= 3 and max(color[:3]) < 0.15
    )


def _solid(dashes: Any) -> bool:
    return str(dashes or "") in ("[] 0", "", "None")


class _Net:
    def __init__(self) -> None:
        self.pts: list[tuple[float, float]] = []
        self.adj: dict[int, set[int]] = defaultdict(set)
        self.edge_kind: dict[tuple[int, int], str] = {}
        self.edge_width: dict[tuple[int, int], float] = {}

    def snap(self, x: float, y: float, tol: float = 3.0) -> int:
        for i, (px, py) in enumerate(self.pts):
            if abs(px - x) <= tol and abs(py - y) <= tol:
                return i
        self.pts.append((x, y))
        return len(self.pts) - 1

    def link(self, i: int, j: int, kind: str = "line", width: float = 0.0) -> None:
        if i == j:
            return
        self.adj[i].add(j)
        self.adj[j].add(i)
        key = (min(i, j), max(i, j))
        prev = self.edge_kind.get(key)
        if prev is None or (prev == "gap" and kind == "line"):
            self.edge_kind[key] = kind
        if width:
            self.edge_width[key] = max(self.edge_width.get(key, 0.0), width)

    def nearest_on_edge(self, x: float, y: float) -> tuple[float, int, int] | None:
        best = None
        for i, (px, py) in enumerate(self.pts):
            for j in self.adj[i]:
                if j < i:
                    continue
                qx, qy = self.pts[j]
                vx, vy = qx - px, qy - py
                L2 = vx * vx + vy * vy
                if L2 <= 0:
                    continue
                t = max(0.0, min(1.0, ((x - px) * vx + (y - py) * vy) / L2))
                dd = math.hypot(px + t * vx - x, py + t * vy - y)
                if best is None or dd < best[0]:
                    best = (dd, i, j)
        return best


def _legend(words: list[tuple]) -> dict[str, dict[str, Any]]:
    """Equipment names printed across the top of the sheet."""
    legend: dict[str, dict[str, Any]] = {}
    top_tags = [w for w in words if w[1] < 130 and LEGEND_TAG.fullmatch(str(w[4]))]
    for w in top_tags:
        base = _base(w[4])
        cx = (w[0] + w[2]) / 2
        names = []
        for o in words:
            if o is w:
                continue
            ox = (o[0] + o[2]) / 2
            if abs(ox - cx) < 55 and w[1] + 8 < o[1] < w[1] + 70:
                if LEGEND_TAG.fullmatch(str(o[4])):
                    continue
                names.append(o)
        names.sort(key=lambda o: (o[1], o[0]))
        name = " ".join(o[4] for o in names)
        legend[base] = {"tag": w[4], "name": " ".join(name.split()), "x": cx, "y": w[1]}
    return legend


def _equipment_boxes(page: Any, words: list[tuple], drawings: list[dict]) -> list[dict[str, Any]]:
    legend = _legend(words)
    ink = []
    for d in drawings:
        r = d["rect"]
        if r.y0 < 170 or r.y1 > page.rect.height * 0.78:
            continue
        if not _black(d.get("color")):
            continue
        if not _solid(d.get("dashes")):
            continue
        width = d.get("width") or 0
        if width >= 0.85 and max(r.width, r.height) > 12 and min(r.width, r.height) < 2.2:
            continue
        if abs(r.width - 36) < 6 and abs(r.height - 36) < 6:
            continue
        if r.width > 230 or r.height > 340:
            continue
        ink.append(r)

    equips: list[dict[str, Any]] = []
    for base, meta in legend.items():
        for w in words:
            t = str(w[4])
            if not (170 < w[1] < page.rect.height * 0.78):
                continue
            if not (t == base or re.fullmatch(re.escape(base) + r"[A-Z]", t)):
                continue
            prev = [o for o in words if abs(o[1] - w[1]) < 4 and 0 <= w[0] - o[2] < 16]
            if any(str(o[4]).upper().strip(".") in {"TO", "FROM"} for o in prev):
                continue
            seed = [
                r
                for r in ink
                if r.x1 >= w[0] - 10 and r.x0 <= w[2] + 10 and r.y1 >= w[1] - 10 and r.y0 <= w[3] + 30
            ]
            if not seed:
                continue
            x0 = min(r.x0 for r in seed)
            y0 = min(r.y0 for r in seed)
            x1 = max(r.x1 for r in seed)
            y1 = max(r.y1 for r in seed)
            used = {id(r) for r in seed}
            changed = True
            while changed:
                changed = False
                for r in ink:
                    if id(r) in used:
                        continue
                    if r.x0 <= x1 + 5 and r.x1 >= x0 - 5 and r.y0 <= y1 + 5 and r.y1 >= y0 - 5:
                        nx0, ny0 = min(x0, r.x0), min(y0, r.y0)
                        nx1, ny1 = max(x1, r.x1), max(y1, r.y1)
                        if nx1 - nx0 < 210 and ny1 - ny0 < 310:
                            x0, y0, x1, y1 = nx0, ny0, nx1, ny1
                            used.add(id(r))
                            changed = True
            if x1 - x0 < 8 or y1 - y0 < 8:
                continue
            box = (x0, y0, x1, y1)
            overlap = False
            for e in equips:
                if e["base"] != base:
                    continue
                b = e["box"]
                ix = max(0, min(x1, b[2]) - max(x0, b[0]))
                iy = max(0, min(y1, b[3]) - max(y0, b[1]))
                inter = ix * iy
                small = min((x1 - x0) * (y1 - y0), (b[2] - b[0]) * (b[3] - b[1]))
                if small and inter / small > 0.3:
                    overlap = True
                    break
            if overlap:
                continue
            equips.append({"tag": t, "base": base, "box": box, "name": meta["name"]})
    return equips


def side_guess(r: Any, width: float) -> str:
    if r.x0 < width * 0.22:
        return "left"
    if r.x0 > width * 0.68:
        return "right"
    return "mid"


def _connectors(page: Any, words: list[tuple], drawings: list[dict]) -> list[dict[str, Any]]:
    width = page.rect.width
    found = []
    for d in drawings:
        r = d["rect"]
        if not (45 < r.width < 110 and 8 < r.height < 22):
            continue
        if len(d["items"]) < 4:
            continue
        if r.y0 < 160 or r.y1 > page.rect.height * 0.8:
            continue
        # label text around the connector
        bits = []
        for w in words:
            cx, cy = (w[0] + w[2]) / 2, (w[1] + w[3]) / 2
            left_pad = 90 if side_guess(r, width) == "right" else 6
            if r.x0 - left_pad <= cx <= r.x1 + 30 and r.y0 - 10 <= cy <= r.y1 + 16:
                bits.append(w)
        bits.sort(key=lambda o: (round(o[1] / 5), o[0]))
        label = " ".join(str(o[4]) for o in bits)
        up = " " + label.upper() + " "
        if "SIGNAL" in up or " USER" in up:
            continue
        side = side_guess(r, width)
        if side == "mid":
            continue
        if re.search(r"\bTO\b", up):
            direction = "out"
        elif re.search(r"\bFROM\b", up) or "FEED" in up or "OSBL" in up or "SUPPLY" in up:
            direction = "in"
        else:
            direction = "in" if side == "left" else "out"
        found.append(
            {
                "label": label,
                "side": side,
                "direction": direction,
                "box": (r.x0, r.y0, r.x1, r.y1),
                "x": (r.x0 + r.x1) / 2,
                "y": (r.y0 + r.y1) / 2,
            }
        )
    found.sort(key=lambda c: (0 if c["side"] == "left" else 1, c["y"]))
    return found


def _arrowheads(drawings):
    arrows = []
    for d in drawings:
        r = d["rect"]
        if d.get("fill") != (0.0, 0.0, 0.0):
            continue
        if not (2 < r.width < 16 and 2 < r.height < 16):
            continue
        pts = []
        for it in d["items"]:
            if it[0] != "l":
                continue
            for p in (it[1], it[2]):
                pt = (p.x, p.y)
                if all(abs(pt[0]-q[0]) + abs(pt[1]-q[1]) > 0.6 for q in pts):
                    pts.append(pt)
        if len(pts) != 3:
            continue
        # tip is the vertex with the largest sum of distances? The tip is the vertex opposite the base.
        # Base is the shortest edge of a typical arrow.
        edges = []
        for i in range(3):
            a = pts[i]
            b = pts[(i + 1) % 3]
            c = pts[(i + 2) % 3]
            edges.append((math.hypot(a[0]-b[0], a[1]-b[1]), c, ((a[0]+b[0])/2, (a[1]+b[1])/2)))
        edges.sort(key=lambda e: e[0])
        tip = edges[0][1]
        base = edges[0][2]
        arrows.append((tip, base))
    return arrows


_FORCE_OCR = False


def set_force_ocr(enabled: bool) -> None:
    global _FORCE_OCR
    _FORCE_OCR = bool(enabled)


def _page_words(page):
    if not _FORCE_OCR:
        return page.get_text("words")
    import numpy as np
    import pymupdf
    from rapidocr_onnxruntime import RapidOCR

    ocr = RapidOCR()
    scale = 2.0
    pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
    img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
    result, _ = ocr(img)
    words = []
    for item in result or []:
        if not item or len(item) < 2:
            continue
        box, text = item[0], str(item[1])
        xs = [p[0] / scale for p in box]
        ys = [p[1] / scale for p in box]
        x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
        parts = text.split()
        if len(parts) <= 1:
            words.append((x0, y0, x1, y1, text, 0, 0, 0))
            continue
        span = (x1 - x0) / len(parts)
        for i, part in enumerate(parts):
            words.append((x0 + i * span, y0, x0 + (i + 1) * span, y1, part, 0, 0, i))
    return words


def _pfd_network(page):
    ds = page.get_drawings()
    words = _page_words(page)
    net = _Net()
    segs = []
    for d in ds:
        if not _black(d.get("color")) or not _solid(d.get("dashes")):
            continue
        wdt = d.get("width") or 0
        if wdt < 0.85 or wdt > 3.2:
            continue
        for it in d["items"]:
            if it[0] != "l":
                continue
            a, b = it[1], it[2]
            dx, dy = abs(a.x-b.x), abs(b.y-a.y)
            if dx > 2 and dy > 2:
                continue
            if dx + dy < 3:
                continue
            if min(a.y, b.y) < 175 or max(a.y, b.y) > 1235:
                continue
            if min(a.x, b.x) < 140 or max(a.x, b.x) > 1930:
                continue
            if dy <= 2:
                segs.append(("h", min(a.x, b.x), max(a.x, b.x), (a.y+b.y)/2, wdt))
            else:
                segs.append(("v", min(a.y, b.y), max(a.y, b.y), (a.x+b.x)/2, wdt))
    for kind, a0, a1, c, wdt in segs:
        cuts = [a0, a1]
        for k2, b0, b1, c2, _w2 in segs:
            if k2 == kind:
                continue
            # A crossing is a junction only when one line ends on the other.
            # Lines that simply cross stay separate.
            if kind == "h" and a0 - 3 <= c2 <= a1 + 3 and b0 - 3 <= c <= b1 + 3:
                h_end = abs(c2 - a0) <= 3 or abs(c2 - a1) <= 3
                v_end = abs(c - b0) <= 3 or abs(c - b1) <= 3
                if h_end or v_end:
                    cuts.append(c2)
            if kind == "v" and a0 - 3 <= c2 <= a1 + 3 and b0 - 3 <= c <= b1 + 3:
                v_end = abs(c2 - a0) <= 3 or abs(c2 - a1) <= 3
                h_end = abs(c - b0) <= 3 or abs(c - b1) <= 3
                if h_end or v_end:
                    cuts.append(c2)
        cuts = sorted(cuts)
        ids = [net.snap(x, c) if kind == "h" else net.snap(c, x) for x in cuts]
        for u, v in zip(ids, ids[1:]):
            net.link(u, v, "line", wdt)
    # small gaps across valves and symbols
    ends = [i for i in range(len(net.pts)) if len(net.adj[i]) <= 1]
    for i in ends:
        xi, yi = net.pts[i]
        best = None
        for j in ends:
            if j == i:
                continue
            xj, yj = net.pts[j]
            if abs(yi - yj) <= 3 and 1 < abs(xi - xj) <= 36:
                dd = abs(xi - xj)
            elif abs(xi - xj) <= 3 and 1 < abs(yi - yj) <= 36:
                dd = abs(yi - yj)
            else:
                continue
            if best is None or dd < best[0]:
                best = (dd, j)
        if best:
            net.link(i, best[1], "gap", _point_width(net, i))
    equips = _equipment_boxes(page, words, ds)
    for e in equips:
        _bridge_equipment(net, e, ds)
    return net, equips, ds, words


def _edge_directions(net: _Net, drawings: list[dict]) -> dict[tuple[int, int], tuple[int, int]]:
    """Directed process-line edges implied by arrowheads."""
    edge_dir: dict[tuple[int, int], tuple[int, int]] = {}
    for tip, base in _arrowheads(drawings):
        mx, my = (tip[0] + base[0]) / 2, (tip[1] + base[1]) / 2
        hit = net.nearest_on_edge(mx, my)
        if not hit or hit[0] > 5:
            continue
        _, i, j = hit
        key = (min(i, j), max(i, j))
        if str(net.edge_kind.get(key, "")).startswith("eq:"):
            continue
        ax, ay = net.pts[i]
        bx, by = net.pts[j]
        vx, vy = tip[0] - base[0], tip[1] - base[1]
        ex, ey = bx - ax, by - ay
        # Arrow must be roughly aligned with the edge.
        el = math.hypot(ex, ey) or 1
        al = math.hypot(vx, vy) or 1
        if abs(ex * vx + ey * vy) / (el * al) < 0.7:
            continue
        edge_dir[key] = (i, j) if ex * vx + ey * vy >= 0 else (j, i)
    return edge_dir


def _attach_connector(net: _Net, c: dict[str, Any]) -> int | None:
    x0, y0, x1, y1 = c["box"]
    # The process line meets the inner face of the off-page connector.
    face_x = x1 if c["side"] == "left" else x0
    best = None
    for i, (px, py) in enumerate(net.pts):
        for j in net.adj[i]:
            if j < i:
                continue
            key = (i, j)
            if str(net.edge_kind.get(key, "")).startswith("eq:"):
                continue
            qx, qy = net.pts[j]
            if abs(py - qy) > 2:
                continue
            if abs((py + qy) / 2 - c["y"]) > 8:
                continue
            lo, hi = min(px, qx), max(px, qx)
            if hi < x0 - 20 or lo > x1 + 20:
                continue
            # nearest endpoint of this horizontal edge to the inner face
            for k in (i, j):
                dd = abs(net.pts[k][0] - face_x) + abs(net.pts[k][1] - c["y"])
                if best is None or dd < best[0]:
                    best = (dd, k)
    if best is None:
        return None
    return best[1]


def _diamonds(words: list[tuple], net: _Net) -> list[dict[str, Any]]:
    out = []
    for w in words:
        t = str(w[4])
        if not DIAMOND.fullmatch(t):
            continue
        if not (175 < w[1] < 1235):
            continue
        cx, cy = (w[0] + w[2]) / 2, (w[1] + w[3]) / 2
        hit = net.nearest_on_edge(cx, cy)
        if not hit or hit[0] > 16:
            continue
        out.append({"id": t, "x": cx, "y": cy, "edge": (hit[1], hit[2])})
    return out


def _allowed(net: _Net, dirs: dict, u: int, v: int) -> bool:
    key = (min(u, v), max(u, v))
    d = dirs.get(key)
    if d is None:
        return True
    return d == (u, v)


def _walk_path(net: _Net, dirs: dict, start: int, outlets: dict[int, dict], equips: list[dict]) -> dict[str, Any]:
    """Follow the main downstream process path from an inlet."""
    # Downstream reachability to an outlet, used to prefer the continuation that leaves the sheet.
    def outlet_score(u: int, blocked: set[int]) -> tuple[int, float]:
        seen = {u}
        q = deque([u])
        best = 0.0
        found = 0
        dist = {u: 0.0}
        while q:
            a = q.popleft()
            if a in outlets and a != start:
                found += 1
                best = max(best, 1.0 / (1.0 + dist[a] / 400.0))
            for b in net.adj[a]:
                if b in seen or b in blocked:
                    continue
                if not _allowed(net, dirs, a, b):
                    continue
                seen.add(b)
                pa, pb = net.pts[a], net.pts[b]
                dist[b] = dist[a] + math.hypot(pa[0] - pb[0], pa[1] - pb[1])
                q.append(b)
        return found, best

    path = [start]
    visited = {start}
    u = start
    prev = None
    branches = []
    while True:
        options = []
        for v in net.adj[u]:
            if v in visited:
                continue
            if not _allowed(net, dirs, u, v):
                continue
            key = (min(u, v), max(u, v))
            kind = net.edge_kind.get(key, "line")
            width = net.edge_width.get(key, 0.0)
            options.append((v, kind, width))
        if not options:
            break
        incoming_w = 0.0
        if prev is not None:
            incoming_w = net.edge_width.get((min(prev, u), max(prev, u)), 0.0)
        scored = []
        for v, kind, width in options:
            found, score = outlet_score(v, visited)
            same = 1 if incoming_w and abs(width - incoming_w) < 0.4 else 0
            # Prefer continuing in the same direction.
            straight = 0.0
            if prev is not None:
                px, py = net.pts[prev]
                ux, uy = net.pts[u]
                vx, vy = net.pts[v]
                ax, ay = ux - px, uy - py
                bx, by = vx - ux, vy - uy
                la, lb = math.hypot(ax, ay), math.hypot(bx, by)
                if la and lb:
                    straight = (ax * bx + ay * by) / (la * lb)
            length = math.hypot(net.pts[u][0] - net.pts[v][0], net.pts[u][1] - net.pts[v][1])
            # Tiny valve strokes should not win over the continuing process line.
            stub = 0 if length < 8 and kind == "line" else 1
            scored.append(((found > 0, same, stub, straight, score), v))
        scored.sort(reverse=True)
        if not scored[0][0][0] and u != start:
            # no outlet ahead; stop unless this is the only way
            pass
        choice = scored[0][1]
        for _s, other in scored[1:]:
            branches.append((u, other))
        prev, u = u, choice
        path.append(u)
        visited.add(u)
        if u in outlets:
            break
        if len(path) > 2000:
            break
    return {"nodes": path, "branches": branches}


def _pfd_valves(drawings: list[dict]) -> list[dict[str, Any]]:
    valves = []
    for d in drawings:
        r = d["rect"]
        if r.y0 < 175 or r.y1 > 1235:
            continue
        w, h = r.width, r.height
        long, short = max(w, h), min(w, h)
        if not (8 < long < 22 and 5 < short < 14):
            continue
        if d.get("fill") != (1.0, 1.0, 1.0):
            continue
        if len(d["items"]) < 4:
            continue
        valves.append({"x": (r.x0 + r.x1) / 2, "y": (r.y0 + r.y1) / 2, "box": (r.x0, r.y0, r.x1, r.y1)})
    return valves


def _dist_point_seg(px, py, ax, ay, bx, by) -> float:
    vx, vy = bx - ax, by - ay
    L2 = vx * vx + vy * vy
    if L2 <= 0:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * vx + (py - ay) * vy) / L2))
    return math.hypot(ax + t * vx - px, ay + t * vy - py)


def _inline_equipment(net: _Net, path: list[int], equips: list[dict]) -> list[tuple[int, dict]]:
    """Equipment whose symbol sits on the traced path, in path order."""
    hits: list[tuple[int, dict]] = []
    seen: set[str] = set()
    for idx, (a, b) in enumerate(zip(path, path[1:])):
        key = (min(a, b), max(a, b))
        kind = net.edge_kind.get(key, "")
        ax, ay = net.pts[a]
        bx, by = net.pts[b]
        for e in equips:
            x0, y0, x1, y1 = e["box"]
            on = kind == "eq:" + e["tag"]
            if not on:
                # sample the edge
                for t in (0.0, 0.25, 0.5, 0.75, 1.0):
                    x = ax + (bx - ax) * t
                    y = ay + (by - ay) * t
                    if x0 - 4 <= x <= x1 + 4 and y0 - 4 <= y <= y1 + 4:
                        on = True
                        break
            if not on:
                continue
            marker = f"{e['tag']}@{idx}"
            if hits and hits[-1][1]["tag"] == e["tag"]:
                continue
            hits.append((idx, e))
            seen.add(marker)
    return hits


def trace_pfd_nodes(pdf_path: str | Path, force_ocr: bool = False) -> dict[str, Any]:
    import pymupdf

    set_force_ocr(force_ocr)
    doc = pymupdf.open(pdf_path)
    all_nodes: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    all_equips: list[dict[str, Any]] = []
    legend_all: dict[str, dict[str, Any]] = {}
    header: dict[str, dict[str, str]] = {}
    for page_no, page in enumerate(doc, start=1):
        found = _trace_page(page, page_no)
        all_nodes.extend(found["nodes"])
        skipped.extend(found["skipped"])
        all_equips.extend(found["equipment"])
        legend_all.update(found["legend"])
        header.update(found["header"])
    doc.close()
    # Drop later pages' duplicate inlets that repeat an earlier path.
    kept: list[dict[str, Any]] = []
    for node in all_nodes:
        sig = tuple(node["equipment_bases"])
        if sig and any(tuple(prev["equipment_bases"]) == sig for prev in kept):
            skipped.append({"feed": node["feed"]["label"], "side": node["feed"]["side"], "reason": "same equipment path as an earlier inlet"})
            continue
        kept.append(node)
    return {"nodes": kept, "skipped": skipped, "equipment": all_equips, "legend": legend_all, "header": header}


def _trace_page(page: Any, page_no: int) -> dict[str, Any]:
    net, equips, ds, words = _pfd_network(page)
    dirs = _edge_directions(net, ds)
    connectors = _connectors(page, words, ds)
    diamonds = _diamonds(words, net)
    valves = _pfd_valves(ds)
    legend = _legend(words)
    outlets: dict[int, dict] = {}
    for c in connectors:
        c["node"] = _attach_connector(net, c)
        if c["direction"] == "out" and c["node"] is not None:
            outlets[c["node"]] = c

    # Re-route equipment interiors with equipment-list fluid pairs when geometry is ambiguous.
    edge_diamonds: dict[tuple[int, int], list[str]] = defaultdict(list)
    for dmd in diamonds:
        i, j = dmd["edge"]
        edge_diamonds[(min(i, j), max(i, j))].append(dmd["id"])

    def sequence(path: list[int]) -> list[dict[str, Any]]:
        seq: list[dict[str, Any]] = []
        # Cumulative distance along the walked path.
        along = [0.0]
        for a, b in zip(path, path[1:]):
            ax, ay = net.pts[a]
            bx, by = net.pts[b]
            along.append(along[-1] + math.hypot(bx - ax, by - ay))

        def project(px: float, py: float) -> tuple[float, float]:
            best = (1e9, 0.0)
            for idx, (a, b) in enumerate(zip(path, path[1:])):
                ax, ay = net.pts[a]
                bx, by = net.pts[b]
                vx, vy = bx - ax, by - ay
                L2 = vx * vx + vy * vy
                if L2 <= 0:
                    continue
                t = max(0.0, min(1.0, ((px - ax) * vx + (py - ay) * vy) / L2))
                dd = math.hypot(ax + t * vx - px, ay + t * vy - py)
                if dd < best[0]:
                    best = (dd, along[idx] + t * math.sqrt(L2))
            return best

        events: list[tuple[float, dict]] = []
        for dmd in diamonds:
            dd, s = project(dmd["x"], dmd["y"])
            if dd <= 16:
                events.append((s, {"type": "stream", "id": dmd["id"], "x": dmd["x"], "y": dmd["y"]}))
        for e in equips:
            x0, y0, x1, y1 = e["box"]
            inside = []
            for idx, (a, b) in enumerate(zip(path, path[1:])):
                ax, ay = net.pts[a]
                bx, by = net.pts[b]
                length = along[idx + 1] - along[idx]
                steps = max(2, int(length // 6))
                for k in range(steps + 1):
                    t = k / steps
                    x = ax + (bx - ax) * t
                    y = ay + (by - ay) * t
                    if x0 - 6 <= x <= x1 + 6 and y0 - 6 <= y <= y1 + 6:
                        inside.append(along[idx] + t * length)
            if not inside:
                continue
            groups: list[list[float]] = [[inside[0]]]
            span = max(x1 - x0, y1 - y0) + 20
            for s in inside[1:]:
                if s - groups[-1][-1] <= span:
                    groups[-1].append(s)
                else:
                    groups.append([s])
            for g in groups:
                s = (g[0] + g[-1]) / 2
                events.append((s, {"type": "equipment", "tag": e["tag"], "base": e["base"], "name": e["name"], "x": (x0 + x1) / 2, "y": (y0 + y1) / 2}))
        for v in valves:
            dd, s = project(v["x"], v["y"])
            if dd <= 8:
                events.append((s, {"type": "valve", "x": v["x"], "y": v["y"]}))
        events.sort(key=lambda item: item[0])
        for _s, ev in events:
            if ev["type"] == "stream" and any(s["type"] == "stream" and s["id"] == ev["id"] for s in seq):
                continue
            if ev["type"] == "valve" and any(s["type"] == "valve" and abs(s["x"] - ev["x"]) < 4 and abs(s["y"] - ev["y"]) < 4 for s in seq):
                continue
            seq.append(ev)
        return seq

    nodes = []
    skipped = []
    covered: list[set[tuple[int, int]]] = []
    header = _header_conditions(words, legend)
    # Left inlets first, then right inlets. Connectors are already sorted that way.
    for c in connectors:
        if c["direction"] != "in" or c["node"] is None:
            continue
        walked = _walk_path(net, dirs, c["node"], outlets, equips)
        path = walked["nodes"]
        edges = {(min(a, b), max(a, b)) for a, b in zip(path, path[1:])}
        if len(path) < 3:
            continue
        end = path[-1]
        outlet = outlets.get(end)
        seq = sequence(path)
        equipment_seq = [s["tag"] for s in seq if s["type"] == "equipment"]
        stream_seq = [s["id"] for s in seq if s["type"] == "stream"]
        duplicate = False
        for prev in covered:
            shared = edges & prev
            if edges and len(shared) / len(edges) >= 0.7:
                duplicate = True
                break
        if duplicate:
            skipped.append({"feed": c["label"], "side": c["side"], "page": page_no, "reason": "combines into an earlier inlet path"})
            continue
        if not equipment_seq and not stream_seq:
            continue
        covered.append(edges)
        for ev in seq:
            if ev["type"] != "valve":
                continue
            near = []
            for w in words:
                cx, cy = (w[0] + w[2]) / 2, (w[1] + w[3]) / 2
                if abs(cx - ev["x"]) <= 40 and abs(cy - ev["y"]) <= 40:
                    near.append(str(w[4]).upper())
            blob = " ".join(near)
            ev["near"] = blob
            ev["control"] = bool(re.search(r"\b(FC|PC|TC|LC|FY|PY|TY|FIC|PIC|TIC|LIC|FV|PV|TV|LV)\b", blob))
            ev["normally_closed"] = bool(re.search(r"\b(NNF|NC)\b", blob))
            ev["fail"] = "open" if re.search(r"\bFO\b", blob) else ""
            ev["role"] = _valve_role(blob)
        bases = []
        for tag in equipment_seq:
            b = _base(tag)
            if b not in bases:
                bases.append(b)
        nodes.append(
            {
                "page": page_no,
                "feed": {k: c[k] for k in ("label", "side", "direction", "x", "y")},
                "outlet": None if not outlet else {k: outlet[k] for k in ("label", "side", "direction", "x", "y")},
                "sequence": seq,
                "equipment": equipment_seq,
                "equipment_bases": bases,
                "streams": stream_seq,
                "side_branches": _side_branches(net, dirs, walked, outlets, equips, diamonds, valves, words),
            }
        )
    return {"nodes": nodes, "skipped": skipped, "equipment": equips, "legend": legend, "header": header}


def _valve_role(blob: str) -> str:
    up = blob.upper()
    if re.search(r"\b(PSV|PRV|RELIEF)\b", up):
        return "psv"
    if "BYPASS" in up or "BY-PASS" in up:
        return "bypass"
    if "DRAIN" in up:
        return "drain"
    if "VENT" in up or "FLARE" in up:
        return "vent"
    return "process"


def _side_branches(net, dirs, walked, outlets, equips, diamonds, valves, words) -> list[dict[str, Any]]:
    """Off-path branches from the main path, such as vents, drains and bypasses."""
    path = walked["path"] if "path" in walked else walked["nodes"]
    on_path = set(path)
    branches = []
    seen_start = set()
    for u, v in walked.get("branches") or []:
        if (u, v) in seen_start:
            continue
        seen_start.add((u, v))
        cur_path = [u, v]
        visited = set(path)
        visited.add(v)
        cur = v
        prev = u
        for _ in range(80):
            if cur in outlets:
                break
            opts = []
            for nxt in net.adj[cur]:
                if nxt in visited:
                    continue
                if not _allowed(net, dirs, cur, nxt):
                    continue
                opts.append(nxt)
            if not opts:
                break
            nxt = opts[0]
            visited.add(nxt)
            cur_path.append(nxt)
            prev, cur = cur, nxt
        end = cur_path[-1]
        outlet = outlets.get(end)
        label = outlet["label"] if outlet else ""
        near_words = []
        branch_valves = []
        for a, b in zip(cur_path, cur_path[1:]):
            ax, ay = net.pts[a]
            bx, by = net.pts[b]
            for w in words:
                cx, cy = (w[0] + w[2]) / 2, (w[1] + w[3]) / 2
                if _dist_point_seg(cx, cy, ax, ay, bx, by) <= 18:
                    near_words.append(str(w[4]).upper())
            for valve in valves:
                if _dist_point_seg(valve["x"], valve["y"], ax, ay, bx, by) <= 8:
                    blob = []
                    for w in words:
                        cx, cy = (w[0] + w[2]) / 2, (w[1] + w[3]) / 2
                        if abs(cx - valve["x"]) <= 30 and abs(cy - valve["y"]) <= 30:
                            blob.append(str(w[4]).upper())
                    text = " ".join(blob)
                    branch_valves.append(
                        {
                            "x": valve["x"],
                            "y": valve["y"],
                            "near": text,
                            "normally_closed": bool(re.search(r"\b(NNF|NC|LO)\b", text)),
                            "control": bool(re.search(r"\b(FC|PC|TC|LC|FY|PY|TY)\b", text)),
                        }
                    )
        blob = (label + " " + " ".join(near_words)).upper()
        role = _valve_role(blob)
        if role == "process" and outlet is None and not branch_valves:
            continue
        branches.append(
            {
                "from": [net.pts[u][0], net.pts[u][1]],
                "role": role,
                "outlet": label,
                "valves": branch_valves,
                "text": " ".join(dict.fromkeys(near_words))[:240],
            }
        )
    return branches


_PID_TAG = re.compile(r"\b([A-Z]{1,5})[- ]?(\d{4,5})([A-Z](?:/[A-Z])*)?\b")
_LINE = re.compile(r"(\d+(?:\.\d+)?(?:/\d+)?)\s*[\"'′”*]?\s*[-]?\s*([A-Z]{1,4})-(\d{5})-([A-Z0-9]{2,5})")


def headers_from_items(items: list[dict[str, Any]], found: dict[str, dict[str, str]]) -> None:
    """Add the design conditions printed under equipment names, from text with positions."""
    tags = []
    for it in items:
        compact = re.sub(r"\s+", "", it["t"].upper())
        m = re.match(r"^([EFRCPHDVK])-(\d{5})", compact)
        if m:
            tags.append((f"{m.group(1)}-{m.group(2)}", (it["x0"] + it["x1"]) / 2, it["y0"]))
    for base, tx, ty in tags:
        blob_parts = []
        for it in items:
            cx = (it["x0"] + it["x1"]) / 2
            cy = it["y0"]
            nearest = min(tags, key=lambda t: abs(t[1] - cx) + abs(t[2] - cy))
            if nearest[0] != base:
                continue
            if abs(cx - tx) < 90 and ty - 40 <= cy <= ty + 90:
                blob_parts.append(it["t"])
        cond = _parse_design_blob(" ".join(blob_parts))
        if cond:
            prev = found.get(base, {})
            found[base] = {**prev, **{k: v for k, v in cond.items() if v and not prev.get(k)}}


def header_designs(pages: list[list[dict[str, Any]]]) -> dict[str, dict[str, str]]:
    """Design conditions from the text already read on landscape sheets, whose name blocks sit along the top."""
    found: dict[str, dict[str, str]] = {}
    for items in pages:
        headers_from_items([it for it in items if 15 < float(it["y0"]) < 140], found)
    return found


def _pid_design_headers(pdf_path: str | Path, cache_dir: Path | None = None) -> dict[str, dict[str, str]]:
    """Read design conditions printed under equipment names at the top of P&ID sheets."""
    import hashlib
    import json
    import pymupdf

    cache = None
    if cache_dir is not None:
        digest = hashlib.sha1(Path(pdf_path).read_bytes()).hexdigest()[:16]
        cache = Path(cache_dir) / f"pid_design_v5_{digest}.json"
        if cache.exists():
            cached = json.loads(cache.read_text(encoding="utf-8"))
            if cached:
                return cached
    doc = pymupdf.open(pdf_path)
    found: dict[str, dict[str, str]] = {}
    try:
        import numpy as np
        from rapidocr_onnxruntime import RapidOCR
        ocr = RapidOCR()
    except Exception:
        doc.close()
        return found
    for page in doc:
        landscape = page.rect.width > page.rect.height
        if landscape:
            # Equipment name blocks sit along the top of landscape sheets.
            clip = pymupdf.Rect(30, 30, page.rect.width - 30, min(page.rect.height * 0.22, 140))
        else:
            if page.number < 2:
                continue
            # Equipment name blocks sit in the left margin of portrait sheets.
            clip = pymupdf.Rect(20, 250, 180, page.rect.height - 40)
        scale = 3.0
        pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), clip=clip, alpha=False)
        img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
        result, _ = ocr(img)
        items = []
        for item in result or []:
            box, text = item[0], str(item[1])
            xs = [p[0] / scale + clip.x0 for p in box]
            ys = [p[1] / scale + clip.y0 for p in box]
            items.append({"t": text, "x0": min(xs), "y0": min(ys), "x1": max(xs), "y1": max(ys)})
        headers_from_items(items, found)
    doc.close()
    if cache is not None and found:
        cache.write_text(json.dumps(found), encoding="utf-8")
    return found


def merge_designs(first: dict[str, dict[str, str]], second: dict[str, dict[str, str]]) -> dict[str, dict[str, str]]:
    return {b: {**second.get(b, {}), **{k: v for k, v in first.get(b, {}).items() if v}} for b in {**second, **first}}


def _parse_design_blob(blob: str) -> dict[str, str]:
    up = blob.upper().replace("℃", " C").replace("°", " ").replace("*C", " C")
    up = re.sub(r"(\d),(\d)", r"\1.\2", up)
    up = re.sub(r"B[O0]R[G0]", "BARG", up)
    up = re.sub(r"(\d)OC\b", r"\g<1>0 C", up)
    up = re.sub(r"(\d)\s*TO\.(\d)", r"\1 TO \2", up)
    cond: dict[str, str] = {}
    num = r"(-?[0-9]+(?:\.[0-9]+)?(?:\s*(?:/|TO)\s*-?[0-9]+(?:\.[0-9]+)?)?)"
    if not re.search(r"DESIG|D\s*P|D\s*T", up):
        return cond
    pblob = up
    pm = re.search(r"(?:DESIG\w*\s*PRESS\w*|D\s*P)\s*[^0-9-]{0,40}(" + num[1:-1] + r")\s*(BARG|BAR|PSIG)", up)
    if pm:
        cond["design_pressure"] = f"{' '.join(pm.group(1).split())} {pm.group(2).lower()}"
    else:
        m = re.search(num + r"\s*(BARG|BAR|PSIG)", pblob)
        if m:
            cond["design_pressure"] = f"{' '.join(m.group(1).split())} {m.group(2).lower()}"
    tm = re.search(r"(?:DESIG\w*\s*TEMP\w*|D\s*T)\s*[^0-9-]{0,40}(" + num[1:-1] + r")\s*C\b", up)
    if tm:
        cond["design_temperature"] = f"{' '.join(tm.group(1).split())} °C"
    else:
        tm = re.search(num + r"\s*C\b", up)
        if tm and not tm.group(1).startswith("-20"):
            cond["design_temperature"] = f"{' '.join(tm.group(1).split())} °C"
    suction_p = re.search(r"(?:DP|PRESS\w*)\s*SUCTION\s*:?\s*(-?[0-9]+(?:\.[0-9]+)?)", up)
    discharge_p = re.search(r"(?:DP|PRESS\w*)\s*DISCHARGE\s*:?\s*(-?[0-9]+(?:\.[0-9]+)?)", up)
    suction_t = re.search(r"(?:DT|TEMP\w*)\s*SUCTION\s*:?\s*(-?[0-9]+(?:\.[0-9]+)?)", up)
    discharge_t = re.search(r"(?:DT|TEMP\w*)\s*DISCHARGE\s*:?\s*(-?[0-9]+(?:\.[0-9]+)?)", up)
    if suction_p and discharge_p:
        cond["design_pressure"] = f"{suction_p.group(1)} / {discharge_p.group(1)} barg"
    if suction_t and discharge_t:
        cond["design_temperature"] = f"{suction_t.group(1)} / {discharge_t.group(1)} °C"
    pair = r"(?<![0-9.])(-?[0-9]+(?:\.[0-9]+)?)\s*/\s*(-?[0-9]+(?:\.[0-9]+)?)"
    hot_p = re.search(r"(?:DP|PRESS\w*)[^0-9]{0,40}HOT[^0-9]{0,24}" + pair, up)
    if hot_p and "COLD" in up:
        cond["design_pressure"] = f"{hot_p.group(1)} / {hot_p.group(2)} barg"
    hot_t = re.search(r"(?:DT|TEMP\w*)[^0-9]{0,40}HOT[^0-9]{0,24}" + pair, up)
    if hot_t and "COLD" in up:
        cond["design_temperature"] = f"{hot_t.group(1)} / {hot_t.group(2)} °C"
    reformer_p = re.search(r"(?:DP|PRESS\w*)[^0-9]{0,40}REFORMER[^0-9]{0,24}" + pair, up)
    if reformer_p and "BURNER" in up:
        cond["design_pressure"] = f"{reformer_p.group(1)} / {reformer_p.group(2)} barg"
    reformer_t = re.search(r"(?:DT|TEMP\w*)[^0-9]{0,40}REFORMER[^0-9]{0,24}" + pair, up)
    if reformer_t and "BURNER" in up:
        cond["design_temperature"] = f"{reformer_t.group(1)} / {reformer_t.group(2)} °C"
    return cond


def match_pid(pid_pages: list[list[dict]], traced: dict[str, Any], pid_path: str | Path | None = None, cache_dir: Path | None = None) -> None:
    """Attach the corresponding P&ID equipment, valves and lines to each PFD path."""
    designs: dict[str, dict[str, str]] = {}
    symbols: list[dict[str, Any]] = []
    if pid_path is not None:
        designs = merge_designs(_pid_design_headers(pid_path, cache_dir), header_designs(pid_pages))
        symbols = _pid_valve_symbols(pid_path, pid_pages)
        traced["pid_symbols"] = symbols
    traced["pid_designs"] = designs
    stitched_pages = [stitch_positional_items(page) for page in pid_pages]
    drawing_bases = []
    for traced_node in traced.get("nodes") or []:
        drawing_bases.extend(str(base) for base in traced_node.get("equipment_bases") or [])
    drawing_areas = {tag_area(base) for base in drawing_bases if tag_area(base)}
    drawing_loop_len = dominant_loop_length(drawing_bases)
    for node in traced.get("nodes") or []:
        bases = list(node.get("equipment_bases") or [])
        base_set = set(bases)
        pages_for: dict[str, list[int]] = defaultdict(list)
        pid_equipment = []
        valves = []
        instruments = []
        lines = []
        connectors = []
        for page_i, items in enumerate(stitched_pages, start=1):
            page_eq = []
            for it in items:
                text = str(it.get("t") or "").upper()
                cx = (float(it["x0"]) + float(it["x1"])) / 2
                cy = (float(it["y0"]) + float(it["y1"])) / 2
                compact = text.replace(" ", "")
                for m in re.finditer(r"(?<![A-Z0-9])([EFRCDVKP])-(\d{4,5})([A-Z](?:/[A-Z])*)?", compact):
                    base = f"{m.group(1)}-{m.group(2)}"
                    if base in base_set and not re.search(r"\d[\"'′”*]?-?" + re.escape(base), compact):
                        page_eq.append((base, cx, cy))
                        if page_i not in pages_for[base]:
                            pages_for[base].append(page_i)
            # second pass after equipment locations on this page are known
            anchors = {}
            for base, cx, cy in page_eq:
                anchors.setdefault(base, (cx, cy))
            for it in items:
                text = str(it.get("t") or "")
                up = text.upper()
                cx = (float(it["x0"]) + float(it["x1"])) / 2
                cy = (float(it["y0"]) + float(it["y1"])) / 2
                compact = re.sub(r"\s+", "", up)
                line = _LINE.search(up.replace(" ", ""))
                owner = _nearest_anchor(anchors, cx, cy, limit=280)
                if owner is None and anchors:
                    owner = _nearest_anchor(anchors, cx, cy, limit=460)
                if line and owner:
                    service = line.group(2)
                    lines.append(
                        {
                            "line_number": line.group(0),
                            "service": service,
                            "spec": line.group(4),
                            "page": page_i,
                            "equipment": owner,
                            "x": cx,
                            "y": cy,
                        }
                    )
                note_blob = len(text) > 48 and bool(re.search(r"\b(NOTE|ARE|SHALL|INSTALLED|TO BE)\b", up))
                if owner and not note_blob:
                    around = _around(items, cx, cy, 48)
                    ax, ay = anchors[owner]
                    for tag in find_complete_tags(text):
                        if not keep_drawing_tag(tag, drawing_areas, drawing_loop_len):
                            continue
                        if tag_area(tag) and tag_area(owner) and tag_area(tag) != tag_area(owner):
                            continue
                        prefix = tag_prefix(tag)
                        if prefix in {"E", "F", "R", "C", "P", "H", "T", "D", "V", "K"}:
                            continue
                        side = "outlet" if cx > ax + 8 else "inlet"
                        if "OUTLET" in around or "DISCHARGE" in around:
                            side = "outlet"
                        elif "INLET" in around or "SUCTION" in around:
                            side = "inlet"
                        role = _pid_role(prefix, around)
                        if prefix in {"CK", "NRV"} and role == "process":
                            role = "check"
                        elif prefix in {"FV", "PV", "TV", "LV", "FCV", "PCV", "TCV", "LCV"} and role == "process":
                            role = "control"
                        elif prefix in {"XV", "HV", "SDV", "MOV", "AV", "GV"} and role == "process":
                            role = "isolation"
                        rec = {
                            "side": side,
                            "tag": tag,
                            "prefix": prefix,
                            "page": page_i,
                            "equipment": owner,
                            "x": cx,
                            "y": cy,
                            "near": around,
                            "service": "nitrogen" if re.search(r"NITROGEN|\bN2\b", _around(items, cx, cy, 36)) else "",
                            "role": role,
                            "fail": _fail_position(around),
                            "normally_closed": bool(re.search(r"\b(NC|NNF|NORMALLY CLOSED|LOCKED CLOSED)\b", around)),
                            "control": prefix in {"FV", "PV", "TV", "LV", "FCV", "PCV", "TCV", "LCV"},
                        }
                        if prefix in {"PSV", "PRV", "FV", "PV", "TV", "LV", "HV", "XV", "CK", "NRV", "SDV", "BDV", "MOV", "AV", "FCV", "PCV", "TCV", "LCV", "GV"}:
                            valves.append(rec)
                        else:
                            instruments.append(rec)
                if owner and re.search(r"\b(FROM|TO)\b", up) and any(b in compact for b in ("FROM", "TO")):
                    connectors.append({"text": up, "page": page_i, "equipment": owner})
                if anchors and re.search(r"CHECK VALVES?", up):
                    owner = next(iter(anchors))
                    for tag in find_complete_tags(text):
                        if tag_prefix(tag) not in {"CK", "NRV"}:
                            continue
                        if not keep_drawing_tag(tag, drawing_areas, drawing_loop_len):
                            continue
                        valves.append(
                            {
                                "side": "inlet",
                                "tag": tag,
                                "prefix": tag_prefix(tag),
                                "page": page_i,
                                "equipment": owner,
                                "x": cx,
                                "y": cy,
                                "near": text,
                                "role": "check",
                                "fail": "",
                                "normally_closed": False,
                                "control": False,
                            }
                        )
            for base in anchors:
                pid_equipment.append({"base": base, "page": page_i})
        add_drawing_marks(valves, instruments, dict(enumerate(pid_pages, start=1)))
        _mark_bypass_pairs(valves)
        node_symbols = [s for s in symbols if s.get("equipment") in base_set and is_complete_loop_tag(s.get("tag"))]
        node["pid"] = {
            "equipment_pages": {b: pages_for.get(b, []) for b in bases},
            "valves": _dedupe([v for v in valves if keep_drawing_tag(v.get("tag"), drawing_areas, drawing_loop_len)], "tag"),
            "symbols": node_symbols,
            "instruments": _dedupe([v for v in instruments if keep_drawing_tag(v.get("tag"), drawing_areas, drawing_loop_len)], "tag"),
            "lines": _dedupe(lines, "line_number"),
            "connectors": _dedupe(connectors, "text")[:12],
            "designs": {b: designs.get(b, {}) for b in bases},
        }


def _pid_valve_symbols(pdf_path: str | Path, pid_pages: list[list[dict]]) -> list[dict[str, Any]]:
    import pymupdf

    doc = pymupdf.open(pdf_path)
    symbols: list[dict[str, Any]] = []
    for page_i, page in enumerate(doc, start=1):
        items = pid_pages[page_i - 1] if page_i - 1 < len(pid_pages) else []
        anchors: dict[str, tuple[float, float]] = {}
        for it in items:
            compact = re.sub(r"\s+", "", str(it.get("t") or "").upper())
            m = re.match(r"^([EFRCDVK])-(\d{5})", compact)
            if not m:
                continue
            base = f"{m.group(1)}-{m.group(2)}"
            cx = (it["x0"] + it["x1"]) / 2
            cy = (it["y0"] + it["y1"]) / 2
            anchors.setdefault(base, (cx, cy))
        bodies = []
        for d in page.get_drawings():
            r = d["rect"]
            if d.get("fill") != (0.0, 0.0, 0.0):
                continue
            w, h = r.width, r.height
            long, short = max(w, h), min(w, h)
            if not (6 < long < 14 and 4.5 < short < 11):
                continue
            if sum(1 for it in d["items"] if it[0] == "l") < 3:
                continue
            if r.y0 < 300:
                continue
            cx, cy = (r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2
            if any(abs(cx - b["x"]) < 6 and abs(cy - b["y"]) < 6 for b in bodies):
                continue
            bodies.append({"x": cx, "y": cy})
        for body in bodies:
            around = _around(items, body["x"], body["y"], 28)
            owner = _nearest_anchor(anchors, body["x"], body["y"], limit=220)
            if not owner:
                continue
            ax, ay = anchors[owner]
            side = "outlet" if body["x"] > ax + 8 else "inlet"
            found = find_complete_tags(around)
            tag = found[0] if found else ""
            symbols.append(
                {
                    "page": page_i,
                    "x": body["x"],
                    "y": body["y"],
                    "equipment": owner,
                    "side": side,
                    "tag": tag,
                    "near": around,
                    "role": _pid_role(tag.split("-")[0] if tag else "", around),
                    "fail": _fail_position(around),
                    "normally_closed": bool(re.search(r"\b(NC|NNF|CSC|LOCKED CLOSED|NORMALLY CLOSED)\b", around.upper())),
                    "control": bool(re.search(r"\b(FV|PV|TV|LV|FCV|PCV|TCV|LCV|XV)\b", around.upper())),
                }
            )
    doc.close()
    return symbols


def _nearest_anchor(anchors: dict[str, tuple[float, float]], x: float, y: float, limit: float = 160) -> str | None:
    best = None
    for base, (ax, ay) in anchors.items():
        d = math.hypot(ax - x, ay - y)
        if d <= limit and (best is None or d < best[0]):
            best = (d, base)
    return None if best is None else best[1]


def _around(items: list[dict], x: float, y: float, radius: float) -> str:
    bits = []
    for it in items:
        cx = (float(it["x0"]) + float(it["x1"])) / 2
        cy = (float(it["y0"]) + float(it["y1"])) / 2
        if abs(cx - x) <= radius and abs(cy - y) <= radius:
            bits.append(str(it.get("t") or "").upper())
    return " ".join(bits)


def _mark_bypass_pairs(valves: list[dict[str, Any]]) -> None:
    """A control valve sitting beside an isolation valve is the bypass of the main inlet valve."""
    for i, left in enumerate(valves):
        for right in valves[i + 1 :]:
            if left.get("equipment") != right.get("equipment") or left.get("page") != right.get("page"):
                continue
            dist = math.hypot(float(left.get("x") or 0) - float(right.get("x") or 0), float(left.get("y") or 0) - float(right.get("y") or 0))
            if dist > 22:
                continue
            prefixes = {str(left.get("prefix") or ""), str(right.get("prefix") or "")}
            if prefixes == {"PV", "XV"}:
                left["role"] = "bypass"
                right["role"] = "bypass"


def _pid_role(prefix: str, around: str) -> str:
    up = around.upper()
    if prefix in {"PSV", "PRV"}:
        return "psv"
    if "BYPASS" in up or "BY-PASS" in up:
        return "bypass"
    if "DRAIN" in up:
        return "drain"
    if re.search(r"\bVENT\b|FLARE", up):
        return "vent"
    return "process"


def _fail_position(around: str) -> str:
    up = around.upper()
    if re.search(r"FAIL\s*OPEN|\bFO\b", up):
        return "open"
    if re.search(r"FAIL\s*CLOSED|\bFC\b", up):
        return "closed"
    return ""


def _dedupe(items: list[dict], key: str) -> list[dict]:
    out = []
    seen = set()
    for item in items:
        k = item.get(key)
        if k in seen:
            continue
        seen.add(k)
        out.append(item)
    return out


def _header_conditions(words: list[tuple], legend: dict[str, dict[str, Any]]) -> dict[str, dict[str, str]]:
    """Design values printed under each equipment name at the top of the sheet."""
    out: dict[str, dict[str, str]] = {}
    for base, meta in legend.items():
        cx = meta["x"]
        bits = []
        for w in words:
            ox = (w[0] + w[2]) / 2
            oy = (w[1] + w[3]) / 2
            if abs(ox - cx) < 55 and meta["y"] < oy < 175:
                bits.append(str(w[4]))
        blob = " ".join(bits)
        cond: dict[str, str] = {}
        m = re.search(r"(?:DESIGN(?:\s+PRESS(?:URE)?)?|DES\.?\s*P)\s*[:=]?\s*(-?\d+(?:\.\d+)?\s*(?:BARG|BAR|PSIG|PSI)?)", blob, re.I)
        if m:
            cond["design_pressure"] = m.group(1)
        m = re.search(r"(?:DESIGN(?:\s+TEMP(?:ERATURE)?)?|DES\.?\s*T)\s*[:=]?\s*(-?\d+(?:\.\d+)?\s*(?:°?\s*[CF])?)", blob, re.I)
        if m:
            cond["design_temperature"] = m.group(1)
        if cond:
            out[base] = cond
    return out


def _point_width(net: _Net, i: int) -> float:
    widths = [net.edge_width.get((min(i, j), max(i, j)), 0.0) for j in net.adj[i]]
    return max(widths) if widths else 0.0


def _diagonal_passages(e: dict[str, Any], drawings: list[dict]) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    """Pair exchanger nozzles that are joined by a diagonal internal passage."""
    x0, y0, x1, y1 = e["box"]
    pieces = []
    for d in drawings:
        if not _black(d.get("color")):
            continue
        wdt = d.get("width") or 0
        if wdt >= 0.85:
            continue
        for it in d["items"]:
            if it[0] != "l":
                continue
            a, b = it[1], it[2]
            dx, dy = b.x - a.x, b.y - a.y
            if abs(dx) < 2.2 or abs(dy) < 2.2:
                continue
            mx, my = (a.x + b.x) / 2, (a.y + b.y) / 2
            if not (x0 - 2 <= mx <= x1 + 2 and y0 - 2 <= my <= y1 + 2):
                continue
            pieces.append(((a.x, a.y), (b.x, b.y)))
    if not pieces:
        return []
    # Cluster collinear diagonal pieces. Crossing diagonals stay separate.
    groups: list[list[tuple[tuple[float, float], tuple[float, float]]]] = []
    for p in pieces:
        placed = False
        (ax, ay), (bx, by) = p
        slope = (by - ay) / (bx - ax)
        for g in groups:
            (gx, gy), (hx, hy) = g[0]
            gs = (hy - gy) / (hx - gx)
            if abs(slope - gs) > 0.35:
                continue
            # distance of piece midpoint from the group's infinite line
            mx, my = (ax + bx) / 2, (ay + by) / 2
            # line through g
            dist = abs((hx - gx) * (gy - my) - (gx - mx) * (hy - gy)) / max(math.hypot(hx - gx, hy - gy), 1e-6)
            if dist <= 3.5:
                g.append(p)
                placed = True
                break
        if not placed:
            groups.append([p])
    passages = []
    for g in groups:
        pts = [pt for seg in g for pt in seg]
        # extremes along the diagonal
        pts.sort(key=lambda p: p[0] + p[1] * (1 if (g[0][1][1] - g[0][0][1]) * (g[0][1][0] - g[0][0][0]) >= 0 else -1))
        a, b = pts[0], pts[-1]
        if math.hypot(a[0] - b[0], a[1] - b[1]) < 18:
            continue
        passages.append((a, b))
    return passages


def _bridge_equipment(net: _Net, e: dict[str, Any], drawings: list[dict]) -> None:
    x0, y0, x1, y1 = e["box"]
    ports = []
    for i, (x, y) in enumerate(net.pts):
        if not (x0 - 18 <= x <= x1 + 18 and y0 - 18 <= y <= y1 + 18):
            continue
        line_deg = sum(1 for j in net.adj[i] if not net.edge_kind.get((min(i, j), max(i, j)), "").startswith("eq:"))
        if line_deg == 0:
            continue
        # A nozzle is a process-line end at the equipment boundary.
        near_edge = (
            abs(x - x0) <= 14 or abs(x - x1) <= 14 or abs(y - y0) <= 14 or abs(y - y1) <= 14
            or (x0 - 18 <= x <= x1 + 18 and y0 - 18 <= y <= y1 + 18 and line_deg == 1)
        )
        if near_edge and line_deg <= 2:
            ports.append(i)
    # collapse ports that are the same nozzle
    nozzles: list[int] = []
    for i in ports:
        xi, yi = net.pts[i]
        if any(math.hypot(xi - net.pts[j][0], yi - net.pts[j][1]) < 8 for j in nozzles):
            continue
        nozzles.append(i)
    e["ports"] = nozzles
    passages = _diagonal_passages(e, drawings)
    paired: set[int] = set()

    def nearest_nozzle(pt: tuple[float, float], limit: float = 22.0) -> int | None:
        best = None
        for i in nozzles:
            dd = math.hypot(net.pts[i][0] - pt[0], net.pts[i][1] - pt[1])
            if dd <= limit and (best is None or dd < best[0]):
                best = (dd, i)
        return None if best is None else best[1]

    for a, b in passages:
        i = nearest_nozzle(a)
        j = nearest_nozzle(b)
        if i is None or j is None or i == j:
            continue
        if i in paired or j in paired:
            continue
        net.link(i, j, "eq:" + e["tag"], max(_point_width(net, i), _point_width(net, j)))
        paired.add(i)
        paired.add(j)
    e["diagonal"] = bool(paired)
    free = [i for i in nozzles if i not in paired]
    # Remaining nozzles: connect same-service ports. Prefer opposite sides.
    # Store candidates; final pairing is decided after flow direction is known.
    e["free_ports"] = free
    if paired:
        return
    # Single-service equipment: bridge ports that share a line weight.
    by_w: dict[int, list[int]] = defaultdict(list)
    for i in free:
        by_w[int(round(_point_width(net, i)))].append(i)
    for _w, group in by_w.items():
        if len(group) < 2:
            continue
        # Connect each pair of the same weight. Direction filtering happens later.
        for ii in range(len(group)):
            for jj in range(ii + 1, len(group)):
                i, j = group[ii], group[jj]
                net.link(i, j, "eq:" + e["tag"], _point_width(net, i))

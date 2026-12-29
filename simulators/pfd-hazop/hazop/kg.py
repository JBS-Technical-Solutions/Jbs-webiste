"""Combined knowledge graph for the four HAZOP uploads."""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Any

from .tags import norm_tag


def _jsonable(value: Any) -> Any:
    return json.loads(json.dumps(value, default=str))


def render_documents(work: Path, uploads: dict[str, Path]) -> dict[str, list[str]]:
    """Render every uploaded document into images the reader can open."""
    out = work / "documents"
    out.mkdir(parents=True, exist_ok=True)
    rendered: dict[str, list[str]] = {}
    for kind, path in uploads.items():
        folder = out / kind
        folder.mkdir(parents=True, exist_ok=True)
        suffix = path.suffix.lower()
        files: list[str] = []
        if suffix == ".pdf":
            files = _render_pdf(path, folder)
        elif suffix in {".xlsx", ".xlsm"}:
            files = _render_xlsx(path, folder)
        elif suffix in {".jpg", ".jpeg", ".png", ".webp"}:
            dest = folder / f"page_01{suffix}"
            shutil.copy2(path, dest)
            files = [str(dest.relative_to(work)).replace("\\", "/")]
        elif suffix == ".json":
            dest = folder / "matrix.json"
            shutil.copy2(path, dest)
            files = [str(dest.relative_to(work)).replace("\\", "/")]
        rendered[kind] = files
    return rendered


def _render_pdf(path: Path, folder: Path) -> list[str]:
    import pymupdf

    doc = pymupdf.open(path)
    files = []
    for i, page in enumerate(doc):
        long_edge = max(page.rect.width, page.rect.height) or 1
        scale = min(2.0, 1800 / long_edge)
        pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
        dest = folder / f"page_{i + 1:02d}.jpg"
        pix.save(dest)
        files.append(f"documents/{folder.name}/{dest.name}")
    doc.close()
    return files


def _render_xlsx(path: Path, folder: Path) -> list[str]:
    from openpyxl import load_workbook
    from PIL import Image, ImageDraw, ImageFont

    wb = load_workbook(path, data_only=True)
    files = []
    try:
        font = ImageFont.truetype("arial.ttf", 18)
    except OSError:
        font = ImageFont.load_default()
    for s_i, ws in enumerate(wb.worksheets, start=1):
        rows = []
        for row in ws.iter_rows(values_only=True):
            cells = ["" if c is None else str(c) for c in row]
            if any(cells):
                rows.append(cells)
        if not rows:
            continue
        cols = max(len(r) for r in rows)
        col_w = 220
        row_h = 34
        img = Image.new("RGB", (cols * col_w + 20, len(rows) * row_h + 20), "white")
        draw = ImageDraw.Draw(img)
        for r_i, row in enumerate(rows):
            for c_i, cell in enumerate(row):
                x = 10 + c_i * col_w
                y = 10 + r_i * row_h
                draw.rectangle([x, y, x + col_w, y + row_h], outline="black")
                draw.text((x + 6, y + 8), cell[:28], fill="black", font=font)
        dest = folder / f"sheet_{s_i:02d}.png"
        img.save(dest)
        files.append(f"documents/{folder.name}/{dest.name}")
    wb.close()
    return files


def ocr_image(path: Path) -> list[dict[str, Any]]:
    import numpy as np
    from PIL import Image
    from rapidocr_onnxruntime import RapidOCR

    img = Image.open(path).convert("RGB")
    arr = np.array(img)
    ocr = RapidOCR()
    result, _ = ocr(arr)
    items = []
    for item in result or []:
        if not item or len(item) < 2:
            continue
        box, text = item[0], str(item[1])
        xs = [float(p[0]) for p in box]
        ys = [float(p[1]) for p in box]
        items.append({"t": text, "x0": min(xs), "y0": min(ys), "x1": max(xs), "y1": max(ys)})
    return items


def ocr_spec(work: Path, rendered: list[str], source_name: str) -> dict[str, Any]:
    from .spec import _header_map, _row_from_cells

    classes: list[dict[str, Any]] = []
    for rel in rendered:
        path = work / rel
        if path.suffix.lower() == ".json":
            continue
        items = ocr_image(path)
        rows = _ocr_grid(items)
        cols: dict[str, int] = {}
        started = False
        for row in rows:
            if not started:
                mapped = _header_map(row)
                if "spec" in mapped or any("piping" in str(c).lower() for c in row):
                    cols = mapped or {"spec": 0, "services": 1, "rating": 2, "material": 3, "temp": 4, "press": 5}
                    started = True
                continue
            parsed = _row_from_cells(row, cols)
            if parsed and re.fullmatch(r"[A-Z0-9]{2,6}", parsed["spec"]):
                classes.append(parsed)
    return {"source": source_name, "classes": classes, "by_code": {r["spec"]: r for r in classes}}


def _ocr_grid(items: list[dict[str, Any]], col_w: float = 220) -> list[list[str]]:
    grouped: list[list[dict[str, Any]]] = []
    for it in sorted(items, key=lambda x: (x["y0"], x["x0"])):
        cy = (it["y0"] + it["y1"]) / 2
        if grouped and abs(cy - grouped[-1][0]["_cy"]) <= 12:
            grouped[-1].append({**it, "_cy": grouped[-1][0]["_cy"]})
        else:
            grouped.append([{**it, "_cy": cy}])
    out = []
    for row in grouped:
        cells = [""] * 8
        for it in row:
            idx = int(max(0, (it["x0"] - 10) // col_w))
            if idx >= len(cells):
                cells.extend([""] * (idx - len(cells) + 1))
            cells[idx] = (cells[idx] + " " + str(it["t"])).strip()
        out.append(cells)
    return out


def _ocr_rows(items: list[dict[str, Any]]) -> list[list[str]]:
    rows: list[list[dict[str, Any]]] = []
    for it in sorted(items, key=lambda x: (x["y0"], x["x0"])):
        cy = (it["y0"] + it["y1"]) / 2
        if rows and abs(cy - rows[-1][0]["_cy"]) <= 12:
            it = {**it, "_cy": rows[-1][0]["_cy"]}
            rows[-1].append(it)
        else:
            rows.append([{**it, "_cy": cy}])
    out = []
    for row in rows:
        row = sorted(row, key=lambda x: x["x0"])
        out.append([str(it["t"]) for it in row])
    return out


def ocr_matrix(work: Path, rendered: list[str], source_name: str) -> dict[str, Any] | None:
    from .matrix import DEFAULT_MATRIX

    cells: list[dict[str, Any]] = []
    for rel in rendered:
        path = work / rel
        if path.suffix.lower() == ".json":
            return None
        cells.extend(ocr_image(path))
    rows = _ocr_rows(cells)
    numeric_rows = []
    for row in rows:
        nums = []
        for cell in row:
            for tok in re.findall(r"\d+", cell):
                n = int(tok)
                if 1 <= n <= 25:
                    nums.append(n)
        if len(nums) >= 4:
            numeric_rows.append(nums)
    if len(numeric_rows) < 4:
        data = dict(DEFAULT_MATRIX)
        data["source"] = source_name
        data["ocr_text"] = [" ".join(row) for row in rows][:40]
        data["note"] = "OCR read the risk matrix. The numeric grid was not printed as numbers, so ranking uses the project 6x6 matrix."
        return data
    header = numeric_rows[0]
    likelihoods = header
    matrix: dict[str, dict[str, int]] = {str(l): {} for l in likelihoods}
    consequences: dict[str, str] = {}
    for row in numeric_rows[1:]:
        c = row[0]
        values = row[1:]
        if len(values) < len(likelihoods):
            continue
        consequences[str(c)] = str(c)
        for l, risk in zip(likelihoods, values):
            matrix[str(l)][str(c)] = risk
    if len(consequences) < 3:
        return None
    return {
        "source": source_name,
        "likelihood": {str(l): str(l) for l in likelihoods},
        "consequence": consequences,
        "matrix": matrix,
        "action_bands": DEFAULT_MATRIX["action_bands"],
        "note": "Numeric ranking read from the risk matrix with OCR.",
    }


def _node(nid: str, typ: str, document: str, tag: str, name: str = "", kind: str = "", **attrs: Any) -> dict[str, Any]:
    return {
        "id": nid,
        "type": typ,
        "document": document,
        "tag": tag,
        "name": name,
        "kind": kind,
        "attributes": attrs,
    }


def build_kg(
    *,
    interpreter: str,
    pfd: dict[str, Any],
    pid: dict[str, Any],
    spec: dict[str, Any],
    matrix: dict[str, Any],
    elist: dict[str, Any],
    paths: dict[str, Any],
    sources: dict[str, str],
) -> dict[str, Any]:
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    seen: set[str] = set()

    def add(node: dict[str, Any]) -> None:
        if node["id"] in seen:
            return
        seen.add(node["id"])
        nodes.append(node)

    for eq in pfd.get("equipment") or []:
        tag = str(eq.get("tag") or "")
        base = _base(tag)
        meta = (elist.get("equipment") or {}).get(base) or {}
        add(_node(
            f"pfd:{base}",
            "Equipment",
            "pfd",
            tag,
            str(eq.get("name") or meta.get("name") or ""),
            str(eq.get("kind") or meta.get("kind") or ""),
            inlet_streams=list(eq.get("inlet_streams") or []),
            outlet_streams=list(eq.get("outlet_streams") or []),
            purpose=meta.get("purpose") or "",
            process_role=meta.get("process_role") or "",
            operating_pressure=meta.get("operating_pressure"),
            operating_temperature=meta.get("operating_temperature"),
            design_pressure=meta.get("design_pressure"),
            design_temperature=meta.get("design_temperature"),
        ))
    for sid, st in (pfd.get("streams") or {}).items():
        add(_node(f"pfd:stream:{sid}", "Stream", "pfd", str(sid), str(st.get("name") or ""), "stream", **{k: v for k, v in st.items() if k not in {"stream_id", "name"}}))
    for eq in pfd.get("equipment") or []:
        base = _base(str(eq.get("tag") or ""))
        for sid in eq.get("inlet_streams") or []:
            edges.append({"source": f"pfd:stream:{sid}", "target": f"pfd:{base}", "type": "FLOWS_INTO"})
        for sid in eq.get("outlet_streams") or []:
            edges.append({"source": f"pfd:{base}", "target": f"pfd:stream:{sid}", "type": "FLOWS_OUT"})
    for path in paths.get("nodes") or []:
        feed = path.get("feed") or {}
        outlet = path.get("outlet") or {}
        fid = f"pfd:connector:{feed.get('label')}"
        oid = f"pfd:connector:{outlet.get('label')}"
        add(_node(fid, "Connector", "pfd", str(feed.get("label") or ""), str(feed.get("label") or ""), "inlet", side=feed.get("side")))
        if outlet:
            add(_node(oid, "Connector", "pfd", str(outlet.get("label") or ""), str(outlet.get("label") or ""), "outlet", side=outlet.get("side")))
        prev = fid
        for ev in path.get("sequence") or []:
            if ev.get("type") == "equipment":
                cur = f"pfd:{ev.get('base')}"
            elif ev.get("type") == "stream":
                cur = f"pfd:stream:{ev.get('id')}"
                add(_node(cur, "Stream", "pfd", str(ev.get("id")), "", "stream"))
            elif ev.get("type") == "valve":
                cur = f"pfd:valve:{ev.get('x')}:{ev.get('y')}"
                add(_node(cur, "Valve", "pfd", str(ev.get("tag") or "valve"), "", "valve", role=ev.get("role"), control=ev.get("control")))
            else:
                continue
            edges.append({"source": prev, "target": cur, "type": "FLOWS_TO"})
            prev = cur
        if outlet:
            edges.append({"source": prev, "target": oid, "type": "FLOWS_TO"})
        pid_info = path.get("pid") or {}
        for base, design in (pid_info.get("designs") or {}).items():
            if design:
                add(_node(f"pid:design:{base}", "DesignCondition", "pid", base, "", "design", **design))
                edges.append({"source": f"pid:design:{base}", "target": f"pfd:{base}", "type": "DESIGN_OF"})
        for v in pid_info.get("valves") or []:
            tag = str(v.get("tag") or "")
            if not tag:
                continue
            vid = f"pid:valve:{tag}"
            add(_node(vid, "Valve", "pid", tag, tag, str(v.get("kind") or "valve"), **{k: v.get(k) for k in ("role", "fail", "equipment", "page", "side")}))
            if v.get("equipment"):
                edges.append({"source": vid, "target": f"pid:{v.get('equipment')}", "type": "ON_EQUIPMENT"})

    for eq in pid.get("equipment") or []:
        tag = str(eq.get("tag") or "")
        add(_node(f"pid:{_base(tag)}", "Equipment", "pid", tag, str(eq.get("name") or ""), str(eq.get("kind") or ""), pages=eq.get("pages") or []))
    for v in pid.get("valves") or []:
        tag = str(v.get("tag") or "")
        add(_node(f"pid:valve:{tag}", "Valve", "pid", tag, str(v.get("name") or tag), str(v.get("kind") or "valve"), pages=v.get("pages") or []))
    for inst in pid.get("instruments") or []:
        tag = str(inst.get("tag") or "")
        add(_node(f"pid:inst:{tag}", "Instrument", "pid", tag, tag, "instrument", variable=inst.get("variable"), pages=inst.get("pages") or []))
    for line in pid.get("lines") or []:
        line_no = str(line.get("line_number") or "")
        add(_node(f"pid:line:{line_no}", "Line", "pid", line_no, line_no, "line", spec=line.get("spec"), page=line.get("page")))
        if line.get("spec"):
            edges.append({"source": f"pid:line:{line_no}", "target": f"spec:{line.get('spec')}", "type": "SPECIFIED_BY"})
    for cls in spec.get("classes") or []:
        code = str(cls.get("spec") or "")
        add(_node(f"spec:{code}", "PipingClass", "spec", code, code, "piping_class", **{k: v for k, v in cls.items() if k != "spec"}))
    for l, row in (matrix.get("matrix") or {}).items():
        for c, risk in (row or {}).items():
            add(_node(f"matrix:{c}:{l}", "RiskCell", "matrix", f"C{c}-L{l}", "", "risk", consequence=c, likelihood=l, risk=risk))

    for i, path in enumerate(paths.get("nodes") or [], start=1):
        if not path.get("color"):
            continue
        hid = f"hazop:node:{i}"
        mark = path.get("color_node") or {}
        add(_node(hid, "HazopNode", "pid", f"NODE-{i}", str(path.get("color")), "colour", sheets=mark.get("sheets") or [], connections=mark.get("connections") or []))
        info = path.get("pid") or {}
        members = [f"pid:{b}" for b in path.get("equipment_bases") or []]
        members += [f"pid:valve:{v.get('tag')}" for v in info.get("valves") or []]
        members += [f"pid:inst:{v.get('tag')}" for v in info.get("instruments") or []]
        members += [f"pid:line:{v.get('line_number')}" for v in info.get("lines") or []]
        members += [f"pfd:stream:{s}" for s in path.get("streams") or []]
        edges.extend({"source": hid, "target": m, "type": "CONTAINS"} for m in members)

    return {
        "schema_version": "1.0",
        "interpreter": interpreter,
        "documents": [{"id": k, "file": v} for k, v in sources.items()],
        "nodes": _jsonable(nodes),
        "edges": _jsonable(edges),
        "pfd": _jsonable({k: v for k, v in pfd.items() if k not in {"paths", "equipment_list"}}),
        "pid": _jsonable(pid),
        "spec": _jsonable(spec),
        "matrix": _jsonable(matrix),
        "equipment_list": _jsonable(elist),
        "paths": _jsonable(paths),
    }


def _base(tag: str) -> str:
    m = re.match(r"^([A-Z]{1,4}-\d{3,5})", norm_tag(tag))
    return m.group(1) if m else norm_tag(tag)


def write_kg(path: Path, kg: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(kg, indent=2, ensure_ascii=False), encoding="utf-8")


def read_kg(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def apply_kg(kg: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Turn the knowledge graph back into the study inputs."""
    pfd = dict(kg.get("pfd") or {})
    pid = dict(kg.get("pid") or {})
    spec = dict(kg.get("spec") or {})
    matrix = dict(kg.get("matrix") or {})
    elist = dict(kg.get("equipment_list") or {})
    paths = dict(kg.get("paths") or {})

    equipment = []
    streams = dict(pfd.get("streams") or {})
    pid_eq, pid_valves, pid_inst, pid_lines = [], [], [], []
    classes = []
    designs: dict[str, dict[str, str]] = {}
    el_eq = dict(elist.get("equipment") or {})
    for node in kg.get("nodes") or []:
        typ = node.get("type")
        doc = node.get("document")
        tag = str(node.get("tag") or "")
        attrs = node.get("attributes") or {}
        if typ == "Equipment" and doc == "pfd":
            equipment.append({
                "tag": tag,
                "name": node.get("name"),
                "kind": node.get("kind"),
                "inlet_streams": list(attrs.get("inlet_streams") or []),
                "outlet_streams": list(attrs.get("outlet_streams") or []),
                "operating": attrs.get("operating") or {},
            })
            base = _base(tag)
            meta = dict(el_eq.get(base) or {"tag": tag, "base": base})
            for key in ("purpose", "process_role", "operating_pressure", "operating_temperature", "design_pressure", "design_temperature"):
                if attrs.get(key) not in (None, ""):
                    meta[key] = attrs.get(key)
            if node.get("name"):
                meta["name"] = node.get("name")
            if node.get("kind"):
                meta["kind"] = node.get("kind")
            el_eq[base] = meta
        elif typ == "Stream" and doc == "pfd":
            streams[tag] = {**(streams.get(tag) or {}), **attrs}
        elif typ == "Equipment" and doc == "pid":
            pid_eq.append({"tag": tag, "name": node.get("name"), "kind": node.get("kind"), "pages": attrs.get("pages") or []})
        elif typ == "Valve" and doc == "pid":
            pid_valves.append({"tag": tag, "kind": node.get("kind") or "valve", "name": node.get("name") or tag, **attrs})
        elif typ == "Instrument" and doc == "pid":
            pid_inst.append({"tag": tag, "kind": "instrument", **attrs})
        elif typ == "Line" and doc == "pid":
            pid_lines.append({"line_number": tag, **attrs})
        elif typ == "PipingClass":
            classes.append({"spec": tag, **attrs})
        elif typ == "DesignCondition":
            designs[_base(tag)] = {
                "design_pressure": attrs.get("design_pressure"),
                "design_temperature": attrs.get("design_temperature"),
            }
    if equipment:
        pfd["equipment"] = equipment
    pfd["streams"] = streams
    if pid_eq or pid_valves or pid_inst or pid_lines:
        pid = {
            **pid,
            "equipment": pid_eq or pid.get("equipment") or [],
            "valves": pid_valves or pid.get("valves") or [],
            "instruments": pid_inst or pid.get("instruments") or [],
            "lines": pid_lines or pid.get("lines") or [],
        }
    if classes:
        spec = {"source": spec.get("source"), "classes": classes, "by_code": {c["spec"]: c for c in classes}}
    elist["equipment"] = el_eq
    for path in paths.get("nodes") or []:
        pid_info = path.setdefault("pid", {})
        marked = bool(path.get("color"))
        merged = dict(pid_info.get("designs") or {})
        for base, design in designs.items():
            if base in (path.get("equipment_bases") or []):
                prev = dict(merged.get(base) or {})
                prev.update({k: v for k, v in design.items() if v})
                merged[base] = prev
        pid_info["designs"] = merged
        kg_valves = []
        bases = set(path.get("equipment_bases") or [])
        for v in pid_valves:
            owner = _base(str(v.get("equipment") or ""))
            # A coloured node holds only what its marking covers.
            if owner in bases and not marked:
                kg_valves.append(v)
        if kg_valves:
            existing = {str(v.get("tag")) for v in pid_info.get("valves") or []}
            pid_info["valves"] = list(pid_info.get("valves") or []) + [v for v in kg_valves if str(v.get("tag")) not in existing]
    pfd["paths"] = paths
    pfd["equipment_list"] = elist
    pfd["source"] = f"kg-{kg.get('interpreter') or 'ocr'}"
    pid["source"] = f"kg-{kg.get('interpreter') or 'ocr'}"
    return pfd, pid, spec, matrix, elist, paths

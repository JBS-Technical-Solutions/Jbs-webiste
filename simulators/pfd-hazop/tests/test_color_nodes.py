"""Colour-coded P&ID nodes: detection, contents, and the join across sheets.

Run from the pfd-hazop folder: python -m unittest discover tests
"""

import sys
import tempfile
import unittest
from pathlib import Path

import pymupdf

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from hazop.color_nodes import _clean_tags, paths_from_color_nodes, read_color_nodes  # noqa: E402
from hazop.color_sheets import scan_color_nodes  # noqa: E402
from hazop.safeguards import Guard, attach  # noqa: E402
from hazop.flow_rules import order_causes  # noqa: E402

RED = (1, 0, 0)
BLUE = (0, 0, 1)
LINE_Y = 400


def _put(page, x, y, text, size=8):
    page.insert_text((x, y), text, fontsize=size)


def _sheet(doc, drawing, equipment, tags, off_tag):
    """One 1224 x 792 sheet with a frame, a process line, and one item away from the line."""
    page = doc.new_page(width=1224, height=792)
    page.draw_rect(pymupdf.Rect(5, 5, 1219, 787), width=1)
    page.draw_line((60, LINE_Y), (1160, LINE_Y), width=1.5)
    page.draw_rect(pymupdf.Rect(560, LINE_Y - 30, 640, LINE_Y + 30), width=1)
    _put(page, 575, LINE_Y - 14, equipment)
    for x, tag in tags:
        _put(page, x, LINE_Y - 8, tag)
    _put(page, 300, 650, off_tag)
    _put(page, 1040, 770, f"005-140-{drawing}-TDU_PID_{drawing}")
    _put(page, 400, 720, "GENERAL NOTES FOR THIS DRAWING ARE LISTED ON THE LEGEND SHEET AND APPLY TO EVERY LINE SHOWN")


def _build(path, stroke=None, width=8):
    doc = pymupdf.open()
    _sheet(doc, "201", "E-20101", [(300, "XV-20101"), (800, "FV-20102")], "XV-20199")
    _sheet(doc, "202", "R-20201", [(300, "XV-20201"), (800, "PV-20202")], "XV-20299")
    first, second = doc[0], doc[1]  # Adding a page detaches earlier page objects.
    _put(first, 1080, LINE_Y - 18, "NH3 VAPOR")
    _put(first, 1080, LINE_Y - 8, "217 PID-202")
    _put(first, 1080, LINE_Y + 8, "TO R-20201")
    _put(second, 70, LINE_Y - 18, "NH3 VAPOR")
    _put(second, 70, LINE_Y - 8, "217 PID-201")
    _put(second, 70, LINE_Y + 8, "FROM E-20101")
    if stroke:
        for page in (first, second):
            page.draw_line((60, LINE_Y), (1160, LINE_Y), color=stroke, width=width, stroke_opacity=0.6, overlay=False)
    doc.save(path)
    doc.close()


def _items(pdf):
    with pymupdf.open(pdf) as doc:
        return [
            [
                {"t": span["text"], "x0": span["bbox"][0], "y0": span["bbox"][1], "x1": span["bbox"][2], "y1": span["bbox"][3]}
                for block in page.get_text("dict")["blocks"]
                for line in block.get("lines") or []
                for span in line["spans"]
            ]
            for page in doc
        ]


class ColorNodeTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.work = Path(self._tmp.name)
        self.pdf = self.work / "pid.pdf"

    def _read(self):
        scan = scan_color_nodes(self.pdf, self.work)
        items = _items(scan.clean_pdf)
        pages = {s.page: items[s.index] for s in scan.sheets}
        return read_color_nodes(scan, pages, {"E-20101", "R-20201"})

    def test_no_colour_leaves_nodes_to_the_program(self):
        _build(self.pdf)
        self.assertFalse(scan_color_nodes(self.pdf, self.work).found)

    def test_thin_coloured_lines_are_not_a_node(self):
        _build(self.pdf, stroke=BLUE, width=0.8)
        self.assertFalse(scan_color_nodes(self.pdf, self.work).found)

    def test_one_colour_on_two_sheets_is_one_node(self):
        _build(self.pdf, stroke=RED)
        color = self._read()
        self.assertEqual(len(color["nodes"]), 1)
        node = color["nodes"][0]
        self.assertEqual(node["color"], "Red")
        self.assertEqual([s["page"] for s in node["sheets"]], [1, 2])
        self.assertEqual({e["base"] for e in node["equipment"]}, {"E-20101", "R-20201"})

    def test_only_items_on_the_marking_are_in_the_node(self):
        _build(self.pdf, stroke=RED)
        tags = {v["tag"] for v in self._read()["nodes"][0]["valves"]}
        self.assertEqual(tags, {"XV-20101", "FV-20102", "XV-20201", "PV-20202"})

    def test_sheets_are_joined_by_their_connector(self):
        _build(self.pdf, stroke=RED)
        joins = self._read()["nodes"][0]["connections"]
        self.assertEqual([(j["from_page"], j["to_page"], j["number"]) for j in joins], [(1, 2, "217")])

    def test_worksheet_path_keeps_every_valve(self):
        _build(self.pdf, stroke=RED)
        paths = paths_from_color_nodes(self._read(), {"nodes": []}, {})
        self.assertEqual(len(paths), 1)
        self.assertEqual(paths[0]["equipment_bases"], ["E-20101", "R-20201"])
        owners = {v["tag"]: v["equipment"] for v in paths[0]["pid"]["valves"]}
        self.assertEqual(owners, {"XV-20101": "E-20101", "FV-20102": "E-20101", "XV-20201": "R-20201", "PV-20202": "R-20201"})


class NodeTagTest(unittest.TestCase):
    def test_missing_last_train_is_reported(self):
        node = {
            "equipment": [{"tag": f"F-20103{c}"} for c in "ABCDEF"],
            "valves": [{"tag": f"FV-20117{c}"} for c in "ABCDE"],
            "instruments": [{"tag": f"TI-20201{c}"} for c in "ABC"],
            "review": [],
        }
        _clean_tags(node)
        self.assertEqual(len(node["review"]), 1)
        self.assertTrue(node["review"][0].startswith("FV-20117F not read"))

    def test_causes_follow_the_flow_order(self):
        node = {
            "sequence": [
                {"type": "equipment", "tag": "E-20101", "base": "E-20101"},
                {"type": "equipment", "tag": "E-20401", "base": "E-20401"},
            ],
            "equipment_items": [
                {"tag": "E-20101", "base": "E-20101"},
                {"tag": "E-20401", "base": "E-20401"},
            ],
            "valves": [
                {"tag": "CK-20104", "equipment": "E-20101", "side": "inlet", "page": 1, "x": 240, "y": 400},
                {"tag": "XV-20101", "equipment": "E-20101", "side": "inlet", "page": 1, "x": 160, "y": 400},
                {"tag": "FV-20117B", "equipment": "E-20101", "side": "inlet", "page": 1, "x": 546, "y": 291},
                {"tag": "FV-20117A", "equipment": "E-20101", "side": "inlet", "page": 1, "x": 545.6, "y": 214},
                {"tag": "XV-20405", "equipment": "E-20401", "side": "outlet", "page": 4, "x": 820, "y": 260},
            ],
        }
        causes = [
            {"cause": "CK-20104 sticks closed.", "valve_tag": "CK-20104"},
            {"cause": "Inadvertent closure of XV-20101.", "valve_tag": "XV-20101"},
            {"cause": "XV-20101 fails to open.", "valve_tag": "XV-20101"},
            {"cause": "FV-20117B fails closed.", "valve_tag": "FV-20117B"},
            {"cause": "FV-20117A fails closed.", "valve_tag": "FV-20117A"},
            {"cause": "E-20101 plugs.", "valve_tag": "E-20101"},
            {"cause": "Inadvertent closure of XV-20405.", "valve_tag": "XV-20405"},
            {"cause": "Loss of NH3 FEED supply from the header.", "valve_tag": ""},
        ]
        ordered = [c["cause"] for c in order_causes(node, causes)]
        self.assertEqual(
            ordered,
            [
                "Loss of NH3 FEED supply from the header.",
                "Inadvertent closure of XV-20101.",
                "XV-20101 fails to open.",
                "CK-20104 sticks closed.",
                "FV-20117A fails closed.",
                "FV-20117B fails closed.",
                "E-20101 plugs.",
                "Inadvertent closure of XV-20405.",
            ],
        )

    def test_parallel_instruments_share_one_safeguard_and_one_credit(self):
        eq = {"tag": "R-20201", "base": "R-20201", "name": "Reactor", "kind": "reactor", "purpose": "R-20201A/B/C/D/E reactor."}
        node = {"kind": "path", "equipment_items": [eq], "valves": [],
                "instruments": [{"tag": f"TI-20203{c}", "equipment": "R-20201", "alarms": ["HH"]} for c in "ABCDE"] + [{"tag": "TI-20210", "equipment": "R-20201"}]}
        attach(node, {}, [eq])
        cons = [{"text": "High temperature in R-20201A–E.", "c": 3, "cc": "Safety"}]
        text, tags, credits, _advice = Guard(node, [eq]).choose("More Temperature", {"cause": "R-20201A–E is overheated.", "valve_tag": "R-20201"}, cons)
        self.assertEqual(tags, "TI-20203A–E")
        self.assertEqual(credits, 1)
        self.assertNotIn("TI-20210", text)


if __name__ == "__main__":
    unittest.main()

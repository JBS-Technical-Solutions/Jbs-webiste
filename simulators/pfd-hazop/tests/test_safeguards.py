"""Safety Indication and safeguards are chosen for each cause."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from hazop import reference_rules as ref  # noqa: E402
from hazop.engine import _scenarios, draft_worksheet  # noqa: E402
from hazop.indication import Fluids, pollutant, safety_indication  # noqa: E402
from hazop.pdf_text import extract_pdf_items  # noqa: E402
from hazop.protection import _read_notes, read_protection, read_sheet  # noqa: E402
from hazop.reference import Context, library  # noqa: E402
from hazop.repeats import merge_repeats  # noqa: E402
from hazop.safeguards import NONE_FOUND, SHARED, Guard, attach  # noqa: E402
from hazop.likelihood import event_of, likelihood, likelihood_value  # noqa: E402
from hazop.severity import severity  # noqa: E402
from test_reference import DEVIATIONS, _study  # noqa: E402


def _guarded(**drawn):
    node = _study()
    node["valves"] = [
        {"tag": "CK-10104", "equipment": "E-101", "side": "inlet", "role": "check"},
        *({"tag": f"FV-10117{t}", "equipment": "E-101", "side": "inlet", "role": "control", "fail": "closed"} for t in "ABC"),
    ]
    inst = lambda tag, eq, side, *marks: {"tag": tag, "equipment": eq, "side": side, "alarms": list(marks)}  # noqa: E731
    node["instruments"] = [
        inst("PI-10115", "E-101", "inlet", "H", "L"), inst("FIC-10114", "E-101", "inlet", "H", "L"),
        *(inst(f"FIC-10117{t}", "E-101", "inlet", "H", "L") for t in "ABC"),
        *(inst(f"TI-202{i}1", "R-201", "inlet", "HH") for i in range(3)),
        inst("TI-40118", "E-401", "outlet", "HH"), inst("XS-10101", "E-101", "inlet"), inst("FI-40101", "E-401", "outlet"),
    ]
    attach(node, {"protection": drawn}, node["equipment_items"])
    return node, Guard(node, node["equipment_items"])


def _pick(node, guard, deviation, start):
    cause = next(c for c in merge_repeats(node, _scenarios(node, deviation, {})) if c["cause"].startswith(start))
    return guard.choose(deviation, cause, cause["consequences"])


def _cons(text, c, cc="Safety"):
    return {"text": text, "c": c, "cc": cc}


class Indication(unittest.TestCase):
    def setUp(self):
        node = _study()
        self.fluids = Fluids([Context(node, e) for e in node["equipment_items"]])

    def test_each_consequence_gets_one_symbol(self):
        tube = _cons("Loss of ammonia flow through R-201A–C with continued burner firing, leading to tube overheating and potential tube rupture. Release of ammonia into the combustion jacket, with potential for fire and personnel injury.", 2)
        self.assertEqual(safety_indication(tube, self.fluids), "S")
        fire = _cons("External heating of E-101A–C, leading to pressure build-up and potential rupture. Loss of containment of ammonia, with potential for escalation of the fire and personnel injury.", 2)
        self.assertEqual(safety_indication(fire, self.fluids), "S")
        vent = _cons("Release of ammonia through the open vent or drain at E-101A–C, with potential for toxic exposure and personnel injury.", 3)
        self.assertEqual(safety_indication(vent, self.fluids), "S")
        self.assertEqual(safety_indication(_cons("Reduced flow, with potential for production loss.", 4, "Asset"), self.fluids), "A")
        foul = _cons("Fouling of E-101, with potential for reduced throughput.", 4, "Asset")
        self.assertEqual(safety_indication(foul, self.fluids), "A")
        leak = _cons("Loss of containment of ammonia, with potential for toxic exposure and personnel injury.", 4)
        self.assertEqual(safety_indication(leak, self.fluids), "S")

    def test_severity_follows_the_matrix(self):
        self.assertEqual(severity(_cons("A pinhole leak, with potential for minor injury and first-aid.", 4)), 6)
        self.assertEqual(severity(_cons("Release of trapped pressure, with potential for personnel injury.", 4)), 5)
        self.assertEqual(severity(_cons("Release of ammonia, with potential for toxic exposure and personnel injury.", 3)), 4)
        self.assertEqual(severity(_cons("Tube rupture. Release of ammonia, with potential for fire and personnel injury.", 2)), 3)
        self.assertEqual(severity(_cons("Potential failure of the tubes. Release of ammonia, with potential for fire and personnel injury.", 3)), 3)
        self.assertEqual(severity(_cons("Ejection of the closure, with potential for fatal injury.", 1)), 3)
        self.assertEqual(severity(_cons("Tube rupture, with potential for fire and personnel injury. Simultaneous occurrence in all trains increases the scale of the event.", 1)), 2)
        self.assertEqual(severity(_cons("Fouling of E-101, with potential for reduced throughput.", 4, "Asset")), 5)
        self.assertEqual(severity(_cons("Loss of reformate supply, leading to shutdown of the Reformer System.", 3, "Asset")), 4)
        self.assertEqual(
            severity(_cons(
                "Loss of reformate supply to the engine/vent gas header, leading to shutdown of the Reformer System. "
                "Interruption of production, with loss of the function of this area, which preheats and converts ammonia into reformate as the main product, then cools the product.",
                3,
                "Asset",
            )),
            4,
        )
        self.assertEqual(severity(_cons("Major asset loss from damage to the facility.", 3, "Asset")), 3)

    def test_likelihood_comes_from_the_reference(self):
        six = {"likelihood": {str(i): str(i) for i in range(1, 7)}}
        five = {"likelihood": {str(i): str(i) for i in range(1, 6)}}
        self.assertIn("control valve fails", event_of("Control valve PV-20403 opens fully because of control system malfunction.").lower())
        self.assertEqual(likelihood("Control valve PV-20403 opens fully because of control system malfunction.", six), 1)
        self.assertEqual(likelihood("Inadvertent closure of XV-20101 or XV-20112.", six), 1)
        self.assertEqual(likelihood("Instrument air to PV-20403 is lost.", six), 1)
        self.assertEqual(likelihood("Plate or gasket failure in E-20101A–F joins the high-pressure and low-pressure sides.", six), 3)
        self.assertEqual(likelihood("A vent or drain on E-20401 is opened by mistake.", six), 1)
        self.assertEqual(likelihood_value(0.001, 6), 3)
        self.assertEqual(likelihood_value(0.001, 5), 3)
        self.assertEqual(likelihood_value(0.1, 5), 1)
        self.assertEqual(likelihood("Loss of NH3 FEED supply from the header.", six), 1)
        self.assertIn("pump, compressor, or fan", event_of("Loss of NH3 FEED supply from the header.").lower())
        self.assertEqual(likelihood("Ammonia supply pressure to E-20101A–F falls.", six), 1)
        self.assertEqual(likelihood("Low ambient temperature or loss of heat tracing at E-20401.", six), 1)
        self.assertEqual(likelihood("E-20101A–F is depressured quickly.", six), 2)
        self.assertEqual(likelihood("Ammonia is blocked in at E-20101A–F while the other side stays hot.", six), 1)
        cooler = {"equipment_items": [{"tag": "E-20401", "base": "E-20401", "purpose": "cold side (cooling water)"}]}
        self.assertEqual(likelihood("Cold-side flow to E-20401 is lost, or its surface is fouled.", six, cooler), 1)
        self.assertIn("cooling water", event_of("Cold-side flow to E-20401 is lost, or its surface is fouled.", cooler).lower())
        self.assertIsNone(likelihood("F-20103A–F plugs.", six))
        self.assertIsNone(likelihood("External fire at E-20101A–F.", six))
        self.assertIsNone(likelihood("The surface of E-20101A–F is fouled, so the reformate is not cooled enough.", six))
        self.assertEqual(five["likelihood"]["5"], "5")

    def test_environment_follows_the_fluid(self):
        self.assertEqual([pollutant(f) for f in ("ammonia", "crude oil", "fuel gas", "hydrogen", "nitrogen", "steam", "cooling water")], ["toxic", "spill", "fuel", "", "", "", ""])
        self.assertEqual(pollutant("reformate", {"HYDROGEN": 0.72, "NITROGEN": 0.24, "AMMONIA": 0.04}), "")


class Safeguards(unittest.TestCase):
    def test_loss_of_feed(self):
        node, guard = _guarded(shared_controller=True)
        text, tags, credits, advice = _pick(node, guard, ref.NO, "Loss of")
        lines = text.split("\n")
        self.assertEqual(lines[0], "1. Low-pressure alarm PI-10115 on the ammonia feed header, with operator response.")
        self.assertIn("2. Low-flow alarm FIC-10114", lines[1])
        self.assertIn("3. High-high temperature interlock", lines[2])
        self.assertIn("(interlock action to be confirmed)", lines[2])
        self.assertEqual((credits, advice), (2, [SHARED]))
        self.assertNotRegex(tags, "XS|FI-40101")

    def test_failed_loop_and_header_alarms_do_not_protect_one_train(self):
        node, guard = _guarded()
        text, tags, credits, _ = _pick(node, guard, ref.NO, "Any one of FV-10117")
        self.assertNotRegex(tags, "10117|10115|10114")
        self.assertIn("interlock", text)
        self.assertEqual(credits, 1)

    def test_check_valve_is_not_its_own_safeguard(self):
        node, guard = _guarded()
        self.assertEqual(_pick(node, guard, ref.REV, "CK-10104 sticks open")[:3], (NONE_FOUND, "-", 0))
        self.assertIn("Check valve CK-10104", _pick(node, guard, ref.REV, "Pressure ahead of E-101")[0])

    def test_direction_and_place(self):
        node, guard = _guarded()
        self.assertEqual(_pick(node, guard, ref.MORE_T, "Cold-side flow to E-401")[0], "1. High-high temperature interlock TI-40118 at E-401 outlet (interlock action to be confirmed).")
        self.assertEqual(_pick(node, guard, ref.LESS_T, "Cold-side flow to E-401")[0], NONE_FOUND)
        self.assertIn("High-pressure alarm PI-10115", _pick(node, guard, ref.MORE_P, "External fire at E-101")[0])

    def test_protection_outside_the_node(self):
        node = _study()
        node["color_node"] = {"equipment": []}
        loop = {"tag": "TI-20150", "page": 2, "x": 10, "y": 10, "alarms": ["HH"], "interlock": True, "equipment": "R-201", "reach": 80}
        attach(node, {"protection": {"loops": [loop, {**loop, "tag": "PI-40150", "equipment": "E-401"}]}}, node["equipment_items"])
        self.assertEqual([r["tag"] for r in node["protection"]], ["TI-20150"])

    def test_every_equipment_type(self):
        for name in list(library()["equipment"])[::3]:
            eq = {"tag": "V-1001", "base": "V-1001", "name": name.split(" - ")[-1], "kind": "", "visits": [{"fluid": "fuel gas", "t_in": 40, "t_out": 90, "p_in": 20}]}
            node = {"kind": "path", "feed": "FUEL GAS", "flammable": True, "equipment_items": [eq], "sequence": [{"type": "equipment", "base": "V-1001", "tag": "V-1001"}],
                    "valves": [{"tag": "FV-1002", "equipment": "V-1001", "side": "inlet", "role": "control"}, {"tag": "PSV-1003", "equipment": "V-1001"}, {"tag": "CK-1004", "equipment": "V-1001", "side": "outlet"}],
                    "instruments": [{"tag": f"{p}-10{i + 10}", "equipment": "V-1001", "side": "outlet", "alarms": ["H", "L", "HH", "LL"]} for i, p in enumerate(("PIC", "TIC", "FIC", "LIC", "PDI", "AI", "BI", "VI"))]}
            attach(node, {}, [eq])
            guard = Guard(node, [eq])
            fluids = Fluids(list(guard.ctx.values()))
            for deviation in DEVIATIONS:
                for cause in _scenarios(node, deviation, {}):
                    text, tags, credits, _ = guard.choose(deviation, cause, cause["consequences"])
                    self.assertTrue(text and 0 <= credits <= 2)
                    self.assertNotRegex(text, r"None(?! identified)|[{}]|  ")
                    self.assertTrue(all(safety_indication(k, fluids) in {"S", "A", "€"} for k in cause["consequences"]))

    def test_one_equipment_node(self):
        pfd = {"equipment": [{"tag": "V-1001", "name": "Odd Thing", "kind": ""}]}
        pid = {"instruments": [{"tag": "PSHH-1001"}], "valves": [{"tag": "PSV-1001"}]}
        rows = draft_worksheet(pfd=pfd, pid=pid, spec={}, matrix={})["rows"]
        self.assertTrue(any("PSV-1001" in r["tag"] for r in rows))


class Marks(unittest.TestCase):
    def test_notes(self):
        found = _read_notes([
            "3.SAFETYINSTRUMENTSWILLBEPARTOFSINGLECONTROLLER.",
            "6.LOCATIONOFTHEHOTTESTMETALTEMPERATURE.HIGHESTTEMPERATUREOFTT-202X1A/B/CISUSEDFORINTERLOCK.",
            "3.TY-202X4A,USEDTODETECTFLAMELOSS.",
        ])
        self.assertTrue(found["shared"])
        self.assertTrue(found["interlock"][0].fullmatch("TI-20231") and found["metal"][0].fullmatch("TI-20201"))
        self.assertTrue(found["flame"][0].fullmatch("TI-20214A"))

    def _sheet(self, folder, *, outlines):
        import pymupdf

        doc = pymupdf.open()
        page = doc.new_page(width=1224, height=800)
        items = []

        def put(text, x, y):
            page.insert_text((x, y), text, fontsize=7)
            items.append({"t": text, "x0": x, "y0": y - 6, "x1": x + 4 * len(text), "y1": y + 1})

        for i, (prefix, number, marks) in enumerate((("PI", "20115", ("H", "L")), ("TI", "20120", ("HH", "")), ("FIC", "20114", ("", "LL")))):
            x = 200 + 150 * i
            put(prefix, x + 4, 300)
            put(number, x, 309)
            for mark, y in zip(marks, (298, 312)):
                if mark:
                    put(mark, x + 25, y)
        put("3. SAFETY INSTRUMENTS WILL BE PART OF A SINGLE CONTROLLER THAT ALSO HAS PROCESS CONTROL.", 100, 700)
        path = Path(folder) / "sheet.pdf"
        if outlines:
            pix = page.get_pixmap(matrix=pymupdf.Matrix(6, 6))
            scan = pymupdf.open()
            scan.new_page(width=1224, height=800).insert_image(page.rect, pixmap=pix)
            scan.save(path)
            return path, {1: [i for i in items if i["t"] not in {"H", "L", "HH", "LL"}]}
        doc.save(path)
        return path, dict(enumerate(extract_pdf_items(path), start=1))

    def test_marks_beside_bubbles(self):
        for outlines in (True, False):
            with tempfile.TemporaryDirectory() as folder:
                path, pages = self._sheet(folder, outlines=outlines)
                found = read_protection(path, pages)
            self.assertEqual({r["tag"]: r["alarms"] for r in found["loops"]}, {"PI-20115": ["H", "L"], "TI-20120": ["HH"], "FIC-20114": ["LL"]}, outlines)
            self.assertTrue(found["shared_controller"])

    def test_empty_sheet(self):
        self.assertEqual(read_sheet([])["loops"], [])


if __name__ == "__main__":
    unittest.main()

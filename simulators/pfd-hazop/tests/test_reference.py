"""The worksheet text follows the equipment reference workbook."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from hazop import reference_rules as ref  # noqa: E402
from hazop.detail import purpose_lost  # noqa: E402
from hazop.drawing_marks import add_drawing_marks  # noqa: E402
from hazop.engine import _clean_label, _end_place, _feed_label, _fluid_name, _refer_repeats, _start_place, _supply_text  # noqa: E402
from hazop.flow_rules import high_flow, no_low_flow  # noqa: E402
from hazop.paths import header_designs  # noqa: E402
from hazop.repeats import merge_repeats  # noqa: E402
from hazop.reference import Context, consequences, library, match_type, scenarios  # noqa: E402
from hazop.tag_check import drop_unread_tags, tags_on_drawing  # noqa: E402

DEVIATIONS = [
    ref.NO, ref.HIGH, ref.REV, ref.MORE_P, ref.LESS_P, ref.MORE_T, ref.LESS_T,
    "Composition — As Well As", "Composition — Other Than", "More Level", "Less Level",
]


def _visit(fluid, t_in, t_out, p_in, nxt="", prev="", **more):
    return {"fluid": fluid, "fluid_out": more.pop("out", fluid), "vapour": 1.0, "t_in": t_in, "t_out": t_out, "p_in": p_in, "p_out": p_in,
            "p_source": 20.9, "t_source": t_in, "next_base": nxt, "prev_base": prev, "next": "the vent header", "prev": "the ammonia header", **more}


def _node():
    """Ammonia is preheated by its own product, cracked in a jacketed reactor and cooled with water."""
    exchanger = {"tag": "E-101", "base": "E-101", "name": "Feed Product Heat Exchanger", "kind": "exchanger", "purpose": "E-101A/B/C Plate-and-frame heat exchanger. Heats feed.",
                 "design_pressure": "24.5 / 24.5 barg", "design_temperature": "640 / 640 °C",
                 "visits": [_visit("ammonia", 76, 546, 17.7, "R-201"), _visit("reformate", 596, 220, 16.3, "E-401", "R-201")]}
    reactor = {"tag": "R-201", "base": "R-201", "name": "Combustion Reactors", "kind": "reactor", "purpose": "R-201A/B/C Jacketed combustion reactor. Endothermic ammonia cracking.",
               "design_pressure": "24.5 / 5 barg", "design_temperature": "650 / 230 °C", "visits": [_visit("ammonia", 546, 596, 17.5, "E-101", "E-101", out="reformate")]}
    cooler = {"tag": "E-401", "base": "E-401", "name": "Product Cooler", "kind": "exchanger", "purpose": "Plate-and-frame heat exchanger.",
              "design_pressure": "24.5 / 24.5 barg", "design_temperature": "650 / 650 °C", "visits": [_visit("reformate", 220, 55, 16.1, "", "E-101")],
              "other_visits": [{**_visit("cooling water", 50, 55, 2.8), "vapour": 0.0, "next": "the cooling-water return header"}]}
    valve = lambda tag, eq, side, role, **more: {"tag": tag, "equipment": eq, "side": side, "role": role, **more}  # noqa: E731
    return {
        "kind": "path", "feed": "NH3 FEED", "flammable": True, "color": "RED", "equipment_items": [exchanger, reactor, cooler],
        "sequence": [{"type": "equipment", "base": b, "tag": b} for b in ("E-101", "R-201", "E-101", "E-401")],
        "valves": [
            valve("XV-10101", "E-101", "inlet", "isolation"), valve("FV-10117B", "E-101", "inlet", "control", fail="closed"),
            valve("XV-40104", "E-401", "outlet", "isolation"), valve("PV-40103", "E-401", "outlet", "control", fail="open"),
        ],
        "instruments": [],
    }


def _texts(rows, start):
    row = next(r for r in rows if r["cause"].startswith(start))
    return " ".join(c["text"] for c in row["consequences"]), row["consequences"]


class Workbook(unittest.TestCase):
    def test_every_line_has_a_rule(self):
        for family, deviations in library()["families"].items():
            for deviation, item in deviations.items():
                used = {r.line for r in ref.RULES[family].get(deviation, [])}
                missing = set(range(1, len(item["consequences"]) + 1)) - used
                self.assertFalse(missing, f"{family} / {deviation}: lines {missing}")

    def test_every_type_writes_clean_rows(self):
        for name, item in library()["equipment"].items():
            eq = {"tag": "X-1", "base": "X-1", "name": "Unit", "purpose": "", "kind": ""}
            node = {"valves": [], "instruments": [], "flammable": True}
            for family_fluid in ("ammonia", "cooling water", "air"):
                eq["visits"] = [_visit(family_fluid, 20, 90, 12)]
                for rule_dev, rules in ref.RULES[item["family"]].items():
                    ctx = Context(node, eq)
                    ctx.type, ctx.family = name, item["family"]
                    modes = " ".join(sorted({m for r in rules for m in r.modes}))
                    for cons in consequences(ctx, rule_dev, modes):
                        said = " ".join([cons["text"], *cons["recommend"]])
                        self.assertNotRegex(said, r"[{}]|None|side side|the the ", f"{name} / {rule_dev}")
                        self.assertIn(cons["c"], range(1, 7))

    def test_types(self):
        node = _node()
        self.assertEqual([match_type(e) for e in node["equipment_items"]], [ref.PLATE, ref.FIRED_REACTOR, ref.PLATE])
        for name, kind, want in (("Air Compressor", "compressor", ref.COMP), ("Reformate Filters", "filter", ref.FILTER), ("HP Fuel Gas K.o. Drum", "vessel", ref.KO),
                                 ("Fuel Gas Heaters", "heater", ref.FURNACE), ("Crude Storage Tank", "tank", ref.TANK), ("Feed Pump", "pump", ref.PUMP)):
            self.assertEqual(match_type({"tag": "X-1", "name": name, "kind": kind}), want, name)

    def test_unknown_type_uses_general_rules(self):
        self.assertIsNone(scenarios({}, {"tag": "LINE-1", "base": "LINE-1", "name": ""}, ref.NO))


class FlowPath(unittest.TestCase):
    def setUp(self):
        self.node = _node()
        self.low = no_low_flow(self.node, {})
        self.high = high_flow(self.node, {})

    def test_inlet_and_outlet_valves_differ(self):
        inlet, _ = _texts(self.low, "Inadvertent closure of XV-10101")
        outlet, _ = _texts(self.low, "Inadvertent closure of XV-40104")
        self.assertIn("removes the cooling from the tubes of R-201A–C", inlet)
        self.assertIn("Upstream pressure stays on E-401 with no outlet", outlet)
        self.assertNotIn("Upstream pressure stays", inlet)

    def test_train_valve_names_its_own_train(self):
        text, _ = _texts(self.low, "FV-10117B fails closed")
        self.assertIn("E-101B", text)
        self.assertIn("R-201B", text)

    def test_feed_product_exchanger_stops_on_both_sides(self):
        text, _ = _texts(self.low, "Inadvertent closure of XV-10101")
        self.assertNotIn("no longer cooled", text)

    def test_source_below_design_is_not_called_above_it(self):
        text, cons = _texts(self.low, "Inadvertent closure of XV-40104")
        self.assertIn("If the shut-in pressure of the source exceeds the design pressure (24.5 barg)", text)
        self.assertEqual(cons[0]["c"], 4)
        self.node["equipment_items"][2].update(design_pressure="17 barg")
        text, cons = _texts(no_low_flow(self.node, {}), "Inadvertent closure of XV-40104")
        self.assertIn("is at or above the design pressure (17 barg)", text)
        self.assertEqual(cons[0]["c"], 3)

    def test_estimated_design_is_labelled(self):
        self.node["equipment_items"][2].update(design_pressure=17.699, design_estimated=True)
        text, _ = _texts(no_low_flow(self.node, {}), "Inadvertent closure of XV-40104")
        self.assertIn("not read on the P&ID, estimated 17.699 barg", text)

    def test_air_failure_follows_the_fail_position(self):
        causes = [r["cause"] for r in self.high]
        self.assertFalse([c for c in causes if "air failure" in c and "FV-10117B" in c])
        self.assertTrue([c for c in causes if "air failure" in c and "PV-40103" in c])

    def test_internal_leak_reaches_the_low_pressure_system(self):
        rows = scenarios(self.node, self.node["equipment_items"][2], ref.MORE_P)
        text, _ = _texts(rows, "Plate or gasket failure")
        self.assertIn("Reformate at 16.1 barg enters the cooling water side", text)

    def test_air_side_of_a_fired_reactor(self):
        reactor = {**self.node["equipment_items"][1], "visits": [_visit("air", 200, 700, 1.2)], "other_visits": [_visit("ammonia", 546, 596, 17.5)]}
        text = " ".join(c["text"] for c in consequences(Context(self.node, reactor), ref.NO, "starve"))
        self.assertIn("combustion air", text)
        self.assertNotIn("Unconverted air", " ".join(c["text"] for c in consequences(Context(self.node, reactor), ref.HIGH, "open")))

    def test_unknown_fluid_is_not_treated_as_harmless(self):
        eq = {"tag": "V-1", "base": "V-1", "name": "Knock-out Drum", "kind": "vessel"}
        self.assertEqual(consequences(Context({}, eq), ref.LEVEL, "high")[0]["c"], 2)


class SameValves(unittest.TestCase):
    def _bank(self, letters="ABC", fail="closed", equipment="E-101", stem="FV-10117"):
        node = _node()
        node["valves"] = [{"tag": f"{stem}{t}", "equipment": equipment, "side": "inlet", "role": "control", "fail": fail} for t in letters]
        return node

    def _merged(self, node, rule=no_low_flow):
        return merge_repeats(node, rule(node, {}))

    def test_same_cause_and_consequence_share_one_row(self):
        rows = self._merged(self._bank())
        text, _ = _texts(rows, "Any one of FV-10117A/B/C fails closed. Of the parallel trains, only the one with the same letter is affected.")
        self.assertIn("R-201A/B/C", text)
        self.assertFalse([r for r in rows if r["cause"].startswith("FV-10117")])
        opens = [r["cause"] for r in self._merged(self._bank(), high_flow)]
        self.assertTrue([c for c in opens if c.startswith("Any one of control valves FV-10117A/B/C opens fully")])

    def test_all_valves_closed_is_a_separate_cause(self):
        rows = self._merged(self._bank())
        causes = [r["cause"] for r in rows]
        one = next(i for i, c in enumerate(causes) if c.startswith("Any one of FV-10117A/B/C fails"))
        text, cons = _texts(rows, "All of FV-10117A/B/C close at the same time, for example on loss of instrument air")
        self.assertIn("All 3 trains are hit", text)
        self.assertIn("All parallel trains stop together", text)
        self.assertIn("Pressure ahead of FV-10117A/B/C rises", text)
        self.assertEqual((min(c["c"] for c in rows[one]["consequences"]), min(c["c"] for c in cons)), (2, 1))

    def test_two_of_three_trains_do_not_stop_the_unit(self):
        text, cons = _texts(self._merged(self._bank("AB")), "All of FV-10117A/B close")
        self.assertIn("Both trains are hit", text)
        self.assertNotIn("unit shuts down", text)
        self.assertEqual(min(c["c"] for c in cons), 2)

    def test_different_consequences_stay_apart(self):
        node = self._bank()
        node["valves"][1]["fail"] = "open"
        air = [r["cause"] for r in self._merged(node, high_flow) if "air failure" in r["cause"]]
        self.assertEqual(air, ["Instrument air failure opens fail-open control valve FV-10117B."])
        rows = self._merged(_node())
        self.assertTrue([r for r in rows if r["cause"].startswith("Inadvertent closure of XV-10101.")])
        self.assertTrue([r for r in rows if r["cause"].startswith("Inadvertent closure of XV-40104 on")])

    def test_letters_on_a_shared_cooler_are_not_trains(self):
        rows = self._merged(self._bank("AB", equipment="E-401", stem="XV-40108"))
        text, _ = _texts(rows, "Any one of XV-40108A/B fails closed.")
        self.assertIn("R-201A–C", text)
        self.assertFalse([r for r in rows if r["cause"].startswith("All of")])


class RepeatedConsequences(unittest.TestCase):
    def test_repeat_refers_to_the_first_serial_number(self):
        said = [("NODE-1", "1.1.1. Flow stops."), ("NODE-1", "1.1.2. Pressure rises."), ("NODE-1", "1.2.1. Flow stops."), ("NODE-1", "2.1.1. Flow stops."), ("NODE-2", "1.1.1. Flow stops.")]
        rows = [{"node_id": n, "consequences": t, "c": 2} for n, t in said]
        _refer_repeats(rows)
        self.assertEqual([r["consequences"] for r in rows], ["1.1.1. Flow stops.", "1.1.2. Pressure rises.", "1.2.1. Refer to 1.1.1.", "2.1.1. Refer to 1.1.1.", "1.1.1. Flow stops."])
        self.assertEqual({r["c"] for r in rows}, {2})


def _study():
    """The node with the flow, duty and purposes that the equipment list gives."""
    node = _node()
    exchanger, reactor, cooler = node["equipment_items"]
    exchanger["duty"], cooler["duty"] = 8.95, 23.18
    flow = {"flow": 25.0, "flow_unit": "kg/h", "flow_source": 75.0}
    nh3, h2 = {"AMMONIA": 0.995, "WATER": 0.005}, {"HYDROGEN": 0.721, "NITROGEN": 0.24, "AMMONIA": 0.036}
    exchanger["visits"][0].update(flow, mix_in=nh3, mix_out=nh3)
    reactor["visits"][0].update(flow, heat=21.57, mix_in=nh3, mix_out=h2)
    reactor["purpose"] += " Jacket heat is generated by combusting fuel on stream 225 with air on stream 221; hot exhaust leaves on stream 215."
    cooler["visits"][0].update(flow=74.9, flow_unit="kg/h", flow_source=75.0, mix_in=h2, mix_out=h2)
    node["stream_data"] = {"225": {"mass_flow_kg_hr": 7.5, "pressure_barg": 1.01}, "221": {"mass_flow_kg_hr": 115.8}, "215": {"temperature_C": 700.0, "pressure_barg": 0.6}}
    node["system"] = {
        "title": "Reformer System (PFD_201)", "overall": "The Reformer System reacts the feed to produce reformate. Feed is preheated.",
        "areas": {"Area 200": "Area 200 converts ammonia into reformate as the main product. On PFD_201, more."},
        "facility": "This facility converts ammonia into hydrogen as its main product. First, the plant heats it.",
    }
    return node


class Specific(unittest.TestCase):
    """Consequences carry the job and normal conditions of the equipment, and only values that were read."""

    def _said(self, node, item, deviation, mode, **more):
        return " ".join(c["text"] for c in consequences(Context(node, node["equipment_items"][item], **more), deviation, mode))

    def test_reactor_and_cooler_say_what_they_normally_do(self):
        node = _study()
        reactor = self._said(node, 1, ref.NO, "starve")
        self.assertIn("Normally 25 kg/h of ammonia in each unit is cracked between 546 °C and 596 °C and takes up 21.6 kW from the combustion jacket", reactor)
        self.assertIn("only 54 °C below the design temperature (650 °C)", reactor)
        self.assertIn("burns 7.5 kg/h of fuel with 115.8 kg/h of air", self._said(node, 1, ref.NO, "airloss"))
        cooler = self._said(node, 2, ref.MORE_T, "cooling")
        self.assertIn("Normally it enters at 220 °C and leaves at 55 °C (23.2 kW). When the cooling is lost it can leave at up to 220 °C.", cooler)

    def test_temperature_of_another_equipment_is_not_given_as_its_own(self):
        node = _study()
        node["equipment_items"][2]["visits"][0]["t_source"] = 596
        said = self._said(node, 2, ref.MORE_T, "cooling")
        self.assertIn("E-401 normally sees up to 220 °C, and the hottest stream upstream of it is at 596 °C.", said)

    def test_nothing_is_written_for_values_that_were_not_read(self):
        node = _node()
        for item in range(3):
            for deviation, modes in ((ref.NO, "starve airloss fuelloss"), (ref.HIGH, "open fuelhigh"), (ref.MORE_T, "cooling heat")):
                self.assertNotRegex(self._said(node, item, deviation, modes), r"kg/h|kW|hydrogen|None|[{}]")

    def test_loss_of_feed_names_the_area_and_facility_purpose(self):
        text, _ = _texts(no_low_flow(_study(), {}), "Loss of")
        self.assertIn("No reformate reaches the vent header and the Reformer System shuts down.", text)
        self.assertIn("The job of this area stops: it converts ammonia into reformate as the main product.", text)
        self.assertIn("The facility loses this output too: it converts ammonia into hydrogen as its main product.", text)

    def test_purposes_that_are_missing_or_not_about_the_node_are_left_out(self):
        node = _study()
        self.assertEqual(purpose_lost(node, ["nitrogen"]), "")
        node["system"].update(areas={}, facility="Facility purpose is not available yet")
        self.assertEqual(purpose_lost(node, ["ammonia", "reformate"]), "The purpose of this PFD is then lost: the Reformer System reacts the feed to produce reformate.")
        node["system"] = {}
        self.assertEqual(purpose_lost(node, ["ammonia"]), "")

    def test_air_failure_uses_the_mark_on_the_drawing(self):
        node = _study()
        node["valves"] = [{"tag": f"FV-10117{t}", "equipment": "E-101", "side": "inlet", "role": "control", "fail": "closed" if t != "C" else ""} for t in "ABC"]
        text, _ = _texts(scenarios(node, node["equipment_items"][0], ref.LESS_P), "Instrument air")
        self.assertIn("The P&ID marks FV-10117A/B fail closed, so the ammonia flow through them stops. The fail position of FV-10117C was not read.", text)


class AgentTags(unittest.TestCase):
    def test_tag_the_drawing_does_not_show_is_reported_not_used(self):
        on_drawing = tags_on_drawing([[{"t": "FIC-20114"}, {"t": "XV-20112"}]])
        node = {"valves": [{"tag": "XV-20112"}, {"tag": "FV-20114"}, {"tag": "FV-20117C"}], "instruments": [{"tag": "FIC-20114"}]}
        notes = drop_unread_tags(node, {"FV-20117C"}, on_drawing)
        self.assertEqual([v["tag"] for v in node["valves"]], ["XV-20112", "FV-20117C"])
        self.assertEqual(len(node["instruments"]), 1)
        self.assertEqual(len(notes), 1)
        self.assertIn("The drawing shows FIC-20114 with that number.", notes[0])


class Recommendations(unittest.TestCase):
    def _advice(self, instruments):
        node = {**_node(), "instruments": instruments}
        return " ".join(consequences(Context(node, node["equipment_items"][2], side="outlet"), ref.MORE_P, "blocked")[0]["recommend"])

    def test_only_what_the_drawing_lacks(self):
        self.assertIn("Consider a high-high pressure trip", self._advice([]))
        self.assertIn("Confirm that PI-40137 provides a high-high pressure trip", self._advice([{"tag": "PI-40137", "equipment": "E-401"}]))
        self.assertNotIn("high-high pressure trip", self._advice([{"tag": "PI-40137", "equipment": "E-401", "alarms": ["HH"]}]))
        self.assertNotIn("(PSV)", self._advice([{"tag": "PSV-40110", "equipment": "E-401"}]))


class FeedLabels(unittest.TestCase):
    def test_place_only_label_takes_the_fluid_from_the_equipment(self):
        feed = _feed_label("PFD-01 FROM GAS TRAIN", ["FUEL GAS EXCHANGER", "HP FUEL GAS KO DRUM"])
        self.assertEqual(feed, "FUEL GAS FROM GAS TRAIN")
        self.assertEqual((_fluid_name(feed), _start_place(feed), _supply_text(feed)), ("Fuel gas", "the gas train", "fuel gas supply from the gas train"))
        self.assertEqual(_feed_label("FROM GAS EXPORT", [None, "BUYBACK GAS PREHEATER", "HP FUEL GAS KO DRUM"]), "BUYBACK GAS FROM GAS EXPORT")
        self.assertEqual(_feed_label("FROM NITROGEN HEADER", ["FUEL GAS HEATER"]), "NITROGEN FROM NITROGEN HEADER")
        self.assertEqual(_feed_label("FROM UNIT 5", ["STEAM HEATER"]), "PROCESS FLUID FROM UNIT 5")

    def test_label_with_a_fluid_is_kept(self):
        self.assertEqual(_feed_label("NH3 FEED OSBL", ["REFORMATE FILTER"]), "NH3 FEED")
        self.assertEqual(_supply_text("NH3 FEED"), "NH3 FEED supply from the header")
        self.assertEqual(_supply_text("HP CWS PF-501 FROM CWS HEADER"), "cooling water supply from the CWS header")

    def test_outlet_label(self):
        self.assertEqual(_end_place(_clean_label("PFD-05 TO OIL SEP")), "the oil separator")
        self.assertEqual(_clean_label("PFD-05"), "PFD-05")


class Drawing(unittest.TestCase):
    def test_marks_go_to_the_nearest_symbol(self):
        mark = lambda t, x, y: {"t": t, "x0": x - 4, "x1": x + 4, "y0": y - 3, "y1": y + 3}  # noqa: E731
        valves = [{"tag": "PV-1", "page": 1, "x": 100.0, "y": 100.0}, {"tag": "XV-2", "page": 1, "x": 160.0, "y": 100.0}]
        instruments = [{"tag": "TI-3", "page": 1, "x": 200.0, "y": 60.0}]
        add_drawing_marks(valves, instruments, {1: [mark("FC", 84, 125), mark("FO", 146, 125), mark("HH", 215, 52), mark("NOTE FC", 160, 120)]})
        self.assertEqual([v["fail"] for v in valves], ["closed", "open"])
        self.assertEqual(instruments[0]["alarms"], ["HH"])

    def test_mark_of_another_valve_is_not_kept(self):
        mark = {"t": "FC", "x0": 96, "x1": 104, "y0": 122, "y1": 128}
        valves = [{"tag": t, "page": 1, "x": x, "y": 100.0, "fail": "closed"} for t, x in (("XV-1", 100.0), ("XV-2", 140.0), ("CK-3", 98.0))]
        add_drawing_marks(valves, [], {1: [mark]})
        self.assertEqual([v["fail"] for v in valves], ["closed", "", ""])

    def test_design_header(self):
        text = lambda t, x, y: {"t": t, "x0": x - 60, "x1": x + 60, "y0": y, "y1": y + 6}  # noqa: E731
        page = [text("E-20401", 300, 33), text("DP HOT SIDE/COLD SIDE: 24.5/24.5 barg", 300, 54), text("DT HOT SIDE/COLD SIDE: 650/650C", 300, 60)]
        self.assertEqual(header_designs([page])["E-20401"], {"design_pressure": "24.5 / 24.5 barg", "design_temperature": "650 / 650 °C"})


if __name__ == "__main__":
    unittest.main()

"""The worksheet text follows the equipment reference workbook."""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from hazop import reference_rules as ref  # noqa: E402
from hazop.detail import has_quantity, purpose_lost  # noqa: E402
from hazop.drawing_marks import add_drawing_marks, check_normally_closed  # noqa: E402
from hazop.engine import _clean_label, _end_place, _feed_label, _fluid_name, _refer_repeats, _start_place, _supply_text  # noqa: E402
from hazop.flow_rules import distinguish_outlets, high_flow, no_low_flow, review_notes  # noqa: E402
from hazop.paths import header_designs  # noqa: E402
from hazop.repeats import merge_repeats  # noqa: E402
from hazop.reference import Context, causes, consequences, library, match_type, scenarios  # noqa: E402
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
                        self.assertFalse(has_quantity(cons["text"]), cons["text"])
                        self.assertIn(cons["c"], range(1, 7))
                        self.assertIn("potential", cons["text"])
                        if cons["cc"] == "Asset":
                            self.assertNotRegex(cons["text"], r"injury|toxic exposure|Loss of containment")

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
        self.assertIn("Loss of ammonia flow through R-201A–C with continued burner firing", inlet)
        self.assertIn("Pressure build-up in E-401 with no outlet", outlet)
        self.assertNotIn("Pressure build-up", inlet)

    def test_train_valve_names_its_own_train(self):
        text, _ = _texts(self.low, "FV-10117B fails closed")
        self.assertIn("E-101B", text)
        self.assertIn("R-201B", text)

    def test_feed_product_exchanger_stops_on_both_sides(self):
        text, _ = _texts(self.low, "Inadvertent closure of XV-10101")
        self.assertNotIn("loss of cooling", text)

    def test_source_below_design_is_not_called_above_it(self):
        text, cons = _texts(self.low, "Inadvertent closure of XV-40104")
        self.assertIn("if shut-in pressure exceeds design", text)
        self.assertEqual(cons[0]["c"], 4)
        self.node["equipment_items"][2].update(design_pressure="17 barg")
        text, cons = _texts(no_low_flow(self.node, {}), "Inadvertent closure of XV-40104")
        self.assertIn("leading to pressure above the design pressure", text)
        self.assertEqual(cons[0]["c"], 3)

    def test_estimated_design_decides_nothing(self):
        self.node["equipment_items"][2].update(design_pressure=17.699, design_estimated=True)
        text, cons = _texts(no_low_flow(self.node, {}), "Inadvertent closure of XV-40104")
        self.assertIn("leading to potential overpressure", text)
        self.assertEqual(cons[0]["c"], 3)

    def test_air_failure_follows_the_fail_position(self):
        causes = [r["cause"] for r in self.high]
        self.assertFalse([c for c in causes if "air failure" in c and "FV-10117B" in c])
        self.assertTrue([c for c in causes if "air failure" in c and "PV-40103" in c])

    def test_blocked_path_names_the_valve_or_the_plug(self):
        rows = scenarios(self.node, self.node["equipment_items"][0], ref.MORE_P)
        causes = [r["cause"] for r in rows]
        self.assertFalse([c for c in causes if "flow path between" in c])
        self.assertTrue([c for c in causes if c.startswith("XV-40104 closes.") and "cannot leave E-401" in c and "path from E-101" in c and "is blocked" in c])
        self.assertTrue([c for c in causes if c.startswith("E-401 plugs.") and "is blocked" in c])
        reactor = [r["cause"] for r in scenarios(self.node, self.node["equipment_items"][1], ref.MORE_P)]
        self.assertFalse([c for c in reactor if "flow path between" in c])
        self.assertTrue([c for c in reactor if "XV-40104 closes" in c and "path from R-201" in c])

    def test_internal_leak_reaches_the_low_pressure_system(self):
        rows = scenarios(self.node, self.node["equipment_items"][2], ref.MORE_P)
        text, _ = _texts(rows, "Plate or gasket failure")
        self.assertIn("Ingress of high-pressure reformate into the cooling water side of E-401, leading to potential overpressure of the cooling water system.", text)

    def test_air_side_of_a_fired_reactor(self):
        reactor = {**self.node["equipment_items"][1], "visits": [_visit("air", 200, 700, 1.2)], "other_visits": [_visit("ammonia", 546, 596, 17.5)]}
        text = " ".join(c["text"] for c in consequences(Context(self.node, reactor), ref.NO, "starve"))
        self.assertIn("Fuel-rich conditions in the combustion jacket", text)
        self.assertNotIn("air slip", " ".join(c["text"] for c in consequences(Context(self.node, reactor), ref.HIGH, "open")))

    def _burner_causes(self, node, reactor):
        ctx = Context(node, reactor)
        keys = [ref.NO, ref.HIGH, ref.REV, ref.MORE_P, ref.LESS_P, ref.MORE_T, ref.LESS_T, "As Well As", "Other Than"]
        return {mode for key in keys for mode, _ in causes(ctx, key)} & {"airloss", "fuelloss", "fuelhigh", "fuellow", "firebox", "fuelliquid"}

    def test_burner_causes_stay_out_of_a_process_node(self):
        reactor = {**self.node["equipment_items"][1], "other_visits": [_visit("air", 200, 700, 1.2, out="exhaust")]}
        self.node["pid_connectors"] = [{"text": "COMBUSTION AIR FROM C-501"}]
        self.node["color_node"] = {"connectors": [{"service": "NH3 VAPOR", "place": "NH3 HEADER"}]}
        self.assertEqual(self._burner_causes(self.node, reactor), set())
        self.assertFalse([r for r in self.low if "air" in r["cause"].lower() or "fuel" in r["cause"].lower()])
        self.assertIn("heatloss", [mode for mode, _ in causes(Context(self.node, reactor), ref.LESS_T)])

    def test_burner_causes_in_a_node_with_air_or_fuel(self):
        reactor = self.node["equipment_items"][1]
        air = {**reactor, "visits": [_visit("air", 200, 700, 1.2, out="exhaust")], "other_visits": reactor["visits"]}
        self.assertIn("fuelloss", self._burner_causes(self.node, air))
        fuel = {**reactor, "purpose": reactor["purpose"] + " Heat comes from fuel on stream 225.", "visits": [_visit("reformate", 55, 700, 1.0, out="exhaust", streams=["225", "215"])]}
        self.assertEqual(Context(self.node, fuel).fire_side, "fuel")
        self.assertIn("airloss", self._burner_causes(self.node, fuel))
        self.node["color_node"] = {"connectors": [{"service": "FUEL GAS", "place": "FUEL MANIFOLD"}]}
        self.assertIn("airloss", self._burner_causes(self.node, reactor))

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
        self.assertIn("one of the reactors R-201A/B/C", text)
        self.assertIn("one of the exchangers E-101A/B/C", text)
        self.assertIn("ammonia and hydrogen into the combustion jacket", text)
        self.assertIn("much higher than the design temperature", text)
        self.assertIn("external leakage to atmosphere and external fire", text)
        self.assertNotIn("through R-201A/B/C with", text)
        self.assertNotIn("Low velocity", text)
        self.assertIn("Flow stops in the leg where the valve is closed.", text)
        self.assertIn("the other legs keep the same flow and the effect stays in the closed leg", text)
        self.assertFalse([r for r in rows if r["cause"].startswith("FV-10117")])
        opens = [r["cause"] for r in self._merged(self._bank(), high_flow)]
        self.assertTrue([c for c in opens if c.startswith("Any one of control valves FV-10117A/B/C opens fully")])
        opened, _ = _texts(self._merged(self._bank(), high_flow), "Any one of control valves FV-10117A/B/C opens fully")
        self.assertIn("higher ammonia flow to that leg", opened)
        self.assertIn("Flow to the other legs and the other reactors R-201A–C", opened)
        self.assertIn("control valves on the other legs open to maintain the flow", opened)
        self.assertIn("impact on those legs is small", opened)
        self.assertNotIn("reduced throughput", opened)
        self.assertNotIn("reduced pressure available", opened)

    def test_one_filter_plugs_and_pressurizes_the_exchanger(self):
        node = self._bank()
        node["equipment_items"].append({
            "tag": "F-103", "base": "F-103", "name": "Reformate Filter", "kind": "filter",
            "purpose": "F-103A/B/C Reformate filter.",
        })
        node["instruments"] = [{"tag": "FIC-114"}]
        rows = self._merged(node)
        cause = next(r["cause"] for r in rows if "F-103" in r["cause"] and "plug" in r["cause"])
        self.assertIn("One of the filters F-103A/B/C plugs.", cause)
        self.assertIn("Plugging of all the filters at the same time is less likely.", cause)
        self.assertNotIn("F-103A–C plugs.", cause)
        text, _ = _texts(rows, "One of the filters F-103A/B/C plugs.")
        self.assertIn("one of the reactors R-201A/B/C", text)
        self.assertIn("ammonia and hydrogen into the combustion jacket", text)
        self.assertIn("one of the exchangers E-101A/B/C", text)
        self.assertIn("One of the exchangers E-101A/B/C is pressurized", text)
        self.assertIn("Flow stops in the leg where the filter is plugged.", text)
        self.assertIn("FIC-114", text)
        self.assertNotIn("one of the exchangers one of the exchangers", text)
        self.assertNotIn("F-103A–C plugs.", " ".join(r["cause"] for r in rows))

    def test_all_valves_closed_is_a_separate_cause(self):
        rows = self._merged(self._bank())
        causes = [r["cause"] for r in rows]
        one = next(i for i, c in enumerate(causes) if c.startswith("Any one of FV-10117A/B/C fails"))
        text, cons = _texts(rows, "All of FV-10117A/B/C close at the same time, for example on loss of instrument air")
        self.assertIn("Simultaneous occurrence in all trains", text)
        self.assertIn("Simultaneous loss of all parallel trains", text)
        self.assertIn("pressure build-up upstream of FV-10117A/B/C", text)
        self.assertEqual((min(c["c"] for c in rows[one]["consequences"]), min(c["c"] for c in cons)), (2, 1))

    def test_two_of_three_trains_do_not_stop_the_unit(self):
        text, cons = _texts(self._merged(self._bank("AB")), "All of FV-10117A/B close")
        self.assertIn("Simultaneous occurrence in both trains", text)
        self.assertNotIn("shutdown of the unit", text)
        self.assertEqual(min(c["c"] for c in cons), 2)

    def test_different_consequences_stay_apart(self):
        node = self._bank()
        node["valves"][1]["fail"] = "open"
        air = [r["cause"] for r in self._merged(node, high_flow) if "air failure" in r["cause"]]
        self.assertEqual(air, ["Instrument air failure opens fail-open control valve FV-10117B."])
        rows = self._merged(_node())
        self.assertTrue([r for r in rows if r["cause"].startswith("Inadvertent closure of XV-10101.")])
        self.assertTrue([r for r in rows if r["cause"].startswith("Inadvertent closure of XV-40104 on")])

    def test_different_valves_on_one_line_stay_separate(self):
        node = _node()
        node["valves"].extend([
            {"tag": "XV-40105", "equipment": "E-401", "side": "outlet", "role": "isolation", "page": 1, "x": 700, "y": 200},
            {"tag": "XV-40106", "equipment": "E-401", "side": "outlet", "role": "isolation", "page": 1, "x": 820, "y": 200},
        ])
        causes = [r["cause"] for r in self._merged(node)]
        self.assertIn("Inadvertent closure of XV-40105 on the outlet of E-401", " ".join(causes))
        self.assertIn("Inadvertent closure of XV-40106 on the outlet of E-401", " ".join(causes))
        self.assertFalse([c for c in causes if "XV-40105" in c and "XV-40106" in c])

    def test_valve_past_a_branch_does_not_trip_the_reactor(self):
        node = _node()
        node["equipment_items"][2]["base"] = "E-401"
        node["color_node"] = {"equipment": [{"tag": "E-401", "base": "E-401", "page": 1, "x": 200, "y": 200}]}
        node["valves"] = [
            {"tag": "XV-40114", "equipment": "E-401", "side": "outlet", "role": "isolation", "page": 1, "x": 400, "y": 200},
            {"tag": "XV-40104", "equipment": "E-401", "side": "outlet", "role": "isolation", "page": 1, "x": 620, "y": 200},
        ]
        node["branch_valves"] = [{"tag": "XV-40106", "page": 1, "x": 560, "y": 330, "line_y": 200}]
        rows = distinguish_outlets(node, self._merged(node))
        whole, _ = _texts(rows, "Inadvertent closure of XV-40114")
        later, _ = _texts(rows, "Inadvertent closure of XV-40104")
        self.assertIn("blocks the complete", whole)
        self.assertIn("high-pressure trip of the reactor", whole)
        self.assertIn("XV-40106", later)
        self.assertIn("does not trip on high pressure", later)
        self.assertNotIn("blocks the complete", later)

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
        self.assertEqual([r["consequences"] for r in rows], ["1.1.1. Flow stops.", "1.1.2. Pressure rises.", "Refer to 1.1.1", "Refer to 1.1.1", "1.1.1. Flow stops."])
        self.assertEqual({r["c"] for r in rows}, {2})

    def test_only_a_new_consequence_gets_a_new_row_number(self):
        from hazop.engine import _number_rows

        rows = [
            {"node_id": "NODE-1", "deviation": "No flow", "causes": "Feed stops.", "consequences": "Flow stops.", "cause_span": 1},
            {"node_id": "NODE-1", "deviation": "No flow", "causes": "Valve closes.", "consequences": "Flow stops.", "cause_span": 2},
            {"node_id": "NODE-1", "deviation": "No flow", "causes": "Valve closes.", "consequences": "Pump trips.", "cause_span": 0},
        ]
        _number_rows(rows)
        _refer_repeats(rows)
        self.assertEqual([r["consequences"] for r in rows], ["1.1.1. Flow stops.", "Refer to 1.1.1", "1.2.2. Pump trips."])

    def test_refer_row_leaves_safeguards_and_ranking_blank(self):
        from hazop.engine import _blank_refer_rows, _safeguard_rows

        rows = [{
            "consequences": "Refer to 1.1.1",
            "place": "1.2.1",
            "safeguards": "High-high pressure interlock.",
            "tag": "PI-20437",
            "safety_indication": "S",
            "c": 3,
            "l": 1,
            "risk": 2,
            "risk_display": "2",
            "recommendation": "Review safeguards.",
            "sg_items": [{"text": "High-high pressure interlock.", "tag": "PI-20437"}, {"text": "Alarm.", "tag": "PAH-1"}],
        }]
        _blank_refer_rows(rows)
        split = _safeguard_rows(rows)
        self.assertEqual(len(split), 1)
        self.assertEqual(split[0]["consequences"], "Refer to 1.1.1")
        self.assertEqual([split[0][key] for key in ("safeguards", "tag", "safety_indication", "c", "l", "risk", "risk_display", "recommendation")], [""] * 8)

    def test_each_safeguard_is_its_own_numbered_row(self):
        from hazop.engine import _safeguard_rows

        rows = [{
            "consequences": "1.5.1. Flow stops.",
            "serial": "1.5.1",
            "place": "1.5.1",
            "safeguards": "clubbed",
            "tag": "A, B",
            "sg_items": [
                {"text": "Low-flow alarm FIC-20401, with operator response.", "tag": "FIC-20401"},
                {"text": "High-high temperature interlock TI-20201.", "tag": "TI-20201"},
            ],
            "c": 3,
            "safety_indication": "S",
        }]
        split = _safeguard_rows(rows)
        self.assertEqual([r["safeguards"] for r in split], [
            "1.5.1.1. Low-flow alarm FIC-20401, with operator response.",
            "1.5.1.2. High-high temperature interlock TI-20201.",
        ])
        self.assertEqual([r["tag"] for r in split], ["FIC-20401", "TI-20201"])
        self.assertEqual([r["consequences"] for r in split], ["1.5.1. Flow stops.", ""])
        self.assertEqual([r["cons_span"] for r in split], [2, 0])
        self.assertEqual([r["c"] for r in split], [3, None])
        self.assertEqual([r["safety_indication"] for r in split], ["S", "S"])

    def test_cause_and_consequence_are_written_once(self):
        from hazop.engine import _safeguard_rows

        rows = [
            {
                "node_id": "NODE-1",
                "deviation": "1. No flow",
                "causes": "1.1. Valve closes.",
                "consequences": "1.1.1. Flow stops.",
                "place": "1.1.1",
                "sg_items": [{"text": "Low-flow alarm.", "tag": "FAL-1"}, {"text": "Low-flow trip.", "tag": "FSLL-1"}],
                "c": 3,
                "safety_indication": "S",
                "recommendation": "Confirm the trip.",
            },
            {
                "node_id": "NODE-1",
                "deviation": "1. No flow",
                "causes": "1.1. Valve closes.",
                "consequences": "1.1.2. Pump trips.",
                "place": "1.1.2",
                "sg_items": [{"text": "Low-flow alarm.", "tag": "FAL-1"}, {"text": "Low-flow trip.", "tag": "FSLL-1"}],
                "c": 2,
                "safety_indication": "S",
                "recommendation": "Confirm the alarm.",
            },
        ]
        split = _safeguard_rows(rows)
        self.assertEqual([r["causes"] for r in split], ["1.1. Valve closes.", "", "", ""])
        self.assertEqual([r["cause_span"] for r in split], [4, 0, 0, 0])
        self.assertEqual([r["consequences"] for r in split], ["1.1.1. Flow stops.", "", "1.1.2. Pump trips.", ""])
        self.assertEqual([r["cons_span"] for r in split], [2, 0, 2, 0])
        self.assertEqual([r["safety_indication"] for r in split], ["S", "S", "S", "S"])
        self.assertEqual([r["safeguards"] for r in split], [
            "1.1.1.1. Low-flow alarm.",
            "1.1.1.2. Low-flow trip.",
            "1.1.2.1. Low-flow alarm.",
            "1.1.2.2. Low-flow trip.",
        ])


def _study():
    """The node with the compositions and purposes that the PFD and equipment list give."""
    node = _node()
    exchanger, reactor, cooler = node["equipment_items"]
    nh3, h2 = {"AMMONIA": 0.995, "WATER": 0.005}, {"HYDROGEN": 0.721, "NITROGEN": 0.24, "AMMONIA": 0.036}
    exchanger["visits"][0].update(mix_in=nh3, mix_out=nh3)
    reactor["visits"][0].update(mix_in=nh3, mix_out=h2)
    reactor["purpose"] += " Jacket heat is generated by combusting fuel on stream 225 with air on stream 221; hot exhaust leaves on stream 215."
    cooler["visits"][0].update(mix_in=h2, mix_out=h2)
    node["system"] = {
        "title": "Reformer System (PFD_201)", "overall": "The Reformer System reacts the feed to produce reformate. Feed is preheated.",
        "areas": {"Area 200": "Area 200 converts ammonia into reformate as the main product. On PFD_201, more."},
        "facility": "This facility converts ammonia into hydrogen as its main product. First, the plant heats it.",
    }
    return node


class Specific(unittest.TestCase):
    """Consequences say what the upset does to this equipment and the next one, without numbers."""

    def _said(self, node, item, deviation, mode, **more):
        return " ".join(c["text"] for c in consequences(Context(node, node["equipment_items"][item], **more), deviation, mode))

    def test_reactor_and_exchanger_effects(self):
        node = _study()
        self.assertIn("Loss of ammonia flow through R-201A–C with continued burner firing, leading to tube overheating and potential tube rupture. Release of ammonia into the combustion jacket, with potential for fire and personnel injury.", self._said(node, 1, ref.NO, "starve"))
        self.assertIn("Loss of cracking in R-201A–C, leading to loss of hydrogen-rich reformate feed to E-101A–C", self._said(node, 1, ref.NO, "starve"))
        self.assertIn("with potential for reduced cracking in R-201A–C and high ammonia slip.", self._said(node, 0, ref.HIGH, "open"))
        self.assertIn("overloading of E-401", self._said(node, 0, ref.MORE_T, "cooling"))
        self.assertIn("Reduced ammonia conversion in R-201A–C, leading to high ammonia slip in the reformate. Off-spec reformate supplied to the vent header, with potential production loss.", self._said(node, 1, ref.LESS_T, "heatloss"))
        self.assertIn("Loss of containment of hydrogen-rich gas, with potential for fire and personnel injury.", self._said(node, 2, ref.MORE_P, "blocked"))

    def test_no_numbers_in_any_consequence(self):
        node = _study()
        node["equipment_items"][2]["visits"][0]["t_source"] = 596
        rows = no_low_flow(node, {}) + high_flow(node, {})
        rows += [r for item in node["equipment_items"] for d in DEVIATIONS for r in scenarios(node, item, d) or []]
        for row in rows:
            for cons in row["consequences"]:
                self.assertTrue(cons["text"].endswith("."), cons["text"])
                self.assertNotRegex(re.sub(r"[A-Z]+-\d+[A-Z/–-]*|H2S|CO2|NH3", "", cons["text"]), r"\d|[{}]")

    def test_nothing_is_added_that_the_documents_do_not_show(self):
        node = _node()
        for item in range(3):
            for deviation, modes in ((ref.NO, "starve"), (ref.HIGH, "open"), (ref.MORE_P, "blocked internal"), (ref.MORE_T, "cooling heat")):
                self.assertNotRegex(self._said(node, item, deviation, modes), r"hydrogen|None|[{}]")

    def test_loss_of_feed_names_the_area_and_facility_purpose(self):
        text, _ = _texts(no_low_flow(_study(), {}), "Loss of")
        self.assertIn("Loss of reformate supply to the vent header, leading to shutdown of the Reformer System.", text)
        self.assertIn("loss of the function of this area, which converts ammonia into reformate as the main product", text)
        self.assertIn("and of the output of the facility, which converts ammonia into hydrogen as its main product.", text)

    def test_purposes_that_are_missing_or_not_about_the_node_are_left_out(self):
        node = _study()
        self.assertEqual(purpose_lost(node, ["nitrogen"]), "")
        node["system"].update(areas={}, facility="Facility purpose is not available yet")
        self.assertEqual(purpose_lost(node, ["ammonia", "reformate"]), "Interruption of production, with loss of the function of the Reformer System, which reacts the feed to produce reformate.")
        node["system"] = {}
        self.assertEqual(purpose_lost(node, ["ammonia"]), "")

    def test_air_failure_uses_the_mark_on_the_drawing(self):
        node = _study()
        node["valves"] = [{"tag": f"FV-10117{t}", "equipment": "E-101", "side": "inlet", "role": "control", "fail": "closed" if t != "C" else ""} for t in "ABC"]
        text, _ = _texts(scenarios(node, node["equipment_items"][0], ref.LESS_P), "Instrument air")
        self.assertIn("Closure of FV-10117A/B, leading to loss of ammonia flow to E-101A–C", text)
        self.assertNotIn("not read", text)
        self.assertTrue([n for n in review_notes(node) if n.startswith("Fail position of FV-10117C")])

    def test_hazard_follows_the_fluid(self):
        node = _study()
        self.assertIn("toxic exposure and personnel injury", self._said(node, 0, ref.MORE_P, "blocked"))
        steam = {"tag": "V-1", "base": "V-1", "name": "Steam Drum", "kind": "vessel", "visits": [_visit("steam", 180, 180, 10)]}
        self.assertIn("burns and personnel injury", consequences(Context({}, steam), ref.MORE_P, "blocked")[0]["text"])

    def test_scenarios_that_do_not_fit_are_left_out(self):
        node = _study()
        rows = no_low_flow(node, {}) + high_flow(node, {})
        rows += [r for item in node["equipment_items"] for d in DEVIATIONS for r in scenarios(node, item, d) or []]
        text = " ".join(r["cause"] + " " + c["text"] for r in rows for c in r["consequences"])
        self.assertNotRegex(text, r"H2S|wax|coke|relief device|not read|needs review")
        # Hydrogen-rich gas does not chill, and reverse flow is not mixed with an internal leak.
        self.assertFalse([r for r in rows if r["cause"] == "E-401 is depressured quickly."])
        self.assertTrue([r for r in rows if r["cause"] == "E-101A–C is depressured quickly."])
        self.assertNotIn("cooling water", self._said(node, 2, ref.REV, "back"))
        self.assertTrue([n for n in review_notes(node) if "bypass, vent or drain" in n])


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

    def test_fail_closed_is_not_normally_closed(self):
        mark = lambda t, x, y: {"t": t, "x0": x - 4, "x1": x + 4, "y0": y - 3, "y1": y + 3}  # noqa: E731
        valve = lambda tag, x, role="isolation", **more: {"tag": tag, "page": 1, "x": x, "y": 100.0, "role": role, "normally_closed": True, **more}  # noqa: E731
        pages = {1: [mark("FC", 100, 125), mark("N.C.", 310, 110), mark("CSC", 480, 80), mark("HV-10439", 478, 90), mark("CSC", 690, 110), mark("HV-10440", 688, 115)]}
        valves = [
            valve("XV-10101", 100, fail="closed"), valve("FV-10117", 200, "control", fail="closed"), valve("HV-10120", 300),
            valve("PV-10403", 500, "control"), valve("HV-10130", 600, "drain"), valve("XV-10404", 720, fail="closed"), valve("HV-10140", 900),
        ]
        notes = check_normally_closed(valves, pages)
        self.assertEqual([v["tag"] for v in valves if v["normally_closed"]], ["HV-10120", "HV-10130"])
        self.assertEqual(valves[0]["fail"], "closed")
        self.assertEqual(len(notes), 1)
        self.assertIn("HV-10140", notes[0])

    def test_design_header(self):
        text = lambda t, x, y: {"t": t, "x0": x - 60, "x1": x + 60, "y0": y, "y1": y + 6}  # noqa: E731
        page = [text("E-20401", 300, 33), text("DP HOT SIDE/COLD SIDE: 24.5/24.5 barg", 300, 54), text("DT HOT SIDE/COLD SIDE: 650/650C", 300, 60)]
        self.assertEqual(header_designs([page])["E-20401"], {"design_pressure": "24.5 / 24.5 barg", "design_temperature": "650 / 650 °C"})


class ProcessSheets(unittest.TestCase):
    def test_workbook_keeps_the_study_sheets_and_adds_the_process_sheets(self):
        import tempfile
        from openpyxl import load_workbook
        from hazop.excel_out import write_workbook
        from hazop.process_sheets import PROCESS_SHEETS

        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "process_sheets.xlsx"
            write_workbook(
                out,
                job="sheet-check",
                nodes=[{"node_id": "NODE-1", "name": "Fuel gas", "design_intent": "Supply fuel gas.", "tag": "HBG-5870"}],
                rows=[],
                matrix={"source": "risk_matrix.jpg", "matrix": {"1": {"1": 1}}},
                sources={"pfd": "PFD_Fuel_gas_system.pdf", "pid": "Merged_PIDs.pdf", "spec": "Piping_Spec.xlsx", "matrix": "risk_matrix.jpg"},
            )
            wb = load_workbook(out)
            self.assertEqual(wb.sheetnames[0], "HAZOP Worksheet")
            self.assertIn("Node Summary", wb.sheetnames)
            self.assertIn("Risk Matrix", wb.sheetnames)
            self.assertEqual(wb.sheetnames[-len(PROCESS_SHEETS):], list(PROCESS_SHEETS))
            self.assertEqual(wb["00 Cover"]["A21"].value, "PFD: PFD_Fuel_gas_system.pdf")
            self.assertIn("12 Graph se HAZOP use", wb.sheetnames)
            self.assertIn("apply_kg", str(wb["12 Graph se HAZOP use"]["C5"].value))
            self.assertEqual(wb["01 Documents"]["C4"].value, "PFD_Fuel_gas_system.pdf")
            self.assertEqual(wb["02 Intermediate file"]["B6"].value, "work/<job_id>/kg/hazop_kg.json")

    def test_workbook_includes_this_job_intermediate_files(self):
        import json
        import tempfile
        from openpyxl import load_workbook
        from hazop.excel_out import write_workbook

        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder) / "job"
            (work / "extract").mkdir(parents=True)
            (work / "kg").mkdir()
            (work / "uploads").mkdir()
            (work / "extract" / "hazop_extract.json").write_text(json.dumps({"interpreter": "ocr", "pfd": {"equipment": [{"tag": "HBG-5870"}]}}), encoding="utf-8")
            (work / "kg" / "hazop_kg.json").write_text(json.dumps({"schema_version": "1.0", "paths": {"nodes": []}}), encoding="utf-8")
            (work / "nodes.json").write_text(json.dumps([{"node_id": "NODE-1"}]), encoding="utf-8")
            (work / "summary.json").write_text(json.dumps({"nodes": 1, "rows": 0}), encoding="utf-8")
            (work / "uploads" / "PFD.pdf").write_bytes(b"%PDF")
            (work / "pfd" / "pages").mkdir(parents=True)
            (work / "pfd" / "pages" / "overview.png").write_bytes(b"\x89PNG\r\n\x1a\n")
            out = Path(folder) / "with_intermediate.xlsx"
            write_workbook(
                out,
                job="sheet-check",
                nodes=[{"node_id": "NODE-1", "name": "Fuel gas", "design_intent": "Supply fuel gas.", "tag": "HBG-5870"}],
                rows=[],
                matrix={"source": "risk_matrix.jpg", "matrix": {"1": {"1": 1}}},
                sources={"pfd": "PFD.pdf", "pid": "PID.pdf", "spec": "spec.xlsx", "matrix": "matrix.jpg"},
                work=work,
            )
            wb = load_workbook(out)
            self.assertIn("IF Index", wb.sheetnames)
            files = [wb["IF Index"].cell(r, 1).value for r in range(5, wb["IF Index"].max_row + 1)]
            self.assertEqual(files, ["extract/hazop_extract.json", "kg/hazop_kg.json", "nodes.json", "summary.json"])
            kg_sheet = wb["IF Index"].cell(6, 4).value
            values = {wb[kg_sheet].cell(r, 1).value: wb[kg_sheet].cell(r, 2).value for r in range(4, wb[kg_sheet].max_row + 1)}
            self.assertEqual(values["schema_version"], "1.0")
            self.assertNotIn("uploads/PFD.pdf", files)
            self.assertNotIn("pfd/pages/overview.png", files)
            self.assertFalse(any(name.startswith("IMG") for name in wb.sheetnames))


if __name__ == "__main__":
    unittest.main()

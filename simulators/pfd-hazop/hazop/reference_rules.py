"""How each consequence line of the equipment reference is used in the worksheet.

One rule covers one numbered line of the workbook (line 0 = the "Causes / Consequences of Failure"
fields of that equipment). A rule says which causes and equipment the line applies to, and restates
the line with the tags, fluid and limits of the node.

A line reads as a chain: what changes in the process, leading to what fails, with potential for the end impact.
It takes no credit for safeguards and carries no numbers. The end impact fits the category of the rule.

modes   what happened: starve, lowflow, blocked, plug, trip, open, back, thermal, fire, internal, loss, vent,
        condense, cooling, heat, runaway, overcool, ambient, depress, foreign, fouling, leak, wrong, high, low
c       consequence rank when the fluid is flammable or toxic. Safety lines rank one step lower otherwise.
when    conditions that must all hold. "!" means not. See reference.Context.has.
sg      safeguards of the same workbook section: (text, P&ID tag prefixes that show it is fitted).
        No prefixes means a drawing cannot show it, so the engineer is asked to confirm it.
"""

from __future__ import annotations

from typing import Any, NamedTuple

F_LOW = ("FSLL", "FSL", "FALL", "FAL")
F_HIGH = ("FSHH", "FSH", "FAHH", "FAH")
P_LOW = ("PSLL", "PSL", "PALL", "PAL")
P_HIGH = ("PSHH", "PSH", "PAHH", "PAH")
T_LOW = ("TSLL", "TSL", "TALL", "TAL")
T_HIGH = ("TSHH", "TSH", "TAHH", "TAH")
L_LOW = ("LSLL", "LSL", "LALL", "LAL")
L_HIGH = ("LSHH", "LSH", "LAHH", "LAH")
PD_HIGH = ("PDSHH", "PDSH", "PDAHH", "PDAH", "DPSH", "DPAH")
PD_ANY = PD_HIGH + ("PDI", "PDT", "PDIT", "DPI", "DPT", "DPIT")
RELIEF = ("PSV", "PRV", "TRV", "TSV", "PSE")
CHECK = ("CK", "NRV")
ESDV = ("XV", "SDV", "ESDV")
BDV = ("BDV",)
ANALYSER = ("AT", "AI", "AIT", "AIC", "AE", "AAH", "AAHH", "ASH", "ASHH")
F_CTRL = ("FV", "FCV", "FIC")
P_CTRL = ("PV", "PCV", "PIC")
T_CTRL = ("TV", "TCV", "TIC")
L_CTRL = ("LV", "LCV", "LIC")
VIB = ("VSHH", "VSH", "VAHH", "VAH", "VT", "VI")

SHELL, PLATE, AIR = "HX - Shell & Tube", "HX - Plate & Frame", "HX - Air-Cooled (ACHE)"
BED_COOLER, HAIRPIN = "HX - Fluidized-Bed Cooler", "HX - Double-Pipe Hairpin"
TOWER, CHILLER = "Util - Cooling Tower", "Util - Refrigeration Chiller"
ELECTRIC, FURNACE, BOILER = "Htr - Electric Circulation", "Htr - Fired Heater Furnace", "Util - Packaged Steam Boiler"
FIRED_REACTOR, RTO = "Rx - Steam Methane Reformer", "Trt - Thermal Oxidizer RTO"
FIXED, CFB, CSTR, PFR = "Rx - Fixed-Bed Catalytic", "Rx - Fluidized-Bed Reactor", "Rx - Agitated CSTR", "Rx - Tubular Plug Flow"
TRAY, PACKED, QUENCH, PSA = "Col - Tray Distillation", "Col - Packed Absorber Stripper", "Col - Direct-Contact Quench", "Col - PSA Gas Separator"
KO, TWO_PHASE, THREE_PHASE = "Sep - Gas Scrubber KO Drum", "Sep - Two-Phase Separator", "Sep - Three-Phase FWKO"
TREATER, FILTER, CYCLONE = "Sep - Electrostatic Treater", "Sep - Cartridge Filter Coalescr", "Sep - Cyclone Separator"
CENTRIFUGE, WET_SCRUBBER, CLARIFIER = "Sep - Decanter Centrifuge", "Trt - Wet Flue Gas Scrubber", "Trt - Clarifier Belt Press"
SAND, RO, EDI, DRYER = "Trt - Granular Sand Filter", "Trt - Reverse Osmosis RO", "Trt - EDI Water Polisher", "Trt - Instrument Air Dryer"
PUMP, PD_PUMP, ESP, ROTARY = "Pmp - Centrifugal Pump", "Pmp - Reciprocating PD Pump", "Pmp - Electric Submersible ESP", "Pmp - Rotary Gear Screw Pump"
COMP, RECIP, SCREW, EJECTOR = "Cmp - Centrifugal Compressor", "Cmp - Reciprocating Compressor", "Cmp - Rotary Screw Compressor", "Cmp - Steam Jet Ejector Vacuum"
GAS_TURBINE, STEAM_TURBINE = "Drv - Gas Turbine Expander", "Drv - Steam Turbine Generator"
DRUM, TANK, SPHERE, BIN = "Stg - Pressure Surge Drum", "Stg - Atmospheric Storage Tank", "Stg - Pressurized Sphere Bullet", "Stg - Solids Bin Hopper"
PIG, RACK = "Pip - Pig Launcher Receiver", "Pip - Liquid Loading Rack"
BELT, AUGER, COOLED_SCREW, VIBRATORY = "Sol - Belt Conveyor", "Sol - Screw Conveyor Auger", "Sol - Water-Cooled Screw Conv", "Sol - Vibratory Feeder Screen"
TRUCK, MAGNET, LOADER = "Sol - Truck Dump Weigh Scale", "Sol - Magnetic Tramp Separator", "Sol - Front-End Loader"
SOLIDS_DRYER, MILL, MIXER = "Sol - Convective Solids Dryer", "Sol - Hammermill Comminutor", "Sol - Static In-Line Mixer"
CONTROL, SHUTDOWN, PSV, DISC, FLARE = "Saf - Control Valve", "Saf - Shutdown Blowdown Valve", "Saf - Pressure Safety Valve", "Saf - Rupture Disc PSE", "Saf - Flare Stack System"

TUBULAR = (SHELL, AIR, HAIRPIN, BED_COOLER, CHILLER)
SURFACE = (SHELL, PLATE, AIR, HAIRPIN, BED_COOLER, CHILLER)
FIRED = (FURNACE, BOILER, FIRED_REACTOR, RTO)
COILS = (FURNACE, BOILER, FIRED_REACTOR)
LIQUID_SEPARATORS = (KO, TWO_PHASE, THREE_PHASE, TREATER)
TURBINES = (GAS_TURBINE, STEAM_TURBINE)
MACHINES = (COMP, RECIP, SCREW)
PRESSURE_STORAGE = (DRUM, SPHERE)
CONVEYORS = (BELT, AUGER, COOLED_SCREW, VIBRATORY)

NO, HIGH, REV = "No / Low Flow", "High Flow", "Reverse Flow"
MORE_P, LESS_P, MORE_T, LESS_T = "More Pressure", "Less Pressure", "More Temperature", "Less Temperature"
LEVEL = "Level / Composition"


class Rule(NamedTuple):
    line: int
    modes: tuple[str, ...]
    text: str
    c: int
    cc: str = "Safety"
    types: tuple[str, ...] = ()
    when: tuple[str, ...] = ()
    sg: tuple[tuple[str, tuple[str, ...]], ...] = ()


def R(line: int, modes: str, text: str, c: int, cc: str = "Safety", types: Any = (), when: str = "", sg: Any = ()) -> Rule:
    types = (types,) if isinstance(types, str) else tuple(types)
    return Rule(line, tuple(modes.split()), text, c, cc, types, tuple(when.split()), tuple(sg))


RULES: dict[str, dict[str, list[Rule]]] = {
    "exchanger": {
        NO: [
            R(1, "starve", "Loss of {fluid} flow through {eq}, leading to loss of cooling and high {other} temperature to {other_next}, with potential for {hot_risk}.", 3, types=SURFACE, when="cold !series", sg=[
                ("a low-low flow trip (FSLL) on the {fluid} to {eq} that cuts the heat input", F_LOW),
                ("a high-high temperature trip (TSHH) on the {other} outlet of {eq}", T_HIGH)]),
            R(1, "starve", "Loss of {fluid} flow through {eq}, leading to loss of preheated feed to {next} and loss of {other} flow on the other side, with potential for {lost_end}.", 4, "Asset", SURFACE, "series", [
                ("a low-flow alarm (FSL) on the {fluid} to {eq}", F_LOW)]),
            R(1, "starve", "Loss of {fluid} flow through {eq}, leading to loss of heating and low {other} temperature to {other_next}, with potential for {cold_end}.", 4, "Asset", SURFACE, "hot !coolant !series", [
                ("a low-temperature alarm (TSL) on the {other} outlet of {eq}", T_LOW)]),
            R(1, "starve", "Loss of heating or cooling medium to {eq}, leading to off-temperature {fluid} to {next}, with potential for damage to downstream equipment and personnel injury.", 3, types=SURFACE, when="!cold !hot", sg=[
                ("a low-low flow trip (FSLL) on the {fluid} to {eq}", F_LOW)]),
            R(0, "starve", "Loss of {fluid} flow through {eq}, leading to loss of feed to {next}, with potential for {lost_end}.", 4, "Asset", SURFACE, "hot coolant !series", [
                ("a low-flow alarm (FSL) on the {fluid} through {eq}", F_LOW)]),
            R(0, "starve", "Loss of cooling tower water supply, leading to loss of cooling at condensers, compressors and reactors, with potential for overpressure, loss of containment and personnel injury.", 2, types=TOWER, sg=[
                ("a low-low basin level alarm on {eq}", L_LOW)]),
            R(2, "blocked", "Thermal expansion of blocked-in {fluid} in {eq}, leading to pressure above {des_p} and potential flange or {body} failure. {loc}", 3, types=SURFACE, when="liquid", sg=[
                ("a thermal relief valve (TRV) on the isolatable liquid side of {eq}", RELIEF)]),
            R(3, "lowflow", "Low velocity through {eq}, leading to accelerated fouling of the heat transfer surface and reduced duty, with potential for {foul_end}.", 4, "Asset", SURFACE, sg=[
                ("the minimum-velocity check and cleaning schedule of {eq}", ())]),
        ],
        HIGH: [
            R(1, "open", "High {fluid} velocity through {eq}, leading to flow-induced vibration and potential fatigue failure of tubes. Cross-contamination between the two sides, {impact}.", 3, types=TUBULAR, sg=[
                ("the flow-induced vibration check of {eq} at maximum flow", ())]),
            R(2, "open", "Increased pressure drop across {eq}, leading to reduced pressure available at {next}, with potential for reduced throughput.", 4, "Asset", SURFACE, sg=[
                ("differential-pressure monitoring (PDI/PDT) across {eq}", PD_ANY)]),
            R(3, "open", "Excess {fluid} flow through {eq}, leading to overcooling of {other} to {other_next}, with potential for {cold_end}.", 4, "Asset", SURFACE, "cold !series", [
                ("a flow or temperature control loop that limits the {fluid} to {eq}", F_CTRL + T_CTRL)]),
            R(3, "open", "Excess {fluid} flow through {eq}, leading to insufficient heating and low {fluid} temperature to {next}, with potential for {cold_end}.", 4, "Asset", SURFACE, "cold series", [
                ("a low-temperature alarm (TSL) on the {fluid} outlet of {eq}", T_LOW)]),
            R(3, "open", "Excess {fluid} flow through {eq}, leading to insufficient cooling and high {fluid} temperature to {next}, with potential for {hot_end}.", 3, "Asset", SURFACE, "hot", [
                ("a high-temperature alarm (TSH) on the {fluid} outlet of {eq}", T_HIGH)]),
            R(3, "open", "Excess flow through {eq}, leading to off-temperature {fluid} to {next}, with potential for off-spec product and production loss.", 4, "Asset", SURFACE, "!cold !hot", [
                ("a flow or temperature control loop that limits the {fluid} to {eq}", F_CTRL + T_CTRL)]),
        ],
        REV: [
            R(1, "back", "Backflow of {fluid} from {next} through {eq} toward {prev}, leading to contamination of the supply system by any {other} leaked into it, {impact}.", 2, types=SURFACE, when="sides hazard !series lowside", sg=[
                ("a check valve on the {fluid} inlet of {eq}", CHECK)]),
            R(1, "back", "Backflow of higher-pressure fluid through {eq} toward {prev}, leading to contamination or overpressure of the upstream supply. {loc}", 3, types=SURFACE, when="!sides", sg=[
                ("a check valve on the low-pressure side of {eq}", CHECK)]),
            R(2, "back", "Reverse flow through {eq}, leading to thermal shock and loss of heat transfer duty, with potential for {lost_end}.", 4, "Asset", SURFACE, sg=[
                ("a check valve on each parallel branch of {eq}", CHECK)]),
        ],
        MORE_P: [
            R(1, "internal", "Ingress of high-pressure {hp_fluid} into the {lp_fluid} side of {eq}, leading to overpressure and potential rupture of the {lp_fluid} side. {loc_hp}", 2, types=SURFACE, when="sides weak", sg=[
                ("a relief valve or rupture disc on the {lp_fluid} side of {eq}, sized for an internal rupture", RELIEF),
                ("the design pressure of the {lp_fluid} piping against the {hp_fluid} side pressure (API 521 10/13 rule)", ())]),
            R(1, "internal", "Ingress of high-pressure {hp_fluid} into the {lp_fluid} side of {eq}, leading to potential overpressure of the {lp_fluid} system. {loc_hp}", 2, types=SURFACE, when="sides connected", sg=[
                ("a relief valve or rupture disc on the {lp_fluid} side of {eq}, sized for an internal rupture", RELIEF),
                ("the design pressure of the connected {lp_fluid} piping against the {hp_fluid} side pressure (API 521 10/13 rule)", ())]),
            R(1, "internal", "Ingress of high-pressure {hp_fluid} into the {lp_fluid} side of {eq}, leading to contamination of {lp_fluid} supplied to {lp_next}, {impact_hp}.", 3, types=SURFACE, when="sides mixed", sg=[
                ("an analyser or gas detector on the {lp_fluid} outlet of {eq}", ANALYSER)]),
            R(1, "internal", "Exposure of the low-pressure side of {eq} to high-pressure fluid, leading to overpressure and potential rupture. {loc}", 2, types=SURFACE, when="!sides", sg=[
                ("a relief valve or rupture disc on the low-pressure side of {eq}, sized for an internal rupture", RELIEF)]),
            R(2, "blocked", "Pressure build-up in {eq} with no outlet, {over_p} failure of the {body} or gaskets. {loc_own}", 3, types=SURFACE, sg=[
                ("a high-high pressure trip (PSHH) that isolates the source ahead of {eq}", P_HIGH),
                ("a relief valve (PSV) on {eq}", RELIEF)]),
            R(0, "thermal", "Thermal expansion of trapped {fluid} in {eq}, leading to pressure above {des_p} and potential gasket or {body} failure. {loc_own}", 3, types=SURFACE, when="liquid", sg=[
                ("a thermal relief valve (TRV) on the isolatable liquid side of {eq}", RELIEF)]),
            R(0, "thermal", "Heating of trapped {fluid} in {eq} by the {other_side}, leading to pressure build-up and potential gasket failure. {loc_own}", 3, types=SURFACE, when="gas", sg=[
                ("a relief valve (PSV) on {eq}", RELIEF)]),
        ],
        LESS_P: [
            R(1, "condense", "Condensation of vapour inside {eq}, leading to vacuum and buckling of the {body}, with potential for equipment damage.", 3, "Asset", (SHELL, CHILLER, AIR), sg=[
                ("the full-vacuum rating of {eq}, or a vacuum breaker", ())]),
            R(2, "loss vent valve", "Flashing of {fluid} in {eq}, leading to vapour locking, erosion and loss of heat transfer, with potential for equipment damage.", 4, "Asset", SURFACE, "liquid", [
                ("a low-pressure alarm (PSL) on {eq}", P_LOW)]),
            R(0, "loss vent valve", "Reduced {fluid} flow through {eq}, leading to loss of heat transfer duty and reduced feed to {next}, with potential for {lost_end}.", 4, "Asset", SURFACE, "gas", [
                ("a low-pressure alarm (PSL) on {eq}", P_LOW)]),
        ],
        MORE_T: [
            R(1, "cooling heat", "High temperature in {eq}, {over_t} gasket failure. {loc}", 2, types=SURFACE, sg=[
                ("a high-high temperature trip (TSHH) that cuts the hot side of {eq}", T_HIGH),
                ("the gasket and metal temperature rating of {eq}", ())]),
            R(2, "cooling heat", "Differential thermal expansion in {eq}, leading to tube bowing and leakage at tube joints, with potential for cross-contamination and equipment damage.", 3, "Asset", (SHELL, HAIRPIN, CHILLER), sg=[
                ("the thermal-expansion design and warm-up procedure of {eq}", ())]),
            R(2, "cooling heat", "Thermal cycling of {eq}, leading to relaxation of the plate pack and internal leakage between the {fluid} side and the {other_side}, with potential for cross-contamination and equipment damage.", 3, "Asset", PLATE, sg=[
                ("the warm-up and cool-down rate limits of {eq}", ())]),
            R(3, "cooling heat", "High {hot_fluid} temperature at the outlet of {eq}, leading to excess heat carried to {hot_next}, with potential for {hot_end}.", 3, "Asset", SURFACE, sg=[
                ("a high-temperature alarm (TSH) on the outlet of {eq}", T_HIGH)]),
        ],
        LESS_T: [
            R(1, "overcool", "Freezing of water or condensate in {eq}, leading to blocked channels and cracking of the {body}, with potential for equipment damage.", 3, "Asset", (AIR, CHILLER), "water", [
                ("a low-temperature alarm (TSL) on {eq}", T_LOW)]),
            R(1, "ambient", "Freezing of water or condensate in {eq}, leading to blocked channels and cracking of the {body}, with potential for equipment damage.", 3, "Asset", SURFACE, "water", [
                ("a low-temperature alarm (TSL) on {eq}", T_LOW), ("heat tracing or drain-down of {eq} for cold weather", ())]),
            R(0, "overcool", "Low {cold_fluid} temperature at the outlet of {eq}, leading to insufficient heat carried to {cold_next}, with potential for {feed_end}.", 4, "Asset", SURFACE, sg=[
                ("a low-temperature alarm (TSL) on the outlet of {eq}", T_LOW)]),
            R(2, "depress", "Auto-refrigeration in {eq}, leading to metal temperature below the minimum design metal temperature and potential brittle fracture of the {body}. {loc_own}", 3, types=SURFACE, sg=[
                ("the minimum design metal temperature of {eq} against the depressuring case", ())]),
        ],
        LEVEL: [
            R(1, "foreign", "{corrosive} in the {fluid}, leading to {corrosion}, followed by pinhole leakage in {eq}. Cross-contamination between the two sides, {impact}.", 3, types=SURFACE, sg=[
                ("the metallurgy of {eq} and its inspection plan", ())]),
            R(1, "leak", "Ingress of {hp_fluid} into the {lp_fluid} side of {eq}, leading to contamination of {lp_fluid} supplied to {lp_next}, {impact_hp}.", 2, types=SURFACE, when="sides", sg=[
                ("an analyser or gas detector on the {lp_fluid} outlet of {eq}", ANALYSER)]),
            R(1, "leak", "Cross-contamination between the two sides of {eq}, leading to contaminated {fluid} to {next}, {impact}.", 3, types=SURFACE, when="!sides", sg=[
                ("an analyser on the outlet of {eq}", ANALYSER)]),
            R(2, "fouling wrong", "Fouling of {eq} by {solids}, leading to increased pressure drop and reduced heat transfer, with potential for {foul_end}.", 4, "Asset", SURFACE, sg=[
                ("an upstream strainer or filter for {eq}", ()), ("differential-pressure monitoring (PDI/PDT) across {eq}", PD_ANY)]),
            R(3, "high", "Condensate build-up in {eq}, leading to flooding of the heat transfer surface, loss of duty and high upstream pressure, with potential for equipment damage and personnel injury.", 3, types=(SHELL, AIR, CHILLER), when="condensing", sg=[
                ("condensate level control with a high-level alarm (LSH) on {eq}", L_HIGH + L_CTRL)]),
        ],
    },
    "heater": {
        NO: [
            R(1, "starve", "Loss of {fluid} flow through {eq} {firing}, leading to tube overheating and potential tube rupture. {inside}", 2, types=COILS, sg=[
                ("a low-low flow trip (FSLL) on the {fluid} to {eq} that shuts off the fuel", F_LOW),
                ("a high-high tube temperature trip (TSHH) on {eq}", T_HIGH)]),
            R(0, "starve", "Stagnant {fluid} over energised heating elements of {eq}, leading to sheath overheating and potential sheath burnout. {inside}", 2, types=ELECTRIC, sg=[
                ("a low-low flow trip (FSLL) that cuts power to {eq}", F_LOW), ("a sheath high-high temperature trip (TSHH) on {eq}", T_HIGH)]),
            R(0, "starve", "Loss of {conversion} in {eq}, leading to loss of {made} to {next}, with potential for production loss.", 4, "Asset", FIRED_REACTOR, sg=[]),
            R(2, "airloss", "Fuel-rich conditions in the {firebox} of {eq}, leading to accumulation of unburned fuel and delayed ignition, with potential for explosion and personnel injury.", 2, types=FIRED, sg=[
                ("a low-low combustion-air flow trip (FSLL) on {eq}", F_LOW), ("the purge timer before {eq} is relit", ())]),
            R(3, "fuelloss", "Flame-out in {eq}, leading to accumulation of unburned fuel and ignition on relight, with potential for explosion and personnel injury.", 2, types=FIRED, sg=[
                ("a flame scanner (BSL) that closes the fuel valves of {eq}", ("BSL", "BSLL", "BE", "BAL")), ("the purge timer before {eq} is relit", ())]),
        ],
        HIGH: [
            R(1, "fuelhigh", "Over-firing of {eq}, leading to flame impingement, high tube metal temperature and high {firebox} pressure, with potential for tube rupture, fire and personnel injury.", 2, types=FIRED, sg=[
                ("a high-high fuel pressure trip (PSHH) on {eq}", P_HIGH), ("a high-high tube temperature trip (TSHH) on {eq}", T_HIGH)]),
            R(2, "open", "Excess {fluid} flow through {eq}, leading to increased pressure drop, maldistribution between passes and low outlet temperature, with potential for {slip_end}.", 3, "Asset", (*COILS, ELECTRIC), sg=[
                ("flow control that balances each train of {eq}", F_CTRL), ("a low outlet temperature alarm (TSL) on {eq}", T_LOW)]),
            R(0, "airhigh", "Excess air to the {firebox} of {eq}, leading to low outlet temperature, incomplete {conversion} and flame-out, with potential for production loss.", 3, "Asset", FIRED, sg=[
                ("fuel-air ratio control on {eq}", F_CTRL), ("a flame scanner (BSL) on {eq}", ("BSL", "BSLL", "BE", "BAL"))]),
            R(2, "open", "Reduced residence time in {eq}, leading to high {fluid} slip in the {product} to {slip_to}, {impact_own}.", 3, types=FIRED_REACTOR, when="hazard", sg=[
                ("an outlet composition analyser on {eq}", ANALYSER)]),
        ],
        REV: [
            R(1, "back", "Reverse flow of hot {product} from {next} through {eq}, leading to continued feed to a failed or depressured tube. {inside_out}", 2, types=COILS, sg=[
                ("a check valve and a remote isolation valve on the outlet of {eq}", CHECK), ("emergency depressuring (BDV) of {eq}", BDV)]),
            R(1, "back", "Reverse flow of hot {fluid} through {eq} toward {prev}, leading to potential overheating of upstream equipment. {loc_own}", 3, types=ELECTRIC, sg=[
                ("a check valve on the outlet of {eq}", CHECK)]),
            R(0, "fireback", "Reverse flow of hot exhaust from the {firebox} of {eq} toward {prev}, leading to overheating of upstream equipment, with potential for equipment damage and personnel injury.", 3, types=FIRED, sg=[
                ("a check valve on the {fluid} line to {eq}", CHECK)]),
            R(2, "fuellow", "Flashback of flame into the burner manifold of {eq}, with potential for explosion and personnel injury.", 2, types=FIRED, sg=[
                ("a low-low fuel pressure trip (PSLL) on {eq}", P_LOW)]),
        ],
        MORE_P: [
            R(1, "blocked fouling", "Pressure build-up in the tubes of {eq}, {over_p} tube rupture. {inside}", 2, types=COILS, sg=[
                ("a relief valve (PSV) on the {fluid} side of {eq}", RELIEF), ("a high-high pressure trip (PSHH) ahead of {eq}", P_HIGH)]),
            R(1, "blocked fouling", "Pressure build-up in {eq} with continued heating, {over_p} vessel failure. {loc}", 2, types=ELECTRIC, sg=[
                ("a relief valve (PSV) on {eq}", RELIEF), ("a high-high pressure trip (PSHH) on {eq}", P_HIGH)]),
            R(2, "firebox", "Positive pressure in the {firebox} of {eq}, leading to escape of flame and hot gas through burner openings, with potential for personnel injury.", 2, types=FIRED, sg=[
                ("a high-high firebox pressure trip (PSHH) on {eq}", P_HIGH)]),
        ],
        LESS_P: [
            R(1, "fuellow", "Unstable burner flame in {eq}, leading to flame-out or flashback into the fuel line, with potential for explosion and personnel injury.", 2, types=FIRED, sg=[
                ("a low-low fuel pressure trip (PSLL) with double block and bleed on {eq}", P_LOW)]),
            R(0, "airlow", "Fuel-rich conditions in the {firebox} of {eq}, leading to accumulation of unburned fuel and delayed ignition, with potential for explosion and personnel injury.", 2, types=FIRED, sg=[
                ("a low-low combustion-air pressure or flow trip on {eq}", P_LOW + F_LOW)]),
            R(2, "draft", "Ingress of tramp air through casing leaks of {eq}, leading to reduced efficiency and local flame impingement, with potential for tube damage.", 4, "Asset", FIRED, sg=[
                ("draft or air-side pressure control on {eq}", P_CTRL)]),
            R(0, "loss vent", "Reduced {fluid} flow through {eq} {firing}, leading to overheating and potential failure of {heated}. {inside}", 3, types=(*COILS, ELECTRIC), sg=[
                ("a low-low pressure or flow trip on the {fluid} to {eq}", P_LOW + F_LOW)]),
        ],
        MORE_T: [
            R(1, "heat cooling fouling", "Tube metal temperature in {eq} above {des_t}, leading to accelerated creep and potential tube rupture. {inside}", 2, types=COILS, sg=[
                ("high-high tube and outlet temperature trips (TSHH) that shut off the fuel to {eq}", T_HIGH), ("the creep-life tracking of the tubes of {eq}", ())]),
            R(2, "heat fouling", "Damage to the refractory lining of {eq}, leading to overheating and warping of the outer casing, with potential for structural damage.", 3, "Asset", FIRED, sg=[
                ("infrared surveys of the casing of {eq}", ())]),
            R(0, "heat cooling fouling", "Overheating of the heating elements of {eq}, leading to thermal cracking of {fluid} and potential sheath failure. {inside}", 2, types=ELECTRIC, sg=[
                ("a sheath high-high temperature trip (TSHH) on {eq}", T_HIGH)]),
        ],
        LESS_T: [
            R(1, "ambient", "Acid dew point condensation in the cold end of {eq}, leading to accelerated corrosion, with potential for equipment damage.", 4, "Asset", FIRED, "sulphur", [
                ("a low flue-gas temperature alarm (TSL) on {eq}", T_LOW)]),
            R(2, "heatloss overcool", "Reduced {reactant} in {eq}, leading to {slip} to {slip_to}, with potential production loss.", 3, "Asset", (*COILS, ELECTRIC), sg=[
                ("a low outlet temperature alarm (TSL) on {eq} that protects {next}", T_LOW), ("an outlet composition analyser on {eq}", ANALYSER)]),
        ],
        LEVEL: [
            R(1, "fuelliquid", "Sudden flare-up in {eq}, leading to flame impingement on the tubes, with potential for {firebox} explosion and personnel injury.", 2, types=FIRED, sg=[
                ("a fuel-gas knock-out drum with a high-high level trip (LSHH) ahead of {eq}", L_HIGH)]),
            R(2, "low", "Dry firing of the tubes of {eq}, leading to tube overheating and drum or tube rupture, with potential for explosion and personnel injury.", 1, types=BOILER, sg=[
                ("two independent low-low water level cut-outs (LSLL) on {eq}", L_LOW)]),
            R(2, "high", "Carryover of water from {eq} into the steam header, leading to water hammer and turbine damage, with potential for personnel injury.", 3, types=BOILER, sg=[
                ("a high-level alarm (LSH) on {eq}", L_HIGH)]),
            R(3, "foreign fouling wrong", "{foulant} in {eq}, leading to local hot spots and potential tube burnout. {inside}", 3, types=(*COILS, ELECTRIC), sg=[
                ("feed quality checks and filtration ahead of {eq}", ()), ("tube temperature monitoring on {eq}", T_HIGH + ("TI", "TE", "TT", "TIC"))]),
        ],
    },
    "reactor": {
        NO: [
            R(1, "starve", "Loss of heat removal from {eq}, leading to potential runaway reaction and vessel rupture. {loc}", 2, when="exo", sg=[
                ("a low-low flow trip (FSLL) on the feed and coolant of {eq}", F_LOW), ("bed high-high temperature trips (TSHH) on {eq}", T_HIGH)]),
            R(2, "starve", "Coke formation in {eq}, leading to catalyst deactivation and bed overheating, with potential for catalyst damage and production loss.", 3, "Asset", (FIXED, PFR), "!clean", sg=[
                ("a feed-ratio trip on {eq}", F_LOW)]),
            R(3, "starve", "Loss of fluidisation in {eq}, leading to bed slumping, sintering and local hot spots, with potential for catalyst damage.", 3, "Asset", CFB, sg=[
                ("a standby fluidizing-gas supply for {eq}", ())]),
            R(0, "starve", "Loss of {conversion} in {eq}, leading to loss of {made} to {next}, with potential for production loss.", 4, "Asset", sg=[]),
            R(0, "trip", "Accumulation of unreacted feed in {eq}, leading to potential delayed runaway reaction on restart of agitation. {loc}", 2, types=CSTR, when="exo", sg=[
                ("an agitator-loss trip (SSL) that stops the feed to {eq}", ("SSL", "SSLL", "SAL"))]),
        ],
        HIGH: [
            R(1, "open", "Excess heat generation in {eq} beyond its cooling capacity, leading to potential runaway reaction. {loc}", 2, when="exo", sg=[
                ("a high-high feed flow trip (FSHH) on {eq}", F_HIGH), ("bed high-high temperature trips (TSHH) on {eq}", T_HIGH)]),
            R(2, "open", "High velocity through {eq}, leading to increased bed pressure drop, catalyst attrition and breakthrough of unreacted {fluid} to {slip_to}, with potential for production loss.", 3, "Asset", sg=[
                ("differential-pressure monitoring (PDI/PDT) across {eq}", PD_ANY), ("an outlet analyser on {eq}", ANALYSER)]),
        ],
        REV: [
            R(1, "back", "Reverse flow of high-pressure {fluid} from {eq} into the lower-rated feed or utility line, leading to potential rupture. {loc}", 2, sg=[
                ("a check valve and a fast-acting isolation valve on the feed to {eq}", CHECK)]),
            R(2, "back", "Reversal of circulation between {eq} and its regenerator, leading to mixing of hydrocarbon and air, with potential for explosion and personnel injury.", 1, types=CFB, sg=[
                ("a low differential-pressure trip (PDSL) that closes the slide valves of {eq}", ("PDSL", "PDSLL"))]),
        ],
        MORE_P: [
            R(1, "blocked runaway", "Pressure build-up in {eq}, {over_p} vessel rupture. {loc}", 2, sg=[
                ("a relief valve or rupture disc on {eq} sized for the runaway or blocked-outlet case", RELIEF),
                ("a high-high pressure trip (PSHH) that closes the feed to {eq}", P_HIGH)]),
            R(2, "blocked runaway", "High hydrogen partial pressure in {eq}, leading to accelerated high-temperature hydrogen attack of the shell, with potential for equipment damage.", 3, "Asset", when="hydrogen", sg=[
                ("the shell metallurgy of {eq} against the API RP 941 curves", ())]),
        ],
        LESS_P: [
            R(1, "loss vent valve", "Low reactant partial pressure in {eq}, leading to {aging} and loss of conversion, with potential for production loss.", 3, "Asset", sg=[
                ("a low-pressure alarm (PSL) on {eq}", P_LOW)]),
            R(2, "condense", "Vacuum in {eq}, leading to vessel collapse or air ingress and ignition of catalyst, with potential for fire and personnel injury.", 2, sg=[
                ("nitrogen pressurisation of {eq} during shutdown", ()), ("the full-vacuum rating of {eq}", ())]),
        ],
        MORE_T: [
            R(1, "runaway cooling heat", "Accelerated reaction in {eq}, leading to temperature above {des_t} and potential vessel rupture. {loc}", 2, when="exo", sg=[
                ("independent high-high bed temperature trips (TSHH) that close the feed to {eq}", T_HIGH), ("emergency depressuring (BDV) of {eq}", BDV)]),
            R(2, "runaway cooling heat", "Sintering of catalyst in {eq}, leading to formation of by-products carried to {next}, with potential for off-spec product and catalyst damage.", 3, "Asset", sg=[
                ("bed temperature alarms (TSH) on {eq}", T_HIGH)]),
        ],
        LESS_T: [
            R(1, "heatloss overcool", "Loss of reaction in {eq}, leading to accumulation of unreacted {fluid} and potential runaway on reheating. {loc}", 2, when="exo", sg=[
                ("a low-temperature interlock (TSLL) that stops the feed to {eq}", T_LOW)]),
            R(1, "heatloss overcool", "Reduced {reactant} in {eq}, leading to {slip} to {slip_to}, with potential production loss.", 3, "Asset", when="!exo", sg=[
                ("a low-temperature alarm (TSL) on {eq}", T_LOW)]),
            R(2, "ambient depress", "Pressurisation of {eq} below its minimum design metal temperature, leading to potential brittle fracture. {loc}", 2, sg=[
                ("the minimum pressurising temperature in the start-up procedure of {eq}", ())]),
        ],
        LEVEL: [
            R(1, "foreign wrong", "{poison} in the {fluid} feed to {eq}, leading to catalyst deactivation or side reactions, {impact}.", 3, sg=[
                ("a feed analyser with a high alarm (AAH) ahead of {eq}", ANALYSER), ("a guard bed ahead of {eq}", ())]),
            R(2, "fouling", "Plugging of the catalyst bed in {eq}, leading to channelling, hot spots and high pressure drop, with potential for catalyst damage and production loss.", 3, "Asset", (FIXED, PFR, CFB), sg=[
                ("feed filtration ahead of {eq}", ()), ("differential-pressure monitoring (PDI/PDT) across {eq}", PD_ANY)]),
            R(3, "high", "Overfilling of {eq}, leading to liquid carryover into the overhead system, with potential for loss of containment and personnel injury.", 3, types=CSTR, sg=[("an independent high-high level trip (LSHH) on {eq}", L_HIGH)]),
            R(3, "low", "Exposure of heated coils and agitator in {eq}, leading to overheating, with potential for equipment damage.", 3, "Asset", CSTR, sg=[("an independent low-low level trip (LSLL) on {eq}", L_LOW)]),
        ],
    },
    "column": {
        NO: [
            R(1, "starve", "Loss of reflux, solvent or quench to {eq}, leading to high overhead temperature and pressure and potential overpressure. {loc}", 2, types=(TRAY, PACKED, QUENCH), sg=[
                ("a low-flow trip (FSLL) with standby pump start for {eq}", F_LOW), ("an overhead relief valve (PSV) on {eq} sized for loss of reflux", RELIEF)]),
            R(2, "starve", "Loss of separation in {eq}, leading to contamination of the product with heavy or light ends, with potential for off-spec product.", 3, "Asset", (TRAY, PACKED), sg=[
                ("an outlet purity analyser on {eq}", ANALYSER)]),
            R(0, "starve", "Upset of the adsorption cycle of {eq}, leading to loss of purified gas to {next}, with potential for production loss.", 3, "Asset", PSA, sg=[("a low-flow alarm (FSL) on {eq}", F_LOW)]),
        ],
        HIGH: [
            R(1, "open", "Flooding of the trays or packing of {eq}, leading to high pressure drop and liquid carryover to {next}, with potential for damage to downstream equipment and personnel injury.", 3, types=(TRAY, PACKED, QUENCH), sg=[
                ("a high differential-pressure alarm (PDSH) on {eq}", PD_ANY), ("a high-high level trip (LSHH) on the overhead drum of {eq}", L_HIGH)]),
            R(2, "open", "Overloading of the condenser, reboiler and pumps of {eq}, with potential for off-spec product and production loss.", 4, "Asset", (TRAY, PACKED), sg=[("a high limit on the feed flow control of {eq}", F_CTRL)]),
            R(0, "open", "Overloading of the adsorbent in {eq}, leading to breakthrough of impurities to {next}, {impact}.", 3, types=PSA, sg=[("a product purity analyser on {eq}", ANALYSER)]),
        ],
        REV: [
            R(1, "back", "Backflow into {eq}, leading to flooding, tray damage or overpressure, with potential for equipment damage and personnel injury.", 3, sg=[("check valves on the discharge lines of {eq}", CHECK)]),
            R(2, "back low", "Gas blow-by through the bottom outlet of {eq}, leading to overpressure of the low-pressure vessel downstream. {loc}", 2, types=(TRAY, PACKED, QUENCH), sg=[
                ("a low-low bottoms level trip (LSLL) on {eq}", L_LOW)]),
        ],
        MORE_P: [
            R(1, "blocked cooling heat", "Vapour accumulation in {eq}, {over_p} shell rupture. {loc}", 2, sg=[
                ("overhead relief valves (PSV) on {eq} for the governing API 521 case", RELIEF), ("a high-high pressure trip (PSHH) that cuts the heat to {eq}", P_HIGH)]),
            R(2, "surge", "Flashing of water in the hot bottoms of {eq}, leading to dislodgement of trays or packing, with potential for equipment damage.", 3, "Asset", (TRAY, PACKED, QUENCH), "liquid", [("water draining before start-up of {eq}", ())]),
        ],
        LESS_P: [
            R(1, "condense", "Vacuum in {eq}, leading to potential shell collapse. {loc}", 2, sg=[
                ("minimum-pressure control on {eq}", P_CTRL), ("the full-vacuum rating of {eq}", ())]),
            R(2, "loss vent valve", "High vapour velocity in {eq}, leading to flooding and liquid carryover to {next}, with potential for off-spec product.", 3, "Asset", (TRAY, PACKED, QUENCH), sg=[("a low-pressure alarm (PSL) on {eq}", P_LOW)]),
        ],
        MORE_T: [
            R(1, "heat", "Thermal cracking, coking or solvent degradation in the bottoms of {eq}, leading to fouling of trays or packing, with potential for production loss.", 3, "Asset", (TRAY, PACKED, QUENCH), sg=[("a high-high temperature trip (TSHH) that cuts the heat to {eq}", T_HIGH)]),
            R(2, "cooling heat", "High overhead temperature in {eq}, leading to condenser overload and carryover of heavy or corrosive vapour to {next}, with potential for equipment damage and personnel injury.", 3, sg=[("an overhead high-high temperature trip (TSHH) on {eq}", T_HIGH)]),
        ],
        LESS_T: [
            R(1, "overcool ambient", "Deposition of salts or {deposit} at the top of {eq}, leading to plugging and under-deposit corrosion, with potential for equipment damage.", 3, "Asset", sg=[("a low overhead temperature alarm (TSL) on {eq}", T_LOW)]),
            R(2, "heatloss overcool", "Weeping of trays in {eq}, leading to off-spec bottoms product and cavitation of the bottoms pump, with potential for equipment damage.", 3, "Asset", (TRAY, PACKED), sg=[("bottoms temperature control on {eq}", T_CTRL)]),
        ],
        LEVEL: [
            R(1, "high", "Flooding of the reboiler return and lower trays of {eq}, leading to hydraulic hammer, with potential for tray damage.", 3, "Asset", (TRAY, PACKED, QUENCH), sg=[("a high-high bottoms level trip (LSHH) on {eq}", L_HIGH)]),
            R(1, "low", "Gas blow-by from {eq} to low-pressure equipment, leading to overpressure. {loc}", 2, types=(TRAY, PACKED, QUENCH), sg=[("a low-low bottoms level trip (LSLL) on {eq}", L_LOW)]),
            R(2, "foreign", "Foaming of solvent in {eq}, leading to liquid carryover to {next} and poor acid gas removal, {impact}.", 3, types=PACKED, sg=[("solvent filtration and anti-foam injection for {eq}", ())]),
            R(3, "foreign wrong", "Flashing of free water in the hot bottoms of {eq}, leading to a pressure surge and damage to internals, with potential for loss of containment and personnel injury.", 2, types=(TRAY, QUENCH), sg=[("feed water removal and monitoring ahead of {eq}", ())]),
            R(0, "foreign wrong", "Poisoning of the adsorbent in {eq}, leading to breakthrough of impurities to {next}, {impact}.", 2, types=PSA, sg=[("a product purity analyser on {eq}", ANALYSER)]),
        ],
    },
    "separator": {
        NO: [
            R(1, "blocked", "Liquid accumulation in {eq}, leading to liquid carryover with the gas to {next}, with potential for damage to downstream rotating equipment and personnel injury.", 2, types=LIQUID_SEPARATORS, sg=[
                ("an independent high-high level trip (LSHH) on {eq}", L_HIGH)]),
            R(2, "blocked", "Pressure build-up in {eq} up to the upstream shut-in pressure, leading to potential overpressure. {loc}", 3, when="pressurised", sg=[
                ("a high-high pressure trip (PSHH) that closes the inlet of {eq}", P_HIGH), ("a relief valve (PSV) on {eq} sized for a blocked outlet", RELIEF)]),
            R(0, "starve", "Loss of {fluid} flow through {eq}, leading to loss of feed to {next}, with potential for {lost_end}.", 4, "Asset", sg=[]),
            R(0, "plug", "High differential pressure across {eq}, leading to reduced {fluid} flow to {next} and collapse of filter elements, with potential for {dirty_end}.", 3, "Asset", FILTER, sg=[
                ("a high differential-pressure alarm or trip (PDSH) on {eq}", PD_HIGH), ("a standby filter for online changeover of {eq}", ())]),
            R(0, "plug", "High differential pressure across {eq}, leading to reduced flow to {next} and breakthrough of solids, with potential for off-spec product.", 3, "Asset", (SAND, RO, EDI, DRYER), sg=[
                ("a high differential-pressure alarm (PDSH) on {eq}", PD_HIGH)]),
        ],
        HIGH: [
            R(1, "open", "Flow above the separation capacity of {eq}, leading to liquid carryover to {next}, with potential for damage to downstream equipment and personnel injury.", 3, types=(*LIQUID_SEPARATORS, CYCLONE, CENTRIFUGE, CLARIFIER, WET_SCRUBBER), sg=[
                ("a high-high level trip (LSHH) on {eq}", L_HIGH)]),
            R(2, "open", "High differential pressure across {eq}, leading to collapse of filter elements and carryover of debris to {next}, with potential for {dirty_end}.", 3, "Asset", (FILTER, SAND, RO, EDI, DRYER), sg=[
                ("a high differential-pressure alarm or trip (PDSH) on {eq}", PD_HIGH)]),
        ],
        REV: [
            R(1, "back low", "Gas blow-by through the liquid outlet of {eq}, leading to overpressure of the low-pressure system downstream. {loc}", 2, types=LIQUID_SEPARATORS, sg=[
                ("a low-low level trip (LSLL) that closes the liquid outlet of {eq}", L_LOW)]),
            R(2, "back", "Backflow of {fluid} from {next} into {eq} while opened for maintenance, {impact_own}.", 2, sg=[
                ("double block and bleed isolation of {eq}", ()), ("a check valve on the outlet of {eq}", CHECK)]),
            R(0, "back", "Reverse flow through {eq}, leading to carryover of collected solids back to {prev}, with potential for fouling of upstream equipment.", 4, "Asset", (FILTER, SAND, DRYER), sg=[
                ("a check valve on the outlet of {eq}", CHECK)]),
        ],
        MORE_P: [
            R(1, "blocked valve", "Pressure build-up in {eq}, {over_p} rupture of the shell or closure. {loc}", 2, when="pressurised", sg=[
                ("a relief valve (PSV) on {eq}", RELIEF), ("a high-high pressure trip (PSHH) that closes the inlet of {eq}", P_HIGH)]),
            R(2, "closure", "Sudden release of trapped pressure from {eq}, leading to ejection of the closure, with potential for fatal injury.", 1, types=FILTER, when="pressurised", sg=[
                ("a mechanical interlock that stops {eq} being opened under pressure", ()), ("a depressuring and isolation checklist for {eq}", ())]),
        ],
        LESS_P: [
            R(1, "loss vent valve", "Rapid depressurisation of {eq}, leading to flashing, foaming and liquid carryover, with potential for equipment damage and personnel injury.", 3, types=LIQUID_SEPARATORS, sg=[
                ("a low-pressure trip (PSL) that closes the inlet of {eq}", P_LOW)]),
            R(2, "condense", "Vacuum in {eq}, leading to shell collapse, with potential for equipment damage.", 3, "Asset", sg=[
                ("the full-vacuum rating of {eq}, or a vacuum breaker", ())]),
            R(0, "loss vent valve", "Reduced {fluid} flow through {eq}, leading to reduced feed to {next}, with potential for {lost_end}.", 4, "Asset", (FILTER, CYCLONE, SAND, RO, EDI, DRYER, CENTRIFUGE, WET_SCRUBBER, CLARIFIER), sg=[
                ("a low-pressure alarm (PSL) on {eq}", P_LOW)]),
        ],
        MORE_T: [
            R(1, "cooling heat", "High {fluid} temperature in {eq}, leading to degradation of seals and filter elements and potential seal failure. {loc}", 3, types=(FILTER, SAND, DRYER, RO, EDI), sg=[
                ("a high-high temperature trip (TSHH) ahead of {eq}", T_HIGH), ("the seal and element temperature rating of {eq} against {des_t}", ())]),
            R(1, "cooling heat", "High temperature in {eq}, leading to increased flashing and reduced separation efficiency, with potential for off-spec product.", 3, "Asset", (*LIQUID_SEPARATORS, CYCLONE, CENTRIFUGE, CLARIFIER), sg=[
                ("a high-temperature alarm (TSH) ahead of {eq}", T_HIGH)]),
            R(2, "cooling heat", "High temperature in {eq}, leading to failure of the lining or overheating of the transformer. {loc}", 2, types=(WET_SCRUBBER, TREATER), sg=[
                ("a high-high temperature trip (TSHH) with emergency quench on {eq}", T_HIGH)]),
        ],
        LESS_T: [
            R(1, "overcool ambient", "Formation of {deposit} in {eq}, leading to plugging and reduced flow to {next}, with potential for production loss.", 3, "Asset", when="condensable", sg=[
                ("a low-temperature alarm (TSL) on {eq}", T_LOW), ("heat tracing of {eq} and its drains", ())]),
            R(0, "overcool ambient", "Condensation of {fluid} in {eq}, leading to wetting of filter elements and liquid carryover to {next}, with potential for reduced filtration efficiency.", 4, "Asset", (FILTER, DRYER), "gas !condensable", [
                ("a low-temperature alarm (TSL) ahead of {eq}", T_LOW)]),
            R(2, "depress ambient", "Metal temperature of {eq} below its minimum design metal temperature, leading to potential brittle fracture. {loc}", 2, sg=[
                ("the minimum design metal temperature of {eq}", ())]),
        ],
        LEVEL: [
            R(1, "high", "High liquid level in {eq}, leading to liquid carryover into the gas outlet to {next}, with potential for damage to downstream equipment and personnel injury.", 2, types=LIQUID_SEPARATORS, sg=[("an independent high-high level trip (LSHH) on {eq}", L_HIGH)]),
            R(1, "low", "Loss of liquid seal in {eq}, leading to gas blow-by and overpressure of the downstream system. {loc}", 2, types=LIQUID_SEPARATORS, sg=[("an independent low-low level trip (LSLL) on {eq}", L_LOW)]),
            R(2, "fouling", "Accumulation of solids in {eq}, leading to buried internals, plugged level taps and under-deposit corrosion, with potential for equipment damage.", 3, "Asset", LIQUID_SEPARATORS, sg=[("flushing of the level taps of {eq}", ())]),
            R(3, "foreign wrong", "Contamination of the feed to {eq}, leading to loss of separation efficiency or damage to media, with potential for off-spec product.", 3, "Asset", (*LIQUID_SEPARATORS, RO, EDI, SAND, CLARIFIER, CENTRIFUGE, WET_SCRUBBER), sg=[
                ("an outlet quality analyser with automatic divert on {eq}", ANALYSER)]),
            R(0, "fouling wrong", "Plugging of {eq} by {solids}, leading to high differential pressure and element failure, with potential for {dirty_end}.", 3, "Asset", FILTER, sg=[
                ("a high differential-pressure alarm (PDSH) on {eq}", PD_HIGH), ("element changeout at the maker's differential-pressure limit for {eq}", ())]),
            R(0, "foreign", "Wetting of the filter media in {eq}, leading to carryover of mist and solids to {next}, with potential for {dirty_end}.", 3, "Asset", FILTER, sg=[
                ("liquid removal ahead of {eq}", ())]),
            R(0, "fouling foreign", "Overloading of {eq} with solids or liquid, leading to carryover to {next}, with potential for {dirty_end}.", 3, "Asset", (CYCLONE, DRYER), sg=[("a differential-pressure alarm (PDSH) on {eq}", PD_HIGH)]),
        ],
    },
    "pump": {
        NO: [
            R(1, "blocked", "Operation of {eq} against a closed discharge, leading to rapid overpressure and potential rupture of the casing or discharge piping. {loc}", 2, types=(PD_PUMP, ROTARY), sg=[
                ("a full-flow relief valve (PSV) ahead of the first discharge block valve of {eq}", RELIEF), ("a high discharge pressure trip (PSHH) on {eq}", P_HIGH)]),
            R(1, "blocked", "Deadheading of {eq}, leading to heating and vaporisation of {fluid} and potential seal failure. {loc}", 2, types=(PUMP, ESP), sg=[
                ("a minimum-flow recycle line on {eq}", ("FV", "FCV", "RO", "ARV")), ("a high casing temperature or discharge pressure trip on {eq}", P_HIGH + T_HIGH)]),
            R(2, "starve", "Dry running of {eq}, leading to overheating and seizure of bearings, seal and rotor and potential seal failure. {loc}", 2, sg=[
                ("a low suction pressure trip (PSL) on {eq}", P_LOW), ("a low-low suction vessel level trip (LSLL) that stops {eq}", L_LOW)]),
            R(0, "trip", "Loss of {fluid} circulation, leading to loss of feed to {next}, with potential for production loss.", 3, "Asset", sg=[("a standby pump with auto-start for {eq}", ())]),
        ],
        HIGH: [
            R(1, "open", "Operation of {eq} beyond its best efficiency point, leading to cavitation, impeller erosion and motor overload, with potential for equipment damage.", 3, "Asset", (PUMP, ESP), sg=[
                ("a flow control valve or orifice that limits run-out of {eq}", F_CTRL), ("a motor overload trip on {eq}", ())]),
            R(2, "open", "Excess {fluid} flow from {eq}, leading to overfilling of {next} or erosion of piping. {loc}", 3, sg=[("a high-high level trip (LSHH) on the vessel fed by {eq}", L_HIGH)]),
        ],
        REV: [
            R(1, "back", "Reverse flow of high-pressure {fluid} through {eq}, leading to reverse rotation and overpressure of the suction side. {loc}", 2, sg=[
                ("a non-slam discharge check valve on {eq}", CHECK), ("the suction-side pressure rating of {eq}", ())]),
        ],
        MORE_P: [
            R(1, "blocked valve", "Pressure build-up at the discharge of {eq}, {over_p} failure of the seal, gaskets or discharge piping. {loc}", 2, sg=[
                ("a discharge relief valve (PSV) on {eq}", RELIEF), ("a high discharge pressure trip (PSHH) on {eq}", P_HIGH)]),
            R(2, "blocked valve", "Pressure pulsation at the discharge of {eq}, leading to fatigue cracking of the discharge piping. {loc}", 3, types=PD_PUMP, sg=[("the pulsation dampener pre-charge of {eq}", ())]),
        ],
        LESS_P: [
            R(1, "loss valve", "Low suction pressure at {eq}, leading to cavitation, vibration and seal wear, with potential for equipment damage.", 3, "Asset", sg=[
                ("a low suction pressure trip (PSL) on {eq}", P_LOW), ("vibration monitoring on {eq}", VIB)]),
            R(2, "vent loss", "Air ingress into the suction of {eq}, leading to vapour locking and formation of a flammable mixture in the casing, with potential for explosion and personnel injury.", 2, when="flammable", sg=[("positive pressure on the suction vessel of {eq}", ())]),
        ],
        MORE_T: [
            R(1, "heat cooling", "High {fluid} temperature at {eq}, leading to cavitation and seal degradation, with potential for equipment damage.", 3, "Asset", sg=[("seal-flush cooling on {eq}", ())]),
            R(2, "heat cooling", "Overheating of the bearings or casing of {eq}, leading to potential seal failure. {loc}", 2, sg=[("bearing and casing high temperature trips (TSHH) on {eq}", T_HIGH)]),
        ],
        LESS_T: [
            R(1, "overcool ambient", "Increased viscosity or freezing of {fluid} in {eq}, leading to motor overload, loss of suction or casing cracking, with potential for equipment damage.", 3, "Asset", sg=[
                ("heat tracing of {eq} and its suction line", ()), ("a low-temperature alarm (TSL) on {eq}", T_LOW)]),
            R(2, "ambient depress", "Low casing temperature of {eq}, leading to potential brittle fracture. {loc}", 3, sg=[("the casing material and minimum temperature of {eq}", ())]),
        ],
        LEVEL: [
            R(1, "foreign", "Gas entrainment in {fluid}, leading to gas locking of {eq} and dry running of the seal, with potential for equipment damage.", 3, "Asset", sg=[("a motor underload trip on {eq}", ())]),
            R(2, "fouling wrong", "Solids in the {fluid} to {eq}, leading to erosion of the impeller and damage to the seal, with potential for equipment damage.", 3, "Asset", sg=[("a suction strainer on {eq}", ())]),
            R(3, "low", "Vortexing at the suction of {eq}, leading to cavitation, with potential for equipment damage.", 3, "Asset", sg=[("a low-low suction level trip (LSLL) for {eq}", L_LOW)]),
        ],
    },
    "compressor": {
        NO: [
            R(1, "starve blocked", "Surge in {eq}, leading to flow reversal, high vibration and potential failure of the rotor and seals. {loc}", 2, types=COMP, sg=[
                ("an anti-surge recycle valve on {eq}", ("FV", "FCV", "ASV", "UV")), ("a high-high vibration trip (VSHH) on {eq}", VIB)]),
            R(1, "blocked", "Operation of {eq} against a closed discharge, leading to rapid rise in pressure and temperature and potential casing or cylinder failure. {loc}", 2, types=(RECIP, SCREW), sg=[
                ("a discharge relief valve (PSV) ahead of the block valve of {eq}", RELIEF), ("a discharge high-high pressure trip (PSHH) on {eq}", P_HIGH)]),
            R(0, "starve", "Loss of suction flow to {eq}, leading to high compression ratio and high discharge temperature, with potential for equipment damage.", 3, "Asset", (RECIP, SCREW), sg=[
                ("a low suction pressure trip (PSL) on {eq}", P_LOW)]),
            R(2, "lube", "Loss of lubrication or sealing in {eq}, leading to rapid failure of bearings or seals. {loc}", 2, types=(*MACHINES, *TURBINES), sg=[
                ("a low lube-oil pressure trip (PSLL) with standby pump start on {eq}", P_LOW)]),
            R(3, "starve", "Loss of motive steam or fuel to {eq}, leading to loss of the driven service, with potential for production loss.", 3, "Asset", (EJECTOR, *TURBINES), sg=[("a low supply pressure alarm (PSL) on {eq}", P_LOW)]),
            R(0, "trip", "Loss of {fluid} supply from {eq} to {next}, with potential for {lost_end}.", 3, "Asset", sg=[("a low discharge flow or pressure alarm downstream of {eq}", F_LOW + P_LOW)]),
        ],
        HIGH: [
            R(1, "open", "Operation of {eq} in choke, leading to blade vibration, loss of head and driver overload, with potential for equipment damage.", 3, "Asset", COMP, sg=[
                ("a high-high vibration trip (VSHH) on {eq}", VIB), ("a driver power limit on {eq}", ())]),
            R(0, "open", "Overloading of the driver of {eq}, leading to loss of compression, with potential for production loss.", 3, "Asset", (RECIP, SCREW), sg=[("a driver overload trip on {eq}", ())]),
            R(2, "open", "Overspeed of {eq}, leading to rotor burst through the casing, with potential for fatal injury.", 1, types=TURBINES, sg=[("independent overspeed trips (SSHH) on {eq}", ("SSHH", "SSH", "SAHH"))]),
        ],
        REV: [
            R(1, "back", "Reverse flow of high-pressure {fluid} through {eq}, leading to reverse rotation and overpressure of the suction side. {loc}", 2, types=(*MACHINES, *TURBINES), sg=[
                ("a non-slam discharge check valve on {eq}", CHECK), ("a discharge isolation valve that closes when {eq} trips", ESDV)]),
            R(2, "back", "Backflow of hotwell water through {eq} into the hot vacuum column, leading to explosive flashing, with potential for personnel injury.", 1, types=EJECTOR, sg=[("an anti-backflow valve on the suction of {eq}", CHECK)]),
        ],
        MORE_P: [
            R(1, "blocked valve fouling", "Pressure build-up at the discharge of {eq}, {over_p} rupture of the casing or piping. {loc}", 2, types=MACHINES, sg=[
                ("a discharge relief valve (PSV) on {eq}", RELIEF), ("a discharge high-high pressure trip (PSHH) on {eq}", P_HIGH)]),
            R(2, "blocked", "High exhaust pressure at {eq}, leading to overheating and rupture of the exhaust casing, with potential for steam release and personnel injury.", 2, types=STEAM_TURBINE, sg=[("an exhaust high-high pressure trip (PSHH) on {eq}", P_HIGH)]),
        ],
        LESS_P: [
            R(1, "loss valve", "High compression ratio across {eq}, leading to high discharge temperature, with potential for equipment damage.", 3, "Asset", MACHINES, sg=[("a low suction pressure trip (PSL) on {eq}", P_LOW)]),
            R(1, "loss valve", "Air ingress into the suction of {eq}, leading to formation of a flammable mixture, with potential for explosion and personnel injury.", 2, types=MACHINES, when="flammable", sg=[("an oxygen analyser on the suction of {eq}", ANALYSER)]),
            R(2, "lube", "Insufficient lubrication in {eq}, leading to bearing and rotor failure, with potential for equipment damage.", 3, "Asset", (*MACHINES, *TURBINES), sg=[("a low lube-oil pressure trip (PSLL) on {eq}", P_LOW)]),
        ],
        MORE_T: [
            R(1, "heat cooling", "High discharge temperature at {eq}, leading to ignition of lubricant or seizure of the rotor, with potential for fire and personnel injury.", 2, sg=[
                ("a discharge high-high temperature trip (TSHH) on {eq}", T_HIGH), ("cooling-flow monitoring for {eq}", F_LOW + ("FI", "FT"))]),
            R(2, "lube", "Overheating of the bearings of {eq}, leading to shaft rubbing and ignition, with potential for fire and personnel injury.", 2, types=(*MACHINES, *TURBINES), sg=[("bearing temperature trips (TSHH) on {eq}", T_HIGH)]),
        ],
        LESS_T: [
            R(1, "overcool ambient", "Condensation in the suction of {eq}, leading to ingress of liquid slugs or formation of {deposit}, with potential for equipment damage.", 3, "Asset", (*MACHINES, GAS_TURBINE), sg=[
                ("a suction knock-out drum with a high-high level trip (LSHH) ahead of {eq}", L_HIGH)]),
            R(2, "depress", "Chilling of the casing and piping of {eq}, leading to potential brittle fracture. {loc}", 2, types=MACHINES, sg=[("the minimum design metal temperature of {eq} for blowdown", ())]),
        ],
        LEVEL: [
            R(1, "foreign high", "Ingress of a liquid slug into {eq}, leading to failure of blades, cylinders or rods. {loc}", 2, types=(*MACHINES, *TURBINES), sg=[("a suction drum high-high level trip (LSHH) for {eq}", L_HIGH)]),
            R(2, "wrong", "Shift in the operating curve of {eq}, leading to surge or driver overload, with potential for equipment damage.", 3, "Asset", COMP, sg=[("gas composition compensation in the anti-surge control of {eq}", ())]),
            R(3, "fouling", "Erosion, cracking or fouling of the blades of {eq}, with potential for equipment damage.", 3, "Asset", sg=[("suction filtration for {eq}", ()), ("vibration monitoring on {eq}", VIB)]),
        ],
    },
    "storage": {
        NO: [
            R(1, "blocked starve", "Blockage of the vent or line of {eq}, leading to overpressure during filling or vacuum collapse during emptying. {loc}", 2, types=TANK, sg=[
                ("a pressure-vacuum relief valve on {eq}", ("PVRV", "PVSV", "PSV"))]),
            R(2, "blocked", "Deadheading of the pump serving {eq}, leading to potential seal or line failure. {loc}", 2, types=(TANK, SPHERE, RACK, DRUM), when="liquid", sg=[("a high discharge pressure trip (PSH) on the pump serving {eq}", P_HIGH)]),
            R(2, "starve", "Loss of blanket gas in {eq}, leading to air ingress and formation of a flammable mixture, with potential for explosion and personnel injury.", 2, types=TANK, when="flammable", sg=[("a low blanket-gas pressure alarm (PSL) on {eq}", P_LOW)]),
            R(0, "starve", "Falling level in {eq}, leading to dry running or gas ingress at {next}, with potential for equipment damage and production loss.", 3, "Asset", (DRUM, SPHERE, TANK), sg=[("a low-low level trip (LSLL) on {eq}", L_LOW)]),
            R(0, "blocked", "Accumulation in {eq}, leading to overpressure or liquid overflow into the vapour header. {loc}", 2, types=DRUM, sg=[("a relief valve (PSV) on {eq}", RELIEF), ("a high-high level trip (LSHH) on {eq}", L_HIGH)]),
            R(0, "starve blocked", "Bridging of solids in {eq}, leading to loss of feed to {next}, with potential for production loss.", 3, "Asset", BIN, sg=[("a flow aid and level probe on {eq}", ())]),
            R(0, "blocked", "Trapped gas and high differential pressure across a stuck pig in {eq}, with potential for sudden release and personnel injury.", 2, types=PIG, sg=[("a pressure indication on the barrel of {eq}", ("PI", "PT", "PIT"))]),
        ],
        HIGH: [
            R(1, "open", "Overfilling of {eq}, leading to a spill and formation of a vapour cloud, with potential for explosion and personnel injury.", 1, types=(TANK, SPHERE, RACK), when="flammable", sg=[
                ("an independent high-high level trip (LSHH) that closes the fill valve of {eq}", L_HIGH)]),
            R(1, "open", "Overfilling of {eq}, leading to carryover to {next}, with potential for equipment damage and personnel injury.", 3, types=(DRUM, TANK, BIN), sg=[("an independent high-high level trip (LSHH) on {eq}", L_HIGH)]),
            R(2, "open", "Build-up of static charge in {eq}, leading to ignition of vapours, with potential for fire and personnel injury.", 2, types=(TANK, RACK), when="flammable liquid", sg=[("submerged filling, a low initial rate and earthing at {eq}", ())]),
        ],
        REV: [
            R(1, "back", "Backflow of pressurised {fluid} from {eq} into the lower-rated transfer line or an open trap. {loc}", 2, sg=[
                ("a remote isolation valve on the nozzle of {eq}", ESDV), ("a check valve on the transfer line of {eq}", CHECK)]),
            R(2, "back", "Reverse siphoning or drive-away at {eq}, leading to a spill on the loading area. {loc}", 2, types=(RACK, TANK), when="liquid", sg=[("breakaway couplings on the loading arms at {eq}", ())]),
        ],
        MORE_P: [
            R(1, "thermal fire", "Heating of overfilled {eq}, leading to overpressure and boiling liquid expanding vapour explosion, with potential for fatal injury.", 1, types=SPHERE, sg=[
                ("fire-sized relief valves (PSV) on {eq}", RELIEF), ("water deluge on {eq}", ())]),
            R(1, "thermal", "Pressure rise in {eq} toward {des_p}, leading to potential rupture. {loc}", 2, types=(DRUM, TANK), sg=[
                ("a relief valve (PSV) on {eq}", RELIEF)]),
            R(1, "blocked valve", "Pressure build-up in {eq}, {over_p} rupture. {loc}", 2, types=(DRUM, TANK, BIN), sg=[
                ("a relief valve (PSV) on {eq}", RELIEF), ("a high-high pressure trip (PSHH) on {eq}", P_HIGH)]),
            R(2, "closure blocked", "Sudden release of trapped pressure from {eq}, leading to ejection of the door, with potential for fatal injury.", 1, types=PIG, sg=[("a mechanical interlock on the door of {eq}", ())]),
        ],
        LESS_P: [
            R(1, "loss condense valve", "Vacuum in {eq}, leading to shell collapse. {loc}", 2, types=TANK, sg=[("a pressure-vacuum relief valve on {eq}", ("PVRV", "PVSV")), ("blanket-gas pressure control on {eq}", P_CTRL)]),
            R(2, "vent", "Chilling of {eq}, leading to potential brittle fracture of the shell. {loc}", 1, types=SPHERE, sg=[("the minimum design metal temperature of {eq}", ())]),
            R(0, "condense", "Vacuum in {eq}, leading to shell collapse, with potential for equipment damage and personnel injury.", 3, types=DRUM, sg=[("the full-vacuum rating of {eq}", ())]),
            R(0, "loss vent valve", "Flashing of liquid in {eq}, leading to loss of feed to {next}, with potential for production loss.", 3, "Asset", (DRUM, SPHERE), sg=[("a low-pressure alarm (PSL) on {eq}", P_LOW)]),
        ],
        MORE_T: [
            R(1, "fire heat", "Boiling of the contents of {eq} and weakening of the unwetted shell, leading to boilover or vessel rupture, with potential for fire escalation and personnel injury.", 1, types=(TANK, SPHERE, DRUM), when="flammable", sg=[
                ("fire-sized relief valves (PSV) on {eq}", RELIEF), ("water deluge and fireproofing of {eq}", ())]),
            R(1, "fire heat", "Rise in vapour pressure in {eq} toward {des_p}, leading to overpressure, with potential for equipment damage and personnel injury.", 3, types=(TANK, SPHERE, DRUM), when="!flammable", sg=[("a high-temperature alarm (TSH) on {eq}", T_HIGH)]),
            R(2, "heat", "Self-heating of stored solids in {eq}, leading to smouldering and dust explosion, with potential for personnel injury.", 1, types=BIN, sg=[("CO and temperature probes with nitrogen inerting in {eq}", ANALYSER)]),
        ],
        LESS_T: [
            R(1, "ambient overcool", "Freezing of water in the drains or vent of {eq}, leading to a blocked vent or cracked nozzle. {loc}", 2, types=(TANK, SPHERE, DRUM), when="liquid", sg=[("heat tracing of the drains and vent of {eq}", ())]),
            R(2, "ambient overcool", "Solidification of the contents of {eq}, leading to loss of transfer, with potential for production loss.", 4, "Asset", (TANK, RACK), "liquid", [("a heating coil with temperature control in {eq}", T_CTRL)]),
        ],
        LEVEL: [
            R(1, "high", "Overfilling of {eq}, leading to a spill or carryover. {loc}", 1, types=(TANK, SPHERE, RACK), sg=[("an independent high-high level trip (LSHH) on {eq}", L_HIGH)]),
            R(1, "low", "Cavitation of the export pump or landing of the floating roof of {eq}, leading to formation of a vapour space, with potential for fire and personnel injury.", 2, types=(TANK, SPHERE), sg=[("an independent low-low level trip (LSLL) on {eq}", L_LOW)]),
            R(0, "high", "Liquid overflow from {eq} into the vapour outlet to {next}, with potential for damage to downstream equipment and personnel injury.", 2, types=DRUM, sg=[("a high-high level trip (LSHH) on {eq}", L_HIGH)]),
            R(0, "low", "Gas blow-by from {eq} or dry running of the downstream pump. {loc}", 2, types=DRUM, sg=[("a low-low level trip (LSLL) on {eq}", L_LOW)]),
            R(2, "foreign wrong", "{corrosive} in {eq}, leading to {corrosion} of the bottom. {loc}", 3, types=(TANK, SPHERE, DRUM), sg=[("the internal inspection plan of {eq}", ())]),
            R(3, "fouling foreign", "Ignition of pyrophoric iron sulphide scale or dust in {eq}, with potential for fire, explosion and personnel injury.", 2, types=(PIG, TANK, BIN), sg=[("nitrogen purge and wetting before {eq} is opened", ())]),
        ],
    },
    "solids": {
        NO: [
            R(1, "starve blocked plug trip", "Bridging or jamming of solids in {eq}, leading to loss of feed to {next} and motor burnout or frictional heating, with potential for fire and personnel injury.", 3, types=(*CONVEYORS, MILL, SOLIDS_DRYER, MAGNET, TRUCK, LOADER), sg=[
                ("a zero-speed switch (SSL) and plugged-chute switch on {eq}", ("SSL", "SSLL", "SAL"))]),
            R(2, "starve", "Loss of the solids plug seal in {eq}, leading to blowback of hot reactor gas into the feed hopper, with potential for fire and personnel injury.", 1, types=AUGER, sg=[("a purge gas barrier with a high-pressure trip on {eq}", P_HIGH)]),
            R(3, "starve", "Discharge of hot solids from {eq}, leading to ignition in the downstream bin, with potential for fire and personnel injury.", 2, types=COOLED_SCREW, sg=[("a low-low cooling-water flow trip (FSLL) on {eq}", F_LOW)]),
            R(0, "starve lowflow", "Poor mixing in {eq}, leading to off-spec {fluid} to {next}, with potential for production loss.", 3, "Asset", MIXER, sg=[("a low-flow alarm (FSL) on {eq}", F_LOW)]),
        ],
        HIGH: [
            R(1, "open", "Overfeeding of {eq}, leading to jamming, spillage and frictional heating, with potential for fire and personnel injury.", 3, types=(*CONVEYORS, MILL, MAGNET, SOLIDS_DRYER, TRUCK, LOADER), sg=[("a metered feed rate and motor overload trip for {eq}", ())]),
            R(2, "open", "High pressure drop across {eq}, leading to breakage of internal elements carried to {next}, with potential for equipment damage.", 3, "Asset", MIXER, sg=[("differential-pressure monitoring (PDI/PDSH) across {eq}", PD_ANY)]),
        ],
        REV: [
            R(1, "back", "Backflow of hot reactor gas through {eq} into the open hopper, with potential for fire, explosion and personnel injury.", 1, types=AUGER, sg=[("a fast isolation valve and purge on {eq}", ESDV)]),
            R(2, "back", "Backflow of {fluid} into the chemical dosing line at {eq}, leading to contamination or rupture of the additive tank, with potential for personnel injury.", 3, types=MIXER, sg=[("a check valve on the injection line at {eq}", CHECK)]),
            R(0, "back", "Rollback of loaded {eq}, with potential for equipment damage and personnel injury.", 3, types=BELT, sg=[("a backstop on {eq}", ())]),
        ],
        MORE_P: [
            R(1, "blocked fire valve", "Dust explosion inside {eq}, leading to casing rupture and escalation to nearby equipment, with potential for fatal injury.", 1, types=(MILL, SOLIDS_DRYER, *CONVEYORS), sg=[("explosion vents and isolation on {eq}", ())]),
            R(2, "blocked thermal", "Thermal expansion of blocked-in cooling water in the jacket of {eq}, leading to jacket rupture, with potential for personnel injury.", 3, types=COOLED_SCREW, sg=[("a thermal relief valve (TRV) on the jacket of {eq}", RELIEF)]),
            R(2, "blocked", "Hydraulic overpressure or hose burst on {eq}, leading to drop of the raised platform, with potential for fatal injury.", 1, types=TRUCK, sg=[("velocity fuses and hydraulic relief on {eq}", RELIEF)]),
            R(0, "blocked valve", "Pressure build-up in {eq}, {over_p} flange failure. {loc}", 3, types=MIXER, sg=[("the pressure rating of {eq}", ())]),
        ],
        LESS_P: [
            R(1, "loss condense valve", "Air ingress into {eq}, leading to high oxygen content and dust or vapour explosion, with potential for personnel injury.", 1, types=(SOLIDS_DRYER, COOLED_SCREW, AUGER), sg=[("an oxygen analyser with nitrogen boost on {eq}", ANALYSER)]),
            R(2, "loss vent valve", "Loss of dust collection at {eq}, leading to release of combustible dust into the work area, with potential for fire and personnel exposure.", 2, types=(*CONVEYORS, MILL, TRUCK), sg=[("dust-collection airflow monitoring at {eq}", ())]),
        ],
        MORE_T: [
            R(1, "heat cooling", "Ignition of solids in {eq} by a hot bearing, belt slip or hot gas, leading to dust explosion, with potential for personnel injury.", 1, types=(*CONVEYORS, MILL, SOLIDS_DRYER), sg=[("spark detection with water deluge on {eq}", ()), ("bearing and outlet high-high temperature trips (TSHH) on {eq}", T_HIGH)]),
            R(2, "heat cooling", "Discharge of hot solids from {eq}, leading to belt damage or ignition in the downstream silo, with potential for fire and personnel injury.", 2, types=(COOLED_SCREW, SOLIDS_DRYER), sg=[("a solids outlet high-high temperature trip (TSHH) on {eq}", T_HIGH)]),
        ],
        LESS_T: [
            R(1, "ambient overcool", "Freezing and bridging of wet solids in {eq}, leading to loss of flow to {next}, with potential for production loss.", 4, "Asset", (*CONVEYORS, TRUCK, LOADER), sg=[("heated enclosures for {eq}", ())]),
            R(2, "ambient overcool heatloss", "Increased viscosity of {fluid} in {eq}, leading to poor blending, with potential for off-spec product.", 4, "Asset", MIXER, sg=[("heat tracing of the additive line at {eq}", ())]),
        ],
        LEVEL: [
            R(1, "foreign", "Carryover of tramp metal through {eq} into the mill, leading to sparking and dust explosion, with potential for personnel injury.", 1, types=(MAGNET, MILL, *CONVEYORS), sg=[("a metal detector that stops the feed to {eq}", ())]),
            R(2, "wrong", "Blinding of screens in {eq} by wet solids or formation of explosive fines from over-dried solids, with potential for dust explosion and personnel injury.", 3, types=(VIBRATORY, SOLIDS_DRYER, *CONVEYORS), sg=[("a moisture analyser on {eq}", ANALYSER)]),
            R(3, "fouling", "Accumulation of dust around {eq}, leading to secondary dust explosion, with potential for personnel injury.", 1, types=(*CONVEYORS, MILL, SOLIDS_DRYER, TRUCK), sg=[("dust housekeeping around {eq}", ())]),
            R(0, "foreign wrong fouling", "Plugging of {eq} or drift in the dosing ratio, leading to off-spec {fluid} to {next}, with potential for production loss.", 3, "Asset", MIXER, sg=[("an outlet analyser on {eq}", ANALYSER)]),
        ],
    },
    "valve": {
        NO: [
            R(1, "starve blocked", "Loss of flow through {valve}, leading to pressure build-up upstream and overheating of dependent equipment, with potential for equipment damage and personnel injury.", 3, types=(CONTROL, SHUTDOWN), sg=[("the fail-safe position of {valve}", ())]),
            R(2, "starve blocked", "Failure of {eq} to relieve on demand, leading to overpressure and rupture of the protected vessel, with potential for fatal injury.", 1, types=(PSV, DISC), sg=[("periodic testing of {eq}", ())]),
            R(3, "starve", "Air ingress into {eq} or loss of pilot flame, leading to an internal explosion or release of unburned {fluid}, with potential for personnel injury.", 1, types=FLARE, sg=[("a low purge flow alarm (FSL) on {eq}", F_LOW), ("pilot flame detection on {eq}", ("BSL", "BE", "BAL", "TI", "TE"))]),
        ],
        HIGH: [
            R(1, "open", "Exposure of {down} to full upstream pressure through {valve}, {over_down} rupture of downstream equipment. {loc}", 3, types=CONTROL, sg=[("a relief valve (PSV) downstream of {valve} sized for its full-open flow", RELIEF)]),
            R(2, "open", "Relief load above the capacity of {eq}, leading to high backpressure and excessive heat radiation, with potential for personnel injury.", 1, types=(FLARE, PSV, SHUTDOWN), when="own", sg=[("the flare network hydraulic check for {eq}", ())]),
        ],
        REV: [
            R(1, "back", "Reverse leakage through {valve}, leading to pressurisation of isolated upstream equipment. {loc}", 2, types=(CONTROL, SHUTDOWN), sg=[("the shut-off class and stroke testing of {valve}", ())]),
            R(2, "back", "Air ingress into {eq}, leading to formation of a flammable mixture in the flare header, with potential for explosion and personnel injury.", 1, types=FLARE, sg=[("a liquid seal and purge gas on {eq}", F_LOW)]),
        ],
        MORE_P: [
            R(1, "blocked valve", "High backpressure on {eq}, leading to failure to open at set pressure or chattering and seat damage, with potential for vessel overpressure and personnel injury.", 1, types=PSV, sg=[("the inlet and backpressure check of {eq}", ())]),
            R(2, "blocked valve", "Trapped pressure between {eq} and its relief valve, leading to an opening pressure above the vessel rating, with potential for vessel rupture and personnel injury.", 1, types=DISC, sg=[("a pressure indication in the space after {eq}", ("PI", "PT", "PSH"))]),
        ],
        LESS_P: [
            R(1, "airfail", "{air_fail}, with potential for production loss.", 3, "Asset", (CONTROL, SHUTDOWN), sg=[("a low instrument-air pressure alarm (PSL) and backup receiver", P_LOW)]),
            R(2, "condense", "Vacuum on {eq}, leading to premature buckling and unintended relief, with potential for loss of containment and personnel injury.", 3, types=DISC, sg=[("the vacuum support of {eq}", ())]),
        ],
        MORE_T: [
            R(1, "fire", "Fire damage to the soft seats of {valve}, leading to passing and escalation of the fire, with potential for personnel injury.", 2, types=(CONTROL, SHUTDOWN), sg=[("the fire-safe certificate of {valve}", ())]),
            R(2, "heat fire", "High relieving temperature at {eq}, leading to premature burst or cracking, with potential for loss of containment and personnel injury.", 2, types=(DISC, FLARE), sg=[("the relieving temperature on the datasheet of {eq}", ())]),
        ],
        LESS_T: [
            R(1, "letdown", "Joule-Thomson cooling of {fluid} across {valve}, leading to potential brittle fracture of downstream piping or plugging by {deposit}. {loc_own}", 3, types=(CONTROL, SHUTDOWN, PSV), when="gas", sg=[("the minimum temperature rating of the pipe after {valve}", ())]),
            R(2, "ambient", "Freezing of the liquid seal of {eq}, leading to blockage of the emergency relief path, with potential for overpressure and personnel injury.", 1, types=FLARE, sg=[("heat tracing of the seal drum of {eq}", ())]),
        ],
        LEVEL: [
            R(1, "high", "Liquid carryover from the knock-out drum of {eq}, leading to burning liquid rainout, with potential for fire and personnel injury.", 1, types=FLARE, sg=[("a high-high level trip (LSHH) on the knock-out drum of {eq}", L_HIGH)]),
            R(2, "foreign fouling", "Plugging or spring damage in {eq}, leading to failure to relieve and overpressure, with potential for personnel injury.", 1, types=(PSV, DISC), sg=[("a rupture disc under {eq} in fouling service", ())]),
            R(3, "fouling", "Cavitation or flashing in {valve}, leading to trim erosion and piping vibration, with potential for fatigue damage.", 3, "Asset", CONTROL, "liquid", [("the anti-cavitation trim of {valve}", ())]),
        ],
    },
}


# Causes other than valve tags, by family and deviation: (mode, text, types, when).
CAUSES: dict[str, dict[str, list[tuple[str, str, tuple[str, ...], str]]]] = {
    "exchanger": {
        MORE_P: [
            ("internal", "Tube rupture in {eq} joins the high-pressure and low-pressure sides.", TUBULAR, ""),
            ("internal", "Plate or gasket failure in {eq} joins the high-pressure and low-pressure sides.", (PLATE,), ""),
            ("thermal", "{Fluid} is blocked in at {eq} while the other side stays hot.", SURFACE, "!hot"),
        ],
        LESS_P: [("condense", "Steam-out or sudden cooling condenses vapour inside {eq}.", (SHELL, CHILLER, AIR), "")],
        MORE_T: [
            ("cooling", "Cold-side flow to {eq} is lost, or its surface is fouled.", SURFACE, "!series"),
            ("cooling", "The surface of {eq} is fouled, so the {other} is not cooled enough.", SURFACE, "cold series"),
            ("heat", "The hot stream enters {eq} above its normal temperature.", SURFACE, ""),
        ],
        LESS_T: [
            ("overcool", "Cold-side flow to {eq} is too high, or its hot-side flow is lost.", SURFACE, "!series"),
            ("overcool", "{Fluid} flow to {eq} is too high, or its surface is fouled.", SURFACE, "cold series"),
            ("ambient", "Low ambient temperature or loss of heat tracing at {eq}.", SURFACE, "water"),
            ("depress", "{eq} is depressured quickly.", SURFACE, "gas pressurised chill"),
        ],
        "As Well As": [
            ("leak", "Corrosion or gasket damage lets the two sides of {eq} leak into each other.", SURFACE, ""),
            ("foreign", "Corrosive contaminants enter {eq} with the {fluid}.", SURFACE, ""),
        ],
        "Other Than": [("wrong", "Dirty or off-spec {fluid} enters {eq}.", SURFACE, "")],
    },
    "heater": {
        NO: [
            ("airloss", "Combustion air to {eq} is lost.", FIRED, "burner"),
            ("fuelloss", "Fuel to {eq} is lost and the flame goes out.", FIRED, "burner"),
        ],
        HIGH: [("fuelhigh", "The fuel control valve of {eq} fails open.", FIRED, "burner")],
        REV: [("fuellow", "Fuel pressure to {eq} falls below the burner back-pressure.", FIRED, "burner")],
        MORE_P: [
            ("fouling", "{debris} blocks the tubes of {eq}.", (*COILS, ELECTRIC), ""),
            ("firebox", "The exhaust path of {eq} is closed or a tube bursts on the fire side.", FIRED, "burner"),
        ],
        LESS_P: [
            ("fuellow", "Fuel supply pressure to {eq} is low.", FIRED, "burner"),
            ("draft", "The exhaust fan or damper of {eq} pulls too much draft.", (FURNACE, BOILER, RTO), "burner"),
        ],
        MORE_T: [
            ("heat", "Temperature control of {eq} fails and it is over-fired.", FIRED, ""),
            ("heat", "The power controller of {eq} sticks at full power.", (ELECTRIC,), ""),
            ("cooling", "{Fluid} flow to {eq} falls while {heat_source}.", (*COILS, ELECTRIC), ""),
        ],
        LESS_T: [("heatloss", "The heat supply to {eq} is lost or too low.", (*COILS, ELECTRIC), ""), ("ambient", "{eq} runs at low load with cool flue gas.", FIRED, "sulphur burner")],
        "As Well As": [
            ("foreign", "Catalyst poison or fouling material enters {eq} with the {fluid}.", (*COILS, ELECTRIC), ""),
            ("fuelliquid", "Liquid enters {eq} with the fuel gas.", FIRED, "burner"),
        ],
        "Other Than": [("wrong", "Off-spec {fluid} enters {eq}.", (*COILS, ELECTRIC), "")],
    },
    "reactor": {
        NO: [("trip", "The agitator of {eq} stops.", (CSTR,), "")],
        MORE_P: [("runaway", "A runaway reaction generates gas and vapour in {eq}.", (), "exo")],
        LESS_P: [("condense", "Vapour condenses in {eq} during shutdown cooling.", (), "")],
        MORE_T: [("runaway", "A feed spike or poor flow distribution starts a hot spot in {eq}.", (), "exo"), ("cooling", "Cooling or quench to {eq} is lost.", (), "exo"), ("heat", "Feed enters {eq} above its normal temperature.", (), "")],
        LESS_T: [("heatloss", "Feed preheat to {eq} is lost.", (), ""), ("ambient", "{eq} is pressurised before it is warm.", (), "")],
        "As Well As": [("foreign", "Catalyst poison enters {eq} with the {fluid}.", (), ""), ("fouling", "Solids or gum enter {eq} with the {fluid}.", (FIXED, PFR, CFB), "")],
        "Other Than": [("wrong", "The wrong feed or feed ratio enters {eq}.", (), "")],
    },
    "column": {
        MORE_P: [("cooling", "Overhead cooling of {eq} is lost.", (), ""), ("heat", "The reboiler of {eq} overheats.", (TRAY, PACKED), ""), ("surge", "A water slug enters the hot bottoms of {eq}.", (TRAY, PACKED, QUENCH), "liquid")],
        LESS_P: [("condense", "Vapour over-condenses in {eq}.", (), "")],
        MORE_T: [("heat", "The reboiler of {eq} gives too much heat.", (TRAY, PACKED), ""), ("cooling", "Reflux or overhead cooling of {eq} is lost.", (), "")],
        LESS_T: [("overcool", "Overhead cooling of {eq} is too high.", (), ""), ("heatloss", "Reboiler heat to {eq} is lost.", (TRAY, PACKED), "")],
        "As Well As": [("foreign", "Water, oil or surfactant enters {eq} with the feed.", (), "")],
        "Other Than": [("wrong", "Off-spec feed enters {eq}.", (), "")],
    },
    "separator": {
        MORE_P: [("closure", "{eq} is opened for element changeout while it is still under pressure.", (FILTER,), "pressurised")],
        LESS_P: [("condense", "Steam-out or cooling condenses vapour inside {eq}.", LIQUID_SEPARATORS, "")],
        MORE_T: [("heat", "{Fluid} reaches {eq} above its normal temperature because {prev} is upset.", (), "")],
        LESS_T: [("overcool", "{Fluid} reaches {eq} below its normal temperature.", (), "!veryhot"), ("depress", "{eq} is depressured quickly.", (), "gas pressurised chill")],
        "As Well As": [
            ("fouling", "Catalyst dust or solids from {prev} load {eq}.", (FILTER, CYCLONE), ""),
            ("foreign", "Moisture or liquid enters {eq} with the {fluid}.", (FILTER, DRYER), ""),
            ("foreign", "Surfactant, oxidant or oil enters {eq} with the feed.", (*LIQUID_SEPARATORS, RO, EDI, SAND, CLARIFIER, CENTRIFUGE, WET_SCRUBBER), ""),
        ],
        "Other Than": [("wrong", "Off-spec {fluid} enters {eq}.", (FILTER, *LIQUID_SEPARATORS, RO, EDI, SAND, CLARIFIER), "")],
    },
    "pump": {
        LESS_P: [("loss", "The suction strainer of {eq} plugs or its suction vessel runs low.", (), "")],
        MORE_T: [("heat", "The {fluid} reaches {eq} hot, or a bearing of {eq} runs hot.", (), "")],
        LESS_T: [("ambient", "Low ambient temperature or loss of heat tracing at {eq}.", (), "")],
        "As Well As": [("foreign", "Gas or vapour is carried into {eq}.", (), ""), ("fouling", "Sand or solids enter {eq}.", (), "")],
        "Other Than": [("wrong", "The wrong or a dirty liquid enters {eq}.", (), "")],
    },
    "compressor": {
        NO: [("lube", "Lube oil or seal gas to {eq} is lost.", (*MACHINES, *TURBINES), "")],
        MORE_P: [("fouling", "The cooler or discharge line after {eq} fouls.", MACHINES, "")],
        LESS_P: [("loss", "The suction filter of {eq} plugs or its suction supply falls.", MACHINES, ""), ("lube", "Lube-oil pressure to {eq} falls.", (*MACHINES, *TURBINES), "")],
        MORE_T: [("cooling", "Cooling of {eq} is lost or its suction is hot.", (), ""), ("lube", "A bearing of {eq} loses lubrication.", (*MACHINES, *TURBINES), "")],
        LESS_T: [("overcool", "Suction gas to {eq} is colder than intended.", (*MACHINES, GAS_TURBINE), ""), ("depress", "{eq} is blown down quickly.", MACHINES, "pressurised chill")],
        "As Well As": [("foreign", "Liquid is carried into the suction of {eq}.", (*MACHINES, *TURBINES), ""), ("fouling", "Dust or corrosive gas enters {eq}.", (), "")],
        "Other Than": [("wrong", "The gas composition at {eq} changes.", (COMP,), "")],
    },
    "storage": {
        MORE_P: [("closure", "{eq} is opened with pressure trapped inside.", (PIG,), ""), ("thermal", "The contents of {eq} are heated while it is blocked in.", (SPHERE, DRUM, TANK), "")],
        LESS_P: [("condense", "{eq} is pumped out quickly or cooled by rain.", (TANK, DRUM), "")],
        MORE_T: [("heat", "Hot rundown enters {eq} or its contents self-heat.", (), "")],
        LESS_T: [("ambient", "Low ambient temperature or loss of heat tracing at {eq}.", (), "")],
        "As Well As": [("foreign", "Water or corrosive material collects in {eq}.", (), "")],
        "Other Than": [("wrong", "The wrong material is sent to {eq}.", (TANK, SPHERE, DRUM), "")],
    },
    "solids": {
        MORE_T: [("heat", "A bearing, belt or hot-gas control of {eq} overheats.", (), "")],
        LESS_T: [("ambient", "Low ambient temperature at {eq}.", (), "")],
        "As Well As": [("foreign", "Tramp metal or stones enter {eq}.", (), ""), ("fouling", "Dust builds up around {eq}.", (), "")],
        "Other Than": [("wrong", "Feed to {eq} is too wet or too dry.", (), "")],
    },
    "valve": {
        MORE_T: [("fire", "Fire reaches {eq}.", (), "")],
        LESS_T: [("ambient", "Low ambient temperature at {eq}.", (), "")],
        "As Well As": [("foreign", "Corrosive or fouling material reaches {eq}.", (), "")],
    },
}

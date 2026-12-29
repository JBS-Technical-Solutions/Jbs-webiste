"""How each consequence line of the equipment reference is used in the worksheet.

One rule covers one numbered line of the workbook (line 0 = the "Causes / Consequences of Failure"
fields of that equipment). A rule says which causes and equipment the line applies to, and restates
the line with the tags, fluid and limits of the node.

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
            R(1, "starve", "{eq} loses its {fluid} flow, so the {other} is no longer cooled. It leaves {eq} hot and the temperature excursion reaches {other_next}.", 3, types=SURFACE, when="cold !series", sg=[
                ("a low-low flow trip (FSLL) on the {fluid} to {eq} that cuts the heat input", F_LOW),
                ("a high-high temperature trip (TSHH) on the {other} outlet of {eq}", T_HIGH)]),
            R(1, "starve", "{eq} loses its {fluid} flow, so {next} loses its preheated feed. The {other} comes from the same stream, so that side of {eq} stops as well.", 4, "Asset", SURFACE, "series", [
                ("a low-flow alarm (FSL) on the {fluid} to {eq}", F_LOW)]),
            R(1, "starve", "{eq} loses its {fluid} flow, so the {other} is not heated and reaches {other_next} cold.", 4, "Asset", SURFACE, "hot !coolant !series", [
                ("a low-temperature alarm (TSL) on the {other} outlet of {eq}", T_LOW)]),
            R(1, "starve", "{eq} loses its heating or cooling medium, so its outlet temperature moves away from {op_t} and the excursion reaches {next}.", 3, types=SURFACE, when="!cold !hot", sg=[
                ("a low-low flow trip (FSLL) on the {fluid} to {eq}", F_LOW)]),
            R(0, "starve", "Flow of {fluid} through {eq} stops, so {next} loses its feed.", 4, "Asset", SURFACE, "hot coolant !series", [
                ("a low-flow alarm (FSL) on the {fluid} through {eq}", F_LOW)]),
            R(0, "starve", "Loss of cooling-tower water removes cooling from the condensers, compressors and reactors it serves, and they can trip on high pressure.", 2, types=TOWER, sg=[
                ("a low-low basin level alarm on {eq}", L_LOW)]),
            R(2, "blocked", "Liquid {fluid} blocked in at {eq} is heated and expands. Pressure can exceed {des_p} and rupture a flange or the {body}.", 3, types=SURFACE, when="liquid", sg=[
                ("a thermal relief valve (TRV) on the isolatable liquid side of {eq}", RELIEF)]),
            R(3, "lowflow", "Low velocity through {eq} speeds up fouling and scaling, so its heat-transfer duty falls over time.", 4, "Asset", SURFACE, sg=[
                ("the minimum-velocity check and cleaning schedule of {eq}", ())]),
        ],
        HIGH: [
            R(1, "open", "High {fluid} velocity causes flow-induced vibration and fretting of the tubes in {eq}. Tubes can fail by fatigue and leak between the two sides.", 3, types=TUBULAR, sg=[
                ("the flow-induced vibration check of {eq} at maximum flow", ())]),
            R(2, "open", "Pressure drop across {eq} rises and the extra flow can overload {prev} or lift a relief device.", 4, "Asset", SURFACE, sg=[
                ("differential-pressure monitoring (PDI/PDT) across {eq}", PD_ANY)]),
            R(3, "open", "Excess {fluid} over-cools the {other} in {eq}, so {other_next} receives it below the intended temperature.", 4, "Asset", SURFACE, "cold !series", [
                ("a flow or temperature control loop that limits the {fluid} to {eq}", F_CTRL + T_CTRL)]),
            R(3, "open", "Excess {fluid} leaves {eq} below its intended temperature, so {next} receives cold {fluid}.", 4, "Asset", SURFACE, "cold series", [
                ("a low-temperature alarm (TSL) on the {fluid} outlet of {eq}", T_LOW)]),
            R(3, "open", "Excess {fluid} leaves {eq} without enough cooling, so {next} receives it above the intended temperature.", 3, "Asset", SURFACE, "hot", [
                ("a high-temperature alarm (TSH) on the {fluid} outlet of {eq}", T_HIGH)]),
            R(3, "open", "Over-heating or over-cooling in {eq} sends off-temperature {fluid} to {next}.", 4, "Asset", SURFACE, "!cold !hot", [
                ("a flow or temperature control loop that limits the {fluid} to {eq}", F_CTRL + T_CTRL)]),
        ],
        REV: [
            R(1, "back", "With an internal leak in {eq}, {hp_fluid} at higher pressure flows back into the {lp_fluid} system and can release {hazard} where that system is open.", 2, types=SURFACE, when="sides hazard", sg=[
                ("a check valve on the {lp_fluid} side of {eq}", CHECK),
                ("a gas or conductivity detector on the {lp_fluid} return from {eq}", ANALYSER)]),
            R(1, "back", "Higher-pressure fluid flows back through {eq} into the lower-pressure supply and contaminates it.", 3, types=SURFACE, when="!sides", sg=[
                ("a check valve on the low-pressure side of {eq}", CHECK)]),
            R(2, "back", "Reverse flow through {eq} causes thermal shock and removes the counter-current driving force, so the duty is lost.", 4, "Asset", SURFACE, sg=[
                ("a check valve on each parallel branch of {eq}", CHECK)]),
        ],
        MORE_P: [
            R(1, "internal", "{hp_fluid} at {hp_p} enters the {lp_fluid} side, which normally runs at {lp_p}. The {lp_fluid} side can rupture and release {hazard}.", 2, types=SURFACE, when="sides weak", sg=[
                ("a relief valve or rupture disc on the {lp_fluid} side of {eq}, sized for an internal rupture", RELIEF),
                ("the design pressure of the {lp_fluid} piping against {hp_p} (API 521 10/13 rule)", ())]),
            R(1, "internal", "{hp_fluid} at {hp_p} enters the {lp_fluid} side, which normally runs at {lp_p}. {eq} is rated for it, but the {lp_fluid} piping and equipment connected to {eq} can rupture and release {hazard}.", 2, types=SURFACE, when="sides connected", sg=[
                ("a relief valve or rupture disc on the {lp_fluid} side of {eq}, sized for an internal rupture", RELIEF),
                ("the design pressure of the connected {lp_fluid} piping against {hp_p} (API 521 10/13 rule)", ())]),
            R(1, "internal", "{hp_fluid} leaks into the {lp_fluid} and is carried to {lp_next}. Both sides of {eq} are rated for {hp_p}, so the leak contaminates the {lp_fluid} but does not rupture {eq}.", 3, types=SURFACE, when="sides mixed", sg=[
                ("an analyser or gas detector on the {lp_fluid} outlet of {eq}", ANALYSER)]),
            R(1, "internal", "The low-pressure side of {eq} is exposed to the high-pressure fluid and can rupture and release {hazard}.", 2, types=SURFACE, when="!sides", sg=[
                ("a relief valve or rupture disc on the low-pressure side of {eq}, sized for an internal rupture", RELIEF)]),
            R(2, "blocked", "Upstream pressure stays on {eq} with no outlet. {over_p} the {body} or a gasket can fail and release {own_hazard}.", 3, types=SURFACE, sg=[
                ("a high-high pressure trip (PSHH) that isolates the source ahead of {eq}", P_HIGH),
                ("a relief valve (PSV) on {eq}", RELIEF)]),
            R(0, "thermal", "Trapped liquid in {eq} expands and pressure can exceed {des_p}. A gasket or the {body} can leak {own_hazard}.", 3, types=SURFACE, when="liquid", sg=[
                ("a thermal relief valve (TRV) on the isolatable liquid side of {eq}", RELIEF)]),
            R(0, "thermal", "{Fluid} trapped in {eq} is heated by the {other_side}. Pressure rises towards {des_p} and a gasket can leak {own_hazard}.", 3, types=SURFACE, when="gas", sg=[
                ("a relief valve (PSV) on {eq}", RELIEF)]),
        ],
        LESS_P: [
            R(1, "condense", "Vapour condenses inside {eq} and pulls a vacuum. If {eq} is not rated for full vacuum, the {body} can buckle.", 3, "Asset", (SHELL, CHILLER, AIR), sg=[
                ("the full-vacuum rating of {eq}, or a vacuum breaker", ())]),
            R(2, "loss vent valve", "Low pressure makes the liquid {fluid} flash in {eq}, which causes vapour locking, erosion and loss of heat transfer.", 4, "Asset", SURFACE, "liquid", [
                ("a low-pressure alarm (PSL) on {eq}", P_LOW)]),
            R(0, "loss vent valve", "Low pressure cuts the {fluid} flow through {eq}, so its duty is lost and {next} is short of feed.", 4, "Asset", SURFACE, "gas", [
                ("a low-pressure alarm (PSL) on {eq}", P_LOW)]),
        ],
        MORE_T: [
            R(1, "cooling heat", "{over_t} a gasket can blow out and spray hot {hazard}, with a fire or burn hazard.", 2, types=SURFACE, sg=[
                ("a high-high temperature trip (TSHH) that cuts the hot side of {eq}", T_HIGH),
                ("the gasket and metal temperature rating of {eq}", ())]),
            R(2, "cooling heat", "Uneven thermal expansion bows the tubes of {eq} and loosens the tube joints, so the two sides leak into each other.", 3, "Asset", (SHELL, HAIRPIN, CHILLER), sg=[
                ("the thermal-expansion design and warm-up procedure of {eq}", ())]),
            R(2, "cooling heat", "Thermal cycling relaxes the plate pack of {eq}, so its gaskets or plates leak between the {fluid} and the {other}.", 3, "Asset", PLATE, sg=[
                ("the warm-up and cool-down rate limits of {eq}", ())]),
            R(3, "cooling heat", "{hot_fluid} leaves {eq} too hot and reaches {hot_next} above the intended temperature.", 3, "Asset", SURFACE, sg=[
                ("a high-temperature alarm (TSH) on the outlet of {eq}", T_HIGH)]),
        ],
        LESS_T: [
            R(1, "overcool", "Water or condensate freezes in {eq}, plugs the channels and can crack the {body}.", 3, "Asset", (AIR, CHILLER), "water", [
                ("a low-temperature alarm (TSL) on {eq}", T_LOW)]),
            R(1, "ambient", "Water or condensate freezes in {eq}, plugs the channels and can crack the {body}.", 3, "Asset", SURFACE, "water", [
                ("a low-temperature alarm (TSL) on {eq}", T_LOW), ("heat tracing or drain-down of {eq} for cold weather", ())]),
            R(0, "overcool", "The outlet of {eq} is colder than intended, so {next} receives off-temperature {fluid}.", 4, "Asset", SURFACE, sg=[
                ("a low-temperature alarm (TSL) on the outlet of {eq}", T_LOW)]),
            R(2, "depress", "Expanding {fluid} cools the metal of {eq}. Below its minimum design metal temperature the {body} can crack in a brittle way under pressure.", 3, types=SURFACE, sg=[
                ("the minimum design metal temperature of {eq} against the depressuring case", ())]),
        ],
        LEVEL: [
            R(1, "foreign", "Chlorides, H2S, CO2 or oxygen in the {fluid} cause pitting and stress-corrosion cracking of {eq}, and pinhole leaks mix the two sides.", 3, types=SURFACE, sg=[
                ("the metallurgy of {eq} and its inspection plan", ())]),
            R(1, "leak", "{hp_fluid} enters the {lp_fluid} through the leak in {eq} and is carried to {lp_next}. It can release {hazard} there.", 2, types=SURFACE, when="sides", sg=[
                ("an analyser or gas detector on the {lp_fluid} outlet of {eq}", ANALYSER)]),
            R(1, "leak", "The leak in {eq} mixes the two streams, so {next} receives contaminated {fluid}.", 3, types=SURFACE, when="!sides", sg=[
                ("an analyser on the outlet of {eq}", ANALYSER)]),
            R(2, "fouling wrong", "Solids or deposits foul {eq}. Its pressure drop rises, hot spots form and the unit can need an unplanned shutdown.", 4, "Asset", SURFACE, sg=[
                ("an upstream strainer or filter for {eq}", ()), ("differential-pressure monitoring (PDI/PDT) across {eq}", PD_ANY)]),
            R(3, "high", "Condensate builds up and floods the surface of {eq}, so its duty is lost and upstream pressure rises.", 3, types=(SHELL, AIR, CHILLER), when="condensing", sg=[
                ("condensate level control with a high-level alarm (LSH) on {eq}", L_HIGH + L_CTRL)]),
        ],
    },
    "heater": {
        NO: [
            R(1, "starve", "Loss of {fluid} flow while {heat_source} removes the cooling from the tubes of {eq}. Tube metal overheats fast and can rupture, feeding {hazard} into the fire side.", 2, types=COILS, sg=[
                ("a low-low flow trip (FSLL) on the {fluid} to {eq} that shuts off the fuel", F_LOW),
                ("a high-high tube temperature trip (TSHH) on {eq}", T_HIGH)]),
            R(0, "starve", "Stagnant {fluid} over the live heating elements of {eq} overheats the sheaths. A sheath can burn out and arc inside the {hazard}.", 2, types=ELECTRIC, sg=[
                ("a low-low flow trip (FSLL) that cuts power to {eq}", F_LOW), ("a sheath high-high temperature trip (TSHH) on {eq}", T_HIGH)]),
            R(0, "starve", "Conversion in {eq} stops, so {next} loses its feed.", 4, "Asset", FIRED_REACTOR, sg=[]),
            R(2, "airloss", "Loss of combustion air leaves unburned fuel in {eq}. Delayed ignition can cause a firebox explosion.", 2, types=FIRED, sg=[
                ("a low-low combustion-air flow trip (FSLL) on {eq}", F_LOW), ("the purge timer before {eq} is relit", ())]),
            R(3, "fuelloss", "Loss of fuel puts the flame out in {eq}. An unsafe relight can ignite the fuel left inside.", 2, types=FIRED, sg=[
                ("a flame scanner (BSL) that closes the fuel valves of {eq}", ("BSL", "BSLL", "BE", "BAL")), ("the purge timer before {eq} is relit", ())]),
        ],
        HIGH: [
            R(1, "fuelhigh", "Too much fuel over-fires {eq}. The flame touches the tubes, tube temperature rises and firebox pressure climbs.", 2, types=FIRED, sg=[
                ("a high-high fuel pressure trip (PSHH) on {eq}", P_HIGH), ("a high-high tube temperature trip (TSHH) on {eq}", T_HIGH)]),
            R(2, "open", "Excess {fluid} raises the pressure drop of {eq}, feeds its parallel tubes unevenly and lowers the outlet temperature, so {conversion} is incomplete.", 3, "Asset", (*COILS, ELECTRIC), sg=[
                ("flow control that balances each train of {eq}", F_CTRL), ("a low outlet temperature alarm (TSL) on {eq}", T_LOW)]),
            R(0, "airhigh", "Excess air cools the {firebox} of {eq}, so its outlet falls below the intended temperature and {conversion} is incomplete. The burner flame can also blow out.", 3, "Asset", FIRED, sg=[
                ("fuel-air ratio control on {eq}", F_CTRL), ("a flame scanner (BSL) on {eq}", ("BSL", "BSLL", "BE", "BAL"))]),
            R(2, "open", "Unconverted {fluid} passes through {eq} and reaches {next}.", 3, types=FIRED_REACTOR, when="hazard", sg=[
                ("an outlet composition analyser on {eq}", ANALYSER)]),
        ],
        REV: [
            R(1, "back", "Hot {hazard_out} from {next} flows back through a failed or depressured tube of {eq} and feeds a fire in the {firebox}.", 2, types=COILS, sg=[
                ("a check valve and a remote isolation valve on the outlet of {eq}", CHECK), ("emergency depressuring (BDV) of {eq}", BDV)]),
            R(1, "back", "Hot {fluid} flows back through {eq} towards {prev}, which may not be rated for its temperature.", 3, types=ELECTRIC, sg=[
                ("a check valve on the outlet of {eq}", CHECK)]),
            R(0, "fireback", "Hot exhaust flows back from the {firebox} of {eq} towards {prev}, which may not be rated for its temperature.", 3, types=FIRED, sg=[
                ("a check valve on the {fluid} line to {eq}", CHECK)]),
            R(2, "fuellow", "Flame can flash back into the burner manifold of {eq} when fuel pressure is low.", 2, types=FIRED, sg=[
                ("a low-low fuel pressure trip (PSLL) on {eq}", P_LOW)]),
        ],
        MORE_P: [
            R(1, "blocked fouling", "The outlet of {eq} is blocked while {fluid} still arrives. {over_p} a tube can rupture and feed {hazard} into the {firebox}.", 2, types=COILS, sg=[
                ("a relief valve (PSV) on the {fluid} side of {eq}", RELIEF), ("a high-high pressure trip (PSHH) ahead of {eq}", P_HIGH)]),
            R(1, "blocked fouling", "The outlet of {eq} is blocked while {fluid} is still heated. {over_p} the vessel can fail and release {hazard}.", 2, types=ELECTRIC, sg=[
                ("a relief valve (PSV) on {eq}", RELIEF), ("a high-high pressure trip (PSHH) on {eq}", P_HIGH)]),
            R(2, "firebox", "Positive pressure on the fire side of {eq} pushes flame and hot gas out of the burner openings and can injure operators.", 2, types=FIRED, sg=[
                ("a high-high firebox pressure trip (PSHH) on {eq}", P_HIGH)]),
        ],
        LESS_P: [
            R(1, "fuellow", "The burner flame of {eq} becomes unstable, goes out or flashes back into the fuel line.", 2, types=FIRED, sg=[
                ("a low-low fuel pressure trip (PSLL) with double block and bleed on {eq}", P_LOW)]),
            R(0, "airlow", "Low air pressure leaves the burner of {eq} short of air. Unburned fuel collects in the {firebox} and can ignite late.", 2, types=FIRED, sg=[
                ("a low-low combustion-air pressure or flow trip on {eq}", P_LOW + F_LOW)]),
            R(2, "draft", "Cold air is pulled in through casing leaks of {eq}, so efficiency falls and the flame can touch the tubes.", 4, "Asset", FIRED, sg=[
                ("draft or air-side pressure control on {eq}", P_CTRL)]),
            R(0, "loss vent", "Low {fluid} pressure cuts the flow through {eq} while {heat_source}, so the tubes or elements run hot and {next} is short of feed.", 3, types=(*COILS, ELECTRIC), sg=[
                ("a low-low pressure or flow trip on the {fluid} to {eq}", P_LOW + F_LOW)]),
        ],
        MORE_T: [
            R(1, "heat cooling fouling", "Tube metal in {eq} runs above {des_t}. Creep shortens tube life, and a burst tube feeds {hazard} into the {firebox}.", 2, types=COILS, sg=[
                ("high-high tube and outlet temperature trips (TSHH) that shut off the fuel to {eq}", T_HIGH), ("the creep-life tracking of the tubes of {eq}", ())]),
            R(2, "heat fouling", "Damaged refractory lets the outer casing of {eq} overheat, warp and lose strength.", 3, "Asset", FIRED, sg=[
                ("infrared surveys of the casing of {eq}", ())]),
            R(0, "heat cooling fouling", "The heating elements of {eq} overheat, crack the {fluid} and can melt through the sheath into {hazard}.", 2, types=ELECTRIC, sg=[
                ("a sheath high-high temperature trip (TSHH) on {eq}", T_HIGH)]),
        ],
        LESS_T: [
            R(1, "ambient", "Cool flue gas from sulphur-bearing fuel condenses acid in the cold end of {eq} and corrodes it quickly.", 4, "Asset", FIRED, "sulphur", [
                ("a low flue-gas temperature alarm (TSL) on {eq}", T_LOW)]),
            R(2, "heatloss overcool", "The outlet of {eq} is below {op_t}, so {conversion} is incomplete and {next} receives off-spec {product}.", 3, "Asset", (*COILS, ELECTRIC), sg=[
                ("a low outlet temperature alarm (TSL) on {eq} that protects {next}", T_LOW), ("an outlet composition analyser on {eq}", ANALYSER)]),
        ],
        LEVEL: [
            R(1, "fuelliquid", "Liquid carried over in the fuel gas causes a sudden flare-up in {eq}, flame on the tubes and a possible firebox explosion.", 2, types=FIRED, sg=[
                ("a fuel-gas knock-out drum with a high-high level trip (LSHH) ahead of {eq}", L_HIGH)]),
            R(2, "low", "Low water level in {eq} lets the tubes fire dry and the drum or tubes can explode.", 1, types=BOILER, sg=[
                ("two independent low-low water level cut-outs (LSLL) on {eq}", L_LOW)]),
            R(2, "high", "High water level in {eq} carries water into the steam header, with water hammer and turbine damage.", 3, types=BOILER, sg=[
                ("a high-level alarm (LSH) on {eq}", L_HIGH)]),
            R(3, "foreign fouling wrong", "Contaminants in the {fluid} foul the tubes or poison the catalyst of {eq}. Local hot spots form and a tube can burn out.", 3, types=(*COILS, ELECTRIC), sg=[
                ("feed quality checks and filtration ahead of {eq}", ()), ("tube temperature monitoring on {eq}", T_HIGH + ("TI", "TE", "TT", "TIC"))]),
        ],
    },
    "reactor": {
        NO: [
            R(1, "starve", "If the lost {fluid} also carries heat away from {eq}, heat of reaction builds up. The reaction can run away and rupture the vessel, releasing {hazard}.", 2, when="exo", sg=[
                ("a low-low flow trip (FSLL) on the feed and coolant of {eq}", F_LOW), ("bed high-high temperature trips (TSHH) on {eq}", T_HIGH)]),
            R(2, "starve", "Loss of a co-reactant or carrier flow lets coke form in {eq}. The catalyst is damaged and the bed overheats.", 3, "Asset", (FIXED, PFR), sg=[
                ("a feed-ratio trip on {eq}", F_LOW)]),
            R(3, "starve", "Loss of fluidizing gas lets the bed of {eq} slump and sinter, with local hot spots.", 3, "Asset", CFB, sg=[
                ("a standby fluidizing-gas supply for {eq}", ())]),
            R(0, "starve", "Conversion in {eq} stops, so {next} loses its feed.", 4, "Asset", sg=[]),
            R(0, "trip", "Without agitation reactants build up in {eq}, and restarting the agitator can start a delayed runaway.", 2, types=CSTR, when="exo", sg=[
                ("an agitator-loss trip (SSL) that stops the feed to {eq}", ("SSL", "SSLL", "SAL"))]),
        ],
        HIGH: [
            R(1, "open", "Extra {fluid} releases more heat in {eq} than its cooling can remove, which can start a runaway.", 2, when="exo", sg=[
                ("a high-high feed flow trip (FSHH) on {eq}", F_HIGH), ("bed high-high temperature trips (TSHH) on {eq}", T_HIGH)]),
            R(2, "open", "High velocity through {eq} raises the bed pressure drop and crushes catalyst. Unreacted {fluid} breaks through to {next}.", 3, "Asset", sg=[
                ("differential-pressure monitoring (PDI/PDT) across {eq}", PD_ANY), ("an outlet analyser on {eq}", ANALYSER)]),
        ],
        REV: [
            R(1, "back", "High-pressure {hazard} from {eq} flows back into the lower-rated feed or utility line, which can rupture.", 2, sg=[
                ("a check valve and a fast-acting isolation valve on the feed to {eq}", CHECK)]),
            R(2, "back", "Circulation between {eq} and its regenerator reverses, and hydrocarbon meets air inside the vessel with an explosion hazard.", 1, types=CFB, sg=[
                ("a low differential-pressure trip (PDSL) that closes the slide valves of {eq}", ("PDSL", "PDSLL"))]),
        ],
        MORE_P: [
            R(1, "blocked runaway", "Pressure in {eq} rises with no outlet. {over_p} the vessel can rupture and release {hazard}, with a fire or explosion.", 2, sg=[
                ("a relief valve or rupture disc on {eq} sized for the runaway or blocked-outlet case", RELIEF),
                ("a high-high pressure trip (PSHH) that closes the feed to {eq}", P_HIGH)]),
            R(2, "blocked runaway", "Higher hydrogen partial pressure speeds up hydrogen attack of the shell of {eq}.", 3, "Asset", when="hydrogen", sg=[
                ("the shell metallurgy of {eq} against the API RP 941 curves", ())]),
        ],
        LESS_P: [
            R(1, "loss vent valve", "Low reactant pressure in {eq} causes coking or sintering of the catalyst and loss of conversion.", 3, "Asset", sg=[
                ("a low-pressure alarm (PSL) on {eq}", P_LOW)]),
            R(2, "condense", "Cooling vapour pulls a vacuum in {eq}. The vessel can collapse, or air can enter and ignite the catalyst.", 2, sg=[
                ("nitrogen pressurisation of {eq} during shutdown", ()), ("the full-vacuum rating of {eq}", ())]),
        ],
        MORE_T: [
            R(1, "runaway cooling heat", "The reaction in {eq} speeds up as temperature rises. Above {des_t} the internals and shell weaken, and the vessel can rupture and release {hazard}.", 2, when="exo", sg=[
                ("independent high-high bed temperature trips (TSHH) that close the feed to {eq}", T_HIGH), ("emergency depressuring (BDV) of {eq}", BDV)]),
            R(2, "runaway cooling heat", "High temperature sinters the catalyst of {eq} and forms unwanted by-products that reach {next}.", 3, "Asset", sg=[
                ("bed temperature alarms (TSH) on {eq}", T_HIGH)]),
        ],
        LESS_T: [
            R(1, "heatloss overcool", "The reaction in {eq} dies and unreacted {fluid} builds up. It can react all at once when the reactor is reheated.", 2, when="exo", sg=[
                ("a low-temperature interlock (TSLL) that stops the feed to {eq}", T_LOW)]),
            R(1, "heatloss overcool", "Conversion in {eq} falls and unreacted {fluid} reaches {next}.", 3, "Asset", when="!exo", sg=[
                ("a low-temperature alarm (TSL) on {eq}", T_LOW)]),
            R(2, "ambient depress", "Pressurising the thick wall of {eq} while it is cold can cause brittle fracture.", 2, sg=[
                ("the minimum pressurising temperature in the start-up procedure of {eq}", ())]),
        ],
        LEVEL: [
            R(1, "foreign wrong", "Poisons such as sulphur, chlorides, water or oxygen in the {fluid} deactivate the catalyst of {eq} or start side reactions.", 3, sg=[
                ("a feed analyser with a high alarm (AAH) ahead of {eq}", ANALYSER), ("a guard bed ahead of {eq}", ())]),
            R(2, "fouling", "Solids or gum plug the top of the bed in {eq}, causing channelling, hot spots and high pressure drop.", 3, "Asset", (FIXED, PFR, CFB), sg=[
                ("feed filtration ahead of {eq}", ()), ("differential-pressure monitoring (PDI/PDT) across {eq}", PD_ANY)]),
            R(3, "high", "High level in {eq} overflows liquid into the relief header.", 3, types=CSTR, sg=[("an independent high-high level trip (LSHH) on {eq}", L_HIGH)]),
            R(3, "low", "Low level in {eq} exposes the heated coils and the agitator.", 3, "Asset", CSTR, sg=[("an independent low-low level trip (LSLL) on {eq}", L_LOW)]),
        ],
    },
    "column": {
        NO: [
            R(1, "starve", "Loss of reflux, solvent or quench to {eq} raises its overhead temperature and pressure. Off-spec overhead reaches {next} and the relief valve can lift.", 2, types=(TRAY, PACKED, QUENCH), sg=[
                ("a low-flow trip (FSLL) with standby pump start for {eq}", F_LOW), ("an overhead relief valve (PSV) on {eq} sized for loss of reflux", RELIEF)]),
            R(2, "starve", "Separation in {eq} stops when its heat or stripping vapour is lost, and heavy or light ends contaminate the product.", 3, "Asset", (TRAY, PACKED), sg=[
                ("an outlet purity analyser on {eq}", ANALYSER)]),
            R(0, "starve", "Loss of feed upsets the cycle of {eq} and {next} loses its purified gas.", 3, "Asset", PSA, sg=[("a low-flow alarm (FSL) on {eq}", F_LOW)]),
        ],
        HIGH: [
            R(1, "open", "High flow floods the trays or packing of {eq}. Pressure drop spikes, liquid carries over to {next} and separation is lost.", 3, types=(TRAY, PACKED, QUENCH), sg=[
                ("a high differential-pressure alarm (PDSH) on {eq}", PD_ANY), ("a high-high level trip (LSHH) on the overhead drum of {eq}", L_HIGH)]),
            R(2, "open", "High feed overloads the condenser, reboiler and pumps of {eq}.", 4, "Asset", (TRAY, PACKED), sg=[("a high limit on the feed flow control of {eq}", F_CTRL)]),
            R(0, "open", "High feed exceeds the capacity of the adsorbent in {eq}, so impurities break through to {next}.", 3, types=PSA, sg=[("a product purity analyser on {eq}", ANALYSER)]),
        ],
        REV: [
            R(1, "back", "Backflow into {eq} after a trip or depressuring floods it, lifts trays or overpressures it.", 3, sg=[("check valves on the discharge lines of {eq}", CHECK)]),
            R(2, "back low", "Gas blows through the bottom outlet of {eq} and overpressures the low-pressure vessel downstream.", 2, types=(TRAY, PACKED, QUENCH), sg=[
                ("a low-low bottoms level trip (LSLL) on {eq}", L_LOW)]),
        ],
        MORE_P: [
            R(1, "blocked cooling heat", "Vapour cannot leave {eq}. {over_p} the shell can rupture, or a large relief load goes to flare.", 2, sg=[
                ("overhead relief valves (PSV) on {eq} for the governing API 521 case", RELIEF), ("a high-high pressure trip (PSHH) that cuts the heat to {eq}", P_HIGH)]),
            R(2, "surge", "A water slug flashes in the hot bottoms of {eq} and dislodges its trays or packing.", 3, "Asset", (TRAY, PACKED, QUENCH), "liquid", [("water draining before start-up of {eq}", ())]),
        ],
        LESS_P: [
            R(1, "condense", "Over-condensation or steam-out cooling pulls a vacuum in {eq}, and the shell can collapse if it is not rated for vacuum.", 2, sg=[
                ("minimum-pressure control on {eq}", P_CTRL), ("the full-vacuum rating of {eq}", ())]),
            R(2, "loss vent valve", "Low pressure raises vapour velocity in {eq}, which floods the trays and carries liquid over to {next}.", 3, "Asset", (TRAY, PACKED, QUENCH), sg=[("a low-pressure alarm (PSL) on {eq}", P_LOW)]),
        ],
        MORE_T: [
            R(1, "heat", "Hot bottoms in {eq} crack, coke or degrade the solvent, and foul the trays or packing.", 3, "Asset", (TRAY, PACKED, QUENCH), sg=[("a high-high temperature trip (TSHH) that cuts the heat to {eq}", T_HIGH)]),
            R(2, "cooling heat", "Hot overhead damages the internals of {eq}, overloads its condenser and sends heavy or corrosive vapour to {next}.", 3, sg=[("an overhead high-high temperature trip (TSHH) on {eq}", T_HIGH)]),
        ],
        LESS_T: [
            R(1, "overcool ambient", "Salts, hydrate, wax or ice deposit at the top of {eq}, plug it and corrode the metal below.", 3, "Asset", sg=[("a low overhead temperature alarm (TSL) on {eq}", T_LOW)]),
            R(2, "heatloss overcool", "Cold bottoms let the trays of {eq} weep, put the product off-spec and can cavitate the bottoms pump.", 3, "Asset", (TRAY, PACKED), sg=[("bottoms temperature control on {eq}", T_CTRL)]),
        ],
        LEVEL: [
            R(1, "high", "High bottoms level in {eq} floods the reboiler return and lower trays, with hydraulic hammer and tray collapse.", 3, "Asset", (TRAY, PACKED, QUENCH), sg=[("a high-high bottoms level trip (LSHH) on {eq}", L_HIGH)]),
            R(1, "low", "Low bottoms level in {eq} cavitates the bottoms pump and lets gas blow by to low-pressure equipment.", 2, types=(TRAY, PACKED, QUENCH), sg=[("a low-low bottoms level trip (LSLL) on {eq}", L_LOW)]),
            R(2, "foreign", "Contaminants make the solvent foam in {eq}. Liquid carries over to {next} and acid gas is not removed.", 3, types=PACKED, sg=[("solvent filtration and anti-foam injection for {eq}", ())]),
            R(3, "foreign wrong", "Free water entering the hot bottoms of {eq} flashes to steam and wrecks the internals.", 2, types=(TRAY, QUENCH), sg=[("feed water removal and monitoring ahead of {eq}", ())]),
            R(0, "foreign wrong", "Liquid or oil in the feed poisons the adsorbent of {eq}, and impurities break through to {next}.", 2, types=PSA, sg=[("a product purity analyser on {eq}", ANALYSER)]),
        ],
    },
    "separator": {
        NO: [
            R(1, "blocked", "Liquid cannot drain from {eq}. It builds up and carries over with the gas to {next}, which can wreck a compressor or turbine.", 2, types=LIQUID_SEPARATORS, sg=[
                ("an independent high-high level trip (LSHH) on {eq}", L_HIGH)]),
            R(2, "blocked", "The outlet of {eq} is closed, so its pressure rises to the upstream shut-in pressure.", 3, when="pressurised", sg=[
                ("a high-high pressure trip (PSHH) that closes the inlet of {eq}", P_HIGH), ("a relief valve (PSV) on {eq} sized for a blocked outlet", RELIEF)]),
            R(0, "starve", "Flow of {fluid} through {eq} stops, so {next} loses its feed.", 4, "Asset", sg=[]),
            R(0, "plug", "Differential pressure across {eq} rises and flow to {next} falls. An overloaded element can collapse and send media debris to {next}.", 3, "Asset", FILTER, sg=[
                ("a high differential-pressure alarm or trip (PDSH) on {eq}", PD_HIGH), ("a standby filter for online changeover of {eq}", ())]),
            R(0, "plug", "Differential pressure across {eq} rises, flow to {next} falls and solids can break through the media.", 3, "Asset", (SAND, RO, EDI, DRYER), sg=[
                ("a high differential-pressure alarm (PDSH) on {eq}", PD_HIGH)]),
        ],
        HIGH: [
            R(1, "open", "The gas or liquid rate exceeds the settling capacity of {eq}, so liquid carries over to {next}.", 3, types=(*LIQUID_SEPARATORS, CYCLONE, CENTRIFUGE, CLARIFIER, WET_SCRUBBER), sg=[
                ("a high-high level trip (LSHH) on {eq}", L_HIGH)]),
            R(2, "open", "High flow raises the differential pressure across {eq}. Elements can collapse and release debris and solids to {next}.", 3, "Asset", (FILTER, SAND, RO, EDI, DRYER), sg=[
                ("a high differential-pressure alarm or trip (PDSH) on {eq}", PD_HIGH)]),
        ],
        REV: [
            R(1, "back low", "High-pressure gas blows through the liquid outlet of {eq} and overpressures the low-pressure tank or drain system downstream.", 2, types=LIQUID_SEPARATORS, sg=[
                ("a low-low level trip (LSLL) that closes the liquid outlet of {eq}", L_LOW)]),
            R(2, "back", "Backflow from {next} into {eq} while it is isolated and open for maintenance exposes the crew to {hazard}.", 2, sg=[
                ("double block and bleed isolation of {eq}", ()), ("a check valve on the outlet of {eq}", CHECK)]),
            R(0, "back", "Reverse flow lifts collected solids off {eq} and carries them back to {prev}.", 4, "Asset", (FILTER, SAND, DRYER), sg=[
                ("a check valve on the outlet of {eq}", CHECK)]),
        ],
        MORE_P: [
            R(1, "blocked valve", "Pressure in {eq} rises. {over_p} the shell or closure can rupture and release {hazard}.", 2, when="pressurised", sg=[
                ("a relief valve (PSV) on {eq}", RELIEF), ("a high-high pressure trip (PSHH) that closes the inlet of {eq}", P_HIGH)]),
            R(2, "closure", "The door of {eq} can be thrown off with fatal force when it is opened under pressure.", 1, types=FILTER, when="pressurised", sg=[
                ("a mechanical interlock that stops {eq} being opened under pressure", ()), ("a depressuring and isolation checklist for {eq}", ())]),
        ],
        LESS_P: [
            R(1, "loss vent valve", "A fast pressure drop in {eq} flashes dissolved gas, causes foaming and carryover, and chills the shell.", 3, types=LIQUID_SEPARATORS, sg=[
                ("a low-pressure trip (PSL) that closes the inlet of {eq}", P_LOW)]),
            R(2, "condense", "Steam-out or condensing vapour pulls a vacuum in {eq}, and the shell can collapse if it is not rated for vacuum.", 3, "Asset", sg=[
                ("the full-vacuum rating of {eq}, or a vacuum breaker", ())]),
            R(0, "loss vent valve", "Low pressure at {eq} cuts the {fluid} flow, so {next} is short of feed.", 4, "Asset", (FILTER, CYCLONE, SAND, RO, EDI, DRYER, CENTRIFUGE, WET_SCRUBBER, CLARIFIER), sg=[
                ("a low-pressure alarm (PSL) on {eq}", P_LOW)]),
        ],
        MORE_T: [
            R(1, "cooling heat", "{Fluid} above {op_t} degrades the seals and elements of {eq}. A failed seal can leak {hazard}, and debris can reach {next}.", 3, types=(FILTER, SAND, DRYER, RO, EDI), sg=[
                ("a high-high temperature trip (TSHH) ahead of {eq}", T_HIGH), ("the seal and element temperature rating of {eq} against {des_t}", ())]),
            R(1, "cooling heat", "High temperature in {eq} flashes more light ends to gas and weakens separation, and its seals or lining degrade.", 3, "Asset", (*LIQUID_SEPARATORS, CYCLONE, CENTRIFUGE, CLARIFIER), sg=[
                ("a high-temperature alarm (TSH) ahead of {eq}", T_HIGH)]),
            R(2, "cooling heat", "The temperature excursion can melt the lined shell of {eq} or overheat its transformer.", 2, types=(WET_SCRUBBER, TREATER), sg=[
                ("a high-high temperature trip (TSHH) with emergency quench on {eq}", T_HIGH)]),
        ],
        LESS_T: [
            R(1, "overcool ambient", "Hydrate, wax or ice forms in {eq}, plugs it and cuts the flow to {next}.", 3, "Asset", when="condensable", sg=[
                ("a low-temperature alarm (TSL) on {eq}", T_LOW), ("heat tracing of {eq} and its drains", ())]),
            R(0, "overcool ambient", "Cold {fluid} can condense in {eq}, wet its elements and carry liquid to {next}.", 4, "Asset", (FILTER, DRYER), "gas !condensable", [
                ("a low-temperature alarm (TSL) ahead of {eq}", T_LOW)]),
            R(2, "depress ambient", "The wall of {eq} can fall below its minimum design metal temperature under pressure and fracture in a brittle way.", 2, sg=[
                ("the minimum design metal temperature of {eq}", ())]),
        ],
        LEVEL: [
            R(1, "high", "High level in {eq} carries liquid into the gas outlet and on to {next}.", 2, types=LIQUID_SEPARATORS, sg=[("an independent high-high level trip (LSHH) on {eq}", L_HIGH)]),
            R(1, "low", "Low level in {eq} lets gas blow by into the liquid outlet and overpressures the system downstream.", 2, types=LIQUID_SEPARATORS, sg=[("an independent low-low level trip (LSLL) on {eq}", L_LOW)]),
            R(2, "fouling", "Solids build up in {eq}, bury the internals, plug the level taps and corrode the metal below.", 3, "Asset", LIQUID_SEPARATORS, sg=[("flushing of the level taps of {eq}", ())]),
            R(3, "foreign wrong", "Surfactants, oxidants or oil in the feed upset separation in {eq} or destroy its media.", 3, "Asset", (*LIQUID_SEPARATORS, RO, EDI, SAND, CLARIFIER, CENTRIFUGE, WET_SCRUBBER), sg=[
                ("an outlet quality analyser with automatic divert on {eq}", ANALYSER)]),
            R(0, "fouling wrong", "Fines, wax or catalyst dust plug the elements of {eq}. If an element fails, the solids foul or damage {next}.", 3, "Asset", FILTER, sg=[
                ("a high differential-pressure alarm (PDSH) on {eq}", PD_HIGH), ("element changeout at the maker's differential-pressure limit for {eq}", ())]),
            R(0, "foreign", "Moisture or liquid carried into {eq} disarms its media, and mist and solids pass to {next}.", 3, "Asset", FILTER, sg=[
                ("liquid removal ahead of {eq}", ())]),
            R(0, "fouling foreign", "Solids or liquid in the feed overload {eq} and carry over to {next}.", 3, "Asset", (CYCLONE, DRYER), sg=[("a differential-pressure alarm (PDSH) on {eq}", PD_HIGH)]),
        ],
    },
    "pump": {
        NO: [
            R(1, "blocked", "{eq} runs against a closed discharge. Pressure rises at once and the casing or discharge pipe can rupture and spray {hazard}.", 2, types=(PD_PUMP, ROTARY), sg=[
                ("a full-flow relief valve (PSV) ahead of the first discharge block valve of {eq}", RELIEF), ("a high discharge pressure trip (PSHH) on {eq}", P_HIGH)]),
            R(1, "blocked", "{eq} runs deadheaded. The {fluid} heats up and vaporises, and the seal can blow out and leak {hazard}.", 2, types=(PUMP, ESP), sg=[
                ("a minimum-flow recycle line on {eq}", ("FV", "FCV", "RO", "ARV")), ("a high casing temperature or discharge pressure trip on {eq}", P_HIGH + T_HIGH)]),
            R(2, "starve", "{eq} runs dry. Its bearings, seal and rotor overheat and seize, and the failed seal can leak and ignite {hazard}.", 2, sg=[
                ("a low suction pressure trip (PSL) on {eq}", P_LOW), ("a low-low suction vessel level trip (LSLL) that stops {eq}", L_LOW)]),
            R(0, "trip", "{fluid} circulation is lost and {next} loses its feed.", 3, "Asset", sg=[("a standby pump with auto-start for {eq}", ())]),
        ],
        HIGH: [
            R(1, "open", "{eq} runs far beyond its best efficiency point. It cavitates, the impeller erodes and the motor overloads.", 3, "Asset", (PUMP, ESP), sg=[
                ("a flow control valve or orifice that limits run-out of {eq}", F_CTRL), ("a motor overload trip on {eq}", ())]),
            R(2, "open", "High flow from {eq} overfills {next} or erodes the piping.", 3, sg=[("a high-high level trip (LSHH) on the vessel fed by {eq}", L_HIGH)]),
        ],
        REV: [
            R(1, "back", "High-pressure {fluid} flows back through {eq}, spins it backwards and overpressures the suction side.", 2, sg=[
                ("a non-slam discharge check valve on {eq}", CHECK), ("the suction-side pressure rating of {eq}", ())]),
        ],
        MORE_P: [
            R(1, "blocked valve", "Discharge pressure of {eq} rises. {over_p} the seal, a gasket or the discharge line can burst and spray {hazard}.", 2, sg=[
                ("a discharge relief valve (PSV) on {eq}", RELIEF), ("a high discharge pressure trip (PSHH) on {eq}", P_HIGH)]),
            R(2, "blocked valve", "Pressure pulsation from {eq} fatigues the discharge piping until it cracks.", 3, types=PD_PUMP, sg=[("the pulsation dampener pre-charge of {eq}", ())]),
        ],
        LESS_P: [
            R(1, "loss valve", "Low suction pressure makes {eq} cavitate. The impeller pits, the shaft vibrates and the seal fails.", 3, "Asset", sg=[
                ("a low suction pressure trip (PSL) on {eq}", P_LOW), ("vibration monitoring on {eq}", VIB)]),
            R(2, "vent loss", "Air drawn into the suction of {eq} vapour-locks it and can form an explosive mixture in the casing.", 2, when="flammable", sg=[("positive pressure on the suction vessel of {eq}", ())]),
        ],
        MORE_T: [
            R(1, "heat cooling", "Hot {fluid} makes {eq} cavitate and degrades its seal.", 3, "Asset", sg=[("seal-flush cooling on {eq}", ())]),
            R(2, "heat cooling", "An overheated bearing or casing of {eq} can ignite {hazard} when the seal fails.", 2, sg=[("bearing and casing high temperature trips (TSHH) on {eq}", T_HIGH)]),
        ],
        LESS_T: [
            R(1, "overcool ambient", "Cold {fluid} thickens or freezes in {eq}. The motor overloads, suction is starved or the casing cracks.", 3, "Asset", sg=[
                ("heat tracing of {eq} and its suction line", ()), ("a low-temperature alarm (TSL) on {eq}", T_LOW)]),
            R(2, "ambient depress", "A carbon-steel or cast-iron casing of {eq} can fracture in a brittle way when cold.", 3, sg=[("the casing material and minimum temperature of {eq}", ())]),
        ],
        LEVEL: [
            R(1, "foreign", "Gas in the {fluid} gas-locks {eq}, so the seal runs dry and the motor overheats.", 3, "Asset", sg=[("a motor underload trip on {eq}", ())]),
            R(2, "fouling wrong", "Solids erode the impeller, score the clearances and damage the seal of {eq}.", 3, "Asset", sg=[("a suction strainer on {eq}", ())]),
            R(3, "low", "Low suction level causes vortexing and cavitation in {eq}.", 3, "Asset", sg=[("a low-low suction level trip (LSLL) for {eq}", L_LOW)]),
        ],
    },
    "compressor": {
        NO: [
            R(1, "starve blocked", "Low flow drives {eq} into surge. Flow reverses, vibration and temperature rise fast and the rotor and seals can be destroyed.", 2, types=COMP, sg=[
                ("an anti-surge recycle valve on {eq}", ("FV", "FCV", "ASV", "UV")), ("a high-high vibration trip (VSHH) on {eq}", VIB)]),
            R(1, "blocked", "{eq} runs against a closed discharge. Pressure and temperature rise fast and the casing or cylinder can fail and release {hazard}.", 2, types=(RECIP, SCREW), sg=[
                ("a discharge relief valve (PSV) ahead of the block valve of {eq}", RELIEF), ("a discharge high-high pressure trip (PSHH) on {eq}", P_HIGH)]),
            R(0, "starve", "Suction flow to {eq} is lost. Compression ratio and discharge temperature rise and {eq} can be damaged.", 3, "Asset", (RECIP, SCREW), sg=[
                ("a low suction pressure trip (PSL) on {eq}", P_LOW)]),
            R(2, "lube", "Loss of lube oil or seal gas wipes the bearings or destroys the seals of {eq} within seconds.", 2, types=(*MACHINES, *TURBINES), sg=[
                ("a low lube-oil pressure trip (PSLL) with standby pump start on {eq}", P_LOW)]),
            R(3, "starve", "Loss of motive steam or fuel stops {eq} and its driven service is lost.", 3, "Asset", (EJECTOR, *TURBINES), sg=[("a low supply pressure alarm (PSL) on {eq}", P_LOW)]),
            R(0, "trip", "{next} loses its {fluid} supply when {eq} stops.", 3, "Asset", sg=[("a low discharge flow or pressure alarm downstream of {eq}", F_LOW + P_LOW)]),
        ],
        HIGH: [
            R(1, "open", "{eq} runs in choke. Its blades vibrate, head falls and the driver overloads.", 3, "Asset", COMP, sg=[
                ("a high-high vibration trip (VSHH) on {eq}", VIB), ("a driver power limit on {eq}", ())]),
            R(0, "open", "High flow overloads the driver of {eq} and it trips.", 3, "Asset", (RECIP, SCREW), sg=[("a driver overload trip on {eq}", ())]),
            R(2, "open", "Excess fuel or steam overspeeds {eq}, and the rotor can burst through the casing.", 1, types=TURBINES, sg=[("independent overspeed trips (SSHH) on {eq}", ("SSHH", "SSH", "SAHH"))]),
        ],
        REV: [
            R(1, "back", "High-pressure {fluid} flows back through {eq} after a trip. It spins {eq} backwards at damaging speed and overpressures the suction side.", 2, types=(*MACHINES, *TURBINES), sg=[
                ("a non-slam discharge check valve on {eq}", CHECK), ("a discharge isolation valve that closes when {eq} trips", ESDV)]),
            R(2, "back", "Hotwell water is drawn back through {eq} into the hot vacuum column and flashes to steam explosively.", 1, types=EJECTOR, sg=[("an anti-backflow valve on the suction of {eq}", CHECK)]),
        ],
        MORE_P: [
            R(1, "blocked valve fouling", "Discharge pressure of {eq} rises. {over_p} the casing or piping can rupture and release {hazard}.", 2, types=MACHINES, sg=[
                ("a discharge relief valve (PSV) on {eq}", RELIEF), ("a discharge high-high pressure trip (PSHH) on {eq}", P_HIGH)]),
            R(2, "blocked", "High exhaust pressure overheats and ruptures the exhaust casing of {eq}.", 2, types=STEAM_TURBINE, sg=[("an exhaust high-high pressure trip (PSHH) on {eq}", P_HIGH)]),
        ],
        LESS_P: [
            R(1, "loss valve", "Low suction pressure raises the compression ratio of {eq}, so its discharge overheats.", 3, "Asset", MACHINES, sg=[("a low suction pressure trip (PSL) on {eq}", P_LOW)]),
            R(1, "loss valve", "Air can be drawn into the suction of {eq} and form an explosive mixture inside it.", 2, types=MACHINES, when="flammable", sg=[("an oxygen analyser on the suction of {eq}", ANALYSER)]),
            R(2, "lube", "Low lube-oil pressure wipes the bearings and destroys the rotor of {eq}.", 3, "Asset", (*MACHINES, *TURBINES), sg=[("a low lube-oil pressure trip (PSLL) on {eq}", P_LOW)]),
        ],
        MORE_T: [
            R(1, "heat cooling", "Hot discharge from {eq} can ignite its lubricant, foul the passages or seize the rotor.", 2, sg=[
                ("a discharge high-high temperature trip (TSHH) on {eq}", T_HIGH), ("cooling-flow monitoring for {eq}", F_LOW + ("FI", "FT"))]),
            R(2, "lube", "A hot bearing in {eq} warns of failure, and the rubbing shaft can ignite oil or gas.", 2, types=(*MACHINES, *TURBINES), sg=[("bearing temperature trips (TSHH) on {eq}", T_HIGH)]),
        ],
        LESS_T: [
            R(1, "overcool ambient", "Cold suction gas condenses ahead of {eq}, and liquid slugs or hydrates enter the machine.", 3, "Asset", (*MACHINES, GAS_TURBINE), sg=[
                ("a suction knock-out drum with a high-high level trip (LSHH) ahead of {eq}", L_HIGH)]),
            R(2, "depress", "Emergency blowdown chills the casing and piping of {eq}, which can fracture in a brittle way.", 2, types=MACHINES, sg=[("the minimum design metal temperature of {eq} for blowdown", ())]),
        ],
        LEVEL: [
            R(1, "foreign high", "A liquid slug entering {eq} shatters blades, cylinders or rods.", 2, types=(*MACHINES, *TURBINES), sg=[("a suction drum high-high level trip (LSHH) for {eq}", L_HIGH)]),
            R(2, "wrong", "A change in gas molecular weight shifts the curve of {eq}, so it surges or overloads its driver.", 3, "Asset", COMP, sg=[("gas composition compensation in the anti-surge control of {eq}", ())]),
            R(3, "fouling", "Dust, acid gas or salts erode, crack or foul the blades of {eq}.", 3, "Asset", sg=[("suction filtration for {eq}", ()), ("vibration monitoring on {eq}", VIB)]),
        ],
    },
    "storage": {
        NO: [
            R(1, "blocked starve", "With its line or vent blocked, {eq} is overpressured while filling or collapses under vacuum while emptying.", 2, types=TANK, sg=[
                ("a pressure-vacuum relief valve on {eq}", ("PVRV", "PVSV", "PSV"))]),
            R(2, "blocked", "A blocked outlet from {eq} deadheads the pump that serves it, and a seal or line can rupture.", 2, types=(TANK, SPHERE, RACK, DRUM), when="liquid", sg=[("a high discharge pressure trip (PSH) on the pump serving {eq}", P_HIGH)]),
            R(2, "starve", "Loss of blanket gas lets air into the vapour space of {eq} and can form a flammable mixture.", 2, types=TANK, when="flammable", sg=[("a low blanket-gas pressure alarm (PSL) on {eq}", P_LOW)]),
            R(0, "starve", "{eq} loses its inflow and its level falls. {next} can run dry or receive gas.", 3, "Asset", (DRUM, SPHERE, TANK), sg=[("a low-low level trip (LSLL) on {eq}", L_LOW)]),
            R(0, "blocked", "The outlet of {eq} is blocked, so it overpressures or overflows liquid into the vapour header.", 2, types=DRUM, sg=[("a relief valve (PSV) on {eq}", RELIEF), ("a high-high level trip (LSHH) on {eq}", L_HIGH)]),
            R(0, "starve blocked", "Solids bridge in {eq} and discharge stops, so {next} loses its feed.", 3, "Asset", BIN, sg=[("a flow aid and level probe on {eq}", ())]),
            R(0, "blocked", "A pig stuck in {eq} holds a high differential pressure and trapped gas.", 2, types=PIG, sg=[("a pressure indication on the barrel of {eq}", ("PI", "PT", "PIT"))]),
        ],
        HIGH: [
            R(1, "open", "Fast filling overfills {eq} or exceeds its vent capacity. The spill can form a vapour cloud that explodes.", 1, types=(TANK, SPHERE, RACK), when="flammable", sg=[
                ("an independent high-high level trip (LSHH) that closes the fill valve of {eq}", L_HIGH)]),
            R(1, "open", "Fast filling overfills {eq} and carries liquid over to {next}.", 3, types=(DRUM, TANK, BIN), sg=[("an independent high-high level trip (LSHH) on {eq}", L_HIGH)]),
            R(2, "open", "High fill velocity in {eq} builds static charge that can ignite its vapours.", 2, types=(TANK, RACK), when="flammable liquid", sg=[("submerged filling, a low initial rate and earthing at {eq}", ())]),
        ],
        REV: [
            R(1, "back", "Pressurised {fluid} flows back from {eq} into the lower-rated transfer line or an open trap, and releases {hazard}.", 2, sg=[
                ("a remote isolation valve on the nozzle of {eq}", ESDV), ("a check valve on the transfer line of {eq}", CHECK)]),
            R(2, "back", "Reverse siphon or a truck drive-away drains {eq} onto the loading area.", 2, types=(RACK, TANK), when="liquid", sg=[("breakaway couplings on the loading arms at {eq}", ())]),
        ],
        MORE_P: [
            R(1, "thermal fire", "An overfilled {eq} heated by the sun or a fire is overpressured and can rupture as a boiling-liquid explosion.", 1, types=SPHERE, sg=[
                ("fire-sized relief valves (PSV) on {eq}", RELIEF), ("water deluge on {eq}", ())]),
            R(1, "thermal", "Heat raises the pressure in {eq} towards {des_p}. It can rupture and release {hazard}.", 2, types=(DRUM, TANK), sg=[
                ("a relief valve (PSV) on {eq}", RELIEF)]),
            R(1, "blocked valve", "Pressure in {eq} rises. {over_p} it can rupture and release {hazard}.", 2, types=(DRUM, TANK, BIN), sg=[
                ("a relief valve (PSV) on {eq}", RELIEF), ("a high-high pressure trip (PSHH) on {eq}", P_HIGH)]),
            R(2, "closure blocked", "The door of {eq} can be thrown off with fatal force when it is opened under trapped pressure.", 1, types=PIG, sg=[("a mechanical interlock on the door of {eq}", ())]),
        ],
        LESS_P: [
            R(1, "loss condense valve", "Fast pump-out or sudden cooling pulls a vacuum in {eq} and its shell collapses.", 2, types=TANK, sg=[("a pressure-vacuum relief valve on {eq}", ("PVRV", "PVSV")), ("blanket-gas pressure control on {eq}", P_CTRL)]),
            R(2, "vent", "Fast depressuring chills {eq}, and its shell can fracture in a brittle way.", 1, types=SPHERE, sg=[("the minimum design metal temperature of {eq}", ())]),
            R(0, "condense", "Steam-out or condensing vapour pulls a vacuum in {eq} and the shell can collapse.", 3, types=DRUM, sg=[("the full-vacuum rating of {eq}", ())]),
            R(0, "loss vent valve", "Low pressure in {eq} flashes its liquid and starves {next}.", 3, "Asset", (DRUM, SPHERE), sg=[("a low-pressure alarm (PSL) on {eq}", P_LOW)]),
        ],
        MORE_T: [
            R(1, "fire heat", "Heat boils the contents of {eq} and weakens the dry part of its shell. The tank can boil over or the vessel can explode.", 1, types=(TANK, SPHERE, DRUM), when="flammable", sg=[
                ("fire-sized relief valves (PSV) on {eq}", RELIEF), ("water deluge and fireproofing of {eq}", ())]),
            R(1, "fire heat", "Heat raises the vapour pressure in {eq} towards {des_p}.", 3, types=(TANK, SPHERE, DRUM), when="!flammable", sg=[("a high-temperature alarm (TSH) on {eq}", T_HIGH)]),
            R(2, "heat", "Stored solids in {eq} self-heat and smoulder, and can ignite a dust explosion.", 1, types=BIN, sg=[("CO and temperature probes with nitrogen inerting in {eq}", ANALYSER)]),
        ],
        LESS_T: [
            R(1, "ambient overcool", "Water in the drains or vent of {eq} freezes. The vent plugs or a drain nozzle cracks and spills the contents.", 2, types=(TANK, SPHERE, DRUM), when="liquid", sg=[("heat tracing of the drains and vent of {eq}", ())]),
            R(2, "ambient overcool", "Waxy or heavy contents of {eq} set solid and transfer stops.", 4, "Asset", (TANK, RACK), "liquid", [("a heating coil with temperature control in {eq}", T_CTRL)]),
        ],
        LEVEL: [
            R(1, "high", "High level overfills {eq} and spills or carries over {hazard}.", 1, types=(TANK, SPHERE, RACK), sg=[("an independent high-high level trip (LSHH) on {eq}", L_HIGH)]),
            R(1, "low", "Low level in {eq} cavitates the export pump or lands a floating roof and leaves a vapour space under it.", 2, types=(TANK, SPHERE), sg=[("an independent low-low level trip (LSLL) on {eq}", L_LOW)]),
            R(0, "high", "High level in {eq} overflows liquid into the vapour outlet and on to {next}.", 2, types=DRUM, sg=[("a high-high level trip (LSHH) on {eq}", L_HIGH)]),
            R(0, "low", "Low level in {eq} lets gas blow by or runs the downstream pump dry.", 2, types=DRUM, sg=[("a low-low level trip (LSLL) on {eq}", L_LOW)]),
            R(2, "foreign wrong", "Water, chlorides, bacteria or H2S collect in {eq} and corrode or crack its bottom until it leaks.", 3, types=(TANK, SPHERE, DRUM), sg=[("the internal inspection plan of {eq}", ())]),
            R(3, "fouling foreign", "Iron-sulphide scale in {eq} can ignite when air enters, and dust in a bin can explode.", 2, types=(PIG, TANK, BIN), sg=[("nitrogen purge and wetting before {eq} is opened", ())]),
        ],
    },
    "solids": {
        NO: [
            R(1, "starve blocked plug trip", "Solids bridge or jam in {eq}. {next} loses its feed, and the motor burns out or friction starts a fire.", 3, types=(*CONVEYORS, MILL, SOLIDS_DRYER, MAGNET, TRUCK, LOADER), sg=[
                ("a zero-speed switch (SSL) and plugged-chute switch on {eq}", ("SSL", "SSLL", "SAL"))]),
            R(2, "starve", "The solids plug-seal of {eq} is lost, and hot reactor gas blows back into the feed hopper.", 1, types=AUGER, sg=[("a purge gas barrier with a high-pressure trip on {eq}", P_HIGH)]),
            R(3, "starve", "Without cooling water {eq} discharges hot solids that ignite the bin downstream.", 2, types=COOLED_SCREW, sg=[("a low-low cooling-water flow trip (FSLL) on {eq}", F_LOW)]),
            R(0, "starve lowflow", "Low flow through {eq} channels and mixes poorly, so {next} receives off-spec {fluid}.", 3, "Asset", MIXER, sg=[("a low-flow alarm (FSL) on {eq}", F_LOW)]),
        ],
        HIGH: [
            R(1, "open", "Overfeeding jams {eq}, spills solids and overheats it by friction.", 3, types=(*CONVEYORS, MILL, MAGNET, SOLIDS_DRYER, TRUCK, LOADER), sg=[("a metered feed rate and motor overload trip for {eq}", ())]),
            R(2, "open", "High flow raises the pressure drop of {eq} and can break off its internal elements, which travel to {next}.", 3, "Asset", MIXER, sg=[("differential-pressure monitoring (PDI/PDSH) across {eq}", PD_ANY)]),
        ],
        REV: [
            R(1, "back", "Hot gas flows back from the reactor through {eq} into the open hopper and causes a fire or explosion.", 1, types=AUGER, sg=[("a fast isolation valve and purge on {eq}", ESDV)]),
            R(2, "back", "{Fluid} flows back into the chemical dosing line at {eq} and contaminates or ruptures the additive tank.", 3, types=MIXER, sg=[("a check valve on the injection line at {eq}", CHECK)]),
            R(0, "back", "A loaded {eq} rolls back when power is lost.", 3, types=BELT, sg=[("a backstop on {eq}", ())]),
        ],
        MORE_P: [
            R(1, "blocked fire valve", "A dust explosion inside {eq} ruptures its casing and spreads to nearby equipment.", 1, types=(MILL, SOLIDS_DRYER, *CONVEYORS), sg=[("explosion vents and isolation on {eq}", ())]),
            R(2, "blocked thermal", "Blocked-in cooling water in the jacket of {eq} expands and ruptures it.", 3, types=COOLED_SCREW, sg=[("a thermal relief valve (TRV) on the jacket of {eq}", RELIEF)]),
            R(2, "blocked", "Hydraulic overpressure or a burst hose drops the raised platform of {eq}.", 1, types=TRUCK, sg=[("velocity fuses and hydraulic relief on {eq}", RELIEF)]),
            R(0, "blocked valve", "Pressure in {eq} rises. {over_p} a flange can leak {hazard}.", 3, types=MIXER, sg=[("the pressure rating of {eq}", ())]),
        ],
        LESS_P: [
            R(1, "loss condense valve", "Air leaks into {eq} and raises oxygen until dust or vapour can explode.", 1, types=(SOLIDS_DRYER, COOLED_SCREW, AUGER), sg=[("an oxygen analyser with nitrogen boost on {eq}", ANALYSER)]),
            R(2, "loss vent valve", "Dust collection is lost and combustible dust escapes from {eq} into the work area.", 2, types=(*CONVEYORS, MILL, TRUCK), sg=[("dust-collection airflow monitoring at {eq}", ())]),
        ],
        MORE_T: [
            R(1, "heat cooling", "A hot bearing, belt slip or hot gas ignites the solids in {eq}, and the fire can become a dust explosion.", 1, types=(*CONVEYORS, MILL, SOLIDS_DRYER), sg=[("spark detection with water deluge on {eq}", ()), ("bearing and outlet high-high temperature trips (TSHH) on {eq}", T_HIGH)]),
            R(2, "heat cooling", "Hot solids from {eq} melt the belt or ignite the silo downstream.", 2, types=(COOLED_SCREW, SOLIDS_DRYER), sg=[("a solids outlet high-high temperature trip (TSHH) on {eq}", T_HIGH)]),
        ],
        LESS_T: [
            R(1, "ambient overcool", "Wet solids freeze and bridge in {eq}, and flow to {next} stops.", 4, "Asset", (*CONVEYORS, TRUCK, LOADER), sg=[("heated enclosures for {eq}", ())]),
            R(2, "ambient overcool heatloss", "Cold {fluid} thickens in {eq}, so it channels and blends poorly.", 4, "Asset", MIXER, sg=[("heat tracing of the additive line at {eq}", ())]),
        ],
        LEVEL: [
            R(1, "foreign", "Tramp metal passes {eq} into the mill, where it sparks, starts a dust explosion and shatters the hammers.", 1, types=(MAGNET, MILL, *CONVEYORS), sg=[("a metal detector that stops the feed to {eq}", ())]),
            R(2, "wrong", "Wet solids blind the screens and plug {eq}. Over-dried solids form explosive fines.", 3, types=(VIBRATORY, SOLIDS_DRYER, *CONVEYORS), sg=[("a moisture analyser on {eq}", ANALYSER)]),
            R(3, "fouling", "Dust settling around {eq} can feed a second, larger dust explosion.", 1, types=(*CONVEYORS, MILL, SOLIDS_DRYER, TRUCK), sg=[("dust housekeeping around {eq}", ())]),
            R(0, "foreign wrong fouling", "Deposits plug {eq} or the dosing ratio drifts, so {next} receives off-spec {fluid}.", 3, "Asset", MIXER, sg=[("an outlet analyser on {eq}", ANALYSER)]),
        ],
    },
    "valve": {
        NO: [
            R(1, "starve blocked", "{valve} blocks the flow. Pressure rises ahead of it and equipment that depends on this flow can overheat.", 3, types=(CONTROL, SHUTDOWN), sg=[("the fail-safe position of {valve}", ())]),
            R(2, "starve blocked", "{eq} does not open on demand and the vessel it protects can rupture.", 1, types=(PSV, DISC), sg=[("periodic testing of {eq}", ())]),
            R(3, "starve", "Loss of purge gas lets air into {eq} and an internal explosion can follow. If the pilot goes out, unburned {hazard} is released.", 1, types=FLARE, sg=[("a low purge flow alarm (FSL) on {eq}", F_LOW), ("pilot flame detection on {eq}", ("BSL", "BE", "BAL", "TI", "TE"))]),
        ],
        HIGH: [
            R(1, "open", "{valve} passes full upstream pressure to {down}. {over_down} {down} can be overpressured.", 3, types=CONTROL, sg=[("a relief valve (PSV) downstream of {valve} sized for its full-open flow", RELIEF)]),
            R(2, "open", "The relief load exceeds the capacity of {eq}. Backpressure rises and heat radiation at ground level becomes hazardous.", 1, types=(FLARE, PSV, SHUTDOWN), when="own", sg=[("the flare network hydraulic check for {eq}", ())]),
        ],
        REV: [
            R(1, "back", "{valve} leaks in reverse and pressurises isolated equipment upstream, or feeds a fire after a trip.", 2, types=(CONTROL, SHUTDOWN), sg=[("the shut-off class and stroke testing of {valve}", ())]),
            R(2, "back", "Air enters {eq} in reverse and forms an explosive mixture in the flare header.", 1, types=FLARE, sg=[("a liquid seal and purge gas on {eq}", F_LOW)]),
        ],
        MORE_P: [
            R(1, "blocked valve", "Backpressure stops {eq} opening at its set pressure or makes it chatter and break its seat.", 1, types=PSV, sg=[("the inlet and backpressure check of {eq}", ())]),
            R(2, "blocked valve", "Pressure trapped between {eq} and its relief valve raises the opening pressure above the vessel rating.", 1, types=DISC, sg=[("a pressure indication in the space after {eq}", ("PI", "PT", "PSH"))]),
        ],
        LESS_P: [
            R(1, "airfail", "Loss of instrument air drives {valve} to its fail position, so flow through {eq} is upset and the plant can trip.", 3, "Asset", (CONTROL, SHUTDOWN), sg=[("a low instrument-air pressure alarm (PSL) and backup receiver", P_LOW)]),
            R(2, "condense", "Unexpected vacuum buckles {eq} early and it relieves when it should not.", 3, types=DISC, sg=[("the vacuum support of {eq}", ())]),
        ],
        MORE_T: [
            R(1, "fire", "Fire destroys the soft seats of {valve}. It leaks through and feeds the fire.", 2, types=(CONTROL, SHUTDOWN), sg=[("the fire-safe certificate of {valve}", ())]),
            R(2, "heat fire", "High relieving temperature lets {eq} burst or crack early.", 2, types=(DISC, FLARE), sg=[("the relieving temperature on the datasheet of {eq}", ())]),
        ],
        LESS_T: [
            R(1, "letdown", "{Fluid} expanding across {valve} chills the downstream pipe. The pipe can fracture in a brittle way, or ice and hydrate can plug it.", 3, types=(CONTROL, SHUTDOWN, PSV), when="gas", sg=[("the minimum temperature rating of the pipe after {valve}", ())]),
            R(2, "ambient", "The liquid seal of {eq} freezes and blocks the emergency relief path.", 1, types=FLARE, sg=[("heat tracing of the seal drum of {eq}", ())]),
        ],
        LEVEL: [
            R(1, "high", "Liquid carries over the knock-out drum of {eq} and burning drops fall across the plant.", 1, types=FLARE, sg=[("a high-high level trip (LSHH) on the knock-out drum of {eq}", L_HIGH)]),
            R(2, "foreign fouling", "Corrosive or fouling {fluid} plugs {eq} or weakens its spring, so it may not relieve.", 1, types=(PSV, DISC), sg=[("a rupture disc under {eq} in fouling service", ())]),
            R(3, "fouling", "Cavitation or flashing erodes the trim of {valve} and shakes the pipe until it cracks.", 3, "Asset", CONTROL, "liquid", [("the anti-cavitation trim of {valve}", ())]),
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
            ("depress", "{eq} is depressured quickly.", SURFACE, "gas pressurised"),
        ],
        "As Well As": [
            ("leak", "Corrosion or gasket damage lets the two sides of {eq} leak into each other.", SURFACE, ""),
            ("foreign", "Corrosive contaminants enter {eq} with the {fluid}.", SURFACE, ""),
        ],
        "Other Than": [("wrong", "Dirty or off-spec {fluid} enters {eq}.", SURFACE, "")],
    },
    "heater": {
        NO: [
            ("airloss", "Combustion air to {eq} is lost.", FIRED, ""),
            ("fuelloss", "Fuel to {eq} is lost and the flame goes out.", FIRED, ""),
        ],
        HIGH: [("fuelhigh", "The fuel control valve of {eq} fails open.", FIRED, "")],
        REV: [("fuellow", "Fuel pressure to {eq} falls below the burner back-pressure.", FIRED, "")],
        MORE_P: [
            ("fouling", "Catalyst dust, coke or debris blocks the tubes of {eq}.", (*COILS, ELECTRIC), ""),
            ("firebox", "The exhaust path of {eq} is closed or a tube bursts on the fire side.", FIRED, ""),
        ],
        LESS_P: [
            ("fuellow", "Fuel supply pressure to {eq} is low.", FIRED, ""),
            ("draft", "The exhaust fan or damper of {eq} pulls too much draft.", (FURNACE, BOILER, RTO), ""),
        ],
        MORE_T: [
            ("heat", "Temperature control of {eq} fails and it is over-fired.", FIRED, ""),
            ("heat", "The power controller of {eq} sticks at full power.", (ELECTRIC,), ""),
            ("cooling", "{Fluid} flow to {eq} falls while {heat_source}.", (*COILS, ELECTRIC), ""),
        ],
        LESS_T: [("heatloss", "The heat supply to {eq} is lost or too low.", (*COILS, ELECTRIC), ""), ("ambient", "{eq} runs at low load with cool flue gas.", FIRED, "sulphur")],
        "As Well As": [
            ("foreign", "Catalyst poison or fouling material enters {eq} with the {fluid}.", (*COILS, ELECTRIC), ""),
            ("fuelliquid", "Liquid enters {eq} with the fuel gas.", FIRED, ""),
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
        LESS_T: [("overcool", "{Fluid} reaches {eq} below its normal temperature.", (), ""), ("depress", "{eq} is depressured quickly.", (), "gas pressurised")],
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
        LESS_T: [("overcool", "Suction gas to {eq} is colder than intended.", (*MACHINES, GAS_TURBINE), ""), ("depress", "{eq} is blown down quickly.", MACHINES, "pressurised")],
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

# Equipment list filling rules

Source: `PFD to Knowledge Graph/Rules_Filling Equipment List.docx`  
Encoded in `pfd2el.rules`.

## Excel template (mandatory)

Always fill from **`templates/Equipment list template.xlsx`**, which is the
canonical copy of **`Equipment list template_1.xlsx`**. Do not use any older
Equip List workbook layout.

| Col | Header (template_1) |
|-----|---------------------|
| A | Sr. No. (auto 1…n) |
| B–F | Equipment Type / Modifier / – / System / Number |
| G–J | Parent Package / Redundancy / Description / Type Name |
| K | MODULE or/and AREA |
| L–S | Capacity / Duty / dP / Op P–T / Des P–T / Motor |
| AD | Comments |

Header row **9**, data from row **10**. Cap / Duty / dP / Op–Des still come only
from diamond stream numbers → HMB (never invent).

## Equipment Types Summary catalog

`Equipment_Types_Summary.docx` is loaded as `references/equipment_types_catalog.json`
(43 equipment types: working principle, HMB sufficiency, industry vs facility tagging).

Used when building the Equipment List to:

- Infer **Type Name** from PFD legend names (e.g. “Shell-and-Tube…”, “Centrifugal Pump”)
- Map facility tag prefixes (`H-`, `P-`, `K-`, `R-`, `T-`, `S-`, …) to process **family** (exchanger / pump / compressor / …) for Cap/Duty/Motor routing
- Keep HMB fill rules unchanged — catalog does **not** invent missing HMB numbers

Rebuild catalog: `python skills/pfd-to-el/scripts/build_equipment_types_catalog.py [path.docx]`

## Tag / identity columns

### 1. API-14C convention

If the PFD tag follows **API-14C** (see also `api14c_tags.md`):

| # | Rule | Column |
|---|------|--------|
| a | **First letter** of tag (`H`, `M`, `P`…) | Equipment Type |
| b | **Next two letters** (`BG`, `BF`, `AP`…) | Equipment Modifier |
| c | **Next two numerics** of the tag number | System |
| d | **Last two numerics** of the tag number | Number |

Example: `HBG-5870` → Type `H`, Modifier `BG`, System `58`, Number `70`.

### 2. Non-API-14C tags (PFD top equipment list / plant style)

| # | Rule |
|---|------|
| a | Read the **equipment list at the top of the PFD** (tag + name). |
| b | Equipment **name** tells the kind (heater, reactor, scrubber, …) → Description / Type Name. |
| c | If the tag has **only one letter** identifier → that letter → Equipment Type. |
| d | If the tag has **only three numbers** → **first digit** → System. |
| e | **Next two numbers** → Number. |

Example: `E-201` named `FEED HEATER` → Type `E`, System `2`, Number `01`; Type Name from name → `Heater`.

**Retained older rules:** longer plant tags (`E-20101`, `C-20501`, …) still split System/Number from the longer numeric block (modifier blank); legacy flexible API-14C shapes still fall back to first-2 / last-2 digits.

### 3. Module / Area (title block)

Facilities are often split into areas (Area-100 / 200 / 300, or Area-A / B / C).  
That designation is read from the **PFD title block** and written to the Equip List **Module or/and Area** column (template column K).

- Found → fill every equipment row on that sheet with the normalized value (e.g. `Area-100`, `Area-A`).
- Not found → leave Module **blank** (retained old behaviour).

| Column | Rule |
|--------|------|
| Parent Package | Package tag on dashed rectangle / top equipment list |
| Redundancy | As on PFD (`1x100%`, `3x50%`, …) |
| Module / Area | From PFD title block (rule 3); blank if not printed |

## 5. Multiple PFDs linked by inlet / outlet connectors

When a set has **multiple PFDs**, sheets are joined by off-page connectors. Match connectors using:

| # | Match key |
|---|-----------|
| a | **PFD / drawing number** where the stream is coming from or going to |
| b | **Equipment tag** where the stream is coming from or going to |
| c | **Stream numbers** on the outgoing and incoming sides (must agree) |

Pipeline:

1. Record connectors on each sheet (`connectors[]` in `pfd_equipment.json`).
2. Match out↔in across sheets by (a)+(b)+(c).
3. On the **combined** plant KG, add inter-sheet `FEEDS` (and `SAME_STREAM` between page-scoped stream nodes).
4. Same-page FEEDS / Equip List fill rules are unchanged.

Output: `extract/connector_matches.json`.

## 4. Heat & material balance (HMB) stream data sources

HMB stream data may be provided in any of these places (all supported):

| # | Source | How the pipeline uses it |
|---|--------|---------------------------|
| 1 | **Same page** as the PFD (on-sheet HMB table) | OCR / extract that page’s HMB band |
| 2 | **Another page** of the same PDF | Fill gaps for stream IDs linked on the equipment |
| 3 | **Excel workbook** (`--hmb-excel` or `work/*hmb*.xlsx`) | Fill remaining gaps from the workbook |

Place Excel under the job `work/` folder (name containing `hmb`) or pass `--hmb-excel path.xlsx`.

**Fill rule (unchanged):** Cap / Duty / dP / Op–Des P–T / Motor use **only** the inlet and outlet stream numbers on that equipment → look up those columns in the assembled HMB. No diamond → those columns stay blank.

## Process / design columns (from inlet & outlet HMB streams)

**Stream numbers** = diamonds on PFD lines (see `images/stream_number_diamond.png`). Same number = HMB column (from any rule-4 source above).

**Hard rules**

1. **Identify inlet/outlet diamonds closely connected to that equipment** (nearest diamonds on lines touching the symbol — not distant / off-page / neighbour-equipment diamonds). Pair each fluid path correctly, then calculate Cap / Duty / dP / Op–Des P–T / Motor from those HMB columns only.  
2. **If equipment has no stream diamonds** → leave Cap / Duty / dP / Op–Des P–T / Motor **blank**. Do not invent values.
3. **Fluid-path pairing (HEX / multi-side)** — same fluid’s inlet→outlet; never cross-pair. Example **E-20101**: fluid 1 = **202→203**, fluid 2 = **205→206**. Example **M-104**: solids **102→103**, gas **107→108**. Prefer `duty_inlet_streams` / `duty_outlet_streams` (index-paired); else equal-length inlet/outlet lists paired by index.
4. **Reactor / unequal multi-nozzle** → use only recorded closest fluid-path pairs (`duty_*`); never distant nozzles.

| Column | Rule (from docx) |
|--------|------------------|
| Capacity | Identify each linked stream as **gas / liquid / solid**, then: **Gas → MMSCFD** (printed Standard vapor L/min → `L/min × 35.3147 × 1440 / 1e9`, or printed MMSCFD; if the sheet has **no** std-vapor row, composition Σ(w/MW)×379.49×(24/1e6) for formula compounds only). **Liquid or solid particles → m³/h** when printed volumetric flow **or** density (+ mass) is available; else **kg/h** from printed mass. Multi-side HEX: gas side MMSCFD + liquid side m³/h/kg/h (e.g. E-20401 **207** MMSCFD, CW **230** m³/h). Never put liquid/solid Cap in MMSCFD. |
| Duty (kW) | \|ΔH\| between inlet and outlet for **any** equipment with stream links + HMB enthalpy (HEX, heater, **compressor**, pump, …). Multi-side → max side \|ΔH\|. Write the **actual calculated value** (no round-off; e.g. 8.95 not 9.0). Never leave blank when both side enthalpies exist. |
| Differential pressure (bar) | **Inlet − outlet** on each fluid path. HEX hot+cold → write **both** (e.g. `202→203:0.50 bar; 205→206:0.21 bar`). |
| Operating pressure (barg) | **Highest** P on each fluid path. Multi-side → **both** hot & cold values. |
| Operating temperature (°C) | **Highest** T on each fluid path. Multi-side → **both** hot & cold values. |
| Design pressure (barg) | **110%** of maximum operating pressure across paths |
| Design temperature (°C) | Maximum operating temperature across paths **+ 30°C** |
| Heater / Motor (kW) | **125%** of \|ΔH\| for motor (pump/compressor/drive) and heater |

All other sizing/cost columns stay empty until after equipment sizing.

SI HMB (°C, barg, kg/hr, kW) and US customary (°F, psig) are both supported.

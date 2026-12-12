# API RP 14C style tags (equipment list)

Used to split PFD tags into Excel columns B–F (Type, Modifier, System, Number).

## Rules for filling Type / Modifier / System / Number

If a tag on the PFD follows the **API-14C convention**:

| # | Rule | Column |
|---|------|--------|
| a | **First letter** of the tag | Equipment Type |
| b | **Next two letters** | Equipment Modifier |
| c | **Next two numerics** of the tag number | System |
| d | **Last two numerics** of the tag number | Number |

For `HBG-5870`:

```text
H  B G  -  5 8  7 0
│  └─┘     └─┘  └─┘
│   │       │    └─ Number
│   │       └────── System
│   └────────────── Equipment Modifier
└────────────────── Equipment Type
```

| Part | Value | Column |
|------|-------|--------|
| 1st letter | `H` | Equipment Type |
| Next two letters | `BG` | Equipment Modifier |
| Next two numerics | `58` | System |
| Last two numerics | `70` | Number |

Duplex: `HAP-2856/2857` → Type `H`, Modifier `AP`, System `28`, Number `56`, alt suffix `2857` (redundancy often `2x100%`).

## 2. Non-API-14C tags (still active — not removed)

When the tag does **not** follow API-14C:

| # | Rule |
|---|------|
| a | Use the **equipment list at the top of the PFD** (name + tag). |
| b | Equipment **name** tells the type (heater, reactor, scrubber, …). |
| c | Single letter in the tag → Equipment Type. |
| d | Exactly **three** numerics → first digit → System. |
| e | Next two numerics → Number. |

Example: `E-201` + name `START-UP HEATER` → Type `E`, System `2`, Number `01`; Type Name from name.

## Retained older rules (still active)

| Scheme | Example | Split |
|--------|---------|--------|
| Legacy flexible API-14C | odd modifier/digit lengths | still first-2 / last-2 numerics when possible |
| Longer plant tags | `E-20101A/B/C/D/E/F` | Type `E`, Modifier blank, System `201`, Number `01A/B/C/D/E/F` |

## Common class letters

| Letter | Meaning |
|--------|---------|
| M | Pressure vessel |
| A | Atmospheric vessel |
| H | Heater / exchanger |
| C | Compressor |
| P | Pump |
| L | Flowline / piping |

## Common modifiers

| Mod | Typical meaning |
|-----|-----------------|
| BF | Scrubber / KO drum |
| BA | Separator / cooler (class-dependent) |
| BB | Three-phase separator / recip compressor |
| BG | Shell & tube exchanger |
| BE | Plate & frame |
| AP | Electric / fired preheater-heater |
| EA | Electric circulation heater |
| AA | Fired heater / pump (class-dependent) |

Scripts encode the full mapping in `pfd2el/tags.py` (`split_api14c_columns`, `parse_api14c_tag`, `parse_plant_tag`).

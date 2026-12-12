# PFD + HMB extraction procedure

You (the agent) produce the two JSON files consumed by `build_equipment_list.py` / `build_kg.py`. Scripts do **not** call an API key for vision.

## Stream number (critical)

A **stream number** on the PFD is a **diamond on a process line** with a number inside (example: `203`).

![Stream number diamond](images/stream_number_diamond.png)

- That number is the **same key** as the HMB table column.
- Design parameters (capacity, duty, dP, Op/Des P–T, motor) are filled **only** via these stream numbers → HMB lookup.
- Equipment with **no** stream diamonds → leave those columns **blank**. Never invent stream IDs.

## Outputs

1. `extract/pfd_equipment.json` — equipment tags, names, inlet/outlet stream diamonds, package, redundancy  
2. `extract/hmb_streams.json` — HMB table columns keyed by stream number  

Match `references/schema/*.schema.json`. See `examples/` for a Fuel Gas sample.

## Multi-page PDF (critical)

If the PDF has **more than one page**, treat **each page as its own PFD sheet**:

1. Work page-by-page: `pages/page_01`, `pages/page_02`, …  
2. Write per-page JSON under `extract/pages/page_NN/pfd_equipment.json` and `hmb_streams.json`.  
3. **HMB sources (rule 4):** same page table, **and/or** another PDF page, **and/or** an Excel HMB file. Merge only by matching stream IDs linked on that equipment — never invent streams.  
4. Same printed stream number on two **PFD** sheets stay page-scoped in the combined plant KG (`P1:203` vs `P2:203`).  
5. Excel Equip List gets **one sheet per PFD page** (see `extract/pages_index.json` → `hmb_sources`).  
6. **Inter-PFD connectors (rule 5):** record off-page FROM/TO callouts with remote PFD number, equipment tag, and stream number into `connectors[]`. Match across sheets so process flow continues correctly (`extract/connector_matches.json`).

`run_auto.py` already loops pages; when you improve vision extract, edit the **matching page folder**, then rebuild KG + Excel.

## Reading order (per page)

1. Open that page’s `overview_view.png`, then `overview.png` if you need more detail.  
2. Read title block: drawing number, title, revision, and **Area/Module** (Area-100, Area-A, …) → `module_or_area`.  
3. Read the **equipment list at the top of the PFD** (tag + name). For non-API-14C tags, the **name** is the source for equipment kind (heater / reactor / scrubber / …).  
4. List every tagged equipment symbol (API-14C: `HBG-5870`; plant/non-API-14C: `E-201`, `E-20101`, …).  
5. For each equipment, trace connected lines and record **diamond** stream numbers as `inlet_streams` / `outlet_streams` in flow order.  
6. Note dashed package boxes → `parent_package`.  
7. Note redundancy callouts (e.g. `2x100%`) near the equipment list or symbols.  
8. Open that page’s `hmb_band.png`. If digits are hard to read, use `crop.py` on the HMB region or zoomed overview crops.  
9. Read **that page’s** HMB grid: stream columns × property rows.  
10. Do not invent numbers. Unreadable cells → `null` + note in `notes`.

## `pfd_equipment.json` shape

```json
{
  "schema_version": "1.0",
  "drawing_number": "…",
  "title": "…",
  "revision": "…",
  "module_or_area": "Area-100",
  "equipment": [
    {
      "tag": "HBG-5870",
      "name": "FUEL GAS EXCHANGER",
      "kind": "exchanger",
      "parent_package": null,
      "redundancy": null,
      "inlet_streams": ["13"],
      "outlet_streams": ["14"],
      "notes": null,
      "confidence": 0.9
    }
  ],
  "stream_ids": ["13", "14"],
  "notes": []
}
```

`kind` hint (optional): `exchanger` | `vessel` | `heater` | `pump` | `compressor` | `package` | `other`.

## `hmb_streams.json` shape

Capture properties **as printed** (usually °F, psig). Scripts convert to barg / °C for the Excel.

```json
{
  "schema_version": "1.0",
  "unit_system": "US customary as printed on PFD",
  "streams": {
    "13": {
      "stream_id": "13",
      "vapour_fraction": 1.0,
      "temperature_F": 104.98,
      "pressure_psig": 686.3,
      "molar_flow_lbmol_hr": 2500.0,
      "mass_flow_lb_hr": 58223.68,
      "mass_density_lb_ft3": 3.3,
      "std_vapor_volume_l_min": 450000.0,
      "std_gas_flow_mmscfd": null,
      "enthalpy_Btu_hr": null,
      "mole_fractions": {},
      "extras": {}
    }
  },
  "notes": []
}
```

Include every stream id referenced by equipment inlets/outlets. Phase labels like `15L` / `15V` are separate stream ids when printed that way.

**Capacity / MMSCFD:** capture HMB row **Standard vapor volume flow** in **L/min** as `std_vapor_volume_l_min`.  
Scripts convert: `MMSCFD = L/min × 35.3147 × 1440 / 1e9` (0 °C, 1 atm basis).

**OCR digit hardening:** HMB OCR runs multi-pass preprocess + consensus, normalizes letter→digit (`S→5`, `B→8`), and repairs **3↔5↔8** confusions using bounds / mass+MW / bundled reference. OCR must not overwrite a better existing value (`accept_ocr_numeric`).

## Self-check before build

- [ ] Every equipment tag on the PFD appears once  
- [ ] Duplex tags (`HAP-2856/2857`) kept as one item with `redundancy` if shown  
- [ ] Inlet/outlet diamonds match line connectivity  
- [ ] Every inlet/outlet id exists under `hmb_streams.streams`  
- [ ] No invented HMB numbers  

## Then run

```bash
python scripts/build_equipment_list.py <work>
```

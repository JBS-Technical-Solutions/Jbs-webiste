---
name: pfd-to-el
description: Converts Process Flow Diagrams (PFD PDFs) with on-sheet HMB into a process knowledge graph (Equipment + Stream + FEEDS), then fills an Equipment List Excel from that graph using API-14C tags and deterministic HMB rules. Use when the user wants PFD → knowledge graph, PFD → equipment list, or PFD like pid-to-kg.
---

# PFD → Knowledge Graph → Equipment List

Same architecture as **`pid-to-kg`**, then a datasheet step:

```
PFD PDF → extract JSON → kg/graph.json → Equipment List Excel
```

Work is split between deterministic scripts and you:

- **Scripts** render the PDF, OCR HMB when possible, **build the knowledge graph**, apply API-14C + filling rules from the graph, write Excel.
- **You** improve extraction when auto/OCR misses tags, stream diamonds, or HMB cells. Scripts do not call an external vision API key.

All scripts are in `scripts/` next to this file. Call them by full path (commands below abbreviate as `scripts/`). Keep the work directory in the user's project folder, e.g. `PFD to Knowledge Graph/work/<job>`.

**Setup.** Python 3.10+. Before the first run:

```bash
pip install -r <skill dir>/scripts/requirements.txt
```

Use a venv if the user's Python is shared. If Python is missing, tell them to install it from python.org and stop.

## Ground rules

- **One PFD job per work directory.** Do not mix unrelated drawings in the same `work/` folder.
- **Multi-page PDF = multiple PFD sheets.** Each page is one PFD. Excel gets **one Equip List sheet per page**, named by **PDF page** (`Page 1`, `Page 3`, …) — not by drawing code. (`extract/pages/page_NN/`, `kg/pages/page_NN/`, `extract/pages_index.json`).
- **Large PDFs (20–100+ pages):** use batched `run_auto.py` — `--pages 1-15`, `--resume`, `--cleanup-overview`, `--format jpeg`, `--long-edge 3000`, `--incremental-excel`. Pages stream one-at-a-time; `pages_index.json` upserts by page number.
- **HMB stream data (rule 4)** may be on the **same page**, **another PDF page**, or an **Excel** file (`--hmb-excel` / `work/*hmb*.xlsx`). Cap / Duty / dP / Op–Des use **inlet & outlet stream** IDs only.
- **Multi-PFD connectors (rule 5):** match off-page links by remote **PFD number**, **equipment tag**, and **stream number**; combined KG gets inter-sheet `FEEDS` (`extract/connector_matches.json`).
- **Equipment List template:** always `templates/Equipment list template.xlsx` (= `Equipment list template_1.xlsx`). Includes Sr. No. (col A). Never use an older Equip List layout.
- **Equipment Types Summary:** `references/equipment_types_catalog.json` (from `Equipment_Types_Summary.docx`) informs Type Name / process family for the Equip List; it does not invent HMB values.
- **Stream number = diamond on a line** (number inside, e.g. `203`) — same key as the HMB column (any rule-4 source). See `references/images/stream_number_diamond.png`.
- **Design parameters only via stream numbers** linked to that equipment. No diamond on the equipment → Cap / Duty / dP / Op–Des P–T / Motor stay blank.
- **Closely connected diamonds only:** use the nearest stream diamonds on nozzles / lines touching the equipment symbol — never distant / off-page / neighbour-equipment diamonds (see `link_stream_diamonds.py` + `stream_topology.json`).
- **Record only what is drawn / printed.** Never invent tags, stream numbers, or HMB values. Unreadable → `null` + a note.
- **Agent does the vision.** Do not ask the user for `ANTHROPIC_API_KEY` / `OPENAI_API_KEY` / Gemini keys for this skill. You read each page’s `overview.png` and `hmb_band.png` (and crops) yourself.
- **Engineer review required.** Say plainly that the Excel is machine-assisted.

## Workflow

Copy this checklist and tick it off:

**Fast path (extract → knowledge graph → Excel):**

```bash
python scripts/run_auto.py <pdf> --work <work>
```

Writes `extract/*.json`, `kg/graph.json`, `kg/summary.md`, and Excel.

**Full checklist:**

```
- [ ] 1. Render:   python scripts/render_pfd.py <pdf> --work <work>
- [ ] 2. Orient:   open pages/page_01/overview.png; re-render if text is not upright
- [ ] 3. Auto:     python scripts/run_auto.py <pdf> --work <work> --skip-render --keep-hmb
- [ ] 4. Extract:  improve extract/pfd_equipment.json + extract/hmb_streams.json from images
- [ ] 5. Graph:    python scripts/build_kg.py <work>
- [ ] 6. Excel:    python scripts/build_equipment_list.py <work>   # reads kg/graph.json
- [ ] 7. QA:       check kg/summary.md + Excel vs drawing; fix JSON and rebuild
- [ ] 8. Report:   path to graph + Excel, row count, open issues
```

Ontology: [references/pfd_kg_ontology.md](references/pfd_kg_ontology.md)


### 1–2. Render and orientation

`render_pfd.py` writes under `<work>/`:

- `manifest.json`
- `pages/page_NN/overview.png` — full-page render  
- `pages/page_NN/overview_view.png` — smaller view for quick reading  
- `pages/page_NN/hmb_band.png` — lower-left HMB crop (typical layout)  
- `extract/` — empty folder ready for your JSON  

If the sheet is rotated, re-run with `--rotation 90` (clockwise). Orient by process labels, not the title block alone.

```bash
python scripts/crop.py <work> --page 1 --bbox 0.40 0.20 0.55 0.35
```

### 3. Hints (optional)

`make_hints.py` writes `hints/tags.json` from the PDF text layer (and OCR if installed). Hints are candidates only — you still verify on the drawing. QA can use them to catch missed tags.

### 4. Extract (you)

Follow **[references/extraction_procedure.md](references/extraction_procedure.md)** exactly.

Write:

1. `<work>/extract/pfd_equipment.json` — title block, equipment tags, inlet/outlet stream diamonds, package, redundancy  
2. `<work>/extract/hmb_streams.json` — HMB columns keyed by stream id  

Schemas: `references/schema/pfd_equipment.schema.json`, `references/schema/hmb_streams.schema.json`.  
Example extracts: `examples/pfd_equipment.json`, `examples/hmb_streams.json`.

Also read when needed:

- [references/filling_rules.md](references/filling_rules.md) — what the Excel columns will become  
- [references/api14c_tags.md](references/api14c_tags.md) — tag letter meanings  

Save both JSON files before building so a long job never holds everything only in chat context.

### 5–6. Build and QA

```bash
python scripts/build_equipment_list.py <work>
```

Writes Excel (default under the project `outputs/` if that folder exists next to the work parent, else `<work>/Equipment_List.xlsx`) and prints a one-line preview per row.

Check:

- Every tagged equipment on the PFD has a row  
- Inlet/outlet stream ids match diamonds and exist in the HMB JSON  
- Op P/T and Design P/T look sane vs the printed HMB (°F/psig → barg/°C in Excel)  
- Missing enthalpy → duty / motor kW blank (correct per rules)

Fix the JSON and rebuild until the preview matches the drawing.

### 7. Report

Tell the user:

- Excel path  
- Equipment count and tags  
- Any streams/tags left uncertain  
- That a qualified engineer must review before design or procurement  

## Outputs

| File | Role |
|------|------|
| `extract/pfd_equipment.json` | Your PFD read |
| `extract/hmb_streams.json` | Your HMB read |
| `*Equipment_List.xlsx` | Filled template (deterministic rules) |

## Not in scope

- Full P&ID instrument / control-loop graph (use `pid-to-kg` for that detail). This skill builds a **PFD process graph** (Equipment + Stream + FEEDS) and the equipment-list datasheet.  
- Inventing detailed mechanical datasheet fields beyond the filling rules  
- Calling third-party vision APIs from scripts  

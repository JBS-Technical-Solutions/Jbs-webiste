# PFD knowledge graph ontology

Mirrors `pid-to-kg` node-link shape, scoped to process flow + HMB (no instrument loops).

## Pipeline

```
PFD PDF → extract (equipment + stream links + HMB)
        → kg/graph.json
        → Equipment List Excel (from graph)
```

## Node types

| Type | Id | Role |
|---|---|---|
| `Plant` | `PLANT:<id>` | Facility root |
| `Sheet` | `SHEET:<drawing>` | One PFD sheet |
| `Equipment` | tag (e.g. `E-20101`) | Tagged process equipment |
| `Stream` | `STREAM:<n>` | HMB column / stream diamond; process data in `attributes` |

## Edge types

| Type | From → To | Meaning |
|---|---|---|
| `PART_OF` | Sheet→Plant, Equipment→Sheet | Containment |
| `HAS_INLET` | Equipment → Stream | Stream diamond into equipment |
| `HAS_OUTLET` | Equipment → Stream | Stream diamond out of equipment |
| `FEEDS` | Equipment → Equipment | **Derived**: same stream id is outlet of A and inlet of B (`via_stream`). Also **inter-sheet** when off-page connectors match (rule 5). |
| `SAME_STREAM` | Stream → Stream | Inter-sheet: same printed stream id linked by matched connectors (rule 5c) |

## Equipment list from graph

For each `Equipment` node:

- If no inlet/outlet stream ids → Cap / Duty / dP / Op–Des P–T stay **blank**
- Else look up linked `Stream` attributes (T, P, H, L/min, …) and apply filling rules

Same rules as `references/filling_rules.md`.

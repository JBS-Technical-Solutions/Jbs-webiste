"""Deterministic equipment-list filling from PFD + HMB.

Encoded from ``Rules_Filling Equipment List.docx``:

Tag / identity
- API-14C: 1st letter → Type; next letters → Modifier; first 2 digits → System; last 2 → Number
- Parent package / redundancy from PFD; Module left blank

Process columns (only when inlet/outlet stream numbers exist)
- Capacity: identify each linked stream as gas / liquid / solid, then:
  - Gas → MMSCFD (printed Standard vapor L/min or printed MMSCFD; if the HMB
    has no standard-vapor row at all, composition Cap_i =
    (component_lb_h / MW) * 379.49 * (24/1e6) for formula compounds only)
  - Liquid or solid particles → m³/h when printed volumetric flow OR
    mass+density is available; otherwise kg/h from printed mass
  Prefer inlet diamond(s); if a stream's Cap cannot be computed from the inlet,
  use the paired / outlet diamond(s).
- Duty (kW): |ΔH| inlet→outlet for ANY equipment with stream links + enthalpy
  (HEX, heater, compressor, pump, …). Multi-side → max side |ΔH|.
- Differential pressure (bar): inlet − outlet per fluid path; multi (hot+cold) → both
- Operating P (barg) / T (°C): highest on each fluid path; multi → both hot & cold
- Design P: 110% of max operating P across paths; Design T: max Op T + 30°C
- Motor/heater power (kW): 125% of |ΔH| for motor (pump/compressor/drive) and heater
- **No round-off on answers** — write the actual calculated value (e.g. duty 8.95, not 9.0).

Hard rule — identify closely connected fluid paths first:
- Always read the diamonds closely connected to that equipment (nearest on
  nozzles / lines touching the symbol — not distant / off-page diamonds) and
  pair each fluid path as inlet→outlet before Cap / Duty / dP / Op–Des / Motor.
- HEX example (E-20101): fluid 1 = 202→203, fluid 2 = 205→206 (never cross-pair).
- Dryer example (M-104): solids 102→103, gas 107→108.
- Prefer ``duty_inlet_streams`` / ``duty_outlet_streams`` when recorded (index-paired).
- Else equal-length inlet/outlet lists → pair by index. Unequal multi without
  recorded pairs → first pair only (do not invent distant nozzles).
"""

from __future__ import annotations

from typing import Iterable, Optional, Union

from .models import EquipmentItem, EquipmentListRow, HmbTable, PfdExtraction, StreamData
from .tags import describe_equipment, equipment_family, parse_equipment_tag
from .molecular_weights import capacity_mmscfd_from_components
from .units import (
    F_to_C,
    kg_hr_to_m3_hr,
    kg_hr_from_lb_hr,
    lb_hr_to_m3_hr,
    mmscfd_from_std_vapor_l_min,
    psig_to_barg,
)


def _streams(hmb: HmbTable, ids: Iterable[str]) -> list[StreamData]:
    out: list[StreamData] = []
    for i in ids:
        s = hmb.streams.get(str(i))
        if s:
            out.append(s)
    return out


def _max_attr(streams: list[StreamData], attr: str) -> Optional[float]:
    vals = [getattr(s, attr) for s in streams if getattr(s, attr) is not None]
    return max(vals) if vals else None


def _actual(v: Optional[float]) -> Optional[float]:
    """Keep the calculated float — do not round answers for the equipment list."""
    if v is None:
        return None
    return float(v)


def _op_T_C(streams: list[StreamData]) -> Optional[float]:
    """Highest temperature between inlet and outlet (°C)."""
    t_c = _max_attr(streams, "temperature_C")
    if t_c is not None:
        return _actual(t_c)
    return _actual(F_to_C(_max_attr(streams, "temperature_F")))


def _op_P_barg(streams: list[StreamData]) -> Optional[float]:
    """Highest pressure between inlet and outlet (barg)."""
    p = _max_attr(streams, "pressure_barg")
    if p is not None:
        return _actual(p)
    return _actual(psig_to_barg(_max_attr(streams, "pressure_psig")))


def _stream_P_barg(s: StreamData) -> Optional[float]:
    if s.pressure_barg is not None:
        return s.pressure_barg
    return psig_to_barg(s.pressure_psig)


def _stream_H_kW(s: StreamData) -> Optional[float]:
    if s.enthalpy_kW is not None:
        return s.enthalpy_kW
    if s.enthalpy_Btu_hr is not None:
        return s.enthalpy_Btu_hr * 0.00029307107
    return None


def _flow_mmscfd_printed(s: StreamData) -> Optional[float]:
    """Gas Capacity MMSCFD only from printed HMB values.

    Uses Standard vapor volume (L/min) or printed ``std_gas_flow_mmscfd``.
    If neither is on the HMB for this stream → None (never invent from mass+MW
    when a standard-vapor row exists elsewhere on the sheet).
    """
    if s.std_vapor_volume_l_min is not None:
        return mmscfd_from_std_vapor_l_min(s.std_vapor_volume_l_min)
    if s.std_gas_flow_mmscfd is not None:
        return s.std_gas_flow_mmscfd
    return None


def _mass_kg_hr(s: StreamData) -> Optional[float]:
    """Printed total mass flow. kg/h when stored, otherwise lb/h converted."""
    if s.mass_flow_kg_hr is not None:
        return float(s.mass_flow_kg_hr)
    return kg_hr_from_lb_hr(s.mass_flow_lb_hr)


def _fmt_one_mass_kg_hr(s: StreamData) -> Optional[str]:
    kg = _mass_kg_hr(s)
    if kg is None:
        return None
    return f"{s.stream_id}:{kg:.10g} kg/h"


def _flow_m3_hr(s: StreamData) -> Optional[float]:
    """Actual volumetric flow: printed m³/h, else mass/density."""
    printed = _printed_volumetric_m3_hr(s)
    if printed is not None:
        return printed
    v = kg_hr_to_m3_hr(s.mass_flow_kg_hr, s.mass_density_kg_m3)
    if v is not None:
        return v
    # lb/h + lb/ft3, or kg/h + lb/ft3 via mass conversion
    v = lb_hr_to_m3_hr(s.mass_flow_lb_hr, s.mass_density_lb_ft3)
    if v is not None:
        return v
    kg = _mass_kg_hr(s)
    if kg is not None and s.mass_density_kg_m3:
        return kg_hr_to_m3_hr(kg, s.mass_density_kg_m3)
    return None


def _printed_volumetric_m3_hr(s: StreamData) -> Optional[float]:
    if s.volumetric_flow_m3_hr is not None:
        try:
            v = float(s.volumetric_flow_m3_hr)
            return v if v > 0 else None
        except (TypeError, ValueError):
            pass
    extras = s.extras or {}
    for key in (
        "volumetric_flow_m3_hr",
        "volume_flow_m3_hr",
        "volumetric_flow_m3h",
        "actual_volume_m3_hr",
    ):
        raw = extras.get(key)
        if raw is None:
            continue
        try:
            v = float(raw)
            return v if v > 0 else None
        except (TypeError, ValueError):
            continue
    return None


def _density_kg_m3(s: StreamData) -> Optional[float]:
    if s.mass_density_kg_m3 is not None:
        try:
            v = float(s.mass_density_kg_m3)
            return v if v > 0 else None
        except (TypeError, ValueError):
            return None
    if s.mass_density_lb_ft3 is not None:
        try:
            v = float(s.mass_density_lb_ft3)
            return v * 16.018463374 if v > 0 else None
        except (TypeError, ValueError):
            return None
    return None


def _component_masses(s: StreamData) -> dict[str, float]:
    comps = dict(s.component_mass_lb_hr or {})
    if comps:
        return comps
    extra = (s.extras or {}).get("component_mass_lb_hr")
    return dict(extra) if isinstance(extra, dict) else {}


_SOLID_KEYS = (
    "wood",
    "biomass",
    "ash",
    "char",
    "coke",
    "sand",
    "catalyst",
    "sand/catalyst solids",
    "catalyst solids",
)

_GAS_LIKE_KEYS = (
    "nitrogen",
    "n2",
    "oxygen",
    "o2",
    "argon",
    "ar",
    "hydrogen",
    "h2",
    "carbon dioxide",
    "co2",
    "carbon monoxide",
    "co",
    "methane",
    "ch4",
    "steam",
    "so2",
    "no2",
    "h2s",
    "ethylene",
    "ethane",
    "propane",
    "propylene",
)


def _solid_mass_fraction(s: StreamData) -> float:
    comps = {str(k).lower(): float(v) for k, v in _component_masses(s).items() if v}
    if not comps:
        return 0.0
    total = sum(comps.values()) or 1.0
    solid_mass = sum(v for k, v in comps.items() if any(sk in k for sk in _SOLID_KEYS))
    return solid_mass / total


def _stream_phase(s: StreamData) -> str:
    """Classify HMB stream material as gas | liquid | solid for Capacity units."""
    if _solid_mass_fraction(s) >= 0.4:
        return "solid"

    try:
        if s.vapour_fraction is not None:
            vf = float(s.vapour_fraction)
            if vf >= 0.5:
                return "gas"
            return "liquid"
    except (TypeError, ValueError):
        pass

    dens = _density_kg_m3(s)
    if dens is not None:
        if dens < 50.0:
            return "gas"
        return "liquid"

    # Printed standard vapor / MMSCFD without other phase cues → gas
    if s.std_vapor_volume_l_min is not None or s.std_gas_flow_mmscfd is not None:
        return "gas"

    comps = {str(k).lower(): float(v) for k, v in _component_masses(s).items() if v}
    if comps:
        total = sum(comps.values()) or 1.0
        gas_mass = sum(
            v for k, v in comps.items() if any(gk == k or gk in k for gk in _GAS_LIKE_KEYS)
        )
        water_mass = sum(
            v for k, v in comps.items() if k in {"water", "h2o"} or "water" in k
        )
        if gas_mass / total >= 0.3:
            return "gas"
        if water_mass / total >= 0.8:
            return "liquid"

    return "liquid"


def _fmt_gas_capacity(s: StreamData, *, allow_composition: bool) -> Optional[str]:
    """Gas Cap: prefer MMSCFD; fall back to printed mass kg/h when no std-vapor row."""
    mm = _flow_mmscfd_printed(s)
    if mm is not None:
        return f"{s.stream_id}:{mm:.4g} MMSCFD"
    if allow_composition:
        mm_c = capacity_mmscfd_from_components(_component_masses(s))
        if mm_c is not None:
            return f"{s.stream_id}:{mm_c:.10g} MMSCFD"
    # Many HMB sheets print vapour mass (lb/h) without Standard vapor / MMSCFD.
    # Leaving Cap blank made late PFD Equip Lists look empty despite good HMB.
    return _fmt_one_mass_kg_hr(s)


def _fmt_liquid_or_solid_capacity(s: StreamData) -> Optional[str]:
    """Liquid / solid Cap: m³/h when vol or density available, else kg/h."""
    m3 = _flow_m3_hr(s)
    if m3 is not None:
        return f"{s.stream_id}:{m3:.10g} m3/h"
    return _fmt_one_mass_kg_hr(s)


def _fmt_one_stream_capacity(
    s: StreamData, *, allow_composition: bool
) -> Optional[str]:
    """Phase-aware Cap for one stream diamond."""
    phase = _stream_phase(s)
    if phase == "gas":
        return _fmt_gas_capacity(s, allow_composition=allow_composition)
    return _fmt_liquid_or_solid_capacity(s)


def _fmt_streams_capacity(
    streams: list[StreamData], *, allow_composition: bool
) -> Optional[str]:
    parts = [
        p
        for p in (
            _fmt_one_stream_capacity(s, allow_composition=allow_composition)
            for s in streams
        )
        if p
    ]
    return "; ".join(parts[:4]) if parts else None


def _fmt_capacity(
    family: str,
    inlets: list[StreamData],
    outlets: list[StreamData],
    *,
    use_printed_mass: bool = False,
) -> Optional[str]:
    """Capacity by stream phase: gas→MMSCFD; liquid/solid→m³/h else kg/h.

    ``use_printed_mass`` means the HMB has no Standard vapor row → gas Cap may
    use composition Σ(w/MW)*379.49*(24/1e6). Prefer inlet diamonds; if an inlet
    cannot yield Cap, try the index-paired outlet; if no inlets, use outlets.
    """
    allow_composition = bool(use_printed_mass)

    # Compressor: single gas Cap (no stream-id prefix when one value)
    if family == "compressor":
        s = inlets[0] if inlets else (outlets[0] if outlets else None)
        if not s:
            return None
        txt = _fmt_one_stream_capacity(s, allow_composition=allow_composition)
        if txt and ":" in txt and ";" not in txt and _stream_phase(s) == "gas":
            return txt.split(":", 1)[1]
        return txt

    # Pump: liquid Cap at suction — m³/h if density/vol available, else kg/h
    if family == "pump":
        s = inlets[0] if inlets else (outlets[0] if outlets else None)
        if not s:
            return None
        m3 = _flow_m3_hr(s)
        if m3 is not None:
            return f"{m3:.10g} m3/h"
        kg = _mass_kg_hr(s)
        return f"{kg:.10g} kg/h" if kg is not None else None

    # HEX / vessel / dryer / filter / other: each fluid-path inlet by phase
    src = list(inlets)
    if family in {"exchanger", "heater"} and not src:
        src = list(outlets)

    if src:
        parts: list[str] = []
        for i, s_in in enumerate(src):
            p = _fmt_one_stream_capacity(s_in, allow_composition=allow_composition)
            if p is None and i < len(outlets):
                p = _fmt_one_stream_capacity(
                    outlets[i], allow_composition=allow_composition
                )
            if p:
                parts.append(p)
        if parts:
            return "; ".join(parts[:4])
        # Inlets present but none usable → try all outlets
        return _fmt_streams_capacity(list(outlets), allow_composition=allow_composition)

    return _fmt_streams_capacity(list(outlets), allow_composition=allow_composition)


def _hmb_prints_std_vapor(hmb: HmbTable) -> bool:
    for s in hmb.streams.values():
        if s.std_vapor_volume_l_min is not None or s.std_gas_flow_mmscfd is not None:
            return True
    return False


def _side_enthalpy_deltas_kW(
    inlets: list[StreamData], outlets: list[StreamData]
) -> list[float]:
    """|ΔH| per paired inlet[i]→outlet[i], else single-path |ΔH|."""
    deltas: list[float] = []
    n = min(len(inlets), len(outlets))
    if n >= 1:
        for i in range(n):
            hi = _stream_H_kW(inlets[i])
            ho = _stream_H_kW(outlets[i])
            if hi is not None and ho is not None:
                deltas.append(abs(ho - hi))
    if deltas:
        return deltas
    # Fallback: overall |ΣH_out − ΣH_in|
    hins = [_stream_H_kW(s) for s in inlets]
    houts = [_stream_H_kW(s) for s in outlets]
    if any(v is None for v in hins + houts) or not hins or not houts:
        return []
    return [abs(sum(houts) - sum(hins))]  # type: ignore[arg-type]


def _exchanger_duty_kW(inlets: list[StreamData], outlets: list[StreamData]) -> Optional[float]:
    """Enthalpy difference between inlet and outlet (kW). Multi-side → max side |ΔH|.

    Returns the actual calculated value (no round-off).
    """
    deltas = _side_enthalpy_deltas_kW(inlets, outlets)
    if not deltas:
        return None
    return _actual(max(deltas))


def _path_dP_bar(inlet: StreamData, outlet: StreamData) -> Optional[float]:
    pin = _stream_P_barg(inlet)
    pout = _stream_P_barg(outlet)
    if pin is None or pout is None:
        return None
    return _actual(pin - pout)


def _diff_pressure_bar(inlets: list[StreamData], outlets: list[StreamData]) -> Optional[float]:
    """Single-path (or max-|drop| fallback) inlet − outlet pressure (bar)."""
    n = min(len(inlets), len(outlets))
    if n >= 1:
        best: Optional[float] = None
        best_abs = -1.0
        for i in range(n):
            dp = _path_dP_bar(inlets[i], outlets[i])
            if dp is None:
                continue
            if abs(dp) > best_abs:
                best_abs = abs(dp)
                best = dp
        if best is not None:
            return best
    return None


def _fmt_per_path_values(
    inlets: list[StreamData],
    outlets: list[StreamData],
    in_ids: list[str],
    out_ids: list[str],
    *,
    kind: str,
) -> tuple[Union[float, str, None], Optional[float]]:
    """Per fluid-path OpT / OpP / dP.

    Returns (display_value, numeric_max_for_design).
    Single path → float; hot+cold (2+) → ``in→out:val; …`` string with both sides.
    """
    n = min(len(inlets), len(outlets), len(in_ids), len(out_ids))
    if n < 1:
        # Outlet-only / inlet-only equipment
        all_s = list(inlets) + list(outlets)
        if kind == "dP":
            return None, None
        if kind == "OpT":
            v = _op_T_C(all_s)
            return v, v
        v = _op_P_barg(all_s)
        return v, v

    path_vals: list[tuple[str, float]] = []
    for i in range(n):
        label = f"{in_ids[i]}->{out_ids[i]}"
        if kind == "dP":
            v = _path_dP_bar(inlets[i], outlets[i])
        elif kind == "OpT":
            v = _op_T_C([inlets[i], outlets[i]])
        else:  # OpP
            v = _op_P_barg([inlets[i], outlets[i]])
        if v is not None:
            path_vals.append((label, v))

    if not path_vals:
        return None, None

    numeric_max = max(v for _, v in path_vals)
    if len(path_vals) == 1:
        return path_vals[0][1], numeric_max

    if kind == "dP":
        unit = "bar"
    elif kind == "OpT":
        unit = "C"
    else:
        unit = "barg"

    # Actual calculated values — no forced decimal round-off in the cell text
    display = "; ".join(f"{label}:{val:g} {unit}" for label, val in path_vals)
    return display, numeric_max


def _motor_heater_kW(family: str, inlets: list[StreamData], outlets: list[StreamData]) -> Optional[float]:
    """125% of |ΔH| for motor (pump/compressor/drive) and heater (actual value, no round-off)."""
    if family not in {"heater", "pump", "compressor"}:
        return None
    duty = _exchanger_duty_kW(inlets, outlets)
    if duty is None:
        return None
    return _actual(1.25 * duty)


def _fluid_path_pair_ids(eq: EquipmentItem) -> tuple[list[str], list[str], bool]:
    """Resolve inlet↔outlet fluid-path pairs for ALL process columns.

    Use only stream diamonds **closely connected** to the equipment (nearest on
    nozzles / lines touching the symbol). Pair each fluid path correctly before
    Cap / Duty / dP / Op–Des / Motor. Never use distant / off-page diamonds.

    Example — E-20101 feed-product HEX (from PFD):
      Fluid 1: 202 (inlet) → 203 (outlet)
      Fluid 2: 205 (inlet) → 206 (outlet)
    Example — M-104 dryer: solids 102→103, gas 107→108.

    Priority:
    1. Explicit ``duty_inlet_streams`` / ``duty_outlet_streams`` (paired by index)
    2. Equal-length multi inlet/outlet → index-aligned fluid paths (HEX hot/cold)
    3. Unequal multi without recorded pairs → first inlet + first outlet only
    4. Single-path equipment → the only inlet/outlet lists
    """
    ins = list(eq.inlet_streams or [])
    outs = list(eq.outlet_streams or [])
    multi = len(ins) > 1 or len(outs) > 1
    if not multi:
        return ins, outs, False
    if eq.duty_inlet_streams or eq.duty_outlet_streams:
        cin = list(eq.duty_inlet_streams) if eq.duty_inlet_streams else ins[:1]
        cout = list(eq.duty_outlet_streams) if eq.duty_outlet_streams else outs[:1]
        return cin, cout, True
    # Same count → treat lists as ordered fluid paths (202→203, 205→206)
    if len(ins) >= 1 and len(ins) == len(outs):
        return ins, outs, True
    # Unequal multi without recorded pairs → one pair only
    return (ins[:1] if ins else []), (outs[:1] if outs else []), True


# Back-compat alias used by older call sites / tests
_closest_pair_ids = _fluid_path_pair_ids


def fill_row(
    eq: EquipmentItem,
    hmb: HmbTable,
    *,
    module_or_area: str | None = None,
) -> EquipmentListRow:
    """Fill one Equip List row.

    ``module_or_area`` comes from the PFD title block (rule 3). When absent,
    Module stays blank (retained old behaviour).
    """
    parsed = parse_equipment_tag(eq.tag)
    if not parsed:
        return EquipmentListRow(
            description=eq.name or eq.tag,
            type_name=eq.kind or "Equipment",
            module=module_or_area or None,
            comments=f"Tag '{eq.tag}' did not parse; columns B-F left blank",
            source_tag=eq.tag,
            inlet_streams=list(eq.inlet_streams),
            outlet_streams=list(eq.outlet_streams),
        )

    desc, type_name = describe_equipment(parsed, eq.name)
    family = equipment_family(parsed, eq.name)
    has_stream_ids = bool(eq.inlet_streams or eq.outlet_streams)

    # No stream numbers → do not invent process / design parameters
    if not has_stream_ids:
        return EquipmentListRow(
            equipment_type=parsed.equipment_type,
            equipment_modifier=parsed.equipment_modifier or "",
            dash="-",
            system=parsed.system,
            number=parsed.number,
            parent_package=eq.parent_package,
            redundancy=eq.redundancy,
            description=desc,
            type_name=type_name,
            module=module_or_area or None,
            capacity=None,
            exchanger_duty_kW=None,
            differential_pressure_bar=None,
            operating_pressure_barg=None,
            operating_temperature_C=None,
            design_pressure_barg=None,
            design_temp_C=None,
            heater_motor_kW=None,
            comments=(
                f"Source tag {parsed.tag_normalized}; "
                "no inlet/outlet stream numbers — process columns not calculated"
            ),
            source_tag=eq.tag,
            inlet_streams=[],
            outlet_streams=[],
        )

    pair_in_ids, pair_out_ids, used_pairs = _fluid_path_pair_ids(eq)
    pair_inlets = _streams(hmb, pair_in_ids)
    pair_outlets = _streams(hmb, pair_out_ids)
    calc_s = pair_inlets + pair_outlets

    # Op T / Op P / dP per fluid path (hot + cold both written when multi-side)
    op_T, op_T_max = _fmt_per_path_values(
        pair_inlets, pair_outlets, pair_in_ids, pair_out_ids, kind="OpT"
    )
    op_P, op_P_max = _fmt_per_path_values(
        pair_inlets, pair_outlets, pair_in_ids, pair_out_ids, kind="OpP"
    )
    dP, _ = _fmt_per_path_values(
        pair_inlets, pair_outlets, pair_in_ids, pair_out_ids, kind="dP"
    )
    # Design from overall max across fluid paths (actual calculated, no round-off)
    des_P = _actual(op_P_max * 1.10) if op_P_max is not None else None
    des_T = _actual(op_T_max + 30.0) if op_T_max is not None else None

    comments_parts = [
        f"Source tag {parsed.tag_normalized}",
        f"In: {','.join(eq.inlet_streams) or '-'}",
        f"Out: {','.join(eq.outlet_streams) or '-'}",
    ]
    if used_pairs:
        n = min(len(pair_in_ids), len(pair_out_ids))
        path_txt = ", ".join(
            f"{pair_in_ids[i]}→{pair_out_ids[i]}" for i in range(n)
        ) or f"{','.join(pair_in_ids) or '-'} → {','.join(pair_out_ids) or '-'}"
        comments_parts.append(f"Fluid path pairs: {path_txt}")
        unequal = len(eq.inlet_streams or []) != len(eq.outlet_streams or [])
        if unequal and not (eq.duty_inlet_streams or eq.duty_outlet_streams):
            comments_parts.append(
                "WARNING: multi inlet/outlet but fluid-path pairs not recorded — used first pair only"
            )
    if eq.inlet_streams and not _streams(hmb, eq.inlet_streams):
        comments_parts.append("WARNING: inlet stream(s) missing in HMB")
    if eq.outlet_streams and not _streams(hmb, eq.outlet_streams):
        comments_parts.append("WARNING: outlet stream(s) missing in HMB")
    missing_tp = [
        s.stream_id for s in calc_s if s.temperature_C is None and s.temperature_F is None
    ]
    if missing_tp:
        comments_parts.append(f"HMB incomplete for streams: {','.join(missing_tp)}")

    return EquipmentListRow(
        equipment_type=parsed.equipment_type,
        equipment_modifier=parsed.equipment_modifier or "",
        dash="-",
        system=parsed.system,
        number=parsed.number,
        parent_package=eq.parent_package,
        redundancy=eq.redundancy,
        description=desc,
        type_name=type_name,
        module=module_or_area or None,
        capacity=_fmt_capacity(
            family,
            pair_inlets,
            pair_outlets,
            use_printed_mass=not _hmb_prints_std_vapor(hmb),
        ),
        exchanger_duty_kW=_exchanger_duty_kW(pair_inlets, pair_outlets),
        differential_pressure_bar=dP,
        operating_pressure_barg=op_P,
        operating_temperature_C=op_T,
        design_pressure_barg=des_P,
        design_temp_C=des_T,
        heater_motor_kW=_motor_heater_kW(family, pair_inlets, pair_outlets),
        comments="; ".join(comments_parts),
        source_tag=eq.tag,
        inlet_streams=list(eq.inlet_streams),
        outlet_streams=list(eq.outlet_streams),
    )


def build_rows(pfd: PfdExtraction, hmb: HmbTable) -> list[EquipmentListRow]:
    # Rule 3: title-block Area/Module → every row's Module column (blank if absent)
    module = (pfd.module_or_area or "").strip() or None
    rows = [fill_row(eq, hmb, module_or_area=module) for eq in pfd.equipment]
    rows.sort(key=lambda r: (r.equipment_type, r.system, r.number, r.source_tag))
    return rows

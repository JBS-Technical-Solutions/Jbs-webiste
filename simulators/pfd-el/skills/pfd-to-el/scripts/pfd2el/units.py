"""Unit conversions used by filling rules."""

from __future__ import annotations

from typing import Optional


def F_to_C(t_f: Optional[float]) -> Optional[float]:
    if t_f is None:
        return None
    return (t_f - 32.0) * 5.0 / 9.0


def psig_to_barg(p_psig: Optional[float]) -> Optional[float]:
    if p_psig is None:
        return None
    return p_psig * 0.0689475729


def bar_diff_from_psig(p_in: Optional[float], p_out: Optional[float]) -> Optional[float]:
    if p_in is None or p_out is None:
        return None
    return abs(psig_to_barg(p_in) - psig_to_barg(p_out))  # type: ignore[arg-type]


KG_PER_LB = 0.45359237


def kg_hr_from_lb_hr(mass_lb_hr: Optional[float]) -> Optional[float]:
    """Printed Total Flow lb/h → kg/h. Unit conversion only."""
    if mass_lb_hr is None:
        return None
    return float(mass_lb_hr) * KG_PER_LB


def lb_hr_to_m3_hr(mass_lb_hr: Optional[float], density_lb_ft3: Optional[float]) -> Optional[float]:
    if mass_lb_hr is None or not density_lb_ft3 or density_lb_ft3 <= 0:
        return None
    ft3_hr = mass_lb_hr / density_lb_ft3
    return ft3_hr * 0.0283168466


def kg_hr_to_m3_hr(mass_kg_hr: Optional[float], density_kg_m3: Optional[float]) -> Optional[float]:
    """Actual volumetric flow at stream conditions."""
    if mass_kg_hr is None or not density_kg_m3 or density_kg_m3 <= 0:
        return None
    return mass_kg_hr / density_kg_m3


def mmscfd_from_kg_hr(mass_kg_hr: Optional[float], mw: Optional[float]) -> Optional[float]:
    """Std gas flow MMSCFD from mass + MW (ideal gas, 0 °C / 1 atm basis ≈ 22.414 Nm3/kmol)."""
    if mass_kg_hr is None or not mw or mw <= 0:
        return None
    kmol_hr = mass_kg_hr / mw
    nm3_hr = kmol_hr * 22.414
    # 1 MMSCFD = 1e6 scf/day; 1 Nm3 = 35.3147 scf
    mmscfd = nm3_hr * 35.3147 * 24.0 / 1_000_000.0
    return mmscfd


def mmscfd_from_std_vapor_l_min(l_min: Optional[float]) -> Optional[float]:
    """Convert HMB 'Standard vapor volume flow' (L/min @ 0 °C, 1 atm) → MMSCFD.

    PFD note basis matches Nm3 at 0 °C / 1 atm:
      L/min → m3/min (= /1000) → scf/min (* 35.3147) → scf/day (* 1440) → MMSCFD (/ 1e6)
    """
    if l_min is None:
        return None
    return float(l_min) * 35.3147 * 1440.0 / (1000.0 * 1_000_000.0)


def round_n(v: Optional[float], n: int = 2) -> Optional[float]:
    if v is None:
        return None
    return round(float(v), n)

"""Human-readable diagnosis reasons from residual fingerprints."""

from __future__ import annotations


def explain_fault(
    fault_type: str,
    severity: float,
    deltas: dict,
    confidence: float,
) -> str:
    """Build a short explanation for the UI."""
    d_power = deltas.get("delta_Power", 0.0)
    d_tout = deltas.get("delta_Outlet Temp", 0.0)
    d_pout = deltas.get("delta_Outlet Press", 0.0)
    d_eff = deltas.get("delta_Polytropic Efficiency", 0.0)

    if fault_type == "Healthy":
        return (
            "Performance is close to the healthy baseline. "
            f"Residuals are small (ΔPower={d_power:+.1f} hp, ΔTout={d_tout:+.1f} °F, "
            f"ΔPout={d_pout:+.1f} psia, ΔEff={d_eff:+.1f}%). "
            f"Confidence {confidence:.0%}."
        )

    if fault_type == "Fouling":
        return (
            f"Likely impeller fouling (~{severity:.1f}% deterioration rate). "
            "Compared with healthy baseline: outlet pressure drops sharply, "
            "efficiency falls, and delivered power/outlet temperature also drop "
            "for the same speed and flow — typical of fouled impeller performance. "
            f"(ΔPower={d_power:+.1f} hp, ΔTout={d_tout:+.1f} °F, "
            f"ΔPout={d_pout:+.1f} psia, ΔEff={d_eff:+.1f}%). "
            f"Confidence {confidence:.0%}."
        )

    if fault_type == "Seal_Leakage":
        return (
            f"Likely internal seal leakage (~{severity:.1f}% deterioration rate). "
            "Compared with healthy baseline: power rises and outlet temperature rises "
            "while apparent efficiency falls — hot discharge gas recycles to suction, "
            "so the machine works harder for the same net flow. "
            f"(ΔPower={d_power:+.1f} hp, ΔTout={d_tout:+.1f} °F, "
            f"ΔPout={d_pout:+.1f} psia, ΔEff={d_eff:+.1f}%). "
            f"Confidence {confidence:.0%}."
        )

    return f"Predicted condition: {fault_type} (~{severity:.1f}% rate). Confidence {confidence:.0%}."


def rule_hint(deltas: dict) -> str:
    """Simple physics hint alongside ML prediction."""
    d_power = deltas.get("delta_Power", 0.0)
    d_tout = deltas.get("delta_Outlet Temp", 0.0)
    d_pout = deltas.get("delta_Outlet Press", 0.0)

    if abs(d_power) < 5 and abs(d_tout) < 1 and abs(d_pout) < 10:
        return "Rule check: residuals near zero → Healthy pattern."
    if d_power > 5 and d_tout > 0.5:
        return "Rule check: higher power + higher Tout → Seal leakage pattern."
    if d_pout < -20 and d_power < 0:
        return "Rule check: large Pout drop + lower power → Fouling pattern."
    return "Rule check: mixed residuals — trust classifier probability."

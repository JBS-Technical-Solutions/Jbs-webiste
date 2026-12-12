"""Molecular weights (g/mol = lb/lbmol) for HMB component capacity.

Used when the HMB has no Standard vapor volume row:

  Cap_i = (component_mass_lb_hr / MW) * 379.49 * (24 / 1_000_000)
  Cap   = sum(Cap_i) over every present (non-zero) component
          that has a chemical formula (H2O, CO2, C18H26O, …).

Skip lumped materials with no chemical formula (Wood, Ash, Char, Coke,
Sand/Catalyst Solids, …) — do not invent a proxy MW for them.

The factor 379.49 scf/lbmol × 24 / 1e6 yields MMSCFD from lb/h + MW.
"""

from __future__ import annotations

from typing import Optional

# Lumped HMB rows with no single chemical formula — never used in Cap.
NON_FORMULA_COMPONENTS: set[str] = {
    "wood",
    "ash",
    "char",
    "coke",
    "sand/catalyst solids",
    "sand",
    "catalyst solids",
    "biomass",
    "catalyst",
}

# Canonical name → MW (lb/lbmol). Only species with a chemical formula.
# Aliases resolve via normalize_component_name.
MOLECULAR_WEIGHTS: dict[str, float] = {
    # Light inorganics / air
    "argon": 39.948,
    "ar": 39.948,
    "nitrogen": 28.0134,
    "n2": 28.0134,
    "oxygen": 31.9988,
    "o2": 31.9988,
    "hydrogen": 2.01588,
    "h2": 2.01588,
    "water": 18.01528,
    "h2o": 18.01528,
    "steam": 18.01528,
    "carbon dioxide": 44.0095,
    "co2": 44.0095,
    "carbon monoxide": 28.0101,
    "co": 28.0101,
    "methane": 16.0425,
    "ch4": 16.0425,
    "ammonia": 17.0305,
    "nh3": 17.0305,
    "h2s": 34.0809,
    "hydrogen sulfide": 34.0809,
    "so2": 64.0638,
    "sulfur dioxide": 64.0638,
    "no2": 46.0055,
    "nitrogen dioxide": 46.0055,
    "ethylene": 28.0532,
    "c2h4": 28.0532,
    "ethane": 30.0690,
    "propylene": 42.0797,
    "propene": 42.0797,
    "propane": 44.0956,
    "1-butene": 56.1063,
    "n-butane": 58.1222,
    "furan": 68.0740,
    "tetrahydrofuran": 72.1057,
    "2-methylfuran": 82.1008,
    "2,5-dimethylfuran": 96.1273,
    "phenol": 94.1112,
    "2-methylphenol": 108.1378,
    "3-methylphenol": 108.1378,
    "guaiacol": 124.1372,
    "1,2-benzenediol": 110.1106,
    "catechol": 110.1106,
    "vinylphenol": 120.1486,
    "isoeugenol": 164.2011,
    "coniferyl aldehyde": 178.1847,
    "vanillyl alcohol": 154.1633,
    "2,6-dimethoxyphenol": 154.1633,
    "2-methoxy-4-vinylphenol": 150.1746,
    "2-methyl-benzofuran": 132.1592,
    "1-naphthalenol": 144.1699,
    "1-methylnaphthalene": 142.1969,
    "1,4-dimethyl-phenanthrene": 206.2805,
    "dibenzothiophene": 184.2572,
    "decalin": 138.2499,
    "cyclohexane": 84.1595,
    "methyl-cyclohexane": 98.1861,
    "cis-1,2-dimethyl-cyclohexane": 112.2127,
    "trans-1,2-dimethylcyclohexane": 112.2127,
    "3-methyl decahydronaphthene": 152.2782,
    "2,3-dimethyl-phenol": 122.1644,
    "2,4,6-trimethylpyridine": 121.1796,
    "dimethoxytetrahydrofuran": 132.1577,
    # Elemental carbon when HMB prints "Carbon" (formula C) — not Char/Coke/Wood
    "carbon": 12.011,
    # Formula rows printed as-is on some NREL HMBs
    "c18h26o": 258.3994,
    "c21h26o2": 310.4306,
    "c21h34": 290.4941,
    "c22h28o2": 324.4572,
    "c14h24-n5": 262.3746,
    "c15h26-n4": 262.3964,
}

def normalize_component_name(name: str) -> str:
    s = (name or "").strip().lower().replace("_", " ")
    s = " ".join(s.split())
    aliases = {
        "h2o": "water",
        "co2": "carbon dioxide",
        "co": "carbon monoxide",
        "n2": "nitrogen",
        "o2": "oxygen",
        "ar": "argon",
        "h2": "hydrogen",
        "ch4": "methane",
        "nh3": "ammonia",
        "steam": "water",
        "sand / catalyst solids": "sand/catalyst solids",
        "sand/catalyst solid": "sand/catalyst solids",
        "vinylphenol": "vinylphenol",
        "vinyl phenol": "vinylphenol",
    }
    return aliases.get(s, s)


def molecular_weight(name: str) -> Optional[float]:
    key = normalize_component_name(name)
    if key in NON_FORMULA_COMPONENTS:
        return None
    if key in MOLECULAR_WEIGHTS:
        return MOLECULAR_WEIGHTS[key]
    # Try compact formula keys already lowercased
    compact = key.replace(" ", "").replace("/", "")
    if compact in NON_FORMULA_COMPONENTS:
        return None
    if compact in MOLECULAR_WEIGHTS:
        return MOLECULAR_WEIGHTS[compact]
    return None


def capacity_mmscfd_from_components(
    component_mass_lb_hr: dict[str, float] | None,
) -> Optional[float]:
    """Sum per-component Cap using the HMB composition formula.

    Cap_i = (w_i / MW_i) * 379.49 * (24 / 1_000_000)
    Only compounds with a chemical formula. Skip Wood/Ash/Char/Coke/Sand
    (no formula), blank/zero weights, and unknown MW.
    """
    if not component_mass_lb_hr:
        return None
    total = 0.0
    any_ok = False
    for name, weight in component_mass_lb_hr.items():
        if weight is None:
            continue
        try:
            w = float(weight)
        except (TypeError, ValueError):
            continue
        if w == 0.0:
            continue
        mw = molecular_weight(str(name))
        if mw is None or mw <= 0:
            continue
        total += (w / mw) * 379.49 * (24.0 / 1_000_000.0)
        any_ok = True
    return total if any_ok else None

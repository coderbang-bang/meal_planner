"""Unit conversion (PRD 9.2): same-kind only; mass<->volume needs density, else UNIT_INCOMPATIBLE.

  Chinese units are still accepted on input (勺 = tbsp, 杯 = cup).
"""
from __future__ import annotations

from .errors import AgentError

MASS = {"g": 1.0, "kg": 1000.0}
VOLUME = {"ml": 1.0, "l": 1000.0, "L": 1000.0, "tbsp": 15.0, "tsp": 5.0, "cup": 250.0, "勺": 15.0, "杯": 250.0}
COUNT = {"pcs": 1.0, "pack": 1.0, "个": 1.0, "包": 1.0}
WHITELIST = set(MASS) | set(VOLUME) | set(COUNT)


def kind(unit: str) -> str:
    if unit in MASS:
        return "mass"
    if unit in VOLUME:
        return "volume"
    if unit in COUNT:
        return "count"
    raise AgentError("UNIT_INCOMPATIBLE", f"unknown unit {unit!r}")


def convert(amount: float, from_unit: str, to_unit: str, density: float | None = None) -> float:
    """Convert `amount`. `density` is g/ml."""
    if from_unit == to_unit:
        return float(amount)
    kf, kt = kind(from_unit), kind(to_unit)
    table = {"mass": MASS, "volume": VOLUME, "count": COUNT}
    if kf == kt:
        return amount * table[kf][from_unit] / table[kt][to_unit]
    if {kf, kt} == {"mass", "volume"}:
        if not density:
            raise AgentError("UNIT_INCOMPATIBLE", f"{from_unit}->{to_unit} needs a density")
        if kf == "volume":                       # volume -> mass
            return amount * VOLUME[from_unit] * density / MASS[to_unit]
        return amount * MASS[from_unit] / density / VOLUME[to_unit]   # mass -> volume
    raise AgentError("UNIT_INCOMPATIBLE", f"{from_unit}->{to_unit}")

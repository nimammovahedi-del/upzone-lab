"""What Beverly Hills' own zoning allows today (homes per acre), for the SB 79 comparison.

Source: Beverly Hills 2021-2029 Housing Element, Appendix B (Tables B-3, B-5, B-7), redline 2024-02-06.
These are first-pass values; R-4 uses the top of each height-district range, and C-3 counts
housing only where the Mixed Use Overlay applies (1 home per 550 sq ft of lot).
"""
R1_DENSITY = 6.0           # Central area south of Santa Monica Blvd (most TOD-zone R-1 lots)
R4_DENSITY = 48.0          # R-4 height district C upper bound; A=36, B=44
MIXED_USE_DENSITY = 43560 / 550   # 79.2 homes/acre

def local_density(zone: str | None, mixed_use_overlay: bool = False) -> float | None:
    if not zone or zone in ("N/A",):
        return None
    z = zone.upper()
    if mixed_use_overlay:
        return MIXED_USE_DENSITY
    if z.startswith("R-4") or z.startswith("RMCP"):
        return R4_DENSITY
    if z.startswith("R-1"):
        return R1_DENSITY
    if z.startswith("C-3") or z.startswith("C-"):
        return 0.0       # commercial without the overlay: no housing by right
    return None          # specific plans, S (school), PRG etc.: not encoded yet

# Zones where SB 79 does not apply because neither housing nor commercial use is allowed
# (S = school district land, PRG = parks/recreation). Specific plans are kept (BH Gardens SP).
NOT_ELIGIBLE = {"S", "PRG"}

def sb79_eligible(zone: str | None) -> bool:
    return (zone or "").upper() not in NOT_ELIGIBLE

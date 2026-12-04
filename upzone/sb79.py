"""California SB 79 (2025, in force 2026-07-01) development standards and checks.

Standards are minimums a city must allow on eligible sites in a TOD zone.
Source: SB 79 as chaptered (Gov. Code 65912.150 ff.), cross-checked with legal summaries;
recheck against the statute text before launch.
"""
from dataclasses import dataclass

# (tier, band) -> (height_ft, density_du_per_acre, residential_far)
STANDARDS = {
    (1, "quarter"): (75, 120, 3.5),
    (1, "half"):    (65, 100, 3.0),
    (2, "quarter"): (65, 100, 3.0),
    (2, "half"):    (55, 80, 2.5),
}
ADJACENT_FT = 200               # within 200 ft of a stop access point
ADJ_BONUS = (20, 40, 1.0)       # +height, +density, +FAR
QUARTER_MI_FT, HALF_MI_FT = 1320, 2640
MIN_CITY_POP_FOR_HALF = 35000   # the 1/4 to 1/2 mile band applies only in cities of 35,000+

def standard(tier: int, dist_ft: float, city_pop: int):
    """Return (height, density, far) SB 79 requires on a site, or None if outside the zone."""
    if dist_ft <= QUARTER_MI_FT:
        band = "quarter"
    elif dist_ft <= HALF_MI_FT and city_pop >= MIN_CITY_POP_FOR_HALF:
        band = "half"
    else:
        return None
    h, d, f = STANDARDS[(tier, band)]
    if dist_ft <= ADJACENT_FT:
        h, d, f = h + ADJ_BONUS[0], d + ADJ_BONUS[1], f + ADJ_BONUS[2]
    return h, d, f

@dataclass
class Assumptions:
    sf_per_unit: float = 800.0      # net sq ft per home
    efficiency: float = 0.85        # net / gross floor area
    min_units: int = 5              # SB 79 projects need at least 5 homes
    binding: str = "min"            # homes = min(density limit, FAR limit), as Streets for All does

def homes_allowed(lot_sf: float, density: float, far: float, a: Assumptions) -> float:
    by_density = lot_sf / 43560 * density
    by_far = lot_sf * far * a.efficiency / a.sf_per_unit
    n = min(by_density, by_far) if a.binding == "min" else max(by_density, by_far)
    return n if n >= a.min_units else 0.0

def site_meets_half_test(local_density, local_far, sb79_density, sb79_far) -> bool:
    """Temporary-exclusion test: local zoning already allows >= 50% of SB 79 density AND FAR."""
    return local_density >= 0.5 * sb79_density and local_far >= 0.5 * sb79_far

def zone_tests(sites):
    """sites: dicts with sb79_homes, local_homes, meets_half. Returns the zone-level numbers
    a city ordinance or alternative plan is judged on."""
    n = len(sites) or 1
    sb = sum(s["sb79_homes"] for s in sites)
    loc = sum(s["local_homes"] for s in sites)
    share_half = sum(s["meets_half"] for s in sites) / n
    return dict(sites=len(sites), sb79_homes=round(sb), local_homes=round(loc),
                local_share_of_sb79=round(loc / sb, 3) if sb else None,
                share_sites_meeting_half=round(share_half, 3),
                # LA's ordinance uses: >= 1/3 of sites meet the half test AND >= 75% aggregate capacity
                la_style_zone_exemption=share_half >= 1/3 and (sb == 0 or loc / sb >= 0.75))

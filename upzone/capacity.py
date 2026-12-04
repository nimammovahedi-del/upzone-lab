"""Core Upzone Lab engine: lots + two zoning scenarios -> housing capacity and the gap.

Every assumption is a named parameter so the site can show it and let users move it.
"""
from dataclasses import dataclass, asdict

@dataclass
class Assumptions:
    gsf_per_unit: float = 1000.0      # gross sq ft per home (DCP's usual RWCDS factor)
    soft_site_ratio: float = 0.5      # lot is "soft" if built FAR <= this share of allowed FAR
    min_lot_sf: float = 5000.0        # DCP projected sites are usually >= 5,000 sq ft
    exclude_built_after: int = 2010   # new buildings are unlikely to be torn down
    use_uap: bool = True              # assume developers take the affordable bonus
    exclude_bldg_classes: str = "UVQPMNWIJH"  # utilities, parks, churches, schools, hospitals...
    keep_vacant: bool = True          # bldg class V (vacant land) always counts as soft

def lot_capacity(lot, far_fn, district, a: Assumptions):
    lotarea = float(lot.get("lotarea") or 0)
    far = far_fn(district, a.use_uap)
    zfa = lotarea * far
    return zfa / a.gsf_per_unit, far

def is_soft(lot, allowed_far, a: Assumptions):
    cls = (lot.get("bldgclass") or "?")[0]
    if cls == "V" and a.keep_vacant:
        return True, "vacant"
    if cls in a.exclude_bldg_classes:
        return False, f"class {cls} excluded"
    if float(lot.get("lotarea") or 0) < a.min_lot_sf:
        return False, "lot too small"
    if int(lot.get("yearbuilt") or 0) >= a.exclude_built_after:
        return False, "built recently"
    if allowed_far <= 0:
        return False, "no housing allowed"
    if float(lot.get("builtfar") or 0) > a.soft_site_ratio * allowed_far:
        return False, "already built out"
    return True, "underbuilt"

def run(lots, before_fn, after_fn, a: Assumptions):
    """before_fn/after_fn: lot -> zoning district string under each scenario."""
    out, tot = [], dict(before_cap=0.0, after_cap=0.0, before_soft=0.0, after_soft=0.0,
                        existing_units=0, soft_lots=0)
    for lot in lots:
        from upzone.zoning_nyc import residential_far as far_fn
        b_units, b_far = lot_capacity(lot, far_fn, before_fn(lot), a)
        a_units, a_far = lot_capacity(lot, far_fn, after_fn(lot), a)
        existing = int(lot.get("unitsres") or 0)
        soft, why = is_soft(lot, a_far, a)
        b_soft, _ = is_soft(lot, b_far, a)
        net = max(a_units - existing, 0) if soft else 0.0
        net_b = max(b_units - existing, 0) if b_soft else 0.0
        tot["before_cap"] += b_units; tot["after_cap"] += a_units
        tot["before_soft"] += net_b; tot["after_soft"] += net
        tot["existing_units"] += existing; tot["soft_lots"] += soft
        out.append(dict(bbl=lot["bbl"].split(".")[0], address=lot.get("address"),
                        before=before_fn(lot), after=after_fn(lot), before_units=round(b_units, 1),
                        after_units=round(a_units, 1), existing=existing, soft=soft, why=why,
                        net_new_likely=round(net - net_b, 1),
                        lat=lot.get("latitude"), lon=lot.get("longitude")))
    tot["gap_likely"] = tot["after_soft"] - tot["before_soft"]
    return {k: round(v) if isinstance(v, float) else v for k, v in tot.items()}, out, asdict(a)

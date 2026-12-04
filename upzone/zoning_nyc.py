"""NYC residential FAR by zoning district, after City of Yes for Housing Opportunity (2024).

standard = max residential FAR; uap = FAR with the Universal Affordability Preference
(affordable bonus). Values are cross-checked against PLUTO's residfar/affresfar in tests.
Manufacturing districts without an R pair allow no new housing (FAR 0).
"""
RES_FAR = {
    # district: (standard, uap)
    "R6B": (2.0, 2.4), "R6A": (3.0, 3.9), "R6-1": (3.0, 3.9), "R6": (2.43, 3.9),
    "R7A": (4.0, 5.01), "R7D": (4.66, 5.6), "R7-2": (4.0, 5.01), "R7X": (5.0, 6.0),
    "R8A": (6.02, 7.2), "R8": (6.02, 7.2), "R8X": (6.02, 7.2), "R8B": (4.0, 4.8),
    "R9A": (7.52, 9.02), "R9-1": (9.0, 10.8), "R9X": (9.0, 10.8),
    "R10": (10.0, 12.0), "R10A": (10.0, 12.0),
}

def residential_far(district: str, uap: bool = False) -> float:
    """FAR for a PLUTO zonedist string such as 'M1-2A/R6A', 'R7D' or 'M1-1'."""
    if not district:
        return 0.0
    res = district.split("/")[-1] if "/" in district else district
    if not res.startswith("R"):
        return 0.0  # pure M or C district with no residential equivalent mapped here
    std, bonus = RES_FAR.get(res, (None, None))
    if std is None:
        raise KeyError(f"no FAR rule encoded for {district}")
    return bonus if uap else std

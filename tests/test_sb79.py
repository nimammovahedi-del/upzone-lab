import pytest
from upzone.sb79 import standard, homes_allowed, Assumptions, site_meets_half_test, zone_tests

def test_tier1_bands():
    assert standard(1, 1000, 100000) == (75, 120, 3.5)
    assert standard(1, 2000, 100000) == (65, 100, 3.0)
    assert standard(1, 3000, 100000) is None

def test_small_city_has_no_half_mile_band():
    assert standard(2, 2000, 20000) is None
    assert standard(2, 1000, 20000) == (65, 100, 3.0)

def test_adjacent_bonus():
    assert standard(1, 150, 100000) == (95, 160, 4.5)

def test_homes_allowed_takes_binding_limit():
    a = Assumptions()
    # 10,000 sf lot, Tier 1 quarter mile: density 120/ac -> 27.5 homes; FAR 3.5 -> 37.2 homes
    assert homes_allowed(10000, 120, 3.5, a) == pytest.approx(27.55, abs=0.01)

def test_tiny_lot_below_five_homes_counts_zero():
    assert homes_allowed(1500, 80, 2.5, Assumptions()) == 0

def test_half_test_needs_both():
    assert site_meets_half_test(60, 1.75, 120, 3.5)
    assert not site_meets_half_test(60, 1.0, 120, 3.5)

def test_zone_tests():
    sites = [dict(sb79_homes=100, local_homes=80, meets_half=True),
             dict(sb79_homes=100, local_homes=70, meets_half=False),
             dict(sb79_homes=100, local_homes=90, meets_half=False)]
    z = zone_tests(sites)
    assert z["local_share_of_sb79"] == 0.8 and z["la_style_zone_exemption"]

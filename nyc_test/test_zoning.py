import json, pytest
from upzone.zoning_nyc import residential_far
LOTS = json.load(open("nyc_test/data/atlantic_mx.json"))

@pytest.mark.parametrize("lot", LOTS, ids=lambda l: l["bbl"][:10])
def test_far_table_matches_pluto(lot):
    assert residential_far(lot["zonedist1"]) == pytest.approx(float(lot["residfar"]), abs=0.01)
    assert residential_far(lot["zonedist1"], uap=True) == pytest.approx(float(lot["affresfar"]), abs=0.01)

def test_manufacturing_allows_no_housing():
    assert residential_far("M1-1") == 0

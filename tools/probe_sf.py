"""One-off probe (runs in GitHub Actions): fields of the MTC SB 79 layers and how San Francisco's
parcel and assessor tables join. Writes probe/sf.txt."""
import json, os, urllib.parse, urllib.request
OUT = []
def say(*a): OUT.append(" ".join(str(x) for x in a)); print(*a, flush=True)
def get(u, n=2000000):
    try:
        r = urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "densable-probe"}), timeout=90)
        return r.read(n).decode("utf-8", "replace")
    except Exception as e:
        return f"ERR {e}"

MTC = "https://services3.arcgis.com/i2dkYWmb4wHvYPda/arcgis/rest/services/"
for lay in ("mtc_sb79_tod_stops", "mtc_sb79_tod_stations", "mtc_sb79_tod_access_points", "mtc_sb79_tod_zones"):
    say("==", lay)
    t = get(MTC + lay + "/FeatureServer?f=json")
    say("  service", t[:600])
    for i in (0, 1, 2):
        j = get(MTC + lay + f"/FeatureServer/{i}?f=json")
        if j.startswith("ERR") or '"error"' in j[:50]:
            continue
        try:
            d = json.loads(j)
            say(f"  layer {i}", d.get("name"), d.get("geometryType"), [(f["name"], f["type"]) for f in d.get("fields", [])])
        except Exception:
            say("  layer", i, j[:300]); continue
        c = get(MTC + lay + f"/FeatureServer/{i}/query?where=1%3D1&returnCountOnly=true&f=json")
        say("  count", c[:200])
        s = get(MTC + lay + f"/FeatureServer/{i}/query?where=1%3D1&outFields=*&returnGeometry=false&resultRecordCount=4&f=json")
        try:
            say("  sample", json.dumps([f["attributes"] for f in json.loads(s)["features"]])[:2500])
        except Exception:
            say("  sample", s[:500])
        for fld in ("tier", "TIER", "sb79_tier", "county", "COUNTY", "county_name", "stop_tier", "mode", "agency", "agency_name"):
            g = get(MTC + lay + f"/FeatureServer/{i}/query?where=1%3D1&groupByFieldsForStatistics={fld}"
                    f"&outStatistics=" + urllib.parse.quote(json.dumps([{"statisticType": "count", "onStatisticField": "OBJECTID", "outStatisticFieldName": "n"}])) + "&f=json")
            if '"error"' not in g[:80] and not g.startswith("ERR"):
                try:
                    say("  by", fld, json.dumps([f["attributes"] for f in json.loads(g)["features"]])[:1500])
                except Exception:
                    pass

SODA = "https://data.sfgov.org/resource/"
say("== SF parcels")
say(" active", get(SODA + "acdm-wktn.json?$select=count(*)&$where=active=true"))
say(" active distinct mapblklot", get(SODA + "acdm-wktn.json?$select=count(distinct mapblklot)&$where=active=true"))
say(" not on roll", get(SODA + "acdm-wktn.json?$select=count(*)&$where=active=true AND in_asr_secured_roll=false"))
say(" zoning", get(SODA + "acdm-wktn.json?$select=zoning_code,count(*)&$where=active=true&$group=zoning_code&$order=count(*) DESC&$limit=60")[:3000])
say(" condo sample", get(SODA + "acdm-wktn.json?$select=mapblklot,blklot,from_address_num,street_name&$where=active=true AND mapblklot!=blklot&$limit=5"))
say("== SF roll 2025")
say(" uses", get(SODA + "wv5m-vpq2.json?$select=use_code,use_definition,count(*),sum(number_of_units)&$where=closed_roll_year='2025'&$group=use_code,use_definition&$order=count(*) DESC&$limit=40")[:3000])
say(" classes", get(SODA + "wv5m-vpq2.json?$select=property_class_code_definition,count(*)&$where=closed_roll_year='2025'&$group=property_class_code_definition&$order=count(*) DESC&$limit=50")[:3000])
say(" total units", get(SODA + "wv5m-vpq2.json?$select=sum(number_of_units),count(*)&$where=closed_roll_year='2025'"))
os.makedirs("probe", exist_ok=True)
open("probe/sf.txt", "w").write("\n".join(OUT))

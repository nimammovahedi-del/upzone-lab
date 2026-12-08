"""One-off probe (runs in GitHub Actions): San Diego use codes. Writes probe/sf.txt."""
import json, os, urllib.parse, urllib.request
OUT = []
def say(*a): OUT.append(" ".join(str(x) for x in a)); print(*a, flush=True)
def get(u):
    try:
        return urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "densable-probe"}), timeout=120).read().decode("utf-8", "replace")
    except Exception as e:
        return f"ERR {e}"
P = "https://webmaps.sandiego.gov/arcgis/rest/services/GeocoderMerged/MapServer/1"
j = json.loads(get(P + "?f=json"))
for f in j.get("fields", []):
    if f.get("domain"): say("domain", f["name"], json.dumps(f["domain"])[:4000])
# San Diego city, within an envelope around downtown / mid-city, grouped by use code
env = "-117.20,32.70,-117.08,32.78"
for fld in ("NUCLEUS_USE_CD", "ASR_LANDUSE"):
    stats = json.dumps([{"statisticType": "count", "onStatisticField": "OBJECTID", "outStatisticFieldName": "n"},
                        {"statisticType": "sum", "onStatisticField": "UNITQTY", "outStatisticFieldName": "u"},
                        {"statisticType": "avg", "onStatisticField": "ACREAGE", "outStatisticFieldName": "ac"}])
    q = urllib.parse.urlencode(dict(where="1=1", geometry=env, geometryType="esriGeometryEnvelope", inSR=4326, spatialRel="esriSpatialRelIntersects",
                                    groupByFieldsForStatistics=fld, outStatistics=stats, f="json"))
    r = get(P + "/query?" + q)
    try:
        rows = sorted((f["attributes"] for f in json.loads(r)["features"]), key=lambda a: -(a.get("n") or 0))
        say("by", fld, json.dumps(rows[:120]))
    except Exception:
        say("by", fld, r[:500])
# samples per leading digit, with address, to read what they are
for d in "0123456789":
    q = urllib.parse.urlencode(dict(where=f"NUCLEUS_USE_CD LIKE '{d}%'", geometry=env, geometryType="esriGeometryEnvelope", inSR=4326,
                                    outFields="NUCLEUS_USE_CD,ASR_LANDUSE,UNITQTY,SITUS_ADDRESS,SITUS_STREET,TAXSTAT,ACREAGE,ASR_IMPR,MULTI,SUB_TYPE", returnGeometry="false", resultRecordCount=12, f="json"))
    r = get(P + "/query?" + q)
    try: say("sample", d, json.dumps([f["attributes"] for f in json.loads(r)["features"]]))
    except Exception: say("sample", d, r[:300])
S = "https://services1.arcgis.com/HG80xaIVT1z1OdO5/arcgis/rest/services/SB79_DRAFT/FeatureServer/0"
q = urllib.parse.urlencode(dict(where="1=1", groupByFieldsForStatistics="Tier,service_type", outStatistics=json.dumps([{"statisticType": "count", "onStatisticField": "OBJECTID", "outStatisticFieldName": "n"}]), f="json"))
say("stops", get(S + "/query?" + q)[:2000])
os.makedirs("probe", exist_ok=True)
open("probe/sf.txt", "w").write("\n".join(OUT))

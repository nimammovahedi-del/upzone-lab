"""One-off probe (runs in GitHub Actions): test candidate stop maps and parcel layers for the next regions.
Writes probe/sf.txt."""
import json, os, urllib.parse, urllib.request
OUT = []
def say(*a): OUT.append(" ".join(str(x) for x in a)); print(*a, flush=True)
def get(u, n=3000000):
    try:
        r = urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "densable-probe"}), timeout=60)
        return r.read(n).decode("utf-8", "replace")
    except Exception as e:
        return f"ERR {e}"

def layer(url):
    say("==", url)
    d = get(url + "?f=json")
    try:
        j = json.loads(d)
    except Exception:
        say("  ", d[:300]); return
    if "layers" in j and "fields" not in j:
        say("  layers", [(l.get("id"), l.get("name")) for l in j.get("layers", [])][:60])
        return
    say("  name", j.get("name"), "| geom", j.get("geometryType"), "| max", j.get("maxRecordCount"), "| copyright", (j.get("copyrightText") or "")[:200])
    say("  fields", [f["name"] for f in j.get("fields", [])])
    say("  count", get(url + "/query?where=1%3D1&returnCountOnly=true&f=json")[:200])
    s = get(url + "/query?where=1%3D1&outFields=*&returnGeometry=false&resultRecordCount=2&f=json")
    try:
        say("  sample", json.dumps([f["attributes"] for f in json.loads(s)["features"]])[:2000])
    except Exception:
        say("  sample", s[:300])

for u in [
    "https://webmaps.sandiego.gov/arcgis/rest/services/Planning/PLN_LongRangePlanning/MapServer",
    "https://webmaps.sandiego.gov/arcgis/rest/services/Planning/PLN_LongRangePlanning/MapServer/1",
    "https://webmaps.sandiego.gov/arcgis/rest/services/GeocoderMerged/MapServer/1",
    "https://webmaps.sandiego.gov/arcgis/rest/services/Hosted/SB79_MajorTransitStops/FeatureServer/0",
    "https://services1.arcgis.com/HG80xaIVT1z1OdO5/arcgis/rest/services/SB79_DRAFT/FeatureServer",
    "https://services1.arcgis.com/HG80xaIVT1z1OdO5/arcgis/rest/services/SB79_DRAFT/FeatureServer/0",
    "https://mapservices.gis.saccounty.net/arcgis/rest/services/PARCELS/MapServer",
    "https://mapservices.gis.saccounty.net/arcgis/rest/services/PARCELS/MapServer/0",
    "https://services.sacog.org/hosting/rest/services/Transportation/SB_79_Transit_Oriented_Development_Stops/FeatureServer/0",
    "https://maps.santaclaracounty.gov/server/rest/services/opendata/SCCGISHUB/MapServer",
    "https://geo.sanjoseca.gov/server/rest/services/OPN/OPN_OpenDataService/MapServer",
    "https://maps.mountainview.gov/arcgis/rest/services/Public/Parcel/MapServer",
]:
    layer(u)

say("== Alameda parcels (Socrata 2m43-xsic)")
say("  ", get("https://data.acgov.org/api/views/2m43-xsic.json")[:1500])
say("  sample", get("https://data.acgov.org/resource/2m43-xsic.json?$limit=2")[:1500])
os.makedirs("probe", exist_ok=True)
open("probe/sf.txt", "w").write("\n".join(OUT))

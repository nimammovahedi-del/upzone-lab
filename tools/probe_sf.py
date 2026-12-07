"""One-off probe (runs in GitHub Actions): find the Bay Area SB 79 stop layer and San Francisco parcel data.
Writes probe/sf.txt."""
import json, re, urllib.parse, urllib.request
OUT = []
def say(*a): OUT.append(" ".join(str(x) for x in a)); print(*a, flush=True)
def get(u, n=400000):
    try:
        r = urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "densable-probe"}), timeout=60)
        return r.read(n).decode("utf-8", "replace")
    except Exception as e:
        return f"ERR {e}"

say("== ArcGIS Online search")
for q in ['"SB 79"', "SB79", "tod_stops", "SB79 MTC", "Senate Bill 79 transit"]:
    t = get("https://www.arcgis.com/sharing/rest/search?" + urllib.parse.urlencode({"q": q, "num": 50, "f": "json"}))
    try:
        for r in json.loads(t).get("results", []):
            say(" ", q, "|", r["type"], "|", r["title"], "|", r["owner"], "|", r.get("url"), "|", r["id"])
    except Exception:
        say(" ", q, t[:200])

say("== MTC experience page")
t = get("https://es.mtc.ca.gov/planning/land-use/senate-bill-79-regional-map")
for m in sorted(set(re.findall(r"[0-9a-f]{32}", t)))[:20]: say("  id", m)
for m in sorted(set(re.findall(r"https?://[^\"' ]+(?:FeatureServer|MapServer|experience\.arcgis\.com[^\"' ]*)", t)))[:30]: say("  url", m)
for m in sorted(set(re.findall(r"https?://[^\"' ]*box\.com[^\"' ]*", t)))[:10]: say("  box", m)
t = get("https://bayareametro.github.io/Spatial-Analysis-Mapping-Projects/Project-Documentation/SB79-Transit-Oriented-Development-Upzoning")
for m in sorted(set(re.findall(r"https?://[^\"' )<>]+", t))):
    if any(k in m for k in ("arcgis", "box", "socrata", "opendata", "FeatureServer", "github.com/BayAreaMetro", "data.bayareametro", "gpkg", "zip")): say("  doc", m)

say("== MTC open data hub search")
for u in ["https://opendata.mtc.ca.gov/api/search/v1/collections/all/items?q=SB%2079&limit=30",
          "https://data.bayareametro.gov/api/catalog/v1?q=SB%2079&limit=20"]:
    t = get(u)
    for m in re.findall(r'"(?:title|name)"\s*:\s*"([^"]+)"', t)[:30]: say("  ", m)
    for m in sorted(set(re.findall(r"https?://[^\"' ]+(?:FeatureServer|MapServer)[^\"' ]*", t)))[:20]: say("  url", m)

say("== DataSF assessor roll columns")
for ds in ["wv5m-vpq2", "acdm-wktn"]:
    t = get(f"https://data.sfgov.org/api/views/{ds}.json")
    try:
        d = json.loads(t); say(" ", ds, d.get("name"), "rows?", d.get("rowsUpdatedAt"))
        say("   ", ", ".join(c["fieldName"] for c in d.get("columns", [])))
    except Exception:
        say(" ", ds, t[:200])
    say("   sample", get(f"https://data.sfgov.org/resource/{ds}.json?$limit=2", 4000)[:3000])
t = get("https://data.sfgov.org/resource/wv5m-vpq2.json?$select=closed_roll_year,count(*)&$group=closed_roll_year&$order=closed_roll_year%20DESC&$limit=5", 4000)
say("  roll years", t[:600])
say("== SF planning SB79 layers")
for u in ["https://sfplanninggis.org/arcgiswa/rest/services?f=json", "https://services.arcgis.com/Zs2aNLFN00jrS4gG/arcgis/rest/services?f=json"]:
    t = get(u)
    say(" ", u, [s.get("name") for s in (json.loads(t).get("services", []) if t.startswith("{") else [])][:80] if t.startswith("{") else t[:200])
import os; os.makedirs("probe", exist_ok=True); open("probe/sf.txt", "w").write("\n".join(OUT))

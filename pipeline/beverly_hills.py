"""SB 79 capacity for Beverly Hills, parcel by parcel (first city).

Sources: SCAG official SB 79 stop map, LA County assessor parcels, City of Beverly Hills zoning.
Writes out/bh_parcels.csv and out/bh_summary.json.
"""
import csv, json, os, sys, collections
from shapely.geometry import shape, Point
from shapely.ops import transform
from shapely.strtree import STRtree
from pyproj import Transformer
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline.arcgis import features, get
from upzone.sb79 import standard, homes_allowed, Assumptions, site_meets_half_test
from upzone.local_bh import local_density, sb79_eligible

SCAG_STOPS = "https://rdp.scag.ca.gov/mapping/rest/services/SB79/SB79/MapServer/0"
PARCELS = "https://public.gis.lacounty.gov/public/rest/services/LACounty_Cache/LACounty_Parcel/MapServer/0"
BH_ZONING = "https://gis.beverlyhills.org/arcgis/rest/services/Zoning/FeatureServer"
CITY_POP = 32701          # 2020 Census; under 35,000, so only the 1/4 mile band applies
ENVELOPE = (-118.44, 34.04, -118.36, 34.11)
to_ft = Transformer.from_crs(4326, 2229, always_xy=True).transform   # CA State Plane V, US feet

os.makedirs("out", exist_ok=True)
log = {}

stops = []
for f in features(SCAG_STOPS, envelope=ENVELOPE):
    a = f["properties"]
    tier = {"T1": 1, "T2": 2}.get((a.get("SB79_TIER") or "").strip())
    if tier:
        stops.append((tier, transform(to_ft, shape(f["geometry"])), a.get("STOP_NAME"), a.get("CITY")))
log["stops_in_area"] = collections.Counter(f"T{t} {c}" for t, _, _, c in stops)

zsvc = get(BH_ZONING, f="json")
log["zoning_layers"] = [(l["id"], l["name"]) for l in zsvc.get("layers", [])]
zlayer = f"{BH_ZONING}/" + str(next(l['id'] for l in zsvc['layers'] if l['name'].strip().upper() == 'ZONING'))
zmeta = get(zlayer, f="json")
log["zoning_fields"] = [x["name"] for x in zmeta.get("fields", [])]
zones = features(zlayer)
zgeoms = [transform(to_ft, shape(z["geometry"])) for z in zones if z.get("geometry")]
zprops = [z["properties"] for z in zones if z.get("geometry")]
ztree = STRtree(zgeoms)
zone_field = next((k for k in ["ZONE_", "ZONECODE", "ZONE_CODE_", "ZONING_", "ZONE", "Zone", "ZONING", "Zoning", "ZONE_CODE", "ZoneCode", "ZONE_CLASS"]
                   if zprops and k in zprops[0]), None) or next((k for k in (zprops[0] if zprops else {}) if "ZON" in k.upper()), None)
log["zone_field_used"] = zone_field
log["zone_sample"] = zprops[:3]

parcels = features(PARCELS, where="TaxRateCity = 'BEVERLY HILLS'",
                   out_fields="AIN,SitusAddress,UseType,UseDescription,UseCode,YearBuilt1,Units1,Units2,Units3,Units4,Units5,SQFTmain1,Roll_LandValue,Roll_ImpValue")
a = Assumptions()
rows = []
for p in parcels:
    if not p.get("geometry"):
        continue
    g = transform(to_ft, shape(p["geometry"]))
    pr = p["properties"]
    best = None
    for tier, pt, name, _ in stops:
        d = g.distance(pt)                      # edge of parcel to access point, feet
        std = standard(tier, d, CITY_POP)
        if std and (best is None or std[1] > best[1][1]):
            best = (tier, std, name, d)
    zi = ztree.query(g.representative_point(), predicate="within")
    zp = zprops[zi[0]] if len(zi) else {}
    zone = zp.get(zone_field) if zone_field else None
    muo = str(zp.get('MU_OVERLAY', 'No')).strip().lower() not in ('no', '', 'none')
    units = sum(int(pr.get(f"Units{i}") or 0) for i in range(1, 6))
    geom_ll = shape(p["geometry"]).simplify(0.00001)
    row = dict(ain=pr["AIN"], address=pr.get("SitusAddress"), use=pr.get("UseType"), use_desc=pr.get("UseDescription"),
               zone=zone, lot_sf=round(g.area), existing_units=units, year_built=pr.get("YearBuilt1"),
               land_value=pr.get("Roll_LandValue"), imp_value=pr.get("Roll_ImpValue"), mixed_use_overlay=muo,
               footprint=(round(g.centroid.x), round(g.centroid.y), round(g.area)), _geom=geom_ll)
    if best:
        tier, (h, dens, far), name, d = best
        row.update(tier=tier, stop=name, dist_ft=round(d), sb79_height=h, sb79_density=dens, sb79_far=far,
                   sb79_homes=round(homes_allowed(g.area, dens, far, a), 1),
                   sb79_homes_density_only=round(g.area / 43560 * dens, 1))
        ld = local_density(zone, muo)
        row["local_density"] = ld
        if ld is not None:
            row["local_homes"] = round(g.area / 43560 * ld, 1)
            row["meets_half"] = site_meets_half_test(ld, far, dens, far)  # FAR test pending local FAR data
    rows.append(row)

# Condominiums: LA County gives every unit its own parcel with the same footprint. Merge them.
merged = {}
for r in rows:
    k = r.pop("footprint")
    if k in merged:
        merged[k]["existing_units"] += r["existing_units"]; merged[k]["condo_records"] += 1
    else:
        r["condo_records"] = 1; merged[k] = r
rows = list(merged.values())

in_zone = [r for r in rows if r.get("tier") and sb79_eligible(r["zone"])]
not_eligible = [r for r in rows if r.get("tier") and not sb79_eligible(r["zone"])]
def tally(rs):
    enc = [r for r in rs if r.get("local_homes") is not None]
    return dict(lots=len(rs), acres=round(sum(r["lot_sf"] for r in rs) / 43560, 1),
                sb79_homes=round(sum(r["sb79_homes"] for r in rs)),
                sb79_homes_density_only=round(sum(r["sb79_homes_density_only"] for r in rs)),
                existing=sum(r["existing_units"] for r in rs),
                lots_with_local_rule=len(enc),
                local_homes=round(sum(r["local_homes"] for r in enc)),
                sb79_homes_same_lots=round(sum(r["sb79_homes_density_only"] for r in enc)),
                lots_meeting_half_density=sum(1 for r in enc if r.get("meets_half")))
summary = dict(lots=len(rows), lots_in_tod_zone=len(in_zone), totals=tally(in_zone),
               excluded_not_eligible=tally(not_eligible) if not_eligible else None,
               by_zone_detail={z: tally([r for r in in_zone if str(r["zone"]) == z])
                               for z in sorted({str(r["zone"]) for r in in_zone}) if z != "None"},
               city_reference={"source": "Beverly Hills Amended TODAP Sites Inventory 2026-06-03",
                               "sb79_baseline_units": 22484.5, "existing_units": 2935},
               by_use=collections.Counter(r["use"] for r in in_zone).most_common(),
               by_stop=collections.Counter(r["stop"] for r in in_zone).most_common(), **log)
json.dump(summary, open("out/bh_summary.json", "w"), indent=1, default=str)
from shapely.geometry import mapping
near = [r for r in rows if r.get("tier") or r["_geom"].distance(Point(-118.383, 34.0665)) < 0.02]
fc = {"type": "FeatureCollection", "features": [
    {"type": "Feature", "geometry": mapping(r["_geom"]),
     "properties": {k: r.get(k) for k in ("ain", "zone", "existing_units", "sb79_homes", "local_homes", "tier", "dist_ft", "meets_half")}
                   | {"eligible": bool(r.get("tier")) and sb79_eligible(r["zone"])}} for r in near]}
json.dump(fc, open("out/bh_parcels.geojson", "w"), separators=(",", ":"), default=str)
json.dump([{"name": n, "tier": t, "lon": round(transform(Transformer.from_crs(2229, 4326, always_xy=True).transform, pt).x, 6),
            "lat": round(transform(Transformer.from_crs(2229, 4326, always_xy=True).transform, pt).y, 6)} for t, pt, n, _ in stops],
          open("out/stops.json", "w"))
for r in rows: r.pop("_geom", None)
with open("out/bh_parcels.csv", "w", newline="") as fh:
    keys = sorted({k for r in rows for k in r})
    w = csv.DictWriter(fh, keys); w.writeheader(); w.writerows(rows)
print(json.dumps(summary, indent=1, default=str))

"""Rough homes-allowed-by-city-zoning, from base zone names only.

Each function takes a zone name and returns (label, kind, value):
  kind "lot"  -> value homes per lot (R1: 1)
  kind "sf"   -> one home per `value` sq ft of lot (R3: 800)
  kind "ac"   -> value homes per acre
  kind "none" -> zone allows no homes (industrial, parks)
  None        -> no numeric cap we can read (form-based or planned districts): not compared
Overlays, specific plans, height limits and density bonuses are not applied, so this is
a base-zone estimate. See web/build.py for how it is shown.
"""
import re


def per_acre(z, lot_sf):
    """Homes per acre that a zone result allows on a lot of lot_sf square feet."""
    if z is None or lot_sf <= 0:
        return None
    kind, v = z[1], z[2]
    if kind == "none": return 0.0
    if kind == "ac": return float(v)
    if kind == "sf": return round(43560 / v, 2)
    if kind == "lot": return round(v / (lot_sf / 43560), 2)
    return None


# ---------- City of Los Angeles (LAMC chapter 1 zones) ----------
LA_SF = {"RD1.5": 1500, "RD2": 2000, "RD3": 3000, "RD4": 4000, "RD5": 5000, "RD6": 6000, "R3": 800, "RAS3": 800,
         "R4": 400, "RAS4": 400, "R5": 200, "CR": 400, "C1": 400, "C1.5": 400, "C2": 400, "C4": 400, "C5": 400, "CM": 800}
LA_LOT = {"R1": 1, "RS": 1, "RE": 1, "RA": 1, "RU": 1, "RW1": 1, "RMP": 1, "A1": 1, "A2": 1, "R2": 2, "RW2": 2}
LA_NONE = {"M1", "M2", "M3", "MR1", "MR2", "P", "PB", "OS", "PF", "SL", "GW", "HJ", "HR", "NI"}


def la_city(zone):
    if not zone: return None
    s = re.sub(r"^(\[[^\]]*\]|\([^)]*\))+", "", zone.strip().upper())
    if s.startswith("["): return None                      # new code (e.g. [CX3-FA]): not read
    base = s.split("-")[0]
    for k in (base, re.sub(r"\(.*$", "", base)):
        if k in LA_SF: return (base, "sf", LA_SF[k])
        if k in LA_NONE: return (base, "none", 0)
        if k in LA_LOT: return (base, "lot", LA_LOT[k])
        if re.match(r"^(RE\d+|RZ\d|R1[A-Z0-9]*|RS)$", k): return (base, "lot", 1)
    return None


# ---------- other Los Angeles County cities: SCAG's standardized 2024 zoning code ----------
# SCAG files every city's zones under land-use style codes (11xx residential, 12xx commercial...).
# The densities are typical values for each class, not the city's own numbers.
SCAG = {"1110": ("lot", 1), "1111": ("lot", 1), "1112": ("lot", 1), "1113": ("lot", 1), "1130": ("lot", 1), "1150": ("lot", 1),
        "1122": ("lot", 2), "1120": ("ac", 20), "1121": ("ac", 20), "1140": ("ac", 20), "1123": ("ac", 30), "1124": ("ac", 50),
        "1125": ("ac", 80), "1600": ("ac", 40)}
SCAG_NAMES = {"1110": "Single-family", "1111": "Single-family", "1112": "Single-family", "1113": "Rural residential", "1150": "Rural residential",
              "1130": "Mobile homes", "1122": "Duplex", "1120": "Multi-family", "1121": "Multi-family", "1140": "Mixed residential",
              "1123": "Low-rise apartments", "1124": "Mid-rise apartments", "1125": "High-rise apartments", "1600": "Mixed use"}


def scag(code, city_zone=""):
    c = (code or "").strip()
    if not c: return None
    lab = (city_zone or SCAG_NAMES.get(c) or c).strip()
    if c in SCAG: return (lab, *SCAG[c])
    if c[:2] in ("12", "13", "14", "15", "18", "19", "20", "30", "40"):
        return (lab, "none", 0)
    return None


# ---------- San Francisco ----------
SF = {"RH-1": ("lot", 1), "RH-1(D)": ("lot", 1), "RH-1(S)": ("lot", 2), "RH-2": ("lot", 2), "RH-3": ("lot", 3),
      "RM-1": ("sf", 800), "RM-2": ("sf", 600), "RM-3": ("sf", 400), "RM-4": ("sf", 200), "RC-3": ("sf", 400), "RC-4": ("sf", 200)}


def sf(zone):
    z = (zone or "").strip().upper()
    if not z: return None
    if z in SF: return (z, *SF[z])
    if z in ("P", "M-1", "M-2") or z.startswith(("PDR", "PM-OS", "TI-OS", "YBI-OS")) or z.endswith("-OS"):
        return (z, "none", 0)
    return None                                           # NC, NCT, RTO, C-3, UMU, MU...: no unit cap, height limits instead


# ---------- City of San Diego ----------
SD_RM = {"RM-1-1": 3000, "RM-1-2": 2500, "RM-1-3": 2000, "RM-2-4": 1750, "RM-2-5": 1500, "RM-2-6": 1250, "RM-3-7": 1000,
         "RM-3-8": 800, "RM-3-9": 600, "RM-4-10": 400, "RM-4-11": 200, "RM-5-12": 1000,
         "RT-1-1": 3500, "RT-1-2": 3000, "RT-1-3": 2500, "RT-1-4": 2200}


def sd(zone):
    z = (zone or "").strip().upper()
    if not z: return None
    if z in SD_RM: return (z, "sf", SD_RM[z])
    if z.startswith(("RS-", "RE-", "RX-", "AR-", "AG-")): return (z, "lot", 1)
    if z.startswith(("IL-", "IH-", "IS-", "IP-", "OP-", "OC-", "OF-")): return (z, "none", 0)
    return None                                           # commercial and planned districts: not read

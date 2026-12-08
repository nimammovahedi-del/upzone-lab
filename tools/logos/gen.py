"""30 logo options for Densable, as one HTML sheet (rendered to PNG by shot.js)."""
import os
V, VD, VL, INK, PAPER, CORAL = "#5B3DF5", "#2E1A9E", "#A894FF", "#14112A", "#F3F1FB", "#FF8A65"

def svg(body, vb="0 0 48 48"):
    return f'<svg viewBox="{vb}" width="64" height="64" xmlns="http://www.w3.org/2000/svg">{body}</svg>'

L = []
def add(name, idea, mark, word="Densable", style=""):
    L.append((name, idea, mark, word, style))

# 1 current mark, for reference
add("Current", "Today's mark: violet square with a light corner", svg(f'<rect x="6" y="6" width="36" height="36" rx="6" fill="{V}"/><path d="M6 30 L30 6 H36 a6 6 0 0 1 6 6 V12 Z" fill="{VL}"/>'))
# 2 storeys: stacked bars rising
add("Storeys", "Bands of a building growing, like the 3D view", svg("".join(f'<rect x="10" y="{38 - i * 7}" width="28" height="5" rx="1.5" fill="{c}"/>' for i, c in enumerate([VL, VL, V, V, VD]))))
# 3 skyline step
add("Step-up", "One lot, then the taller building the law allows", svg(f'<rect x="6" y="30" width="14" height="12" fill="{VL}"/><rect x="22" y="10" width="20" height="32" fill="{V}"/><rect x="22" y="10" width="20" height="6" fill="{VD}"/>'))
# 4 transit rings
add("Rings", "The quarter- and half-mile rings around a station", svg(f'<circle cx="24" cy="24" r="19" fill="none" stroke="{VL}" stroke-width="3" stroke-dasharray="4 3"/><circle cx="24" cy="24" r="11" fill="none" stroke="{V}" stroke-width="3"/><circle cx="24" cy="24" r="4" fill="{VD}"/>'))
# 5 D made of lots
DGRID = ["XXXX.", "X...X", "X...X", "X...X", "XXXX."]
add("Parcel D", "A letter D drawn as a grid of lots", svg("".join(f'<rect x="{5 + c * 8}" y="{5 + r * 8}" width="7" height="7" rx="1" fill="{V if DGRID[r][c] == "X" else "#DCD3FF"}"/>' for c in range(5) for r in range(5))))
# 6 pin + tower
add("Pin tower", "A map pin whose head is a building", svg(f'<path d="M24 44 C14 32 10 26 10 19 a14 14 0 0 1 28 0 c0 7-4 13-14 25Z" fill="{V}"/><rect x="18" y="10" width="12" height="16" fill="{PAPER}"/><path d="M18 14h12M18 18h12M18 22h12" stroke="{V}" stroke-width="1.5"/>'))
# 7 heat grid
add("Heat grid", "Lots shaded light to dark, as on the map", svg("".join(f'<rect x="{6 + c * 9}" y="{6 + r * 9}" width="8" height="8" rx="1" fill="{["#DCD3FF", VL, "#7A5CFA", V, VD][(c + r) % 5]}"/>' for c in range(4) for r in range(4))))
# 8 plus building
add("Plus", "A building with a plus: room for more homes", svg(f'<rect x="8" y="14" width="20" height="28" fill="{V}"/><path d="M36 6v16M28 14h16" stroke="{CORAL}" stroke-width="4" stroke-linecap="round"/>'))
# 9 monogram dn
add("dn", "Lowercase monogram in a rounded tile", svg(f'<rect x="4" y="4" width="40" height="40" rx="12" fill="{INK}"/><text x="24" y="32" font-family="Manrope" font-weight="800" font-size="22" fill="{VL}" text-anchor="middle">dn</text>'))
# 10 iso block
add("Iso block", "An isometric block, light top and dark side", svg(f'<path d="M24 6 42 16 24 26 6 16Z" fill="{VL}"/><path d="M6 16v18l18 10V26Z" fill="{V}"/><path d="M42 16v18L24 44V26Z" fill="{VD}"/>'))
# 11 track line
add("Line", "A rail line with a station dot and a rising block", svg(f'<path d="M4 34h40" stroke="{INK}" stroke-width="3"/><circle cx="16" cy="34" r="5" fill="{PAPER}" stroke="{INK}" stroke-width="3"/><rect x="26" y="12" width="12" height="19" fill="{V}"/>'))
# 12 bar chart D
add("Bars", "Bars of rising height read as a D", svg("".join(f'<rect x="{6 + i * 8}" y="{42 - h}" width="6" height="{h}" rx="1" fill="{V}"/>' for i, h in enumerate([36, 36, 30, 22, 12]))))
# 13 window grid
add("Windows", "A facade of windows, some lit", svg(f'<rect x="8" y="4" width="32" height="40" rx="2" fill="{INK}"/>' + "".join(f'<rect x="{12 + c * 9}" y="{8 + r * 8}" width="6" height="5" fill="{V if (c * 3 + r) % 4 else CORAL}"/>' for c in range(3) for r in range(4))))
# 14 density dots
add("Dots", "More dots toward the centre: density near a stop", svg("".join(f'<circle cx="{x}" cy="{y}" r="{r}" fill="{V}"/>' for x, y, r in [(24, 24, 6), (12, 24, 3.5), (36, 24, 3.5), (24, 12, 3.5), (24, 36, 3.5), (6, 24, 2), (42, 24, 2), (24, 6, 2), (24, 42, 2), (14, 14, 2.5), (34, 14, 2.5), (14, 34, 2.5), (34, 34, 2.5)])))
# 15 arrow up roof
add("Roofline", "A roof that becomes an up arrow", svg(f'<path d="M8 42V22L24 8l16 14v20Z" fill="{V}"/><path d="M24 36V18m-7 7 7-7 7 7" stroke="{PAPER}" stroke-width="3.5" fill="none" stroke-linecap="round" stroke-linejoin="round"/>'))
# 16 D outline with floors
add("Floors D", "A bold D with floor lines inside", svg(f'<path d="M10 6h12a18 18 0 0 1 0 36H10Z" fill="{V}"/><path d="M10 15h24M10 24h28M10 33h24" stroke="{PAPER}" stroke-width="2"/>'))
# 17 lot outline + extrusion ghost
add("Ghost", "Today's house solid, the allowed volume as an outline", svg(f'<rect x="8" y="8" width="32" height="34" fill="none" stroke="{V}" stroke-width="2.5" stroke-dasharray="3 2.5"/><path d="M14 42V32l7-6 7 6v10Z" fill="{VD}"/>'))
# 18 hexagon
add("Hex", "A hex tile with a stacked core", svg(f'<path d="M24 4 41 14v20L24 44 7 34V14Z" fill="{VL}"/><rect x="18" y="14" width="12" height="22" fill="{V}"/><rect x="18" y="14" width="12" height="4" fill="{VD}"/>'))
# 19 wordmark only, heavy
add("Wordmark", "Type only: tight, heavy, with a violet dot", "", word='Densable<span style="color:#FF8A65">.</span>', style="font-weight:800;letter-spacing:-.04em")
# 20 wordmark split
add("Split word", "Dense in ink, able in violet", "", word='<span style="color:#14112A">Dense</span><span style="color:#5B3DF5">able</span>', style="font-weight:800;letter-spacing:-.03em")
# 21 mono label
add("Mono tag", "A mono label like a map annotation", "", word='<span style="font-family:Roboto Mono,monospace;font-weight:600;font-size:.72em;border:2px solid #5B3DF5;padding:2px 8px;border-radius:4px;color:#5B3DF5">DENSABLE</span>')
# 22 station sign
add("Station sign", "A transit-style circle sign with D", svg(f'<circle cx="24" cy="24" r="20" fill="{V}"/><rect x="2" y="19" width="44" height="10" fill="{INK}"/><text x="24" y="27.5" font-family="Manrope" font-weight="800" font-size="9" fill="{VL}" text-anchor="middle" letter-spacing="1">DENSE</text>'))
# 23 stacked squares offset
add("Stack", "Three slabs shifting up, like added floors", svg(f'<rect x="6" y="30" width="26" height="12" fill="{VL}"/><rect x="11" y="18" width="26" height="12" fill="{V}"/><rect x="16" y="6" width="26" height="12" fill="{VD}"/>'))
# 24 isoline peak
add("Contours", "Contour lines peaking at a station", svg("".join(f'<path d="M4 {40 - i * 2} Q24 {40 - i * 9} 44 {40 - i * 2}" fill="none" stroke="{c}" stroke-width="2.5"/>' for i, c in enumerate([VL, "#7A5CFA", V, VD]))))
# 25 D with dot (station)
add("D stop", "A D with a station dot in its counter", svg(f'<path d="M8 6h14a18 18 0 0 1 0 36H8Z" fill="{INK}"/><circle cx="22" cy="24" r="7" fill="{VL}"/><circle cx="22" cy="24" r="3" fill="{INK}"/>'))
# 26 coral accent tower
add("Coral peak", "Violet towers with one coral top", svg(f'<rect x="6" y="26" width="10" height="16" fill="{VL}"/><rect x="19" y="10" width="10" height="32" fill="{V}"/><rect x="19" y="10" width="10" height="5" fill="{CORAL}"/><rect x="32" y="20" width="10" height="22" fill="{VD}"/>'))
# 27 folded map
add("Map fold", "A folded map with a block standing on it", svg(f'<path d="M4 18 16 12l16 6 12-6v24l-12 6-16-6-12 6Z" fill="{VL}"/><path d="M16 12v24M32 18v24" stroke="{PAPER}" stroke-width="1.5"/><rect x="20" y="6" width="8" height="20" fill="{V}"/>'))
# 28 equals more
add("Ratio", "Small house to tall block: a before and after", svg(f'<path d="M4 42V32l6-5 6 5v10Z" fill="{VL}"/><path d="M19 30h6m-3-3 3 3-3 3" stroke="{INK}" stroke-width="2" fill="none" stroke-linecap="round"/><rect x="30" y="8" width="14" height="34" fill="{V}"/>'))
# 29 circle + square nested
add("Zone", "A lot square inside the station circle", svg(f'<circle cx="24" cy="24" r="20" fill="{VL}"/><rect x="14" y="14" width="20" height="20" fill="{V}"/><rect x="14" y="14" width="20" height="6" fill="{VD}"/>'))
# 30 dark tile wordmark
add("Night tile", "Dark tile with lavender D and a coral floor", svg(f'<rect x="4" y="4" width="40" height="40" rx="9" fill="{INK}"/><path d="M15 12h8a12 12 0 0 1 0 24h-8Z" fill="{VL}"/><rect x="15" y="27" width="16" height="3" fill="{CORAL}"/>'))

assert len(L) == 30, len(L)
cells = "".join(f'''<div class="c"><div class="n">{i + 1:02d}</div><div class="lock">{m}<span class="w" style="{st}">{w}</span></div>
<div class="dk"><div class="lock">{m.replace(INK, PAPER)}<span class="w" style="{st};color:#F3F1FB">{w.replace("#14112A", "#F3F1FB")}</span></div></div><div class="nm">{n}</div><div class="id">{idea}</div></div>''' for i, (n, idea, m, w, st) in enumerate(L))
html = f'''<!doctype html><html><head><meta charset="utf-8"><style>
@import url('https://fonts.googleapis.com/css2?family=Manrope:wght@500;700;800&family=Roboto+Mono:wght@500;600&display=swap');
body{{margin:0;background:{PAPER};font-family:Manrope,sans-serif;color:{INK};padding:40px}}
h1{{font-size:30px;margin:0 0 4px;letter-spacing:-.02em}} p.s{{margin:0 0 28px;color:#5d5878}}
.g{{display:grid;grid-template-columns:repeat(5,1fr);gap:16px}}
.c{{background:#fff;border:1px solid #E3DEF5;border-radius:10px;padding:16px;position:relative}}
.n{{position:absolute;top:10px;right:12px;font:600 11px 'Roboto Mono',monospace;color:#8b86a3}}
.lock{{display:flex;align-items:center;gap:10px;min-height:64px}} .w{{font-size:25px;font-weight:700;letter-spacing:-.02em}}
.dk{{background:{INK};border-radius:8px;padding:6px 10px;margin:10px 0}} .dk .lock{{min-height:48px}} .dk svg{{width:44px;height:44px}}
.nm{{font-weight:700;font-size:14px}} .id{{font-size:12px;color:#5d5878;margin-top:2px;line-height:1.35}}
</style></head><body><h1>Densable: 30 logo options</h1><p class="s">Each shown on light and dark. 01 is the current mark. Colours from the live Lavender paper theme; coral is an optional accent.</p><div class="g">{cells}</div></body></html>'''
os.makedirs("/tmp/logos", exist_ok=True)
open("/tmp/logos/sheet.html", "w").write(html)
print("ok")

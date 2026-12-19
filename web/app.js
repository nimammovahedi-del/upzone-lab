// Densable map app: one map of every lot in the county, used by each city page and the county map.
// Lots come from vector tiles that carry everything the explainer needs, so panning into a
// neighbouring city just works. Counts, the list and downloads follow the map view.
import { Map as MLMap, NavigationControl, ScaleControl } from './vendor/maplibre-gl.mjs';
import { initSearch } from './search.js';

const $ = s => document.querySelector(s), $$ = s => [...document.querySelectorAll(s)];
const cfg = JSON.parse($('#cfg').textContent), BASE = cfg.base;
const fmt = n => Math.round(n).toLocaleString('en-US');
const esc = t => String(t ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const toast = t => { const el = $('#toast'); el.textContent = t; el.classList.add('on'); setTimeout(() => el.classList.remove('on'), 2200); };
const META = await (await fetch(BASE + 'data/meta.json')).json();
const CV = k => getComputedStyle(document.documentElement).getPropertyValue(k).trim();
const R = ['--r0', '--r1', '--r2', '--r3', '--blue-d', '--r15'].map(CV);
const cityName = ci => META.cities[ci]?.[1] || '';

// ---------- SB 79 rules (mirrors upzone/sb79.py and web/build.py) ----------
const std = (t, di) => {
  const q = di <= 1320; let [h, dn, fr] = t === 1 ? (q ? [75, 120, 3.5] : [65, 100, 3.0]) : (q ? [65, 100, 3.0] : [55, 80, 2.5]);
  if (di <= 200) { h += 20; dn += 40; fr += 1; } return [h, dn, fr];
};
const homes = (p, hs = S.hs, far = S.far) => {
  if (!p.el) return 0; const [, dn, fr] = std(p.t, p.di), byF = p.a * fr * .85 / hs, n = far ? byF : Math.min(p.a / 43560 * dn, byF);
  return n >= 5 ? n : 0;
};

// ---------- state, read from and written to the URL ----------
const Q = new URLSearchParams(location.search);
const S = { hs: 800, far: false, mode: 'gap', rings: true, d3: 'off', lot: 0, ex: -1, yb: 0, ring: 2640, lk: false, rc: false, uses: null, sel: null };
const allUses = $$('#f-use input').map(i => +i.value);
const MODES_OK = ['gap', 'sb', 'd', 'city'];
(() => {
  const f = Q.get('f'); if (f) for (const t of f.split('_')) {
    const m = t.match(/^([a-z]+)(.*)$/); if (!m) continue; const [, k, v] = m;
    if (k === 'lot') S.lot = +v; else if (k === 'ex') S.ex = +v; else if (k === 'yb') S.yb = +v; else if (k === 'r') S.ring = +v; else if (k === 'lk') S.lk = true; else if (k === 'rc') S.rc = true;
    else if (k === 'u') S.uses = new Set(v.split('.').map(Number));
  }
  const v = Q.get('v'); if (v) for (const t of v.split('_')) {
    if (t.startsWith('h')) S.hs = +t.slice(1) || 800; else if (t === 'far') S.far = true; else if (t === 'norings') S.rings = false;
    else if (t.startsWith('m')) S.mode = t.slice(1); else if (t.startsWith('3')) S.d3 = t.slice(1);
  }
})();
if (!MODES_OK.includes(S.mode)) S.mode = 'gap'; if (!['off', 'sb', 'today', 'both'].includes(S.d3)) S.d3 = 'off'; if (!(S.hs >= 500 && S.hs <= 1750)) S.hs = 800;
const usesOn = () => S.uses && S.uses.size < allUses.length ? S.uses : null;
function stateQuery() {
  const f = [], v = [];
  if (S.lot) f.push('lot' + S.lot); if (S.ex >= 0) f.push('ex' + S.ex); if (S.yb) f.push('yb' + S.yb); if (S.ring < 2640) f.push('r' + S.ring); if (S.lk) f.push('lk'); if (S.rc) f.push('rc');
  const u = usesOn(); if (u) f.push('u' + [...u].join('.'));
  if (S.hs !== 800) v.push('h' + S.hs); if (S.far) v.push('far'); if (!S.rings) v.push('norings'); if (S.mode !== 'gap') v.push('m' + S.mode); if (S.d3 !== 'off') v.push('3' + S.d3);
  const q = new URLSearchParams();
  if (S.sel) { q.set('lot', S.sel.id); q.set('at', S.sel.at.map(x => x.toFixed(5)).join(',')); }
  if (f.length) q.set('f', f.join('_')); if (v.length) q.set('v', v.join('_'));
  return q.toString().replace(/%2C/g, ',');
}
const writeURL = () => history.replaceState(null, '', location.pathname + (stateQuery() ? '?' + stateQuery() : '') + location.hash);
const RCY = META.rc || [];
const ROONLY = cfg.ci >= 0 && META.cities[cfg.ci]?.[5] === 0;   // county publishes no homes-today counts
const isRC = p => { const y = RCY[p.c ?? cfg.ci] || 0; return y > 0 && p.ex >= 2 && p.yb > 0 && p.yb < y; };
const RCX = () => ['all', ['>=', G('ex'), 2], ['>', G('yb'), 0], ['<', G('yb'), ['at', G('c'), ['literal', RCY.length ? RCY : [0]]]]];
const pass = p => p.a >= S.lot && (S.ex < 0 || p.ex <= S.ex) && (!S.yb || (p.yb > 0 && p.yb < S.yb)) && p.di <= S.ring && (!S.lk || p.lk === 1) && (!S.rc || !isRC(p)) && (!usesOn() || S.uses.has(p.u));

// ---------- map expressions ----------
const G = k => ['get', k];
const NEAR = ['<=', G('di'), 200], QTR = ['<=', G('di'), 1320], T1 = ['==', G('t'), 1];
const DN = ['+', ['case', T1, ['case', QTR, 120, 100], ['case', QTR, 100, 80]], ['case', NEAR, 40, 0]];
const FR = ['+', ['case', T1, ['case', QTR, 3.5, 3.0], ['case', QTR, 3.0, 2.5]], ['case', NEAR, 1, 0]];
const HT = ['+', ['case', T1, ['case', QTR, 75, 65], ['case', QTR, 65, 55]], ['case', NEAR, 20, 0]];
function SX() {
  const byF = ['/', ['*', G('a'), FR, .85], S.hs], n = S.far ? byF : ['min', ['*', ['/', G('a'), 43560], DN], byF];
  return ['case', ['==', G('el'), 0], 0, ['<', n, 5], 0, n];
}
function FX() {
  const c = ['all', ['>=', G('a'), S.lot], ['<=', G('di'), S.ring]];
  if (S.ex >= 0) c.push(['<=', G('ex'), S.ex]);
  if (S.yb) c.push(['>', G('yb'), 0], ['<', G('yb'), S.yb]);
  if (S.lk) c.push(['==', G('lk'), 1]);
  if (S.rc) c.push(['!', RCX()]);
  const u = usesOn(); if (u) c.push(['in', G('u'), ['literal', [...u]]]);
  return c;
}
const RAMP = R.slice(0, 4);
const MODES = {
  gap: { title: 'Extra homes on each lot', cuts: [1, 10, 50, 200], ends: ['1', '200+'], note: 'Room for under SB 79, minus homes there today.' },
  sb: { title: 'Room for, in homes', cuts: [5, 10, 50, 200], ends: ['5', '200+'], note: 'Homes that fit under SB 79\'s minimum, at your home size.' },
  d: { title: 'Distance to a station entrance', note: 'The bands where SB 79\'s standards change.' },
  city: { title: 'City zoning versus SB 79', note: 'Base zones only, from each city\'s zoning map. Grey lots have no unit limit or no zone on record.' },
};
function colourX() {
  const s = SX(), m = S.mode;
  let body;
  if (m === 'gap' || m === 'sb') {
    const v = m === 'gap' ? ['-', s, G('ex')] : s, c = MODES[m].cuts;
    body = ['case', ['==', s, 0], '#D5DAE0', ['<', v, c[0]], '#A2ABB8', ['step', v, RAMP[0], c[1], RAMP[1], c[2], RAMP[2], c[3], RAMP[3]]];
  } else if (m === 'd') body = ['case', NEAR, R[3], QTR, R[2], R[1]];
  else body = ['case', ['<', ['coalesce', G('ld'), -1], 0], '#D5DAE0', ['>=', G('ld'), ['/', DN, 2]], '#0F7B6C', '#C2410C'];
  return ['case', ['!', FX()], '#F1F2F5', ['==', G('el'), 0], '#E9E0C9', body];
}
function legend() {
  const m = S.mode, L = $('#legend'); const z = map ? map.getZoom() : 12;
  if (map && z < 13) { L.innerHTML = `<b>Room for, by area</b><div class="key"><span><i style="background:${R[2]};border-radius:50%"></i> bigger circle, more homes</span></div><div class="src">Zoom in to see each lot.</div>`; return; }
  let h = `<b>${MODES[m].title}</b>`;
  if (m === 'gap' || m === 'sb') {
    const c = MODES[m].cuts;
    h += `<div class="ramp">${RAMP.map(x => `<i style="background:${x}"></i>`).join('')}</div><div class="ends"><span>${c[0]}</span><span>${c[1]}</span><span>${c[2]}</span><span>${c[3]}+</span></div>`;
    h += `<div class="key"><span><i style="background:#A2ABB8"></i>${m === 'gap' ? 'none extra' : ''}</span><span><i style="background:#D5DAE0"></i>under 5 homes</span><span><i style="background:#E9E0C9;outline:1px solid #C9BB97"></i>public land</span></div>`;
    if (m === 'sb') h = h.replace('<span><i style="background:#A2ABB8"></i></span>', '');
  } else if (m === 'd') h += `<div class="key"><span><i style="background:${R[3]}"></i>within 200 ft</span><span><i style="background:${R[2]}"></i>to ¼ mile</span><span><i style="background:${R[1]}"></i>¼ to ½ mile</span></div>`;
  else h += `<div class="key"><span><i style="background:#0F7B6C"></i>zoning allows half of SB 79</span><span><i style="background:#C2410C"></i>allows less</span><span><i style="background:#D5DAE0"></i>no zone data</span></div>`;
  if (S.d3 === 'sb' || S.d3 === 'both') h += `<div class="l3"><b>3D, one band per storey</b><div class="key"><span><i style="background:#BDB8CF"></i>homes there today</span><span><i style="background:${R[0]}"></i><i style="background:${R[1]}"></i><i style="background:${R[2]}"></i><i style="background:${R[3]}"></i>new storeys, shaded by extra homes</span>${S.d3 === 'both' ? '<span><i style="background:#9C98AE"></i>buildings today</span>' : ''}</div></div>`;
  if (S.d3 === 'today') h += `<div class="key"><span><i style="background:#9C98AE"></i>buildings today</span></div>`;
  L.innerHTML = h;
}

// ---------- the map ----------
const coarse = matchMedia('(pointer: coarse)').matches;
const at0 = Q.get('at')?.split(',').map(Number), lot0 = Q.get('lot'), z0 = +Q.get('z') || 0;
if (((at0 || lot0) && location.hash) || /m=[\d.]+\/0\/0\b/.test(location.hash)) history.replaceState(null, '', location.pathname + location.search);
const [w, s, e, n] = cfg.bounds;
const map = new MLMap({
  container: 'map', style: 'https://tiles.openfreemap.org/styles/positron', bounds: [[w, s], [e, n]], fitBoundsOptions: { padding: 30 },
  hash: 'm', maxZoom: 18.5, minZoom: 8, attributionControl: { compact: true }, cooperativeGestures: coarse, canvasContextAttributes: { preserveDrawingBuffer: true }, dragRotate: true, maxPitch: 70,
});
// loading note: shown while lot tiles load, hidden once the map is idle
const ld = document.createElement('div'); ld.className = 'maploading'; ld.setAttribute('role', 'status'); ld.textContent = 'Loading lots…';
document.getElementById('map').appendChild(ld);
ld.hidden = true; let ldT, ldW; const ldShow = () => { if (!ld.hidden || ldW) return; ldW = setTimeout(() => { ldW = null; ld.hidden = false; ld.textContent = 'Loading lots…'; ldT = setTimeout(() => { ld.textContent = 'Still loading. A slow connection can take a while.'; }, 12000); }, 400); };
map.on('dataloading', e => { if (e.sourceId === 'lots' || e.sourceId === 'sum') ldShow(); });
map.on('idle', () => { ld.hidden = true; clearTimeout(ldT); clearTimeout(ldW); ldW = null; });
map.scrollZoom.setWheelZoomRate(1 / 220); map.scrollZoom.setZoomRate(1 / 80);
map.addControl(new NavigationControl({ visualizePitch: true }), 'top-right'); map.addControl(new ScaleControl({ unit: 'imperial' }), 'bottom-right');
const FALLBACK = { version: 8, sources: {}, layers: [{ id: 'bg', type: 'background', paint: { 'background-color': '#F2F3F6' } }] };
let fell = false;
map.on('error', ev => { if (!fell && !map.getSource('lots') && /style|openfreemap|Failed to fetch/i.test(String(ev.error?.message || ev.error || ''))) { fell = true; map.setStyle(FALLBACK); } });
setTimeout(() => { if (!fell && !map.getSource('lots')) { fell = true; map.setStyle(FALLBACK); } }, 9000);
const tileURL = p => new URL(BASE + p + '/{z}/{x}/{y}.pbf', location.href).href.replace('%7Bz%7D', '{z}').replace('%7Bx%7D', '{x}').replace('%7By%7D', '{y}');
let ready = false;
map.on('style.load', () => {
  if (map.getSource('lots')) return;
  const firstLabel = map.getStyle().layers.find(l => l.type === 'symbol')?.id;
  map.addSource('lots', { type: 'vector', tiles: [tileURL('tiles')], minzoom: 13, maxzoom: 15 });
  map.addSource('sum', { type: 'vector', tiles: [tileURL('tiles-sum')], minzoom: 7, maxzoom: 13 });
  map.addSource('rings', { type: 'geojson', data: BASE + 'data/rings.geojson' });
  map.addSource('stations', { type: 'geojson', data: BASE + 'data/stations.geojson' });
  map.addLayer({ id: 'lots-f', type: 'fill', source: 'lots', 'source-layer': 'lots', minzoom: 13, paint: { 'fill-color': colourX(), 'fill-opacity': .82 } }, firstLabel);
  map.addLayer({ id: 'lots-l', type: 'line', source: 'lots', 'source-layer': 'lots', minzoom: 14, paint: { 'line-color': '#fff', 'line-width': ['interpolate', ['linear'], ['zoom'], 14, .3, 17, 1.2] } }, firstLabel);
  map.addLayer({ id: 'lots-h', type: 'line', source: 'lots', 'source-layer': 'lots', minzoom: 13, filter: ['==', G('id'), ''], paint: { 'line-color': '#12131A', 'line-width': 1.5 } });
  map.addLayer({ id: 'sel', type: 'line', source: 'lots', 'source-layer': 'lots', minzoom: 13, filter: ['==', G('id'), ''], paint: { 'line-color': '#12131A', 'line-width': 3 } });
  map.addLayer({ id: 'sum-c', type: 'circle', source: 'sum', 'source-layer': 'sum', maxzoom: 13, paint: {
    'circle-color': R[2], 'circle-opacity': .45, 'circle-stroke-color': R[4], 'circle-stroke-width': .6,
    'circle-radius': ['interpolate', ['linear'], ['sqrt', ['max', G('s'), 0]], 0, 1.5, 30, 5, 150, 13, 500, 26] } });
  map.addLayer({ id: 'rings-q', type: 'line', source: 'rings', filter: ['==', G('band'), 'quarter'], paint: { 'line-color': R[2], 'line-opacity': .7, 'line-width': 1.4, 'line-dasharray': [3, 2] } });
  map.addLayer({ id: 'rings-h', type: 'line', source: 'rings', filter: ['==', G('band'), 'half'], paint: { 'line-color': R[2], 'line-opacity': .5, 'line-width': 1.2, 'line-dasharray': [1, 2] } });
  map.addLayer({ id: 'st-c', type: 'circle', source: 'stations', minzoom: 10.5, paint: { 'circle-radius': ['interpolate', ['linear'], ['zoom'], 9, 2.5, 15, 6], 'circle-color': '#fff', 'circle-stroke-color': '#12131A', 'circle-stroke-width': 2 } });
  if (!fell) map.addLayer({ id: 'st-t', type: 'symbol', source: 'stations', minzoom: 12.5, layout: { 'text-field': G('name'), 'text-font': ['Noto Sans Bold'], 'text-size': 12.5, 'text-offset': [0, 1.1], 'text-anchor': 'top', 'text-max-width': 10 },
    paint: { 'text-color': '#12131A', 'text-halo-color': '#fff', 'text-halo-width': 1.6 } });
  ready = true; styleMap(); set3D(S.d3, false); start();
});

function styleMap() {
  if (!ready) return;
  map.setPaintProperty('lots-f', 'fill-color', colourX());
  for (const id of ['rings-q', 'rings-h']) map.setLayoutProperty(id, 'visibility', S.rings ? 'visible' : 'none');
  if (map.getLayer(L3[0])) L3.forEach((id, k) => { map.setFilter(id, storeyFilter(k)); map.setPaintProperty(id, 'fill-extrusion-color', storeyColour(k)); });
  legend(); $('#fcount').textContent = nFilters() ? `(${nFilters()})` : ''; writeURL(); schedule();
  if (S.selP) explain(S.selP);
}
const nFilters = () => (S.lot ? 1 : 0) + (S.ex >= 0 ? 1 : 0) + (S.yb ? 1 : 0) + (S.ring < 2640 ? 1 : 0) + (S.lk ? 1 : 0) + (S.rc ? 1 : 0) + (usesOn() ? 1 : 0);

// ---------- 3D heights ----------
// Each counted lot rises to SB 79's minimum height, drawn storey by storey (10.5 ft each, with a thin gap
// so the floors read). Storeys up to the share of homes already there are grey; the rest are violet,
// darker toward the top, so the eye sees both how tall and how much is new.
const STOREY = 10.5, NST = 9;
function storeyColour(k) {
  // per lot: colour by extra homes (same scale as the flat map); alternate storeys a shade lighter so floors read
  const s = SX(), g = ['-', s, G('ex')], nfl = ['floor', ['/', HT, STOREY]], share = ['case', ['>', s, 0], ['/', G('ex'), s], 0];
  const A = k % 2 ? ['#ECE7FF', '#C7BAFF', '#8A70FB', '#5236E0'] : [R[0], R[1], R[2], R[3]];
  return ['case', ['>=', ['*', share, nfl], k + 1], k % 2 ? '#CFCBDD' : '#BDB8CF', ['step', g, A[0], 10, A[1], 50, A[2], 200, A[3]]];
}
const L3 = [...Array(NST).keys()].map(k => 'lots-3d-' + k);
function storeyFilter(k) { return ['all', FX(), ['>', SX(), 0], ['>=', HT, (k + 1) * STOREY]]; }
function set3D(mode, move = true) {
  S.d3 = mode;
  $$('#v-3d button').forEach(b => b.setAttribute('aria-pressed', b.dataset.d === mode)); $('#m-3d').setAttribute('aria-pressed', mode !== 'off');
  if (!ready) return;
  if (mode !== 'off' && !map.getLayer(L3[0])) {
    const src = map.getSource('openmaptiles') ? 'openmaptiles' : (map.addSource('omt', { type: 'vector', url: 'https://tiles.openfreemap.org/planet' }), 'omt');
    map.addLayer({ id: 'bld-3d', type: 'fill-extrusion', source: src, 'source-layer': 'building', minzoom: 14, filter: ['!', ['has', 'hide_3d']],
      paint: { 'fill-extrusion-color': '#9C98AE', 'fill-extrusion-height': ['coalesce', G('render_height'), 4], 'fill-extrusion-base': ['coalesce', G('render_min_height'), 0], 'fill-extrusion-opacity': .9 } });
    L3.forEach((id, k) => map.addLayer({ id, type: 'fill-extrusion', source: 'lots', 'source-layer': 'lots', minzoom: 13, filter: storeyFilter(k),
      paint: { 'fill-extrusion-color': storeyColour(k), 'fill-extrusion-base': k * STOREY * .3048, 'fill-extrusion-height': ((k + 1) * STOREY - .6) * .3048, 'fill-extrusion-opacity': .85, 'fill-extrusion-vertical-gradient': false } }));
  }
  if (map.getLayer(L3[0])) {
    const showSb = mode === 'sb' || mode === 'both';
    L3.forEach(id => { map.setLayoutProperty(id, 'visibility', showSb ? 'visible' : 'none'); map.setPaintProperty(id, 'fill-extrusion-opacity', mode === 'both' ? .45 : .88); });
    map.setLayoutProperty('bld-3d', 'visibility', mode === 'today' || mode === 'both' ? 'visible' : 'none');
  }
  map.setPaintProperty('lots-f', 'fill-opacity', mode === 'off' ? .82 : .35);
  if (move) {
    if (mode === 'off') map.easeTo({ pitch: 0, bearing: 0, duration: 700 });
    else map.easeTo({ pitch: 58, bearing: map.getBearing() || -20, zoom: Math.max(map.getZoom(), 15.3), duration: 900 });
  }
  $('#v-3dnote').textContent = mode === 'off' ? 'Tilt the map to compare SB 79\'s minimum height on each lot with the buildings there now. Hold right-click, or two fingers, and drag to turn.'
    : mode === 'sb' ? 'Each lot that counts rises to SB 79\'s minimum height, one band per storey (55 to 95 feet, 5 to 9 storeys). Grey storeys stand for the homes already there, as a share of the room; violet storeys are new, darker where a lot adds more homes. Real buildings may be shorter, set back, or taller with bonuses.'
    : mode === 'today' ? 'Grey blocks are buildings today, from OpenStreetMap. Heights are estimates where they aren\'t mapped.'
    : 'See-through storeys show SB 79\'s minimum on each lot that counts; solid grey shows the buildings there now, from OpenStreetMap. Where the grey pokes through the violet, today\'s building is already that tall.';
  legend(); writeURL();
}

// ---------- counts that follow the view ----------
let VIEW = [], timer = 0;
const schedule = () => { clearTimeout(timer); timer = setTimeout(updateView, 160); };
const centre = g => { let x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9; const walk = c => typeof c[0] === 'number' ? (x0 = Math.min(x0, c[0]), x1 = Math.max(x1, c[0]), y0 = Math.min(y0, c[1]), y1 = Math.max(y1, c[1])) : c.forEach(walk); walk(g.coordinates); return [(x0 + x1) / 2, (y0 + y1) / 2]; };
function updateView() {
  if (!ready) return;
  const z = map.getZoom(), iv = $('#inview');
  if (z < 13) {
    let s = 0, ex = 0, g = 0, k = 0; const seen = new Set();
    for (const f of map.queryRenderedFeatures({ layers: ['sum-c'] })) { const key = f.geometry.coordinates.join(); if (seen.has(key)) continue; seen.add(key); s += f.properties.s; ex += f.properties.ex; g += f.properties.g; k += f.properties.n || f.properties.point_count || 1; }
    VIEW = [];
    iv.innerHTML = k ? `<span class="k">In view, about</span> <b>${fmt(s)}</b> homes of room${ROONLY ? '' : ` · <b>${fmt(ex)}</b> today · <b class="pos">+${fmt(g)}</b> extra`} · ${fmt(k)} lots <span class="hint">Zoom in to see each lot${nFilters() ? ' and apply filters' : ''}</span>`
      : '<span class="k">No lots near qualifying stations in view.</span> <span class="hint">Search a city or zoom out.</span>';
    legend(); drawList(); return;
  }
  const seen = new Map();
  for (const f of map.queryRenderedFeatures({ layers: ['lots-f'] })) { const p = f.properties; if (!seen.has(p.id)) seen.set(p.id, { p, at: centre(f.geometry) }); }
  const all = [...seen.values()].filter(x => x.p.el); VIEW = all.filter(x => pass(x.p));
  let s = 0, ex = 0, g = 0; const cc = {};
  for (const { p } of VIEW) { const h = homes(p); s += h; ex += p.ex; g += Math.max(0, h - p.ex); cc[p.c] = (cc[p.c] || 0) + 1; }
  const top = Object.entries(cc).sort((a, b) => b[1] - a[1])[0];
  const other = top && +top[0] !== cfg.ci ? ` · mostly <a href="${BASE}cities/${META.cities[top[0]][0]}/${'?' + stateQuery()}">${esc(cityName(+top[0]))}</a>` : '';
  iv.innerHTML = VIEW.length ? `<span class="k">In view${nFilters() ? ', filtered' : ''}</span> <b>${fmt(VIEW.length)}</b> lots · room for <b>${fmt(s)}</b>${ROONLY ? '' : ` · <b>${fmt(ex)}</b> today · <b class="pos">+${fmt(g)}</b> extra`}${other}`
    : `<span class="k">No matching lots in view.</span>${all.length ? ' <span class="hint">' + fmt(all.length) + ' lots are hidden by filters.</span>' : ''}`;
  $('#lst-n').textContent = `${fmt(VIEW.length)} lots in the map view${nFilters() ? ' that match the filters' : ''}.`;
  legend(); drawList();
}

// ---------- lot explainer ----------
const TIER = { 1: 'subway or busy rail station', 2: 'light rail or rapid bus stop' };
const money = k => k >= 1000 ? '$' + (k / 1000).toFixed(1) + 'M' : '$' + fmt(k) + 'k';
function explain(p) {
  const [h, dn, fr] = std(p.t, p.di), n = homes(p), byD = p.a / 43560 * dn, byF = p.a * fr * .85 / S.hs, g = n - p.ex;
  const st = META.stations[p.st] || ['a station'], city = cityName(p.c), use = META.uses[p.u] || 'Unknown use';
  const band = p.di <= 200 ? 'within 200 feet, so it gets the bonus' : p.di <= 1320 ? 'inside the quarter-mile ring' : 'in the quarter- to half-mile ring';
  const ad = p.ad || `Parcel ${p.id}`;
  let head;
  if (!p.el) head = `<div class="headline out"><b>Not counted</b>This lot is used for government, a park, a school or another institution, so Densable leaves it out.</div>`;
  else if (!n) head = `<div class="headline out"><b>Too small on its own</b>Only ${Math.floor(S.far ? byF : Math.min(byD, byF))} homes fit here, and SB 79 projects need at least 5. It counts if combined with a neighbour.</div>`;
  else head = `<div class="headline"><b>Room for about ${fmt(n)} homes</b>${p.ex ? `${fmt(p.ex)} stand here today, so that's ${g > 0 ? `<strong>${fmt(g)} more</strong>` : 'no more than today'}.` : 'No homes stand here today.'} The city must allow buildings at least <strong>${h} feet</strong> tall, about ${Math.floor(h / 10.5)} storeys.</div>`;
  const li = [
    `It's ${fmt(p.di)} feet from ${esc(st[0])}, a ${TIER[p.t]}, and ${band}.`,
    `SB 79's minimum here: ${h} ft tall, ${dn} homes per acre, and floor space ${fr} times the lot.`,
  ];
  if (p.el) li.push(S.far ? `At ${fmt(S.hs)} sq ft per home, the floor-space limit fits ${fmt(byF)} homes on this ${fmt(p.a)} sq ft lot.` : `On this ${fmt(p.a)} sq ft lot, that's ${fmt(byD)} homes by the per-acre rule and ${fmt(byF)} by floor space at ${fmt(S.hs)} sq ft each. The smaller counts.`);
  li.push(`Today: ${use.toLowerCase()}${p.yb ? `, built ${p.yb}` : ''}, ${META.cities[p.c ?? cfg.ci]?.[5] === 0 ? 'homes today not in public records' : p.ex === 1 ? '1 home' : fmt(p.ex) + ' homes'}.${p.lk ? ' The building is worth less than the land, a common sign a lot may be rebuilt.' : ''}`);
  if (isRC(p)) li.push('<b>Likely rent-controlled.</b> A building of 2 or more homes old enough to fall under local rent control. SB 79 projects can\'t demolish rent-controlled homes occupied by tenants in the past 7 years.');
  if (p.ld !== undefined && p.ld >= 0) li.push(p.ld >= dn / 2 ? `City zoning allows ${p.ld} homes per acre, at least half of SB 79's ${dn}, so the city may delay SB 79 here.` : `City zoning allows only ${p.ld} homes per acre, under half of SB 79's ${dn}, so the city can't delay SB 79 here on that ground.`);
  if (n >= 11) li.push('Projects of 11 or more homes must include some affordable homes. Rent-controlled homes occupied in the past 7 years can\'t be torn down.');
  if (p.a >= 435600) li.push('<b>Very large lot.</b> Sites this big, like malls or rail yards, may not build out fully. Check before quoting.');
  const stLink = META.stpages?.[p.st] ? `<a class="btn-s" href="${BASE}stations/${META.stpages[p.st]}/">${esc(st[0])} page</a>` : '';
  const other = p.c !== cfg.ci ? `<a class="btn-s" href="${BASE}cities/${META.cities[p.c][0]}/?${stateQuery()}">${esc(city)} page</a>` : '';
  $('#lotx').innerHTML = `<div class="ad">${esc(ad)}</div><div class="sub">${esc(city)} · ${esc(use)} · ${fmt(p.a)} sq ft</div>${head}
<ul>${li.map((t, i) => `<li><i>${i + 1}</i><span>${t}</span></li>`).join('')}</ul>
<div class="acts"><button class="btn-s pri" type="button" data-share>Copy link to this lot</button><button class="btn-s" type="button" id="x-cite">Copy citation</button><button class="btn-s" type="button" id="x-zoom">Zoom to lot</button>${stLink}${other}</div>
<details><summary>Assessor details</summary><dl><dt>Assessor ID</dt><dd>${esc(p.id)}</dd><dt>Land value</dt><dd>${money(p.lv)}</dd><dt>Building value</dt><dd>${money(p.iv)}</dd><dt>Year built</dt><dd>${p.yb || '—'}</dd><dt>Station tier</dt><dd>${p.t}</dd><dt>Feet to entrance</dt><dd>${fmt(p.di)}</dd></dl></details>`;
  $('#x-cite').onclick = () => copy(`${ad}, ${city}: under SB 79 the city must allow buildings at least ${h} ft tall, room for about ${fmt(n)} homes at ${fmt(S.hs)} sq ft each (${fmt(p.ex)} today). Source: Densable, ${location.href}`, 'Citation copied');
  $('#x-zoom').onclick = () => map.flyTo({ center: S.sel.at, zoom: 17.5 });
}
function select(p, at, { fly = true, show = true } = {}) {
  S.selP = p; S.sel = { id: p.id, at };
  map.setFilter('sel', ['==', G('id'), p.id]); explain(p); writeURL();
  if (show) { tab('lot'); if (PHONE.matches) sheetTo(1); else if (innerWidth < 1100) $('.side3').scrollIntoView({ behavior: 'smooth' }); }
  if (fly) map.flyTo({ center: at, zoom: Math.max(map.getZoom(), 17) });
}
function selectAt(id, at) {
  const go = () => {
    const f = map.querySourceFeatures('lots', { sourceLayer: 'lots', filter: ['==', G('id'), id] })[0];
    if (f) { select(f.properties, at, { fly: false }); return true; }
  };
  map.jumpTo({ center: at, zoom: Math.max(map.getZoom(), 17) });
  let tries = 0; const t = () => { if (go()) return; if (++tries < 12) map.once('idle', t); else { tab('lot'); $('#lotx').innerHTML = '<p class="empty"><b>That lot isn\'t on the map.</b> The link may be out of date, or the lot may no longer be near a qualifying station. Try searching its address.</p>'; } };
  map.once('idle', t);
}
function pickAt(at) {
  map.jumpTo({ center: at, zoom: 17 });
  map.once('idle', () => {
    const f = map.queryRenderedFeatures(map.project(at), { layers: ['lots-f'] })[0];
    if (f) select(f.properties, at, { fly: false });
    else { tab('lot'); $('#lotx').innerHTML = '<p class="empty"><b>No SB 79 lot at this spot.</b> It may be outside the station rings, public land, or a street. Lots in colour are inside the rings.</p>'; }
  });
}

// ---------- list of lots in view ----------
let sortK = 's', sortD = -1, page = 0; const PER = 40;
function rowsNow() {
  const q = $('#lst-q').value.trim().toLowerCase();
  const r = VIEW.map(({ p, at }) => { const s = homes(p); return { p, at, s, g: Math.max(0, s - p.ex), ex: p.ex, di: p.di }; })
    .filter(x => !q || (x.p.ad || '').toLowerCase().includes(q) || (META.stations[x.p.st]?.[0] || '').toLowerCase().includes(q));
  return r.sort((a, b) => sortD * (a[sortK] - b[sortK]));
}
function drawList() {
  if ($('#p-lst').hidden) return;
  const r = rowsNow(), pages = Math.max(1, Math.ceil(r.length / PER)); page = Math.min(page, pages - 1);
  $('#rows').innerHTML = r.slice(page * PER, page * PER + PER).map((x, i) => `<tr><td><button type="button" data-i="${page * PER + i}">${esc(x.p.ad || 'Parcel ' + x.p.id)}</button></td><td>${fmt(x.ex)}</td><td>${fmt(x.s)}</td><td>${x.g ? '+' + fmt(x.g) : '0'}</td><td>${fmt(x.di)}</td></tr>`).join('')
    || `<tr><td colspan="5" class="src">${map.getZoom() < 13 ? 'Zoom in to street level to list lots.' : 'No lots match.'}</td></tr>`;
  $('#rows').onclick = e => { const b = e.target.closest('button[data-i]'); if (b) { const x = r[+b.dataset.i]; select(x.p, x.at); $('#p-lot').focus(); } };
  $('#pg-info').textContent = r.length ? `${fmt(page * PER + 1)}–${fmt(Math.min(r.length, page * PER + PER))} of ${fmt(r.length)}` : '';
  $('#pg-prev').disabled = page === 0; $('#pg-next').disabled = page >= pages - 1;
}
$$('#p-lst th button').forEach(b => b.addEventListener('click', () => {
  const k = b.dataset.k; sortD = sortK === k ? -sortD : -1; sortK = k; page = 0;
  $$('#p-lst th').forEach(t => t.removeAttribute('aria-sort')); b.parentElement.setAttribute('aria-sort', sortD > 0 ? 'ascending' : 'descending'); drawList();
}));
$('#pg-prev').onclick = () => { page--; drawList(); }; $('#pg-next').onclick = () => { page++; drawList(); };
$('#lst-q').addEventListener('input', () => { page = 0; drawList(); });
const csvCell = v => /[",\n]/.test(String(v)) ? `"${String(v).replace(/"/g, '""')}"` : v;
$('#dl-view').onclick = () => {
  const r = rowsNow(); if (!r.length) { toast('Zoom in to street level first'); return; }
  const head = ['assessor_id', 'address', 'city', 'land_use', 'lot_sq_ft', 'homes_today', 'year_built', 'station', 'tier', 'feet_to_station', 'sb79_height_ft', 'sb79_homes_per_acre', 'sb79_far', `room_for_homes_${S.hs}sf`, 'extra_homes', 'likely_rebuild', 'likely_rent_controlled', 'land_value', 'building_value', 'longitude', 'latitude'];
  const lines = [head.join(',')].concat(r.map(({ p, at, s, g }) => { const [h, dn, fr] = std(p.t, p.di); return [p.id, p.ad || '', cityName(p.c), META.uses[p.u], p.a, p.ex, p.yb || '', META.stations[p.st]?.[0], p.t, p.di, h, dn, fr, s.toFixed(1), g.toFixed(1), p.lk ? 'yes' : 'no', isRC(p) ? 'yes' : 'no', p.lv * 1000, p.iv * 1000, at[0].toFixed(6), at[1].toFixed(6)].map(csvCell).join(','); }));
  const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([lines.join('\n')], { type: 'text/csv' })); a.download = `densable-lots-in-view-${r.length}.csv`; a.click();
};

// ---------- save the map as an image, with title, legend and credit ----------
$('#dl-img').onclick = () => {
  const c = map.getCanvas(), r = devicePixelRatio || 1, W = c.width, H = c.height, pad = 16 * r;
  const out = document.createElement('canvas'); out.width = W; out.height = H + 64 * r; const g = out.getContext('2d');
  g.fillStyle = '#fff'; g.fillRect(0, 0, out.width, out.height); g.drawImage(c, 0, 0);
  g.fillStyle = '#12131A'; g.font = `600 ${16 * r}px Manrope, Arial, sans-serif`;
  g.fillText($('#inview').innerText.replace(/\s+/g, ' ').slice(0, 140), pad, H + 26 * r);
  g.font = `${12 * r}px Manrope, Arial, sans-serif`; g.fillStyle = '#585B6E';
  g.fillText(`${MODES[S.mode].title}${nFilters() ? ' · filtered' : ''} · Densable analysis of SB 79 · densable.pages.dev · Map © OpenStreetMap contributors, OpenFreeMap`, pad, H + 48 * r);
  out.toBlob(b => { const x = document.createElement('a'); x.href = URL.createObjectURL(b); x.download = 'densable-map.png'; x.click(); });
};

// ---------- tabs ----------
const TABS = $$('[role=tab]');
function tab(k) {
  TABS.forEach(t => { const on = t.id === 't-' + k; t.setAttribute('aria-selected', on); t.tabIndex = on ? 0 : -1; $('#' + t.getAttribute('aria-controls')).hidden = !on; });
  if (k === 'lst') drawList();
  const ti = TABS.findIndex(t => t.id === 't-' + k), tl = $('.side3 .tabs');
  if (tl && ti >= 0) { tl.style.setProperty('--tw', 100 / TABS.length + '%'); tl.style.setProperty('--tx', ti * 100 + '%'); }
}
tab((TABS.find(t => t.getAttribute('aria-selected') === 'true') || TABS[0]).id.slice(2));

// ---------- phone sheet: drag the details over the map, with momentum and a critically damped spring ----------
const SH = $('.side3'), SHELL = $('#app'), PHONE = matchMedia('(max-width: 700px)'), CALM = matchMedia('(prefers-reduced-motion: reduce)');
const sheet = { y: 0, v: 0, raf: 0 };
function snaps() { const H = SHELL.clientHeight; return [0, Math.round(H * 0.5), H - 150]; }   // full, half, peek (offset from top)
function setY(y) {
  sheet.y = y; SH.style.setProperty('--sy', y + 'px');
  const vis = Math.max(0, SHELL.clientHeight - y); SHELL.style.setProperty('--sv', vis + 'px');
  $('#grab').setAttribute('aria-expanded', y < snaps()[1] - 2);
}
function settle(target, v0 = 0) {
  cancelAnimationFrame(sheet.raf);
  if (CALM.matches) { setY(target); padMap(); return; }
  const w = 2 * Math.PI / 0.36; let x = sheet.y - target, v = v0, t0 = performance.now();   // response 0.36 s, damping 1
  const step = now => { const dt = Math.min(0.032, (now - t0) / 1000); t0 = now;
    const a = -w * w * x - 2 * w * v; v += a * dt; x += v * dt; setY(target + x);
    if (Math.abs(x) < 0.5 && Math.abs(v) < 5) { setY(target); padMap(); return; }
    sheet.raf = requestAnimationFrame(step); };
  sheet.raf = requestAnimationFrame(step);
}
function padMap() { if (PHONE.matches) map.setPadding({ top: 0, left: 0, right: 0, bottom: Math.max(0, SHELL.clientHeight - sheet.y) }); }
function sheetTo(i) { if (PHONE.matches) settle(snaps()[i]); }
function initSheet() {
  if (!PHONE.matches) { SH.style.removeProperty('--sy'); SHELL.style.removeProperty('--sv'); map.setPadding({ top: 0, left: 0, right: 0, bottom: 0 }); return; }
  setY(snaps()[1]); padMap();
}
let drag = null;
const project = v => (v / 1000) * 0.998 / (1 - 0.998);
function onDown(e) {
  if (!PHONE.matches || e.button > 0 || e.target.closest('input, .ssearch, a')) return;
  cancelAnimationFrame(sheet.raf);   // grab it mid-flight, from where it is now
  drag = { id: e.pointerId, off: e.clientY - sheet.y, hist: [[e.timeStamp, e.clientY]], moved: false, el: e.currentTarget };
  e.currentTarget.setPointerCapture(e.pointerId);
}
function onMove(e) {
  if (!drag || e.pointerId !== drag.id) return;
  if (!drag.moved && Math.abs(e.clientY - drag.hist[0][1]) < 6) return;
  drag.moved = true;
  const [lo, , hi] = snaps(); let y = e.clientY - drag.off;
  if (y < lo) y = lo - rubber(lo - y); else if (y > hi) y = hi + rubber(y - hi);   // soft edges
  setY(y); drag.hist.push([e.timeStamp, e.clientY]); if (drag.hist.length > 6) drag.hist.shift();
}
const rubber = (d, D = 300, c = 0.55) => (d * D * c) / (D + c * d);
function onUp(e) {
  if (!drag || e.pointerId !== drag.id) return;
  const h = drag.hist, a = h[0], b = h[h.length - 1], dt = (b[0] - a[0]) / 1000, v = dt > 0 ? (b[1] - a[1]) / dt : 0, moved = drag.moved;
  drag = null; if (!moved) return;
  const end = sheet.y + project(v), S = snaps();
  const target = S.reduce((m, s) => Math.abs(s - end) < Math.abs(m - end) ? s : m, S[0]);
  settle(target, v);
}
[$('#grab'), $('.side3 .shead')].forEach(el => { el.addEventListener('pointerdown', onDown); el.addEventListener('pointermove', onMove); el.addEventListener('pointerup', onUp); el.addEventListener('pointercancel', onUp); });
$('#grab').addEventListener('click', () => { if (drag) return; const S = snaps(); sheetTo(sheet.y > S[1] + 2 ? 1 : sheet.y > S[0] + 2 ? 0 : 1); });
TABS.forEach(t => t.addEventListener('click', () => { if (PHONE.matches && sheet.y > snaps()[1] + 2) sheetTo(1); }));
PHONE.addEventListener('change', initSheet); addEventListener('resize', () => { if (PHONE.matches) { setY(Math.min(sheet.y, snaps()[2])); padMap(); } });
map.once('load', initSheet); if (map.loaded()) initSheet();
TABS.forEach((t, i) => {
  t.addEventListener('click', () => tab(t.id.slice(2)));
  t.addEventListener('keydown', e => { const d = e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : 0; if (!d) return; const nx = TABS[(i + d + TABS.length) % TABS.length]; nx.focus(); tab(nx.id.slice(2)); });
});

// ---------- filter and view controls ----------
const F = { lot: '#f-lot', ex: '#f-ex', yb: '#f-yb', ring: '#f-ring' };
for (const [k, sel] of Object.entries(F)) { $(sel).value = S[k]; $(sel).addEventListener('change', e => { S[k] = +e.target.value; styleMap(); }); }
$('#f-lk').checked = S.lk; $('#f-lk').addEventListener('change', e => { S.lk = e.target.checked; styleMap(); });
if ($('#f-rc')) { $('#f-rc').checked = S.rc; $('#f-rc').addEventListener('change', e => { S.rc = e.target.checked; styleMap(); }); if (cfg.ci >= 0 && !(META.rc || [])[cfg.ci]) $('#f-rc-w').hidden = true; }
const syncUses = () => $$('#f-use input').forEach(i => i.checked = !S.uses || S.uses.has(+i.value));
syncUses();
$('#f-use').addEventListener('change', () => { S.uses = new Set($$('#f-use input').filter(i => i.checked).map(i => +i.value)); styleMap(); });
const indus = $$('#f-use input').filter(i => /industrial/i.test(i.parentElement.textContent));
if ($('#f-ind')) { $('#f-ind').checked = indus.length && indus.every(i => S.uses && !S.uses.has(+i.value)); $('#f-ind').addEventListener('change', e => { const set = new Set(S.uses || allUses); indus.forEach(i => e.target.checked ? set.delete(+i.value) : set.add(+i.value)); S.uses = set; syncUses(); styleMap(); }); }
$('#f-all').onclick = () => { S.uses = null; syncUses(); styleMap(); };
$('#f-none').onclick = () => { S.uses = new Set(); syncUses(); styleMap(); };
$('#f-reset').onclick = () => { Object.assign(S, { lot: 0, ex: -1, yb: 0, ring: 2640, lk: false, rc: false, uses: null }); for (const [k, sel] of Object.entries(F)) $(sel).value = S[k]; $('#f-lk').checked = false; if ($('#f-rc')) $('#f-rc').checked = false; syncUses(); styleMap(); };
if (cfg.ci >= 0 && !cfg.local) $('#v-mode [data-m=city]')?.remove();
$$('#v-mode button').forEach(b => { b.setAttribute('aria-pressed', b.dataset.m === S.mode); b.addEventListener('click', () => { S.mode = b.dataset.m; $$('#v-mode button').forEach(x => x.setAttribute('aria-pressed', x === b)); $('#v-note').textContent = MODES[S.mode].note; styleMap(); }); });
$('#v-note').textContent = MODES[S.mode].note;
$$('#v-3d button').forEach(b => b.addEventListener('click', () => set3D(b.dataset.d)));
$('#m-3d').onclick = () => set3D(S.d3 === 'off' ? 'both' : 'off');
$('#v-home').value = S.hs; $('#o-vhome').textContent = fmt(S.hs) + ' sq ft';
$('#v-home').addEventListener('input', e => { S.hs = +e.target.value; $('#o-vhome').textContent = fmt(S.hs) + ' sq ft'; styleMap(); });
$('#v-far').checked = S.far; $('#v-far').addEventListener('change', e => { S.far = e.target.checked; styleMap(); });
$('#v-rings').checked = S.rings; $('#v-rings').addEventListener('change', e => { S.rings = e.target.checked; styleMap(); });

// ---------- whole-city filtered count (loads the city's columns once) ----------
let COLS = null;
const loadCols = async () => COLS ||= (await (await fetch(`${BASE}data/${cfg.slug}/lots.json`)).json()).cols;
if ($('#f-whole')) $('#f-whole').onclick = async () => {
  $('#whole-o').textContent = 'Counting…'; const C = await loadCols(); let k = 0, s = 0, ex = 0, g = 0;
  for (let i = 0; i < C.id.length; i++) {
    const p = { a: C.a[i], ex: C.ex[i], yb: C.yb[i], t: C.t[i], di: C.di[i], u: C.u[i], el: C.el[i], c: cfg.ci, lk: (C.yb[i] || 0) < 2000 && C.iv[i] < C.lv[i] && C.ex[i] <= 2 ? 1 : 0 };
    if (!p.el || !pass(p)) continue; const h = homes(p); k++; s += h; ex += p.ex; g += Math.max(0, h - p.ex);
  }
  $('#whole-o').innerHTML = `Across all of ${esc(cfg.name)}${nFilters() ? ', with these filters' : ''}: <b>${fmt(k)}</b> lots, room for <b>${fmt(s)}</b> homes, <b>${fmt(ex)}</b> today, <b>+${fmt(g)}</b> extra.`;
};

// ---------- overview interactions ----------
document.addEventListener('click', e => {
  const fly = e.target.closest('[data-fly]');
  if (fly) { const [x, y] = fly.dataset.fly.split(',').map(Number); map.flyTo({ center: [x, y], zoom: fly.closest('#p-ov') && cfg.ci < 0 ? 12.4 : 15.2 }); if (innerWidth < 1100) $('#map').scrollIntoView({ behavior: 'smooth' }); }
  const tl = e.target.closest('[data-lot]');
  if (tl) { selectAt(tl.dataset.lot, tl.dataset.at.split(',').map(Number)); if (innerWidth < 1100) $('#map').scrollIntoView({ behavior: 'smooth' }); }
  const more = e.target.closest('[data-showmore]');
  if (more) { const on = more.getAttribute('aria-expanded') !== 'true'; more.setAttribute('aria-expanded', on); more.textContent = on ? 'Show fewer' : more.textContent.replace('fewer', 'all'); more.closest('.dbl').classList.toggle('all', on); if (!on) more.textContent = 'Show all ' + more.closest('.dbl').querySelectorAll('li').length; }
  if (e.target.closest('[data-share]')) copy(location.href, 'Link copied');
  const cp = e.target.closest('[data-copy]'); if (cp) copy($(cp.dataset.copy).textContent.trim() + ' ' + location.origin + location.pathname, 'Citation copied');
  const cr = e.target.closest('[data-copy-raw]'); if (cr) copy($(cr.dataset.copyRaw).value, 'Embed code copied');
});
$$('[data-filter]').forEach(inp => inp.addEventListener('input', () => {
  const q = inp.value.trim().toLowerCase(), box = inp.closest('.dbl'); box.classList.toggle('all', !!q);
  box.querySelectorAll('li').forEach(li => li.hidden = q && !li.dataset.name.includes(q));
}));
async function copy(t, msg) { try { await navigator.clipboard.writeText(t); toast(msg); } catch { prompt('Copy this:', t); } }

// ---------- search: stays on this map ----------
initSearch($('#app [data-search]'), {
  base: BASE,
  onPick(it) {
    if (it.lot && it.at) { selectAt(it.lot, it.at); return true; }
    if (it.pickAt && it.at) { pickAt(it.at); return true; }
    if (it.at) { map.flyTo({ center: it.at, zoom: it.z || 15 }); return true; }
    if (it.city && it.city.slug !== cfg.slug && cfg.ci >= 0) return false;
    if (it.city) { const [a, b, c, d] = it.city.bounds; map.fitBounds([[a, b], [c, d]], { padding: 30 }); return true; }
    return false;
  },
});

// ---------- map events ----------
function start() {
  map.on('idle', schedule);
  let hov = '';
  map.on('mousemove', 'lots-f', e => { const id = e.features[0]?.properties.id || ''; if (id !== hov) { hov = id; map.setFilter('lots-h', ['==', G('id'), id]); } map.getCanvas().style.cursor = 'pointer'; });
  map.on('mouseleave', 'lots-f', () => { hov = ''; map.setFilter('lots-h', ['==', G('id'), '']); map.getCanvas().style.cursor = ''; });
  map.on('click', e => {
    const st = map.queryRenderedFeatures(e.point, { layers: ['st-c'] })[0];
    if (st && map.getZoom() < 14) { map.flyTo({ center: st.geometry.coordinates, zoom: 15.2 }); return; }
    const sm = map.getZoom() < 13 && map.queryRenderedFeatures(e.point, { layers: ['sum-c'] })[0];
    if (sm) { map.flyTo({ center: sm.geometry.coordinates, zoom: Math.min(map.getZoom() + 2.5, 15) }); return; }
    const f = map.queryRenderedFeatures(e.point, { layers: ['lots-f'] })[0];
    if (f && map.getZoom() < 14) selectAt(f.properties.id, [e.lngLat.lng, e.lngLat.lat]);
    else if (f) select(f.properties, [e.lngLat.lng, e.lngLat.lat], { fly: false });
  });
  map.on('zoomend', legend);
  // deep links
  if (lot0 && at0) selectAt(lot0, at0);
  else if (lot0 && cfg.slug) loadCols().then(C => { const i = C.id.indexOf(lot0); if (i >= 0) selectAt(lot0, [C.lon[i], C.lat[i]]); else { tab('lot'); $('#lotx').innerHTML = '<p class="empty"><b>That lot isn\'t in this city.</b> Try searching its address.</p>'; } });
  else if (at0 && Q.get('pick')) pickAt(at0);
  else if (at0) map.jumpTo({ center: at0, zoom: z0 || 16 });
  else if (Q.get('station')) { const sname = Q.get('station'); const st = META.stations.find(x => x[0] === sname && (cfg.ci < 0 || x[1] === cfg.ci)) || META.stations.find(x => x[0] === sname); if (st) map.jumpTo({ center: [st[2], st[3]], zoom: 15.2 }); }
  if (S.d3 !== 'off') setTimeout(() => set3D(S.d3, true), 300);
  schedule();
}

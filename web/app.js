// Densable city page: street map of every lot, filters, plain-language lot explainer, shareable links.
import { Map as MLMap, NavigationControl, ScaleControl, Popup, Marker } from './vendor/maplibre-gl.mjs';
import { initSearch, normAddr, matchAddr, geocode } from './search.js';

const cfg = JSON.parse(document.getElementById('cfg').textContent);
const BASE = new URL('../../', location.href).href;
const $ = s => document.querySelector(s);
const fmt = n => Math.round(n).toLocaleString('en-US');
const esc = t => String(t).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const HASH0 = location.hash;
const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
const STD = { '1,0': [75, 120, 3.5], '1,1': [65, 100, 3.0], '2,0': [65, 100, 3.0], '2,1': [55, 80, 2.5] };
const TIER = { 1: 'Tier 1 stop (subway or busy rail)', 2: 'Tier 2 stop (light rail or rapid bus)' };
const standard = (t, di) => { const b = di > 1320 && cfg.half ? 1 : 0; let [h, d, f] = STD[t + ',' + b]; if (di <= 200) { h += 20; d += 40; f += 1; } return [h, d, f]; };
const RAMP = ['#CCDDFF', '#9EBCFF', '#739CFE', '#4E7BFF', '#3259E8', '#213FC0', '#152A8A'];
const NONE = '#DCE0E7';
const THRESH = { gap: [1, 10, 25, 50, 100, 200], sb: [5, 15, 30, 60, 120, 240], city: [1, 10, 25, 50, 100, 200] };
const LABEL = { gap: 'Homes SB 79 adds beyond today', sb: 'Homes SB 79 allows on the lot', city: 'Homes SB 79 adds beyond city zoning' };

const S = { home: 800, far: false, mode: 'gap', rings: true };
const F = { uses: new Set(cfg.uses), lot: 0, ex: -1, yb: 0, ring: 2640, lk: false };
let D, C, N = 0, A = null, AN = null, idx = new Map(), sel = -1, H, DN, FR, map, marker, page = 0, sortK = 's', sortD = -1;

// ---------- engine ----------
const homesAt = (i, home = S.home, far = S.far) => {
  const a = C.a[i], byD = a / 43560 * DN[i], byF = a * FR[i] * .85 / home;
  const n = far ? byF : Math.min(byD, byF); return n >= 5 ? n : 0;
};
const localAt = i => (C.ld && C.ld[i] >= 0) ? C.a[i] / 43560 * C.ld[i] : null;
const likely = i => C.yb[i] < 2000 && C.iv[i] < C.lv[i] && C.ex[i] <= 2;
const pass = i => C.el[i] && F.uses.has(D.uses[C.u[i]]) && C.a[i] >= F.lot && (F.ex < 0 || C.ex[i] <= F.ex) && (!F.yb || C.yb[i] < F.yb) && C.di[i] <= F.ring && (!F.lk || likely(i));
const nameOf = i => (A && A[i]) ? A[i] : 'Parcel ' + String(C.id[i]).replace(/^(\d{4})(\d{3})(\d{3})$/, '$1-$2-$3');

// ---------- data ----------
async function load() {
  D = await (await fetch(`${BASE}data/${cfg.slug}/lots.json`)).json(); C = D.cols; N = C.id.length;
  H = new Int16Array(N); DN = new Int16Array(N); FR = new Float32Array(N);
  for (let i = 0; i < N; i++) { const [h, d, f] = standard(C.t[i], C.di[i]); H[i] = h; DN[i] = d; FR[i] = f; idx.set(String(C.id[i]), i); }
  fetch(`${BASE}data/${cfg.slug}/addr.json`).then(r => r.json()).then(a => { A = a; AN = a.map((s, i) => [normAddr(s), i]); if (sel >= 0) explain(sel); renderList(); });
}

// ---------- map ----------
function homesExpr() {
  const byD = ['*', ['/', ['get', 'a'], 43560], ['get', 'dn']], byF = ['/', ['*', ['get', 'a'], ['get', 'fr'], .85], S.home];
  return ['let', 'n', S.far ? byF : ['min', byD, byF], ['case', ['>=', ['var', 'n'], 5], ['var', 'n'], 0]];
}
function valueExpr() {
  const h = homesExpr();
  if (S.mode === 'sb') return h;
  if (S.mode === 'city') return ['-', h, ['case', ['>=', ['coalesce', ['get', 'ld'], -1], 0], ['*', ['/', ['get', 'a'], 43560], ['get', 'ld']], ['get', 'ex']]];
  return ['-', h, ['get', 'ex']];
}
function colorExpr() { const t = THRESH[S.mode]; const e = ['step', valueExpr(), NONE]; t.forEach((v, k) => e.push(v, RAMP[k])); return e; }
function filterExpr() {
  return ['all', ['==', ['get', 'el'], 1], ['in', ['get', 'u'], ['literal', [...F.uses]]], ['>=', ['get', 'a'], F.lot],
    F.ex < 0 ? true : ['<=', ['get', 'ex'], F.ex], F.yb ? ['<', ['get', 'yb'], F.yb] : true, ['<=', ['get', 'di'], F.ring], F.lk ? ['==', ['get', 'lk'], 1] : true];
}
function legend() {
  const t = THRESH[S.mode];
  $('#legend').innerHTML = `<b>${LABEL[S.mode]}</b><div class="ramp" role="img" aria-label="Colour scale from pale grey for none to dark blue for the most homes"><i style="background:${NONE}"></i>${RAMP.map(c => `<i style="background:${c}"></i>`).join('')}</div>
  <div class="ends"><span>${S.mode === 'sb' ? 'under 5' : 'none'}</span><span>${t[0]}</span><span>${t[2]}</span><span>${t[5]}+</span></div>
  <div class="key"><span><i style="background:#fff;border:1px solid #AEB5C2"></i>Filtered out</span><span><i style="background:#AEB5C2"></i>Public land, not counted</span></div>`;
}
function styleMap() {
  if (!map || !map.getLayer('lots-f')) return;
  map.setPaintProperty('lots-f', 'fill-color', colorExpr());
  map.setFilter('lots-f', filterExpr());
  map.setFilter('lots-dim', ['all', ['==', ['get', 'el'], 1], ['!', filterExpr()]]);
  for (const id of ['rings-q', 'rings-h']) if (map.getLayer(id)) map.setLayoutProperty(id, 'visibility', S.rings ? 'visible' : 'none');
  legend();
}
function initMap() {
  const [w, s, e, n] = cfg.bounds;
  map = new MLMap({ container: 'map', style: 'https://tiles.openfreemap.org/styles/positron', bounds: [[w, s], [e, n]], fitBoundsOptions: { padding: 40 },
    maxZoom: 19, attributionControl: { compact: true }, hash: 'view', cooperativeGestures: false, dragRotate: false, pitchWithRotate: false });
  map.touchZoomRotate.disableRotation();
  map.addControl(new NavigationControl({ showCompass: false }), 'top-right');
  map.addControl(new ScaleControl({ unit: 'imperial' }), 'bottom-right');
  const FALLBACK = { version: 8, sources: {}, layers: [{ id: 'bg', type: 'background', paint: { 'background-color': '#F2F3F6' } }] };
  let fell = false;
  map.on('error', e => { if (!fell && !map.getSource('lots') && /style|openfreemap|Failed to fetch/i.test(String(e.error?.message || e.error || ''))) { fell = true; map.setStyle(FALLBACK); } });
  setTimeout(() => { if (!fell && !map.getSource('lots')) { fell = true; map.setStyle(FALLBACK); } }, 9000);
  map.on('style.load', () => {
    if (map.getSource('lots')) return;
    const first = map.getStyle().layers.find(l => l.type === 'symbol')?.id;
    map.addSource('lots', { type: 'vector', tiles: [new URL('tiles/{z}/{x}/{y}.pbf', BASE).href.replace('%7Bz%7D', '{z}').replace('%7Bx%7D', '{x}').replace('%7By%7D', '{y}')], minzoom: 12, maxzoom: 15, promoteId: 'id' });
    map.addSource('rings', { type: 'geojson', data: `${BASE}data/rings.geojson` });
    map.addSource('stops', { type: 'geojson', data: `${BASE}data/stops.geojson` });
    map.addLayer({ id: 'lots-x', type: 'fill', source: 'lots', 'source-layer': 'lots', filter: ['==', ['get', 'el'], 0], paint: { 'fill-color': '#AEB5C2', 'fill-opacity': .6 } }, first);
    map.addLayer({ id: 'lots-dim', type: 'fill', source: 'lots', 'source-layer': 'lots', paint: { 'fill-color': '#FFFFFF', 'fill-opacity': .75 } }, first);
    map.addLayer({ id: 'lots-dim-l', type: 'line', source: 'lots', 'source-layer': 'lots', minzoom: 14, filter: ['==', ['get', 'el'], 1], paint: { 'line-color': '#C9CED8', 'line-width': .5 } }, first);
    map.addLayer({ id: 'lots-f', type: 'fill', source: 'lots', 'source-layer': 'lots', paint: { 'fill-color': NONE, 'fill-opacity': .86 } }, first);
    map.addLayer({ id: 'lots-l', type: 'line', source: 'lots', 'source-layer': 'lots', minzoom: 15, paint: { 'line-color': '#fff', 'line-width': .6 } }, first);
    map.addLayer({ id: 'lots-h', type: 'line', source: 'lots', 'source-layer': 'lots', paint: { 'line-color': '#12131A', 'line-width': ['case', ['boolean', ['feature-state', 'hover'], false], 1.6, 0] } }, first);
    map.addLayer({ id: 'sel', type: 'line', source: 'lots', 'source-layer': 'lots', filter: ['==', ['get', 'id'], ''], paint: { 'line-color': '#12131A', 'line-width': 3 } }, first);
    map.addLayer({ id: 'rings-q', type: 'line', source: 'rings', filter: ['==', ['get', 'band'], 'quarter'], paint: { 'line-color': '#3259E8', 'line-opacity': .75, 'line-width': 1.5, 'line-dasharray': [3, 2] } });
    if (cfg.half) map.addLayer({ id: 'rings-h', type: 'line', source: 'rings', filter: ['==', ['get', 'band'], 'half'], paint: { 'line-color': '#3259E8', 'line-opacity': .6, 'line-width': 1.3, 'line-dasharray': [1, 2] } });
    map.addLayer({ id: 'stops-c', type: 'circle', source: 'stops', paint: { 'circle-radius': ['interpolate', ['linear'], ['zoom'], 10, 3, 15, 6], 'circle-color': '#fff', 'circle-stroke-color': '#3259E8', 'circle-stroke-width': 2.5 } });
    if (!fell) map.addLayer({ id: 'stops-t', type: 'symbol', source: 'stops', minzoom: 13, layout: { 'text-field': ['get', 'name'], 'text-font': ['Noto Sans Bold'], 'text-size': 12.5, 'text-offset': [0, 1.1], 'text-anchor': 'top', 'text-max-width': 10 },
      paint: { 'text-color': '#12131A', 'text-halo-color': '#fff', 'text-halo-width': 2 } });
    styleMap(); afterLoad(); $('#zoomhint').hidden = map.getZoom() >= 12;
  });
  let hov = null; const tip = new Popup({ closeButton: false, closeOnClick: false, offset: 10, maxWidth: '260px' });
  const LYR = ['lots-f', 'lots-dim', 'lots-x'];
  map.on('mousemove', e => {
    const f = map.queryRenderedFeatures(e.point, { layers: LYR })[0];
    if (hov !== null) map.setFeatureState({ source: 'lots', sourceLayer: 'lots', id: hov }, { hover: false });
    hov = f ? f.id : null; map.getCanvas().style.cursor = f ? 'pointer' : '';
    if (!f) { tip.remove(); return; }
    map.setFeatureState({ source: 'lots', sourceLayer: 'lots', id: hov }, { hover: true });
    const i = idx.get(String(f.properties.id));
    const html = i === undefined ? 'Lot in a neighbouring city' : !C.el[i] ? `<b>${esc(nameOf(i))}</b><br>Public land, not counted` : `<b>${esc(nameOf(i))}</b><br>SB 79: <b>${fmt(homesAt(i))}</b> homes · today ${C.ex[i]}`;
    tip.setLngLat(e.lngLat).setHTML(html).addTo(map);
  });
  map.on('mouseout', () => tip.remove());
  map.on('click', e => {
    const f = map.queryRenderedFeatures(e.point, { layers: LYR })[0]; if (!f) return;
    const i = idx.get(String(f.properties.id));
    if (i === undefined) { showOther(); return; }
    select(i, { fly: false });
  });
  map.on('zoomend', () => { $('#zoomhint').hidden = map.getZoom() >= 12; });
}
function showOther() {
  tab('lot');
  $('#lotx').innerHTML = `<p class="empty"><b>This lot is in a neighbouring city.</b> Open the <a href="${BASE}cities/">cities list</a> to see it on that city's page.</p>`;
}

// ---------- explainer ----------
function explain(i) {
  const id = C.id[i], h = H[i], dn = DN[i], fr = FR[i], a = C.a[i], ex = C.ex[i], di = C.di[i], yb = C.yb[i];
  const n = homesAt(i), byD = a / 43560 * dn, byF = a * fr * .85 / S.home, lo = localAt(i), stop = D.stops[C.st[i]], use = D.uses[C.u[i]];
  const storeys = Math.max(1, Math.floor(h / 10.5));
  const ring = di <= 200 ? 'right next to an entrance (within 200 ft), which adds a bonus' : di <= 1320 ? 'inside the quarter-mile ring' : 'inside the half-mile ring';
  let head, items = [];
  if (!C.el[i]) head = `<div class="headline out"><b>Not counted</b>This lot is used for ${esc(use.toLowerCase())} purposes, like government offices, parks or schools. Densable leaves these out because SB 79 projects rarely happen there.</div>`;
  else if (!n) head = `<div class="headline out"><b>Too small on its own</b>SB 79 projects need at least 5 homes. About ${Math.floor(Math.min(byD, byF))} fit here, so it would have to be combined with a neighbouring lot.</div>`;
  else head = `<div class="headline"><b>Up to ${fmt(n)} homes</b>SB 79 requires ${esc(cfg.name)} to allow at least this many homes here. ${ex ? `There ${ex === 1 ? 'is 1 home' : `are ${fmt(ex)} homes`} today.` : 'No one lives here today.'}</div>`;
  items.push(['◎', `It's ${fmt(di)} ft from <b>${esc(stop)}</b>, a ${TIER[C.t[i]]}. That puts it ${ring}.`]);
  items.push(['↑', `Buildings up to <b>${h} ft</b>, roughly ${storeys} storeys, must be allowed.`]);
  items.push(['▦', S.far ? `With a floor area of ${fr}× the ${fmt(a)} sq ft lot and ${S.home} sq ft homes, about <b>${fmt(byF)}</b> homes fit.`
    : `At ${dn} homes per acre, the ${fmt(a)} sq ft lot fits ${fmt(byD)} homes. At a floor area of ${fr}× the lot with ${S.home} sq ft homes, it fits ${fmt(byF)}. Densable counts the smaller number.`]);
  items.push(['⌂', ex ? `${fmt(ex)} home${ex === 1 ? '' : 's'} stand${ex === 1 ? 's' : ''} here now${yb ? `, in a building from ${yb}` : ''}.${n ? ` SB 79 allows ${n >= ex * 2 && ex ? `${(n / ex).toFixed(1)}×` : 'more than'} that.` : ''}` : `No homes stand here now${yb ? ` (building from ${yb}, ${esc(use.toLowerCase())})` : ''}.`]);
  if (cfg.local) {
    if (lo === null) items.push(['≠', `The city's zoning for this lot (${esc(D.zones[C.z[i]] || 'no zone')}) isn't encoded yet.`]);
    else { const ok = C.ld[i] >= .5 * dn; items.push(['≠', `${esc(cfg.name)}'s current zoning (${esc(D.zones[C.z[i]])}) allows about <b>${fmt(lo)}</b> homes, ${n ? Math.round(lo / n * 100) + '% of' : 'compared with'} SB 79's minimum. It ${ok ? '<b>passes</b>' : '<b>does not pass</b>'} the half-density test a city needs to delay SB 79 here.`]); }
  }
  if (likely(i) && C.el[i]) items.push(['↻', 'Signs it could be rebuilt: the building is older than 2000, worth less than the land, and holds 2 homes or fewer.']);
  items.push(['i', 'SB 79 doesn\'t force anyone to build. Owners decide. Projects of 11 or more homes must include some affordable homes, and SB 79 can\'t be used to tear down rent-controlled homes that tenants lived in during the past seven years.']);
  const url = shareUrl(id);
  $('#lotx').innerHTML = `<div class="ad" tabindex="-1" id="lot-h">${esc(nameOf(i))}</div><div class="sub">${esc(use)} · Assessor ID ${esc(id)}</div>${head}
  <ul>${items.map(([k, t]) => `<li><i aria-hidden="true">${k}</i><span>${t}</span></li>`).join('')}</ul>
  <div class="acts"><button class="btn-s pri" type="button" id="b-share">Copy link to this lot</button><button class="btn-s" type="button" id="b-cite">Copy citation</button><button class="btn-s" type="button" id="b-zoom">Zoom to lot</button></div>
  <details><summary>The numbers behind this</summary><dl><dt>Lot size</dt><dd>${fmt(a)} sq ft</dd><dt>Distance to entrance</dt><dd>${fmt(di)} ft</dd><dt>SB 79 height</dt><dd>${h} ft</dd><dt>SB 79 homes per acre</dt><dd>${dn}</dd><dt>SB 79 floor area ratio</dt><dd>${fr}</dd>
  <dt>Homes today</dt><dd>${ex}</dd><dt>Year built</dt><dd>${yb || '—'}</dd><dt>Land value (roll)</dt><dd>$${fmt(C.lv[i] * 1000)}</dd><dt>Building value (roll)</dt><dd>$${fmt(C.iv[i] * 1000)}</dd>${lo !== null ? `<dt>City homes per acre</dt><dd>${C.ld[i]}</dd>` : ''}</dl></details>`;
  $('#b-share').onclick = () => copy(url, 'Link copied');
  $('#b-cite').onclick = () => copy(`Densable analysis of SB 79 (${new Date().toLocaleDateString('en-US', { month: 'short', year: 'numeric' })}): ${nameOf(i)}, ${cfg.name}. SB 79 requires the city to allow about ${fmt(n)} homes on this ${fmt(a)} sq ft lot, ${fmt(di)} ft from ${stop}; ${ex} today. ${url}`, 'Citation copied');
  $('#b-zoom').onclick = () => fly(i);
}
const shareUrl = id => { const u = new URL(location.href); u.search = '?lot=' + id; u.hash = ''; return u.href; };
async function copy(text, msg) {
  try { await navigator.clipboard.writeText(text); toast(msg); } catch { prompt('Copy this:', text); }
}
function toast(m) { const t = $('#toast'); t.textContent = m; t.classList.add('on'); clearTimeout(t._h); t._h = setTimeout(() => t.classList.remove('on'), 2200); }
function fly(i) { const o = { center: [C.lon[i], C.lat[i]], zoom: Math.max(map.getZoom(), 17) }; reduce ? map.jumpTo(o) : map.flyTo({ ...o, speed: 1.6 }); }
function select(i, { fly: doFly = true, focus = false } = {}) {
  sel = i; tab('lot');
  if (map.getLayer('sel')) map.setFilter('sel', ['==', ['get', 'id'], String(C.id[i])]);
  explain(i);
  const u = new URL(location.href); u.searchParams.set('lot', C.id[i]); u.searchParams.delete('at'); u.searchParams.delete('station'); history.replaceState(null, '', u);
  if (doFly) fly(i);
  if (focus) $('#lot-h')?.focus();
  if (innerWidth < 1100 && focus) $('#p-lot').scrollIntoView({ block: 'start', behavior: reduce ? 'auto' : 'smooth' });
}

// ---------- totals and list ----------
let rows = [];
function render() {
  let n = 0, sb = 0, ex = 0, lo = 0; rows = [];
  for (let i = 0; i < N; i++) if (pass(i)) { n++; const h = homesAt(i); sb += h; ex += C.ex[i]; if (cfg.local) lo += localAt(i) || 0; rows.push(i); }
  $('#tot').innerHTML = `<b>${fmt(n)}</b> lots · <b>${fmt(sb)}</b> homes SB 79 allows · <b>${fmt(ex)}</b> today${cfg.local ? ` · <b>${fmt(lo)}</b> city zoning` : ''}`;
  const k = [F.uses.size < cfg.uses.length, F.lot, F.ex >= 0, F.yb, F.ring < 2640, F.lk].filter(Boolean).length;
  $('#fcount').textContent = k ? `(${k})` : '';
  page = 0; renderList(); styleMap();
  if (sel >= 0) explain(sel);
}
const keyOf = { s: i => homesAt(i), g: i => homesAt(i) - C.ex[i], a: i => C.a[i], ex: i => C.ex[i] };
function renderList() {
  if (!C) return;
  const f = keyOf[sortK]; const v = new Float64Array(N); for (const i of rows) v[i] = f(i);
  rows.sort((x, y) => sortD * (v[x] - v[y]));
  const P = 20, pages = Math.max(1, Math.ceil(rows.length / P)); page = Math.min(page, pages - 1);
  $('#rows').innerHTML = rows.slice(page * P, page * P + P).map(i => `<tr><td><button type="button" data-i="${i}">${esc(nameOf(i))}</button></td><td>${esc(D.uses[C.u[i]])}</td><td>${fmt(C.a[i])}</td><td>${C.ex[i]}</td><td>${fmt(homesAt(i))}</td><td>${(homesAt(i) - C.ex[i]) > 0 ? '+' : ''}${fmt(homesAt(i) - C.ex[i])}</td></tr>`).join('')
    || '<tr><td colspan="6" style="text-align:left">No lots match these filters.</td></tr>';
  $('#pg-info').textContent = rows.length ? `${fmt(page * P + 1)}–${fmt(Math.min(rows.length, page * P + P))} of ${fmt(rows.length)} lots` : '0 lots';
  $('#pg-prev').disabled = page === 0; $('#pg-next').disabled = page >= pages - 1;
}

// ---------- controls ----------
function tab(name) {
  for (const [t, p] of [['t-lot', 'p-lot'], ['t-flt', 'p-flt'], ['t-view', 'p-view']]) {
    const on = t === 't-' + name; $('#' + t).setAttribute('aria-selected', on); $('#' + t).tabIndex = on ? 0 : -1; $('#' + p).hidden = !on;
  }
}
function controls() {
  const tabs = ['lot', 'flt', 'view'];
  tabs.forEach((t, k) => { const b = $('#t-' + t); b.onclick = () => tab(t); b.onkeydown = e => { const d = e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : 0; if (d) { const nt = tabs[(k + d + 3) % 3]; tab(nt); $('#t-' + nt).focus(); } }; });
  $('#f-use').innerHTML = cfg.uses.map((u, k) => `<label><input type="checkbox" value="${esc(u)}" checked>${esc(u)}</label>`).join('');
  $('#f-use').addEventListener('change', e => { e.target.checked ? F.uses.add(e.target.value) : F.uses.delete(e.target.value); render(); });
  for (const [id, key] of [['#f-lot', 'lot'], ['#f-ex', 'ex'], ['#f-yb', 'yb'], ['#f-ring', 'ring']]) $(id).addEventListener('change', e => { F[key] = +e.target.value; render(); });
  $('#f-lk').addEventListener('change', e => { F.lk = e.target.checked; render(); });
  $('#f-reset').onclick = () => { F.uses = new Set(cfg.uses); F.lot = 0; F.ex = -1; F.yb = 0; F.ring = 2640; F.lk = false;
    document.querySelectorAll('#f-use input').forEach(x => x.checked = true); $('#f-lot').value = 0; $('#f-ex').value = -1; $('#f-yb').value = 0; $('#f-ring').value = 2640; $('#f-lk').checked = false; render(); };
  document.querySelectorAll('#v-mode button').forEach(b => b.onclick = () => { document.querySelectorAll('#v-mode button').forEach(x => x.setAttribute('aria-pressed', x === b)); S.mode = b.dataset.m; styleMap(); });
  $('#v-home').addEventListener('input', e => { S.home = +e.target.value; $('#o-vhome').textContent = S.home + ' sq ft'; clearTimeout(S._t); S._t = setTimeout(render, 60); });
  $('#v-far').addEventListener('change', e => { S.far = e.target.checked; render(); });
  $('#v-rings').addEventListener('change', e => { S.rings = e.target.checked; styleMap(); });
  $('#rows').addEventListener('click', e => { const b = e.target.closest('button[data-i]'); if (b) { select(+b.dataset.i, { fly: true, focus: true }); $('#app').scrollIntoView({ behavior: reduce ? 'auto' : 'smooth' }); } });
  document.querySelectorAll('table.lots th button').forEach(b => b.onclick = () => { sortD = sortK === b.dataset.k ? -sortD : -1; sortK = b.dataset.k;
    document.querySelectorAll('table.lots th').forEach(th => th.removeAttribute('aria-sort')); b.parentElement.setAttribute('aria-sort', sortD < 0 ? 'descending' : 'ascending'); page = 0; renderList(); });
  $('#pg-prev').onclick = () => { page--; renderList(); }; $('#pg-next').onclick = () => { page++; renderList(); };
  // search inside this city
  const provider = {
    async find(q) {
      const ql = q.trim().toLowerCase(), out = [];
      for (const [k, s] of D.stops.entries()) if (s.toLowerCase().includes(ql)) out.push({ label: s, sub: 'Station', pick: () => goStation(s) });
      if (AN && /[a-z]/i.test(q)) for (const [, i] of matchAddr(AN, q)) out.unshift({ label: A[i], sub: D.uses[C.u[i]], pick: () => select(i, { fly: true, focus: true }) });
      if (/^\d{10}$/.test(q.trim()) && idx.has(q.trim())) { const i = idx.get(q.trim()); out.unshift({ label: nameOf(i), sub: 'Assessor ID', pick: () => select(i, { fly: true, focus: true }) }); }
      return out.slice(0, 8);
    },
    async place(q) { const g = await geocode(q + (/los angeles|, ca/i.test(q) ? '' : ', ' + cfg.name)); if (!g) return { note: `No match for “${esc(q)}”.` }; return { label: g.label || q, sub: 'Place', pick: () => goPoint(g.lon, g.lat) }; }
  };
  initSearch($('#q-city').closest('[data-search]'), { provider, base: BASE });
}
function goStation(name) {
  const k = D.stops.indexOf(name); let x = 0, y = 0, n = 0;
  for (let i = 0; i < N; i++) if (C.st[i] === k && C.di[i] < 600) { x += C.lon[i]; y += C.lat[i]; n++; }
  if (!n) for (let i = 0; i < N; i++) if (C.st[i] === k) { x += C.lon[i]; y += C.lat[i]; n++; }
  if (n) { const o = { center: [x / n, y / n], zoom: 15.5 }; reduce ? map.jumpTo(o) : map.flyTo(o); }
}
function goPoint(lon, lat) {
  marker?.remove(); marker = new Marker({ color: '#12131A' }).setLngLat([lon, lat]).addTo(map);
  const o = { center: [lon, lat], zoom: 17.5 }; reduce ? map.jumpTo(o) : map.flyTo(o);
  map.once('idle', () => { const p = map.project([lon, lat]); const f = map.queryRenderedFeatures([[p.x - 3, p.y - 3], [p.x + 3, p.y + 3]], { layers: ['lots-f', 'lots-dim', 'lots-x'] })[0];
    const i = f && idx.get(String(f.properties.id)); if (i !== undefined) select(i, { fly: false }); else { tab('lot'); $('#lotx').innerHTML = '<p class="empty"><b>No SB 79 lot at this spot.</b> It may be outside the station rings, public land, or a street. Lots in colour are inside the rings.</p>'; } });
}
function afterLoad() {
  const q = new URLSearchParams(location.search);
  if (q.get('lot') && idx.has(q.get('lot'))) { select(idx.get(q.get('lot')), { fly: !HASH0.includes('view=') }); $('#app').scrollIntoView({ block: 'start' }); }
  else if (q.get('station')) goStation(q.get('station'));
  else if (q.get('at')) { const [lon, lat] = q.get('at').split(',').map(Number); if (isFinite(lon) && isFinite(lat)) goPoint(lon, lat); }
}

(async () => {
  controls(); legend();
  await load(); render();
  initMap();
})();

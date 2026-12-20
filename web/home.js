// Densable landing page: search, the ring explainer, the lot calculator, the before/after street.
import { initSearch } from './search.js';
const $ = s => document.querySelector(s);
const fmt = n => Math.round(n).toLocaleString('en-US');
const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
document.querySelectorAll('[data-search]').forEach(el => initSearch(el, { base: './' }));

// count-up stats
if (!reduce) {
  const io = new IntersectionObserver(es => es.forEach(e => {
    if (!e.isIntersecting) return; io.unobserve(e.target);
    const el = e.target, end = +el.dataset.count, t0 = performance.now();
    const step = t => { const k = Math.min(1, (t - t0) / 900); el.textContent = fmt(end * (1 - Math.pow(1 - k, 3))); if (k < 1) requestAnimationFrame(step); };
    requestAnimationFrame(step);
  }));
  document.querySelectorAll('[data-count]').forEach(el => io.observe(el));
}

// ---------- 1 · ring explainer ----------
const STD = { '1,0': [75, 120, 3.5], '1,1': [65, 100, 3.0], '2,0': [65, 100, 3.0], '2,1': [55, 80, 2.5] };
const R = { tier: 1, big: true, dist: 600 };
const std = () => {
  const d = R.dist; let b;
  if (d <= 1320) b = 0; else if (d <= 2640 && R.big) b = 1; else return null;
  let [h, dn, f] = STD[R.tier + ',' + b]; if (d <= 200) { h += 20; dn += 40; f += 1; } return [h, dn, f];
};
const ringSvg = $('#ringsvg'), bld = $('#bldsvg');
function drawRings() {
  const cx = 200, cy = 118, k = 100 / 2640; // px per foot, half mile = 100 px
  const q = 1320 * k, h = 2640 * k, x = cx + Math.min(R.dist, 3200) * k;
  const s = std();
  ringSvg.innerHTML = `
    ${R.big ? `<circle cx="${cx}" cy="${cy}" r="${h}" fill="#F3F6FF" stroke="#3259E8" stroke-dasharray="2 4" />` : ''}
    <circle cx="${cx}" cy="${cy}" r="${q}" fill="#E3EAFF" stroke="#3259E8" stroke-dasharray="5 4" />
    <circle cx="${cx}" cy="${cy}" r="${200 * k + 2}" fill="#C6D5FF" />
    <circle cx="${cx}" cy="${cy}" r="7" fill="#fff" stroke="#3259E8" stroke-width="3" />
    <text x="${cx}" y="${cy - q - 6}" text-anchor="middle" font-size="12" fill="#454859" font-family="Roboto Mono, monospace">¼ mile</text>
    ${R.big ? `<text x="${cx}" y="${cy - h - 6}" text-anchor="middle" font-size="12" fill="#454859" font-family="Roboto Mono, monospace">½ mile</text>` : ''}
    <rect x="${x - 7}" y="${cy - 7}" width="14" height="14" rx="2" fill="${s ? '#3259E8' : '#A2ABB8'}" stroke="#12131A" stroke-width="1.5" />
    <line x1="${cx}" y1="${cy + 16}" x2="${x}" y2="${cy + 16}" stroke="#12131A" stroke-width="1" />
    <text x="${(cx + x) / 2}" y="${cy + 30}" text-anchor="middle" font-size="12" fill="#12131A" font-family="Roboto Mono, monospace">${fmt(R.dist)} ft</text>`;
  // building vs a two-storey house, scale 0-100 ft
  const base = 215, px = 1.9, H = s ? s[0] : 0;
  const floors = s ? Math.floor(H / 10.5) : 0;
  let win = ''; for (let f = 0; f < floors; f++) win += `<rect x="92" y="${base - (f + 1) * 10.5 * px + 4}" width="76" height="${10.5 * px - 8}" fill="#fff" opacity=".35" />`;
  bld.innerHTML = `<line x1="0" y1="${base}" x2="200" y2="${base}" stroke="#12131A" />
    ${[25, 50, 75, 100].map(v => `<line x1="0" y1="${base - v * px}" x2="200" y2="${base - v * px}" stroke="#E2E5EB" /><text x="0" y="${base - v * px - 3}" font-size="12" fill="#585B6E" font-family="Roboto Mono, monospace">${v} ft</text>`).join('')}
    <rect x="22" y="${base - 25 * px}" width="50" height="${25 * px}" fill="#C3C9D0" /><polygon points="18,${base - 25 * px} 47,${base - 34 * px} 76,${base - 25 * px}" fill="#A2ABB8" />
    ${s ? `<rect x="88" y="${base - H * px}" width="84" height="${H * px}" fill="#3259E8" style="transition:y .3s,height .3s" />${win}` : `<text x="130" y="${base - 20}" text-anchor="middle" font-size="12" fill="#585B6E">no SB 79</text>`}
    <text x="47" y="${base + 0}" dy="-4" text-anchor="middle" font-size="12" fill="#12131A">house</text>`;
  $('#o-dist').textContent = fmt(R.dist) + ' ft';
  $('#o-h').textContent = s ? s[0] + ' ft' : '—'; $('#o-d').textContent = s ? s[1] : '—'; $('#o-f').textContent = s ? s[2] : '—';
  const where = R.dist <= 200 ? 'right next to the entrance, so it gets the 200-foot bonus' : R.dist <= 1320 ? 'inside the quarter-mile ring' : R.dist <= 2640 ? (R.big ? 'inside the half-mile ring' : 'beyond the quarter mile, and smaller cities only get the quarter-mile ring') : 'beyond half a mile';
  $('#o-say').textContent = s ? `A lot ${fmt(R.dist)} feet from the station is ${where}. The city must allow at least ${s[0]} feet, about ${Math.floor(s[0] / 10.5)} storeys.` : `A lot ${fmt(R.dist)} feet away is ${where}, so SB 79 sets no minimum there.`;
}
function seg(sel, fn) { document.querySelectorAll(sel).forEach(b => b.addEventListener('click', () => { b.parentElement.querySelectorAll('button').forEach(x => x.setAttribute('aria-pressed', x === b)); fn(b); })); }
seg('[data-tier]', b => { R.tier = +b.dataset.tier; drawRings(); });
seg('[data-big]', b => { R.big = b.dataset.big === '1'; drawRings(); });
$('#r-dist').addEventListener('input', e => { R.dist = +e.target.value; drawRings(); });
drawRings();

// ---------- 2 · lot calculator ----------
const K = { lot: 7500, home: 800, ring: 0 };
function calc() {
  const [, dn, fr] = K.ring ? [55, 80, 2.5] : [75, 120, 3.5];
  const byD = K.lot / 43560 * dn, byF = K.lot * fr * .85 / K.home, n = Math.min(byD, byF), mx = Math.max(byD, byF, 1);
  const set = (id, v, win) => { const el = $(id); el.querySelector('i').style.width = (v / mx * 100) + '%'; el.querySelector('b').textContent = fmt(v); el.classList.toggle('win', win); };
  set('#b-d', byD, byD <= byF); set('#b-f', byF, byF < byD);
  $('#b-r i').style.width = (1 / mx * 100) + '%';
  $('#o-lot').textContent = fmt(K.lot) + ' sq ft'; $('#o-home').textContent = fmt(K.home) + ' sq ft';
  $('#c-say').innerHTML = n >= 5 ? `This lot counts as <b>${fmt(n)} homes</b> under SB 79, limited by ${byD <= byF ? 'homes per acre' : 'floor area'}. Zoned for one house, it would hold 1.` : `Only ${Math.floor(n)} homes fit. SB 79 projects need at least 5, so this lot counts only if combined with a neighbour.`;
}
$('#c-lot').addEventListener('input', e => { K.lot = +e.target.value; calc(); });
$('#c-home').addEventListener('input', e => { K.home = +e.target.value; calc(); });
seg('[data-ring]', b => { K.ring = +b.dataset.ring; calc(); });
calc();

// ---------- 4 · ranking ----------
const data = JSON.parse($('#homedata').textContent).cities;
let rk = 'g', all = false;
const val = { g: c => c.g, x: c => c.ex >= 100 ? c.sb / c.ex : -1, pa: c => c.sb / Math.max(c.acres, 1) };
const lab = { g: c => '+' + fmt(c.g), x: c => (c.sb / c.ex).toFixed(1) + '×', pa: c => fmt(c.sb / Math.max(c.acres, 1)) + '/acre' };
function rank() {
  const v = val[rk], list = [...data].filter(c => v(c) >= 0).sort((a, b) => v(b) - v(a));
  // one city can dwarf the rest: scale to the runner-up and mark the clipped bar
  const clip = list.length > 1 && v(list[0]) > 2.2 * v(list[1]), mx = (clip ? v(list[1]) * 1.25 : v(list[0])) || 1;
  $('#rank').innerHTML = list.slice(0, all ? list.length : 8).map((c, i) => `<a class="r" href="cities/${c.slug}/"><span class="n">${c.name}</span><i style="width:${Math.min(100, v(c) / mx * 100)}%"${i === 0 && clip ? ' class="clip"' : ''} aria-hidden="true"></i><em>${lab[rk](c)}</em></a>`).join('')
    + (clip ? `<p class="src" style="margin:8px 0 0">${list[0].name}'s bar is cut short so the others stay readable.</p>` : '');
  $('#rankmore').hidden = list.length <= 8; $('#rankmore').textContent = all ? 'Show fewer' : `Show all ${list.length} cities`;
}
if ($('#rank')) {
  seg('#rankby button', b => { rk = b.dataset.k; rank(); });
  $('#rankmore').addEventListener('click', e => { all = !all; e.target.setAttribute('aria-expanded', all); rank(); });
  rank();
}

// ---------- 5 · before / after street ----------
const ba = $('#ba');
if (ba) $('#ba-r').addEventListener('input', e => ba.style.setProperty('--x', e.target.value + '%'));

// ---------- copy buttons ----------
document.querySelectorAll('[data-copy]').forEach(b => b.addEventListener('click', async () => {
  const t = $(b.dataset.copy).textContent.trim();
  try { await navigator.clipboard.writeText(t + ' https://densable.pages.dev/'); const el = $('#toast'); el.textContent = 'Citation copied'; el.classList.add('on'); setTimeout(() => el.classList.remove('on'), 2000); } catch { prompt('Copy this:', t); }
}));

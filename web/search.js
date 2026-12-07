// Densable search: addresses (sharded index), stations, cities, and a place lookup fallback.
const DIRS = new Set(['N', 'S', 'E', 'W', 'NORTH', 'SOUTH', 'EAST', 'WEST']);
export const normAddr = s => (s || '').toUpperCase().replace(/[^A-Z0-9 ]/g, ' ').replace(/\s+/g, ' ').trim();
export function shardKey(a) {
  const t = a.split(' '); let i = /^\d+$/.test(t[0]) ? 1 : 0;
  while (i < t.length - 1 && DIRS.has(t[i])) i++;
  return (t[i] || '').replace(/[^A-Z0-9]/g, '').slice(0, 2).toLowerCase() || '_';
}
const SUFFIX = new Set(['ST', 'AVE', 'AV', 'BLVD', 'DR', 'RD', 'WAY', 'PL', 'CT', 'LN', 'PKWY', 'HWY', 'CIR', 'TER', 'STREET', 'AVENUE', 'BOULEVARD', 'DRIVE', 'ROAD', 'CA', 'CALIFORNIA', 'USA']);
// entries: [normalisedAddress, payload]; returns best payloads
export function matchAddr(entries, q, limit = 6) {
  const t = normAddr(q).split(' ').filter(Boolean); if (!t.length) return [];
  const num = /^\d+$/.test(t[0]) ? t[0] : null;
  const words = t.slice(num ? 1 : 0).filter(w => !DIRS.has(w) && !SUFFIX.has(w) && !/^\d{5}$/.test(w));
  if (!words.length) return [];
  const out = [];
  for (const e of entries) {
    const a = e[0];
    if (num && !(a.startsWith(num + ' '))) continue;
    const et = a.split(' ');
    if (!et.some(x => x.startsWith(words[0]))) continue;
    let sc = 0; for (const w of words) if (et.includes(w)) sc += 2; else if (et.some(x => x.startsWith(w))) sc += 1;
    out.push([sc - a.length / 1000, e]);
  }
  out.sort((x, y) => y[0] - x[0]);
  return out.slice(0, limit).map(x => x[1]);
}
const toFt = (lon1, lat1, lon2, lat2) => { const k = 364000, dx = (lon2 - lon1) * k * Math.cos(lat1 * Math.PI / 180), dy = (lat2 - lat1) * k; return Math.hypot(dx, dy); };
export async function geocode(q) {
  const u = `https://photon.komoot.io/api/?q=${encodeURIComponent(q)}&limit=1&lat=34.05&lon=-118.3&bbox=-118.95,33.70,-117.64,34.82`;
  const r = await fetch(u); if (!r.ok) throw new Error('lookup failed');
  const f = (await r.json()).features?.[0]; if (!f) return null;
  const p = f.properties || {};
  const label = [[p.housenumber, p.street].filter(Boolean).join(' ') || p.name, p.city].filter(Boolean).join(', ');
  return { lon: f.geometry.coordinates[0], lat: f.geometry.coordinates[1], label };
}
const esc = t => String(t).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const title = s => s.toLowerCase().replace(/\b\w/g, c => c.toUpperCase());

// default provider: the whole site
export function globalProvider(base) {
  let idx = null; const shards = {};
  const load = async () => idx ||= await (await fetch(base + 'search/index.json')).json();
  return {
    async find(q) {
      const I = await load(); const ql = q.trim().toLowerCase(); const items = [];
      if (ql.length < 2) return items;
      for (const [slug, name, bounds] of I.cities) if (name.toLowerCase().includes(ql)) items.push({ label: name, sub: 'City', href: `${base}cities/${slug}/`, city: { slug, bounds } });
      const seen = new Set();
      for (const [nm, ci, lon, lat] of I.stations) {
        if (!nm.toLowerCase().includes(ql) || seen.has(nm + ci)) continue; seen.add(nm + ci);
        const [slug, cname] = I.cities[ci];
        items.push({ label: nm, sub: `Station · ${cname}`, href: `${base}cities/${slug}/?at=${lon},${lat}&z=15.5`, at: [lon, lat], z: 15.5 });
        if (items.length > 6) break;
      }
      const a = normAddr(q), addrs = [];
      if (/[A-Z]/.test(a) && a.length >= 4) {
        const k = shardKey(a);
        if (!(k in shards)) { try { const r = await fetch(`${base}search/${k}.json`); shards[k] = r.ok ? await r.json() : []; } catch { shards[k] = []; } }
        for (const [ad, ci, ain, lon, lat] of matchAddr(shards[k], q)) {
          const c = I.cities[ci]; if (!c) continue;
          addrs.push({ label: title(ad), sub: c[1], href: `${base}cities/${c[0]}/?lot=${ain}&at=${lon},${lat}`, lot: ain, at: [lon, lat], z: 17 });
        }
      }
      // a house number means an address; otherwise cities and stations come first
      if (/^\d/.test(q.trim())) items.unshift(...addrs); else items.push(...addrs);
      return items.slice(0, 8);
    },
    async place(q) {
      const I = await load(); const g = await geocode(q);
      if (!g) return { note: `No match for “${q}”. Try a street address with a number, like 5900 Wilshire Blvd.` };
      let best = null;
      for (const [nm, ci, lon, lat] of I.stations) { const d = toFt(g.lon, g.lat, lon, lat); if (!best || d < best[0]) best = [d, nm, ci]; }
      if (!best) return { note: 'No stations loaded.' };
      const [d, nm, ci] = best; const [slug, cname] = I.cities[ci];
      if (d < 3300) return { label: g.label || q, sub: `Near ${nm}, ${cname}`, href: `${base}cities/${slug}/?at=${g.lon.toFixed(5)},${g.lat.toFixed(5)}&pick=1`, at: [g.lon, g.lat], z: 17, pickAt: true };
      return { note: `${esc(g.label || q)} is about ${(d / 5280).toFixed(1)} miles from the nearest SB 79 station Densable covers (${esc(nm)}, ${esc(cname)}). SB 79 probably doesn't apply there.` };
    }
  };
}

export function initSearch(root, opts = {}) {
  const base = opts.base || document.body.dataset.base || './';
  const P = opts.provider || globalProvider(base);
  const input = root.querySelector('input'), list = root.querySelector('.results'), form = root.querySelector('form'), live = root.querySelector('[data-live]');
  let items = [], act = -1, timer = 0, seq = 0;
  const close = () => { list.hidden = true; input.setAttribute('aria-expanded', 'false'); input.removeAttribute('aria-activedescendant'); act = -1; };
  const draw = (note) => {
    list.innerHTML = items.map((it, i) => `<li role="option" id="${list.id}-${i}" aria-selected="${i === act}" data-i="${i}">${esc(it.label)}<small>${esc(it.sub || '')}</small></li>`).join('')
      + (note ? `<li class="note" role="presentation">${note}</li>` : '');
    const open = items.length || note; list.hidden = !open; input.setAttribute('aria-expanded', open ? 'true' : 'false');
    if (act >= 0) input.setAttribute('aria-activedescendant', `${list.id}-${act}`); else input.removeAttribute('aria-activedescendant');
    if (live) live.textContent = items.length ? `${items.length} results` : (note ? note.replace(/<[^>]+>/g, '') : '');
  };
  const pick = async (it) => {
    close();
    if (it.pick) return it.pick();
    if (opts.onPick && opts.onPick(it)) return;
    if (it.href) location.href = it.href;
  };
  const run = async () => {
    const q = input.value.trim(); const my = ++seq;
    if (q.length < 2) { items = []; close(); return; }
    let res = []; try { res = await P.find(q); } catch { res = []; } if (my !== seq) return;
    items = res; act = -1;
    if (q.length >= 6 && /\d/.test(q) && !items.length) items.push({ label: `Look up “${q}” on the map`, sub: 'Place search', place: true });
    draw();
  };
  const place = async (q) => {
    draw('Looking up…');
    try {
      const r = await P.place(q);
      if (r.note) { items = []; draw(r.note); return; }
      items = [r]; act = 0; draw(); if (opts.autoPick !== false) pick(r);
    } catch { items = []; draw('The place lookup is not available right now. Try an address from the list instead.'); }
  };
  input.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(run, 140); });
  input.addEventListener('keydown', e => {
    if (e.key === 'ArrowDown' && items.length) { e.preventDefault(); act = (act + 1) % items.length; draw(); }
    else if (e.key === 'ArrowUp' && items.length) { e.preventDefault(); act = (act - 1 + items.length) % items.length; draw(); }
    else if (e.key === 'Escape') { close(); }
  });
  form.addEventListener('submit', async e => {
    e.preventDefault(); const q = input.value.trim(); if (!q) return;
    clearTimeout(timer);
    if (act < 0) { await run(); }
    const it = items[act >= 0 ? act : 0];
    if (it && !it.place) pick(it); else place(q);
  });
  list.addEventListener('mousedown', e => e.preventDefault());
  list.addEventListener('click', e => { const li = e.target.closest('li[data-i]'); if (!li) return; const it = items[+li.dataset.i]; it.place ? place(input.value.trim()) : pick(it); });
  input.addEventListener('blur', () => setTimeout(close, 150));
  document.querySelectorAll('[data-try]').forEach(b => b.addEventListener('click', () => { input.value = b.dataset.try; input.focus(); run(); }));
  return { input, close };
}

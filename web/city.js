// Densable city lab: recomputes SB 79 capacity in the browser as assumptions change.
(async function () {
  const root = document.getElementById('lab'); if (!root) return;
  const D = await (await fetch(root.dataset.src)).json();
  const $ = s => document.querySelector(s), put = (s, t) => { const e = $(s); if (e) e.textContent = t; }, fmt = n => Math.round(n).toLocaleString('en-US');
  const RAMP = ['#CCDDFF', '#9EBCFF', '#739CFE', '#4E7BFF', '#3259E8', '#213FC0'];
  const DEF = { home: 800, eff: 0.85, rebuild: false, density: true, view: 'gap' };
  const S = Object.assign({}, DEF);
  // --- engine (mirrors upzone/sb79.py) ---
  function sb79(l) {
    const byD = l.a / 43560 * l.dn, byF = l.a * l.fr * S.eff / S.home;
    const n = S.density ? Math.min(byD, byF) : byF;
    return n >= 5 ? n : 0;
  }
  const local = l => l.ld == null ? null : l.a / 43560 * l.ld;
  const likely = l => !S.rebuild || (l.yb == null || l.yb < 2000) && (l.iv == null || l.lv == null || l.iv < l.lv) && l.ex <= 2;
  function compute() {
    let sb = 0, lo = 0, sbSame = 0, n = 0, enc = 0, half = 0, ex = 0, acres = 0;
    for (const l of D.lots) {
      l.on = likely(l); l.s = l.on ? sb79(l) : 0; l.lo = l.on ? local(l) : null;
      if (!l.on) continue;
      n++; sb += l.s; ex += l.ex; acres += l.a / 43560;
      if (l.lo != null) { enc++; lo += l.lo; sbSame += l.s; if (l.ld >= 0.5 * l.dn) half++; }
    }
    return { sb, lo, sbSame, n, enc, half, ex, acres };
  }
  function color(l) {
    if (!l.on) return '#E2E6EB';
    if (S.view === 'zone') return l.lo == null ? '#C3C9D0' : l.ld >= 0.5 * l.dn ? '#A2ABB8' : '#739CFE';
    if (l.lo != null && l.ld >= 0.5 * l.dn) return '#A2ABB8';
    const g = l.s - (l.lo || 0), t = D.local ? [5, 15, 30, 60, 120] : [10, 25, 50, 100, 200];
    let i = 0; while (i < t.length && g >= t[i]) i++;
    return RAMP[i];
  }
  const esc = t => String(t).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const nm = l => l.ad ? esc(l.ad) : 'Parcel ' + String(l.id).replace(/^(\d{4})(\d{3})(\d{3})$/, '$1-$2-$3');
  // --- map ---
  const svg = $('#map'), NS = 'http://www.w3.org/2000/svg';
  const VH = Math.min(D.h, D.w * 0.9), ys = D.stations.map(s => s.y).sort((a, b) => a - b), cy0 = ys.length ? ys[ys.length >> 1] : D.h / 2;
  const VB0 = [0, Math.max(0, Math.min(D.h - VH, cy0 - VH / 2)), D.w, VH];
  svg.setAttribute('viewBox', VB0.join(' '));
  const ctx = document.createElementNS(NS, 'path'); ctx.setAttribute('d', D.ctx); ctx.setAttribute('class', 'ctx'); svg.appendChild(ctx);
  const g = document.createElementNS(NS, 'g'); svg.appendChild(g);
  D.lots.forEach((l, i) => { const p = document.createElementNS(NS, 'path'); p.setAttribute('d', l.d); p.setAttribute('class', 'lot'); p.dataset.i = i; g.appendChild(p); l.el = p; });
  for (const s of D.stations) {
    const c = document.createElementNS(NS, 'circle'); c.setAttribute('cx', s.x); c.setAttribute('cy', s.y); c.setAttribute('r', s.r); c.setAttribute('class', 'ring'); svg.appendChild(c);
    const d = document.createElementNS(NS, 'circle'); d.setAttribute('cx', s.x); d.setAttribute('cy', s.y); d.setAttribute('r', 6); d.setAttribute('class', 'stn'); svg.appendChild(d);
    const t = document.createElementNS(NS, 'text'); t.setAttribute('x', s.x + 11); t.setAttribute('y', s.y - 11); t.textContent = s.name; svg.appendChild(t);
  }
  const tip = $('#tip');
  g.addEventListener('mousemove', e => {
    const l = D.lots[e.target.dataset.i]; if (!l) return;
    tip.innerHTML = `<b>${nm(l)}</b><br>Zone ${l.z} · ${fmt(l.a)} sq ft<br>SB 79: <b>${l.on ? fmt(l.s) : 'filtered out'}</b> · City: <b>${l.lo == null ? 'not encoded' : fmt(l.lo)}</b><br>Homes today: ${l.ex}`;
    tip.style.left = Math.min(e.clientX + 14, innerWidth - 270) + 'px'; tip.style.top = (e.clientY + 14) + 'px'; tip.style.opacity = 1;
  });
  g.addEventListener('mouseleave', () => tip.style.opacity = 0);
  g.addEventListener('click', e => select(+e.target.dataset.i));
  function select(i) {
    const l = D.lots[i]; if (!l) return;
    D.lots.forEach(x => x.el.classList.remove('sel')); l.el.classList.add('sel');
    $('#lot').hidden = false; $('#lot').focus({ preventScroll: true });
    $('#lot').innerHTML = `<span class="label">Selected lot</span><div class="hd">${nm(l)}</div>
      <dl><dt>Zone</dt><dd>${l.z}</dd><dt>Lot size</dt><dd>${fmt(l.a)} sq ft</dd><dt>Nearest entrance</dt><dd>${fmt(l.di)} ft</dd>
      <dt>SB 79 minimum</dt><dd>${l.dn}/acre · FAR ${l.fr}</dd><dt>SB 79 homes</dt><dd>${l.on ? fmt(l.s) : '—'}</dd>
      <dt>City zoning homes</dt><dd>${l.lo == null ? 'not encoded' : fmt(l.lo)}</dd><dt>Homes today</dt><dd>${l.ex}</dd>
      <dt>Built</dt><dd>${l.yb || '—'}</dd><dt>Assessor ID</dt><dd>${l.id}</dd></dl>`;
  }
  // --- render ---
  function render() {
    const r = compute();
    put('#m-sb', fmt(r.sb)); put('#m-lo', fmt(r.lo)); put('#m-ex', fmt(r.ex));
    put('#m-x', (r.sb / Math.max(r.ex, 1)).toFixed(1) + '× the homes there today');
    const pct = r.sbSame ? r.lo / r.sbSame * 100 : 0;
    put('#m-pct', Math.round(pct) + '% of SB 79 on the same lots');
    if (D.ref) put('#m-ref', 'Densable ' + (r.sb >= D.ref ? '+' : '−') + Math.abs(Math.round((r.sb / D.ref - 1) * 100)) + '% vs the city');
    put('#h-sb', fmt(r.sb)); put('#h-lo', fmt(r.lo));
    put('#c-half', `${r.half} of ${r.enc} (${Math.round(r.half / Math.max(r.enc, 1) * 100)}%)`);
    put('#c-share', Math.round(pct) + '%');
    put('#c-lots', `${fmt(r.n)} lots · ${r.acres.toFixed(0)} acres`);
    for (const l of D.lots) l.el.setAttribute('fill', color(l));
    // zones
    const z = {}; for (const l of D.lots) { if (!l.on) continue; const k = z[l.z] = z[l.z] || { s: 0, lo: 0, enc: false }; k.s += l.s; k.ex = (k.ex || 0) + l.ex; if (l.lo != null) { k.lo += l.lo; k.enc = true; } }
    const rows = Object.entries(z).sort((a, b) => b[1].s - a[1].s).slice(0, 9), mx = Math.max(...rows.map(r => r[1].s), 1);
    $('#zones').innerHTML = rows.map(([k, v]) => `<div class="zr"><span class="z">${k}</span><div class="bars"><i style="width:${v.s / mx * 100}%;background:var(--blue)"></i><i style="width:${(D.local ? v.lo : v.ex) / mx * 100}%;background:var(--g1)"></i></div><span class="n">${fmt(v.s)}<em>${D.local ? (v.enc ? fmt(v.lo) : 'n/a') : fmt(v.ex)}</em></span></div>`).join('');
    // top lots
    const top = D.lots.filter(l => l.on).map((l, i) => [l, l.s - (l.lo || 0)]).sort((a, b) => b[1] - a[1]).slice(0, 12);
    $('#lots').innerHTML = top.map(([l, gap]) => `<tr tabindex="0" data-i="${D.lots.indexOf(l)}"><td>${nm(l)}</td><td>${l.z}</td><td>${fmt(l.a)}</td><td>${l.ex}</td><td>${l.lo == null ? '—' : fmt(l.lo)}</td><td>${fmt(l.s)}</td></tr>`).join('');
    put('#v-home', S.home.toLocaleString() + ' sq ft');
  }
  const sel = i => select(i);
  $('#lots').addEventListener('click', e => { const tr = e.target.closest('tr'); if (tr) { select(+tr.dataset.i); focusLot(D.lots[+tr.dataset.i]); svg.scrollIntoView({ block: 'center', behavior: 'smooth' }); } });
  $('#lots').addEventListener('keydown', e => { const tr = e.target.closest('tr'); if (tr && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); tr.click(); } });
  $('#s-home').addEventListener('input', e => { S.home = +e.target.value; render(); });
  $('#s-rebuild').addEventListener('change', e => { S.rebuild = e.target.checked; render(); });
  $('#s-far').addEventListener('change', e => { S.density = !e.target.checked; render(); });
  document.querySelectorAll('.seg button').forEach(b => b.addEventListener('click', () => { document.querySelectorAll('.seg button').forEach(x => { x.classList.toggle('on', x === b); x.setAttribute('aria-pressed', x === b); }); $('#modehint').textContent = b.dataset.hint; S.view = b.dataset.v; $('#legend-gap').hidden = S.view !== 'gap'; $('#legend-zone').hidden = S.view !== 'zone'; render(); }));
  // pan and zoom: wheel / pinch zooms, drag pans
  let vb = VB0.slice(); const setVB = () => svg.setAttribute('viewBox', vb.map(v => v.toFixed(1)).join(' '));
  const zoom = (f, cx, cy) => { const nw = Math.min(D.w, Math.max(D.w / 12, vb[2] * f)), nh = nw * VH / D.w; vb = [cx - (cx - vb[0]) * nw / vb[2], cy - (cy - vb[1]) * nh / vb[3], nw, nh]; clamp(); setVB(); };
  const clamp = () => { vb[0] = Math.max(0, Math.min(D.w - vb[2], vb[0])); vb[1] = Math.max(0, Math.min(D.h - vb[3], vb[1])); };
  const toSvg = (x, y) => { const b = svg.getBoundingClientRect(); return [vb[0] + (x - b.left) / b.width * vb[2], vb[1] + (y - b.top) / b.height * vb[3]]; };
  svg.addEventListener('wheel', e => { if (!(e.ctrlKey || e.metaKey)) return; e.preventDefault(); const [x, y] = toSvg(e.clientX, e.clientY); zoom(e.deltaY > 0 ? 1.15 : 1 / 1.15, x, y); }, { passive: false });
  let drag = null, pinch = null;
  svg.addEventListener('pointerdown', e => { drag = { x: e.clientX, y: e.clientY, vb: vb.slice(), moved: false }; });
  addEventListener('pointermove', e => { if (!drag) return; const b = svg.getBoundingClientRect(), dx = (e.clientX - drag.x) / b.width * vb[2], dy = (e.clientY - drag.y) / b.height * vb[3]; if (Math.abs(e.clientX - drag.x) + Math.abs(e.clientY - drag.y) > 4) drag.moved = true; if (drag.moved && (vb[2] < D.w || vb[3] < D.h)) { vb[0] = drag.vb[0] - dx; vb[1] = drag.vb[1] - dy; clamp(); setVB(); } });
  addEventListener('pointerup', () => setTimeout(() => drag = null, 0));
  svg.addEventListener('click', e => { if (drag && drag.moved) e.stopPropagation(); }, true);
  svg.addEventListener('touchmove', e => { if (e.touches.length !== 2) return; e.preventDefault(); const d = Math.hypot(e.touches[0].clientX - e.touches[1].clientX, e.touches[0].clientY - e.touches[1].clientY); const [x, y] = toSvg((e.touches[0].clientX + e.touches[1].clientX) / 2, (e.touches[0].clientY + e.touches[1].clientY) / 2); if (pinch) zoom(pinch / d, x, y); pinch = d; }, { passive: false });
  svg.addEventListener('touchend', () => pinch = null);
  const zb = document.createElement('div'); zb.className = 'zoombtns'; zb.innerHTML = '<button aria-label="Zoom in">+</button><button aria-label="Zoom out">−</button><button aria-label="Reset map">⟲</button>';
  svg.parentNode.style.position = 'relative'; svg.after(zb);
  const [zi, zo, zr] = zb.querySelectorAll('button');
  zi.onclick = () => zoom(1 / 1.5, vb[0] + vb[2] / 2, vb[1] + vb[3] / 2); zo.onclick = () => zoom(1.5, vb[0] + vb[2] / 2, vb[1] + vb[3] / 2); zr.onclick = () => { vb = VB0.slice(); setVB(); };
  function focusLot(l) { const b = l.el.getBBox(), cx = b.x + b.width / 2, cy = b.y + b.height / 2; if (cx < vb[0] || cx > vb[0] + vb[2] || cy < vb[1] || cy > vb[1] + vb[3]) { vb[0] = cx - vb[2] / 2; vb[1] = cy - vb[3] / 2; clamp(); setVB(); } }
  $('#reset').addEventListener('click', () => { Object.assign(S, DEF); $('#s-home').value = DEF.home; $('#s-rebuild').checked = false; $('#s-far').checked = false; render(); });
  render();
})();

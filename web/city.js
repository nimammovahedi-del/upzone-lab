// Densable city lab: recomputes SB 79 capacity in the browser as assumptions change.
(async function () {
  const root = document.getElementById('lab'); if (!root) return;
  const D = await (await fetch(root.dataset.src)).json();
  const $ = s => document.querySelector(s), fmt = n => Math.round(n).toLocaleString('en-US');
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
    const g = l.s - (l.lo || 0), t = [5, 15, 30, 60, 120];
    let i = 0; while (i < t.length && g >= t[i]) i++;
    return RAMP[i];
  }
  // --- map ---
  const svg = $('#map'), NS = 'http://www.w3.org/2000/svg';
  svg.setAttribute('viewBox', `0 0 ${D.w} ${D.h}`);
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
    tip.innerHTML = `<b>${l.ad || 'Lot ' + l.id}</b><br>Zone ${l.z} · ${fmt(l.a)} sq ft<br>SB 79: <b>${l.on ? fmt(l.s) : 'filtered out'}</b> · City: <b>${l.lo == null ? 'not encoded' : fmt(l.lo)}</b><br>Homes today: ${l.ex}`;
    tip.style.left = Math.min(e.clientX + 14, innerWidth - 270) + 'px'; tip.style.top = (e.clientY + 14) + 'px'; tip.style.opacity = 1;
  });
  g.addEventListener('mouseleave', () => tip.style.opacity = 0);
  g.addEventListener('click', e => select(+e.target.dataset.i));
  function select(i) {
    const l = D.lots[i]; if (!l) return;
    D.lots.forEach(x => x.el.classList.remove('sel')); l.el.classList.add('sel');
    $('#lot').hidden = false; $('#lot').focus({ preventScroll: true });
    $('#lot').innerHTML = `<span class="label">Selected lot</span><div class="hd">${l.ad || 'Lot ' + l.id}</div>
      <dl><dt>Zone</dt><dd>${l.z}</dd><dt>Lot size</dt><dd>${fmt(l.a)} sq ft</dd><dt>Nearest entrance</dt><dd>${fmt(l.di)} ft</dd>
      <dt>SB 79 minimum</dt><dd>${l.dn}/acre · FAR ${l.fr}</dd><dt>SB 79 homes</dt><dd>${l.on ? fmt(l.s) : '—'}</dd>
      <dt>City zoning homes</dt><dd>${l.lo == null ? 'not encoded' : fmt(l.lo)}</dd><dt>Homes today</dt><dd>${l.ex}</dd>
      <dt>Built</dt><dd>${l.yb || '—'}</dd><dt>Assessor ID</dt><dd>${l.id}</dd></dl>`;
  }
  // --- render ---
  function render() {
    const r = compute();
    $('#m-sb').textContent = fmt(r.sb); $('#m-lo').textContent = fmt(r.lo); $('#m-ex').textContent = fmt(r.ex);
    $('#m-x').textContent = (r.sb / Math.max(r.ex, 1)).toFixed(1) + '× the homes there today';
    const pct = r.sbSame ? r.lo / r.sbSame * 100 : 0;
    $('#m-pct').textContent = Math.round(pct) + '% of SB 79 on the same lots';
    $('#m-ref').textContent = 'Densable ' + (r.sb >= D.ref ? '+' : '−') + Math.abs(Math.round((r.sb / D.ref - 1) * 100)) + '% vs the city';
    $('#h-sb').textContent = fmt(r.sb); $('#h-lo').textContent = fmt(r.lo);
    $('#c-half').textContent = `${r.half} of ${r.enc} (${Math.round(r.half / Math.max(r.enc, 1) * 100)}%)`;
    $('#c-share').textContent = Math.round(pct) + '%';
    $('#c-lots').textContent = `${fmt(r.n)} lots · ${r.acres.toFixed(0)} acres`;
    for (const l of D.lots) l.el.setAttribute('fill', color(l));
    // zones
    const z = {}; for (const l of D.lots) { if (!l.on) continue; const k = z[l.z] = z[l.z] || { s: 0, lo: 0, enc: false }; k.s += l.s; if (l.lo != null) { k.lo += l.lo; k.enc = true; } }
    const rows = Object.entries(z).sort((a, b) => b[1].s - a[1].s).slice(0, 9), mx = Math.max(...rows.map(r => r[1].s), 1);
    $('#zones').innerHTML = rows.map(([k, v]) => `<div class="zr"><span class="z">${k}</span><div class="bars"><i style="width:${v.s / mx * 100}%;background:var(--blue)"></i><i style="width:${v.lo / mx * 100}%;background:var(--g1)"></i></div><span class="n">${fmt(v.s)}<em>${v.enc ? fmt(v.lo) : 'n/a'}</em></span></div>`).join('');
    // top lots
    const top = D.lots.filter(l => l.on).map((l, i) => [l, l.s - (l.lo || 0)]).sort((a, b) => b[1] - a[1]).slice(0, 12);
    $('#lots').innerHTML = top.map(([l, gap]) => `<tr tabindex="0" data-i="${D.lots.indexOf(l)}"><td>${l.ad || l.id}</td><td>${l.z}</td><td>${fmt(l.a)}</td><td>${l.ex}</td><td>${l.lo == null ? '—' : fmt(l.lo)}</td><td>${fmt(l.s)}</td></tr>`).join('');
    $('#v-home').textContent = S.home.toLocaleString() + ' sq ft';
  }
  $('#lots').addEventListener('click', e => { const tr = e.target.closest('tr'); if (tr) { select(+tr.dataset.i); D.lots[+tr.dataset.i].el.scrollIntoView({ block: 'center', behavior: 'smooth' }); } });
  $('#lots').addEventListener('keydown', e => { const tr = e.target.closest('tr'); if (tr && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); tr.click(); } });
  $('#s-home').addEventListener('input', e => { S.home = +e.target.value; render(); });
  $('#s-rebuild').addEventListener('change', e => { S.rebuild = e.target.checked; render(); });
  $('#s-far').addEventListener('change', e => { S.density = !e.target.checked; render(); });
  document.querySelectorAll('.seg button').forEach(b => b.addEventListener('click', () => { document.querySelectorAll('.seg button').forEach(x => { x.classList.toggle('on', x === b); x.setAttribute('aria-pressed', x === b); }); $('#modehint').textContent = b.dataset.hint; S.view = b.dataset.v; $('#legend-gap').hidden = S.view !== 'gap'; $('#legend-zone').hidden = S.view !== 'zone'; render(); }));
  $('#reset').addEventListener('click', () => { Object.assign(S, DEF); $('#s-home').value = DEF.home; $('#s-rebuild').checked = false; $('#s-far').checked = false; render(); });
  render();
})();

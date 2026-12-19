// Screenshot and accessibility-check the live Densable site with the real street map.
const { chromium } = require('playwright'); const fs = require('fs');
const axe = fs.readFileSync(require.resolve('axe-core/axe.min.js'), 'utf8');
const SITE = process.env.SITE || 'https://densable.pages.dev';
const PAGES = [['/', 'home', 1440], ['/cities/', 'cities', 1440], ['/cities/los-angeles/?lot=2242001024', 'la-lot', 1440], ['/map/', 'map', 1440], ['/cities/los-angeles/?at=-118.37620,34.06280&z=16&v=3both', 'la-3d', 1440],
  ['/cities/beverly-hills/', 'bh', 1440], ['/cities/long-beach/', 'lb-phone', 390], ['/', 'home-phone', 390], ['/method/', 'method', 1440], ['/cities/san-francisco/', 'sf', 1440], ['/stations/', 'stations', 1440], ['/stations/san-francisco-glen-park/', 'station-page', 1440], ['/cities/san-francisco/', 'sf-phone', 390], ['/map/', 'map-phone', 390], ['/cities/san-diego/', 'sd', 1440], ['/cities/san-diego/?at=-117.16110,32.71570&z=16&v=3both', 'sd-3d', 1440], ['/cities/san-francisco/?at=-122.41940,37.77490&z=16&v=3both', 'sf-3d', 1440], ['/status/', 'status', 1440], ['/status/', 'status-phone', 390], ['/cities/oakland/', 'oakland', 1440], ['/cities/san-jose/', 'sj-phone', 390], ['/embed/los-angeles/', 'embed', 700], ['/cities/sacramento/', 'sacramento', 1440]];
(async () => {
  fs.mkdirSync('shots', { recursive: true });
  const b = await chromium.launch({ args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader'] }); const report = [];
  for (const [path, name, w] of PAGES) {
    const phone = w < 600; const p = await b.newPage({ viewport: { width: w, height: 900 }, deviceScaleFactor: 1, hasTouch: phone, isMobile: phone }); const errs = [];
    p.on('pageerror', e => errs.push(e.message)); p.on('console', m => { if (m.type() === 'error') errs.push(m.text().slice(0, 200)); });
    const t0 = Date.now(); await p.goto(SITE + path, { waitUntil: 'networkidle', timeout: 90000 }).catch(e => errs.push('goto ' + e.message));
    const ready = Date.now() - t0;
    for (let y = 0; y < 9000; y += 700) { await p.evaluate(v => scrollTo(0, v), y); await p.waitForTimeout(150); }
    await p.evaluate(() => scrollTo(0, 0)); await p.waitForTimeout(path.includes('cities/') && path.length > 9 ? 5000 : 800);
    await p.screenshot({ path: `shots/${name}.png`, fullPage: true });
    if (path.includes('cities/') && path.length > 9) await p.screenshot({ path: `shots/${name}-top.png` });
    await p.addScriptTag({ content: axe });
    const v = await p.evaluate(async () => (await axe.run(document, { runOnly: ['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa'] })).violations.map(x => `${x.impact} ${x.id} (${x.nodes.length}) ${x.nodes.slice(0, 2).map(n => n.target.join(' ')).join(' ; ')}`));
    const tot = await p.$eval('#tot', e => e.textContent).catch(() => '');
    // design checks (from the Dec 2026 design review): no sideways scroll, text >= 12px, 44px tap targets on phones
    const design = await p.evaluate(phone => {
      const vis = e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e); return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none' && !e.closest('.sr,.maplibregl-ctrl-attrib,[hidden]'); };
      const lab = e => (e.tagName + (e.id ? '#' + e.id : '') + ' ' + (e.textContent || e.getAttribute('aria-label') || '').trim().slice(0, 24)).trim();
      const overflow = document.documentElement.scrollWidth - innerWidth;
      const small = [...document.querySelectorAll('body *')].filter(e => vis(e) && [...e.childNodes].some(n => n.nodeType === 3 && n.textContent.trim()) && parseFloat(getComputedStyle(e).fontSize) < 12).map(lab);
      const taps = phone ? [...document.querySelectorAll('a,button,input,select,summary,[role=button]')].filter(e => vis(e) && !e.closest('p,li.dl,td,.fnote,.crumbs')).filter(e => { const r = e.getBoundingClientRect(); return r.height < 44 || r.width < 44; }).map(lab) : [];
      return { overflow_px: Math.max(0, overflow), small_text: small.length, small_text_eg: [...new Set(small)].slice(0, 6), small_taps: taps.length, small_taps_eg: taps.slice(0, 6) };
    }, phone);
    report.push({ path, name, ready_ms: ready, errors: errs, axe: v, totals: tot, design });
  }
  fs.writeFileSync('shots/report.json', JSON.stringify(report, null, 1)); console.log(JSON.stringify(report, null, 1)); await b.close();
})();

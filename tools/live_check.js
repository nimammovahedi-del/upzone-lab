// Screenshot and accessibility-check the live Densable site with the real street map.
const { chromium } = require('playwright'); const fs = require('fs');
const axe = fs.readFileSync(require.resolve('axe-core/axe.min.js'), 'utf8');
const SITE = process.env.SITE || 'https://densable.pages.dev';
const PAGES = [['/', 'home', 1440], ['/cities/', 'cities', 1440], ['/cities/los-angeles/?lot=2242001024', 'la-lot', 1440], ['/map/', 'map', 1440], ['/cities/los-angeles/?at=-118.37620,34.06280&z=16&v=3both', 'la-3d', 1440],
  ['/cities/beverly-hills/', 'bh', 1440], ['/cities/long-beach/', 'lb-phone', 390], ['/', 'home-phone', 390], ['/method/', 'method', 1440], ['/cities/san-francisco/', 'sf', 1440], ['/stations/', 'stations', 1440], ['/stations/san-francisco-glen-park/', 'station-page', 1440], ['/cities/san-francisco/', 'sf-phone', 390], ['/map/', 'map-phone', 390], ['/cities/san-diego/', 'sd', 1440], ['/cities/san-diego/?at=-117.16110,32.71570&z=16&v=3both', 'sd-3d', 1440], ['/cities/san-francisco/?at=-122.41940,37.77490&z=16&v=3both', 'sf-3d', 1440]];
(async () => {
  fs.mkdirSync('shots', { recursive: true });
  const b = await chromium.launch({ args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader'] }); const report = [];
  for (const [path, name, w] of PAGES) {
    const p = await b.newPage({ viewport: { width: w, height: 900 }, deviceScaleFactor: 1 }); const errs = [];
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
    report.push({ path, name, ready_ms: ready, errors: errs, axe: v, totals: tot });
  }
  fs.writeFileSync('shots/report.json', JSON.stringify(report, null, 1)); console.log(JSON.stringify(report, null, 1)); await b.close();
})();

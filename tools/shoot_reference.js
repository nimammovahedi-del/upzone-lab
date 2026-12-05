// Screenshot a design reference site and its sub pages (runs in GitHub Actions).
const { chromium } = require('playwright');
const fs = require('fs');
const START = process.env.START_URL || 'https://123d.one/charts';
const OUT = 'ref';
fs.mkdirSync(OUT, { recursive: true });
(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1 });
  const page = await ctx.newPage();
  const settle = async () => {
    await page.waitForLoadState('networkidle', { timeout: 60000 }).catch(() => {});
    await page.waitForTimeout(12000);              // the site animates in slowly
    for (let y = 0; y < 20; y++) { await page.mouse.wheel(0, 900); await page.waitForTimeout(700); }
    await page.evaluate(() => window.scrollTo(0, 0)); await page.waitForTimeout(3000);
  };
  await page.goto(START, { waitUntil: 'domcontentloaded', timeout: 90000 });
  await settle();
  const origin = new URL(START).origin;
  let links = await page.$$eval('a[href]', as => as.map(a => a.href));
  links = [...new Set(links.filter(h => h.startsWith(origin)).map(h => h.split('#')[0]))];
  const pages = [START, ...links.filter(l => l !== START)].slice(0, 40);
  const index = [];
  for (const [i, url] of pages.entries()) {
    try {
      if (i > 0) { await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 90000 }); await settle(); }
      const name = String(i).padStart(2, '0') + '-' + (new URL(url).pathname.replace(/[^a-z0-9]+/gi, '-').replace(/^-|-$/g, '') || 'home');
      await page.screenshot({ path: `${OUT}/${name}-top.png` });
      await page.screenshot({ path: `${OUT}/${name}-full.png`, fullPage: true });
      const info = await page.evaluate(() => {
        const cs = getComputedStyle(document.body);
        const fonts = new Set([...document.querySelectorAll('h1,h2,h3,p,a,span,div')].slice(0, 400).map(e => getComputedStyle(e).fontFamily));
        const colors = new Set([...document.querySelectorAll('*')].slice(0, 1500).flatMap(e => { const s = getComputedStyle(e); return [s.color, s.backgroundColor]; }));
        return { title: document.title, bg: cs.backgroundColor, fonts: [...fonts].slice(0, 10), colors: [...colors].slice(0, 40),
                 headings: [...document.querySelectorAll('h1,h2,h3')].slice(0, 20).map(h => h.innerText.trim().slice(0, 80)),
                 svgs: document.querySelectorAll('svg').length, canvases: document.querySelectorAll('canvas').length };
      });
      index.push({ url, name, ...info });
    } catch (e) { index.push({ url, error: String(e).slice(0, 200) }); }
  }
  // phone view of the start page
  const phone = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true });
  const pp = await phone.newPage();
  await pp.goto(START, { waitUntil: 'domcontentloaded', timeout: 90000 });
  await pp.waitForTimeout(15000);
  await pp.screenshot({ path: `${OUT}/zz-phone-start.png`, fullPage: true });
  fs.writeFileSync(`${OUT}/index.json`, JSON.stringify(index, null, 1));
  await browser.close();
})();

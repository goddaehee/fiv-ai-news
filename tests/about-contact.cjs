// Run against a local production build with Playwright available on NODE_PATH.
const { chromium, webkit } = require('playwright');
const assert = require('node:assert/strict');
const base = 'http://127.0.0.1:' + (process.env.PORT || 3000);
(async () => {
  for (const engine of [chromium, webkit]) {
    const browser = await engine.launch();
    try {
      for (const width of [320, 390, 480, 481, 1440]) {
        const page = await browser.newPage({ viewport: { width, height: 850 }, serviceWorkers: 'block' });
        await page.route('**/*', route => {
          const url = new URL(route.request().url());
          return url.origin === base && route.request().method() === 'GET' &&
            (['/about','/'].includes(url.pathname) || url.pathname.startsWith('/_next/static/'))
            ? route.continue() : route.abort();
        });
        await page.goto(base + '/about');
        const box = page.locator('dl.meta-box');
        assert.equal(await box.locator('dt').count(), 4);
        assert.equal(await box.locator('dd').count(), 4);
        const fits = await box.evaluate(el => {
          const bounds = el.getBoundingClientRect();
          return document.documentElement.scrollWidth === innerWidth && [...el.children].every(item => {
            const r = item.getBoundingClientRect();
            return r.left >= bounds.left && r.right <= bounds.right && item.scrollWidth <= item.clientWidth + 1;
          });
        });
        assert.ok(fits, engine.name() + ' contact columns at ' + width);
        const privacy = box.getByRole('link', { name: '개인정보처리방침' });
        assert.equal(await privacy.getAttribute('href'), '/privacy');
        await privacy.focus();
        assert.ok(await privacy.evaluate(el => el === document.activeElement));
        await page.goto(base + '/');
        assert.ok(await page.locator('h1').first().isVisible());
        assert.ok(await page.evaluate(() => document.documentElement.scrollWidth === innerWidth));
        await page.close();
      }
    } finally { await browser.close(); }
  }
})().catch(err => { console.error(err); process.exitCode = 1; });

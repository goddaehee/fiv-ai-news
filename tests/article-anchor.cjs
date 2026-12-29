// Run against a local production build, with Playwright on NODE_PATH.
const { chromium, webkit } = require('playwright');
const assert = require('node:assert/strict');
const base = 'http://127.0.0.1:' + (process.env.PORT || 3000);
const path = '/news/2026-12-27';
(async () => {
  for (const engine of [chromium, webkit]) {
    const browser = await engine.launch();
    try {
      for (const width of [320, 1440]) {
        const page = await browser.newPage({ viewport: { width, height: 800 }, serviceWorkers: 'block' });
        const pageErrors = [];
        page.on("pageerror", e => pageErrors.push(e.message));
        await page.route('**/*', r => new URL(r.request().url()).origin === base && r.request().method() === 'GET' ? r.continue() : r.abort());
        const check = async hash => {
          await page.waitForFunction(hash => window.location.hash === hash, hash);
          await page.waitForTimeout(750); // check settled geometry, not an intermediate animation frame
          const visible = await page.evaluate(hash => {
            const h = document.getElementById(decodeURIComponent(hash.slice(1))).querySelector('h2');
            const b = h.getBoundingClientRect(), end = document.querySelector('.topbar').getBoundingClientRect().bottom;
            return b.top >= end && b.bottom <= innerHeight && h.contains(document.elementFromPoint(b.x + b.width/2, b.y + b.height/2));
          }, hash);
          assert.ok(visible, engine.name() + '/' + width + ' obscured: ' + hash);
          assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), 'horizontal overflow: ' + hash);
        };
        await page.goto(base + path);
        assert.equal(new URL(page.url()).hash, '');
        const link = page.locator('.issue-toc a[href^="#sec-"]').first();
        const hash = await link.getAttribute('href');
        if (width === 320) await page.locator('.issue-toc-toggle').click();
        await link.click();
        await check(hash);
        // Repeated activation should still work when the fragment is unchanged.
        await page.evaluate(() => window.scrollTo({ top: 0, behavior: 'instant' }));
        await page.waitForTimeout(350);
        if (width === 320) await page.locator('.issue-toc-toggle').click();
        await link.click();
        await check(hash);
        // User scrolling after navigation must not be pulled back to the anchor.
        const before = await page.evaluate(() => scrollY);
        await page.keyboard.press("PageDown");
        await page.waitForFunction(y => scrollY > y + 100, before);
        await page.waitForTimeout(750);
        assert.ok(await page.evaluate(y => scrollY > y + 100, before), 'manual scroll snapped back');
        await page.goto(base + path + '#brief');
        await check('#brief');
        await page.locator('.brief-jump').click();
        await check(hash);
        await page.goBack(); await check('#brief');
        await page.goForward(); await check(hash);
        await page.goto('about:blank'); await page.goto(base + path + hash); await check(hash);
        await page.goto('about:blank'); await page.goto(base + path + '#%ZZ');
        assert.equal(new URL(page.url()).hash, '#%ZZ');
        await page.waitForTimeout(750);
        assert.equal(await page.locator('.prose-page h1').count(), 1);
        assert.deepEqual(pageErrors, [], engine.name() + '/' + width + ' pageerrors');
        await page.close();
      }
    } finally { await browser.close(); }
  }
})().catch(e => { console.error(e); process.exitCode = 1; });

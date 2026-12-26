// Run against a local production build with Playwright available on NODE_PATH.
const { chromium, webkit } = require('playwright');
const assert = require('node:assert/strict');
const base = 'http://127.0.0.1:' + (process.env.PORT || 3000);
(async () => {
  for (const engine of [chromium, webkit]) {
    const browser = await engine.launch();
    try {
      for (const width of [320, 390, 1440]) {
        const page = await browser.newPage({ viewport: { width, height: 800 }, hasTouch: true, serviceWorkers: 'block' });
        await page.route('**/*', route => {
          const url = new URL(route.request().url());
          return url.origin === base && route.request().method() === 'GET' &&
            (url.pathname === '/about' || url.pathname.startsWith('/_next/static/'))
            ? route.continue() : route.abort();
        });
        await page.goto(base + '/about');
        const trigger = page.locator('.theme-toggle');
        const items = page.getByRole('menuitemradio');
        const active = locator => locator.evaluate(el => el === document.activeElement);
        await trigger.focus();
        const neighbor = async key => {
          await trigger.focus();
          await page.keyboard.press(key);
          return page.evaluate(() => document.activeElement.outerHTML.split('>')[0]);
        };
        const before = await neighbor('Shift+Tab'), after = await neighbor('Tab');
        for (const [key, expected] of [['Tab', after], ['Shift+Tab', before]]) {
          await trigger.focus();
          await page.keyboard.press('Enter');
          await items.first().waitFor();
          assert.ok(await active(items.first()));
          for (const [nav, index] of [['ArrowUp', 2], ['Home', 0], ['ArrowDown', 1], ['End', 2]]) {
            await page.keyboard.press(nav);
            assert.ok(await active(items.nth(index)));
          }
          await page.keyboard.press(key);
          assert.equal(await trigger.getAttribute('aria-expanded'), 'false');
          assert.equal(await page.evaluate(() => document.activeElement.outerHTML.split('>')[0]), expected);
        }
        await trigger.focus();
        await page.keyboard.press('ArrowDown');
        await page.keyboard.press('Escape');
        assert.ok(await active(trigger));
        await trigger.click();
        await trigger.focus();
        await page.keyboard.press('Escape');
        assert.equal(await trigger.getAttribute('aria-expanded'), 'false');
        assert.ok(await active(trigger));
        await trigger.click();
        const outside = page.locator('main a[href]').first();
        await outside.focus();
        assert.ok(await active(outside));
        assert.equal(await trigger.getAttribute('aria-expanded'), 'false');
        await trigger.click();
        await trigger.click();
        assert.equal(await trigger.getAttribute('aria-expanded'), 'false');
        for (const [key, index] of [['Enter', 1], ['Space', 0]]) {
          await trigger.click();
          await items.nth(index).focus();
          await page.keyboard.press(key);
          assert.equal(await trigger.getAttribute('aria-expanded'), 'false');
          assert.ok(await active(trigger));
          await trigger.click();
          assert.equal(await items.nth(index).getAttribute('aria-checked'), 'true');
          await page.keyboard.press('Escape');
        }
        await trigger.tap();
        await items.nth(2).tap();
        assert.equal(await trigger.getAttribute('aria-expanded'), 'false');
        await page.reload();
        await trigger.click();
        assert.equal(await items.nth(2).getAttribute('aria-checked'), 'true');
        assert.ok(await active(items.nth(2)));
        await page.locator('h1').first().click();
        assert.equal(await trigger.getAttribute('aria-expanded'), 'false');
        await page.close();
        console.log(engine.name(), width, 'PASS');
      }
    } finally { await browser.close(); }
  }
})().catch(e => { console.error(e); process.exitCode = 1; });

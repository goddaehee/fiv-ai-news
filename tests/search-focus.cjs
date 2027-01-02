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
          const req = route.request(), url = new URL(req.url());
          if (req.method() !== 'GET' || url.origin !== base) return route.abort();
          if (/^\/search-index\/[a-f0-9]{64}(?:\.gz)?$/.test(url.pathname) && !url.search) return route.continue();
          if (url.pathname === '/' || url.pathname.startsWith('/_next/static/')) return route.continue();
          if (url.pathname.startsWith('/news/')) return route.fulfill({status: 200, contentType: 'text/html', body: '<title>Local navigation fixture</title>'});
          return route.abort();
        });
        await page.goto(base);
        const input = page.getByRole('combobox'), clear = page.locator('.search-clear');
        const refine = page.locator('.search-refine'), chips = page.locator('.search-chip');
        const focused = el => el.evaluate(n => n === document.activeElement);
        const activate = async (el, key) => { await el.focus(); await page.keyboard.press(key); };
        await input.fill('Gemini');
        await page.getByRole('option').first().waitFor();
        await activate(clear, 'Enter');
        assert.ok(await focused(input), 'clear must restore search focus');
        await page.keyboard.type('Gemini');
        await activate(refine, 'Space');
        assert.ok(await focused(input), 'successful refine must restore search focus');
        assert.equal(await chips.count(), 1);
        await page.keyboard.type('Gemini');
        await activate(refine, 'Enter');
        assert.ok(await focused(refine), 'duplicate refine must not move focus');
        assert.equal(await chips.count(), 1);
        await input.fill('Agent');
        await input.press('Shift+Enter');
        assert.equal(await chips.count(), 2);
        await activate(chips.first(), 'Enter');
        assert.ok(await focused(input), 'chip removal must restore search focus');
        assert.match(await chips.innerText(), /Agent/);
        await page.keyboard.press('Backspace');
        assert.equal(await chips.count(), 0);
        await page.keyboard.type('Gemini');
        await input.dispatchEvent('keydown', {key:'Enter', shiftKey:true, isComposing:true});
        assert.equal(await chips.count(), 0);
        assert.equal(await input.inputValue(), 'Gemini');
        await input.press('ArrowDown');
        assert.ok(await input.getAttribute('aria-activedescendant'));
        await input.press('Escape');
        assert.equal(await input.inputValue(), '');
        assert.equal(await input.getAttribute('aria-activedescendant'), null);
        // Count programmatic focus() calls, not browser-specific native pointer defaults.
        await input.evaluate(n => { n.focusCalls = 0; const native = n.focus.bind(n); n.focus = (...args) => { n.focusCalls++; return native(...args); }; });
        for (const gesture of ['click', 'tap']) {
          await input.fill('Gemini');
          const before = await input.evaluate(n => n.focusCalls);
          await refine[gesture]();
          await chips.first()[gesture]();
          assert.equal(await input.evaluate(n => n.focusCalls), before);
          await input.fill('Gemini');
          const afterFill = await input.evaluate(n => n.focusCalls);
          await clear[gesture]();
          assert.equal(await input.evaluate(n => n.focusCalls), afterFill);
        }
        await input.fill('Gemini');
        await input.press('ArrowDown');
        await input.press('Enter');
        await page.waitForURL(url => url.origin === base && /^\/news\/\d{4}-\d{2}-\d{2}$/.test(url.pathname));
        console.log(engine.name(), width, 'PASS');
        await page.close();
      }
    } finally { await browser.close(); }
  }
})().catch(err => { console.error(err); process.exitCode = 1; });

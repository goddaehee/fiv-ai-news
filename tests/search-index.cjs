// Local production build only. Test delayed/full index, errors, and old-page/new-deployment skew.
const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const { chromium, webkit } = require("playwright");
const base = "http://127.0.0.1:" + (process.env.PORT || 3000);
const indexPath = /^\/search-index\/([a-f0-9]{64})(\.gz)?$/;
(async () => {
  for (const engine of [chromium, webkit]) {
    const browser = await engine.launch();
    try {
      for (const scenario of ["normal", "plain", "retry", "bad-gzip", "timeout", "skew", "altered", "early-enter", "cancel-enter"]) {
        const page = await browser.newPage({ viewport: { width: 390, height: 844 }, serviceWorkers: "block" });
        if (scenario === "plain") await page.addInitScript(() => {
          Object.defineProperty(window, "DecompressionStream", { value: undefined });
        });
        // Drive the same production timeout immediately on the first deliberately stalled request.
        if (scenario === "timeout") await page.addInitScript(() => {
          const original = window.setTimeout;
          let first = true;
          window.setTimeout = function (fn, ms, ...args) {
            if (ms === 20000 && first) { first = false; ms = 250; }
            return original.call(window, fn, ms, ...args);
          };
        });
        let calls = 0, release, arrived, version;
        const gate = new Promise(resolve => { release = resolve; });
        const requestSeen = new Promise(resolve => { arrived = resolve; });
        const errors = [];
        page.on("pageerror", e => errors.push(e.message));
        await page.route("**/*", async route => {
          const req = route.request(), u = new URL(req.url());
          if (u.origin !== base || req.method() !== "GET") return route.abort();
          if (u.pathname === "/search-index/current-v1") {
            assert.ok(scenario === "skew" || scenario === "altered");
            assert.equal(u.search, "");
            assert.equal((await req.allHeaders()).referer, undefined);
            return route.continue();
          }
          const match = u.pathname.match(indexPath);
          if (match) {
            assert.equal(u.search, "");
            assert.equal(Boolean(match[2]), scenario !== "plain");
            assert.equal((await req.allHeaders()).referer, undefined);
            calls++;
            arrived();
            if (scenario === "skew" && match[1] === "0".repeat(64)) return route.fulfill({ status: 404, body: "" });
            if (calls === 1) {
              await gate;
              if (scenario === "bad-gzip") return route.fulfill({status:200,contentType:"application/gzip",body:"invalid gzip bytes"});
              if (scenario === "altered") return route.fulfill({ status: 200, contentType: "application/gzip", body: require("node:zlib").gzipSync(JSON.stringify({newsIndex:[null],repoIndex:[{}]})) });
              if (scenario === "retry") return route.fulfill({ status: 503, body: "" });
            }
            return route.continue();
          }
          if (u.pathname === "/" && req.resourceType() === "document") {
            const res = await route.fetch(), html = await res.text();
            version = html.match(/\\"version\\":\\"([a-f0-9]{64})\\"/)[1];
            assert.ok(!html.includes('\\"newsIndex\\":') && !html.includes('\\"repoIndex\\":'));
            return route.fulfill({ response: res, body: scenario === "skew" ? html.replaceAll(version, "0".repeat(64)) : html });
          }
          if (u.pathname === "/" || u.pathname.startsWith("/_next/static/") || u.pathname.startsWith("/news/")) return route.continue();
          return route.abort();
        });
        await page.goto(base + (scenario === "retry" ? "/?q=Gemini" : "/"));
        const input = page.getByRole("combobox");
        if (scenario !== "retry") {
          await input.fill("G");
          assert.equal(calls, 0);
          await input.fill("Gemini");
        }
        await requestSeen;
        assert.equal(await page.locator("#search-empty").count(), 0);
        if (scenario === "skew" || scenario === "altered") {
          release();
          await input.press("Shift+Enter");
          await input.fill("Agent");
          const button = page.getByRole("button", {name:"최신 데이터로 다시 시도"});
          await button.focus();
          await page.keyboard.press("Enter");
        } else {
          await page.getByText("검색 데이터를 불러오는 중입니다.").waitFor();
          if (scenario.endsWith("enter")) await input.press("Enter");
          if (scenario === "cancel-enter") { await input.press("Escape"); await input.fill("Claude"); }
          if (scenario === "timeout") {
            await page.getByRole("button", {name:"다시 시도",exact:true}).waitFor();
          }
          release();
          if (scenario === "retry" || scenario === "timeout" || scenario === "bad-gzip") {
            const button = page.getByRole("button", {name:"다시 시도", exact:true});
            await button.waitFor();
            // Bring the retry control into the viewport, then use a real, unforced pointer click.
            await button.evaluate(b => b.scrollIntoView({behavior:"instant", block:"center"}));
            await button.click();
          }
        }
        if (scenario === "early-enter") await page.waitForURL(/\/news\/\d{4}-\d{2}-\d{2}/);
        else {
          if (scenario === "skew" || scenario === "altered") {
            await page.getByRole("option").first().waitFor();
            assert.equal(await input.inputValue(), "Agent");
            assert.match(await page.locator(".search-chip").innerText(), /Gemini/);
          } else await page.getByRole("option").first().waitFor();
          assert.equal(new URL(page.url()).pathname, "/");
          if (scenario === "normal") {
            const data = await (await page.request.get(base + "/search-index/" + version)).json();
            assert.equal(createHash("sha256").update(JSON.stringify({newsIndex:data.newsIndex,repoIndex:data.repoIndex})).digest("hex"),version);
            await input.fill("nevermatchthisphrase5178");
            await page.locator("#search-empty").waitFor();
            assert.equal(calls, 1);
          }
        }
        assert.deepEqual(errors, []);
        console.log(engine.name(), scenario, "PASS", calls);
        await page.close();
      }
    } finally { await browser.close(); }
  }
})().catch(e => { console.error(e); process.exitCode = 1; });

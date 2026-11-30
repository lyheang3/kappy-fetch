'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const { chromium } = require(process.env.KAPPY_PLAYWRIGHT_MODULE || 'playwright');

async function checkPwa() {
  const base = process.env.KAPPY_TEST_URL;
  const artifacts = process.env.KAPPY_TEST_ARTIFACTS;
  assert.ok(base && artifacts && new URL(base).hostname === '127.0.0.1',
    'Run with the isolated pilot browser harness.');
  // Incognito windows suppress installation; an empty profile directory is temporary.
  const context = await chromium.launchPersistentContext('', {
    executablePath: process.env.KAPPY_CHROMIUM || chromium.executablePath()
  });
  try {
    const page = context.pages()[0];
    await page.goto(base + '/login');
    await page.waitForFunction(() => navigator.serviceWorker.controller?.state === 'activated');
    const cdp = await context.newCDPSession(page);
    const manifest = await cdp.send('Page.getAppManifest');
    assert.deepEqual(manifest.errors, []);
    assert.equal(manifest.url, base + '/manifest.webmanifest');
    assert.deepEqual((await cdp.send('Page.getInstallabilityErrors')).installabilityErrors, []);
    const app = JSON.parse(manifest.data);
    assert.equal(app.display, 'standalone');
    assert.equal(app.start_url, '/');
    for (const size of [192, 512]) {
      const icon = app.icons.find(icon => icon.sizes === size + 'x' + size);
      const response = await context.request.get(base + icon.src);
      assert.equal(response.headers()['content-type'], 'image/png');
      const png = await response.body();
      assert.equal(png.readUInt32BE(16), size);
      assert.equal(png.readUInt32BE(20), size);
    }
    const state = JSON.parse(await fs.readFile(artifacts + '/session.json', 'utf8'));
    await context.addCookies(state.cookies);
    const response = await page.goto(base + '/history');
    assert.equal(response.status(), 200);
    assert.equal(response.headers()['cache-control'], 'no-store');
    const record = await page.locator('a[href^="/api/history/"]').first().getAttribute('href');
    assert.equal(await page.evaluate(async path => (await fetch(path)).status, record), 200);
    await context.setOffline(true);
    assert.equal(await page.evaluate(async path => {
      try { await fetch(path); return true; } catch { return false; }
    }, record), false);
    const offline = await page.reload();
    assert.equal(offline.status(), 503);
    await page.getByRole('heading', {name: 'Workspace unavailable'}).waitFor();
    assert.equal(await page.locator('a[href^="/api/history/"]').count(), 0);
    assert.deepEqual(await page.evaluate(() => caches.keys()), []);
    await context.setOffline(false);
    await page.getByRole('link', {name: 'Open workspace'}).click();
    await page.locator('#inputs').waitFor();
    await context.clearCookies();
    await page.goto(base);
    assert.equal(new URL(page.url()).pathname, '/login');
    assert.equal((await page.request.get(base + '/api/config')).status(), 401);
    console.log('PWA browser passed: manifest, public install icons, worker, private history offline, reconnect, guest gate.');
  } finally {
    await context.close();
  }
}
checkPwa().catch(error => { console.error(error.message); process.exitCode = 1; });

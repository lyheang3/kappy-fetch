/* Shared research workflow, also used by the isolated cross-browser pilot check. */
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const engine = process.env.KAPPY_TEST_BROWSER || 'chromium';
assert.ok(['chromium', 'webkit', 'firefox'].includes(engine), 'Unsupported test browser');
const browserType = require(process.env.KAPPY_PLAYWRIGHT_MODULE || "playwright")[engine];
const base = process.env.KAPPY_TEST_URL || "http://127.0.0.1:8765";
(async () => {
  const browser = await browserType.launch({
    headless: true,
    executablePath: engine === 'chromium' && process.env.KAPPY_CHROMIUM || browserType.executablePath(),
  });
  try {
    const page = await browser.newPage({ viewport: { width: 1440, height: 1000 }, acceptDownloads: true });
    const scriptErrors = [];
    page.on("pageerror", error => scriptErrors.push(error.message));
    await page.goto(base);
    if (process.env.KAPPY_TEST_PASSWORD) {
      await page.locator('#username').fill(process.env.KAPPY_TEST_USERNAME);
      await page.locator('#password').fill(process.env.KAPPY_TEST_PASSWORD);
      await page.getByRole('button', {name: 'Sign in', exact: true}).click();
      await page.waitForURL(base + '/');
    }
    await page.getByText("Demo data", { exact: true }).waitFor();
    await page.locator("#sample-button").click();
    await page.locator("#submit-button").click();
    await page.getByText("2 of 3 matched", { exact: false }).waitFor();
    await page.getByText("Choose branch", { exact: true }).waitFor();
    await page.locator(".candidate-button").filter({ hasText: /BKK1/ }).first().click();
    await page.getByText("3 of 3 matched", { exact: false }).waitFor();
    const downloadWait = page.waitForEvent("download");
    await page.locator("#export-json").click();
    const download = await downloadWait;
    const downloadedText = await fs.readFile(await download.path(), "utf8");
    const exported = JSON.parse(downloadedText);
    assert.ok(JSON.stringify(exported).includes("WILD Phnom Penh"));
    assert.ok(JSON.stringify(exported).includes("WAT Chocolate"));
    await page.screenshot({ path: process.env.KAPPY_DESKTOP_SCREENSHOT || "/tmp/kappy-demo-desktop.png", fullPage: true });
    await page.locator("#inputs").fill("https://maps.app.goo.gl/example\nA venue not in the fixture");
    await page.locator("#submit-button").click();
    await page.getByText("0 of 2 matched", { exact: false }).waitFor();
    assert.equal(await page.locator("#exports").isVisible(), false);
    await page.setViewportSize({ width: 390, height: 844 });
    await page.locator("#sample-button").click();
    await page.locator("#submit-button").click();
    await page.getByText("2 of 3 matched", { exact: false }).waitFor();
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    await page.screenshot({ path: process.env.KAPPY_MOBILE_SCREENSHOT || "/tmp/kappy-demo-mobile.png", fullPage: true });
    assert.deepEqual(scriptErrors, []);
    console.log(engine + " smoke passed: demo inputs, branch selection, full Maps URL, JSON export, unresolved inputs and mobile layout.");
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });

'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const {chromium} = require('playwright');
const base = process.env.KAPPY_TEST_URL;
const password = process.env.KAPPY_TEST_PASSWORD;
const artifacts = process.env.KAPPY_TEST_ARTIFACTS;
assert.ok(base && password && artifacts, 'Use tests/run_pilot_browser.py with isolated storage.');

(async () => {
  const browser = await chromium.launch({headless: true, executablePath: chromium.executablePath()});
  const errors = [];
  const page = await browser.newPage({viewport: {width: 1440, height: 1000}, acceptDownloads: true});
  page.on('pageerror', error => errors.push(error.message));
  async function signIn(target, email) {
    await target.goto(base + '/login');
    await target.locator('#username').fill(email);
    await target.locator('#password').fill(password);
    const response = target.waitForResponse(response => response.url() === base + '/login' && response.request().method() === 'POST');
    await target.getByRole('button', {name: 'Sign in', exact: true}).click();
    const status = (await response).status();
    if (status !== 302) throw new Error('Sign-in failed with HTTP ' + status + ': ' + (await target.locator('body').innerText()).slice(0,200));
    await target.waitForURL(base + '/');
  }
  async function action(name, email) {
    const card = page.locator('.account-card').filter({has: page.getByRole('heading', {name: email, exact: true})});
    page.once('dialog', dialog => dialog.accept());
    const navigation = page.waitForEvent('framenavigated', {predicate: frame => frame === page.mainFrame()});
    await card.getByRole('button', {name, exact: true}).click();
    await navigation;
    await page.waitForLoadState('networkidle');
  }
  try {
    if (process.argv.includes('--restart') || process.argv.includes('--restored')) {
      const context = await browser.newContext({storageState: artifacts + '/session.json'});
      const restored = await context.newPage();
      await restored.goto(base + '/');
      if (process.argv.includes('--restored')) {
        assert.equal(new URL(restored.url()).pathname, '/login');
        await signIn(restored, 'admin@example.test');
      } else {
        assert.equal(new URL(restored.url()).pathname, '/');
      }
      await restored.goto(base + '/admin');
      await restored.getByRole('heading', {name: 'Team access'}).waitFor();
      await restored.getByRole('heading', {name: 'member@example.test', exact: true}).waitFor();
      await restored.goto(base + '/history');
      assert.ok(await restored.getByRole('link', {name: 'Download JSON'}).count() > 0);
      assert.equal((await (await browser.newContext()).request.get(base + '/api/config')).status(), 401);
      console.log(process.argv.includes('--restored') ? 'Browser restore passed: accounts/history recovered; old sessions rejected; fresh login works.' : 'Browser restart passed: account roles, member, history, session and guest protection persist.');
      return;
    }
    await page.goto(base);
    assert.equal(new URL(page.url()).pathname, '/login');
    assert.equal((await page.request.get(base + '/api/config')).status(), 401);
    await signIn(page, 'admin@example.test');
    await page.getByText('Demo data', {exact: true}).waitFor();
    await page.locator('#sample-button').click();
    await page.locator('#submit-button').click();
    await page.getByText('2 of 3 matched', {exact: false}).waitFor();
    await page.locator('.candidate-button').filter({hasText: 'BKK1'}).first().click();
    await page.getByText('3 of 3 matched', {exact: false}).waitFor();
    for (const format of ['json', 'csv']) {
      const pending = page.waitForEvent('download');
      await page.locator('#export-' + format).click();
      const downloaded = await pending;
      const content = await fs.readFile(await downloaded.path(), 'utf8');
      assert.ok(content.includes('WILD Phnom Penh'));
      assert.ok(!content.includes(password));
    }
    assert.ok(await page.getByRole('link', {name: /Maps/}).count() > 0);
    await page.screenshot({path: '/tmp/kappy-authenticated-desktop.png', fullPage: true});
    await page.goto(base + '/admin');
    await page.locator('#email').fill('member@example.test');
    await page.getByRole('button', {name: 'Create 24-hour invite'}).click();
    await page.locator('#invite-result').filter({hasText: 'Share privately'}).waitFor();
    const invite = (await page.locator('#invite-result').textContent()).split('Share privately (shown once): ')[1];
    await fs.writeFile(artifacts + '/invite.json', JSON.stringify({invite}), {mode: 0o600});
    const memberContext = await browser.newContext({viewport: {width: 390, height: 844}});
    const member = await memberContext.newPage();
    member.on('pageerror', error => errors.push(error.message));
    await member.goto(invite);
    await member.locator('#new_password1').fill(password);
    await member.locator('#new_password2').fill(password);
    await member.getByRole('button', {name: 'Set password'}).click();
    await member.getByRole('heading', {name: 'Password saved'}).waitFor();
    await member.goto(base + '/login');
    await member.locator('#username').fill('member@example.test');
    await member.locator('#password').fill(password);
    await member.getByRole('button', {name: 'Sign in', exact: true}).click();
    await member.getByText('Sign-in failed.', {exact: false}).waitFor();
    assert.equal((await member.request.get(base + '/api/config')).status(), 401);
    await page.reload();
    await action('Approve', 'member@example.test');
    await signIn(member, 'member@example.test');
    assert.equal((await member.request.get(base + '/admin')).status(), 403);
    await member.locator('#inputs').fill('ប្រោន បឹងកេងកង\nhttps://www.google.com/maps/search/?api=1&query=WILD+Phnom+Penh+Street+830');
    await member.locator('#submit-button').click();
    await member.getByText('2 of 2 matched', {exact: false}).waitFor();
    assert.equal(await member.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    await member.screenshot({path: '/tmp/kappy-authenticated-mobile.png', fullPage: true});
    await action('Revoke sessions', 'member@example.test');
    assert.equal((await member.request.get(base + '/api/config')).status(), 401);
    await signIn(member, 'member@example.test');
    await action('Disable', 'member@example.test');
    assert.equal((await member.request.get(base + '/api/config')).status(), 401);
    await page.setViewportSize({width: 390, height: 844});
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    await page.screenshot({path: '/tmp/kappy-admin-mobile.png', fullPage: true});
    await action('Approve', 'member@example.test');
    await page.context().storageState({path: artifacts + '/session.json'});
    assert.deepEqual(errors, []);
    console.log('Authenticated browser passed: guest block, admin invite, pending denial, approval, member research, Khmer/Maps input, exact branch picker, CSV/JSON, fallback links, member admin denial, revoke/disable, desktop/mobile.');
  } finally { await browser.close(); }
})().catch(error => { console.error(error.message); process.exitCode = 1; });

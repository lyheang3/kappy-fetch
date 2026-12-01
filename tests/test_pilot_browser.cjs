'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const path = require('node:path');
const {chromium} = require('playwright');
const axe = require('axe-core');
const base = process.env.KAPPY_TEST_URL;
const password = process.env.KAPPY_TEST_PASSWORD;
const artifacts = process.env.KAPPY_TEST_ARTIFACTS;
const previews = path.resolve(__dirname, '../test-results');
assert.ok(base && password && artifacts, 'Use tests/run_pilot_browser.py with isolated storage.');

(async () => {
  const browser = await chromium.launch({headless: true, executablePath: chromium.executablePath()});
  const errors = [];
  const page = await browser.newPage({viewport: {width: 1440, height: 1000}, acceptDownloads: true});
  page.on('pageerror', error => errors.push(error.message));
  async function checkAccessibility(target, screen) {
    await target.evaluate(axe.source);
    const violations = await target.evaluate(async () => {
      const {violations} = await window.axe.run(document, {
        runOnly: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']
      });
      return violations.map(rule => [rule.id, rule.nodes.map(node => node.target)]);
    });
    assert.deepEqual(violations, [], screen + ' accessibility: ' + JSON.stringify(violations));
  }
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
      await checkAccessibility(restored, 'Saved history');
      assert.equal((await (await browser.newContext()).request.get(base + '/api/config')).status(), 401);
      console.log(process.argv.includes('--restored') ? 'Browser restore passed: accounts/history recovered; old sessions rejected; fresh login works.' : 'Browser restart passed: account roles, member, history, session and guest protection persist.');
      return;
    }
    await page.goto(base);
    assert.equal(new URL(page.url()).pathname, '/login');
    assert.equal((await page.request.get(base + '/api/config')).status(), 401);
    await fs.mkdir(previews, {recursive: true});
    await checkAccessibility(page, 'Sign-in');
    await page.screenshot({path: path.join(previews, 'sign-in.png')});
    await signIn(page, 'admin@example.test');
    await page.getByText('Demo data', {exact: true}).waitFor();
    assert.equal(await page.locator('.workspace-nav [aria-current="page"]').textContent(), 'Research');
    await checkAccessibility(page, 'Empty workspace');
    await page.screenshot({path: path.join(previews, 'workspace.png')});
    await page.emulateMedia({reducedMotion: 'reduce'});
    for (const [width, height] of [[320, 740], [375, 812], [844, 390], [768, 1024]]) {
      await page.setViewportSize({width, height});
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'Workspace width ' + width);
    }
    await page.setViewportSize({width: 375, height: 812});
    const overflowing = await page.evaluate(() => {
      document.documentElement.style.fontSize = '200%';
      const overflows = Array.from(document.querySelectorAll('body *')).filter(el => el.getBoundingClientRect().right > innerWidth + 1);
      const selectors = overflows.map(el => el.id || el.className || el.tagName);
      document.documentElement.style.removeProperty('font-size');
      return selectors;
    });
    assert.deepEqual(overflowing, [], 'Phone layout at double text size: ' + JSON.stringify(overflowing));
    await page.setViewportSize({width: 1440, height: 1000});
    await page.locator('#sample-button').click();
    await page.locator('#submit-button').click();
    await page.getByText('2 of 3 matched', {exact: false}).waitFor();
    const details = page.locator('.result-card details').first();
    await details.locator('summary').focus();
    await page.keyboard.press('Enter');
    assert.equal(await details.evaluate(el => el.open), true);
    await checkAccessibility(page, 'Mixed results and open evidence');
    await page.getByRole('button', {name: 'Unresolved branches (1)'}).click();
    assert.equal(await page.locator('.result-card:visible').count(), 1);
    await page.route('**/api/research', route => route.fulfill({
      json: {mode: 'live', results: [{status: 'matched', venue: {name: 'Different research mode'}}]}
    }), {times: 1});
    await page.locator('.candidate-button').filter({hasText: 'BKK1'}).first().click();
    await page.locator('#run-status').filter({hasText: 'mode changed'}).waitFor();
    assert.equal(await page.locator('#mode-text').textContent(), 'Demo data');
    assert.equal(await page.locator('.candidate-button').count(), 2);
    const originalFile = page.waitForEvent('download');
    await page.locator('#export-json').click();
    const original = await originalFile;
    assert.ok(original.suggestedFilename().includes('-demo-'));
    assert.equal(JSON.parse(await fs.readFile(await original.path(), 'utf8')).mode, 'demo');
    await page.locator('.candidate-button').filter({hasText: 'BKK1'}).first().click();
    await page.getByText('3 of 3 matched', {exact: false}).waitFor();
    assert.equal(await page.locator('.result-card:visible').count(), 3);
    assert.equal(await details.evaluate(el => el.open), true, 'Branch selection preserves other open evidence');
    assert.equal(await page.locator('.result-title:focus').count(), 1);
    for (const format of ['json', 'csv']) {
      const pending = page.waitForEvent('download');
      await page.locator('#export-' + format).click();
      const downloaded = await pending;
      const content = await fs.readFile(await downloaded.path(), 'utf8');
      assert.ok(content.includes('WILD Phnom Penh'));
      assert.ok(!content.includes(password));
    }
    await page.route('**/api/research', route => route.fulfill({
      status: 503, json: {error: 'Research is temporarily unavailable.'}
    }), {times: 1});
    await page.locator('#submit-button').click();
    await page.locator('#form-error:focus').waitFor();
    assert.equal(await page.locator('.result-card:visible').count(), 3);
    assert.equal(await details.evaluate(el => el.open), true);
    assert.ok(await page.locator('#export-csv').isEnabled());
    assert.equal(await page.getByRole('link', {name: 'Google Maps ↗', exact: true}).count(), 3);
    assert.equal(await page.getByText('Demo match', {exact: true}).count(), 3);
    await page.screenshot({path: '/tmp/kappy-authenticated-desktop.png', fullPage: true});
    await page.goto(base + '/admin');
    await checkAccessibility(page, 'Team access');
    await page.locator('#email').fill('member@example.test');
    await page.getByRole('button', {name: 'Create 24-hour invite'}).click();
    const linkField = page.getByRole('textbox', {name: 'Private invitation link'});
    await linkField.waitFor();
    const invite = await linkField.inputValue();
    assert.equal(await linkField.evaluate(el => el.value.slice(el.selectionStart, el.selectionEnd)), invite);
    await page.locator('#email').fill('admin@example.test');
    await page.getByRole('button', {name: 'Create 24-hour invite'}).click();
    await page.locator('#invite-error:visible').waitFor();
    assert.equal(await linkField.inputValue(), invite);
    await fs.writeFile(artifacts + '/invite.json', JSON.stringify({invite}), {mode: 0o600});
    const memberContext = await browser.newContext({viewport: {width: 390, height: 844}});
    const member = await memberContext.newPage();
    member.on('pageerror', error => errors.push(error.message));
    await page.locator('#email').fill('cancelled@example.test');
    await page.getByRole('button', {name: 'Create 24-hour invite'}).click();
    await page.locator('#invite-result').filter({hasText: 'cancelled@example.test'}).waitFor();
    const cancelled = await linkField.inputValue();
    await page.getByRole('link', {name: /Refresh member list/}).click();
    await action('Cancel invitation', 'cancelled@example.test');
    await member.goto(cancelled);
    for (const id of ['#new_password1', '#new_password2']) await member.locator(id).fill(password);
    await member.getByRole('button', {name: 'Set password'}).click();
    await member.locator('#join-errors').filter({hasText: 'Invite is invalid'}).waitFor();
    await member.goto(invite);
    await member.waitForFunction(() => document.querySelector('#token')?.value && !location.hash && !document.querySelector('#new_password1')?.value);
    assert.ok(await member.locator('#token').inputValue() === new URL(invite).hash.slice(1), 'Opening a second invitation loads its token');
    for (const id of ['#new_password1', '#new_password2']) await member.locator(id).fill('111111111111');
    await member.getByRole('button', {name: 'Set password'}).click();
    await member.locator('#join-errors:visible').waitFor();
    assert.equal(await member.locator('#token').inputValue(), new URL(invite).hash.slice(1));
    assert.equal(new URL(member.url()).hash, '');
    await checkAccessibility(member, 'Phone password errors');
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
    const reviewTop = await member.locator('#results-section').evaluate(el => el.getBoundingClientRect().top);
    assert.ok(reviewTop < 100, 'The new results should be in view after mobile submission');
    await member.screenshot({path: path.join(previews, 'phone-results.png')});
    await member.screenshot({path: '/tmp/kappy-authenticated-mobile.png', fullPage: true});
    await action('Revoke sessions', 'member@example.test');
    await member.locator('#submit-button').click();
    await member.waitForURL(base + '/login?expired=1');
    await member.getByText('Your session has ended. Sign in again to continue.').waitFor();
    assert.equal(await member.locator('.result-card').count(), 0);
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

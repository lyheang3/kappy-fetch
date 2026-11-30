# Local pilot smoke log — 2026-11-29 UTC

Source: `VERSION` = `0.3.0-local`; continued from the archived v0.2.0 handoff.
No source Git repository was supplied. All account/provider fixtures used isolated
temporary state. No real account/password/invite appears in this log.

## Final automated checks

| Command | Observed outcome |
| --- | --- |
| `python3 scripts/handoff_preflight.py` | PASS: 12 matching IDs across two worksheet views |
| `python3 -m unittest discover -s tests -v` | PASS: 28 tests (27 baseline + exact workbook identity regression) |
| `python3 skill/kappy-venue-research/scripts/check_batch.py --self-test` | PASS: 10 structural/evidence checks, including duplicate-key rejection |
| `.venv/bin/python manage.py test scout.tests -v 1` | PASS: 12 auth, ACL, CSRF, invite, rate, storage, identity and provider-configuration tests |
| `.venv/bin/python manage.py makemigrations --check --dry-run` | No changes detected |
| `.venv/bin/python manage.py check` | No issues |
| `.venv/bin/pip check` | No broken requirements |
| `node --check public/app.js` / `node --check public/account.js` | PASS |

`node tests/test_ui_dom.cjs` also passed against an isolated, ephemeral loopback
`ProspectingServer(0, research)` started in a Python thread, with `KAPPY_TEST_ORIGIN`
set to its allocated origin. Its sample, branch, contacts, photo-source, download,
unknown-input, batch-limit, URL-safety and CSV-safety checks passed. This is a
baseline UI harness; it is separate from the authenticated browser gate below.

## Real Chromium gate

Command: `.venv/bin/python tests/run_pilot_browser.py`

Observed final output (exit 0):

```text
Authenticated browser passed: guest block, admin invite, pending denial, approval, member research, Khmer/Maps input, exact branch picker, CSV/JSON, fallback links, member admin denial, revoke/disable, desktop/mobile.
Google Maps photos browser flow passed: ambiguity, exact branch, opt-in, image, attribution, source, export exclusion, mobile fallback.
Browser restart passed: account roles, member, history, session and guest protection persist.
Browser restore passed: accounts/history recovered; old sessions rejected; fresh login works.
Restart/recovery passed: users, roles, history, sessions, offline restore guard, backup restore, private file modes, redacted logs.
```

The first browser run exposed the baseline `no-referrer` header interfering with
form CSRF checks; the authenticated response policy was corrected to `same-origin`,
with external source links still using `noreferrer`. The photo test also needed to
wait for the new WILD result before clicking its photo button. Both were fixed
before the successful complete rerun. A later storage-test insertion error was
fixed and the full 12-test Django suite passed. No failed run is counted as a pass.

Playwright 1.65.1 and full Chromium 159 / build 1255 ran headlessly. The full browser
download completed; the unneeded headless-shell download was cancelled. Tests use
the full executable. Reproduce with `npm ci --ignore-scripts` and
`npx playwright install --no-shell chromium`.

Screenshots were inspected at `/tmp/kappy-authenticated-mobile.png` and
`/tmp/kappy-admin-mobile.png`. Mobile overflow assertions passed at 390px. A desktop
screenshot is at `/tmp/kappy-authenticated-desktop.png`. These contain only fake
accounts and dated public demo records, not actual pilot credentials.

## Actual supervised service gate — 16:23:56 UTC

`systemctl --user daemon-reload` and `systemctl --user restart kappy-scout.service`
succeeded. Unit is enabled and active. `loginctl show-user lyh -p Linger` reports
`Linger=yes` (pre-existing). Actual socket: **127.0.0.1:8765 only**.

An inline standard-library HTTP smoke used a no-redirect urllib opener, no
credentials, and checked the response status, no-store and same-origin referrer
headers on every request:

```text
GET /login: 200 PASS
GET /: 302 PASS
GET /admin: 302 PASS
GET /history: 302 PASS
GET /app.js: 302 PASS
GET /api/config: 401 PASS
GET /api/history/1: 401 PASS
POST /api/research: 401 PASS
POST /api/google-photos: 401 PASS
POST /api/admin: 401 PASS
POST /login: 403 PASS
Real service smoke: 11/11 checks passed; no login credentials used.
```

Protected page redirects all target `/login`. State directory is 0700; database
and server key are 0600. Actual pilot database has no accounts or saved batches.
The first admin password must be chosen privately by the operator.

`manage.py check --deploy` reports four local-HTTP warnings: HSTS, HTTPS redirect,
Secure session cookie and Secure CSRF cookie. These are publication blockers,
not suppressed warnings. An actual host reboot was not performed; service startup
is configured for the existing lingering user manager, and process restart was
verified. Recovery was tested only on disposable data, never on real pilot data.

## Provider and publication gates

- Real Gemini, search and Google Places requests made: **0**. Local fake adapter
  tests and intercepted placeholder images are not live verification.
- The [official-source comparisons](../live-testing.md) remain blocked by the absence of a
  fresh authorized Gemini endpoint, exact model ID, search configuration and spend
  cap; Places additionally requires its own authorized key, quota and policies.
- The service explicitly starts in demo mode. No model ID was assumed or provider
  substituted. Startup validates an explicitly configured model ID, positive cap,
  and HTTPS remote endpoint without query credentials.
- No Google Sheet, production KAPPY, prospect outreach, Cloudflare Tunnel, DNS,
  firewall or unrelated service changes were made. No hostname was approved and
  no external URL was tested.

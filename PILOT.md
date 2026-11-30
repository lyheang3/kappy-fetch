# Authenticated local pilot

## Enabled hostname: tools.lyheang.tech

On 2026-11-29, the operator selected **https://tools.lyheang.tech** and showed an
existing Cloudflare published route to `http://localhost:8765`. Scout's service now
sets `KAPPY_PUBLIC_ORIGIN=https://tools.lyheang.tech`. The app allows that exact
hostname, sets Secure session/CSRF cookies, redirects HTTP to the HTTPS hostname,
and uses five-minute HSTS without includeSubDomains or preload. Waitress accepts
only `X-Forwarded-Proto` from the loopback connector; forwarded Host/client-IP
headers remain untrusted. App authentication and roles still apply. The socket
remains `127.0.0.1:8765`, and the service still uses demo research.

No Cloudflare tunnel, DNS or Access settings were changed. External HTTP/Chromium
guest checks and secure member-login tests on disposable data are recorded in
CHECKPOINT.md. Sign in using the admin account already created locally; its password
is unchanged. The operator's real external sign-in has not been tested by the agent.
Cloudflare Access email allowlisting remains an optional additional gate, not a
configured or verified control.

To return to local-only application behavior, remove the `KAPPY_PUBLIC_ORIGIN` line
from `deploy/kappy-scout.service`, then run `systemctl --user daemon-reload` and
`systemctl --user restart kappy-scout.service`. This makes the public hostname fail
closed and restores local HTTP behavior without touching accounts, history, or the
existing tunnel route. A pre-change private backup is stored at
`~/.local/state/kappy-scout-before-tools-20261129T1649Z`.

The remaining sections describe the original local setup; their publication notes
are historical where superseded by this enabled-hostname section.

Run from `/home/lyh/kappy/merchant-scout/kappy-codex-handoff` on the Dell.
This continues the v0.2 research engine and UI. It never writes Sheets or production KAPPY.

## Install and first admin

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python manage.py migrate
.venv/bin/python manage.py bootstrap_admin
.venv/bin/python pilot.py
```

Open http://127.0.0.1:8765/login. Bootstrap asks for your email and a password twice
in the terminal (minimum 12 characters; Django password validators apply). It only
works before any accounts exist. There is no default password, public signup,
outbound invite email, or credential in the source. `server.py` now also launches
the authenticated pilot; its HTTP class is retained for isolated baseline tests.

Admin → enter a member email → Create 24-hour invite → share the resulting link
privately. The member chooses a password, then the admin approves access. Pending
and deactivated accounts cannot sign in. Disable immediately invalidates existing
sessions; reapproval requires a fresh login. Revoke sessions signs a member out
without changing their password. To replace an expired/lost pending invite, enter
the same email again; this invalidates the earlier invite and resets enrollment.
Re-inviting a deactivated member also resets their password. Active accounts cannot
be re-invited. The last active admin cannot be disabled; roles cannot be changed
through member APIs. Use the tested backup recovery path if the sole admin loses
access. There is deliberately no web password-reset flow in this local pilot.

## Design and storage

Django 5.2 LTS supplies maintained password hashing, server sessions, password
validation, CSRF protection and account authentication. Waitress serves one process,
four threads, on IPv4 loopback only. SQLite is sufficient for a small internal pilot;
its migrations include users, session generations, hashed one-use invite tokens,
audit metadata, rate counters and per-user demo history. A session generation check
revokes access across all sessions without retaining raw session tokens in audit.
Staff status is checked by the application on every admin request. History and
downloads are owner-only, including for admins. Django CSRF tokens protect login,
invites, enrollment, research, photo requests, account changes and logout.

Default state is `~/.local/state/kappy-scout` (0700), with SQLite and the generated
server secret outside the repo (0600). `KAPPY_STATE_DIR` selects an isolated state
directory outside source. The process uses umask 0077 and rejects permissive state
permissions. Backups contain personal account information and must stay private.
Live research retains only run time/mode/input count. Export live results in the
research page before leaving; live source excerpts, Places data and Maps photos
are not written to history. Only demo records are persisted as research JSON.
The two-tab workbook snapshot stays read-only; existing exact branch IDs are
preserved. History is a run log, not a deduplicated worksheet or a Sheet sync tool.

Login: 6 attempts/account and 20/client address per five minutes. Enrollment:
10 attempts/client address per five minutes. Research: 10 requests/member/minute
and 50 requests/process deployment/hour. Photos: 5/member/minute and 20/hour shared.
Counters persist over restart. Startup refuses a configured model without an exact
model ID, positive call cap and HTTPS remote endpoint without query credentials.
Limits are fixed time windows; one process and SQLite
are the pilot deployment. Provider concurrency is two research requests and one
photo lookup. Model-call caps remain separate from request counts; the existing
`KAPPY_MODEL_MAX_CALLS` resets on process restart, so provider-side spend caps are
required before live use. A denied provider is not retried in a loop.

Local HTTP cookies are HttpOnly (session), SameSite=Strict and expire after eight
hours. Secure cookies are tested under `KAPPY_HTTPS=1`, but the current server does
not accept external hosts or trust proxy headers. HTTP loopback deploy checks will
warn about Secure cookies; this is expected for the local origin. HTTPS, HSTS, the
approved Host/origin and proxy configuration must be verified before publication.
No tunnel change is included in this milestone.

Official framework references: [Django authentication](https://docs.djangoproject.com/en/5.2/topics/auth/default/),
[CSRF](https://docs.djangoproject.com/en/5.2/ref/csrf/),
[Waitress binding arguments](https://docs.pylonsproject.org/projects/waitress/en/stable/arguments.html).

## Supervised Dell service

The project-scoped user service uses this checkout's absolute path:

```sh
systemctl --user enable --now /home/lyh/kappy/merchant-scout/kappy-codex-handoff/deploy/kappy-scout.service
systemctl --user status kappy-scout.service
systemctl --user restart kappy-scout.service
journalctl --user -u kappy-scout.service --no-pager -n 20
```

Stop with `systemctl --user stop kappy-scout.service`; uninstall only this unit with
`systemctl --user disable --now kappy-scout.service`. Startup runs migrations, then
Waitress. The service cannot write source or other home files. A user service starts
at login, or at boot when user lingering is enabled. Report observed linger status
and restart evidence separately from an actual reboot (a reboot is not required).
This unit explicitly starts in demo mode and does not inherit model/search access
or photo enablement from the user manager. See LIVE_TEST.md for authorized
Gemini setup; never reuse a chat-exposed key. Keep provider configuration private and
server-side, cap it at the provider, and do not enable Places without its separate
key, quota and required policies. Missing configuration means demo mode only.

## Backup and recovery

Online backup uses SQLite's backup API into a new private folder and includes the
server secret. Take a backup before any upgrade or account recovery:

```sh
.venv/bin/python manage.py pilot_backup ~/.local/state/kappy-scout-backup-20261129
systemctl --user stop kappy-scout.service
.venv/bin/python manage.py pilot_backup ~/.local/state/kappy-scout-backup-20261129 --restore
systemctl --user start kappy-scout.service
```

Choose a new directory for each backup. Restore refuses while the pilot holds its
service lock, validates database integrity and replaces pilot data with that snapshot.
It revokes all sessions. It therefore discards account changes and history newer
than the backup: save a fresh backup separately before restoring. Restore a known
working admin snapshot to recover access. No backup means no verified password
recovery path; keep the first working-admin backup. Back up before upgrades;
automatic startup migrations are not an automatic rollback. Clear expired sessions
occasionally with `.venv/bin/python manage.py clearsessions`.

## Verification

```sh
python3 scripts/handoff_preflight.py
python3 -m unittest discover -s tests -v
python3 skill/kappy-venue-research/scripts/check_batch.py --self-test
.venv/bin/python manage.py test scout.tests -v 2
.venv/bin/python manage.py makemigrations --check --dry-run
.venv/bin/python manage.py check
.venv/bin/pip check
npm ci --ignore-scripts
PLAYWRIGHT_SKIP_BROWSER_GC=1 npx playwright install --no-shell chromium
.venv/bin/python tests/run_pilot_browser.py
```

To repeat the research workflow in other browser engines, install the matching Playwright browsers with
`PLAYWRIGHT_SKIP_BROWSER_GC=1 npx playwright install firefox webkit`, then run
`KAPPY_TEST_BROWSER=webkit .venv/bin/python tests/run_pilot_browser.py` and repeat with `firefox`.
The default Chromium run additionally checks accessibility, PWA installability and recovery.

The browser runner makes a temporary database and random test password, tests actual
HTTP/browser entry points, fake Places photos, restart, online backup, offline restore
and old-session denial. It never provisions a real pilot account or calls a paid
provider. Screenshots in `/tmp/kappy-authenticated-desktop.png`,
`/tmp/kappy-authenticated-mobile.png` and `/tmp/kappy-admin-mobile.png` show test accounts.
Test session/invite artifacts are private and deleted at completion. Browser and
provider milestones must be reported separately, with actual outcomes in CHECKPOINT.md.

## Later tunnel decision

Proposed mapping after explicit approval: one selected hostname →
`http://127.0.0.1:8765`, with Cloudflare Access restricted to the team allowlist plus
application sign-in and role checks. First configure exact approved host/origin,
HTTPS-only cookies and trusted proxy behavior, then test logged-out denial and a
test member from outside. Rollback removes only the new route and app configuration;
existing tunnel routes stay intact. No hostname or route is currently approved.

## Installing Merchant Scout

Open the approved HTTPS pilot (or a loopback origin on the same device) in a browser that supports installation. Use the browser’s install command. In iOS Safari, use Share → Add to Home Screen. Opening the installed app uses the same sign-in and team approval as opening the site.

Research, history, photos and exports need a connection. Opening a workspace page offline shows a reconnect screen. Private records and session pages stay out of the service worker cache. Export live results before leaving the research page.

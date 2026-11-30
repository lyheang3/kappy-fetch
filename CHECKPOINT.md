# Merchant Scout release checkpoints

## Telegram research worker — 2026-11-30, Phnom Penh

The first Telegram client uses outbound polling and the same research service as the web workspace. Private Telegram IDs map to approved Scout members. The worker rechecks access before each outgoing reply and records its update cursor before starting research. A crash after that point can leave a reply incomplete. Members can deliberately resend the command. Implementation and staging setup are in [TELEGRAM.md](TELEGRAM.md).

The `--poll` command checks the database and the mapped membership before contacting Telegram, prints the research mode, and exits cleanly on Ctrl-C. A smoke run with a new temporary state directory and dummy bot settings stopped with the migration diagnostic.

| Command | Local result |
| --- | --- |
| `env -i PATH="$PATH" HOME="$HOME" KAPPY_STATE_DIR="$(mktemp -d)" .venv/bin/python manage.py telegram_scout --preview '/research WILD Phnom Penh'` | One demo branch at 13Y St 830, BKK1, record key `wild-phnom-penh`, with a reservations contact and source links |
| `env -i PATH="$PATH" HOME="$HOME" KAPPY_STATE_DIR="$(mktemp -d)" .venv/bin/python manage.py telegram_scout --preview '/research WAT Chocolate'` | Returned BKK1 and Riverside as separate choices |
| `env -i PATH="$PATH" HOME="$HOME" KAPPY_STATE_DIR="$(mktemp -d)" KAPPY_TELEGRAM_BOT_TOKEN=123:synthetic_fixture_token_12345 KAPPY_TELEGRAM_MEMBERS='{"41": 1}' .venv/bin/python manage.py telegram_scout --poll` | Expected exit 1 before network activity. Reported an unreadable membership database in fresh, unmigrated state |
| `env -i PATH="$PATH" HOME="$HOME" KAPPY_STATE_DIR="$(mktemp -d)" .venv/bin/python manage.py test scout -v 1` | 29/29 passed, including the real `--poll` command with simulated Telegram HTTP responses and startup denial for a deactivated member |
| `env -i PATH="$PATH" HOME="$HOME" .venv/bin/python -m unittest discover -s tests -q` | 48/48 passed, including reply formatting, Telegram transport and loopback provider tests |
| `env -i PATH="$PATH" HOME="$HOME" .venv/bin/python tests/run_pilot_browser.py` | Chromium passed the signed-in workspace, accessibility, mobile layouts, private PWA, mock photos and backup recovery |
| `python3 scripts/handoff_preflight.py` and `python3 .agents/skills/kappy-venue-research/scripts/check_batch.py --self-test` | 12 matching workbook record keys and 10/10 evidence checks |
| `env -i PATH="$PATH" HOME="$HOME" KAPPY_STATE_DIR="$(mktemp -d)" .venv/bin/python manage.py makemigrations --check --dry-run` | No migration changes |

All bot checks used local fixtures or a simulated Telegram transport. Live Telegram delivery and live provider output remain unverified. The next step is one private staging reply using a dedicated server-side bot token and a verified Telegram ID mapped to an approved test member.

## KAPPY palette and single research screenshot — 2026-11-30

Sampled the public homepage with `curl -fsSL https://kappy-app.com/`. Scout now uses its orange `#F95A1B`, cream `#FFF6EC`, peach `#FFD7BD` and ink `#1D1511` across the research and account screens, PWA chrome and app icons. Ink on the orange research button measures 5.57:1 contrast.

A disposable signed-in member submitted `WILD Phnom Penh` once in the browser. Exactly one `POST /api/research` returned one demo branch at 13Y St 830, BKK1, Phnom Penh. Opened venue details (3) and business contacts (1) before capturing `test-results/wild-phnom-penh.png` at 1200 × 1430. No live search, Gemini generation or Places requests were issued. Screenshot inspected directly; the design app disconnected before it could present a copy.

`python3 scripts/handoff_preflight.py`, `git diff --check`, and `env -i PATH="$PATH" HOME="$HOME" .venv/bin/python tests/run_pilot_browser.py` passed. The release suite separately exercised the authenticated workflows, accessibility, PWA, mock photos, restart and recovery. Remaining live-provider gate is documented below.

## Merchant Scout PWA release candidate — 2026-11-30, Phnom Penh

Local worktree based on `86e40dd1e6aafb17a6e54d6b23cb8848197c9ae4`. The deployed Dell service and its hostname were outside this change. All app runs for this release used disposable accounts, local state and an ephemeral loopback port.

- Redesigned research, history, team access, sign-in and invitations. The research page accepts Khmer, English and Maps inputs. Its review filter isolates unresolved branches. Resolving one branch preserves other open evidence, and a failed request preserves the previous results and exports. Desktop and phone previews are written to `test-results/` by the authenticated browser suite. The shophouse scene is an original decorative illustration.
- Added standalone install metadata, local install icons and a public reconnect screen. The worker leaves private requests and downloads online-only, and does not cache research, sessions, photos or provider responses. Local Chromium reported zero installability errors and recovered the authenticated workspace after reconnecting.
- Used UI UX Pro Max, Design System, Ponytail and ECC accessibility guidance. Verified all 20 files of the existing Cloudflare `security-audit` skill against upstream `c1c8a8c1471069fb0e188eeaff69b8e8db6564a8`. Its focused source review covered account approval, sessions, rendering, photo and export handling, and private PWA storage. Enforced approved Scout membership on sign-in and on existing sessions. An unapproved staff account cannot satisfy the last-admin guard.
- The extraction adapter handles quoted or numeric source IDs and fenced JSON, produces a stable branch picker when candidates reorder, keeps links for manual review after unreadable output, and pauses a denied batch. Explicit reservation contacts keep that purpose when the source is clear and a model shortens the quote. A lower-tier Codex reviewer separately ran the adapter fixtures and reviewed rendered screens. These checks used no live Gemini, Places or search calls.
- Added an opt-in `compare_models.py` staging command. It passes the same search excerpts and prompt to both operator-selected model IDs, runs normal branch and citation validation, and reports field differences. It checks the combined quota before sending requests. Fixture tests exercised differing results, abstentions and provider denial.
- All 12 branch keys still join across both workbook views. The fixture SHA-256 remains `b25bdc962e3669170464f1bba684767310caf6097f4dfa5d3e15b42754b69047`.

### Release checks

| Command | Local result |
| --- | --- |
| `python3 scripts/handoff_preflight.py` | Passed with 12 matching branch IDs |
| `python3 -m unittest discover -s tests -q` | 36/36 using fixtures and loopback HTTP stand-ins; includes four paired-model regression tests |
| `python3 .agents/skills/kappy-venue-research/scripts/check_batch.py --self-test` | 10/10 |
| `KAPPY_STATE_DIR="$(mktemp -d)" .venv/bin/python manage.py test scout.tests -v 1` | 15/15 using disposable state |
| `KAPPY_STATE_DIR="$(mktemp -d)" .venv/bin/python manage.py makemigrations --check --dry-run` | No migration changes |
| `KAPPY_PUBLIC_ORIGIN=https://pilot.example.test KAPPY_STATE_DIR="$(mktemp -d)" .venv/bin/python manage.py check --deploy` | Existing domain-wide HSTS warnings W005 and W021, in isolated HTTPS configuration |
| `.venv/bin/pip check`, `git diff --check`, `node --check` on all four delivered browser scripts | Passed |
| `node tests/test_ui_dom.cjs` with `KAPPY_TEST_ORIGIN` set to a temporary loopback fixture server | Passed the standalone demo, branch, contact, photo, export and validation checks |
| `env -i PATH="$PATH" HOME="$HOME" .venv/bin/python tests/run_pilot_browser.py` | Chromium passed research, keyboard and phone review, inline invite recovery, permission boundaries, exports, opt-in mock photos and attribution, installability, private offline behavior, restart, backup, restore and session revocation |
| `KAPPY_TEST_BROWSER=webkit .venv/bin/python tests/run_pilot_browser.py` and the same command with `firefox` | Authenticated research, branch picker, full Maps URL, JSON download, unresolved inputs and phone layout passed. These two runs used the restored Playwright 1.62.0 browser builds via `KAPPY_PLAYWRIGHT_MODULE` |

The automated axe checks reported zero violations for the configured WCAG A/AA rules on sign-in, the empty workspace, mixed results with open evidence, team access, invalid invite password and saved history. Visual checks used 320–1440px viewports, phone landscape, reduced motion and 200% text on a 375px screen. The enlarged-text run caught a navigation overflow, fixed by allowing the links to wrap. The Chromium installer automatically removed five older shared browser caches. All five original revisions were restored with garbage collection disabled. The install instructions now preserve other projects’ browsers.

**Release decision:** ready for staging UI review. Physical-device installation, live lower-tier Gemini parity, live Places and this revision on the deployed hostname remain unverified. For the live comparison, supply the approved staging configuration location and call cap, then run the cases in `LIVE_TEST.md` against the same source excerpts. No real accounts, production records, Sheets, DNS or tunnel routes were changed.

## GitHub handoff — 2026-11-29

- Operator requested a push to `git@github.com:lyheang3/kappy-fetch.git`. Verified the destination is **public**, empty, default branch `main`, and account `lyheang3` has push permission.
- SSH authentication returned `Permission denied (publickey)`; use the already authenticated GitHub CLI over HTTPS to the same repository. No SSH keys, SSH settings, or global Git credentials were changed.
- Publishing the application root `kappy-codex-handoff/` as the repository root. Exclude virtualenv, node_modules, databases/journals, environment files, Python caches and macOS metadata. Real account/session/provider state and backups remain outside the repository.
- Published application source commit `8c8bd152844a889513ec1b9186691c6949064333` with `git push -u origin main`; `git ls-remote origin refs/heads/main` matched the local commit. Publication does not change the running service, tunnel or provider configuration. This checkpoint update is committed separately after the verified source push.
- Pre-push verification: 62 staged source/docs files checked for common credential formats and excluded artifacts; no matches. Handoff preflight passed; Python suites **28/28 + 14/14**; skill structural checks **10/10**. Cleaned three whitespace warnings from the staged source. Real service remains active; no browser/provider reruns needed for this publication-only step.

## Latest: tools.lyheang.tech — 2026-11-29T16:49Z

- Operator asked to enable `https://tools.lyheang.tech/` and supplied its existing published route to `http://localhost:8765`. Initial HTTPS response and local request with that Host both returned Scout's HTTP 400: the existing tunnel already reached the app, but the hostname was not allowed. Active admin count is now **1** (operator bootstrap happened after the prior handoff); no usernames, passwords or session values were inspected.
- Added optional exact `KAPPY_PUBLIC_ORIGIN` configuration, HTTPS-only cookies, HTTP→HTTPS canonical redirect, 300-second HSTS without subdomain/preload scope, and loopback-only Waitress trust for `X-Forwarded-Proto`. Host and client-IP forwarding remain untrusted; server binding remains `127.0.0.1:8765`. Activated only `KAPPY_PUBLIC_ORIGIN=https://tools.lyheang.tech` in the project's unit. Accounts, roles and research behavior unchanged.
- Before activation: `.venv/bin/python manage.py pilot_backup /home/lyh/.local/state/kappy-scout-before-tools-20261129T1649Z` passed. `systemctl --user daemon-reload` and `systemctl --user restart kappy-scout.service` passed; service active.
- `.venv/bin/python manage.py test scout.tests -v 1`: **14/14** passed, including HTTPS member login, Secure cookies, admin denial, CSRF/Host rejection, redirect and trusted/untrusted proxy behavior. `python3 -m unittest discover -s tests -q`: **28/28** passed. Total **42 Python tests**. Migration check: no changes. `KAPPY_PUBLIC_ORIGIN=https://tools.lyheang.tech .venv/bin/python manage.py check --deploy`: only W005/W021 for deliberately omitted includeSubDomains/preload; SSL redirect and Secure-cookie warnings resolved.
- Actual public curl smoke: **8/8** passed. GET `/` and `/admin` → 302 `/login`; GET `/login` → 200 with Secure CSRF cookie; GET `/api/config` and `/api/history/1` → 401; POST `/api/research` and `/api/admin` → 401; POST `/login` without CSRF → 403. No credentials submitted. Python urllib initially received an unclassified 403 externally; curl confirmed the app-specific expected responses without changing Cloudflare rules.
- Real Chromium visited the public URL and passed: redirect to `/login`, visible email/password form, Secure CSRF cookie and guest config API 401. No credentials used. Public HTTP also returned 301 to the same HTTPS hostname. Final service check at 16:49:46Z: active.
- No Cloudflare/DNS/Access/firewall settings edited. Connected Cloudflare docs tool required reauthentication; used official documentation plus read-only public/local HTTP checks instead. Existing tunnel configuration was not read from private host credentials or changed.
- **Gate status:** demo preserved; authenticated local gates preserved; public HTTPS guest gate verified. Operator's actual external admin/member sign-in remains unverified; positive HTTPS member login used disposable test data only. No live Gemini/Places/search calls made. Cloudflare Access allowlist is not configured or claimed verified.
- Rollback: remove only the new `KAPPY_PUBLIC_ORIGIN` service line, daemon-reload and restart; public Host returns 400 again, local behavior restored, database unchanged. See PILOT.md's enabled-hostname section. **Next:** operator signs in at `https://tools.lyheang.tech/login` using the existing admin email/password; do not share credentials with the agent.

## Current handoff — 2026-11-29T16:24:34Z

| Milestone | Status |
| --- | --- |
| Demo | PASS: preserved research/UI behavior, exports, branch picker, mock photos and two-tab 12-ID snapshot |
| Authenticated local pilot | PASS with disposable test users; service running, real admin awaits private operator bootstrap |
| Restart/recovery | PASS: controlled process restart, persisted users/roles/history/session, online backup, guarded offline restore and session invalidation |
| Live provider verified | NOT VERIFIED: no authorized fresh endpoint/key/model/search/Places configuration supplied; 0 live calls |
| Tunnel verified | NOT VERIFIED / NOT CHANGED: no hostname approved; publication remains separate |

- Source `0.3.0-local` extends included v0.2.0; no Git repository/commit was supplied. Baseline archive: `/home/lyh/.local/state/kappy-scout-baselines/v0.2-handoff.tar.gz`. `pilot.py` SHA256: `7de9ffeba0d0a541f702bc6635d0541a753ae7c88f5b215ef37b8088d6de7ca5`; `scout/views.py`: `f73df8314ea2073d9a81825ebae1f81bc26fa8a2bc1fb622a13e8420bfc61a20`.
- Final Python checks: `python3 -m unittest discover -s tests -v` **28/28**; `.venv/bin/python manage.py test scout.tests -v 1` **12/12**. Total **40 Python tests**. `python3 skill/kappy-venue-research/scripts/check_batch.py --self-test`: **10/10**. `python3 scripts/handoff_preflight.py`: PASS, both views retain all twelve exact keys. Workbook SHA256 `b25bdc962e3669170464f1bba684767310caf6097f4dfa5d3e15b42754b69047`; verified byte-for-byte equal to archived baseline.
- `manage.py makemigrations --check --dry-run`, `manage.py check`, `.venv/bin/pip check` and JS syntax checks passed. Dependency pins in `requirements.txt`, `package.json` and `package-lock.json`; no system Python packages changed. Baseline DOM harness also passed against an ephemeral loopback fixture server.
- `.venv/bin/python tests/run_pilot_browser.py`: **exit 0**, real Chromium authenticated desktop/mobile, invite/pending/approve/disable/revoke, member research, Khmer/full Maps input, branch selection, CSV/JSON, optional mock photos/attribution/export exclusion/fallback, restart, backup, restore, old-session rejection, private modes and no test password/invite in server logs. Temporary database and credentials removed. Full redacted outputs: `LOCAL_SMOKE_LOG.md`.
- Browser-found CSRF/referrer interaction fixed using `same-origin` on authenticated responses; no CSRF checks were disabled. Photo browser synchronization corrected to await the new branch. Added exact snapshot identity reconciliation; shortened addresses now reuse all twelve stable keys only with matching branch identity. Snapshot/source evidence unchanged.
- Actual service: `kappy-scout.service`, enabled and active at **http://127.0.0.1:8765**. `systemctl --user daemon-reload` and `systemctl --user restart kappy-scout.service` passed. Actual socket confirmed by `ss -ltnp '( sport = :8765 )'`. Final actual-service HTTP smoke **11/11**: guest pages redirect, APIs 401, login without CSRF 403. State 0700, SQLite/key 0600, outside repository. Unit explicitly uses demo mode and accepts no external host or proxy configuration.
- `Linger=yes` was already enabled; unit is configured for user-manager boot startup. **No actual reboot tested.** `manage.py check --deploy` leaves four expected local-HTTP warnings (HSTS/redirect/Secure cookies); publication gates are not claimed passed.
- Real pilot contains **zero accounts and zero batches**. No embedded/default admin or shared password was created. All successful account flows used disposable test users. `PILOT.md` documents private bootstrap, supervised operation, known limits, backup/restore and a proposed future tunnel mapping/rollback. Keep a working-admin backup after bootstrap; restore discards newer changes and revokes all sessions.
- No real provider calls, credential extraction, Google Sheet writes, production changes, prospect messages, Cloudflare/DNS/firewall or unrelated service edits. Live reference cases and outside HTTPS remain blocked; mocks are labeled explicitly.
- **One next action for Zovera:** from this folder run `.venv/bin/python manage.py bootstrap_admin`, choose your email/password privately, then sign in at the loopback URL and make a working-admin backup. After that, supply authorized capped provider configuration when ready; hostname/tunnel approval remains a separate decision.

## 2026-11-29 local pilot implementation in progress
- Source baseline: v0.2.0; no Git repository was supplied. Recoverable source archive: `/home/lyh/.local/state/kappy-scout-baselines/v0.2-handoff.tar.gz`.
- Read kickoff, project memory, both repository skills and release gates; using Ponytail and Software Architect.
- Baseline: `python3 scripts/handoff_preflight.py` passed (12 shared IDs); `python3 -m unittest discover -s tests -v` passed 27/27; `python3 skill/kappy-venue-research/scripts/check_batch.py --self-test` passed 10/10.
- Implementing Django 5.2.19 auth/session/CSRF around unchanged research and Places adapters; Waitress loopback server; private SQLite outside source. Pinned dependencies installed in `.venv`.
- Scope: authenticated entry point, account/admin/invite views and APIs, per-owner history/download, database migrations/recovery, browser CSRF headers, tests, local service and operator docs. Original baseline remains available for isolated fixture checks only.
- Port 8765 was free before work. No user credentials examined; no live provider calls, Sheets writes, Cloudflare/DNS changes, or prospect messages.
- Next: generate migrations, exercise permission boundaries and browser journeys, verify service restart and backup/restore. Admin bootstrap remains for Zovera to choose credentials privately.

## 2026-11-29T16:14Z milestone: account gates and service
- Added `scout/` Django application, migrations, private SQLite state, one-time terminal admin bootstrap, password validation, member/admin checks, owner-only demo history/JSON download, expiring one-use hashed invites, pending/active/deactivated UI, revoke/disable session generations and last-admin guard. Existing server CLI now starts the authenticated application; baseline HTTP class remains for isolated fixture tests.
- `.venv/bin/python manage.py test scout.tests -v 1`: 10/10 passed (permission boundaries, CSRF/host/cookies, invites, rate limits, validation, bootstrap, worksheet identities). Existing 27 tests still passed before the ID correction below.
- `node tests/test_ui_dom.cjs` against a temporary loopback `ProspectingServer(0, research)` passed sample/Maps/branch/contact/photo-source/exports/unknown/batch/URL/CSV checks. `.venv/bin/python manage.py makemigrations --check --dry-run`, `manage.py check`, `pip check`, Python compile and JS syntax checks passed.
- `systemctl --user enable --now /home/lyh/kappy/merchant-scout/kappy-codex-handoff/deploy/kappy-scout.service` succeeded. `systemctl --user restart kappy-scout.service` succeeded. Actual `ss -ltnp '( sport = :8765 )'`: only `127.0.0.1:8765`. Login HTTP 200; anonymous research/config HTTP 401. Unit enabled; existing `loginctl show-user lyh -p Linger` reports `Linger=yes`. Boot startup configured; no actual reboot performed.
- State permissions verified: directory 0700, SQLite and server key 0600. Real pilot contains zero accounts/batches; only isolated tests create temporary credentials. Operator must run `bootstrap_admin` privately.
- `manage.py check --deploy` reports four expected HTTP-local warnings: HSTS, HTTPS redirect, Secure session cookie, Secure CSRF cookie. Not an HTTPS publication pass.
- Found baseline `_id_for` generated fresh IDs for shortened workbook addresses and four non-demo rows. Added exact name/address snapshot reconciliation for all twelve keys; tests in progress. No worksheet/fixture edits.
- Chromium is downloading for real-browser, mock-photo and restart/recovery tests. No live provider requests or tunnel changes.

## Confirmed before handoff
- Existing Merchant Scout source in this folder is v0.2. See TEST_REPORT.md for earlier evidence.
- 27 Python tests plus 10 skill structural fixtures previously passed; redo these on the Dell. Real Chromium demo and photo journeys previously passed against mock endpoints. No paid Places or real Gemini generation was run.
- Sheets were read, not edited. The snapshot has two tabs and twelve matching stable keys.
- An authenticated admin/member system, restart/persistence on the Dell and any external HTTPS URL have not been implemented or verified. The current unauthenticated baseline must remain loopback-only.
- No job was launched on the Dell by Dot. No new tunnel or DNS route is authorized in this handoff.

## Next action for local Codex
Read CODEX_KICKOFF.md. Run `python3 scripts/handoff_preflight.py`, then `python3 -m unittest discover -s tests -v`. Record timestamps and actual pass/fail outcomes below. Implement admin/member auth before any exposure. Continue automated and real-browser smoke checks; record precisely any host permissions, provider configuration or user approval still missing.

## Append each working checkpoint
- UTC time and commit/source checkpoint:
- What changed and tests run (command, result, counts):
- Local service/port and restart status:
- Auth/security and browser evidence:
- Live provider and hostname status:
- Next reversible step or one specific blocker:

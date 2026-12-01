# Merchant Scout release checkpoints

## Telegram Maps link recovery and search diagnostics — 2026-12-01, Phnom Penh

The Dell worker was active at the reported search time. Its journal had no
lookup trace. The exact Q Specialty Coffee short link redirected to a Google
Maps listing for Street 163, Phnom Penh, with a postcode and no house number.
SearXNG returned public leads. A direct delivery-page read returned text but
did not contain an explicit numbered Street 163 address. Two of the first
three leads came from the same social domain and returned no readable text.
A Telegram preview
alone supplies insufficient branch evidence for contacts, walk-in hours, or
photo permission.

The worker now preserves the submitted Maps selector, reads public pages using
the street and city, and checks fuller addresses against the original listing.
The bounded reader tries different source domains before reading another page
from the same domain.
The Python worker selects and reads the evidence. Gemini extracts facts from
the text. Verified contacts and menu appear in the result, and delivery hours
stay labeled separately from walk-in hours. Stage and count entries in the
systemd journal cover discovery, reading, extraction, verification, and media.
The official Google Places details adapter is opt-in. The Dell did not have a
Places key or policy URLs at inspection. There were no billed provider requests.

| Command | Result |
| --- | --- |
| `.venv/bin/python -m unittest discover -s tests -q` | 115 passed, including source conflicts and opt-in Maps details. |
| `.venv/bin/python manage.py test catalog scout -v 1` | 74 passed with SQLite and disposable PostgreSQL. A simulated paste of the exact Q share sends fixture media before the card. |
| `.venv/bin/python tests/run_pilot_browser.py` | Pinned Chromium passed authenticated desktop and mobile, PWA, mock Places photos, restart and restore. |
| `python3 scripts/handoff_preflight.py` and `python3 .agents/skills/kappy-venue-research/scripts/check_batch.py --self-test` | 12 matching workbook keys and 21 evidence cases. |
| `git diff --check` | Clean. |

Next gate is the exact GitHub main revision passing CI and the Dell worker
receiving its first valid Telegram poll. After feedback from a private Q search,
inspect the new journal entries using the commands in [Telegram setup](docs/telegram.md).
Q's current walk-in hours, public business phone, and an eligible storefront
photo remain unverified.

## Private Telegram research on main — 2026-12-01, Phnom Penh

The new flow accepts a venue name or Maps link directly. It offers three
actions on Home, keeps one temporary search status, and shows a compact result
with contacts, menu and other details on demand. Branch selection uses known
listing IDs, corroborated pins and addresses. Separate venues can share a
brand or a name. A spelling or neighborhood alias does not create a new
location. Storefront delivery uses reviewed references or licensed exterior
evidence. Google Maps remains a link or independently configured rating.

Local checks used empty environments and disposable data.

| Command | Result |
| --- | --- |
| `.venv/bin/python -m unittest discover -s tests -q` | 100 passed. |
| `.venv/bin/python manage.py test catalog scout -v 1` | 73 passed with SQLite and disposable PostgreSQL 16.16 over a private Unix socket. |
| `.venv/bin/python tests/run_pilot_browser.py` | Pinned Chromium passed authenticated desktop and mobile, accessibility, mock Places photos, PWA, restart and recovery checks. |
| `python3 scripts/handoff_preflight.py` and `python3 .agents/skills/kappy-venue-research/scripts/check_batch.py --self-test` | All 12 workbook keys match. All 21 evidence cases passed. |
| `.venv/bin/python manage.py makemigrations --check --dry-run` and `git diff --check` | No migration or whitespace changes required. |

The original Q screenshot URL was unavailable. Coverage uses a synthetic
paste-once Maps listing and approved photo fixtures. There is an operator-only
frozen-evidence model comparison. No model switch or paid comparison was
performed. The Dell release is gated on successful GitHub checks for the
exact main commit and on the bot's first valid Telegram poll.

## Web, Telegram and file audit — 2026-11-30, Phnom Penh

Audited the local checkout based on `003a01c` on `kappy/telegram-button-redesign`.
The inventory covered 119 tracked files. All eight empty files are intentional
Python package markers. The handoff check now rejects empty required documents
and divergent copies of the venue research skill. No new dependencies or
schema migrations were needed.

| Area | Fix verified locally |
| --- | --- |
| Web | An admin can copy or cancel an unused invite. Expired sessions return to sign-in. Revocation during research or photo lookup suppresses the result. A branch retry cannot mix live and demo results in one export. Mobile cards show a single Maps link and report missing contacts directly. |
| Telegram | Fuzzy catalog hits require address selection. An empty filtered search offers an explicit public search. Old Custom buttons expire, and Back restores the selection. A blocked chat leaves polling available to other members. Optional photo processing can fall back to text, and delivery rechecks photo permission and attribution. |
| Research | Similar café names, Khmer vowels, BKK1 in Khmer, and transposed street and house numbers have regression cases. A corroborated listing pin retains the Maps link. Personal numbers and numbers corroborated only by an unrelated branch are excluded. The 12 workbook keys are preserved. Generated keys for venues outside the workbook and demo can differ from earlier exports because the hash now preserves address order. |
| Recovery | Concurrent services use one fully written key. Missing or incomplete databases fail validation before restore. Tests covered a backup path containing a space and a hash, invalid backup rejection, successful recovery, and session revocation. |

| Command | Result |
| --- | --- |
| `env -i PATH="$PATH" HOME="$HOME" TMPDIR=/private/tmp .venv/bin/python -m unittest discover -s tests -q` | 85/85. Includes fixture HTTP, model comparison, research, Places and Telegram transport. |
| `env -i PATH="$PATH" HOME="$HOME" KAPPY_STATE_DIR="$(mktemp -d)" .venv/bin/python manage.py test scout -v 1` | 43/43 with SQLite alone. |
| `env -i PATH="$PATH" HOME="$HOME" TMPDIR=/private/tmp bash /private/tmp/kappy-telegram-pg-test.sh` | 69/69 with SQLite and a disposable PostgreSQL 16 catalog. The helper runs `manage.py test catalog scout -v 1` against a private socket and stops the test server. |
| `env -i PATH="$PATH" HOME="$HOME" TMPDIR=/private/tmp .venv/bin/python tests/run_pilot_browser.py` | Pinned Chromium passed desktop, phone, keyboard, axe, PWA offline, mock photo, restart and restore cases. |
| `node tests/test_ui_dom.cjs` with `KAPPY_TEST_ORIGIN` set to a temporary loopback fixture server | Static demo search, branch selection and exports passed. |
| `python3 scripts/handoff_preflight.py` and `python3 .agents/skills/kappy-venue-research/scripts/check_batch.py --self-test` | 12 matching workbook keys and 21 evidence checks. A temporary checkout also rejected blank agent instructions and a divergent portable skill. |
| `.venv/bin/python manage.py makemigrations --check --dry-run` with disposable state, `.venv/bin/python -m pip check`, `git diff --check`, and `sh -n scripts/catalog_district.sh` | Passed. The district intake command passed a fixture argument and checksum check. The full Osmium binary was unavailable. |

Next gate is review of the local changes and an authorized staging smoke test.
This audit used no live bot messages, provider calls, workbook writes, deployment
or tunnel changes.

## Telegram button-first redesign — 2026-11-30, Phnom Penh

Local branch `kappy/telegram-button-redesign` starts from `8b827f9`. The polling
worker subscribes to callbacks with either database setup. Find a venue opens
the text prompt. The card follows eligible media and keeps contacts and menu
details under More. Existing command shortcuts and explicit Full CSV exports
still work. The rating lookup is off by default and uses the shared Places
request limits when enabled. See the [Telegram guide](docs/telegram.md).

| Command | Result |
| --- | --- |
| `env -i PATH="$PATH" HOME="$HOME" TMPDIR=/private/tmp .venv/bin/python -m unittest discover -s tests -q` | 80/80. The canonical macOS temporary path satisfies the existing deploy preflight test. |
| `env -i PATH="$PATH" HOME="$HOME" KAPPY_STATE_DIR="$(mktemp -d)" .venv/bin/python manage.py test scout -v 1` | 37/37 with SQLite. |
| `bash /private/tmp/kappy-telegram-pg-test.sh` | 60/60 with `manage.py test catalog scout -v 1` and disposable SQLite plus PostgreSQL 16.16 over a private Unix socket. The temporary server stopped after the suite. |
| `env -i PATH="$PATH" HOME="$HOME" .venv/bin/python tests/run_pilot_browser.py` | Pinned Chromium passed the authenticated workspace, accessibility, mobile layouts, PWA, mock photos, restart and restore checks. |
| `python3 scripts/handoff_preflight.py` and `python3 .agents/skills/kappy-venue-research/scripts/check_batch.py --self-test` | All 12 workbook keys match. Evidence fixtures passed 10/10. |
| `.venv/bin/python manage.py makemigrations --check --dry-run` with disposable state, `.venv/bin/python -m pip check`, and `git diff --check` | No migration changes, broken requirements, or whitespace errors. |

The simulated Telegram transport exercised eight callbacks, including a
copied result button, and confirmed the More keyboard worked after a two-photo
album. Additional fixtures covered expiry, cancellation, access revocation,
one or three photos, no photos, attachment rejection, ratings, and distinct
branches. Synthetic Street 163 evidence merges Q Specialty Coffee aliases
into one address. The offline preview compares the previous formatter with the
new card at the same width. The original screenshot is still needed for visual
comparison. Live Telegram, live rating and venue evidence were outside this run.
The next gate is an approved staging smoke test after review.

## Telegram onboarding research source update — 2026-11-30

- Implemented in `/home/lyh/kappy/kappy-fetch`. `scout/public_pages.py` calls Agent Reach's public web CLI, falls back to direct public HTTPS reads and optionally uses SearXNG for discovery. `scout/onboarding.py` validates Gemini's proposed facts against actual pages, merges physical-address and pin aliases, and keeps service hours branch-specific. `research.py` and `scout/research_service.py` reuse the configured model, membership checks and limits. Live history still stores metadata only.
- `catalog/bot.py`, `catalog/images.py`, `scout/telegram_messages.py`, `scout/telegram_transport.py`, and the Telegram worker and command now support Full, Information only, Image only and Custom. Custom remembers the selected fields and detail level for each authorized chat. Telegram replies and briefs omit citation lists and lead links. Qualified photos carry credit and permission with the attachment. The [Telegram guide](docs/telegram.md) and [catalog guide](CATALOG.md) document the controls and optional provider settings.
- `python -m unittest discover -s tests -q` passed **56/56**. `python manage.py test --noinput` passed **51/51** with disposable SQLite state and PostgreSQL 16. The handoff preflight, venue evidence fixture self-test (**10/10**) and `python -m pip check` passed. Regression fixtures cover Q Specialty Coffee versus CUP, same-place aliases, distinct branch hours, unreadable pages, two-pass recovery, optional fallback, output filtering, photo rights and custom-session isolation.
- `python manage.py telegram_scout --preview '/research WILD Phnom Penh'` went from 43 lines with 10 URL mentions to 7 lines with zero URL mentions. The fixture reply includes the address, walk-in and kitchen hours, pet policy and reservations number.
- Verified Agent Reach 1.6.1 under the service user with `version`, `channels`, Exa discovery and Jina reading. The application adapter discovered WILD's official Phnom Penh page and returned readable address and hours text. The direct HTTPS reader also returned its address. These probes used public pages and an isolated environment.
- Remaining verification is a real Gemini extraction and delivery on an approved staging bot. Staging credentials and budget were unavailable. The running Telegram worker, configuration, production data, tunnel and team communications were left alone.

## CI and pull-based Dell releases — 2026-11-30

- Continued from `bfe3b56`, preserving the catalog, the existing web checkout and the Telegram service configuration. Removed conflict markers that had reached `main` in this checkpoint and the README, and repaired the catalog guide link.
- Added [CI and the Dell runbook](docs/ci-cd.md). The workflow tests disposable SQLite and PostgreSQL, browser behavior and release-safety simulations. Only an exact successful `main` push can be auto-deployed; no production credentials or inbound Dell access are involved.
- Local validation used clean test state: workflow lint, PostgreSQL catalog/scout tests, evidence fixtures, and an authenticated browser suite with locally available Chromium 158. The pinned Chromium 159 download was blocked in the review environment. GitHub's hosted check and the first supervised Dell cutover are separate gates.
- No live service, database, credentials, Cloudflare routes or boot settings were changed.

## Catalog bot enabled in kappy-fetch — 2026-11-30, 20:37 Phnom Penh

- Moved the catalog upgrade from the isolated review copy into `/home/lyh/kappy/kappy-fetch`. The live Telegram worker now uses this checkout and its own `.venv`. Added `/info` and the Information only button for sourced text without CSV or image lookup. Legacy research, web service, and existing accounts remain in place.
- Provisioned a dedicated PostgreSQL 16 user service, accessible only by Unix socket under the operator's runtime directory. Restored the two verified seed branches as a nonsuperuser and checked searches for WAT BKK1 and WILD. The additional private `catalog.env` contains only database settings. The existing bot `.env` and SQLite state were reused.
- Ran `python -m unittest discover -s tests -q` (**49/49**), `python manage.py test catalog scout -v 1` (**47/47**) against disposable databases, preflight, evidence fixtures (**10/10**), `pip check`, and `git diff --check`.
- Restarted `kappy-telegram.service` and confirmed the live-mode process runs from `kappy-fetch` with the catalog enabled. Telegram `setMyCommands` followed by `getMyCommands` verified the command list for one approved private chat. Starting the bot still uses the existing manual startup policy. No test messages, live Gemini calls, or Cloudflare changes.
- Send `/start` in the approved private chat to display fresh buttons. No bulk district data was added beyond the two verified branches. End-to-end delivery still needs a message sent by the approved member.

## Phnom Penh catalog upgrade — 2026-11-30, Phnom Penh

- Staged in `/home/lyh/kappy/merchant-scout/catalog-upgrade` from `ac2110b`, separate from the running website and Telegram checkout. Added an optional PostgreSQL catalog and kept users, sessions, limits, and history in SQLite. Import, verification, brand grouping, close and photo permission workflows are documented in `CATALOG.md`.
- Added the Telegram Search venues, Browse batches and Find photos menus. Existing text commands remain available. The new flow checks the selected branch, sends a sourced CSV, and fetches only approved photos in memory. Maps listing content is excluded before catalog extraction. Photo rights, private chat membership, expired/reused buttons and attachment behavior are covered by tests.
- Verified WAT BKK1 and WILD Phnom Penh against their official branch pages. Approved both in an isolated BKK catalog. Restored the schema and both reviewed records from `test-results/bkk-official.dump` as a nonsuperuser and verified a filtered search. The private backup is ignored by Git and contains no SQLite accounts, sessions, or photographs.
- Imported the 12 workbook fixtures separately. The identical rerun added zero rows and restore retained all twelve stable keys. Real Osmium extraction/filtering imported exactly one eligible inside-district venue from a synthetic three-record file. The live Geofabrik download timed out after 2.8 MB of 41.4 MB, its mirror did not resolve, and the one boundary metadata request returned 406. No citywide OSM data was imported.
- `python -m unittest discover -s tests -q`: **49/49**. `python manage.py test catalog scout -v 1` with disposable PostgreSQL/SQLite: **46/46**. `manage.py makemigrations --check --dry-run`, `pip check`, `scripts/handoff_preflight.py`, evidence self-test **10/10**, and `git diff --check` passed.
- One read-only image query on the existing local SearXNG returned **10 results**. No real Telegram messages, Gemini calls, image uploads, edits to production data, or changes to running units/Cloudflare were made. The release still needs a dedicated staging bot smoke test and a complete district extract with a checked boundary before bulk rollout.

## Homeserver Telegram `.env` — 2026-11-30, 15:25 Phnom Penh

- Moved the operator's ignored `.env` to `~/.config/kappy-scout/.env` with mode `600` and kept the checkout's `.env` as an ignored symlink to that private file. No configuration values were changed.
- Validated systemd `EnvironmentFile` parsing and startup checks in a transient unit. The file points to loopback SearXNG on `8088` and the local OpenAI-compatible endpoint on `8045`, has a positive model-call cap, and maps one active Scout account. The gateway's authenticated model list contains the configured model ID. Telegram `getMe` and `getWebhookInfo` confirmed a valid bot and no active webhook or pending updates before startup.
- Added `~/.config/systemd/user/kappy-telegram.service`, running `manage.py telegram_scout --poll` from `kappy-fetch` (`ac2110b`). `systemd-analyze --user verify`, user daemon reload and `systemctl --user start kappy-telegram.service` succeeded. The worker reported live mode and remained active. The unit is not enabled at boot and does not auto-restart on a provider failure.
- Website still loads its search-only configuration separately. No message or Gemini generation was initiated for this setup. A private chat test sent by the mapped member is needed to verify live reply delivery and Gemini output. Use `systemctl --user stop kappy-telegram.service` to stop polling.

## Homeserver SearXNG — 2026-11-30, 15:23 Phnom Penh

- Installed official SearXNG `2026.11.30-ac80ddb03` in Docker as `kappy-searxng`, pinned to `sha256:7d1e975e820c560e7779ed6b6e60d813027211b43114f2cc2b41ce4b065f5f23`. Host port `8080` is in use. Docker publishes only `127.0.0.1:8088` with restart policy `unless-stopped`.
- Configuration lives in `~/.config/kappy-scout/searxng/`. The JSON search endpoint is `http://127.0.0.1:8088/search`. `~/.config/kappy-scout/search.env` exports that endpoint when sourced with `set -a`. `~/.config/systemd/user/kappy-scout.service.d/search.conf` loads it for the web service. Source `search.env` when launching the Telegram worker to use the same backend.
- `python3 scripts/handoff_preflight.py` passed with 12 shared IDs. `env -i PATH="$PATH" HOME="$HOME" python3 -m unittest discover -s tests -q` passed 48/48. One live `research.research(['WILD Phnom Penh'])` smoke on `ac2110b` returned 8 links including the official domain. Scout marked the result unverified because this ran without a model.
- `systemctl --user daemon-reload` and `systemctl --user restart kappy-scout.service` passed. The existing deployed checkout remains `86e40dd` and its effective environment now contains the search URL. Guest `/api/config` returned 401. `docker restart kappy-searxng` followed by `curl -fsS http://127.0.0.1:8088/healthz` returned 200 after startup. Both service listeners remain loopback-only. Reboot not tested.
- Scope was search only. Gemini, Places and live Telegram were not configured or exercised. No token, account, Cloudflare, DNS or workbook changes. To revert the web integration, remove only `search.conf`, then daemon-reload and restart Scout. `docker stop kappy-searxng` stops the search container separately.

## Documentation cleanup — 2026-11-30, Phnom Penh

The README now leads to the four operating guides under `docs/`. Earlier verification is linked from this checkpoint and stored under `docs/archive/`. Removed the original unzip instructions, which described the pre-authentication setup.

`python3 scripts/handoff_preflight.py` and `git diff --check` passed. All 29 relative Markdown links and heading anchors resolved. The Telegram and live provider gates below remain pending.

## Telegram research worker — 2026-11-30, Phnom Penh

The first Telegram client uses outbound polling and the same research service as the web workspace. Private Telegram IDs map to approved Scout members. The worker rechecks access before each outgoing reply and records its update cursor before starting research. A crash after that point can leave a reply incomplete. Members can deliberately resend the command. Implementation and staging setup are in [Telegram guide](docs/telegram.md).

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

**Release decision:** ready for staging UI review. Physical-device installation, live lower-tier Gemini parity, live Places and this revision on the deployed hostname remain unverified. For the live comparison, supply the approved staging configuration location and call cap, then run the cases in the [live testing guide](docs/live-testing.md) against the same source excerpts. No real accounts, production records, Sheets, DNS or tunnel routes were changed.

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
- Rollback: remove only the new `KAPPY_PUBLIC_ORIGIN` service line, daemon-reload and restart; public Host returns 400 again, local behavior restored, database unchanged. See the [pilot hostname instructions](docs/pilot.md#enabled-hostname-toolslyheangtech). **Next:** operator signs in at `https://tools.lyheang.tech/login` using the existing admin email/password; do not share credentials with the agent.

## Earlier verification

- [Early implementation checkpoints](docs/archive/early-checkpoints.md)
- [Local pilot smoke log](docs/archive/local-smoke-2026-11-29.md)
- [v0.2 verification](docs/archive/v0.2-verification.md)

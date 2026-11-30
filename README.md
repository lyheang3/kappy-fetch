# KAPPY Merchant Scout

The authenticated local pilot is now the default entry point. Follow [PILOT.md](PILOT.md)
for installation, private admin bootstrap, team invitations, service operation and
backup/recovery. The research/UI behavior below is retained from v0.2; demo mode
still requires app sign-in. Provider and tunnel validation remain separate gates.

A private, self-hosted prototype for KAPPY teammates to research prospective cafés and restaurants. It is separate from the merchant PWA. No outreach, app publishing or Google Sheet writes are wired in.

For private Telegram research, see the [bot architecture, offline preview and staging guide](TELEGRAM.md).

## Try it in demo mode

Requirements: Python 3.10+ and a browser. Install the pinned packages and bootstrap
the first admin as described in PILOT.md. Demo research needs no provider keys.

```sh
.venv/bin/python server.py
```

Open **http://127.0.0.1:8765** on the same machine. Select **Use sample list**, then **Research venues**. You can also paste a venue name, full Google Maps link, or one item per line. Review statuses and sources, pick a branch if asked, and export results for review. The app uses dated demo fixtures unless live search is configured; those snapshots are not current recommendations.

## Use a model running on your machine

Bring two separate local services:

1. A search endpoint that returns SearXNG-compatible JSON. Enable the JSON output format on your instance. See [SearXNG Search API](https://docs.searxng.org/dev/search_api.html).
2. An OpenAI-compatible local model endpoint, such as [Ollama's chat-completions route](https://docs.ollama.com/api/openai-compatibility), and a model that is already installed and running. The model receives limited public search evidence; it does not search the web itself.

Example configuration, with values to replace for your machine:

```sh
export KAPPY_SEARCH_URL=http://127.0.0.1:8080/search
export KAPPY_MODEL_URL=http://127.0.0.1:11434/v1/chat/completions
export KAPPY_MODEL_NAME=your-installed-model-tag
# Optional: export KAPPY_MODEL_API_KEY=...   # only if your endpoint requires it
.venv/bin/python server.py
```

A configured search service without a model can still show unverified source leads. Search is excerpt-based, so a result is only as useful as its evidence. A live result can still be unknown when the provider lacks a source, when branches cannot be separated, or when the model cannot extract a supported claim. Full Maps links are parsed as search hints; short links aren't expanded. Open such a link yourself and paste the expanded Maps URL or the exact name and address. Photos are source links unless an approved preview is available; don't copy them into KAPPY without checking rights.

## Customize the research workflow

- `prompts/research.md`: editable guidance for the local model.
- `RESEARCH_GUIDE.md`: source priority, what counts as a reviewable result, and a test checklist.
- `skill/kappy-venue-research/`: portable agent instructions, field rules and a batch validator.
- `tests/`: executable research and application tests.
- `public/`: the desktop and mobile UI. `research.py` and `server.py` run locally.

Run the included tests before changes go to the team:

```sh
python3 -m unittest discover -s tests -v
python3 skill/kappy-venue-research/scripts/check_batch.py --self-test
```

For an optional browser smoke test, start the app in demo mode, install Playwright and Chromium in your test environment, then run `node tests/test_browser.cjs`. Set `KAPPY_TEST_URL` if you changed the port.

## Keep it private before inviting teammates

The server binds to localhost. Default port: `8765`; change with `--port` or `KAPPY_PORT`.
App sign-in and member/admin checks are enforced server-side. The approved public
hostname is `https://tools.lyheang.tech`, configured through `KAPPY_PUBLIC_ORIGIN`.
`KAPPY_TRUSTED_ORIGINS` remains unused. See PILOT.md for HTTPS operation and rollback.

Run one teammate's batch under supervision first. Confirm exact branches, citations and official contact details before transferring anything into KAPPY's two-tab venue sheet. This app does not contact merchants or write to the sheet, and an export is not app-ready approval.

With the server running, `node tests/test_ui_dom.cjs` runs the dependency-free UI behavior checks (Node 18+). For a different port, set `KAPPY_TEST_ORIGIN`. See `TEST_REPORT.md` for verified coverage.

## Optional Google Maps photos (v0.2)

Without configuration, each matched branch links to Google Maps. To view photos inside Scout, enable the official Places API (New) with billing and a server-restricted key, review [Places API policies](https://developers.google.com/maps/documentation/places/web-service/policies), and set up the publicly accessible Terms of Use and Privacy Policy those policies require. Keep Scout itself private. The policy documents must include the appropriate Google terms and privacy links, and the operator needs to confirm applicable requirements before enabling live access.

```sh
export KAPPY_GOOGLE_PHOTOS=1
# Supply KAPPY_GOOGLE_PLACES_API_KEY from your server's secret store.
export KAPPY_GOOGLE_TERMS_URL=https://your-policy-host.example/terms
export KAPPY_GOOGLE_PRIVACY_URL=https://your-policy-host.example/privacy
.venv/bin/python server.py
```

The button is only on resolved result cards. One click checks Google Maps for one exact branch, then requests up to two photos. Requests may be billed; configure Google Cloud quotas and key restrictions before enabling. The photo panel shows author attribution and a direct Google Maps link for each displayed photo. It does not add Google content to venue records, CSV/JSON exports, a persistent application cache, Sheets, or the AI prompt. Closing/hiding clears visible images. A listing or photo may be old or user-submitted; verify source and reuse rights separately. Google Maps support is conditional on the response having the exact branch and a supported photo URL; if not, Scout links to Maps rather than guessing.

For a no-charge authenticated browser test with mock Google responses and intercepted
placeholder images, run `.venv/bin/python tests/run_pilot_browser.py` after installing
the browser dependencies in PILOT.md. Never run the mock server as a deployment.

For an authorized quota-capped Gemini endpoint and reference cases, see `LIVE_TEST.md`.

## Delivery handoff

For the authenticated Dell implementation, open [PILOT.md](PILOT.md) and [CHECKPOINT.md](CHECKPOINT.md).
The original kickoff and baseline remain available for reference. Publication is a
separate decision under the gates in CODEX_KICKOFF.md.

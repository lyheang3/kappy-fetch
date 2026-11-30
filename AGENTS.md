# Merchant Scout project instructions

Read `CODEX_KICKOFF.md`, `PROJECT_MEMORY.md`, and `CHECKPOINT.md` before changing code. Use the repo skills `$kappy-venue-research` and `$kappy-release-verification` for research behavior and release checks respectively. The person running this task is Zovera; this is an internal KAPPY prospecting tool, not the separate merchant PWA.

- Extend the tested v0.2 code, not a new project. Preserve Khmer/English name, batch and full Maps link input, branch disambiguation, evidence states, professional contacts, source links, optional live Maps previews, exports and the demo/test path.
- Preserve both worksheet views and stable `Record key` values from `fixtures/kappy-workbook.json`. Use a local fixture or isolated staging storage for tests. Do not write to the real Google Sheet, production KAPPY, or message prospects.
- Credential material must stay server-side outside the repo. Never read or modify the user's unrelated credentials, SSH or Cloudflare settings. Do not include secrets in output or logs. Use a supported, authorized Gemini endpoint supplied via server configuration. Do not substitute Codex-generated records for a live Gemini run or assume an unverified model ID.
- Keep the origin loopback-only. Do not expose the unauthenticated baseline, use an unauthenticated quick tunnel, change existing DNS/tunnel routes, port-forward a firewall, or publish to a hostname without an explicit user-approved destination and passed gates.
- Choose boring, maintained components and pinned, reproducible dependencies. Use smallest reversible steps. Write tests for every permission boundary. Keep existing data safe, and use test-only accounts and databases. Avoid unsafe permission changes to get unstuck.
- Keep `CHECKPOINT.md` updated with exact commands, outcomes, next step and blockers. Continue while useful reversible work remains; do not keep retrying denied/charged providers or claim 24/7 monitoring. Stop at a meaningful gated handoff if missing permission or availability prevents the remaining stage.
- Keep the portable venue research skill in `skill/` in sync with its repository copy in `.agents/skills/`. Run `python3 scripts/handoff_preflight.py` to check them and the workbook keys.

## Frontend changes

Use the semantic CSS variables in `public/styles.css` and the shared Django navigation in `scout/templates/navigation.html`. Keep the static demo and signed-in workspace on the same research markup. The shophouse illustration is decorative artwork. Venue photos belong only in the sourced photo sections.

Before handoff, run `.venv/bin/python tests/run_pilot_browser.py` with the pinned Playwright browser. It runs axe accessibility checks on the main screens and covers phone layouts, keyboard review, branch filtering, exports, account approval and the private PWA offline screen. Use the comparison cases in `docs/live-testing.md` when changing model behavior.

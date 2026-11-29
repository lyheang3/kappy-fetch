# Evidence needed for each gate

| Gate | Required evidence |
| --- | --- |
| Baseline preserved | Known-source test results; current intake, branch picker, public/contact evidence, photos and exports remain available; both fixture views share the same exact keys. |
| Authenticated local | Local admin bootstrap, approve/invite/deactivate, positive member path and negative guest/member/pending/disabled cases; logout and revocation; test database and auth recovery verified. No external exposure. |
| Restart-ready | Repeatable command or supervised user service. Confirm a restart and recheck ACLs, data and cookie/session behavior. Distinguish reboot persistence from a successful process restart. Backup and rollback tested with fixture data. |
| Live data | Only authorized, capped Gemini and search/Places paths; hand-checked scope and attribution. Separate live tests from simulated responses. Absent credentials are a blocker, not a pass. |
| Optional tunnel | Explicitly approved hostname, verified local auth first, secure tunnel mapping, outside anonymous request blocked, test member allowed, and narrow rollback. Cloudflare Access is an optional additional gate. |

Run `python3 scripts/handoff_preflight.py` before changes. Preserve required source links and record observed branch values, not invented facts. Keep a redacted test log with the release.

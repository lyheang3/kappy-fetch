# CI and Dell releases

Use the Mac checkout to edit, commit and open a pull request. GitHub Actions tests
the app and catalog using disposable databases. Once a change is merged, the
Dell can pull the exact `main` commit whose **push** run passed
[`kappy-ci.yml`](../.github/workflows/kappy-ci.yml). A green pull-request
run alone is not a deploy signal. The [GitHub workflow-runs API](https://docs.github.com/en/rest/actions/workflow-runs#list-workflow-runs-for-a-workflow) supplies the event, branch, commit and result used for the gate. Do not register the Dell as a GitHub runner,
put SSH credentials into Actions, or open a new port.

The Dell’s runtime files are separate from the Mac development checkout. A
systemd user timer checks GitHub over outbound HTTPS and restarts the existing
Telegram unit after a release switch. The web app is not switched by default.
Keep the existing private bot environment, catalog socket/configuration,
SQLite state, and PostgreSQL data out of Git. GitHub Actions uses fixtures,
not the real Telegram token, provider keys, team membership, or production data.

## GitHub setup

1. Merge the workflow only after its PR check passes. Confirm a separate green
   **push** run on `main` before enabling the Dell timer.
2. Restrict writes to `main`, require pull requests and the CI check, and
   restrict bypasses wherever your GitHub plan allows. See [protected branches](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches). Treat anyone who can
   change and merge code or the workflow as trusted to run code under the Dell’s
   app account. Have a second person review changes to deployment, workflow,
   dependency or migration files when possible.
3. Keep the repository and Actions runs readable to the Dell updater. This
   implementation uses the public GitHub REST API without a credential; changing
   the repository to private will stop unattended deploys. Do not make a
   repository public just to enable this. Design a separate read-only private
   authentication path before intentionally changing that setup.

## First activation on the Dell

Keep the timer disabled until the existing running bot, the baseline files and
the rollback path have been checked. Start from the exact reviewed release that
matches the running service, not necessarily today's `main`. The
initial cutover is a local operator action. Back up the SQLite state using Scout's
[pilot backup procedure](pilot.md#backup-and-recovery) and back up the dedicated
catalog PostgreSQL database separately; verify both restores in disposable
state. These backups may contain private data. Do not copy them into the repo.

Review the installed units and drop-ins locally before changing them. Do not
share token-bearing configuration or logs. Preserve the existing Telegram
environment and the catalog database requirement. Replacing the bot's code path
does not mean replacing its credentials, data, Cloudflare route, or web service.

From a clean copy containing the merged workflow and deploy files, run these on
the Dell as the same non-root user that owns the Telegram service. Verify that
the running service uses the current catalog checkout and the exact clean
commit you choose. If the actual runtime code isn't represented by a known Git
commit, stop and reconcile it first. Use that full 40-character commit in
place of `FULL_RUNNING_SHA` below.

```sh
cd "$HOME/kappy/kappy-fetch"
cdroot="$HOME/.local/share/kappy-scout-cd"
units="$HOME/.config/systemd/user"
install -d -m 0700 "$cdroot" "$cdroot/control"
install -m 0600 deploy/pull_release.py deploy/managed_entry.py "$cdroot/control/"
python3 "$cdroot/control/pull_release.py" stage-baseline FULL_RUNNING_SHA
python3 -m venv "$cdroot/.venv"
"$cdroot/.venv/bin/python" -m pip install -r "$cdroot/current/requirements-catalog.txt"
"$cdroot/.venv/bin/python" -m pip check
```

Use Python 3.11+ and the installed PostgreSQL client library, as the catalog
requires. Stop at any failed command. Confirm the baseline only created release
files. Then install the Telegram override and the timer files; enable the timer
only after the managed bot passes its first poll and the baseline chat test.

```sh
install -d -m 0700 "$units/kappy-telegram.service.d"
install -m 0644 deploy/zz-kappy-managed-telegram.conf "$units/kappy-telegram.service.d/"
install -m 0644 deploy/kappy-pull-release.service deploy/kappy-pull-release.timer "$units/"
systemctl --user daemon-reload
systemctl --user restart kappy-telegram.service
systemctl --user is-active kappy-telegram.service
```

Check the expected approved private chat with `/start`. Then run the updater
once in the foreground through the real unit, inspect its outcome, and only
enable the timer when both service and deploy checks pass:

```sh
systemctl --user start kappy-pull-release.service
journalctl --user -u kappy-pull-release.service -n 20 --no-pager
systemctl --user enable --now kappy-pull-release.timer
systemctl --user list-timers kappy-pull-release.timer
```

The timer normally checks about every 15 minutes. It does not start a stopped
or unhealthy bot on its own. Existing bot enablement and boot policy do not
change. If the first cutover fails, leave the timer off, remove **only**
`zz-kappy-managed-telegram.conf`, reload the user daemon and restart the
original Telegram unit. Keep the private release files and backups for review.

Do not install the optional web override unless you have confirmed the web and
bot currently run the same approved baseline and verified the web rollback.
If you opt in, install `zz-kappy-managed-web.conf` under
`kappy-scout.service.d`; use a private `~/.config/kappy-scout/deploy.env` with
`KAPPY_DEPLOY_WITH_WEB=1` and the exact existing HTTPS origin in
`KAPPY_DEPLOY_HEALTH_ORIGIN` (no trailing slash) when applicable. The default
local health port is 8765. No new Cloudflare settings are required. Keep the
web unchanged if the deployments are on different versions.


## Normal releases and rollback

- A candidate without a successful exact-`main` push run is not activated.
  A newer commit must pass its own checks. If GitHub is unavailable or the
  public API rate-limits the host, the bot stays on its current release.
- Dependency or schema changes require a supervised release and fresh tested
  backups. No unattended database migrations or database rollbacks are used.
  Wait for any in-flight updater to finish; disable the timer and stop
  managed services before the maintenance window. Prepare and rehearse the
  migration and restore on disposable copies of **both** databases. Record the
  currently running SHA, keep the entire managed release directory as a private
  backup, and recreate the managed root and venv at their original paths for the
  manually verified new baseline. Apply required migrations explicitly using
  the correct private service configuration and verify the new service before
  starting the timer. Never point old code at a schema it cannot use; database
  rollback or forward repair is a separate operator decision.
- After a code switch, verify both the service health and a private
  `/info WILD Phnom Penh` or `/start` smoke sent by an approved teammate.
  Do not use a billable test as an automated health check.
- To stop automatic releases, disable the timer, then inspect the service
  journal. A deliberate rollback should keep the timer off until the bad
  release is replaced or an operator explicitly decides to retry. Rollback is
  a code switch; it does not revert customer data, accounts or config.

```sh
systemctl --user stop kappy-pull-release.timer
# Default bot-only setup; leave the timer off on errors.
python3 "$HOME/.local/share/kappy-scout-cd/control/pull_release.py" rollback
```

For a web-enabled setup, use the same private deploy configuration for manual
rollback as the systemd updater. After review, run the same controller with
`resume` before re-enabling a halted timer. Rejected SHAs are not automatically
retried. Only the operator should replace the controller scripts after reviewing
the new control-plane code. Release archives are retained for rollback; review
disk usage and never remove `current` or `previous` targets.

# KAPPY Merchant Scout

<<<<<<< HEAD
Merchant Scout is a private KAPPY tool for researching prospective cafés and restaurants in Cambodia. Teammates can review sourced venue details, resolve branches, and export results. Any transfer into the venue workbook is manual.
=======
The optional [Phnom Penh venue catalog](CATALOG.md) adds reviewed district imports,
PostgreSQL search, and Telegram venue and photo menus.

The authenticated local pilot is now the default entry point. Follow [PILOT.md](PILOT.md)
for installation, private admin bootstrap, team invitations, service operation and
backup/recovery. The research/UI behavior below is retained from v0.2; demo mode
still requires app sign-in. Provider and tunnel validation remain separate gates.
>>>>>>> 4d9a511 (Add venue catalog and Telegram integration)

## Start with demo data

Follow the [pilot setup](docs/pilot.md#install-and-first-admin) to install dependencies and create the first admin. Start Scout and open the [local sign-in page](http://127.0.0.1:8765/login).

```sh
.venv/bin/python server.py
```

Sign in, select **Use sample list**, then **Research venues**. You can also paste a Khmer or English venue name or a full Google Maps link, one input per line. Demo research uses dated fixtures and needs no provider keys.

## Guides

| I want to | Guide |
| --- | --- |
| Review branches, sources, contacts, and exports | [Research workflow](docs/research.md) |
| Set up accounts, install the PWA, operate the Dell service, or restore a backup | [Pilot operations](docs/pilot.md) |
| Run a local Telegram preview or start a staging bot | [Telegram bot](docs/telegram.md) |
| Configure providers, compare models, or test Maps photos | [Live testing](docs/live-testing.md) |

## Development

Read [project instructions](AGENTS.md) before changing the code. The [release checkpoint](CHECKPOINT.md) records observed results and pending checks. See [verification commands](docs/pilot.md#verification) and the [editable research prompt](prompts/research.md).

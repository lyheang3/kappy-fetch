# Merchant Scout on Telegram

With the optional PostgreSQL catalog enabled, send `/start` for the search,
information-only, photos, and batches buttons. See [catalog setup](../CATALOG.md) for verified
branch choices, CSV briefs, and photo delivery. The original text workflow
described here also works without the catalog.

Approved teammates can send a venue name or full Google Maps link in a private chat. Replies use the same branch matching and evidence checks as the web workspace. Each matched brief includes the stable record key, checked date, sourced fields, professional contact purposes and available photo reference links. Teammates can open the web workspace for CSV/JSON exports or eligible opt-in Places previews. Telegram delivers text and links only.

## Preview one reply locally

From the repo root, use the pilot’s installed virtual environment. This command uses temporary state and the dated demo fixtures. It prints a reply to the terminal and needs no token or network access.

```sh
env -u KAPPY_SEARCH_URL KAPPY_STATE_DIR="$(mktemp -d)" \
  .venv/bin/python manage.py telegram_scout --preview '/research WILD Phnom Penh'
```

The preview returns one demo match for WILD Phnom Penh at 13Y St 830, BKK1, Phnom Penh, record key `wild-phnom-penh`. The business phone is labeled **Reservations**. The preview checks parsing, validation and reply formatting. It bypasses chat authentication, quotas and history writes.

| Chat input | Behavior |
| --- | --- |
| `/start` or `/help` | Show instructions for the approved member. |
| `WILD Phnom Penh` or `/research WILD Phnom Penh` | Research the venue in Phnom Penh, the default locality. Khmer text and full Maps URLs also work. |
| One venue per line | Research a batch within the shared intake limit. |
| `/near Siem Reap` followed by a newline and one or more venues | Use that locality for the whole request. |
| `WAT Chocolate` | In demo mode, returns both branches. Copy one offered command to research its exact address. |

## Worker and access

`getUpdates` → private sender check → server-side ID mapping → active Scout membership → shared research service → sourced plain-text replies via `sendMessage`. The worker checks the membership and its session generation again before each reply. Groups, bot senders and unmapped users receive no reply. The worker opens an outbound HTTPS connection, and the web origin can stay on loopback. Polling needs no new dependencies, public webhook, DNS record or tunnel route. [Telegram long polling](https://core.telegram.org/bots/api#getupdates)

The web app and worker share the same database limits and account-owned history when pointed at the same state directory. Demo runs save the fixture result. Live runs save metadata only. A live research brief sent to a user also travels through Telegram. Replies disable link previews and request Telegram’s content protection. [Telegram message delivery](https://core.telegram.org/bots/api#sendmessage)

The worker records the next update offset in its private, bot-specific cursor before running research. This favors at-most-once processing. A crash after the claim can leave a member with a partial or missing reply. They can resend the command deliberately. An interrupted run never triggers an automatic retry of the paid lookup. Stop the worker and web process before restoring a pilot backup. [Telegram update confirmation](https://core.telegram.org/bots/api#getupdates)

## Activate an approved staging bot

1. Prepare the migrated staging database and an active, approved test member using the [pilot setup](pilot.md). Point the worker’s `KAPPY_STATE_DIR` at that same private state directory.
2. Provide a dedicated staging bot token as `KAPPY_TELEGRAM_BOT_TOKEN` using the server’s private configuration outside the repo. Keep the token out of command arguments, logs and chat. Verify the test member’s numeric Telegram user ID and numeric Scout account ID before linking them.
3. Set `KAPPY_TELEGRAM_MEMBERS` in that configuration. Its JSON object maps a quoted Telegram user ID to an integer Scout account ID. For example, `{"123456789":7}` uses illustrative IDs. Each account maps to one Telegram identity. Restart the worker after changing the map.
4. Begin with demo research. For live research, configure the approved search and model endpoints and enforce the agreed spend cap at the provider. The database research quotas are shared by the web and bot. The model call counter is per process and resets on restart. [Provider setup and validation](live-testing.md)
5. Once the bot, destination and test member are approved for Telegram delivery, run the foreground worker with the command below.

   ```sh
   .venv/bin/python manage.py telegram_scout --poll
   ```

   In staging, look for `Starting Telegram polling in demo mode.` The worker checks that the database is readable and at least one mapped member is active and approved before contacting Telegram.

   Have the mapped member send `/research WILD Phnom Penh` in the bot’s private chat. Check the mode label, exact branch, citation links and reservations label. Stop with Ctrl-C. On a Telegram rate limit, denial, connection failure or polling conflict, the worker stops. Resolve the cause before restarting. A dedicated polling bot must have no existing webhook. [Telegram polling and webhooks](https://core.telegram.org/bots/api#getupdates)

Live Telegram delivery and live Gemini output require authorized staging verification. The local `--poll` integration test exercises the real command, cursor, approval check, demo research and reply serialization with Telegram HTTP responses simulated.

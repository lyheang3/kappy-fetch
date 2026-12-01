# Merchant Scout on Telegram

Send a Khmer or English venue name or a Google Maps link directly in the
private chat. **Start** shows **🔎 Research a venue**, **📍 Paste a Maps link**,
and **📷 Get photos**. For a batch, put one venue on each line. A short Google
Maps share link works if its public redirects lead to a supported full link.

The default **Full** search returns a compact venue card with Google Maps and
**More** buttons. Open **More** for **Contacts**, **Menu**, or **Other details**. Use **Research modes**
on the input screen for **Information only**, **Image only**, or **Custom**.
**Browse batches** appears there when the optional PostgreSQL catalog is enabled.
An ordinary catalog miss continues to public research. If several distinct
locations match, choose an address. A batch or district filter asks before
looking outside that filter. **Searching…** is temporary and updates at most
once during a second evidence pass. Back and Cancel apply while choosing or
entering a venue. Paste the venue again when a button expires.

Full sends up to three eligible storefront photos ahead of the result card.
Get photos sends just the photos or a short message if none can be verified.
Each attachment carries its credit and links to the source and permission.
Image attachments use the Pillow version pinned in `requirements-catalog.txt`.
A worker with only the base dependencies can still send the venue card.
Teammates can open the web workspace for CSV/JSON exports and opt-in Places
photo previews. [Catalog setup and photo approvals](../CATALOG.md)

## Preview one reply locally

From the repo root, use the pilot’s installed virtual environment. This command uses temporary state and the dated demo fixtures. It prints a reply to the terminal and needs no token or network access.

```sh
env -u KAPPY_SEARCH_URL -u KAPPY_AGENT_REACH_BIN KAPPY_STATE_DIR="$(mktemp -d)" \
  .venv/bin/python manage.py telegram_scout --preview '/research WILD Phnom Penh'
```

The preview returns a demo match for WILD Phnom Penh at 13Y St 830, BKK1, Phnom Penh. It shows opening and kitchen hours separately and labels the business phone **Reservations**. The preview exercises parsing and reply formatting with offline fixtures.

## Existing command shortcuts

| Chat input | Behavior |
| --- | --- |
| `/start` or `/help` | Show instructions for the approved member. |
| `/search` | Pick a catalog branch or search public pages. Full includes a brief CSV and a qualified photo when available. |
| `/info` and `/images` | Request text details or photos alone. |
| `/custom` | Select address, hours, menu and prices, business contact, images or amenities. Review the selection, choose Concise or Detailed, then tap Run or Cancel. |
| `/cancel` | Clear the active selection and its buttons. |
| `/research WILD Phnom Penh` | Research the venue in Phnom Penh, the default locality. Khmer text, full Maps URLs and newline batches also work. |
| `/near Siem Reap` followed by a newline and one or more venues | Use that locality for the whole request. |

## Optional Google Maps rating

Set `KAPPY_TELEGRAM_GOOGLE_RATINGS=1` in the private worker configuration only
when the Places API Enterprise lookup is approved and capped. Use the existing
Places API key, Terms URL and Privacy URL. The worker requests a rating only
for a live exact-branch result and shares the web Places request limits. The
rating is displayed with Google Maps attribution and excluded from exports and
stored history. [Places field billing](https://developers.google.com/maps/documentation/places/web-service/text-search#fieldmask) · [Attribution](https://developers.google.com/maps/documentation/places/web-service/policies)

## Worker and access

`getUpdates` → private sender check → server-side ID mapping → active Scout membership → shared research quotas → clean replies or attachments. The worker checks the membership and its session generation again before each reply. Groups, bot senders and unmapped users receive no reply. The worker opens an outbound HTTPS connection, and the web origin can stay on loopback. [Telegram long polling](https://core.telegram.org/bots/api#getupdates)

The web app and worker share the same database limits and account-owned history when pointed at the same state directory. Demo runs save the fixture result. Live runs save metadata only. A live research brief sent to a user also travels through Telegram. Replies disable link previews and request Telegram’s content protection. [Telegram message delivery](https://core.telegram.org/bots/api#sendmessage)

The worker records the next update offset in its private, bot-specific cursor before running research. This favors at-most-once processing. A crash after the claim can leave a member with a partial or missing reply. They can resend the command deliberately. An interrupted run never triggers an automatic retry of the paid lookup. Stop the worker and web process before restoring a pilot backup. [Telegram update confirmation](https://core.telegram.org/bots/api#getupdates)

## Public-page research providers

In the worker’s private staging environment, set `KAPPY_AGENT_REACH_BIN` to the absolute path of the Agent Reach executable installed under its service user. Version 1.6.1 was verified with `agent-reach version` and the public `web search --backend exa` and `web read --backend jina` channels. The worker gives each CLI invocation a temporary home and a minimal environment. [Official Agent Reach installation](https://github.com/Panniantong/Agent-Reach/blob/main/docs/install.md)

`KAPPY_SEARCH_URL` is optional for Telegram. It points to a SearXNG JSON search endpoint for fallback discovery. The worker reads reachable public HTTPS pages when Agent Reach reading is unavailable. Keep `KAPPY_MODEL_URL`, `KAPPY_MODEL_NAME`, `KAPPY_MODEL_API_KEY` and `KAPPY_MODEL_MAX_CALLS` in server-side configuration. The model receives readable text, selected field names and internal evidence identifiers.

The default request budget is 55 seconds per venue. `KAPPY_ONBOARDING_SECONDS` accepts 15–90 seconds. Each lookup allows two discovery passes, up to three page reads per pass and up to two model calls within the existing process cap. Image-only uses discovery and curated or qualifying public photo metadata without a model call.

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

   Have the mapped member open the private chat and send *WILD Phnom Penh*. Check the exact branch, then open **More → Contacts** for Reservations. Stop with Ctrl-C. If a member blocks the bot, the worker continues serving the other chats. A Telegram rate limit, polling denial, connection failure or polling conflict stops the worker. Resolve the cause before restarting. A dedicated polling bot must have no existing webhook. [Telegram polling and webhooks](https://core.telegram.org/bots/api#getupdates)

Live Telegram delivery and live Gemini output require authorized staging verification. The local `--poll` integration test exercises the real command, cursor, approval check, demo research and reply serialization with Telegram HTTP responses simulated.

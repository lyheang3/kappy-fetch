# Phnom Penh venue catalog

On this homeserver the live Telegram worker runs from `/home/lyh/kappy/kappy-fetch`.
Send `/start` in the approved private chat to display the catalog buttons. The
installed database unit and Telegram drop-in match the templates in `deploy/`.
Only the Telegram worker loads `~/.config/kappy-scout/catalog.env`; the existing
bot token and member map remain in `~/.config/kappy-scout/.env`.

Scout's accounts, quotas, and research history still use SQLite. The optional catalog uses a
dedicated PostgreSQL database and the `pg_trgm` extension. Enable it for the Telegram
worker and operator commands with a private environment file. Leaving the catalog
database name unset preserves the original bot and web behavior.

## Staging database

Provision a dedicated, maintained PostgreSQL server bound to loopback or a private
Unix socket. Use a separate database and a nonsuperuser owner for the catalog.
Do not use a database shared with another application. Use Python 3.11 or newer
for the optional catalog dependencies. Install the pinned Scout
dependencies and create/verify the schema from a staging checkout:

```sh
.venv/bin/python -m pip install -r requirements-catalog.txt
.venv/bin/python manage.py migrate --database catalog
.venv/bin/python manage.py migrate
.venv/bin/python manage.py check --database catalog
```

Set `KAPPY_CATALOG_DB_NAME`, `KAPPY_CATALOG_DB_HOST`, `KAPPY_CATALOG_DB_PORT`,
`KAPPY_CATALOG_DB_USER`, and, for password auth, `KAPPY_CATALOG_DB_PASSWORD` in a
private environment file outside Git. For staging, set `KAPPY_STATE_DIR` to a
disposable state directory and use temporary approved test accounts. Keep SQLite
and PostgreSQL backups separate. Use a custom-format `pg_dump` and restore it
with `pg_restore` into a fresh database before pointing a worker at it. Deploy
only after migration, restore, and one authorized private bot smoke test pass.
The isolated staging checkout includes a private `test-results/bkk-official.dump`
containing only two first-party venue records and the catalog schema. Use
`pg_restore --exit-on-error --no-owner --no-acl -d DATABASE test-results/bkk-official.dump`
against a fresh catalog database to reproduce the seed. Skip this restore if
you prefer to import and approve the JSON below.
If the catalog must be rolled back, remove the catalog environment setting and
restart the worker. Existing research commands keep working, and catalog data
remains in PostgreSQL.

## Boeung Keng Kang collection

1. Get a dated Cambodia extract from [Geofabrik](https://download.geofabrik.de/asia/cambodia/)
   and an independently checked polygon for the district. Run
   `sh scripts/catalog_district.sh cambodia.osm.pbf bkk-boundary.geojson bkk-intake`
   with Osmium installed. Verify the district on review, especially records at its
   edges. The extract is a source of leads and can omit real venues.
2. Import the generated GeoJSON as pending leads. Keep OpenStreetMap provenance
   and attribution with the dataset. Do not upload it to Sheets or treat it as a
   cleared public export. [OpenStreetMap data license](https://www.openstreetmap.org/copyright)

```sh
.venv/bin/python manage.py venue_catalog import bkk-intake/leads.geojson \
  --format osm --batch bkk-20261130-01 --district boeung-keng-kang \
  --source 'OpenStreetMap via Geofabrik, review provenance.sha256' --date 2026-11-30
.venv/bin/python manage.py venue_catalog queue --batch bkk-20261130-01 > review.csv
```

Use a new batch key and `--offset 100`, then 200 and so on, for the next pages of
the same snapshot. An identical rerun is safe. For independent, permitted sources
use `--format json` with up to 100 objects containing `source_id`, `name`,
`address`, `category`, `source_url`, and optional `aliases` (a list).
Namespace source IDs per provider. In staging, `--format fixture` reads the existing
twelve-key workbook snapshot without editing either worksheet. Treat it as dated test data.
For a small first-party starting batch, use `fixtures/bkk-official-seed.json`
with `--format json`. Its WAT BKK1 and WILD Phnom Penh rows each link to the official
branch page. Review and approve each row to make it searchable.

Before approving, compare the exact district, street and storefront or independently
verified location against a venue-owned page or corroborating permitted evidence.
Names alone never establish a duplicate. Use the queue's numeric lead ID:

```sh
.venv/bin/python manage.py venue_catalog review 1 --new stable-branch-key \
  --address 'Verified branch address' --evidence 'https://venue.example/branch' \
  --note 'Checked the location on the official branch page'
```

Use `--link existing-branch-key` for the same physical branch or `--reject` for
irrelevant leads. Retain uncertain leads in the queue. Assign a verified chain with
`venue_catalog brand`, using an operator-chosen brand key and official evidence
that ties the branch to that brand. Close a confirmed closure with
`venue_catalog close`. A newer source or a conflicting lead cannot silently
overwrite the approved branch. For a bounded review aid, use
`venue_catalog enrich --batch bkk-20261130-01 --limit 5` with the authorized
provider environment. It prints candidate results for review and does not make
approval decisions. Each run consumes configured provider quota. Enforce a total
cap at the gateway as the existing process cap resets between invocations.

## Telegram and photos

- `/start` shows **Research a venue**, **Paste a Maps link**, and **Get photos**
  in approved private chats. **Research modes** includes **Browse batches**.
  `/search NAME | district=boeung-keng-kang | batch=bkk-20261130-01`
  searches by name or alias. `/maps FULL_URL` also looks up an allowed stored
  Place ID when the full URL contains one. Unsupported links can be retried with
  a name and street. `/batches` lists the most recent eight reviewed batches.
- Choosing a branch runs the Telegram public-page research pipeline. The normal
  flow returns a compact card with available storefront photos. The `/search`
  shortcut can still send a CSV brief for the selected address.
- `/info NAME` uses the same catalog and branch confirmation and replies with
  sourced text only. It skips CSV, image search, and photo delivery.
- `/images NAME` uses public image discovery without a model call. A Telegram
  attachment requires a reviewed catalog reference or Wikimedia Commons
  metadata that identifies the storefront, branch, creator and supported license.
  Public images from social networks and other pages can be discovery leads.
- Register a photo with `venue_catalog photo BRANCH --source PAGE --image HTTPS_IMAGE
  --credit CREDIT --permission LICENSE_OR_PERMISSION_PAGE --license LICENSE`.
  The operator must verify that the photo shows the exact branch's storefront or
  exterior, with a confirmed creator, URL and copyright permission. Supported values are `cc0`, `cc-by-4.0`,
  `owner-permission`, and `owner-preview`. Record `owner-preview` for documented
  in-chat preview permission. The bot labels preview rights and includes named
  attribution and license or permission buttons with the photo. The brief CSV
  contains venue details only.
  Use `venue_catalog photo-revoke BRANCH --image HTTPS_IMAGE` to stop delivery
  when authorization changes, including previously issued photo buttons.
  Scout streams authorized photos into memory, validates and re-encodes them,
  and does not store the bytes or Telegram file IDs. Photo delivery through
  Telegram still sends the bytes to Telegram.

Selection buttons expire after 15 minutes and are consumed before use, including
when a provider fails. A process restart expires outstanding selections. Live
catalog research results keep only their existing history metadata. The catalog
stores independently reviewed branch data, with no raw Maps listings or photos.

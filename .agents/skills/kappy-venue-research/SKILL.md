---
name: kappy-venue-research
description: Resolve and research Cambodian restaurant and café branches for KAPPY prospecting with public evidence, safe contact attribution, verification states, and stable record IDs.
---

# KAPPY venue research

This skill supports KAPPY, a venue discovery, deals and loyalty app. Use for prospective merchant research, not outreach or publishing.

1. Accept one name or full Maps link per line. Ask for city or neighborhood only when needed; default to Phnom Penh. Accept Khmer and English names, and use public exact-branch sources or a local search adapter. If the input matches more than one location, present candidates with address and ask which one.
2. Prefer exact venue-owned pages, then corroborated public sources. Keep same-scope conflicts, separate the service windows, and leave missing or stale assertions as unverified. Read [field and publication checks](references/evidence.md) for rules for hours, pricing, photos, amenities and KAPPY offers.
3. Record one exact branch per stable key. Include a field-level source, check date and scope with every material claim. Attribute owner or manager names only when publicly and explicitly published in that business capacity. Prefer official business contacts; no private contact inference.
4. Return reviewable rows and source links. Reuse photos only with documented permission. Do not message venues or write to customer-facing production. Store only in a destination the user has authorized. If updating the KAPPY quick and comprehensive views, match the existing branch ID and address and maintain one-to-one rows.

The host app's editable model instructions are in `prompts/research.md` at the project root. For batch validation, run `python3 scripts/check_batch.py --self-test` from this skill folder; the check guards structure, not whether a public source is correct.

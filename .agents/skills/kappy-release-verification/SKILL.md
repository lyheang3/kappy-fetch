---
name: kappy-release-verification
description: Build and verify Merchant Scout pilot readiness on the Ubuntu Dell, including member/admin auth, restart safety, evidence checks, and optional Cloudflare handoff.
---

# Merchant Scout release verification

Use the gates in [release gates](references/release-gates.md). Start from the existing fixture and unit checks, then test actual browser and app entry points. Record commands, pass counts, negative cases and blockers in `CHECKPOINT.md`.

Keep the origin loopback-only until app authentication and role checks are verified and Zovera explicitly approves the tunnel hostname. Bootstrap privately; never use the real admin password or live invite token as a test fixture. Keep production, outreach and the merchant PWA out of scope. A demo, authenticated local pilot, live provider validation and tunnel validation are separate milestones.

Work through reversible blockers independently. Stop rather than expose an unauthenticated service, bypass a platform restriction, or fabricate a test success. Do not start a permanent job or consume real provider quota without the necessary configured access and limits.

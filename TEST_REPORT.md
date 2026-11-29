# Verification summary: v0.2

- 27 Python tests passed: existing branch and server cases, simulated search/model HTTP, opt-in Google Places exact-branch behavior, missing photo/source handling, scoped ephemeral API response, and model call cap/credential guards.
- 10 portable skill fixtures passed.
- Actual loopback HTTP and JavaScript DOM checks passed for batch input, branch resolution, evidence, and exports.
- Real Chromium desktop/mobile smoke passed: name and full Maps input, branch disambiguation, export, unknown result, and mobile layout.
- Real Chromium Maps photo UI test passed using isolated mocked Places API and placeholder images: no prefetch, no photo on ambiguous branch, exact branch selection, author/source link, hide, no photo URLs in downloads, and fallback on mobile.
- Live public website spot checks confirmed WAT's two branches, Pizza 4P’s official branch directory, and WILD's distinction between reservations and other inquiries. Those checks are reference evidence, not live provider integration.
- No actual Gemini generation or paid Google Places request was made. Verify your authorized Gemini endpoint, exact model ID, search adapter, and separately configured Places key in your own deployment/test environment.

Current local pilot verification: see [LOCAL_SMOKE_LOG.md](LOCAL_SMOKE_LOG.md) and
[CHECKPOINT.md](CHECKPOINT.md). The report above records the original v0.2 baseline.

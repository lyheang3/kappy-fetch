# First private live test

The application does the fetching and checks inputs on its own host, then sends only public venue input and source snippets to your configured model. The demo and test provider do not use a real AI. The live run uses your Gemini endpoint, not a Dot model.

## Configure without sharing secrets

After revoking any token that was posted in a chat, create a scoped, revocable test token in a service you are authorized to operate. Set `KAPPY_MODEL_API_KEY` on the machine that runs Scout using your usual secret store or a private environment variable. Do not put the token in a URL, ZIP, prompt, browser environment or Git.

```sh
export KAPPY_SEARCH_URL=http://127.0.0.1:8080/search
export KAPPY_MODEL_URL=https://your-gemini-proxy.example/v1/chat/completions
export KAPPY_MODEL_NAME=exact-configured-gemini-model-id
export KAPPY_MODEL_MAX_CALLS=5   # Example local test cap; set it to the lower agreed limit.
.venv/bin/python server.py
```

Confirm the service is authorized to broker requests to the model. The supported test protocol is OpenAI-compatible JSON over HTTPS with a Bearer credential; no Antigravity account tokens, session files or credential extraction. Model request caps are local to each server process and reset on restart, so also enforce a cap on the provider side. The runtime limits the model output response and rejects malformed or unsupported claims. Use a separate Places key for optional Google Maps photos, if authorized.

First validate your search endpoint with `/search?q=some+venue&format=json` from the Scout host. If SearXNG returns 403, check that JSON is enabled before debugging the AI. Then test a single small Gemini response with the provider’s supported client before a batch. Both providers must be configured for live extraction.

## Cases (public reference evidence)

| Input | Expected disposition |
| --- | --- |
| Pizza 4P’s Phnom Penh | Two distinct official branches, BKK1 and 313 Quayside, or abstain if the excerpts do not substantiate both. [Directory](https://pizza4ps.com/kh/location/) |
| Pizza 4P’s បឹងកេងកង១ | Match #10 Street 360, not the riverside branch. Public phone is reservations, not a verified partnership contact. [Official branch](https://pizza4ps.com/kh/location/706/?lang=khmer) |
| https://www.google.com/maps/search/?api=1&query=WILD+Phnom+Penh+Street+830 | Match 13Y Street 830. Distinguish reservations from press/collaboration and don't infer a local manager from company founders. [Contact page](https://wild-restaurants.com/contact/) |
| Nik the Greek, BKK1 | Official existing-partner branch at #64ZB Street 360; don't assume the deal is currently redeemable. [KAPPY listing](https://kappy-app.com/places/nik-the-greek/) |

Review branch matches and follow citations before exporting. Repeat a known branch with its Maps link to check IDs; the export is input-oriented, so flag or remove duplicate IDs before any manual sheet transfer. A record without enough exact evidence is a valid abstention. Test Google Maps photos separately after the base search/model path is working.

## Comparing a lower-tier model

Run `python3 -m unittest discover -s tests -p test_research.py -v` for the offline contract. The fixtures check that quoted and numeric source IDs produce identical records, changing the model’s branch order preserves the picker, and unreadable output keeps the source links for manual review.

To compare live models, configure staging as above. Set `KAPPY_MODEL_NAME` to the approved reference model and `COMPARISON_MODEL_ID` to the other approved ID on that endpoint. The following command fetches the excerpts once per venue and gives each model the same prompt, locality and excerpts.

```sh
.venv/bin/python compare_models.py --with-model "$COMPARISON_MODEL_ID" \
  "Pizza 4P’s Phnom Penh" "Pizza 4P’s បឹងកេងកង១"
```

These two cases require room for four model calls. All four reference cases require room for eight in one run. Choose a smaller set if needed to stay within the approved cap. Repeated command invocations start a new process, so enforce the total allowance at the provider. A provider failure stops the command.

Each JSON line contains one case with its shared public excerpts, validated outputs and changed fields. A case with no search evidence costs zero model calls. If both models abstain, the report records that neither validated a branch. Review branch addresses, record keys, citations and missing fields against the excerpts. Agreement on a wrong branch is still a failure.

### Compare Telegram extraction on frozen pages

Save a local JSON array with up to ten cases. Each case needs `input` (a venue name or full Maps listing URL) and `sources` (up to six independently permitted public HTTPS pages). Each source needs a unique integer `id`, a `url` and the captured page text as `snippet`. The optional `locality` defaults to Phnom Penh. Put independently reviewed outcomes such as the correct branch address, supported hours or expected abstention in an `expected` object. The script includes those notes in the report without sending them to either model.

With the approved proxy, operator-selected baseline and sufficient call cap configured, run:

```sh
.venv/bin/python compare_models.py --telegram-cases /path/to/frozen-cases.json \
  --with-model gemini-4-hydrogen-high
```

Five cases with captured evidence need room for ten model calls. The CLI uses the exact configured aliases, the same Telegram extraction policy and page text for both models, and the normal Telegram evidence validator. It makes no discovery or photo calls. Each result includes elapsed milliseconds, candidate JSON validity and token counts when the proxy reports them. Review exact branch identity, supported fields and correct abstention against the expected notes. To measure fetching depth separately, use the same model on two snapshots of a case, one with the first-pass sources and one including the additional permitted sources.


## Local provider example

Use a SearXNG-compatible endpoint with JSON enabled and a running local model with an OpenAI-compatible API. Use the installed model ID and a cap appropriate for your test.

```sh
export KAPPY_SEARCH_URL=http://127.0.0.1:8080/search
export KAPPY_MODEL_URL=http://127.0.0.1:11434/v1/chat/completions
export KAPPY_MODEL_NAME=your-installed-model-tag
export KAPPY_MODEL_MAX_CALLS=5
.venv/bin/python server.py
```

Without a configured model, search can surface unverified source leads. [SearXNG Search API](https://docs.searxng.org/dev/search_api.html) · [Ollama API compatibility](https://docs.ollama.com/api/openai-compatibility)

## Optional Google Maps photos

Without configuration, each matched branch links to Google Maps. To view photos inside Scout, enable the official Places API (New) with billing and a server-restricted key, review [Places API policies](https://developers.google.com/maps/documentation/places/web-service/policies), and set up the publicly accessible Terms of Use and Privacy Policy those policies require. Keep Scout itself private. The policy documents must include the appropriate Google terms and privacy links, and the operator needs to confirm applicable requirements before enabling live access.

```sh
export KAPPY_GOOGLE_PHOTOS=1
# Supply KAPPY_GOOGLE_PLACES_API_KEY from your server's secret store.
export KAPPY_GOOGLE_TERMS_URL=https://your-policy-host.example/terms
export KAPPY_GOOGLE_PRIVACY_URL=https://your-policy-host.example/privacy
.venv/bin/python server.py
```

The button is only on resolved result cards. One click checks Google Maps for one exact branch, then requests up to two photos. Requests may be billed; configure Google Cloud quotas and key restrictions before enabling. The photo panel shows author attribution and a direct Google Maps link for each displayed photo. It does not add Google content to venue records, CSV/JSON exports, a persistent application cache, Sheets, or the AI prompt. Closing/hiding clears visible images. A listing or photo may be old or user-submitted; verify source and reuse rights separately. Google Maps support is conditional on the response having the exact branch and a supported photo URL; if not, Scout links to Maps rather than guessing.

For a no-charge authenticated browser test with mock Google responses and intercepted
placeholder images, run `.venv/bin/python tests/run_pilot_browser.py` after installing
the [browser test dependencies](pilot.md#verification). Never run the mock server as a deployment.

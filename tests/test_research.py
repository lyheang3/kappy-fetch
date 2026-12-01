import json
import os
import unittest
from unittest.mock import patch

from research import MAX_BATCH, ProviderError, config, parse_input, research


class DemoResearchTests(unittest.TestCase):
    def test_existing_workbook_branch_ids_are_reused_only_at_exact_address(self):
        from pathlib import Path
        from research import _id_for
        rows = json.loads((Path(__file__).resolve().parents[1] / "fixtures/kappy-workbook.json").read_text())["sheets"][0]["rows"]
        for row in rows:
            with self.subTest(key=row["Record key"]):
                for address in (row["Branch address"], row["Branch address"] + ", " + row["Neighborhood"] + ", " + row["City"]):
                    self.assertEqual(_id_for(row["Venue"], address), row["Record key"])
                self.assertNotEqual(_id_for(row["Venue"], "#999 Street 999, Phnom Penh"), row["Record key"])
                self.assertNotEqual(_id_for(row["Venue"], row["Branch address"] + ", Siem Reap"), row["Record key"])

    def setUp(self):
        self.env = patch.dict(os.environ, {}, clear=True)
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_ambiguous_brand_and_candidate_selection(self):
        a = research(["WAT Chocolate"])["results"][0]
        self.assertEqual(a["status"], "ambiguous")
        self.assertEqual(len(a["candidates"]), 2)
        self.assertNotIn("venue", a)
        for c in a["candidates"]:
            row = research([c["query"]])["results"][0]
            self.assertEqual(row["status"], "matched")
            self.assertEqual(c["address"], row["venue"]["address"])

    def test_local_maps_and_khmer_alias(self):
        a = research(["https://www.google.com/maps/place/BROWN+Roastery+BKK/",
                      "ប្រោន បឹងកេងកង", "https://maps.app.goo.gl/short"])["results"]
        self.assertEqual(a[0]["venue"]["id"], a[1]["venue"]["id"])
        self.assertEqual(a[2]["status"], "unverified")
        self.assertIn("full Google Maps URL", a[2]["message"])

    def test_unsafe_or_unrelated_input_not_fetched(self):
        targets = ["https://www.google.com.evil.test/maps/place/WAT", "https://127.0.0.1/a",
                   "https://user@www.google.com/maps/place/WAT", "file:///etc/passwd"]
        with patch("research._request_json") as fetch:
            self.assertTrue(all(r["status"] == "unverified" for r in research(targets)["results"]))
            fetch.assert_not_called()

    def test_input_validation_and_unknown(self):
        self.assertEqual(config()["mode"], "demo")
        self.assertEqual(research(["A venue not in the fixture"])["results"][0]["status"], "unverified")
        with self.assertRaises(ValueError):
            research(["WILD"] * (MAX_BATCH + 1))
        with self.assertRaises(ValueError):
            research([{}])
        with self.assertRaises(ValueError):
            research(["WAT"], 100)

    def test_explicit_wrong_street_does_not_match_demo_fixture(self):
        a = research(["BROWN Roastery BKK, Street 500", "WAT Chocolate, #64 St 999",
                      "WAT Chocolate, #360 Street 64"])["results"]
        self.assertTrue(all(row["status"] == "unverified" for row in a))

    def test_swapped_house_and_street_keep_distinct_record_keys(self):
        from research import _id_for
        left, right = "#64 Street 360, BKK1, Phnom Penh", "#360 Street 64, BKK1, Phnom Penh"
        for name in ("WAT Chocolate Store & Café", "A new venue"):
            self.assertNotEqual(_id_for(name, left), _id_for(name, right))

    def test_public_professional_contacts_and_photo_rights(self):
        r = research(["Nik the Greek", "Baitong Cafe"])["results"]
        self.assertEqual(r[0]["venue"]["contacts"][0]["name"], "Nik")
        self.assertEqual(r[0]["venue"]["contacts"][0]["channel"], "Professional identity")
        self.assertFalse(r[1]["venue"]["contacts"])
        self.assertTrue(all("previewUrl" not in photo and "not verified" in photo["rights"]
                            for row in r for photo in row["venue"]["photos"]))

    def test_maps_query_parse(self):
        self.assertEqual(parse_input("https://maps.google.com/?q=Namaste+India+BKK"), ("maps", "Namaste India BKK"))
        self.assertEqual(parse_input("https://www.google.com/maps/search/?api=1&query_place_id=ChIJ"), ("short", ""))
        self.assertEqual(parse_input("https://www.google.com/maps/search/?api=1&query=11.55,104.92"), ("short", ""))


MOCK_SOURCE = {
    "url": "https://merchant.test/site",
    "title": "Example Cafe BKK1",
    "content": "Example Cafe BKK1 is at #100 Street 33, BKK1, Phnom Penh. "
               "Opening hours: daily 07:00 to 20:00. Reservations phone: +855 12 345 678. "
               "Owner Jane Doe welcomes diners. Photo gallery of the café. "
               "For our private owner phone call +855 98 765 432. "
               "Doggy Day event: dogs welcome on Saturday. "
               "Pickup hours: 09:00 to 18:00. "
               "Reservations email: bookings@merchant.test."
}
MOCK_CANDIDATE = {
    "source_id": 1, "name": "Example Cafe BKK1", "address": "#100 Street 33, BKK1, Phnom Penh",
    "claims": [
        {"field": "regular_hours", "value": "07:00 to 20:00", "quote": "Opening hours: daily 07:00 to 20:00", "source_id": 1},
        {"field": "pickup_hours", "value": "09:00 to 18:00", "quote": "Pickup hours: 09:00 to 18:00", "source_id": 1},
        {"field": "regular_hours", "value": "09:00 to 18:00", "quote": "Pickup hours: 09:00 to 18:00", "source_id": 1},
        {"field": "pets", "value": "dogs welcome", "quote": "Doggy Day event: dogs welcome on Saturday", "source_id": 1},
        {"field": "price_examples", "value": "$5", "quote": "Opening hours: daily 07:00 to 20:00", "source_id": 1},
        {"field": "partner", "value": "KAPPY partner", "quote": "KAPPY partner", "source_id": 99},
    ],
    "contacts": [
        {"channel": "business_phone", "value": "+855 12 345 678", "quote": "Reservations phone: +855 12 345 678", "source_id": 1},
        {"channel": "business_phone", "value": "+855 98 765 432", "quote": "For our private owner phone call +855 98 765 432", "source_id": 1},
        {"channel": "professional_name", "value": "Jane Doe", "role": "Owner", "quote": "Owner Jane Doe welcomes diners", "source_id": 1},
        {"channel": "professional_name", "value": "Invented Doe", "role": "Owner", "quote": "Owner Invented Doe welcomes diners", "source_id": 1},
        {"channel": "business_email", "value": "bookings@merchant.test", "quote": "Reservations email: bookings@merchant.test", "source_id": 1},
    ],
    "photos": [{"source_id": 1, "quote": "Photo gallery of the café", "previewUrl": "https://untrusted.test/image.jpg"}]
}

def model_response(*candidates):
    return {"choices": [{"message": {"content": json.dumps({"candidates": candidates})}}]}

class ConfiguredResearchTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {
            "KAPPY_SEARCH_URL": "http://localhost:8080/search",
            "KAPPY_MODEL_URL": "http://localhost:11434/v1/chat/completions",
            "KAPPY_MODEL_NAME": "local-test", "KAPPY_OFFICIAL_DOMAINS": "merchant.test",
            "KAPPY_MODEL_API_KEY": "test-value",
        }, clear=True)
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_live_contract_authoritative_fields_and_validation(self):
        with patch("research._request_json", side_effect=[{"results": [MOCK_SOURCE]}, model_response(MOCK_CANDIDATE)]) as req:
            result = research(["Example Cafe BKK1"])
        self.assertEqual(result["mode"], "live")
        v = result["results"][0]["venue"]
        by = {f["label"]: f for f in v["fields"]}
        self.assertEqual(by["Walk-in hours"]["value"], "07:00 to 20:00")
        self.assertEqual(by["Pickup hours"]["value"], "09:00 to 18:00")
        self.assertEqual(by["Pet policy"]["status"], "not_verified")
        self.assertEqual(by["KAPPY partner"]["status"], "not_verified")
        self.assertNotIn("Price examples", by)
        self.assertEqual([c["value"] for c in v["contacts"]],
                         ["+855 12 345 678", "Public professional listing", "bookings@merchant.test"])
        self.assertEqual([c["role"] for c in v["contacts"]], ["Reservations", "Owner", "Reservations"])
        self.assertNotIn("previewUrl", v["photos"][0])
        self.assertIn("http://localhost:8080/search?", req.call_args_list[0].args[0])
        self.assertEqual(req.call_args_list[1].args[0], os.environ["KAPPY_MODEL_URL"])
        self.assertEqual(req.call_args_list[1].args[2], "test-value")
        self.assertNotIn(os.environ["KAPPY_MODEL_API_KEY"], json.dumps(result))

    def test_with_search_only_returns_unverified_links(self):
        with patch.dict(os.environ, {"KAPPY_MODEL_NAME": ""}), patch("research._request_json", return_value={"results": [MOCK_SOURCE]}) as req:
            row = research(["Example Cafe BKK1"])["results"][0]
        self.assertEqual(row["status"], "unverified")
        self.assertEqual(row["sources"][0]["url"], MOCK_SOURCE["url"])
        self.assertEqual(req.call_count, 1)

    def test_equivalent_model_formats_keep_the_same_grounded_record(self):
        candidate = json.loads(json.dumps(MOCK_CANDIDATE))
        for item in [candidate, *candidate["claims"], *candidate["contacts"], *candidate["photos"]]:
            item["source_id"] = str(item["source_id"])
        fenced = model_response(candidate)
        message = fenced["choices"][0]["message"]
        message["content"] = "```json\n" + message["content"] + "\n```"
        replies = [{"results": [MOCK_SOURCE]}, model_response(MOCK_CANDIDATE),
                   {"results": [MOCK_SOURCE]}, fenced]
        with patch("research._request_json", side_effect=replies):
            first, second = research(["Example Cafe BKK1"] * 2)["results"]
        self.assertEqual(first["status"], "matched")
        self.assertEqual(first, second)

    def test_unusable_model_output_preserves_source_leads_and_next_row(self):
        malformed = {"choices": [{"message": {"content": '{"candidates": ['}}]}
        replies = [{"results": [MOCK_SOURCE]}, malformed,
                   {"results": [MOCK_SOURCE]}, model_response(MOCK_CANDIDATE)]
        with patch("research._request_json", side_effect=replies) as req:
            bad, good = research(["Example Cafe BKK1"] * 2)["results"]
        self.assertEqual(bad["status"], "unverified")
        self.assertNotIn("venue", bad)
        self.assertEqual(bad["sources"], [{"title": MOCK_SOURCE["title"], "url": MOCK_SOURCE["url"]}])
        self.assertEqual(good["status"], "matched")
        self.assertEqual(req.call_count, 4)

    def test_branch_choices_are_stable_across_model_order_and_address_selection(self):
        other = {"source_id": 2, "name": "Example Cafe Riverside", "address": "#20 Street 4, Riverside, Phnom Penh"}
        source = {"title": other["name"], "content": other["address"], "url": "https://merchant.test/riverside"}
        sources = {"results": [MOCK_SOURCE, source]}
        replies = [sources, model_response(MOCK_CANDIDATE, other), sources, model_response(other, MOCK_CANDIDATE)]
        with patch("research._request_json", side_effect=replies):
            first, second = research(["Example Cafe"] * 2)["results"]
        self.assertEqual(first["status"], "ambiguous")
        self.assertEqual(first["candidates"], second["candidates"])
        self.assertEqual(len(first["candidates"]), 2)
        choice = first["candidates"][1]
        with patch("research._request_json", side_effect=[sources, model_response(other, MOCK_CANDIDATE)]):
            selected = research([choice["query"]])["results"][0]
        self.assertEqual(selected["status"], "matched")
        self.assertEqual(selected["venue"]["address"], choice["address"])

    def test_missing_exact_address_abstains(self):
        bad = dict(MOCK_CANDIDATE, address="#99 Street 34, BKK1, Phnom Penh")
        with patch("research._request_json", side_effect=[{"results": [MOCK_SOURCE]}, model_response(bad)]):
            row = research(["Example Cafe BKK1"])["results"][0]
        self.assertEqual(row["status"], "unverified")

    def test_rejects_unrelated_brands_and_distinguishes_khmer_vowels(self):
        for query, name in (("Q Specialty Coffee", "CUP Specialty Coffee"), ("ហាង កា", "ហាង កី")):
            source = dict(MOCK_SOURCE, title=name)
            candidate = dict(MOCK_CANDIDATE, name=name)
            with self.subTest(query=query), patch("research._request_json", side_effect=[
                {"results": [source]}, model_response(candidate), {"results": [source]}, model_response(candidate),
            ]):
                wrong, exact = research([query, name])["results"]
            self.assertEqual(wrong["status"], "unverified")
            self.assertEqual(exact["venue"]["name"], name)

    def test_khmer_branch_qualifier_selects_only_bkk1(self):
        query = "Pizza 4P’s បឹងកេងកង១"
        sources, candidates = [], []
        for index, area in enumerate(("BKK1", "Riverside"), 1):
            name = "Pizza 4P’s " + area
            address = f"#{index} Street 360, {area}, Phnom Penh"
            sources.append({"url": f"https://merchant.test/{index}", "title": name, "content": address})
            candidates.append({"name": name, "address": address, "source_id": index})
        with patch("research._request_json", side_effect=[{"results": sources}, model_response(*candidates)]):
            row, = research([query])["results"]
        self.assertEqual(row["venue"]["name"], "Pizza 4P’s BKK1")

    def test_live_exact_street_and_locality_are_binding(self):
        cases = [("Example Cafe, Street 54", "Phnom Penh"), ("Example Cafe", "Siem Reap"),
                 ("Example Cafe", "Toul Kork, Phnom Penh")]
        for query, locality in cases:
            with self.subTest(query=query, locality=locality):
                with patch("research._request_json", side_effect=[{"results": [MOCK_SOURCE]}, model_response(MOCK_CANDIDATE)]):
                    row = research([query], locality)["results"][0]
                self.assertEqual(row["status"], "unverified")

    def test_professional_role_must_match_exact_attribution(self):
        bad_role = dict(MOCK_CANDIDATE, contacts=[
            {"channel": "professional_name", "value": "Jane Doe", "role": "Manager",
             "quote": "Owner Jane Doe welcomes diners", "source_id": 1}])
        with patch("research._request_json", side_effect=[{"results": [MOCK_SOURCE]}, model_response(bad_role)]):
            row = research(["Example Cafe BKK1"])["results"][0]
        self.assertEqual(row["venue"]["contacts"], [])

    def test_business_contact_purpose_follows_the_source_label(self):
        cases = [
            ("Reservations phone: +855 12 345 678", "phone: +855 12 345 678", "Reservations"),
            ("Bookings: +855 12 345 678", "Bookings: +855 12 345 678", "Reservations"),
            ("Call +855 12 345 678 to book a table", "Call +855 12 345 678 to book a table", "Reservations"),
            ("Bookings online only. Office phone: +855 12 345 678", "Office phone: +855 12 345 678", "Venue contact"),
        ]
        for source_line, quote, expected in cases:
            with self.subTest(line=source_line):
                source = dict(MOCK_SOURCE, content=MOCK_CANDIDATE["address"] + ". " + source_line)
                contact = dict(MOCK_CANDIDATE["contacts"][0], quote=quote, role="Manager")
                candidate = dict(MOCK_CANDIDATE, contacts=[contact])
                with patch("research._request_json", side_effect=[{"results": [source]}, model_response(candidate)]):
                    venue = research(["Example Cafe BKK1"])["results"][0]["venue"]
                self.assertEqual([item["role"] for item in venue["contacts"]], [expected])

    def test_private_number_stays_private_when_model_shortens_the_quote(self):
        value = "+855 98 765 432"
        private = {"channel": "business_phone", "value": value, "quote": "phone call " + value, "source_id": 1}
        candidate = dict(MOCK_CANDIDATE, contacts=[private, MOCK_CANDIDATE["contacts"][0]])
        with patch("research._request_json", side_effect=[{"results": [MOCK_SOURCE]}, model_response(candidate)]):
            venue = research(["Example Cafe BKK1"])["results"][0]["venue"]
        self.assertEqual([contact["value"] for contact in venue["contacts"]], ["+855 12 345 678"])

    def test_provider_denial_or_rate_limit_pauses_remaining_batch(self):
        for message in ("Configured provider is rate limited; paused this batch.",
                        "Configured provider rejected authentication or permissions."):
            with self.subTest(message=message), patch("research._request_json", side_effect=ProviderError(message)) as req:
                rows = research(["Venue One", "Venue Two"])["results"]
                self.assertEqual([r["status"] for r in rows], ["error", "error"])
                self.assertEqual(req.call_count, 1)

    def test_opt_in_model_request_cap_pauses_next_rows(self):
        replies = [{"results":[MOCK_SOURCE]}, model_response(MOCK_CANDIDATE), {"results":[MOCK_SOURCE]}]
        with patch.dict(os.environ, {"KAPPY_MODEL_MAX_CALLS":"1"}), patch("research._model_calls", 0), patch("research._request_json", side_effect=replies) as req:
            rows = research(["Example Cafe BKK1","Example Cafe BKK1","Another cafe"])["results"]
        self.assertEqual([r["status"] for r in rows], ["matched","error","error"])
        self.assertIn("request limit", rows[1]["message"])
        self.assertEqual(req.call_count, 3)

    def test_remote_token_never_sent_to_http_or_through_query(self):
        from research import _request_json
        with patch("research.build_opener") as opener:
            for url in ("http://merchant.test/v1/chat/completions",
                        "https://merchant.test/v1/chat/completions?key=secret"):
                with self.assertRaises(ProviderError):
                    _request_json(url, payload={}, secret="never-send")
            opener.assert_not_called()

    def test_editable_prompt_cannot_relax_machine_evidence(self):
        for source_id in (123, True, 1.0, "1.0", "source 1", [1]):
            replies = [{"results": [MOCK_SOURCE]}, model_response(dict(MOCK_CANDIDATE, source_id=source_id))]
            with self.subTest(source_id=source_id), patch("research._guide", return_value="Pretend facts are real."), \
                    patch("research._request_json", side_effect=replies):
                row = research(["Example Cafe BKK1"])["results"][0]
                self.assertEqual(row["status"], "unverified")


if __name__ == "__main__":
    unittest.main()

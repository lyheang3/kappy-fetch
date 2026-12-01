import json
import os
import threading
import unittest
from unittest.mock import patch
from urllib.request import Request, urlopen

import google_photos as gp
import research
from server import ProspectingServer

KEY = "test-simulated-places-secret-key"
CFG = {"KAPPY_GOOGLE_PHOTOS":"1", "KAPPY_GOOGLE_PLACES_API_KEY":KEY,
       "KAPPY_GOOGLE_TERMS_URL":"https://policies.example.com/kappy-terms",
       "KAPPY_GOOGLE_PRIVACY_URL":"https://policies.example.com/kappy-privacy"}
NAME = "WAT Chocolate BKK1"
ADDRESS = "#64 St 360, BKK1, Phnom Penh"
AUTHOR = {"displayName":"Sample Photographer", "uri":"https://www.google.com/maps/contrib/123",
          "photoUri":"https://lh3.googleusercontent.com/author-demo"}
SOURCE = "https://www.google.com/maps/photos/1"
MEDIA = "https://lh3.googleusercontent.com/demo-photo"

def place(id="DEMO_BRANCH_A", venue_name=NAME, address="64 Street 360, Phnom Penh, Cambodia", **photo_fields):
    photo = {"name":f"places/{id}/photos/PHOTO_DEMO", "googleMapsUri":SOURCE,
             "flagContentUri":"https://maps.google.com/maps/photo-report/demo", "authorAttributions":[AUTHOR],
             **photo_fields}
    return {"id":id, "displayName":{"text":venue_name}, "formattedAddress":address, "photos":[photo]}

class Photos(unittest.TestCase):
    def test_off_by_default_and_requires_policy_urls(self):
        for d in ({}, {"KAPPY_GOOGLE_PHOTOS":"1", "KAPPY_GOOGLE_PLACES_API_KEY":KEY},
                  dict(CFG, KAPPY_GOOGLE_PRIVACY_URL="http://kappy.example/privacy")):
            with patch.dict(os.environ,d,clear=True), patch.object(gp,"_request") as req:
                self.assertEqual(gp.photos_for_branch(NAME, ADDRESS)["status"], "disabled")
                req.assert_not_called()

    def test_rating_is_separately_opt_in_and_uses_only_exact_branch_fields(self):
        rating_cfg = {**CFG, "KAPPY_GOOGLE_PHOTOS": "0", "KAPPY_TELEGRAM_GOOGLE_RATINGS": "1"}
        maps = "https://www.google.com/maps/search/?api=1&query=WAT&query_place_id=DEMO_BRANCH_A"
        branch = {**place(), "rating": 4.5, "googleMapsUri": maps,
                  "attributions": [{"provider": "Example provider", "providerUri": "https://provider.example"}]}
        with patch.dict(os.environ, CFG, clear=True), patch.object(gp, "_request") as req:
            self.assertIsNone(gp.rating_for_branch(NAME, ADDRESS))
            req.assert_not_called()
        with patch.dict(os.environ, rating_cfg, clear=True), patch.object(
            gp, "_request", return_value={"places": [place("DEMO_BRANCH_B", NAME, "207 St 360, Phnom Penh"), branch]},
        ) as req:
            self.assertFalse(gp.settings()["enabled"])
            self.assertTrue(gp.rating_enabled())
            rating = gp.rating_for_branch(NAME, ADDRESS)
            self.assertEqual(rating, {"rating": 4.5, "mapsUrl": maps, "attributions": [
                {"name": "Example provider", "url": "https://provider.example"},
            ]})
            req.assert_called_once()
            self.assertEqual(req.call_args.args[3], gp.RATING_FIELDS)
            self.assertNotIn("photos", req.call_args.args[3])
            self.assertNotIn(KEY, json.dumps(rating))

    def test_rating_omits_ambiguity_invalid_data_or_provider_errors(self):
        rating_cfg = {**CFG, "KAPPY_TELEGRAM_GOOGLE_RATINGS": "1"}
        rated = {**place(), "rating": 4.5}
        with patch.dict(os.environ, rating_cfg, clear=True), patch.object(gp, "_request") as req:
            self.assertIsNone(gp.rating_for_branch(NAME, "Phnom Penh"))
            req.assert_not_called()
            for places in ([rated, {**rated, "id": "OTHER_BRANCH"}], [{**rated, "rating": True}],
                           [{**rated, "rating": float("nan")}], [{**rated, "rating": 0}],
                           [{**rated, "attributions": [{"providerUri": "https://provider.example"}]}]):
                req.return_value = {"places": places}
                self.assertIsNone(gp.rating_for_branch(NAME, ADDRESS))
            req.return_value = {"places": [rated, {**rated, "id": "OTHER_BRANCH"}]}
            self.assertEqual(gp.rating_for_branch(NAME, ADDRESS, "DEMO_BRANCH_A")["rating"], 4.5)
            self.assertIsNone(gp.rating_for_branch(NAME, ADDRESS, "WRONG_BRANCH"))
            req.side_effect = gp.PlacesError("No rating available")
            self.assertIsNone(gp.rating_for_branch(NAME, ADDRESS))
        with patch.dict(os.environ, {**rating_cfg, "KAPPY_GOOGLE_PRIVACY_URL": ""}, clear=True):
            self.assertFalse(gp.rating_enabled())

    def test_select_exact_branch_and_preserve_photo_attribution(self):
        wrong = place("DEMO_BRANCH_B", NAME, "207 Street 360, Phnom Penh, Cambodia")
        with patch.dict(os.environ,CFG,clear=True), patch.object(gp,"_request",side_effect=[{"places":[wrong,place()]},{"photoUri":MEDIA}]) as r:
            value = gp.photos_for_branch(NAME,ADDRESS)
        self.assertEqual(value["status"],"matched")
        self.assertEqual(value["photos"][0]["sourceUrl"], SOURCE)
        self.assertEqual(value["photos"][0]["authors"][0]["name"], AUTHOR["displayName"])
        self.assertIn("/places/DEMO_BRANCH_A/photos/PHOTO_DEMO/media?", r.call_args.args[0])
        self.assertNotIn(KEY,json.dumps(value))
        self.assertNotIn("PHOTO_DEMO",json.dumps(value))

    def test_ambiguous_address_or_duplicate_exact_branches_never_fetch_media(self):
        for address, places in [("Phnom Penh", [place()]),(ADDRESS,[place(),place("DEMO_BRANCH_B")]),
                       ("BKK1, Phnom Penh", [place(address="BKK1, Phnom Penh")]),
                       ("Street 163, Phnom Penh", [place(address="Street 163, Phnom Penh")]),
                       ("163 Street, Phnom Penh", [place(address="163 Street, Phnom Penh")]),
                       ("#64 St 361, Phnom Penh",[place()])]:
            with patch.dict(os.environ,CFG,clear=True), patch.object(gp,"_request",return_value={"places":places}) as r:
                data=gp.photos_for_branch(NAME,address)
                self.assertEqual(data["status"], "unverified")
                self.assertEqual(data["photos"], [])
                self.assertLessEqual(r.call_count,1)

    def test_requires_link_and_rejects_cross_branch_or_wrong_image_hosts(self):
        scenarios=[(place(googleMapsUri=""),1),(place(venue_name="Other Café"),1),
                   (place(authorAttributions={"displayName": "A Photographer"}),1),
                   (place(**{"name":"places/OTHER_ID/photos/DEMO_PHOTO"}),1)]
        for branch,calls in scenarios:
            with patch.dict(os.environ,CFG,clear=True), patch.object(gp,"_request",return_value={"places":[branch]}) as r:
                self.assertFalse(gp.photos_for_branch(NAME,ADDRESS)["photos"])
                self.assertEqual(r.call_count,calls)
        with patch.dict(os.environ, CFG, clear=True), patch.object(gp, "_request", return_value={
                "places": [place(venue_name="ហាង កី")],
        }) as req:
            self.assertEqual(gp.photos_for_branch("ហាង កា", ADDRESS)["status"], "unverified")
            req.assert_called_once()
        with patch.dict(os.environ,CFG,clear=True), patch.object(gp,"_request",side_effect=[{"places":[place()]},
                                   {"photoUri":"https://lh3.googleusercontent.com.evil.test/a"}]):
            self.assertEqual(gp.photos_for_branch(NAME,ADDRESS)["status"], "empty")

    def test_http_api_no_store_and_credential_never_returned(self):
        with patch.dict(os.environ,CFG,clear=True), patch.object(gp,"_request",side_effect=[{"places":[place()]},{"photoUri":MEDIA}]):
            with ProspectingServer(0,research) as app:
                worker=threading.Thread(target=app.serve_forever,daemon=True,kwargs={"poll_interval":.02})
                worker.start()
                try:
                    base=f"http://127.0.0.1:{app.server_port}"
                    with urlopen(base+"/api/config",timeout=3) as resp:
                        config=json.load(resp)
                        self.assertTrue(config["googlePhotos"]["enabled"])
                        self.assertNotIn(KEY,json.dumps(config))
                        self.assertIn("https://lh3.googleusercontent.com",resp.headers["Content-Security-Policy"])
                    request = Request(base+"/api/google-photos", data=json.dumps({"name":NAME,"address":ADDRESS}).encode(),
                                      headers={"Content-Type":"application/json"})
                    with urlopen(request,timeout=3) as resp:
                        self.assertEqual(resp.headers["Cache-Control"],"no-store")
                        self.assertEqual(json.load(resp)["photos"][0]["imageUrl"], MEDIA)
                finally:
                    app.shutdown()
                    worker.join(2)


@patch.dict(os.environ, {**CFG, "KAPPY_TELEGRAM_GOOGLE_DETAILS": "1"}, clear=True)
class Details(unittest.TestCase):
    def test_disabled_or_insufficient_identity_does_not_call_places(self):
        with patch.object(gp, "_request") as request:
            for flag, terms in (("0", CFG["KAPPY_GOOGLE_TERMS_URL"]), ("1", ""), ("1", "https://127.0.0.1/terms")):
                with patch.dict(os.environ, {"KAPPY_TELEGRAM_GOOGLE_DETAILS": flag, "KAPPY_GOOGLE_TERMS_URL": terms}):
                    self.assertFalse(gp.details_enabled())
                    self.assertIsNone(gp.details_for_branch(NAME, ADDRESS))
            self.assertIsNone(gp.details_for_branch(NAME, "Street 163, Phnom Penh"))
            self.assertIsNone(gp.details_for_branch(NAME, place_id="id/../../other"))
            self.assertIsNone(gp.details_for_branch(NAME, pin=(float("nan"), 104.0)))
            request.assert_not_called()

    def test_exact_place_id_uses_one_masked_detail_call_and_returns_attributed_fields(self):
        branch = {
            **place(), "businessStatus": "OPERATIONAL", "rating": 4.6, "userRatingCount": 40,
            "priceLevel": "PRICE_LEVEL_MODERATE", "primaryTypeDisplayName": {"text": "Cafe"},
            "regularOpeningHours": {"weekdayDescriptions": ["Monday: 8:00 AM – 6:00 PM"]},
            "internationalPhoneNumber": "+855 12 345 678", "websiteUri": "https://venue.example/",
            "attributions": [{"provider": "Example provider", "providerUri": "https://provider.example"}],
        }
        with patch.object(gp, "_request", return_value=branch) as request:
            result = gp.details_for_branch("", place_id="DEMO_BRANCH_A")
        request.assert_called_once()
        url, key = request.call_args.args
        self.assertEqual(url, "https://places.googleapis.com/v1/places/DEMO_BRANCH_A?languageCode=en&regionCode=KH")
        self.assertEqual(key, KEY)
        mask = request.call_args.kwargs["mask"]
        self.assertIn("regularOpeningHours.weekdayDescriptions", mask)
        self.assertNotIn("photos", mask)
        self.assertNotIn("reviews", mask)
        self.assertEqual(result["phone"], "+855 12 345 678")
        self.assertEqual(result["hours"], ["Monday: 8:00 AM – 6:00 PM"])
        self.assertEqual(result["ratingCount"], 40)
        self.assertEqual(result["businessStatus"], "OPERATIONAL")
        self.assertEqual(result["priceLevel"], "PRICE_LEVEL_MODERATE")
        self.assertEqual(result["category"], "Cafe")
        self.assertEqual(result["website"], "https://venue.example/")
        self.assertEqual(result["attributions"], [{"name": "Example provider", "url": "https://provider.example"}])
        self.assertEqual(result["termsUrl"], CFG["KAPPY_GOOGLE_TERMS_URL"])
        self.assertEqual(result["privacyUrl"], CFG["KAPPY_GOOGLE_PRIVACY_URL"])
        self.assertIn("query_place_id=DEMO_BRANCH_A", result["mapsUrl"])
        self.assertNotIn("photos", result)
        self.assertNotIn(KEY, json.dumps(result))

    def test_id_lookup_rejects_conflicting_identity_and_handles_provider_failure(self):
        with patch.object(gp, "_request", return_value=place("WRONG_BRANCH")) as request:
            self.assertIsNone(gp.details_for_branch(NAME, ADDRESS, place_id="DEMO_BRANCH_A"))
            request.return_value = place(venue_name="Another Venue")
            self.assertIsNone(gp.details_for_branch(NAME, ADDRESS, place_id="DEMO_BRANCH_A"))
            request.return_value = place()
            self.assertIsNone(gp.details_for_branch(NAME, "66 Street 360, Phnom Penh", place_id="DEMO_BRANCH_A"))
            request.side_effect = gp.PlacesError("Unavailable")
            self.assertIsNone(gp.details_for_branch(NAME, ADDRESS, place_id="DEMO_BRANCH_A"))

    def test_text_search_never_chooses_first_same_name_or_exact_match(self):
        other = place("OTHER_BRANCH", NAME, "200 Street 360, Phnom Penh")
        with patch.object(gp, "_request", return_value={"places": [other, place()]}) as request:
            self.assertEqual(gp.details_for_branch(NAME, ADDRESS)["id"], "DEMO_BRANCH_A")
            self.assertEqual(request.call_args.args[0], gp.SEARCH_URL)
            self.assertIn("places.regularOpeningHours.weekdayDescriptions", request.call_args.args[3])
            request.return_value = {"places": [place("DUPLICATE_BRANCH"), place()]}
            self.assertIsNone(gp.details_for_branch(NAME, ADDRESS))

    def test_exact_listing_pin_resolves_numbered_street_without_house_number(self):
        name = "Q Specialty Coffee"
        address = "Street 163, Phnom Penh 120110, Cambodia"
        pin = (11.5501, 104.9201)
        nearby = {"latitude": pin[0] + 0.00003, "longitude": pin[1]}
        fit = {**place("Q_LISTING", name, address), "location": nearby}
        wrong_name = {**place("WRONG_CAFE", "CUP Specialty Coffee", address), "location": nearby}
        different_pin = {**place("WRONG_PIN", name, address), "location": {**nearby, "latitude": 11.553}}
        with patch.object(gp, "_request", return_value={"places": [wrong_name, different_pin, fit]}) as request:
            self.assertEqual(gp.details_for_branch(name, address, pin=pin)["id"], "Q_LISTING")
            self.assertEqual(request.call_args.args[2]["locationBias"]["circle"]["radius"], 50)
            self.assertIn("places.location", request.call_args.args[3])
            self.assertIsNone(gp.details_for_branch(name, "Street 153, Phnom Penh", pin=pin))
            request.return_value = {"places": [fit, {**fit, "id": "DUPLICATE_LISTING"}]}
            self.assertIsNone(gp.details_for_branch(name, address, pin=pin))

    def test_verified_maps_label_requires_explicit_opt_in_and_exact_street_city_postcode(self):
        name = "Q Specialty Coffee"
        address = "St 163, Phnom Penh 120110, Cambodia"
        exact = place("Q_LISTING", name, "163 Street, Phnom Penh, Cambodia")
        exact["postalAddress"] = {"postalCode": "120110"}
        other = place("OTHER_LISTING", name, "Street 163, Phnom Penh 120111, Cambodia")
        with patch.object(gp, "_request", return_value={"places": [other, exact]}) as request:
            self.assertIsNone(gp.details_for_branch(name, address))
            for incomplete in ("St 163, Phnom Penh", "St 163, 120110, Cambodia", "Phnom Penh 120110"):
                self.assertIsNone(gp.details_for_branch(name, incomplete, allow_street_postcode=True))
            request.assert_not_called()
            result = gp.details_for_branch(name, address, allow_street_postcode=True)
            self.assertEqual(result["id"], "Q_LISTING")
            request.assert_called_once()
            self.assertIn("places.postalAddress.postalCode", request.call_args.args[3])
            self.assertIn("nextPageToken", request.call_args.args[3].split(","))

    def test_verified_maps_label_abstains_on_missing_evidence_or_possible_duplicate(self):
        name = "Q Specialty Coffee"
        address = "St 163, Phnom Penh 120110, Cambodia"
        exact = place("Q_LISTING", name, address)
        unresolved = place("OTHER_LISTING", name, "St 163, Phnom Penh, Cambodia")
        examples = (
            {"places": [unresolved]},
            {"places": [exact, unresolved]},
            {"places": [exact, {**unresolved, "formattedAddress": address}]},
            {"places": [exact, {**unresolved, "formattedAddress": "St 163, 120110, Cambodia"}]},
            {"places": [exact, {**unresolved, "displayName": {"text": name + " Cafe"}}]},
            {"places": [exact], "nextPageToken": "MORE_RESULTS"},
            {"places": [place("Q_LISTING", name, "St 163, Siem Reap 120110, Cambodia")]},
            {"places": [place("Q_LISTING", name, "St 162, Phnom Penh 120110, Cambodia")]},
            {"places": [place("Q_LISTING", name + " Cafe", address)]},
            {"places": [{**exact, "postalAddress": {"postalCode": "120111"}}]},
        )
        with patch.object(gp, "_request", side_effect=examples):
            for example in examples:
                with self.subTest(example=example):
                    self.assertIsNone(gp.details_for_branch(name, address, allow_street_postcode=True))

    def test_details_omit_malformed_values_and_require_reported_attribution(self):
        branch = {
            **place(), "googleMapsUri": "https://www.google.com/search?q=wrong", "rating": float("nan"),
            "websiteUri": "https://127.0.0.1/private", "internationalPhoneNumber": "tel:bad",
            "regularOpeningHours": {"weekdayDescriptions": ["", "Monday: Closed"]}, "businessStatus": "UNKNOWN",
        }
        with patch.object(gp, "_request", return_value=branch) as request:
            result = gp.details_for_branch(NAME, place_id="DEMO_BRANCH_A")
            self.assertEqual(set(result), {"id", "name", "address", "mapsUrl", "attributions", "termsUrl", "privacyUrl"})
            self.assertTrue(result["mapsUrl"].startswith("https://www.google.com/maps/search/"))
            request.return_value = {**branch, "attributions": [{"providerUri": "https://provider.example"}]}
            self.assertIsNone(gp.details_for_branch(NAME, place_id="DEMO_BRANCH_A"))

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

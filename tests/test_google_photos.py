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
                       ("#64 St 361, Phnom Penh",[place()])]:
            with patch.dict(os.environ,CFG,clear=True), patch.object(gp,"_request",return_value={"places":places}) as r:
                data=gp.photos_for_branch(NAME,address)
                self.assertEqual(data["status"], "unverified")
                self.assertEqual(data["photos"], [])
                self.assertLessEqual(r.call_count,1)

    def test_requires_link_and_rejects_cross_branch_or_wrong_image_hosts(self):
        scenarios=[(place(googleMapsUri=""),1),(place(venue_name="Other Café"),1),
                   (place(**{"name":"places/OTHER_ID/photos/DEMO_PHOTO"}),1)]
        for branch,calls in scenarios:
            with patch.dict(os.environ,CFG,clear=True), patch.object(gp,"_request",return_value={"places":[branch]}) as r:
                self.assertFalse(gp.photos_for_branch(NAME,ADDRESS)["photos"])
                self.assertEqual(r.call_count,calls)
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

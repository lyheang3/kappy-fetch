from datetime import date
from io import BytesIO, StringIO
import json
from pathlib import Path
import socket
from unittest import SkipTest
from unittest.mock import Mock, patch

from django.conf import settings

if not settings.CATALOG_ENABLED:
    raise SkipTest("Set up the dedicated PostgreSQL catalog test database.")

from django.contrib.auth.models import User
from django.core.management import call_command
from django.db import connections
from django.test import TestCase
from PIL import Image

import research
from scout.models import Access
from scout.telegram_worker import dispatch
from .bot import CatalogChat
from .images import PublicHTTPSConnection, add_photo_reference, fetch_photo, image_links
from .models import Branch, Lead, PhotoReference
from .service import import_rows, review_lead, search
from .source_import import osm_rows, workbook_rows


class CatalogTests(TestCase):
    databases = {"default", "catalog"}
    date = date(2026, 11, 30)
    source = "https://watchocolate.com/store"

    def setUp(self):
        self.user = User.objects.create_user("scout-member")
        Access.objects.create(user=self.user, state="active")
        self.client_api = Mock()
        self.bot = CatalogChat(self.client_api)

    def add_lead(self, source_id="test:wat", batch="bkk-pilot", name="WAT Chocolate", address="#64 Street 360",
                 district="boeung-keng-kang", aliases=None):
        row = {"source_id": source_id, "name": name, "address": address, "category": "Café", "source_url": self.source,
               "aliases": aliases or ["វ៉ាត់ សូកូឡា"]}
        import_rows(batch, district, "test", self.date, [row])
        return Lead.objects.get(batch__key=batch, source_id=source_id), row

    def add_branch(self):
        lead, _ = self.add_lead()
        review_lead(lead.pk, "Saw the first-party storefront address.", branch_key="wat-chocolate-bkk1",
                    evidence=self.source, place_id="test-place-1")
        return Branch.objects.get(key="wat-chocolate-bkk1")

    def message(self, text, uid=41, members=None):
        dispatch({"message": {"chat": {"id": uid, "type": "private"}, "from": {"id": uid, "is_bot": False},
                              "text": text}}, members or {41: self.user.pk}, self.client_api.send, self.bot)

    def click(self, button, uid=41, chat_id=41, members=None):
        dispatch({"callback_query": {"id": "callback-1", "from": {"id": uid, "is_bot": False}, "data": button,
                                     "message": {"chat": {"id": chat_id, "type": "private"}}}},
                 members or {41: self.user.pk}, self.client_api.send, self.bot)

    def buttons(self):
        return {row[0]["text"]: row[0]["callback_data"] for row in self.client_api.send.call_args.args[2]}

    def test_routed_databases_and_trigram_indexes(self):
        with connections["catalog"].cursor() as cursor:
            self.assertNotIn("auth_user", connections["catalog"].introspection.table_names(cursor))
            cursor.execute("SELECT indexname FROM pg_indexes WHERE indexname LIKE 'catalog%trgm'")
            self.assertEqual(len(cursor.fetchall()), 2)
        self.assertNotIn("catalog_branch", connections["default"].introspection.table_names())

    def test_repeat_import_and_conflicting_review_preserve_verified_values(self):
        branch = self.add_branch()
        _, row = self.add_lead()
        self.assertEqual(import_rows("bkk-pilot", branch.district, "test", self.date, [row]), 0)
        conflicting, _ = self.add_lead(batch="next-batch", address="#207 Street 100")
        with self.assertRaisesMessage(ValueError, "conflicts"):
            review_lead(conflicting.pk, "Different address.", existing_key=branch.key, evidence=self.source)
        with self.assertRaisesMessage(ValueError, "already verified"):
            review_lead(conflicting.pk, "Same source ID.", branch_key="second-branch", evidence=self.source)
        branch.refresh_from_db()
        self.assertEqual(branch.address, "#64 Street 360")
        self.assertEqual(Branch.objects.count(), 1)

    def test_same_name_branches_batch_and_khmer_alias(self):
        first = self.add_branch()
        lead, _ = self.add_lead(source_id="wat:riverside", batch="riverside",
                                address="#207 Preah Sisowath Quay", district="daun-penh")
        review_lead(lead.pk, "Riverside address checked.", branch_key="wat-riverside", evidence=self.source)
        outside, _ = self.add_lead(source_id="wat:other", batch="riverside",
                                   address="#999 Other Street", district="daun-penh")
        review_lead(outside.pk, "Independent business with the same name.", branch_key="wat-independent",
                    evidence="https://other-venue.example/about")
        for branch_key in (first.key, "wat-riverside"):
            call_command("venue_catalog", "brand", branch_key, "--key", "wat", "--name", "WAT",
                         "--evidence", self.source)
        self.assertEqual({row.key for row in search("វ៉ាត់ សូកូឡា")}, {first.key, "wat-riverside", "wat-independent"})
        self.assertEqual([row.key for row in search("WAT", batch="bkk-pilot")], [first.key])
        rows = search("WAT Chocolate", district="daun-penh")
        self.assertEqual({row.key: bool(row.brand_id) for row in rows}, {"wat-riverside": True, "wat-independent": False})
        call_command("venue_catalog", "close", first.key, "--evidence", self.source)
        self.assertFalse(search("WAT", batch="bkk-pilot"))

    def test_fixture_joins_both_tabs_and_osmium_provenance(self):
        snapshot = json.loads(Path("fixtures/kappy-workbook.json").read_text())
        rows = list(workbook_rows(snapshot))
        self.assertEqual(len({row["key_hint"] for row in rows}), 12)
        self.assertEqual(import_rows("fixture", "boeung-keng-kang", "fixture", self.date, rows), 12)
        row = Lead.objects.get(batch__key="fixture", source_id="workbook:wat-chocolate-bkk1")
        with self.assertRaisesMessage(ValueError, "record key"):
            review_lead(row.pk, "Preserve stable ID.", branch_key="new-id", evidence=self.source)
        same_address, _ = self.add_lead(source_id="test:same-address", name="Another café")
        review_lead(same_address.pk, "Separate business at this address.", branch_key="another-cafe",
                    evidence=self.source)
        with self.assertRaisesMessage(ValueError, "record key"):
            review_lead(row.pk, "Same street address.", existing_key="another-cafe", evidence=self.source)
        tags = {"@id": 12, "@type": "node", "amenity": "cafe", "name": "Example", "addr:street": "Street 42"}
        geojson = {"type": "FeatureCollection", "features": [{"properties": tags}, {"properties": {"shop": "clothes"}}]}
        self.assertEqual(osm_rows(geojson)[0]["source_url"], "https://www.openstreetmap.org/node/12")

    def test_import_collision_rolls_back_new_rows(self):
        _, original = self.add_lead()
        new = {**original, "source_id": "test:new"}
        with self.assertRaisesMessage(ValueError, "source changed"):
            import_rows("bkk-pilot", "boeung-keng-kang", "test", self.date, [new, {**original, "name": "Conflict"}])
        self.assertEqual(Lead.objects.count(), 1)

    @patch("catalog.bot.find_images", return_value=None)
    @patch("catalog.bot.run_research")
    def test_maps_selection_rejects_other_users_and_repeat_taps_and_sends_csv(self, run, _images):
        branch = self.add_branch()
        run.return_value = research.research(["WAT Chocolate BKK1, #64 Street 360, Phnom Penh"])
        self.message("/search https://www.google.com/maps/search/?api=1&query_place_id=test-place-1")
        button = next(iter(self.buttons().values()))
        other = User.objects.create_user("other-user")
        Access.objects.create(user=other, state="active")
        callback = {"id": "foreign", "from": {"id": 42, "is_bot": False}, "data": button,
                    "message": {"chat": {"id": 42, "type": "private"}}}
        dispatch({"callback_query": callback}, {41: self.user.pk, 42: other.pk}, self.client_api.send, self.bot)
        self.click(button, chat_id=42)
        run.assert_not_called()
        self.click(button)
        run.assert_called_once()
        attachment = self.client_api.attach.call_args.args
        self.assertEqual(attachment[:2], (41, "document"))
        self.assertIn(branch.key.encode(), attachment[2])
        self.assertNotIn(b"https://", attachment[2])
        self.click(button)
        run.assert_called_once()
        self.assertIn("expired", self.client_api.answer.call_args.args[1])

    @patch("catalog.bot.run_research")
    def test_research_mismatched_address_never_sends_export(self, run):
        self.add_branch()
        result = research.research(["WAT Chocolate BKK1, #64 Street 360, Phnom Penh"])
        result["results"][0]["venue"]["address"] = "#99 St 34, Phnom Penh"
        run.return_value = result
        self.message("/search WAT")
        self.click(next(iter(self.buttons().values())))
        self.client_api.attach.assert_not_called()
        self.assertIn("different branch", self.client_api.send.call_args.args[1])

    @patch("catalog.bot.find_images")
    @patch("catalog.bot.run_research")
    def test_information_mode_returns_sourced_text_without_images_or_files(self, run, images):
        self.add_branch()
        run.return_value = research.research(["WAT Chocolate BKK1, #64 Street 360, Phnom Penh"])
        self.message("/info WAT")
        self.click(next(iter(self.buttons().values())))
        reply = self.client_api.send.call_args.args[1]
        self.assertIn("WAT Chocolate Store & Café BKK1", reply)
        self.assertNotIn("watchocolate.com", reply)
        self.assertNotIn("Photo reference", reply)
        self.client_api.attach.assert_not_called()
        images.assert_not_called()

    @patch("catalog.bot.result_photos", return_value=[])
    @patch("catalog.bot.run_research")
    def test_find_button_uses_unique_reviewed_branch_and_exact_listing(self, run, photos):
        branch = self.add_branch()
        run.return_value = research.research(["WAT Chocolate BKK1, #64 Street 360, Phnom Penh"])
        self.message("/start")
        self.click(self.buttons()["🔎 Research a venue"])
        self.message("WAT")

        _, reply, keyboard = self.client_api.send.call_args.args
        self.assertIn("WAT Chocolate Store & Café BKK1", reply)
        self.assertIn("query_place_id=test-place-1", keyboard[0][0]["url"])
        self.assertIn("🔎 Research a venue", [row[0]["text"] for row in keyboard])
        photos.assert_called_once()
        self.assertEqual(photos.call_args.args[2].pk, branch.pk)
        self.client_api.attach.assert_not_called()

    @patch("catalog.bot.run_research")
    def test_fuzzy_match_falls_back_and_filtered_miss_needs_confirmation(self, run):
        self.add_branch()
        run.return_value = {"mode": "live", "results": [{"status": "unverified", "input": "Chocolate"}]}
        self.message("Chocolate")
        self.assertNotIn("WAT Chocolate · #64 Street 360", self.buttons())
        self.assertEqual(run.call_args.args[1], ["Chocolate"])
        self.message("WAT | district=daun-penh")
        self.assertIn("No verified catalog match", self.client_api.send.call_args.args[1])
        self.assertIn("Search outside these filters", self.buttons())
        run.assert_called_once()

    @patch("catalog.bot.run_research")
    def test_pasted_pin_is_kept_for_public_research_and_same_names_offer_addresses(self, run):
        self.add_branch()
        other, _ = self.add_lead(source_id="wat:other", batch="other", address="#48 Street 440")
        review_lead(other.pk, "Independent business with the same name.", branch_key="wat-other",
                    evidence="https://other-venue.example/about")
        listing = "https://www.google.com/maps/place/WAT+Chocolate/data=!3d11.55713!4d104.92546"
        run.return_value = {"mode": "live", "results": [{"status": "unverified", "input": listing}]}
        self.message("WAT Chocolate")
        self.assertIn("#64 Street 360", " ".join(self.buttons()))
        self.assertIn("#48 Street 440", " ".join(self.buttons()))
        run.assert_not_called()
        self.message(listing)
        self.assertEqual(run.call_args.args[1], [listing])
        self.assertIn("couldn’t confirm", self.client_api.send.call_args.args[1])

    @patch("catalog.bot.run_research")
    def test_branch_closed_during_research_does_not_send_a_result(self, run):
        branch = self.add_branch()
        def close_during_research(*args, **kwargs):
            Branch.objects.filter(pk=branch.pk).update(closed=True)
            return research.research(["WAT Chocolate BKK1, #64 Street 360, Phnom Penh"])

        run.side_effect = close_during_research
        self.message("/start")
        self.click(self.buttons()["🔎 Research a venue"])
        self.message("WAT")
        self.assertIn("no longer available", self.client_api.send.call_args.args[1])
        self.client_api.attach.assert_not_called()

    @patch("catalog.bot.fetch_photo")
    def test_rights_changed_during_photo_fetch_prevent_delivery(self, fetch):
        branch = self.add_branch()
        photo, _ = add_photo_reference(branch, "https://photos.example/store", "https://photos.example/store.jpg",
                                       "Initial credit", "https://photos.example/permission", "owner-permission")
        def change_credit(image_url):
            PhotoReference.objects.filter(pk=photo.pk).update(credit="Corrected credit")
            return b"photo"

        fetch.side_effect = change_credit
        self.message("/images WAT")
        self.click(next(iter(self.buttons().values())))
        self.click(next(iter(self.buttons().values())))
        self.assertIn("no longer approved", self.client_api.send.call_args.args[1])
        self.client_api.attach.assert_not_called()

    @patch("catalog.bot.find_images")
    @patch("catalog.bot.run_research")
    def test_custom_selection_keeps_choices_private_and_drives_research(self, run, images):
        self.add_branch()
        run.return_value = research.research(["WAT Chocolate BKK1, #64 Street 360, Phnom Penh"])
        other = User.objects.create_user("other-custom-user")
        Access.objects.create(user=other, state="active")
        members = {41: self.user.pk, 42: other.pk}
        self.message("/start")
        self.click(self.buttons()["🔎 Research a venue"])
        self.click(self.buttons()["Research modes"])
        self.click(self.buttons()["Custom"])
        initial = self.buttons()
        self.assertNotIn("Run", initial)
        self.message("/custom", 42, members)
        other_buttons = self.buttons()
        self.click(initial["+ Hours"], 42, 42, members)
        self.assertIn("expired", self.client_api.answer.call_args.args[1])
        self.click(initial["+ Hours"])
        self.assertIn("Hours\nConcise", self.client_api.send.call_args.args[1])
        updated = self.buttons()
        self.click(initial["+ Address"])
        self.assertIn("expired", self.client_api.answer.call_args.args[1])
        self.click(updated["Detailed"])
        self.assertIn("Hours\nDetailed", self.client_api.send.call_args.args[1])
        run_button = self.buttons()["Run"]
        self.click(other_buttons["Cancel"], 42, 42, members)
        self.assertIn("cancelled", self.client_api.send.call_args.args[1])
        from scout.onboarding import Selection
        self.click(run_button)
        self.message("WAT")
        self.assertEqual(run.call_args.kwargs["selection"], Selection(("hours",), True))
        reply = self.client_api.send.call_args.args[1]
        self.assertNotIn("Street 360", reply)
        self.assertNotIn("https://", reply)
        images.assert_not_called()
        self.client_api.attach.assert_not_called()

    def test_custom_cancel_and_expiry_disarm_saved_buttons(self):
        self.message("/custom")
        self.click(self.buttons()["+ Address"])
        saved = self.buttons()
        self.click(saved["Cancel"])
        self.click(saved["Run"])
        self.assertIn("expired", self.client_api.answer.call_args.args[1])
        with patch("catalog.bot.time.monotonic", return_value=100):
            self.message("/custom")
            saved = self.buttons()
        with patch("catalog.bot.time.monotonic", return_value=1001):
            self.click(saved["+ Address"])
        self.assertIn("expired", self.client_api.answer.call_args.args[1])

    @patch("catalog.bot.fetch_photo", return_value=b"photo")
    @patch("catalog.bot.run_research")
    def test_preview_only_label_and_attribution_stay_with_photo_not_csv(self, run, fetch):
        branch = self.add_branch()
        run.return_value = research.research(["WAT Chocolate BKK1, #64 Street 360, Phnom Penh"])
        photo, _ = add_photo_reference(branch, "https://photos.example/store", "https://photos.example/store.jpg",
                                       "Test Photographer", "https://photos.example/preview", "owner-preview")
        self.message("/search WAT")
        self.click(next(iter(self.buttons().values())))
        document, image = self.client_api.attach.call_args_list
        self.assertEqual(document.args[1], "document")
        self.assertNotIn(photo.image_url.encode(), document.args[2])
        self.assertEqual(image.args[1:3], ("photo", b"photo"))
        self.assertIn("In-chat preview only", image.args[3])
        self.assertIn("Test Photographer", image.args[3])
        self.assertNotIn("https://", image.args[3])
        self.assertEqual(image.kwargs["keyboard"][0][1]["url"], photo.permission_url)
        fetch.assert_called_once()

    @patch.dict("os.environ", {"KAPPY_SEARCH_URL": "http://127.0.0.1:8088/search"}, clear=True)
    @patch("catalog.images.discover", return_value=[])
    @patch("catalog.images.searx", return_value=["https://commons.wikimedia.org/wiki/File:Test.jpg",
                                               "https://facebook.com/public-photo"])
    @patch("catalog.images.research._request_json")
    def test_open_image_candidates_require_exact_location_and_reuse_metadata(self, request, _searx, _discover):
        from .images import find_images
        metadata = {"ImageDescription": {"value": "Storefront of WAT Chocolate, #64 Street 360, Phnom Penh"},
                    "Artist": {"value": "<a>Test Author</a>"},
                    "LicenseUrl": {"value": "https://creativecommons.org/licenses/by/4.0/"}}
        image = {"mime": "image/jpeg", "url": "https://upload.wikimedia.org/wikipedia/commons/test.jpg",
                 "descriptionurl": "https://commons.wikimedia.org/wiki/File:Test.jpg", "extmetadata": metadata}
        request.return_value = {"query": {"pages": {"1": {"imageinfo": [image]}}}}
        self.assertIsNone(find_images("WAT Chocolate, #25 Street 360", "WAT Chocolate"))
        photo = find_images("WAT Chocolate, #64 Street 360", "WAT Chocolate")
        self.assertEqual((photo.credit, photo.license, photo.pk), ("Test Author", "cc-by-4.0", None))
        metadata["LicenseUrl"]["value"] = "https://photos.example/unknown"
        self.assertIsNone(find_images("WAT Chocolate, #64 Street 360", "WAT Chocolate"))

    @patch("catalog.bot.find_images", return_value=None)
    @patch("catalog.bot.run_research")
    def test_image_search_no_model_and_unqualified_sources_are_omitted(self, model, images):
        branch = self.add_branch()
        with self.assertRaises(ValueError):
            add_photo_reference(branch, "https://www.facebook.com/example", "https://images.example/p.jpg",
                                "Example", "https://creativecommons.org/licenses/by/4.0/", "cc-by-4.0")
        self.message("/images WAT")
        self.click(next(iter(self.buttons().values())))
        self.assertEqual(self.client_api.send.call_args.args[1], "No verified photo found for this branch.")
        images.assert_called_once()
        self.client_api.attach.assert_not_called()
        model.assert_not_called()

    @patch("catalog.bot.fetch_photo", side_effect=ValueError("unavailable"))
    @patch("catalog.bot.run_research")
    def test_photo_failure_still_delivers_csv(self, run, fetch):
        branch = self.add_branch()
        add_photo_reference(branch, "https://commons.wikimedia.org/wiki/File:Test.jpg",
                            "https://upload.wikimedia.org/wikipedia/commons/test.jpg",
                            "Example Photographer", "https://creativecommons.org/licenses/by/4.0/", "cc-by-4.0")
        run.return_value = research.research(["WAT Chocolate BKK1, #64 Street 360, Phnom Penh"])
        self.message("/search WAT")
        self.click(next(iter(self.buttons().values())))
        self.assertEqual(self.client_api.attach.call_args.args[1], "document")
        fetch.assert_called_once()
        self.assertIn("could not be downloaded", self.client_api.send.call_args.args[1])

    @patch("catalog.bot.find_images", return_value=None)
    @patch("catalog.bot.fetch_photo", return_value=b"photobytes")
    def test_photo_choice_refuses_revoked_permission(self, fetch, _links):
        branch = self.add_branch()
        photo, _ = add_photo_reference(branch, "https://commons.wikimedia.org/wiki/File:Test.jpg",
                                       "https://upload.wikimedia.org/wikipedia/commons/test.jpg", "Author",
                                       "https://creativecommons.org/licenses/by/4.0/", "cc-by-4.0")
        self.message("/images WAT")
        self.click(next(iter(self.buttons().values())))
        button = next(iter(self.buttons().values()))
        call_command("venue_catalog", "photo-revoke", branch.key, "--image", photo.image_url)
        self.click(button)
        self.assertFalse(PhotoReference.objects.get(pk=photo.pk).active)
        fetch.assert_not_called()
        self.client_api.attach.assert_not_called()

    @patch("catalog.bot.run_research")
    def test_expiration_and_session_revocation_prevent_lookup(self, model):
        self.add_branch()
        with patch("catalog.bot.time.monotonic", return_value=100):
            self.message("/search WAT")
        with patch("catalog.bot.time.monotonic", return_value=1001):
            self.click(next(iter(self.buttons().values())))
        self.message("/search WAT")
        button = next(iter(self.buttons().values()))
        Access.objects.filter(user=self.user).update(state="deactivated")
        self.click(button)
        model.assert_not_called()

    @patch("scout.public_pages.socket.getaddrinfo")
    @patch("scout.public_pages.socket.create_connection")
    def test_photo_fetch_rejects_nonpublic_resolution(self, connect, lookup):
        lookup.return_value = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443))]
        with self.assertRaises(ValueError):
            PublicHTTPSConnection("images.example").connect()
        connect.assert_not_called()

    @patch("catalog.images.PublicHTTPSConnection")
    def test_photo_is_reencoded_in_memory(self, connection):
        output = BytesIO()
        Image.new("RGBA", (32, 20)).save(output, format="PNG")
        response = connection.return_value.getresponse.return_value.__enter__.return_value
        response.status = 200
        response.headers.get_content_type.return_value = "image/png"
        response.read.return_value = output.getvalue()
        result = fetch_photo("https://images.example/store.png")
        with Image.open(BytesIO(result)) as photo:
            self.assertEqual((photo.format, photo.mode, photo.size), ("JPEG", "RGB", (32, 20)))

    @patch.dict("os.environ", {"KAPPY_SEARCH_URL": "http://127.0.0.1:8088/search"})
    @patch("catalog.images.research._request_json", return_value={"results": [
        {"title": "Venue page", "url": "https://example.org/store", "img_src": "https://example.org/raw.png"}]})
    def test_searx_image_search_returns_page_links_only(self, request):
        self.assertEqual(image_links("WAT"), {"https://example.org/store": "Venue page"})
        self.assertIn("categories=images", request.call_args.args[0])

    @patch.dict("os.environ", {"KAPPY_SEARCH_URL": "http://127.0.0.1:8088/search"})
    @patch("research._request_json", return_value={"results": [
        {"title": "Maps", "url": "https://www.google.com/maps/place/WAT", "content": "Maps listing"},
        {"title": "Venue page", "url": "https://example.org/store", "content": "Venue description"}]})
    def test_catalog_extraction_excludes_maps_content_before_model(self, _request):
        sources = research._lookup("WAT", "Phnom Penh", independent_sources=True)
        self.assertEqual([row["url"] for row in sources], ["https://example.org/store"])

    @patch("scout.telegram_transport.build_opener")
    @patch("scout.telegram_worker.close_old_connections")
    def test_poll_starts_catalog_menu_through_real_command(self, _close_connections, opener):
        from tempfile import TemporaryDirectory
        response = {"ok": True, "result": [{"update_id": 1, "message": {
            "chat": {"id": 41, "type": "private"}, "from": {"id": 41, "is_bot": False}, "text": "/start",
        }}]}
        request = opener.return_value.open
        request.side_effect = [BytesIO(json.dumps(response).encode()),
                               BytesIO(b'{"ok":true,"result":{"message_id":2}}'), KeyboardInterrupt]
        environment = {"KAPPY_TELEGRAM_BOT_TOKEN": "123:" + "synthetic_" * 4,
                       "KAPPY_TELEGRAM_MEMBERS": json.dumps({"41": self.user.pk})}
        with TemporaryDirectory() as folder, self.settings(STATE=Path(folder)), patch.dict("os.environ", environment, clear=True):
            call_command("telegram_scout", "--poll", stdout=StringIO())
        first, menu, _ = [json.loads(call.args[0].data) for call in request.call_args_list]
        self.assertIn("callback_query", first["allowed_updates"])
        self.assertEqual([row[0]["text"] for row in menu["reply_markup"]["inline_keyboard"]],
                         ["🔎 Research a venue", "📍 Paste a Maps link", "📷 Get photos"])

    def test_queue_writes_spreadsheet_safe_csv(self):
        self.add_lead(name="=1+1")
        output = StringIO()
        call_command("venue_catalog", "queue", "--batch", "bkk-pilot", stdout=output)
        self.assertIn("'=1+1", output.getvalue())

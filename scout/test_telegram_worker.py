import fcntl
import json
import os
from io import BytesIO, StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from unittest.mock import ANY, Mock, patch
from uuid import uuid4

from django.contrib.auth.models import User
from django.core.management import call_command, CommandError
from django.test import SimpleTestCase, TestCase, override_settings

from .models import Access, Audit, Batch, Rate
from .research_service import run_research
from .telegram_messages import HELP
from .onboarding import FULL, _evidence_groups
from .telegram_transport import TelegramError, _api_error
from .telegram_worker import UPDATE_LIFETIME, dispatch, member_bindings, poll


def private_update(text="WILD Phnom Penh", uid=41, **message):
    return {"update_id": 100, "message": {"chat": {"type": "private", "id": uid},
            "from": {"is_bot": False, "id": uid}, "text": text, **message}}


TEST_TOKEN = "123:" + "x" * 32
Q_FIXTURE = Path(__file__).resolve().parents[1] / "tests/fixtures/q-specialty-coffee-street-163.json"
Q_SHARE = "https://maps.app.goo.gl/zVubC1i8cxjPcMVR8?g_st=ic"
Q_LISTING = ("https://maps.google.com/?q=Q+Specialty+Coffee,+St+163,+Phnom+Penh+120110"
             "&ftid=0x310951307e9a7f63:0x8e7013d26be89f39&g_st=ic")


def callback_update(data, message_id, uid=41, callback_id="tap"):
    return {"callback_query": {"id": callback_id, "from": {"id": uid, "is_bot": False},
                               "message": {"message_id": message_id, "chat": {"id": uid, "type": "private"}},
                               "data": data}}


def photo_fixture(index):
    return {"content": b"fixture-jpeg" + bytes([index]), "credit": f"Fixture photographer {index}",
            "license": "cc-by-4.0", "source_url": f"https://images.example/photo/{index}",
            "permission_url": "https://creativecommons.org/licenses/by/4.0/"}


@override_settings(CATALOG_ENABLED=False)
class TelegramDispatchTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("telegram-member@example.test")
        Access.objects.create(user=self.user, state="active")
        self.members = {41: self.user.pk}
        self.send = Mock()

    def deliver(self, update):
        dispatch(update, self.members, self.send)

    @patch.dict(os.environ, {}, clear=True)
    def test_private_fixture_search_reaches_member_and_creates_owned_audit_and_history(self):
        self.deliver(private_update("/research WILD Phnom Penh"))
        batch = Batch.objects.get(user=self.user, mode="demo", count=1)
        venue = batch.result["results"][0]["venue"]
        self.assertEqual(venue["id"], "wild-phnom-penh")
        self.assertTrue(Audit.objects.filter(actor=self.user, action="research", target=batch.pk).exists())
        self.assertTrue(self.send.called)
        replies = []
        for call in self.send.call_args_list:
            recipient, reply = call.args
            self.assertEqual(recipient, 41)
            replies.append(reply)
        self.assertIn(venue["address"], "\n".join(replies))
        self.assertIn("Demo record", "\n".join(replies))

    @patch("scout.telegram_worker.run_research")
    def test_unauthorized_or_nonprivate_updates_are_ignored(self, engine):
        updates = [
            private_update(uid=40),
            private_update(chat={"id": 41, "type": "group"}),
            private_update(chat={"id": 42, "type": "private"}),
            private_update(chat={"id": True, "type": "private"}),
            private_update(**{"from": {"id": 41, "is_bot": True}}),
            private_update(business_connection_id="fixture"),
            private_update(sender_chat={"id": 41, "type": "channel"}),
            {"edited_message": private_update()["message"]},
        ]
        for update in updates:
            with self.subTest(update=update):
                self.deliver(update)
        for state, enabled in (("pending", True), ("deactivated", True), ("active", False)):
            Access.objects.filter(user=self.user).update(state=state)
            User.objects.filter(pk=self.user.pk).update(is_active=enabled)
            self.deliver(private_update())
            self.deliver(private_update("/help"))
        engine.assert_not_called()
        self.send.assert_not_called()

    @patch("scout.research_service.research.research")
    def test_help_and_invalid_requests_never_spend_provider_quota(self, engine):
        self.deliver(private_update("/help"))
        self.send.assert_called_once_with(41, HELP)
        for text in ("/research", "/unsupported", "/near", "x" * 2049):
            self.send.reset_mock()
            self.deliver(private_update(text))
            self.send.assert_called_once()
            self.assertEqual(self.send.call_args.args[0], 41)
        self.assertFalse(Rate.objects.exists())
        self.assertFalse(Batch.objects.exists())
        engine.assert_not_called()

    @patch.dict(os.environ, {}, clear=True)
    def test_generation_revoked_during_lookup_prevents_first_delivery(self):
        def revoke_after_lookup(*args, **kwargs):
            result = run_research(*args, **kwargs)
            Access.objects.filter(user=self.user).update(generation=uuid4())
            return result

        with patch("scout.telegram_worker.run_research", side_effect=revoke_after_lookup):
            self.deliver(private_update())
        self.assertTrue(Batch.objects.filter(user=self.user).exists())
        self.send.assert_not_called()

    @patch.dict(os.environ, {}, clear=True)
    def test_disabled_during_first_part_prevents_remaining_replies(self):
        self.send.side_effect = lambda *args: User.objects.filter(pk=self.user.pk).update(is_active=False)
        with patch("scout.telegram_worker.format_result", return_value=["first", "second"]):
            self.deliver(private_update())
        self.send.assert_called_once_with(41, "first")

    @patch("scout.telegram_transport.build_opener")
    def test_poll_command_delivers_fixture_reply_and_exits_cleanly(self, opener):
        updates = {"ok": True, "result": [private_update("/research WILD Phnom Penh")]}
        sent = {"ok": True, "result": {"message_id": 1}}
        requests = opener.return_value.open
        requests.side_effect = [
            BytesIO(json.dumps(updates).encode()),
            BytesIO(json.dumps(sent).encode()),
            KeyboardInterrupt,
        ]
        env = {
            "KAPPY_TELEGRAM_BOT_TOKEN": TEST_TOKEN,
            "KAPPY_TELEGRAM_MEMBERS": json.dumps(self.members),
        }
        output = StringIO()
        with TemporaryDirectory() as directory, self.settings(STATE=Path(directory)), patch.dict(os.environ, env, clear=True):
            call_command("telegram_scout", "--poll", stdout=output)
            cursor = json.loads((Path(directory) / "telegram-123.cursor").read_text())
        self.assertEqual(cursor["next"], 101)
        first_poll, reply, next_poll = [call.args[0] for call in requests.call_args_list]
        self.assertTrue(first_poll.full_url.endswith("/getUpdates"))
        self.assertNotIn("offset", json.loads(first_poll.data))
        self.assertTrue(reply.full_url.endswith("/sendMessage"))
        self.assertTrue(next_poll.full_url.endswith("/getUpdates"))
        self.assertEqual(json.loads(next_poll.data)["offset"], 101)
        body = json.loads(reply.data)
        self.assertEqual(body["chat_id"], 41)
        self.assertIn("Demo record", body["text"])
        self.assertIn("WILD Phnom Penh", body["text"])
        self.assertIn("Reservations", body["text"])
        self.assertNotIn("https://", body["text"])
        self.assertTrue(Batch.objects.filter(user=self.user, mode="demo", count=1).exists())
        self.assertIn("Telegram polling stopped.", output.getvalue())

    @patch("scout.telegram_transport.build_opener")
    def test_poll_command_leaves_inbox_alone_without_an_approved_member(self, opener):
        env = {
            "KAPPY_TELEGRAM_BOT_TOKEN": TEST_TOKEN,
            "KAPPY_TELEGRAM_MEMBERS": json.dumps(self.members),
        }
        Access.objects.filter(user=self.user).update(state="deactivated")
        with TemporaryDirectory() as directory, self.settings(STATE=Path(directory)), patch.dict(os.environ, env, clear=True):
            with self.assertRaisesMessage(CommandError, "Link at least one approved, active Scout member"):
                call_command("telegram_scout", "--poll", stdout=StringIO())
            self.assertFalse((Path(directory) / "telegram-123.cursor").exists())
        opener.return_value.open.assert_not_called()

    @patch("catalog.bot.time.sleep")
    @patch("catalog.bot.result_photos", return_value=[photo_fixture(1), photo_fixture(2)])
    @patch("catalog.bot.run_research")
    @patch("scout.telegram_transport.build_opener")
    def test_poll_screenshot_link_sends_album_then_inline_details(self, opener, run, photos, _sleep):
        fixture = json.loads(Q_FIXTURE.read_text())
        other = User.objects.create_user("other-member@example.test")
        Access.objects.create(user=other, state="active")
        self.members[42] = other.pk
        keyboards, updates, methods, texts = {}, [], [], []
        update_ids = iter(range(100, 120))
        message_ids = iter(range(1, 30))
        card_id = 3

        def tap(message_id, label, uid=41):
            data = next(button["callback_data"] for row in keyboards[message_id] for button in row
                        if button["text"] == label)
            return callback_update(data, message_id, uid)

        def request(http, **options):
            method = http.full_url.rsplit("/", 1)[1]
            methods.append(method)
            body = json.loads(http.data) if method != "sendMediaGroup" else None
            if method == "getUpdates":
                self.assertEqual(body["allowed_updates"], ["message", "callback_query"])
                if not updates:
                    raise KeyboardInterrupt
                item = updates.pop(0)()
                result = [{**item, "update_id": next(update_ids)}]
            elif method == "answerCallbackQuery":
                result = True
            elif method == "sendMediaGroup":
                self.assertIn(b'attach://', http.data)
                self.assertIn(b'fixture-jpeg', http.data)
                self.assertIn(b'Fixture photographer 2', http.data)
                self.assertNotIn(b'reply_markup', http.data)
                result = [{"message_id": 90}, {"message_id": 91}]
            elif method == "sendMessage":
                mid = next(message_ids)
                texts.append((body["chat_id"], body["text"]))
                keyboards[mid] = body.get("reply_markup", {}).get("inline_keyboard", [])
                result = {"message_id": mid}
            elif method == "editMessageText":
                self.assertEqual((body["message_id"], body["text"]), (2, "Checking another source…"))
                result = {"message_id": 2}
            elif method == "deleteMessage":
                self.assertEqual(body["message_id"], 2)
                result = True
            else:
                self.fail(f"Unexpected method {method}")
            return BytesIO(json.dumps({"ok": True, "result": result}).encode())

        updates.extend([
            lambda: private_update("/start"),
            lambda: private_update(Q_SHARE),
            lambda: tap(card_id, "🔎 Research a venue", uid=42),
        ])
        env = {"KAPPY_TELEGRAM_BOT_TOKEN": TEST_TOKEN, "KAPPY_TELEGRAM_MEMBERS": json.dumps(self.members),
               "KAPPY_OFFICIAL_DOMAINS": "q.example"}
        opener.return_value.open.side_effect = request
        with (TemporaryDirectory() as directory, self.settings(STATE=Path(directory)),
              patch.dict(os.environ, env, clear=True),
              patch("scout.telegram_messages.PublicHTTPSConnection") as share_http):
            response = share_http.return_value.getresponse.return_value.__enter__.return_value
            response.status = 302
            response.getheader.return_value = Q_LISTING
            venues = _evidence_groups(fixture["model"], {item["id"]: item for item in fixture["sources"]},
                                      fixture["name"], fixture["locality"], FULL, ())
            self.assertEqual(len(venues), 1)
            def researched(user, inputs, locality, *, selection, progress):
                self.assertEqual(inputs, [Q_LISTING])
                progress()
                progress()
                return {"mode": "live", "results": [{"status": "matched", "venue": venues[0]}]}
            run.side_effect = researched
            with self.assertLogs("catalog.bot", level="INFO") as logged:
                call_command("telegram_scout", "--poll", stdout=StringIO())
            self.assertIn("Telegram Maps share outcome=resolved", "\n".join(logged.output))
            self.assertNotIn(Q_SHARE, "\n".join(logged.output))
            self.assertNotIn("Q Specialty Coffee", "\n".join(logged.output))
        self.assertEqual([label for _, label in texts[:2]], [
            "Send a venue name or paste a Google Maps link.", "Searching…",
        ])
        self.assertEqual([row[0]["text"] for row in keyboards[1]],
                         ["🔎 Research a venue", "📍 Paste a Maps link", "📷 Get photos"])
        self.assertEqual(keyboards[1][0][0]["style"], "primary")
        links = {row[0]["text"]: row[0].get("url") for row in keyboards[card_id]}
        mapped = links["Open submitted Google Maps link"]
        self.assertIn("ftid=0x310951307e9a7f63%3A0x8e7013d26be89f39", mapped)
        self.assertNotIn("g_st", mapped)
        card_text = texts[2][1]
        self.assertIn("☕ Q Specialty Coffee", card_text)
        self.assertIn("#12 Street 163", card_text)
        self.assertIn("07:00–18:00", card_text)
        self.assertIn("Flat white", card_text)
        self.assertIn("+855 12 345 678", card_text)
        for hidden in ("https://", "No verified"):
            self.assertNotIn(hidden, card_text)
        self.assertEqual(texts[3], (42, "That button expired."))
        self.assertTrue(all("https://" not in body for _, body in texts))
        self.assertEqual(methods.count("answerCallbackQuery"), 1)
        self.assertEqual((methods.count("editMessageText"), methods.count("deleteMessage")), (1, 1))
        media_at = methods.index("sendMediaGroup")
        self.assertEqual(methods[media_at + 1], "sendMessage")
        self.assertTrue({"More", "Contacts", "Menu"}.isdisjoint(links))
        self.assertEqual(sum("☕ Q Specialty Coffee" in body for _, body in texts), 1)
        run.assert_called_once()
        photos.assert_called_once()

    @patch("catalog.bot.google_photos.details_for_branch")
    @patch("catalog.bot.google_photos.details_enabled")
    @patch("catalog.bot.run_research")
    @patch("catalog.bot.expand_maps_share", return_value=Q_LISTING)
    def test_unverified_maps_lookup_keeps_listing_and_uses_opt_in_places(self, _expand, run, enabled, details):
        from catalog.bot import CatalogChat
        details.return_value = {"name": "Q Specialty Coffee", "address": "Street 163, Phnom Penh",
                                "hours": ["Monday: 7:00 AM – 6:00 PM"], "rating": 4.8,
                                "phone": "+855 12 345 678", "attributions": []}
        for mode, opt_in in (("live", False), ("demo", True), ("live", True)):
            with self.subTest(mode=mode, opt_in=opt_in):
                run.return_value = {"mode": mode, "results": [{"status": "unverified", "input": Q_LISTING}]}
                enabled.return_value = opt_in
                client = Mock()
                dispatch(private_update(Q_SHARE), self.members, client.send, CatalogChat(client))
                _, card, keyboard = client.send.call_args.args
                maps_button = keyboard[0][0]
                self.assertIn("ftid=", maps_button["url"])
                self.assertNotIn("g_st", maps_button["url"])
                self.assertNotIn("https://", card)
                if mode == "live" and opt_in:
                    self.assertIn("Google Maps\nQ Specialty Coffee", card)
                    self.assertIn("Monday: 7:00 AM – 6:00 PM", card)
                    self.assertIn("No verified photo found for this branch.", card)
                else:
                    self.assertEqual(maps_button["text"], "Open submitted Google Maps link")
                    details.assert_not_called()
                client.attach.assert_not_called()
                client.album.assert_not_called()
        details.assert_called_once_with("Q Specialty Coffee", "St 163, Phnom Penh 120110", place_id="", pin=(),
                                        allow_street_postcode=True)

    @patch.dict(os.environ, {}, clear=True)
    def test_navigation_discards_stale_prompt_and_keeps_real_branches_distinct(self):
        from catalog.bot import CatalogChat, TTL
        client = Mock()
        bot = CatalogChat(client)

        def message(text):
            dispatch(private_update(text), self.members, client.send, bot)

        def button(label):
            return next(item["callback_data"] for row in client.send.call_args.args[2] for item in row
                        if item["text"] == label)

        def tap(data):
            dispatch(callback_update(data, 1), self.members, client.send, bot)

        now = monotonic()
        with patch("catalog.bot.time.monotonic", return_value=now - TTL - 1):
            message("/start")
            find = button("🔎 Research a venue")
        tap(find)
        self.assertIn("expired", client.answer.call_args.args[1])
        tap(button("🔎 Research a venue"))
        cancel = button("Cancel")
        tap(button("Back"))
        self.assertEqual(client.send.call_args.args[1], "Send a venue name or paste a Google Maps link.")
        tap(cancel)
        self.assertEqual(client.send.call_args.args[1], "That button expired.")
        tap(button("🔎 Research a venue"))
        tap(button("Cancel"))
        self.assertEqual(client.send.call_args.args[1], "Search cancelled.")
        message("WAT Chocolate")
        self.assertIn("Several branches", client.send.call_args.args[1])
        message("/start")
        tap(button("🔎 Research a venue"))
        tap(button("Research modes"))
        tap(button("Information only"))
        message("WAT Chocolate")
        self.assertIn("Several branches", client.send.call_args.args[1])
        keyboard = client.send.call_args.args[2]
        labels = {item["text"]: item["callback_data"] for row in keyboard for item in row}
        bkk = next(label for label in labels if "BKK1" in label)
        riverside = next(label for label in labels if "Riverside" in label)
        tap(labels[bkk])
        self.assertIn("BKK1", client.send.call_args.args[1])
        tap(labels[riverside])
        self.assertEqual(client.send.call_args.args[1], "That button expired.")
        client.attach.assert_not_called()

    @patch("catalog.bot.run_research", wraps=run_research)
    @patch.dict(os.environ, {}, clear=True)
    def test_session_revoked_during_callback_acknowledgment_prevents_lookup(self, run):
        from catalog.bot import CatalogChat
        client = Mock()
        bot = CatalogChat(client)
        dispatch(private_update("/start"), self.members, client.send, bot)
        find = client.send.call_args.args[2][0][0]["callback_data"]
        dispatch(callback_update(find, 1), self.members, client.send, bot)
        dispatch(private_update("WAT Chocolate"), self.members, client.send, bot)
        run.reset_mock()
        branch = client.send.call_args.args[2][0][0]["callback_data"]
        client.answer.side_effect = lambda *args: Access.objects.filter(user=self.user).update(generation=uuid4())
        dispatch(callback_update(branch, 3), self.members, client.send, bot)
        run.assert_not_called()

    @patch.dict(os.environ, {}, clear=True)
    @patch("catalog.bot.find_images")
    def test_full_command_keeps_csv_and_photo_lookup_without_postgres(self, find):
        from catalog.bot import CatalogChat
        client = Mock()
        find.return_value = None
        dispatch(private_update("/search WILD Phnom Penh"), self.members, client.send, CatalogChat(client))
        self.assertIn("WILD", client.send.call_args.args[1])
        self.assertEqual(client.attach.call_args.args[1], "document")
        self.assertIn(b"Record key", client.attach.call_args.args[2])
        find.assert_called_once()

    def test_custom_and_mode_back_restore_the_previous_screen(self):
        from catalog.bot import CatalogChat
        client = Mock()
        bot = CatalogChat(client)
        def button(label):
            return next(button["callback_data"] for row in client.send.call_args.args[2] for button in row
                        if button["text"] == label)
        def tap(token):
            dispatch(callback_update(token, 1), self.members, client.send, bot)

        dispatch(private_update("/start"), self.members, client.send, bot)
        for label in ("🔎 Research a venue", "Research modes", "Information only", "Back", "Custom"):
            tap(button(label))
        old_back = button("Back")
        tap(button("+ Hours"))
        run = button("Run")
        tap(old_back)
        self.assertIn("expired", client.answer.call_args.args[1])
        tap(run)
        tap(button("Back"))
        self.assertIn("Hours", client.send.call_args.args[1])
        self.assertTrue(button("✓ Hours"))

    @patch("catalog.bot.result_photos")
    @patch("catalog.bot.photo_branches", return_value=[{"name": "Q Specialty Coffee", "address": "12 Street 163"}])
    @patch("catalog.bot.run_research")
    def test_get_photos_sends_media_without_gemini_or_result_card(self, run, resolve, photos):
        from catalog.bot import CatalogChat
        client = Mock()
        bot = CatalogChat(client)
        listing = "https://www.google.com/maps/place/Q+Specialty+Coffee/"
        for attachments in ([], [photo_fixture(1)]):
            client.reset_mock()
            photos.return_value = attachments
            dispatch(private_update("/start"), self.members, client.send, bot)
            button = client.send.call_args.args[2][2][0]["callback_data"]
            dispatch(callback_update(button, 1), self.members, client.send, bot)
            dispatch(private_update(listing), self.members, client.send, bot)
            messages = [call.args[1] for call in client.send.call_args_list]
            self.assertIn("Searching…", messages)
            empty = "No verified photo found for this branch."
            self.assertEqual(empty in messages, not attachments)
            self.assertTrue(all(not body.startswith("☕") for body in messages))
            self.assertEqual(client.attach.call_count, int(bool(attachments)))
            client.delete_message.assert_called_once()
        resolve.assert_called_with(listing, "Phnom Penh")
        run.assert_not_called()

    @patch("catalog.bot.time.sleep")
    @patch("catalog.bot.result_photos")
    def test_result_card_for_zero_one_three_and_rejected_attachments(self, photos, _sleep):
        from catalog.bot import CatalogChat
        with patch.dict(os.environ, {}, clear=True):
            for count, failure in ((0, None), (1, None), (3, None), (2, 400), (2, 500)):
                with self.subTest(count=count, failure=failure):
                    client = Mock()
                    if failure:
                        client.album.side_effect = _api_error(failure)
                    bot = CatalogChat(client)
                    photos.return_value = [photo_fixture(index) for index in range(count)]
                    dispatch(private_update("/start"), self.members, client.send, bot)
                    find = client.send.call_args.args[2][0][0]["callback_data"]
                    dispatch(callback_update(find, 1), self.members, client.send, bot)
                    dispatch(private_update(), self.members, client.send, bot)
                    self.assertIn("☕ WILD Phnom Penh", client.send.call_args.args[1])
                    self.assertEqual(client.attach.call_count, int(count == 1))
                    self.assertEqual(client.album.call_count, int(count > 1))
                    if count == 1:
                        self.assertIn("Source", client.attach.call_args.args[3])
                        self.assertEqual(client.attach.call_args.kwargs["parse_mode"], "HTML")

    @patch("catalog.bot.result_photos", return_value=[])
    @patch("catalog.bot.google_photos.rating_for_branch")
    def test_live_rating_and_exact_map_link_require_worker_opt_in(self, rating, _photos):
        from catalog.bot import CatalogChat
        import research

        exact = "https://www.google.com/maps/place/WILD/"
        rating.return_value = {"rating": 4.6, "mapsUrl": exact, "attributions": [{"name": "Fixture Maps Data"}]}
        with patch.dict(os.environ, {}, clear=True):
            result = research.research(["WILD Phnom Penh"])
        listing = "https://www.google.com/maps/place/WILD+Phnom+Penh/data=!3d11.55713!4d104.92546"
        result["results"][0]["venue"]["mapsUrl"] = listing
        env = {
            "KAPPY_TELEGRAM_GOOGLE_RATINGS": "1",
            "KAPPY_GOOGLE_PLACES_API_KEY": "fixture-test-places-key",
            "KAPPY_GOOGLE_TERMS_URL": "https://site.example/terms",
            "KAPPY_GOOGLE_PRIVACY_URL": "https://site.example/privacy",
        }
        for mode, enabled in (("live", False), ("demo", True), ("live", True)):
            with self.subTest(mode=mode, enabled=enabled):
                client = Mock()
                bot = CatalogChat(client)
                with patch.dict(os.environ, env if enabled else {}, clear=True), \
                        patch("catalog.bot.run_research", return_value={**result, "mode": mode}):
                    dispatch(private_update("/start"), self.members, client.send, bot)
                    find = client.send.call_args.args[2][0][0]["callback_data"]
                    dispatch(callback_update(find, 1), self.members, client.send, bot)
                    dispatch(private_update(), self.members, client.send, bot)
                _, text, keyboard = client.send.call_args.args
                expected = mode == "live" and enabled
                self.assertEqual("⭐ 4.6 · Google Maps · Fixture Maps Data" in text, expected)
                self.assertEqual(keyboard[0][0]["url"], exact if expected else listing)
        rating.assert_called_once()


class StopPolling(Exception):
    pass


class TelegramPollingTests(SimpleTestCase):
    def setUp(self):
        feature = self.settings(CATALOG_ENABLED=False)
        feature.enable()
        self.addCleanup(feature.disable)
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.state = Path(directory.name)
        self.client_api = Mock(bot_id=123)
        self.cursor = self.state / "telegram-123.cursor"

    def test_binding_parser_rejects_invalid_or_ambiguous_accounts(self):
        self.assertEqual(member_bindings('{"41": 2, "42": 3}'), {41: 2, 42: 3})
        for raw in ("{}", "[]", "invalid", '{"0":2}', '{"01":2}', '{"４１":2}', '{"1":0}',
                    '{"1":true}', '{"1":"2"}', '{"1":2,"2":2}', '{"41":1,"41":2}',
                    '{"4503599627370496":1}', '{"1":9223372036854775808}'):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                member_bindings(raw)

    def test_failed_dispatch_is_claimed_once_across_restarts(self):
        first = private_update()
        def fail_after_claim(*args):
            self.assertEqual(json.loads(self.cursor.read_text())["next"], 101)
            raise TelegramError("delivery uncertain")

        self.client_api.updates.return_value = [first]
        with patch("scout.telegram_worker.dispatch", side_effect=fail_after_claim), self.assertRaises(TelegramError):
            poll(self.client_api, {}, self.state)

        second = {**first, "update_id": 101}
        self.client_api.updates.reset_mock()
        self.client_api.updates.side_effect = [[first, second], StopPolling]
        with patch("scout.telegram_worker.dispatch") as deliver, self.assertRaises(StopPolling):
            poll(self.client_api, {}, self.state)
        self.assertEqual([call.args for call in self.client_api.updates.call_args_list], [(101,), (102,)])
        deliver.assert_called_once_with(second, {}, self.client_api.send, ANY)

    def test_idle_cursor_accepts_a_new_lower_update_id(self):
        self.cursor.write_text(json.dumps({"next": 250, "at": 100}))
        update = private_update()
        self.client_api.updates.side_effect = [[update], StopPolling]
        with patch("scout.telegram_worker.time.time", return_value=101 + UPDATE_LIFETIME), \
                patch("scout.telegram_worker.dispatch") as deliver, self.assertRaises(StopPolling):
            poll(self.client_api, {}, self.state)
        self.assertEqual([call.args for call in self.client_api.updates.call_args_list], [(None,), (101,)])
        deliver.assert_called_once_with(update, {}, self.client_api.send, ANY)

    def test_blocked_chat_skips_only_its_update(self):
        updates = [private_update(), {**private_update(uid=42), "update_id": 101}]
        self.client_api.updates.side_effect = [[updates[0]], [updates[1]], StopPolling]
        with patch("scout.telegram_worker.dispatch", side_effect=[_api_error(403), None]) as deliver, \
                self.assertRaises(StopPolling):
            poll(self.client_api, {}, self.state)
        self.assertEqual([call.args[0] for call in deliver.call_args_list], updates)
        self.assertEqual(json.loads(self.cursor.read_text())["next"], 102)

    def test_invalid_cursor_stops_before_polling(self):
        for raw in ("truncated", "[]", '{"next":true,"at":123}', '{"next":1,"at":"oops"}',
                    '{"next":1,"at":NaN}', '{"next":1,"at":Infinity}'):
            self.cursor.write_text(raw)
            with self.subTest(raw=raw), self.assertRaises(TelegramError):
                poll(self.client_api, {}, self.state)
        self.client_api.updates.assert_not_called()

    def test_polling_and_restore_both_require_the_worker_lock(self):
        backup = self.state / "backup"
        backup.mkdir(mode=0o700)
        (backup / "pilot.sqlite3").touch(mode=0o600)
        (backup / "secret-key").write_text("x" * 64)
        (backup / "secret-key").chmod(0o600)
        env = {"KAPPY_TELEGRAM_BOT_TOKEN": TEST_TOKEN, "KAPPY_TELEGRAM_MEMBERS": '{"41": 1}'}
        with (self.state / "telegram.lock").open("a") as lock, self.settings(STATE=self.state), \
                patch.dict(os.environ, env, clear=True), \
                patch("scout.management.commands.telegram_scout.poll") as poll_mock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaises(CommandError):
                call_command("telegram_scout", "--poll", stdout=StringIO())
            with self.assertRaisesMessage(CommandError, "Stop the pilot service and Telegram worker"):
                call_command("pilot_backup", str(backup), "--restore", stdout=StringIO())
            poll_mock.assert_not_called()

import io
import json
import unittest
from email import policy
from email.parser import BytesParser
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from research import NoRedirect
from scout.telegram_transport import TelegramClient, TelegramError


TOKEN = "123456:" + "stub_" * 7


class TelegramTransportTests(unittest.TestCase):
    def setUp(self):
        mock_opener = patch("scout.telegram_transport.build_opener")
        factory = mock_opener.start()
        self.addCleanup(mock_opener.stop)
        self.client = TelegramClient(TOKEN)
        self.open = factory.return_value.open
        self.assertIsInstance(factory.call_args.args[0], NoRedirect)
        self.assertIsNone(factory.call_args.args[0].redirect_request(None, None, 302, "", {}, "https://elsewhere.test"))

    def response(self, result):
        self.open.return_value = io.BytesIO(json.dumps(result).encode())

    def test_bounded_poll_and_offset(self):
        self.assertEqual(self.client.bot_id, 123456)
        for offset in (None, 74):
            self.response({"ok": True, "result": [{"update_id": 74}]})
            self.assertEqual(self.client.updates(offset), [{"update_id": 74}])
            request = self.open.call_args.args[0]
            self.assertEqual(request.full_url, "https://api.telegram.org/bot" + TOKEN + "/getUpdates")
            self.assertEqual(request.get_method(), "POST")
            self.assertEqual(self.open.call_args.kwargs["timeout"], 35)
            payload = {"allowed_updates": ["message"], "limit": 1, "timeout": 25}
            if offset is not None:
                payload["offset"] = offset
            self.assertEqual(json.loads(request.data), payload)

    def test_reply_is_plain_protected_text_without_previews(self):
        self.response({"ok": True, "result": {"message_id": 2}})
        self.assertEqual(self.client.send(123, "កាហ្វេ <caption> & https://public.example"), 2)
        request = self.open.call_args.args[0]
        self.assertEqual(request.full_url, "https://api.telegram.org/bot" + TOKEN + "/sendMessage")
        self.assertEqual(json.loads(request.data), {
            "chat_id": 123, "text": "កាហ្វេ <caption> & https://public.example",
            "protect_content": True, "link_preview_options": {"is_disabled": True},
        })

    def test_status_message_can_be_edited_and_deleted(self):
        self.response({"ok": True, "result": {"message_id": 12}})
        self.client.edit_text(41, 12, "Checking another source…")
        request = self.open.call_args.args[0]
        self.assertTrue(request.full_url.endswith("/editMessageText"))
        self.assertEqual(json.loads(request.data), {
            "chat_id": 41, "message_id": 12, "text": "Checking another source…",
            "link_preview_options": {"is_disabled": True},
        })
        self.response({"ok": True, "result": True})
        self.client.delete_message(41, 12)
        request = self.open.call_args.args[0]
        self.assertTrue(request.full_url.endswith("/deleteMessage"))
        self.assertEqual(json.loads(request.data), {"chat_id": 41, "message_id": 12})

    def test_status_methods_validate_target_text_and_telegram_confirmation(self):
        for chat_id, message_id in ((True, 1), (-4, 1), (41, True), (41, 0)):
            with self.subTest(chat_id=chat_id, message_id=message_id):
                with self.assertRaises(TelegramError):
                    self.client.edit_text(chat_id, message_id, "Status")
                with self.assertRaises(TelegramError):
                    self.client.delete_message(chat_id, message_id)
        for text in (" ", "😀" * 2049, "\ud800"):
            with self.assertRaises(TelegramError):
                self.client.edit_text(41, 12, text)
        self.open.assert_not_called()
        self.response({"ok": True, "result": {"message_id": 13}})
        with self.assertRaisesRegex(TelegramError, "confirm"):
            self.client.edit_text(41, 12, "Status")
        self.response({"ok": True, "result": 1})
        with self.assertRaisesRegex(TelegramError, "confirm"):
            self.client.delete_message(41, 12)

    def test_invalid_target_length_token_or_offset_never_sent(self):
        for token in ("", None, "100:tiny", TOKEN + "?query", TOKEN + "/bad", TOKEN + "\n"):
            with self.subTest(token_type=type(token).__name__), self.assertRaises(TelegramError):
                TelegramClient(token)
        for target in (True, -1001, 0, 1 << 52, "@channel", "42"):
            with self.subTest(target=target), self.assertRaises(TelegramError):
                self.client.send(target, "result")
        for text in ("", "  ", "😀" * 2049, "\ud800"):
            with self.assertRaises(TelegramError):
                self.client.send(123, text)
        for offset in (False, -1, "10"):
            with self.assertRaises(TelegramError):
                self.client.updates(offset)
        self.open.assert_not_called()

    def test_catalog_buttons_and_multipart_attachments(self):
        self.response({"ok": True, "result": []})
        self.client.updates(None, buttons=True)
        self.assertEqual(json.loads(self.open.call_args.args[0].data)["allowed_updates"], ["message", "callback_query"])
        keyboard = [[{"text": "Search venues", "callback_data": "v:test"}]]
        self.response({"ok": True, "result": {"message_id": 2}})
        self.client.send(41, "Choose", keyboard)
        self.assertEqual(json.loads(self.open.call_args.args[0].data)["reply_markup"], {"inline_keyboard": keyboard})
        for kind, api, filename in (("document", "sendDocument", "venue-brief.csv"), ("photo", "sendPhoto", "storefront.jpg")):
            self.response({"ok": True, "result": {"message_id": 3}})
            self.client.attach(41, kind, b"sample", "Source and attribution")
            request = self.open.call_args.args[0]
            self.assertTrue(request.full_url.endswith("/" + api))
            self.assertTrue(request.get_header("Content-type").startswith("multipart/form-data; boundary="))
            self.assertIn(f'name="{kind}"; filename="{filename}"'.encode(), request.data)
            self.assertIn(b"sample", request.data)
            self.assertIn(b"protect_content", request.data)
        self.response({"ok": True, "result": {"message_id": 4}})
        self.client.attach(41, "photo", b"sample", "Test Author · cc-by-4.0",
                           keyboard=[[{"text": "License", "url": "https://creativecommons.org/licenses/by/4.0/"}]])
        data = self.open.call_args.args[0].data
        self.assertIn(b'name="reply_markup"', data)
        self.assertIn(b'"text": "License"', data)
        self.response({"ok": True, "result": True})
        self.client.answer("callback-1", "Choose again")
        self.assertEqual(json.loads(self.open.call_args.args[0].data)["callback_query_id"], "callback-1")

    def test_redacted_api_and_transport_failures_without_retry(self):
        for code, hint in ((401, "token"), (403, "denied"), (409, "conflict"), (429, "rate-limited")):
            self.open.side_effect = HTTPError("https://example.test/" + TOKEN, code, TOKEN, {}, io.BytesIO())
            with self.assertRaisesRegex(TelegramError, hint) as caught:
                self.client.updates(None)
            self.assertEqual(caught.exception.status, code)
            self.assertNotIn(TOKEN, str(caught.exception))
            self.open.assert_called_once()
            self.open.reset_mock(side_effect=True)
        self.open.side_effect = URLError(TOKEN)
        with self.assertRaisesRegex(TelegramError, "connection") as caught:
            self.client.updates(None)
        self.assertNotIn(TOKEN, str(caught.exception))
        self.open.assert_called_once()

    def test_photo_group_upload_then_card_and_keyboard_edit(self):
        captions = ['α · <a href="https://photos.example/a">Source</a>', 'β', 'γ']
        photos = [(f"jpeg-{number}".encode(), caption) for number, caption in enumerate(captions, 1)]
        self.response({"ok": True, "result": [{"message_id": n} for n in (1, 2, 3)]})
        self.client.album(41, photos)
        request = self.open.call_args.args[0]
        self.assertTrue(request.full_url.endswith("/sendMediaGroup"))
        mime = ("Content-Type: " + request.get_header("Content-type") + "\r\n\r\n").encode() + request.data
        message = BytesParser(policy=policy.default).parsebytes(mime)
        parts = {part.get_param("name", header="content-disposition"): part for part in message.iter_parts()}
        self.assertEqual(set(parts), {"chat_id", "protect_content", "media", "photo1", "photo2", "photo3"})
        self.assertEqual(json.loads(parts["chat_id"].get_payload(decode=True)), 41)
        self.assertIs(json.loads(parts["protect_content"].get_payload(decode=True)), True)
        media = json.loads(parts["media"].get_payload(decode=True))
        for number, (contents, caption) in enumerate(photos, 1):
            name = f"photo{number}"
            self.assertEqual(media[number - 1], {
                "type": "photo", "media": f"attach://{name}", "caption": caption, "parse_mode": "HTML",
            })
            self.assertEqual(parts[name].get_content_type(), "image/jpeg")
            self.assertEqual(parts[name].get_payload(decode=True), contents)

        self.response({"ok": True, "result": {"message_id": 4}})
        keyboard = [[{"text": "More", "callback_data": "v:opaque"}]]
        message_id = self.client.send(41, "Venue card", keyboard)
        request = self.open.call_args.args[0]
        self.assertTrue(request.full_url.endswith("/sendMessage"))
        self.assertEqual(json.loads(request.data)["reply_markup"], {"inline_keyboard": keyboard})

        self.response({"ok": True, "result": {"message_id": 4}})
        choices = [[{"text": "Contacts", "callback_data": "v:new"}]]
        self.client.edit_keyboard(41, message_id, choices)
        request = self.open.call_args.args[0]
        self.assertTrue(request.full_url.endswith("/editMessageReplyMarkup"))
        self.assertEqual(json.loads(request.data), {
            "chat_id": 41, "message_id": 4, "reply_markup": {"inline_keyboard": choices},
        })

    def test_single_photo_supports_caption_links(self):
        self.response({"ok": True, "result": {"message_id": 1}})
        self.client.attach(41, "photo", b"jpeg", '<a href="https://photos.example/a">Source</a>', parse_mode="HTML")
        request = self.open.call_args.args[0]
        self.assertTrue(request.full_url.endswith("/sendPhoto"))
        self.assertIn(b'name="parse_mode"\r\n\r\nHTML\r\n', request.data)

    def test_invalid_albums_and_keyboard_edit_never_send(self):
        for photos in (None, [], [(b"jpeg", "caption")], [(b"jpeg", "caption")] * 4,
                       [(b"jpeg", "caption"), (b"", "caption")], [(b"jpeg", "caption"), (b"jpeg", "\ud800")]):
            with self.subTest(photos=photos), self.assertRaises(TelegramError):
                self.client.album(41, photos)
        for chat_id, message_id in ((True, 1), (-4, 1), (41, True), (41, 0)):
            with self.assertRaises(TelegramError):
                self.client.edit_keyboard(chat_id, message_id, [])
        self.open.assert_not_called()

    def test_malformed_or_oversized_responses_do_not_become_updates(self):
        for raw in (b"?" + TOKEN.encode(), b" " * (1024 * 1024 + 1), b"[]",
                    b'{"ok":true,"result":[{"update_id":false}]}',
                    json.dumps({"ok": False, "error_code": 409, "description": TOKEN}).encode()):
            self.open.return_value = io.BytesIO(raw)
            with self.assertRaises(TelegramError) as caught:
                self.client.updates(None)
            self.assertNotIn(TOKEN, str(caught.exception))
        self.response({"ok": True, "result": {}})
        with self.assertRaisesRegex(TelegramError, "confirm"):
            self.client.send(123, "result")

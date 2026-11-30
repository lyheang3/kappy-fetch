import io
import json
import unittest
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
        self.client.send(123, "កាហ្វេ <caption> & https://public.example")
        request = self.open.call_args.args[0]
        self.assertEqual(request.full_url, "https://api.telegram.org/bot" + TOKEN + "/sendMessage")
        self.assertEqual(json.loads(request.data), {
            "chat_id": 123, "text": "កាហ្វេ <caption> & https://public.example",
            "protect_content": True, "link_preview_options": {"is_disabled": True},
        })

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
            self.assertNotIn(TOKEN, str(caught.exception))
            self.open.assert_called_once()
            self.open.reset_mock(side_effect=True)
        self.open.side_effect = URLError(TOKEN)
        with self.assertRaisesRegex(TelegramError, "connection") as caught:
            self.client.updates(None)
        self.assertNotIn(TOKEN, str(caught.exception))
        self.open.assert_called_once()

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

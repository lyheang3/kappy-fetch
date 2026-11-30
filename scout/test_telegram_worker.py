import fcntl
import json
import os
from io import BytesIO, StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from uuid import uuid4

from django.contrib.auth.models import User
from django.core.management import call_command, CommandError
from django.test import SimpleTestCase, TestCase

from .models import Access, Audit, Batch, Rate
from .research_service import run_research
from .telegram_messages import HELP
from .telegram_transport import TelegramError
from .telegram_worker import UPDATE_LIFETIME, dispatch, member_bindings, poll


def private_update(text="WILD Phnom Penh", uid=41, **message):
    return {"update_id": 100, "message": {"chat": {"type": "private", "id": uid},
            "from": {"is_bot": False, "id": uid}, "text": text, **message}}


TEST_TOKEN = "123:" + "x" * 32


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
        self.assertIn("Demo fixture", "\n".join(replies))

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
        def revoke_after_lookup(*args):
            result = run_research(*args)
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
        self.assertIn("Demo fixture", body["text"])
        self.assertIn("wild-phnom-penh", body["text"])
        self.assertIn("Reservations", body["text"])
        self.assertIn("https://wild-restaurants.com/phnom-penh/", body["text"])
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
        deliver.assert_called_once_with(second, {}, self.client_api.send)

    def test_idle_cursor_accepts_a_new_lower_update_id(self):
        self.cursor.write_text(json.dumps({"next": 250, "at": 100}))
        update = private_update()
        self.client_api.updates.side_effect = [[update], StopPolling]
        with patch("scout.telegram_worker.time.time", return_value=101 + UPDATE_LIFETIME), \
                patch("scout.telegram_worker.dispatch") as deliver, self.assertRaises(StopPolling):
            poll(self.client_api, {}, self.state)
        self.assertEqual([call.args for call in self.client_api.updates.call_args_list], [(None,), (101,)])
        deliver.assert_called_once_with(update, {}, self.client_api.send)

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

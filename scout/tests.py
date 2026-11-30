from datetime import timedelta
from io import StringIO
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from .models import Access, Audit, Batch, Invite, Rate


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"], ALLOWED_HOSTS=["testserver", "127.0.0.1", "localhost"])
class PilotTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user("admin@example.test", password="private-test-password", is_staff=True)
        self.member = User.objects.create_user("member@example.test", password="private-test-password")
        for user in (self.admin, self.member):
            Access.objects.create(user=user, state="active")
        self.client = Client(enforce_csrf_checks=True)

    def csrf(self, client=None):
        client = client or self.client
        client.get("/login")
        return client.cookies["csrftoken"].value

    def sign_in(self, user=None, client=None):
        user = user or self.member
        client = client or self.client
        token = self.csrf(client)
        response = client.post("/login", {"username": user.username, "password": "private-test-password",
                                         "csrfmiddlewaretoken": token})
        self.assertEqual(response.status_code, 302)
        return client.cookies["csrftoken"].value

    def post(self, path, data, client=None):
        client = client or self.client
        return client.post(path, data=json.dumps(data), content_type="application/json",
                           HTTP_X_CSRFTOKEN=client.cookies["csrftoken"].value)

    def test_guest_and_member_permission_boundaries(self):
        self.assertEqual(self.client.get("/").url, "/login")
        for path in ("/api/config", "/api/research", "/api/google-photos", "/api/history/1", "/api/admin"):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 401)
        self.sign_in()
        self.assertEqual(self.client.get("/").status_code, 200)
        self.assertEqual(self.client.get("/admin").status_code, 403)
        self.assertEqual(self.post("/api/admin", {"action": "invite", "email": "other@example.test"}).status_code, 403)
        self.assertEqual(self.client.get("/api/config").json()["mode"], "demo")

    def test_csrf_host_cookie_and_secret_boundaries(self):
        self.csrf()
        self.assertEqual(self.client.post("/login", {}).status_code, 403)
        self.sign_in()
        self.assertEqual(self.client.get("/")["Referrer-Policy"], "same-origin")
        self.assertEqual(self.client.post("/api/research", "{}", content_type="application/json").status_code, 403)
        self.assertEqual(self.client.post("/logout").status_code, 403)
        self.assertEqual(self.client.post("/api/research", "{}", content_type="application/json",
                                         HTTP_X_CSRFTOKEN=self.client.cookies["csrftoken"].value,
                                         HTTP_ORIGIN="https://attacker.example").status_code, 403)
        self.assertEqual(self.client.get("/", HTTP_HOST="attacker.example").status_code, 400)
        cookie = self.client.cookies["sessionid"]
        self.assertTrue(cookie["httponly"])
        self.assertEqual(cookie["samesite"], "Strict")
        with override_settings(SESSION_COOKIE_SECURE=True, CSRF_COOKIE_SECURE=True):
            secure_client = Client(enforce_csrf_checks=True)
            self.sign_in(client=secure_client)
            self.assertTrue(secure_client.cookies["sessionid"]["secure"])
            self.assertTrue(secure_client.cookies["csrftoken"]["secure"])
        with patch("scout.views.research.research", side_effect=RuntimeError("provider-secret")):
            response = self.post("/api/research", {"inputs": ["WILD"]})
        self.assertEqual(response.status_code, 502)
        self.assertNotIn(b"provider-secret", response.content)
        self.assertNotIn(b"private-test-password", self.client.get("/").content)

    @override_settings(ALLOWED_HOSTS=["tools.lyheang.tech", "127.0.0.1"],
                       CSRF_TRUSTED_ORIGINS=["https://tools.lyheang.tech"],
                       SECURE_SSL_REDIRECT=True, SECURE_SSL_HOST="tools.lyheang.tech",
                       SECURE_HSTS_SECONDS=300, SESSION_COOKIE_SECURE=True, CSRF_COOKIE_SECURE=True)
    def test_public_https_login_acl_csrf_and_redirect(self):
        client = Client(enforce_csrf_checks=True, HTTP_HOST="tools.lyheang.tech")
        response = client.get("/login")
        self.assertEqual(response.status_code, 301)
        self.assertEqual(response.url, "https://tools.lyheang.tech/login")
        self.assertEqual(client.get("/login", secure=True).status_code, 200)
        self.assertTrue(client.cookies["csrftoken"]["secure"])
        self.assertEqual(client.get("/api/config", secure=True).status_code, 401)
        self.assertEqual(client.post("/login", {}, secure=True).status_code, 403)
        response = client.post("/login", {"username": self.member.username, "password": "private-test-password",
                                         "csrfmiddlewaretoken": client.cookies["csrftoken"].value},
                               secure=True, HTTP_ORIGIN="https://tools.lyheang.tech")
        self.assertEqual(response.status_code, 302)
        self.assertTrue(client.cookies["sessionid"]["secure"])
        self.assertEqual(client.get("/api/config", secure=True).status_code, 200)
        self.assertEqual(client.get("/admin", secure=True).status_code, 403)
        response = client.post("/api/research", json.dumps({"inputs": ["WILD"]}),
                               content_type="application/json", secure=True,
                               HTTP_X_CSRFTOKEN=client.cookies["csrftoken"].value,
                               HTTP_ORIGIN="https://attacker.example")
        self.assertEqual(response.status_code, 403)
        self.assertEqual(client.get("/login", secure=True, HTTP_HOST="attacker.example").status_code, 400)
        self.assertEqual(client.get("/login", secure=True)["Strict-Transport-Security"], "max-age=300")

    def test_proxy_trust_only_accepts_scheme_from_loopback(self):
        from waitress.proxy_headers import proxy_headers_middleware
        for peer, expected in (("127.0.0.1", "https"), ("192.0.2.1", "http")):
            environ = {"REMOTE_ADDR": peer, "wsgi.url_scheme": "http", "SERVER_PORT": "8765",
                       "HTTP_HOST": "tools.lyheang.tech", "HTTP_X_FORWARDED_PROTO": "https",
                       "HTTP_X_FORWARDED_HOST": "attacker.example", "HTTP_X_FORWARDED_FOR": "192.0.2.9"}
            def app(received, start_response):
                self.assertEqual(received["wsgi.url_scheme"], expected)
                self.assertEqual(received["HTTP_HOST"], "tools.lyheang.tech")
                self.assertEqual(received["REMOTE_ADDR"], peer)
                self.assertNotIn("HTTP_X_FORWARDED_HOST", received)
                self.assertNotIn("HTTP_X_FORWARDED_FOR", received)
                return []
            proxy_headers_middleware(app, trusted_proxy="127.0.0.1",
                                     trusted_proxy_headers={"x-forwarded-proto"})(environ, lambda *args: None)

    def test_invite_pending_approval_disable_and_reactivation(self):
        self.sign_in(self.admin)
        response = self.post("/api/admin", {"action": "invite", "email": "new@example.test"})
        raw = response.json()["invite"].split("#")[1]
        invite = Invite.objects.get(user__username="new@example.test")
        self.assertEqual(invite.digest, hashlib.sha256(raw.encode()).hexdigest())
        self.assertNotIn(raw, str(list(Audit.objects.values())))
        user = invite.user
        self.assertFalse(user.is_active)
        self.assertEqual(self.post("/api/admin", {"action": "approve", "user": user.pk}).status_code, 409)
        guest = Client(enforce_csrf_checks=True)
        token = self.csrf(guest)
        self.assertEqual(guest.post("/join", {"token": raw, "new_password1": "short", "new_password2": "short",
                                              "csrfmiddlewaretoken": token}).status_code, 400)
        details = {"token": raw, "new_password1": "private-test-password", "new_password2": "private-test-password",
                   "csrfmiddlewaretoken": token}
        self.assertEqual(guest.post("/join", details).status_code, 200)
        self.assertEqual(guest.post("/join", details).status_code, 400)
        self.assertEqual(guest.post("/login", {"username": user.username, "password": "private-test-password",
                                               "csrfmiddlewaretoken": token}).status_code, 200)
        self.assertEqual(guest.get("/api/config").status_code, 401)
        self.assertEqual(self.post("/api/admin", {"action": "approve", "user": user.pk}).status_code, 200)
        self.sign_in(user, guest)
        self.assertEqual(self.post("/api/admin", {"action": "disable", "user": user.pk}).status_code, 200)
        self.assertEqual(guest.get("/api/config").status_code, 401)
        user.refresh_from_db()
        self.assertFalse(user.is_active)
        self.assertTrue(user.check_password("private-test-password"))
        self.assertEqual(user.access.state, "deactivated")
        self.post("/api/admin", {"action": "approve", "user": user.pk})
        self.assertEqual(guest.get("/api/config").status_code, 401)
        self.sign_in(user, guest)
        self.assertEqual(guest.get("/api/config").status_code, 200)

    def test_expired_reissued_invites_and_last_admin_guard(self):
        self.sign_in(self.admin)
        raw = self.post("/api/admin", {"action": "invite", "email": "new@example.test"}).json()["invite"].split("#")[1]
        Invite.objects.update(expires=timezone.now() - timedelta(seconds=1))
        guest = Client(enforce_csrf_checks=True)
        token = self.csrf(guest)
        self.assertEqual(guest.post("/join", {"token": raw, "csrfmiddlewaretoken": token}).status_code, 400)
        response = self.post("/api/admin", {"action": "invite", "email": "new@example.test"})
        self.assertEqual(response.status_code, 200)
        self.assertNotEqual(raw, response.json()["invite"].split("#")[1])
        self.assertEqual(self.post("/api/admin", {"action": "disable", "user": self.admin.pk}).status_code, 409)
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_active)
        self.assertEqual(self.post("/api/admin", {"action": "invite", "email": self.admin.username}).status_code, 409)

    def test_revocation_and_logout(self):
        self.sign_in(self.admin)
        member_client = Client(enforce_csrf_checks=True)
        self.sign_in(client=member_client)
        self.post("/api/admin", {"action": "revoke", "user": self.member.pk})
        self.assertEqual(member_client.get("/api/config").status_code, 401)
        self.sign_in(client=member_client)
        self.assertEqual(self.post("/logout", {}, member_client).status_code, 302)
        self.assertEqual(member_client.get("/api/config").status_code, 401)

    def test_revoked_session_cannot_receive_inflight_web_results(self):
        def revoke_during_lookup(*args):
            Access.objects.filter(user=self.member).update(generation=uuid.uuid4())
            return {"mode": "demo", "results": [{"name": "Private result"}], "photos": ["Private photo"]}
        for path, adapter, data in (
            ("/api/research", "scout.views.research.research", {"inputs": ["WILD"]}),
            ("/api/google-photos", "scout.views.google_photos.photos_for_branch", {"name": "WILD", "address": "Street 830"}),
        ):
            with self.subTest(path=path):
                self.sign_in()
                with patch(adapter, side_effect=revoke_during_lookup):
                    reply = self.post(path, data)
                self.assertEqual(reply.status_code, 401)
                self.assertNotIn(b"Private", reply.content)
                self.assertEqual(self.client.get("/api/config").status_code, 401)

    def test_only_explicitly_approved_scout_accounts_count_as_active(self):
        admin_client = Client(enforce_csrf_checks=True)
        self.sign_in(self.admin, admin_client)
        self.member.is_staff = True
        self.member.save(update_fields=["is_staff"])
        Access.objects.filter(user=self.member).delete()
        self.assertContains(admin_client.get("/admin"), f'data-action="approve" data-user="{self.member.pk}"')
        token = self.csrf()
        credentials = {"username": self.member.username, "password": "private-test-password",
                       "csrfmiddlewaretoken": token}
        self.assertEqual(self.client.post("/login", credentials).status_code, 200)
        self.assertFalse(Access.objects.filter(user=self.member).exists())
        self.assertEqual(self.client.get("/api/config").status_code, 401)
        self.assertEqual(self.post("/api/admin", {"action": "disable", "user": self.admin.pk},
                                   admin_client).status_code, 409)
        self.assertEqual(self.post("/api/admin", {"action": "approve", "user": self.member.pk},
                                   admin_client).status_code, 200)
        self.sign_in()
        for state in ("pending", "deactivated"):
            with self.subTest(state=state):
                Access.objects.filter(user=self.member).update(state=state)
                self.assertEqual(self.client.get("/api/config").status_code, 401)
                credentials["csrfmiddlewaretoken"] = self.csrf()
                self.assertEqual(self.client.post("/login", credentials).status_code, 200)
                self.assertEqual(self.client.get("/api/config").status_code, 401)

    def test_login_and_provider_rate_limits(self):
        token = self.csrf()
        for attempt in range(6):
            self.assertEqual(self.client.post("/login", {"username": "unknown@example.test", "password": "wrong",
                                                         "csrfmiddlewaretoken": token}).status_code, 200)
        self.assertEqual(self.client.post("/login", {"username": "unknown@example.test", "csrfmiddlewaretoken": token}).status_code, 429)
        self.sign_in()
        with patch("scout.views.research.research", return_value={"mode": "demo", "results": [{}]}):
            for attempt in range(10):
                self.assertEqual(self.post("/api/research", {"inputs": ["WILD"]}).status_code, 200)
            self.assertEqual(self.post("/api/research", {"inputs": ["WILD"]}).status_code, 429)
        Rate.objects.all().delete()
        with patch("scout.views.google_photos.photos_for_branch", return_value={"photos": []}) as adapter:
            for attempt in range(5):
                self.assertEqual(self.post("/api/google-photos", {"name": "WILD", "address": "Street 830"}).status_code, 200)
            self.assertEqual(self.post("/api/google-photos", {"name": "WILD", "address": "Street 830"}).status_code, 429)
            self.assertEqual(adapter.call_count, 5)

    def test_history_owner_acl_and_live_content_not_saved(self):
        self.sign_in()
        result = self.post("/api/research", {"inputs": ["WILD Phnom Penh"]})
        self.assertEqual(result.status_code, 200)
        batch = Batch.objects.get()
        self.assertEqual(self.client.get(f"/api/history/{batch.pk}").json(), result.json())
        admin_client = Client(enforce_csrf_checks=True)
        self.sign_in(self.admin, admin_client)
        self.assertEqual(admin_client.get(f"/api/history/{batch.pk}").status_code, 404)
        self.assertNotIn(b"Download JSON", admin_client.get("/history").content)
        with patch("scout.views.research.research", return_value={"mode": "live", "results": [{"restricted": "not saved"}]}):
            self.post("/api/research", {"inputs": ["WILD"]})
        live = Batch.objects.latest("pk")
        self.assertIsNone(live.result)
        self.assertEqual(self.client.get(f"/api/history/{live.pk}").status_code, 404)

    def test_research_and_photo_validation_and_methods(self):
        self.sign_in()
        for data in ({"inputs": []}, {"inputs": ["x\ny"]}, {"inputs": [1]}, {"inputs": ["okay"], "extra": True}):
            self.assertEqual(self.post("/api/research", data).status_code, 400)
        self.assertEqual(self.post("/api/google-photos", {"name": "WILD"}).status_code, 400)
        self.assertEqual(self.post("/api/google-photos", {"name": "WILD", "address": "x" * 301}).status_code, 400)
        for path in ("/api/research", "/api/google-photos", "/api/admin", "/logout"):
            self.assertEqual(self.client.get(path).status_code, 405)
        self.assertEqual(self.client.get("/secret-key").status_code, 404)
        self.sign_in(self.admin)
        self.assertEqual(self.post("/api/admin", {"action": []}).status_code, 400)
        self.assertEqual(self.post("/api/admin", {"action": "disable", "user": True}).status_code, 400)

    def test_bootstrap_is_one_time_and_password_validation_applies(self):
        with self.assertRaises(CommandError):
            call_command("bootstrap_admin", stdout=StringIO())
        User.objects.all().delete()
        with patch("builtins.input", return_value="owner@example.test"), patch("scout.management.commands.bootstrap_admin.getpass", return_value="short"):
            with self.assertRaises(CommandError):
                call_command("bootstrap_admin", stdout=StringIO())
        with patch("builtins.input", return_value="owner@example.test"), patch("scout.management.commands.bootstrap_admin.getpass", return_value="a-long-private-test-password"):
            call_command("bootstrap_admin", stdout=StringIO())
        self.assertTrue(User.objects.get().is_staff)
        self.assertTrue(User.objects.get().is_active)
        self.assertEqual(Access.objects.get().state, "active")

    def test_workbook_keys_join_exactly_without_duplicate_branches(self):
        import research
        workbook = json.loads((Path(__file__).resolve().parents[1] / "fixtures/kappy-workbook.json").read_text())
        tabs = []
        for sheet in workbook["sheets"]:
            branches = {row["Record key"]: (row["Venue"], row["Branch address"]) for row in sheet["rows"]}
            self.assertEqual(len(branches), 12)
            self.assertEqual(len(branches), len(sheet["rows"]))
            self.assertEqual(len(set(branches.values())), 12)
            tabs.append(branches)
        self.assertEqual(tabs[0], tabs[1])
        for venue in research.DEMO:
            self.assertEqual(research._id_for(venue["name"], venue["address"]), venue["id"])
        wat = [venue for venue in research.DEMO if venue["id"].startswith("wat-chocolate")]
        self.assertEqual(len({venue["id"] for venue in wat}), 2)

    def test_pilot_requires_explicit_model_id_cap_and_secure_endpoint(self):
        from pilot import validate_provider_config
        with patch.dict(os.environ, {}, clear=True):
            validate_provider_config()
            os.environ["KAPPY_MODEL_URL"] = "https://approved.example/v1/chat/completions"
            with self.assertRaises(ValueError):
                validate_provider_config()
            os.environ["KAPPY_MODEL_NAME"] = "test-explicit-model-id"
            for cap in ("", "0", "-1", "unlimited"):
                os.environ["KAPPY_MODEL_MAX_CALLS"] = cap
                with self.assertRaises(ValueError):
                    validate_provider_config()
            os.environ["KAPPY_MODEL_MAX_CALLS"] = "5"
            validate_provider_config()
            for endpoint in ("http://remote.example/model", "https://remote.example/model?key=not-allowed"):
                os.environ["KAPPY_MODEL_URL"] = endpoint
                with self.assertRaises(ValueError):
                    validate_provider_config()

    def test_startup_rejects_public_state_permissions_and_source_storage(self):
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory(prefix="kappy-permissions-") as folder:
            state = Path(folder) / "state"
            state.mkdir(mode=0o755)
            state.chmod(0o755)
            for directory, expected in ((state, "mode 0700"), (root, "outside the source directory")):
                result = subprocess.run([sys.executable, "manage.py", "check"], cwd=root,
                                        env={**os.environ, "KAPPY_STATE_DIR": str(directory)},
                                        capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(expected, result.stderr)
            state.chmod(0o700)
            database = state / "pilot.sqlite3"
            target = Path(folder) / "absent.sqlite3"
            database.symlink_to(target)
            result = subprocess.run([sys.executable, "manage.py", "check"], cwd=root,
                                    env={**os.environ, "KAPPY_STATE_DIR": str(state)},
                                    capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("private regular file", result.stderr)
            self.assertFalse(target.exists())

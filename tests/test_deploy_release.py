"""Exercise the pull deployment entirely with disposable release pointers and stand-ins."""
import contextlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from deploy import managed_entry
from deploy.pull_release import (
    Controller, Defer, JOB, MAIN, REPO, TELEGRAM, WEB, WORKFLOW, Unsafe,
    approval_for, assert_health_http, blocked, origin_authority,
)

OLD = "a" * 40
NEW = "b" * 40
OTHER = "c" * 40


def run_info(**overrides):
    return {"id": 77, "run_attempt": 2, "head_sha": NEW, "head_branch": "main",
            "head_repository": {"full_name": REPO}, "event": "push", "status": "completed",
            "conclusion": "success", **overrides}


def job_info(**overrides):
    return {"run_id": 77, "head_sha": NEW, "name": JOB, "status": "completed",
            "conclusion": "success", **overrides}


def mock_github(runs, jobs):
    def get(path):
        if path.startswith("/actions/workflows/"):
            if f"/{WORKFLOW}/runs?" not in path or "event=push" not in path or f"head_sha={NEW}" not in path:
                raise AssertionError(path)
            return {"workflow_runs": runs}
        if path != "/actions/runs/77/attempts/2/jobs?per_page=100":
            raise AssertionError(path)
        return {"jobs": jobs}
    return get


class Gates(unittest.TestCase):
    def test_ci_success_requires_same_sha_and_exact_job_attempt(self):
        self.assertEqual(approval_for(NEW, mock_github([run_info()], [job_info()])), (77, 2))
        for jobs in ([job_info(head_sha=OLD)], [job_info(name="other")], [job_info(conclusion="skipped")], []):
            with self.subTest(jobs=jobs), self.assertRaises(Defer):
                approval_for(NEW, mock_github([run_info()], jobs))

    def test_stale_pr_failed_pending_and_cross_repo_runs_do_not_approve(self):
        for runs in ([run_info(head_sha=OLD)], [run_info(event="pull_request")],
                     [run_info(head_branch="feature")], [run_info(head_repository={"full_name": "elsewhere/example"})],
                     [run_info(conclusion="failure")], [run_info(), run_info(id=78, status="in_progress")]):
            with self.subTest(runs=runs), self.assertRaises(Defer):
                approval_for(NEW, mock_github(runs, [job_info()]))

    def test_migrations_dependencies_and_rollback_sensitive_models_block(self):
        for p in ["scout/migrations/0005.py", "catalog/migrations/0004.py", "requirements-catalog.txt",
                  "scout/settings.py", "catalog/router.py", "catalog/models/branch.py", "pyproject.toml",
                  "package-lock.json", "ui/yarn.lock", "uv.lock", "scout/models.py"]:
            with self.subTest(path=p):
                self.assertTrue(blocked(p))
        self.assertFalse(blocked("public/app.js"))


class FakeController(Controller):
    def __init__(self, root, web=False):
        super().__init__(root, web=web, get=mock_github([run_info()], [job_info()]))
        self.tip = NEW
        self.actual = OLD
        self.actions = []
        self.active = True
        self.unhealthy = set()
        self.changed_path = None
        self.drift = None

    def fetch(self):
        self.actions.append("fetch")
        return self.tip

    def ancestry(self, before, after):
        if after == self.drift:
            raise Defer("Non-descendant")

    def git(self, *args, **kwargs):
        if args[:2] == ("diff", "--name-only"):
            return (self.changed_path + "\0").encode() if self.changed_path else b"public/app.js\0"
        if args[:2] == ("ls-tree", "-r"):
            return b"100644 blob abc    public/app.js\n"
        raise AssertionError(args)

    def remote_tip(self):
        return self.drift or self.tip

    def archive(self, sha):
        if not self.valid_release(sha):
            target = self.release_dir(sha)
            target.mkdir()
            marker = target / ".kappy-release-sha"
            marker.write_text(sha + "\n")
            marker.chmod(0o400)

    def unit_state(self, unit):
        return {"ActiveState": "active" if self.active else "inactive"}

    def restart(self, units):
        self.actual = self.link_value("current")
        self.actions.append(("restart", tuple(units), self.actual))

    def health(self, sha, units):
        return self.active and self.actual == sha and sha not in self.unhealthy


class Operations(unittest.TestCase):
    def setUp(self):
        self.storage = tempfile.TemporaryDirectory()
        self.addCleanup(self.storage.cleanup)
        self.root = Path(self.storage.name)
        self.cd = FakeController(self.root)
        self.cd.private()

    @contextlib.contextmanager
    def quiet(self):
        with contextlib.redirect_stdout(io.StringIO()):
            yield

    def stage(self):
        with self.quiet():
            self.cd.baseline(OLD)

    def test_no_bootstrap_bypass_and_stage_never_restarts(self):
        with self.assertRaises(Unsafe):
            self.cd.deploy()
        self.stage()
        self.assertEqual(self.cd.link_value("current"), OLD)
        self.assertEqual(self.cd.actions, ["fetch"])
        with self.assertRaises(Unsafe):
            self.cd.baseline(NEW)

    def test_stopped_services_are_not_started_and_dont_fetch(self):
        self.stage()
        self.cd.active = False
        self.cd.actions.clear()
        with self.assertRaises(Defer):
            self.cd.deploy()
        self.assertEqual(self.cd.actions, [])
        self.assertEqual(self.cd.link_value("current"), OLD)

    def test_exact_tip_and_no_schema_changes_before_restart(self):
        self.stage()
        self.cd.changed_path = "catalog/migrations/0020.py"
        with self.assertRaises(Defer):
            self.cd.deploy()
        self.cd.changed_path = None
        self.cd.drift = OTHER
        with self.assertRaises(Defer):
            self.cd.deploy()
        self.assertFalse(any(isinstance(step, tuple) for step in self.cd.actions))

    def test_running_but_not_using_managed_root_never_switches(self):
        self.stage()
        self.cd.actual = OTHER
        with self.assertRaises(Unsafe):
            self.cd.deploy()
        self.assertEqual(self.cd.link_value("current"), OLD)

    def test_success_records_previous_and_manual_reversion_pauses(self):
        self.stage()
        with self.quiet():
            self.cd.deploy()
        self.assertEqual(self.cd.link_value("current"), NEW)
        self.assertEqual(self.cd.link_value("previous"), OLD)
        self.assertIn(("restart", (TELEGRAM,), NEW), self.cd.actions)
        self.assertFalse((self.root / "pending").exists())
        with self.quiet():
            self.cd.recover()
        self.assertEqual(self.cd.link_value("current"), OLD)
        with self.assertRaises(Defer):
            self.cd.deploy()
        with self.quiet():
            self.cd.resume()
        with self.assertRaises(Defer):
            self.cd.deploy()  # The manually rolled-back SHA remains quarantined.

    def test_failed_release_restores_previous_and_cannot_loop(self):
        self.stage()
        self.cd.unhealthy.add(NEW)
        with self.assertRaisesRegex(Unsafe, "previous release restored"):
            self.cd.deploy()
        self.assertEqual(self.cd.link_value("current"), OLD)
        self.assertEqual(self.cd.actions[-2:], [("restart", (TELEGRAM,), NEW), ("restart", (TELEGRAM,), OLD)])
        self.assertTrue((self.root / "rejected" / NEW).exists())
        with self.assertRaises(Defer):
            self.cd.deploy()

    def test_interrupted_release_needs_explicit_rollback_and_keeps_unit_scope(self):
        self.stage()
        self.cd.archive(NEW)
        self.cd.atomic_text(self.root / "pending",
                            '{"before":"' + OLD + '","after":"' + NEW + '","units":["' + TELEGRAM + '","' + WEB + '"]}')
        self.cd.switch("current", NEW)
        with self.assertRaises(Unsafe):
            self.cd.deploy()
        with self.quiet():
            self.cd.recover()
        self.assertIn(("restart", (TELEGRAM, WEB), OLD), self.cd.actions)
        self.assertTrue((self.root / "hold").exists())


class Archive(unittest.TestCase):
    def test_archived_files_reproduce_the_approved_git_tree(self):
        with tempfile.TemporaryDirectory() as temp:
            top = Path(temp)
            operator = top / "operator"
            operator.mkdir()
            def git(*commands):
                return subprocess.run(["/usr/bin/git", "-C", str(operator), *commands],
                                      check=True, capture_output=True).stdout.strip().decode()
            git("init", "-q")
            for name in ("pilot.py", "manage.py", "requirements-catalog.txt"):
                (operator / name).write_text(name + "\n")
            git("add", ".")
            git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.test",
                "commit", "-qm", "Safe release")
            sha = git("rev-parse", "HEAD")
            root = top / "cd"
            cd = Controller(root)
            cd.private()
            subprocess.run(["/usr/bin/git", "clone", "--quiet", "--bare", str(operator), str(cd.source)],
                           check=True, capture_output=True)
            cd.archive(sha)
            self.assertTrue(cd.valid_release(sha))
            self.assertEqual((cd.release_dir(sha) / "pilot.py").read_text(), "pilot.py\n")

            # A matching Git commit alone is not proof of byte-for-byte archival
            # when the commit has archive-specific substitution or exclude rules.
            (operator / ".gitattributes").write_text("manage.py export-ignore\n")
            git("add", ".gitattributes")
            git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.test",
                "commit", "-qm", "Inconsistent archive")
            bad_sha = git("rev-parse", "HEAD")
            subprocess.run(["/usr/bin/git", "-C", str(cd.source), "fetch", "--quiet", str(operator), "HEAD"],
                           check=True, capture_output=True)
            with self.assertRaisesRegex(Unsafe, "omits files"):
                cd.archive(bad_sha)
            self.assertFalse(cd.release_dir(bad_sha).exists())


class HTTPProbe(unittest.TestCase):
    def test_expected_guest_responses_are_read_from_a_real_loopback_listener(self):
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                self.server.captured.append((self.path, self.headers["Host"], self.headers["X-Forwarded-Proto"]))
                self.send_response({"/login": 200, "/": 302, "/admin": 302,
                                    "/api/config": self.server.config_code}[self.path])
                if self.path in ("/", "/admin"):
                    self.send_header("Location", "/login")
                if self.path == "/login":
                    self.send_header("Set-Cookie", "csrftoken=fixture; Secure; SameSite=Strict")
                if self.path == "/api/config":
                    self.send_header("Content-Type", "application/json")
                self.end_headers()
                if self.path == "/login":
                    self.wfile.write(b'<input name="csrfmiddlewaretoken"><input type="password">')

        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            server.config_code, server.captured = 401, []
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                authority = origin_authority("https://scout.example.test")
                self.assertTrue(assert_health_http(server.server_port, authority))
                self.assertEqual(server.captured[-1], ("/api/config", "scout.example.test", "https"))
                server.config_code = 200
                self.assertFalse(assert_health_http(server.server_port, authority))
            finally:
                server.shutdown()
                worker.join(2)

    def test_telegram_readiness_formats_systemd_datagram(self):
        with patch("deploy.managed_entry.socket.socket") as make_socket, \
                patch.dict(os.environ, {"NOTIFY_SOCKET": "@standin-notify"}):
            managed_entry.notify_ready()
            make_socket.assert_called_once_with(socket.AF_UNIX, socket.SOCK_DGRAM)
            payload, target = make_socket.return_value.__enter__.return_value.sendto.call_args.args
            self.assertIn(b"READY=1", payload)
            self.assertEqual(target, "\0standin-notify")

    def test_telegram_readiness_uses_local_systemd_notification(self):
        try:
            receiver = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        except PermissionError:
            self.skipTest("This sandbox does not permit AF_UNIX datagram sockets.")
        with tempfile.TemporaryDirectory() as temp, receiver:
            path = str(Path(temp) / "notify")
            receiver.settimeout(1)
            receiver.bind(path)
            with patch.dict(os.environ, {"NOTIFY_SOCKET": path}):
                managed_entry.notify_ready()
            self.assertIn(b"READY=1", receiver.recv(1000))

    def test_db_checks_only_run_read_only_and_require_existing_private_state(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            fake = SimpleNamespace(returncode=0)
            env = {"KAPPY_STATE_DIR": temp}
            with patch.dict(os.environ, env, clear=True), patch("deploy.managed_entry.subprocess.run", return_value=fake) as run:
                with self.assertRaises(FileNotFoundError):
                    managed_entry.preflight(root)
                run.assert_not_called()
                for name in ["secret-key", "pilot.sqlite3"]:
                    (root / name).touch(mode=0o600)
                self.assertTrue(managed_entry.preflight(root))
                argv = run.call_args.args[0]
                self.assertIn("--check", argv)
                self.assertEqual(argv[-1], "default")
                (root / "secret-key").chmod(0o644)
                self.assertFalse(managed_entry.preflight(root))


if __name__ == "__main__":
    unittest.main()

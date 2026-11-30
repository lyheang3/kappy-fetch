"""Isolated browser/restart/recovery verification; never creates real pilot accounts."""
import json
import os
from pathlib import Path
import secrets
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from urllib.error import URLError
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]


def run():
    with tempfile.TemporaryDirectory(prefix="kappy-auth-browser-") as folder:
        storage = Path(folder)
        state = storage / "state"
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        env = {key: value for key, value in os.environ.items() if not key.startswith("KAPPY_")}
        env.update(KAPPY_STATE_DIR=str(state), KAPPY_PORT=str(port),
                   KAPPY_TEST_URL=f"http://127.0.0.1:{port}", KAPPY_TEST_PASSWORD=secrets.token_urlsafe(24),
                   KAPPY_TEST_ARTIFACTS=str(storage), KAPPY_TEST_USERNAME="admin@example.test")
        def command(*args):
            return subprocess.run([sys.executable, "manage.py", *args], env=env, cwd=ROOT,
                                  check=True, capture_output=True, text=True)
        command("migrate", "--noinput")
        command("shell", "-c", "import os; from django.contrib.auth.models import User; from scout.models import Access; "
                "u=User.objects.create_user('admin@example.test',password=os.environ['KAPPY_TEST_PASSWORD'],is_staff=True); "
                "Access.objects.create(user=u,state='active')")
        log_path = storage / "server.log"
        process = None
        with log_path.open("w+") as log:
            def start(script="pilot.py"):
                worker = subprocess.Popen([sys.executable, script], cwd=ROOT, env={**env, "PYTHONPATH": str(ROOT)}, stdout=log, stderr=log)
                for attempt in range(100):
                    if worker.poll() is not None:
                        raise AssertionError("Isolated pilot did not start; inspect the test log privately.")
                    try:
                        with urlopen(env["KAPPY_TEST_URL"] + "/login", timeout=1) as response:
                            if response.status == 200:
                                return worker
                    except (URLError, OSError):
                        time.sleep(0.1)
                worker.terminate()
                raise AssertionError("Pilot startup timed out")
            try:
                process = start()
                if os.getenv("KAPPY_TEST_BROWSER"):
                    browser_env = {**env, "KAPPY_TEST_BROWSER": os.environ["KAPPY_TEST_BROWSER"]}
                    if os.getenv("KAPPY_PLAYWRIGHT_MODULE"):
                        browser_env["KAPPY_PLAYWRIGHT_MODULE"] = os.environ["KAPPY_PLAYWRIGHT_MODULE"]
                    subprocess.run(["node", "tests/test_browser.cjs"], cwd=ROOT, env=browser_env, check=True)
                    return
                subprocess.run(["node", "tests/test_pilot_browser.cjs"], cwd=ROOT, env=env, check=True)
                subprocess.run(["node", "tests/test_pwa_browser.cjs"], cwd=ROOT, env=env, check=True)
                process.terminate()
                process.wait(timeout=10)
                process = start("tests/run_google_photo_demo.py")
                subprocess.run(["node", "tests/test_google_photos_browser.cjs"], cwd=ROOT, env=env, check=True)
                with sqlite3.connect(state / "pilot.sqlite3") as database:
                    serialized = " ".join(row[0] or "" for row in database.execute("SELECT result FROM scout_batch"))
                    assert "Sample Photographer" not in serialized and "demo-photo" not in serialized
                backup = storage / "backup"
                command("pilot_backup", str(backup))
                process.terminate()
                process.wait(timeout=10)
                process = start()
                subprocess.run(["node", "tests/test_pilot_browser.cjs", "--restart"], cwd=ROOT, env=env, check=True)
                refused = subprocess.run([sys.executable, "manage.py", "pilot_backup", str(backup), "--restore"],
                                         cwd=ROOT, env=env, capture_output=True, text=True)
                assert refused.returncode != 0 and "Stop the pilot" in refused.stderr
                process.terminate()
                process.wait(timeout=10)
                with sqlite3.connect(state / "pilot.sqlite3") as database:
                    count = database.execute("SELECT count(*) FROM auth_user").fetchone()[0]
                    database.execute("UPDATE auth_user SET is_active=0 WHERE username='admin@example.test'")
                command("pilot_backup", str(backup), "--restore")
                with sqlite3.connect(state / "pilot.sqlite3") as database:
                    assert database.execute("SELECT count(*) FROM auth_user").fetchone()[0] == count
                    assert database.execute("SELECT is_active FROM auth_user WHERE username='admin@example.test'").fetchone()[0] == 1
                    assert database.execute("SELECT count(*) FROM django_session").fetchone()[0] == 0
                assert state.stat().st_mode & 0o077 == 0
                for filename in ("pilot.sqlite3", "secret-key"):
                    assert (state / filename).stat().st_mode & 0o077 == 0
                process = start()
                subprocess.run(["node", "tests/test_pilot_browser.cjs", "--restored"], cwd=ROOT, env=env, check=True)
                log.flush()
                log_text = log_path.read_text()
                assert env["KAPPY_TEST_PASSWORD"] not in log_text
                invite_file = storage / "invite.json"
                assert json.loads(invite_file.read_text())["invite"].split("#")[1] not in log_text
                print("Restart/recovery passed: users, roles, history, sessions, offline restore guard, backup restore, private file modes, redacted logs.")
            finally:
                if process and process.poll() is None:
                    process.terminate()
                    process.wait(timeout=10)


if __name__ == "__main__":
    run()

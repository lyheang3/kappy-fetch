#!/usr/bin/env python3
"""Pull only passing main pushes into an isolated, versioned Dell release directory."""
import argparse
import fcntl
import hashlib
import http.client
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

ROOT = Path.home() / ".local/share/kappy-scout-cd"
REPO = "lyheang3/kappy-fetch"
REMOTE = "https://github.com/" + REPO + ".git"
MAIN = "refs/heads/main"
TRACKING = "refs/remotes/origin/main"
JOB = "verify"
WORKFLOW = "kappy-ci.yml"
TELEGRAM = "kappy-telegram.service"
WEB = "kappy-scout.service"
SHA = re.compile(r"[0-9a-f]{40}\Z")
MAX_API = 2 * 1024 * 1024
MAX_ARCHIVE = 128 * 1024 * 1024
CORE = {"scout/settings.py", "catalog/router.py", "manage.py"}
DEPENDENCY = re.compile(r"requirements.*|Pipfile.*|package(?:-lock)?\.json|npm-shrinkwrap\.json|"
                        r"(?:pnpm-lock|bun\.lockb?)\S*|yarn\.lock|pyproject\.toml|poetry\.lock|"
                        r"uv\.lock|pdm\.lock|setup\.(?:py|cfg)|\.python-version|\.nvmrc")


class Defer(Exception):
    """Not eligible now; continue running the existing release."""


class Unsafe(Exception):
    """Local state or runtime problem needing operator attention."""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def sync_dir(path):
    fd = os.open(path, os.O_DIRECTORY | os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def blocked(path):
    parts = PurePosixPath(path).parts
    return (path in CORE or "migrations" in parts or "models" in parts or parts[-1] == "models.py"
            or DEPENDENCY.fullmatch(parts[-1]) is not None)


def approval_for(sha, get):
    params = urlencode({"branch": "main", "event": "push", "head_sha": sha, "per_page": 30})
    data = get(f"/actions/workflows/{WORKFLOW}/runs?{params}")
    runs = [row for row in data["workflow_runs"]
            if row.get("head_sha") == sha and row.get("event") == "push"
            and row.get("head_branch") == "main"
            and (row.get("head_repository") or {}).get("full_name") == REPO]
    if not runs:
        raise Defer("No exact-SHA main push CI run exists yet.")
    run = max(runs, key=lambda row: row["id"])
    if (run.get("status"), run.get("conclusion")) != ("completed", "success"):
        raise Defer("The most recent exact-SHA main push CI run has not passed.")
    run_id, attempt = run["id"], run["run_attempt"]
    if type(run_id) is not int or type(attempt) is not int or min(run_id, attempt) < 1:
        raise Unsafe("GitHub supplied invalid run metadata.")
    data = get(f"/actions/runs/{run_id}/attempts/{attempt}/jobs?per_page=100")
    jobs = [job for job in data["jobs"] if job.get("name") == JOB]
    if len(jobs) != 1 or any(jobs[0].get(key) != expected for key, expected in
                             {"run_id": run_id, "head_sha": sha, "status": "completed",
                              "conclusion": "success"}.items()):
        raise Defer("The exact CI attempt did not pass the required verify job.")
    return run_id, attempt


def api(suffix):
    req = Request("https://api.github.com/repos/" + REPO + suffix,
                  headers={"Accept": "application/vnd.github+json",
                           "X-GitHub-Api-Version": "2022-11-28",
                           "User-Agent": "KAPPY-Scout-Dell-CD"})
    try:
        with build_opener(NoRedirect()).open(req, timeout=12) as response:
            body = response.read(MAX_API + 1)
        if len(body) > MAX_API:
            raise ValueError
        result = json.loads(body)
        if not isinstance(result, dict):
            raise ValueError
        return result
    except (OSError, ValueError, UnicodeError):
        raise Defer("GitHub CI status is unavailable; nothing was switched.") from None


def exact_sha(text):
    if not isinstance(text, str) or not SHA.fullmatch(text):
        raise Unsafe("Expected a full lowercase 40-character Git commit SHA.")
    return text


def origin_authority(text):
    if not text:
        return ""
    try:
        parts = urlsplit(text)
        port = parts.port
        if (parts.scheme != "https" or not parts.hostname or
                not re.fullmatch(r"[a-zA-Z0-9.-]+", parts.hostname) or not parts.hostname.strip(".")
                or parts.path or parts.query or parts.fragment or parts.username is not None
                or port == 0 or parts.netloc.lower() !=
                parts.hostname.lower() + (f":{port}" if port else "")):
            raise ValueError
        return parts.netloc
    except (ValueError, UnicodeError):
        raise Unsafe("Use an exact HTTPS health origin with no trailing slash.") from None


def assert_health_http(port, authority, make_connection=http.client.HTTPConnection):
    headers = {"Host": authority or f"127.0.0.1:{port}"}
    if authority:
        headers["X-Forwarded-Proto"] = "https"
    for path, status in [("/login", 200), ("/", 302), ("/admin", 302), ("/api/config", 401)]:
        connection = make_connection("127.0.0.1", port, timeout=3)
        try:
            connection.request("GET", path, headers=headers)
            response = connection.getresponse()
            payload = response.read(64 * 1024)
            if response.status != status:
                return False
            if status == 302 and response.getheader("Location") != "/login":
                return False
            if path == "/login":
                if b'csrfmiddlewaretoken' not in payload or b'type="password"' not in payload:
                    return False
                if authority:
                    cookies = [value.lower() for key, value in response.headers.items()
                               if key.lower() == "set-cookie" and value.lower().startswith("csrftoken=")]
                    if not any("; secure" in value for value in cookies):
                        return False
            if path == "/api/config" and not response.getheader("Content-Type", "").startswith("application/json"):
                return False
        finally:
            connection.close()
    return True


class Controller:
    def __init__(self, root, web=False, port=8765, authority="", run=subprocess.run, get=api):
        self.root = Path(root)
        self.source = self.root / "source.git"
        self.releases = self.root / "releases"
        self.rejected = self.root / "rejected"
        self.units = (TELEGRAM, WEB) if web else (TELEGRAM,)
        self.port = port
        self.authority = authority
        self.run = run
        self.get = get

    def private(self):
        for path in (self.root, self.releases, self.rejected):
            path.mkdir(mode=0o700, parents=True, exist_ok=True)
            info = path.lstat()
            if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
                raise Unsafe("Deployment directories must be real, private, user-owned directories.")

    def command(self, argv, timeout=35, env=None):
        try:
            completed = self.run(argv, capture_output=True, check=True, timeout=timeout, env=env)
            return completed.stdout
        except (OSError, subprocess.SubprocessError):
            raise Unsafe("A local deployment command failed; inspect the local service status.") from None

    def git(self, *args, use_repo=True, timeout=35):
        # No credential helpers, askpass, existing Git overrides, or execution hooks.
        env = {"PATH": "/usr/bin:/bin", "HOME": str(self.root), "LC_ALL": "C",
               "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null",
               "GIT_TERMINAL_PROMPT": "0"}
        cmd = ["/usr/bin/git", "-c", "credential.helper=", "-c", "core.hooksPath=/dev/null",
               "-c", "protocol.file.allow=never", "-c", "http.followRedirects=false"]
        if use_repo:
            cmd += ["--git-dir", str(self.source)]
        return self.command(cmd + list(args), timeout, env)

    def fetch(self):
        if not self.source.exists():
            self.git("init", "--bare", str(self.source), use_repo=False)
        if self.source.is_symlink() or not self.source.is_dir() or not (self.source / "config").is_file():
            raise Unsafe("Deployment Git storage is not a standalone bare repository.")
        if self.git("rev-parse", "--is-bare-repository").strip() != b"true":
            raise Unsafe("Deployment Git storage is not bare.")
        self.git("fetch", "--no-tags", "--no-recurse-submodules", "--no-write-fetch-head", REMOTE,
                 f"+{MAIN}:{TRACKING}", timeout=90)
        return exact_sha(self.git("rev-parse", TRACKING + "^{commit}").decode().strip())

    def remote_tip(self):
        rows = self.git("ls-remote", "--exit-code", REMOTE, MAIN, use_repo=False).decode().split()
        if len(rows) != 2 or rows[1] != MAIN:
            raise Defer("Cannot pin the current main SHA.")
        return exact_sha(rows[0])

    def release_dir(self, sha):
        return self.releases / exact_sha(sha)

    def valid_release(self, sha):
        path = self.release_dir(sha)
        if path.is_symlink() or not path.is_dir() or not (path / ".kappy-release-sha").is_file():
            return False
        marker = path / ".kappy-release-sha"
        return not marker.is_symlink() and not marker.stat().st_mode & 0o222 and marker.read_text().strip() == sha

    def link_value(self, name):
        path = self.root / name
        if not path.is_symlink():
            if path.exists():
                raise Unsafe("A managed release pointer is not a symlink.")
            return None
        target = os.readlink(path)
        if not target.startswith("releases/"):
            raise Unsafe("A managed release pointer has an unexpected target.")
        sha = exact_sha(target.removeprefix("releases/"))
        if not self.valid_release(sha):
            raise Unsafe("A managed release pointer does not identify an archived release.")
        return sha

    def switch(self, name, sha):
        if not self.valid_release(sha):
            raise Unsafe("Release archive is missing or incomplete.")
        with tempfile.TemporaryDirectory(dir=self.root) as temp:
            prepared = Path(temp) / "link"
            prepared.symlink_to("releases/" + sha)
            os.replace(prepared, self.root / name)
            sync_dir(self.root)

    def atomic_text(self, path, data):
        with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as stream:
            temp = Path(stream.name)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.replace(temp, path)
            sync_dir(path.parent)
        finally:
            temp.unlink(missing_ok=True)

    def archive(self, sha):
        if self.valid_release(sha):
            return
        target = self.release_dir(sha)
        if target.exists() or target.is_symlink():
            raise Unsafe("Release destination already exists without a valid marker.")
        expected = {}
        listing = self.git("ls-tree", "-rz", "--full-tree", sha)
        for line in listing.split(b"\0"):
            if not line:
                continue
            metadata, path = line.split(b"\t", 1)
            mode, kind, digest = metadata.split()
            if kind != b"blob" or mode not in {b"100644", b"100755"}:
                raise Unsafe("Release tree contains a symlink, submodule, or unsupported file type.")
            expected[os.fsdecode(path)] = (mode, digest)
        with tempfile.TemporaryDirectory(dir=self.root) as temp:
            snapshot = Path(temp) / "snapshot.tar"
            contents = Path(temp) / "release"
            contents.mkdir(mode=0o700)
            self.git("archive", "--format=tar", f"--output={snapshot}", sha, timeout=45)
            if snapshot.stat().st_size > MAX_ARCHIVE:
                raise Unsafe("Git archive exceeded the allowed size.")
            with tarfile.open(snapshot, "r:") as tar:
                for index, member in enumerate(tar, 1):
                    path = PurePosixPath(member.name)
                    if (index > 4000 or path.is_absolute() or ".." in path.parts or
                            ".git" in path.parts or path.name == ".kappy-release-sha" or
                            not (member.isdir() or member.isfile())):
                        raise Unsafe("Git archive contains an unsupported path or file type.")
                    dest = contents.joinpath(*path.parts)
                    if member.isdir():
                        dest.mkdir(mode=0o700, parents=True, exist_ok=True)
                    else:
                        dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                        if path.as_posix() not in expected:
                            raise Unsafe("Git archive contains a file not present in the approved tree.")
                        mode, digest = expected.pop(path.as_posix())
                        # git archive can apply export-subst or export-ignore;
                        # verify all stored bytes against the exact reviewed blob IDs.
                        blob = hashlib.sha1(f"blob {member.size}\0".encode(), usedforsecurity=False)
                        with tar.extractfile(member) as source, dest.open("xb") as output:
                            while chunk := source.read(64 * 1024):
                                blob.update(chunk)
                                output.write(chunk)
                            output.flush()
                            os.fsync(output.fileno())
                        if blob.hexdigest().encode() != digest:
                            raise Unsafe("Release bytes do not identify the approved Git blob.")
                        dest.chmod(0o500 if mode == b"100755" else 0o400)
            if expected:
                raise Unsafe("Git archive omits files from the approved tree.")
            required = ("pilot.py", "manage.py", "requirements-catalog.txt")
            if any(not (contents / name).is_file() for name in required):
                raise Unsafe("Release archive is missing the expected entry points.")
            marker = contents / ".kappy-release-sha"
            self.atomic_text(marker, sha + "\n")
            marker.chmod(0o400)
            # Installed service code never writes to this archive or creates bytecode here.
            os.replace(contents, target)
            sync_dir(self.releases)

    def ancestry(self, before, after):
        try:
            self.git("merge-base", "--is-ancestor", exact_sha(before), exact_sha(after))
        except Unsafe:
            raise Defer("Main is not a descendant of the installed release; manual review required.") from None

    def safety_diff(self, before, after):
        changed = self.git("diff", "--name-only", "--no-renames", "-z", before, after, "--")
        if any(blocked(os.fsdecode(raw)) for raw in changed.split(b"\0") if raw):
            raise Defer("Dependencies or schema-related files changed; migrate and stage manually.")
        if any(line.startswith(b"160000 ") for line in self.git("ls-tree", "-r", after).splitlines()):
            raise Defer("Submodules require a manual release.")

    def unit_state(self, unit):
        raw = self.command(["/usr/bin/systemctl", "--user", "show", unit, "--no-pager",
                            "--property=ActiveState,MainPID,Type"])
        return dict(line.split("=", 1) for line in raw.decode().splitlines() if "=" in line)

    def health(self, sha, units):
        expected = self.release_dir(sha).resolve()
        attempts = 18
        for attempt in range(attempts):
            try:
                for unit in units:
                    state = self.unit_state(unit)
                    pid = int(state.get("MainPID", "0"))
                    if (state.get("ActiveState") != "active" or pid < 1 or
                            Path(f"/proc/{pid}/cwd").resolve(strict=True) != expected or
                            (unit == TELEGRAM and state.get("Type") != "notify")):
                        break
                else:
                    if WEB not in units or assert_health_http(self.port, self.authority):
                        return True
            except (Unsafe, OSError, http.client.HTTPException, ValueError):
                pass
            if attempt + 1 < attempts:
                time.sleep(1)
        return False

    def restart(self, units):
        for unit in units:
            self.command(["/usr/bin/systemctl", "--user", "restart", unit], timeout=70)

    def baseline(self, sha):
        if self.link_value("current") or (self.root / "pending").exists():
            raise Unsafe("Baseline already staged; this command cannot replace an existing release.")
        tip = self.fetch()
        self.ancestry(sha, tip)
        self.archive(sha)
        self.switch("current", sha)
        print(f"Staged baseline {sha}; no service or timer changed. Install the managed units and verify startup first.")

    def transition(self, before, after, units, record_previous):
        pending = self.root / "pending"
        self.atomic_text(pending, json.dumps({"before": before, "after": after, "units": list(units)}))
        self.switch("current", after)
        try:
            self.restart(units)
            if not self.health(after, units):
                raise Unsafe("Startup or the locked-down health probes failed.")
        except (Unsafe, OSError):
            self.switch("current", before)
            self.restart(units)
            if not self.health(before, units):
                raise Unsafe("Rollback did not pass health checks. Timer remains blocked pending operator recovery.")
            pending.unlink()
            raise Unsafe("New release failed; previous release restored and health-checked.") from None
        if record_previous:
            self.switch("previous", before)
        pending.unlink()

    def deploy(self):
        current = self.link_value("current")
        if current is None:
            raise Unsafe("Stage the known-good baseline before enabling automatic deployment.")
        if (self.root / "pending").exists():
            raise Unsafe("An interrupted release requires rollback before another attempt.")
        if (self.root / "hold").exists():
            raise Defer("Automatic releases are on hold after manual rollback.")
        if not all(self.unit_state(unit).get("ActiveState") == "active" for unit in self.units):
            raise Defer("A managed unit is stopped or unready. It was not started automatically.")
        candidate = self.fetch()
        if current == candidate:
            print(f"No new release: {current}.")
            return
        if (self.rejected / candidate).exists():
            raise Defer("This exact SHA previously failed activation and will not be retried automatically.")
        self.ancestry(current, candidate)
        self.safety_diff(current, candidate)
        try:
            run_id, attempt = approval_for(candidate, self.get)
        except (KeyError, TypeError, ValueError, AttributeError):
            raise Defer("GitHub CI status was incomplete; nothing was switched.") from None
        self.archive(candidate)
        if not self.health(current, self.units):
            raise Unsafe("The managed baseline did not pass its process and app health gates; nothing was switched.")
        if self.remote_tip() != candidate:
            raise Defer("Main moved before activation; nothing was switched.")
        if not all(self.unit_state(unit).get("ActiveState") == "active" for unit in self.units):
            raise Defer("A managed unit stopped before activation. Nothing was restarted.")
        self.atomic_text(self.rejected / candidate, "Do not automatically retry this SHA.\n")
        self.transition(current, candidate, self.units, record_previous=True)
        (self.rejected / candidate).unlink()
        print(f"Deployed {candidate} (CI run {run_id}, attempt {attempt}); retained {current}.")

    def recover(self):
        current = self.link_value("current")
        pending = self.root / "pending"
        self.atomic_text(self.root / "hold", "Manual rollback; automatic deployment paused.\n")
        if pending.exists():
            data = json.loads(pending.read_text())
            target = exact_sha(data["before"])
            units = tuple(data["units"])
            if units not in ((TELEGRAM,), (TELEGRAM, WEB)) or current not in [target, data["after"]]:
                raise Unsafe("Interrupted release marker is inconsistent; inspect local release pointers.")
            self.switch("current", target)
            self.restart(units)
            if not self.health(target, units):
                raise Unsafe("Interrupted release could not be restored and health-checked.")
            pending.unlink()
        else:
            target = self.link_value("previous")
            if not current or not target or target == current:
                raise Unsafe("There is no different verified previous release.")
            self.transition(current, target, self.units, record_previous=False)
            self.atomic_text(self.rejected / current, "Operator rolled back this SHA.\n")
        print(f"Restored {target}. Automatic deployments are on hold until resume.")

    def resume(self):
        if (self.root / "pending").exists() or not self.link_value("current"):
            raise Unsafe("Resolve interrupted releases and verify the baseline first.")
        if not self.health(self.link_value("current"), self.units):
            raise Unsafe("The active release did not pass its health checks.")
        (self.root / "hold").unlink(missing_ok=True)
        print("Automatic deployment may resume. Failed SHAs stay quarantined.")


def main(argv=None):
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("stage-baseline", help="Archive the operator-confirmed running SHA without starting it.").add_argument("sha")
    commands.add_parser("deploy")
    commands.add_parser("rollback")
    commands.add_parser("resume")
    args = parser.parse_args(argv)
    try:
        if ROOT.resolve() != ROOT or Path(__file__).resolve().parent != ROOT / "control":
            raise Unsafe("Install this reviewed controller into the dedicated CD control directory; do not run it from a checkout.")
        web = os.environ.get("KAPPY_DEPLOY_WITH_WEB", "0")
        port = int(os.environ.get("KAPPY_DEPLOY_HEALTH_PORT", "8765"))
        if web not in ("0", "1") or not 1 <= port <= 65535:
            raise Unsafe("Invalid web deployment configuration.")
        controller = Controller(ROOT, web == "1", port, origin_authority(os.environ.get("KAPPY_DEPLOY_HEALTH_ORIGIN", "")))
        controller.private()
        with (ROOT / "deploy.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise Defer("Another deployment operation is already running.") from None
            if args.action == "stage-baseline":
                controller.baseline(exact_sha(args.sha))
            else:
                {"deploy": controller.deploy, "rollback": controller.recover, "resume": controller.resume}[args.action]()
        return 0
    except Defer as exc:
        print(str(exc))
        return 0
    except Unsafe as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except (ValueError, OSError, KeyError, TypeError, tarfile.TarError):
        print("Deployment stopped on invalid local state or configuration; inspect the local service safely.",
              file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

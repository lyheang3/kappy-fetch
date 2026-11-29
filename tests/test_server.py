"""HTTP integration checks with a small in-process research provider."""
import http.client
import json
from pathlib import Path
import tempfile
import threading
import unittest

from server import MAX_BODY, ProspectingServer, normalized_origin


class ResearchStub:
    def __init__(self):
        self.calls = []
        self.fail = False

    def config(self):
        # Any provider-only configuration should remain private.
        return {"mode": "demo", "modelEnabled": False, "maxBatch": 3, "private": "hidden"}

    def research(self, inputs, locality):
        self.calls.append((inputs, locality))
        if self.fail:
            raise RuntimeError("provider-secret")
        return {
            "mode": "demo",
            "results": [
                {"input": item, "status": "unverified", "message": "Example test result"}
                for item in inputs
            ],
        }


class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.storage = tempfile.TemporaryDirectory(prefix="kappy-http-test-")
        base = Path(cls.storage.name)
        root = base / "public"
        root.mkdir()
        (root / "index.html").write_text("<h1>KAPPY test</h1>", encoding="utf-8")
        (root / "app.css").write_text("body{}", encoding="utf-8")
        (root / "secret.py").write_text("not public", encoding="utf-8")
        (base / "outside.html").write_text("not public", encoding="utf-8")
        (root / "outside.html").symlink_to(base / "outside.html")
        cls.engine = ResearchStub()
        cls.server = ProspectingServer(0, cls.engine, ["https://venue.example"], root)
        cls.port = cls.server.server_port
        cls.worker = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.worker.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.worker.join(timeout=2)
        cls.server.server_close()
        cls.storage.cleanup()

    def setUp(self):
        self.engine.calls.clear()
        self.engine.fail = False

    def ask(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=2)
        try:
            conn.request(method, path, body, headers or {})
            response = conn.getresponse()
            return response.status, dict(response.getheaders()), response.read()
        finally:
            conn.close()

    def post(self, value, headers=None):
        return self.ask(
            "POST", "/api/research", json.dumps(value).encode("utf-8"),
            {"Content-Type": "application/json", **(headers or {})},
        )

    def test_website_head_assets_and_headers(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")
        status, headers, body = self.ask("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(b"KAPPY", body)
        self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
        self.assertEqual(self.ask("HEAD", "/")[2], b"")
        self.assertEqual(self.ask("GET", "/app.css?x=1")[0], 200)
        self.assertEqual(self.ask("GET", "/secret.py")[0], 404)
        self.assertEqual(self.ask("GET", "/outside.html")[0], 404)
        self.assertEqual(self.ask("GET", "/%2E%2E/outside.html")[0], 404)

    def test_config_is_public_subset_and_research_uses_expected_defaults(self):
        code, _, result = self.ask("GET", "/api/config")
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(result), {"mode": "demo", "modelEnabled": False, "maxBatch": 3})
        code, headers, result = self.post({"inputs": ["  WAT Chocolate  ", "កាហ្វេ"]})
        self.assertEqual(code, 200)
        self.assertNotIn("Access-Control-Allow-Origin", headers)
        self.assertEqual(self.engine.calls, [(["WAT Chocolate", "កាហ្វេ"], "Phnom Penh")])
        self.assertEqual(len(json.loads(result)["results"]), 2)

    def test_host_and_browser_origin(self):
        cases = [
            ({"Origin": "https://elsewhere.example"}, 403),
            ({"Sec-Fetch-Site": "cross-site"}, 403),
            ({"Host": "unrecognized.example"}, 403),
            ({"Origin": f"http://127.0.0.1:{self.port}", "Sec-Fetch-Site": "same-origin"}, 200),
            ({"Host": "venue.example", "Origin": "https://venue.example"}, 200),
            ({"Host": "venue.example", "Origin": f"http://127.0.0.1:{self.port}"}, 403),
        ]
        for headers, expected in cases:
            with self.subTest(headers=headers):
                self.assertEqual(self.post({"inputs": ["WILD"]}, headers)[0], expected)
        self.assertEqual(len(self.engine.calls), 2)
        self.assertEqual(self.ask("GET", "/", headers={"Host": "unrecognized.example"})[0], 403)

    def test_request_boundaries_and_safe_provider_error(self):
        self.assertEqual(self.ask("GET", "/api/research")[0], 405)
        self.assertEqual(self.ask("POST", "/api/research", b"{}")[0], 415)
        self.assertEqual(self.ask(
            "POST", "/api/research", b"x", {"Content-Type": "application/json"},
        )[0], 400)
        self.assertEqual(self.ask(
            "POST", "/api/research", b"x" * MAX_BODY + b"x", {"Content-Type": "application/json"},
        )[0], 413)
        invalid = [
            {"inputs": []}, {"inputs": ["ok"] * 4}, {"inputs": [1]},
            {"inputs": ["a\nb"]}, {"inputs": ["okay"], "locality": False},
            {"inputs": ["okay"], "extra": "value"},
        ]
        for payload in invalid:
            with self.subTest(payload=payload):
                self.assertEqual(self.post(payload)[0], 400)
        self.assertEqual(self.engine.calls, [])
        self.engine.fail = True
        code, _, result = self.post({"inputs": ["WILD"]})
        self.assertEqual(code, 500)
        self.assertNotIn(b"provider-secret", result)

    def test_trusted_origins_require_production_host_name_and_tls(self):
        self.assertEqual(normalized_origin("https://venue.example:443"), ("https", "venue.example"))
        with self.assertRaises(ValueError):
            ProspectingServer(0, self.engine, ["http://venue.example"])
        with self.assertRaises(ValueError):
            normalized_origin("https://venue.example/")


if __name__ == "__main__":
    unittest.main()

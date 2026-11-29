"""Exercise the whole API with local HTTP stand-ins; no Internet or API key needed."""
import json
import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request, urlopen
from unittest.mock import patch

import research
from server import ProspectingServer
from test_research import MOCK_SOURCE, MOCK_CANDIDATE, model_response

class AdapterHTTPTest(unittest.TestCase):
    def test_app_requests_configured_search_and_model(self):
        observed = {}
        class Provider(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass
            def reply(self, data):
                body = json.dumps(data).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            def do_GET(self):
                observed["search"] = (urlsplit(self.path).path, parse_qs(urlsplit(self.path).query))
                self.reply({"results": [MOCK_SOURCE]})
            def do_POST(self):
                model_input = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                observed["model"] = (self.path, model_input, self.headers.get("Authorization"))
                self.reply(model_response(MOCK_CANDIDATE))
        with ThreadingHTTPServer(("127.0.0.1", 0), Provider) as provider:
            host = "http://127.0.0.1:" + str(provider.server_port)
            t = threading.Thread(target=provider.serve_forever, daemon=True, kwargs={"poll_interval": .02})
            t.start()
            try:
                with patch.dict(os.environ, {"KAPPY_SEARCH_URL": host+"/search",
                    "KAPPY_MODEL_URL": host+"/v1/chat/completions", "KAPPY_MODEL_NAME": "offline-test",
                    "KAPPY_MODEL_API_KEY": "only-for-local-test", "KAPPY_OFFICIAL_DOMAINS": "merchant.test"}, clear=True):
                    with ProspectingServer(0, research) as app:
                        worker = threading.Thread(target=app.serve_forever, daemon=True, kwargs={"poll_interval": .02})
                        worker.start()
                        try:
                            url = f"http://127.0.0.1:{app.server_port}/api/research"
                            body = json.dumps({"inputs":["Example Cafe BKK1"],"locality":"Phnom Penh"}).encode()
                            req = Request(url, data=body, headers={"Content-Type":"application/json"})
                            with urlopen(req, timeout=5) as resp:
                                result = json.load(resp)
                        finally:
                            app.shutdown()
                            worker.join(2)
            finally:
                provider.shutdown()
                t.join(2)
        self.assertEqual(result["mode"], "live")
        self.assertEqual(result["results"][0]["status"], "matched")
        self.assertEqual(observed["search"][0], "/search")
        self.assertEqual(observed["search"][1]["format"], ["json"])
        self.assertEqual(observed["model"][0], "/v1/chat/completions")
        self.assertEqual(observed["model"][1]["model"], "offline-test")
        self.assertEqual(observed["model"][2], "Bearer only-for-local-test")
        self.assertNotIn("only-for-local-test", json.dumps(result))

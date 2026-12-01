import json
import os
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from contextlib import ExitStack
from unittest.mock import patch

import research
from compare_models import compare, compare_telegram, main
from test_research import MOCK_CANDIDATE, MOCK_SOURCE, model_response


class ModelComparisonTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.dict(os.environ, {
            "KAPPY_SEARCH_URL": "http://127.0.0.1/search",
            "KAPPY_MODEL_URL": "https://approved.example/model",
            "KAPPY_MODEL_NAME": "fixture-reference",
            "KAPPY_MODEL_MAX_CALLS": "4",
            "KAPPY_OFFICIAL_DOMAINS": "merchant.test",
            "KAPPY_MODEL_API_KEY": "only-for-this-fixture",
        }, clear=True))
        stack.enter_context(patch("research._model_calls", 0))

    def test_configuration_and_all_inputs_checked_before_requests(self):
        for missing in ("KAPPY_SEARCH_URL", "KAPPY_MODEL_URL", "KAPPY_MODEL_NAME", "KAPPY_MODEL_MAX_CALLS"):
            with self.subTest(missing=missing), patch.dict(os.environ, {missing: ""}), patch("research._request_json") as transport:
                with self.assertRaises(ValueError):
                    list(compare(["Example Cafe"], "", "fixture-small"))
                transport.assert_not_called()
        cases = [
            ({}, ["Example Cafe"], "fixture-reference"),
            ({"KAPPY_MODEL_MAX_CALLS": "3"}, ["One", "Two"], "fixture-small"),
            ({"KAPPY_MODEL_URL": "http://remote.example/model"}, ["One"], "fixture-small"),
            ({}, ["One", "https://maps.app.goo.gl/short"], "fixture-small"),
        ]
        for env, inputs, other in cases:
            with self.subTest(env=env, inputs=inputs), patch.dict(os.environ, env), patch("research._request_json") as transport:
                with self.assertRaises(ValueError):
                    list(compare(inputs, "Phnom Penh", other))
                transport.assert_not_called()

    def test_two_models_share_messages_and_return_grounded_differences(self):
        second = dict(MOCK_CANDIDATE, claims=[])
        with patch("research._request_json", side_effect=[
                {"results": [MOCK_SOURCE]}, model_response(MOCK_CANDIDATE), model_response(second)]) as transport:
            report, = compare(["Example Cafe BKK1"], "Phnom Penh", "fixture-small")
        search, first, second = transport.call_args_list
        self.assertIn("/search?", search.args[0])
        self.assertEqual(first.args[1]["messages"], second.args[1]["messages"])
        self.assertEqual([call.args[1]["model"] for call in [first, second]], ["fixture-reference", "fixture-small"])
        self.assertEqual(report["comparison"], "different")
        self.assertEqual(report["changed_fields"], ["fields"])
        self.assertEqual(report["sources"][0]["snippet"], MOCK_SOURCE["content"])
        self.assertNotIn(os.environ["KAPPY_MODEL_API_KEY"], json.dumps(report))
        self.assertEqual(research._model_calls, 2)

    def test_empty_search_or_two_abstentions_never_claim_parity(self):
        with patch("research._request_json", side_effect=[
                {"results": []}, {"results": [MOCK_SOURCE]}, model_response(), model_response()]) as transport:
            first, second = compare(["No venue", "Example Cafe BKK1"], "Phnom Penh", "fixture-small")
        self.assertEqual((first["comparison"], second["comparison"]), ("no_search_evidence", "no_validated_branch"))
        self.assertEqual(transport.call_count, 4)
        self.assertEqual(research._model_calls, 2)

    def test_denial_reports_partial_case_and_stops_remaining_calls(self):
        denied = research.ProviderError("Configured provider rejected authentication or permissions.")
        with patch("research._request_json", side_effect=[{"results": [MOCK_SOURCE]}, denied]) as transport:
            reports = compare(["Example Cafe BKK1", "Second cafe"], "Phnom Penh", "fixture-small")
            first = next(reports)
            self.assertEqual(first["comparison"], "incomplete")
            self.assertEqual(set(first["models"]), {"fixture-reference"})
            with self.assertRaises(research.ProviderError):
                next(reports)
            self.assertEqual(transport.call_count, 2)

    def test_telegram_cli_freezes_prompt_and_sources_without_discovery(self):
        from scout.onboarding import FULL, extraction_policy

        source = {"id": 1, "title": MOCK_SOURCE["title"], "url": MOCK_SOURCE["url"],
                  "snippet": MOCK_SOURCE["content"]}
        cases = [{"input": "Example Cafe BKK1", "sources": [source],
                  "expected": {"status": "matched", "address": MOCK_CANDIDATE["address"]}},
                 {"input": "Unknown cafe", "sources": []}]
        reference = model_response(MOCK_CANDIDATE)
        reference["usage"] = {"prompt_tokens": 120, "completion_tokens": 30, "total_tokens": 150,
                              "provider_debug": "ignored", "other": True}
        malformed = {"choices": [{"message": {"content": "not JSON"}}]}
        with TemporaryDirectory() as folder:
            path = Path(folder) / "cases.json"
            path.write_text(json.dumps(cases), encoding="utf-8")
            argv = ["compare_models.py", "--telegram-cases", str(path), "--with-model", "gemini-4-hydrogen-high"]
            output = StringIO()
            with (patch("sys.argv", argv), redirect_stdout(output),
                  patch.dict(os.environ, {"KAPPY_SEARCH_URL": "", "KAPPY_MODEL_MAX_CALLS": "2"}),
                  patch("research._request_json", side_effect=[reference, malformed]) as transport):
                self.assertEqual(main(), 0)
        first, second = transport.call_args_list
        for request, model in ((first, "fixture-reference"), (second, "gemini-4-hydrogen-high")):
            self.assertEqual(request.args[0], "https://approved.example/model")
            self.assertEqual(request.args[1]["model"], model)
            self.assertNotIn("reasoning_effort", request.args[1])
        messages = first.args[1]["messages"]
        self.assertEqual(messages, second.args[1]["messages"])
        self.assertTrue(messages[0]["content"].startswith(extraction_policy(FULL)))
        self.assertEqual(json.loads(messages[1]["content"])["sources"], [source])
        report, empty = map(json.loads, output.getvalue().splitlines())
        self.assertEqual(report["expected"], cases[0]["expected"])
        baseline, candidate = report["models"]["fixture-reference"], report["models"]["gemini-4-hydrogen-high"]
        self.assertEqual(baseline["result"]["venue"]["address"], MOCK_CANDIDATE["address"])
        self.assertEqual(baseline["usage"], {"prompt_tokens": 120, "completion_tokens": 30, "total_tokens": 150})
        self.assertGreaterEqual(baseline["elapsed_ms"], 0)
        self.assertIs(baseline["valid_candidate_json"], True)
        self.assertIs(candidate["valid_candidate_json"], False)
        self.assertEqual(empty["comparison"], "no_search_evidence")
        self.assertNotIn(os.environ["KAPPY_MODEL_API_KEY"], output.getvalue())

    def test_telegram_validates_entire_fixture_and_budget_before_model_calls(self):
        source = {"id": 1, "url": MOCK_SOURCE["url"], "snippet": MOCK_SOURCE["content"]}
        valid = {"input": "Example Cafe BKK1", "sources": [source]}
        for invalid in (
            {"input": "https://maps.app.goo.gl/short", "sources": []},
            {"input": "Example", "sources": [source, source]},
            {"input": "Example", "sources": [{**source, "url": "https://www.google.com/maps/place/Example"}]},
        ):
            with self.subTest(invalid=invalid), patch("research._request_json") as transport:
                with self.assertRaises(ValueError):
                    list(compare_telegram([valid, invalid], "gemini-4-hydrogen-high"))
                transport.assert_not_called()
        with patch.dict(os.environ, {"KAPPY_MODEL_MAX_CALLS": "3"}), patch("research._request_json") as transport:
            with self.assertRaisesRegex(ValueError, "4 model calls"):
                list(compare_telegram([valid, valid], "gemini-4-hydrogen-high"))
            transport.assert_not_called()

import json
import os
import unittest
from contextlib import ExitStack
from unittest.mock import patch

import research
from compare_models import compare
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

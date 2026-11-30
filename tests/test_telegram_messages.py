import os
import unittest
from unittest.mock import patch

from research import research
from scout.telegram_messages import HELP, format_result, parse_message


@patch.dict(os.environ, {}, clear=True)
class TelegramMessageTests(unittest.TestCase):
    def test_accepts_plain_batch_khmer_and_full_maps_link(self):
        maps = "https://www.google.com/maps/search/?api=1&query=WILD+Phnom+Penh+Street+830"
        for prefix in ("", "/research ", "/research\n"):
            inputs, locality = parse_message(prefix + "ប្រោន បឹងកេងកង\r\n\n" + maps)
            self.assertEqual(inputs, ["ប្រោន បឹងកេងកង", maps])
            replies = format_result(research(inputs, locality))
            self.assertEqual(len(replies), 2)
            self.assertIn("Conflicting", replies[0])
            self.assertIn("wild-phnom-penh", replies[1])

    def test_help_and_unsupported_inputs(self):
        self.assertIn("/research", HELP)
        for command in ("/start", "/help", "/start welcome"):
            self.assertEqual(parse_message(command), ([], "Phnom Penh"))
        for invalid in ("", " ", None, "/research\n ", "/other", "/researchExtra", "/near Siem Reap", "/near\nVenue"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                parse_message(invalid)

    def test_verified_result_keeps_per_field_sources_and_contact_purpose(self):
        result = research(*parse_message("/research WILD Phnom Penh"))
        message, = format_result(result)
        venue = result["results"][0]["venue"]
        self.assertIn("Demo fixture · no live lookup", message)
        for section in (venue["address"], venue["id"], venue["checkedAt"], venue["mapsUrl"],
                        "Walk-in hours · Official", "Kitchen hours · Official",
                        "Reservations · Business phone", "+855 61 475 249"):
            self.assertIn(section, message)
        for field in venue["fields"]:
            self.assertIn(field["value"] + "\n" + field["sourceUrl"], message)
        for photo in venue["photos"]:
            self.assertIn(photo["rights"] + "\n" + photo["sourceUrl"], message)

    def test_exact_branch_commands_can_be_resubmitted(self):
        result = research(["WAT Chocolate"])
        message, = format_result(result)
        for branch in result["results"][0]["candidates"]:
            command = "/research " + branch["query"]
            self.assertIn(command, message.splitlines())
            matched, = research(*parse_message(command))["results"]
            self.assertEqual(matched["venue"]["address"], branch["address"])

    def test_near_keeps_locality_when_resolving_a_branch(self):
        names, locality = parse_message("/near Siem Reap\r\nExample Cafe\nExample Tea")
        self.assertEqual((names, locality), (["Example Cafe", "Example Tea"], "Siem Reap"))
        query = "Example Cafe, #12 Street 3"
        row = {"input": names[0], "status": "ambiguous", "message": "Choose one branch.",
               "candidates": [{"name": names[0], "address": "#12 Street 3", "query": query}]}
        reply, = format_result({"mode": "live", "results": [row]}, locality)
        command = "/near Siem Reap\n" + query
        self.assertIn(command, reply)
        self.assertEqual(parse_message(command), ([query], locality))

    def test_unknown_and_live_leads(self):
        short, = format_result(research(["https://maps.app.goo.gl/abc"]))
        self.assertIn("Branch unverified", short)
        self.assertIn("full Google Maps URL", short)
        row = {"input": "Example", "status": "unverified", "message": "Try a branch address.",
               "sources": [{"title": "Public lead", "url": "https://example.org/location"}]}
        message, = format_result({"mode": "live", "results": [row]})
        self.assertIn("Live research · Branch unverified", message)
        self.assertIn("Research lead · Public lead\nhttps://example.org/location", message)

    def test_multipart_unicode_replies_keep_text_and_mode(self):
        result = research(["WILD Phnom Penh"])
        venue = result["results"][0]["venue"]
        venue["summary"] = "🌾" * 4200
        messages = format_result(result)
        self.assertGreater(len(messages), 1)
        self.assertTrue(all(len(m.encode("utf-16-le")) // 2 <= 4096 for m in messages))
        self.assertTrue(all(m.startswith("Demo fixture") for m in messages))
        self.assertEqual(sum(m.count("🌾") for m in messages), 4200)
        for field in venue["fields"]:
            self.assertTrue(any(field["value"] + "\n" + field["sourceUrl"] in m for m in messages))

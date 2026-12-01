import os
import unittest
from copy import deepcopy
from unittest.mock import MagicMock, patch

from research import research
from scout.onboarding import EMPTY, Selection, UNREADABLE_MAP
from scout.telegram_messages import (
    HELP, card_details, compact_venue, expand_maps_share, format_result, maps_details, parse_message,
)


@patch.dict(os.environ, {}, clear=True)
class TelegramMessageTests(unittest.TestCase):
    def test_compact_card_keeps_walk_in_and_attributed_rating_separate(self):
        venue = deepcopy(research(["WILD Phnom Penh"])["results"][0]["venue"])
        rating = {"rating": 4.5, "attributions": [{"name": "Example provider"}]}
        text = compact_venue(venue, "Phnom Penh", "live", rating)
        self.assertIn(f"📍 {venue['address']}\nWalk-in · 08:00–23:30", text)
        self.assertIn("\n\n⭐ 4.5 · Google Maps · Example provider", text)
        for omitted in ("Kitchen", "Pet", "Reservations", "https://", venue["id"]):
            self.assertNotIn(omitted, text)
        for status, hours in (("reported", "08:00–23:30"), ("conflicting", "08:00–23:30"),
                              ("official", "opens at 08:00")):
            venue["fields"][0].update(status=status, value=hours)
            self.assertNotIn("Walk-in", compact_venue(venue, "Phnom Penh", "live"))
        self.assertNotIn("⭐", compact_venue(venue, "Phnom Penh", "live", {"rating": 6}))

    def test_main_card_omits_empty_menu_and_unverified_contacts(self):
        venue = deepcopy(research(["WILD Phnom Penh"])["results"][0]["venue"])
        venue.update(sources=[], contacts=[{**venue["contacts"][0], "value": "+855 12 345 678", "sourceUrl": ""}])
        rows, links = card_details(venue)
        self.assertFalse(any("Menu" in line or "345 678" in line or "No verified" in line for line in rows))
        self.assertEqual([button["text"] for button in links], ["Venue website"])

    def test_main_card_includes_verified_contacts_menu_and_useful_details(self):
        venue = deepcopy(research(["WILD Phnom Penh"])["results"][0]["venue"])
        venue["socialProfiles"] = [{"url": "https://www.instagram.com/wildphnompenh/"},
                                   {"url": "https://instagram.com.evil.example/wildphnompenh"}]
        venue["fields"].extend([
            {"label": "Featured items", "status": "official", "value": "Spring rolls",
             "sourceUrl": "https://wild-restaurants.com/phnom-penh/menu/"},
            {"label": "Price examples", "status": "conflicting", "value": "Unsupported price",
             "sourceUrl": "https://example.org/menu"},
        ])
        rows, links = card_details(venue)
        self.assertIn("Reservations · +855 61 475 249", rows)
        self.assertIn("Menu · Spring rolls", rows)
        self.assertTrue(any(row.startswith("Kitchen hours · Daily") for row in rows))
        self.assertFalse(any(row.startswith("Pet policy") for row in rows))
        self.assertNotIn("Unsupported price", "\n".join(rows))
        self.assertNotIn("https://", "\n".join(rows))
        self.assertEqual([link["text"] for link in links], ["Instagram", "Menu source", "Venue website"])
        rows, links = card_details(venue, Selection(("hours",)))
        self.assertEqual(links, [])
        self.assertFalse(any("Reservations" in row or "Menu" in row for row in rows))

    def test_main_card_uses_first_party_menu_link_without_featured_items(self):
        venue = deepcopy(research(["WILD Phnom Penh"])["results"][0]["venue"])
        venue["sources"].insert(0, {"title": "WILD menu", "url": "https://unrelated.example/menu"})
        rows, links = card_details(venue)
        self.assertNotIn("No verified menu found.", rows)
        self.assertEqual([button for button in links if button["text"] == "Open venue menu"], [
            {"text": "Open venue menu", "url": "https://wild-restaurants.com/phnom-penh/menu/"},
        ])

    def test_google_details_stay_attributed_and_respect_selection(self):
        place = {"name": "Example Café", "address": "St 163, Phnom Penh", "category": "Cafe",
                 "hours": ["Monday: 7:00 AM – 6:00 PM", "Tuesday: Closed"], "phone": "+855 12 345 678",
                 "rating": 4.8, "ratingCount": 89, "businessStatus": "OPERATIONAL",
                 "website": "https://example.org/cafe", "priceLevel": "PRICE_LEVEL_INEXPENSIVE",
                 "termsUrl": "https://example.org/terms", "privacyUrl": "https://example.org/privacy",
                 "attributions": [{"name": "Example.com", "url": "https://example.org/source"},
                                  {"name": "Contributor without link", "url": "https://localhost/private"}]}
        rows, links = maps_details(place)
        self.assertEqual(rows[0], "Google Maps")
        for label in ("Example Café", "📍 St 163, Phnom Penh", "Phone · +855 12 345 678",
                      "Regular hours", "Monday: 7:00 AM – 6:00 PM", "Tuesday: Closed",
                      "⭐ 4.8 (89 ratings)", "Price · Inexpensive", "Status · Operational"):
            self.assertIn(label, rows)
        self.assertIn("Data providers · Example.com, Contributor without link", rows)
        self.assertEqual([button["text"] for button in links], ["Website from Google Maps", "Example.com", "Terms", "Privacy"])
        self.assertNotIn("https://", "\n".join(rows))
        rows, links = maps_details(place, Selection(("hours",)), include_identity=False)
        self.assertNotIn("Example Café", rows)
        self.assertFalse(any(row.startswith(("📍", "Phone")) for row in rows))
        self.assertEqual([button["text"] for button in links], ["Example.com", "Terms", "Privacy"])
        self.assertEqual(maps_details({}), ([], []))

    def test_main_card_with_both_sources_stays_within_telegram_unicode_limit(self):
        venue = deepcopy(research(["WILD Phnom Penh"])["results"][0]["venue"])
        venue.update(name="🌾" * 110, address="🌾" * 210, category="🌾" * 70)
        venue["fields"].extend(
            {"label": "Featured items", "status": "official", "value": f"{i} " + "🌾" * 170}
            for i in range(5)
        )
        place = {"hours": ["🌾" * 96] * 7, "category": "🌾" * 70,
                 "attributions": [{"name": f"{i} " + "🌾" * 73} for i in range(6)]}
        public, _ = card_details(venue, Selection(("address", "hours", "menu", "amenities"), True))
        google, _ = maps_details(place, include_identity=False)
        text = "\n".join([compact_venue(venue, "Phnom Penh", "live"), *public, *google])
        self.assertLessEqual(len(text.encode("utf-16-le")) // 2, 4096)

    @patch("scout.telegram_messages.PublicHTTPSConnection")
    def test_short_maps_links_follow_only_supported_redirects(self, connect):
        original = "https://maps.app.goo.gl/fixture"
        listing = "https://www.google.com/maps/place/Q+Specialty+Coffee/data=!3d11.55713!4d104.92546"
        response = MagicMock(status=302)
        connect.return_value.getresponse.return_value.__enter__.return_value = response
        response.getheader.return_value = listing
        self.assertEqual(expand_maps_share(original), listing)
        response.read.assert_not_called()
        connect.reset_mock()
        response.getheader.return_value = "https://unrelated.example/somewhere"
        self.assertEqual(expand_maps_share(original), original)
        self.assertEqual([call.args[0] for call in connect.call_args_list], ["maps.app.goo.gl"])

    def test_accepts_plain_batch_khmer_and_full_maps_link(self):
        maps = "https://www.google.com/maps/search/?api=1&query=WILD+Phnom+Penh+Street+830"
        for prefix in ("", "/research ", "/research\n"):
            inputs, locality = parse_message(prefix + "ប្រោន បឹងកេងកង\r\n\n" + maps)
            self.assertEqual(inputs, ["ប្រោន បឹងកេងកង", maps])
            replies = format_result(research(inputs, locality))
            self.assertEqual(len(replies), 2)
            self.assertIn("BROWN Roastery BKK", replies[0])
            self.assertNotIn("Walk-in hours", replies[0])
            self.assertIn("WILD Phnom Penh", replies[1])

    def test_help_and_unsupported_inputs(self):
        self.assertIn("/research", HELP)
        for command in ("/start", "/help", "/start welcome"):
            self.assertEqual(parse_message(command), ([], "Phnom Penh"))
        for invalid in ("", " ", None, "/research\n ", "/other", "/researchExtra", "/near Siem Reap", "/near\nVenue"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                parse_message(invalid)

    def test_verified_result_keeps_details_and_contact_purpose(self):
        result = research(*parse_message("/research WILD Phnom Penh"))
        message, = format_result(result)
        venue = result["results"][0]["venue"]
        self.assertIn("Demo record", message)
        for section in (venue["address"], "Walk-in hours", "Kitchen hours",
                        "Reservations · +855 61 475 249"):
            self.assertIn(section, message)
        for field in venue["fields"]:
            if field["sourceUrl"]:
                self.assertNotIn(field["sourceUrl"], message)
        self.assertNotIn("https://", message)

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
        self.assertEqual(short, UNREADABLE_MAP)
        row = {"input": "Example", "status": "unverified", "message": "Try a branch address.",
               "sources": [{"title": "Public lead", "url": "https://example.org/location"}]}
        message, = format_result({"mode": "live", "results": [row]})
        self.assertEqual(message, EMPTY)

    def test_detailed_unicode_reply_stays_bounded_and_excludes_unselected_data(self):
        result = deepcopy(research(["WILD Phnom Penh"]))
        venue = result["results"][0]["venue"]
        venue["summary"] = "🌾" * 4200
        venue["fields"].extend({"label": "Walk-in hours", "value": f"{i} 🌾 " * 210 + " https://example.org",
                                "status": "official", "sourceUrl": "https://example.org"} for i in range(6))
        concise, = format_result(result, selection=Selection(("hours",)))
        detailed, = format_result(result, selection=Selection(("hours",), True))
        self.assertLess(len(concise), len(detailed))
        self.assertNotIn(venue["address"], detailed)
        self.assertNotIn("https://", detailed)
        self.assertLessEqual(len(detailed.encode("utf-16-le")) // 2, 4096)

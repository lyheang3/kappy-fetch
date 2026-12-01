import json
import os
from pathlib import Path
import time
import unittest
from unittest.mock import Mock, patch

import research
from scout import onboarding, public_pages
from scout.telegram_messages import format_result

LOCALITY = "Phnom Penh"
Q = "Q Specialty Coffee"
Q_MAP = ("https://maps.google.com/?q=Q+Specialty+Coffee,+St+163,+Phnom+Penh+120110"
         "&ftid=0x310951307e9a7f63:0x8e7013d26be89f39")
Q_ADDRESS = "#22 Street 240, Daun Penh, Phnom Penh"
Q_ALIAS = "22 St 240, Chaktomuk, Phnom Penh"
Q_URL = "https://q.example/shop"
Q_MENU = "https://q.example/menu"
CUP_URL = "https://cup.example/shop"
MISSING = "https://directory.example/unreadable"
HOURS = "Opening hours: 07:00–18:00"
MENU = "Flat white $3.50"
ENVIRONMENT = {"KAPPY_AGENT_REACH_BIN": "/fixture/agent-reach", "KAPPY_SEARCH_URL": "http://localhost:8088/search",
               "KAPPY_MODEL_NAME": "configured-gemini", "KAPPY_MODEL_URL": "http://127.0.0.1:8045/v1/chat"}
Q_STREET_163 = Path(__file__).with_name("fixtures") / "q-specialty-coffee-street-163.json"


def doc(number, url, body):
    return {"id": number, "url": url, "title": "", "snippet": body}


def claim(number, key, value, quote):
    return {"source_id": number, "field": key, "value": value, "quote": quote}


def candidate(number, name, address, *claims, **identity):
    return {"source_id": number, "name": name, "address": address, "claims": list(claims), **identity}


@patch.dict(os.environ, ENVIRONMENT, clear=True)
class OnboardingTests(unittest.TestCase):
    def test_second_source_must_tie_the_phone_to_the_business_and_branch(self):
        phone = "+855 10 000 111"
        label = f"Business phone: {phone}"
        primary = doc(1, Q_URL, f"{Q}\n{Q_ADDRESS}\n{label}")
        contact = {"source_id": 1, "channel": "business_phone", "value": phone, "quote": label}
        model = {"candidates": [candidate(1, Q, Q_ADDRESS, contacts=[contact])]}
        for other, confirmed in (
            (f"{Q}\n{Q_ADDRESS}\n{label}", True),
            (f"{Q}\n{Q_ADDRESS}\nPrivate phone: {phone}", False),
            (f"{Q}\n{Q_ADDRESS}\nReference: {phone}", False),
            (f"{Q}\n{Q_ADDRESS}\n#31 Street 51, Phnom Penh · {label}", False),
        ):
            with self.subTest(other=other):
                docs = {1: primary, 2: doc(2, "https://directory.example/q", other)}
                venue, = onboarding._evidence_groups(model, docs, Q, LOCALITY, onboarding.INFO, ())
                self.assertEqual(bool(venue["contacts"]), confirmed)

    def test_street_163_merges_neighborhood_aliases_only_with_same_branch_evidence(self):
        fixture = json.loads(Q_STREET_163.read_text(encoding="utf-8"))
        docs = {source["id"]: source for source in fixture["sources"]}
        with patch.dict(os.environ, {"KAPPY_OFFICIAL_DOMAINS": "q.example"}):
            venue, = onboarding._evidence_groups(fixture["model"], docs, Q, LOCALITY, onboarding.FULL, ())
            distinct = "#34 Street 163, Phnom Penh"
            docs[3] = doc(3, "https://q.example/second", f"{Q}\n{distinct}\nCafé")
            fixture["model"]["candidates"].append(candidate(3, Q, distinct))
            branches = onboarding._evidence_groups(fixture["model"], docs, Q, LOCALITY, onboarding.FULL, ())
        self.assertEqual(venue["address"], "#12 Street 163, Phnom Penh")
        self.assertNotIn("Boeng", venue["mapsUrl"])
        self.assertEqual(venue["socialProfiles"], [
            {"label": "Facebook", "url": "https://www.facebook.com/qspecialtycoffee", "sourceUrl": Q_URL},
        ])
        self.assertEqual({row["address"] for row in branches}, {"#12 Street 163, Phnom Penh", distinct})
        untrusted, = onboarding._evidence_groups(
            {"candidates": fixture["model"]["candidates"][:2]}, docs, Q, LOCALITY, onboarding.FULL, (),
        )
        self.assertFalse(untrusted["socialProfiles"])

    def test_reader_preserves_only_safe_profile_links_in_brief_evidence(self):
        html = ('<a href="https://www.instagram.com/qspecialtycoffee/">Instagram</a>'
                '<a href="https://www.facebook.com.evil.example/qspecialtycoffee">Lookalike</a>'
                '<a href="https://www.instagram.com/p/example">Post</a>'
                '<a href="https://www.facebook.com/profile.php?id=1">Person</a>')
        page = public_pages._Page(include_profiles=True)
        page.feed(html)
        text = public_pages._text("".join(page.parts))
        self.assertIn("Instagram: https://www.instagram.com/qspecialtycoffee", text)
        self.assertNotIn("evil.example", text)
        self.assertNotIn("/p/example", text)
        self.assertNotIn("profile.php", text)
        markdown = "[Facebook](https://www.facebook.com/qspecialtycoffee) and more venue text. " * 3
        with patch.object(public_pages, "_reach", return_value=[{"url": Q_URL, "text": markdown}]):
            self.assertIn("Facebook: https://www.facebook.com/qspecialtycoffee", public_pages.read(Q_URL, 0))

    def test_q_aliases_unreadable_page_and_duplicate_urls_use_page_evidence(self):
        q_page = f"{Q}\n{Q_ADDRESS}\n{HOURS}\n" + "Welcome to our neighborhood coffee shop. " * 3
        alias_page = f"{Q}\n{Q_ALIAS}\n{MENU}\n" + "Enjoy our locally roasted specialty beans. " * 3
        cup_page = f"CUP Specialty Coffee\n#29 Street 188, Phnom Penh\nOpening hours: 06:00–16:00\n" * 2
        first = candidate(1, Q, Q_ADDRESS, claim(1, "regular_hours", "07:00–18:00", HOURS))
        unrelated = candidate(2, "CUP Specialty Coffee", "#29 Street 188, Phnom Penh",
                              claim(2, "regular_hours", "06:00–16:00", "Opening hours: 06:00–16:00"))
        alias = candidate(3, Q, Q_ALIAS, claim(3, "price_examples", "$3.50", MENU),
                          claim(3, "regular_hours", "00:00–23:59", "Opening hours: 00:00–23:59"))
        seen = []

        def extract(query, locality, documents, model, guidance, **options):
            seen.append(tuple(item["url"] for item in documents))
            self.assertEqual(model, "configured-gemini")
            self.assertIn("public page text", options["policy"])
            self.assertNotIn("accessibility", options["policy"].split("Only extract these claim keys:")[1])
            self.assertNotIn(MISSING, seen[-1])
            self.assertEqual(documents[0]["snippet"], q_page)
            self.assertEqual(documents[0]["title"], "")
            return {"candidates": [alias] if len(documents) == 3 else [first, unrelated]}

        with (patch.object(public_pages, "discover", side_effect=[
                [Q_URL, Q_URL + "?utm_source=duplicate#top", MISSING, CUP_URL], [Q_URL + "#dup"]]) as discover,
              patch.object(public_pages, "read", side_effect=lambda url, _: {
                  Q_URL: q_page, CUP_URL: cup_page, Q_MENU: alias_page, MISSING: ""}[url]) as read,
              patch.object(public_pages, "searx", return_value=[Q_MENU]) as fallback,
              patch.object(research, "_ask_model", side_effect=extract)):
            selected = onboarding.Selection(("address", "hours", "menu"))
            result = onboarding.run([Q], LOCALITY, selected)
        row, = result["results"]
        self.assertEqual(row["status"], "matched")
        self.assertEqual(row["venue"]["address"], "#22 Street 240, Phnom Penh")
        self.assertEqual(seen, [(Q_URL, CUP_URL), (Q_URL, CUP_URL, Q_MENU)])
        self.assertEqual([call.args[0] for call in read.call_args_list], [Q_URL, MISSING, CUP_URL, Q_MENU])
        self.assertIn("#22 Street 240", discover.call_args.args[0])
        self.assertIn("Menu and prices", discover.call_args.args[0])
        fallback.assert_called_once()
        self.assertEqual(row["venue"]["fields"][0]["quote"], HOURS)
        reply, = format_result(result, selection=selected)
        for detail in ("07:00–18:00", "$3.50"):
            self.assertIn(detail, reply)
        for leak in ("https://", "CUP Specialty Coffee", "00:00–23:59", "Chaktomuk", "Daun Penh"):
            self.assertNotIn(leak, reply)

    @patch.object(research, "_official_domains", return_value={"sample.example"})
    def test_real_branches_have_scoped_hours_and_share_only_explicit_menu(self, _official):
        name = "Sample Bean"
        left, right = "#14 Street 130, Phnom Penh", "#26 Street 51, Phnom Penh"
        west = f"{name}\n{left}\nOpen daily 07:00–16:00\nKitchen hours 08:00–15:00"
        east = f"{name}\n{right}\nOpen daily 09:00–20:00\nPickup hours 10:00–19:00\nDelivery hours 11:00–18:00"
        chain = f"{name}\nAll locations serve Espresso $2.00.\nAll locations: Opening hours 08:00–17:00."
        directory = f"{name}\n{left}\nOpen daily 09:00–20:00\n{right}\nOpen daily 07:00–16:00"
        docs = {d["id"]: d for d in (
            doc(1, "https://sample.example/west", west), doc(2, "https://sample.example/east", east),
            doc(3, "https://sample.example/menu", chain), doc(4, "https://listing.example/venues", directory))}
        shared = (claim(3, "price_examples", "$2.00", "All locations serve Espresso $2.00."),
                  claim(3, "regular_hours", "08:00–17:00", "All locations: Opening hours 08:00–17:00."))
        model = {"candidates": [
            candidate(1, name, left, claim(1, "regular_hours", "07:00–16:00", "Open daily 07:00–16:00"),
                      claim(1, "kitchen_hours", "08:00–15:00", "Kitchen hours 08:00–15:00"),
                      claim(4, "regular_hours", "09:00–20:00", "Open daily 09:00–20:00"), *shared),
            candidate(2, name, right, claim(2, "regular_hours", "09:00–20:00", "Open daily 09:00–20:00"),
                      claim(2, "pickup_hours", "10:00–19:00", "Pickup hours 10:00–19:00"),
                      claim(2, "delivery_hours", "11:00–18:00", "Delivery hours 11:00–18:00"), *shared),
        ]}
        selected = onboarding.Selection(("address", "hours", "menu"))
        venues = onboarding._evidence_groups(model, docs, name, LOCALITY, selected, ())
        self.assertEqual([v["address"] for v in venues], [left, right])
        details = [{row["label"]: row["value"] for row in v["fields"]} for v in venues]
        self.assertEqual(details[0], {"Walk-in hours": "07:00–16:00", "Kitchen hours": "08:00–15:00",
                                      "Price examples": "$2.00"})
        self.assertEqual(details[1], {"Walk-in hours": "09:00–20:00", "Pickup hours": "10:00–19:00",
                                      "Delivery hours": "11:00–18:00", "Price examples": "$2.00"})
        exact = onboarding._evidence_groups(model, docs, name + ", " + right, LOCALITY, selected, ())
        self.assertEqual([v["address"] for v in exact], [right])

        def extract(query, locality, documents, *args, **kwargs):
            by_url = {item["url"]: item["id"] for item in documents}
            return {"candidates": [candidate(by_url[docs[1]["url"]], name, left),
                                   candidate(by_url[docs[2]["url"]], name, right)]}

        with (patch.object(public_pages, "discover", return_value=[d["url"] for d in docs.values()]),
              patch.object(public_pages, "read", side_effect=lambda url, _: next(
                  d["snippet"] + "\n" + "Extra venue information. " * 5 for d in docs.values() if d["url"] == url)),
              patch.object(public_pages, "searx", return_value=[]),
              patch.object(research, "_ask_model", side_effect=extract)):
            result = onboarding.run([name], LOCALITY, selected)
        self.assertEqual(result["results"][0]["status"], "ambiguous")
        self.assertIn("/research Sample Bean, " + left, format_result(result)[0])

    def test_pin_corroborates_named_street_aliases_and_binds_full_maps_url(self):
        pin = "11.55713,104.92546"
        a, b = "Pasteur Street, Daun Penh, Phnom Penh", "Rue Pasteur, Chaktomuk, Phnom Penh"
        left, right = f"{Q}\n{a}\n{pin}", f"{Q}\n{b}\n{pin}"
        docs = {1: doc(1, Q_URL, left), 2: doc(2, Q_MENU, right)}
        model = {"candidates": [candidate(1, Q, a, pin=pin), candidate(2, Q, b, pin=pin)]}
        selection = onboarding.Selection(("address",))
        same = onboarding._evidence_groups(model, docs, Q, LOCALITY, selection, (11.55713, 104.92546))
        self.assertEqual([venue["address"] for venue in same], [pin.replace(",", ", ") + " · Phnom Penh"])
        self.assertFalse(onboarding._evidence_groups(model, docs, Q, LOCALITY, selection, (11.56, 104.9)))
        listing = "https://www.google.com/maps/place/Q+Specialty+Coffee/data=!3d11.55713!4d104.92546"
        with (patch.object(public_pages, "discover", return_value=[Q_URL]),
              patch.object(public_pages, "read", return_value=left + "\n" + ("Venue information. " * 5)),
              patch.object(public_pages, "searx", return_value=[]),
              patch.object(research, "_ask_model", return_value={"candidates": model["candidates"][:1]})):
            matched, other = onboarding.run([listing + "?utm_source=share", listing.replace("11.55713", "11.56713")],
                                            LOCALITY, selection)["results"]
        self.assertEqual(matched["venue"]["mapsUrl"], listing)
        self.assertEqual(other["status"], "unverified")
        self.assertEqual(onboarding.maps_pin(listing), (11.55713, 104.92546))
        self.assertFalse(onboarding.maps_pin("https://www.google.com/maps/place/Q+Specialty+Coffee/@11.55713,104.92546,19z"))
        self.assertFalse(onboarding.maps_pin(listing.replace("www.google.com", "www.google.com.invalid")))

    def test_homonyms_at_named_locations_stay_separate_and_choosable(self):
        left = "Aeon Mall Sen Sok, Khan Sen Sok, Phnom Penh"
        right = "Chip Mong Mall, Khan Mean Chey, Phnom Penh"
        wrong_hours = "Opening hours: 03:00–04:00"
        sources = {
            1: doc(1, Q_URL, f"{Q}\n{left}\n{HOURS}"),
            2: doc(2, "https://unrelated.example/shop", f"{Q}\n{right}\nOpening hours: 09:00–20:00"),
            3: doc(3, "https://directory.example/list", f"{Q}\n{left}\n{Q}\n{right}\n{wrong_hours}"),
        }
        model = {"candidates": [
            candidate(1, Q, left, claim(1, "regular_hours", "07:00–18:00", HOURS),
                      claim(3, "regular_hours", "03:00–04:00", wrong_hours)),
            candidate(2, Q, right, claim(2, "regular_hours", "09:00–20:00", "Opening hours: 09:00–20:00")),
        ]}
        selection = onboarding.Selection(("address", "hours"))
        venues = onboarding._evidence_groups(model, sources, Q, LOCALITY, selection, ())
        self.assertEqual([venue["address"] for venue in venues], [left, right])
        self.assertEqual([venue["fields"][0]["value"] for venue in venues], ["07:00–18:00", "09:00–20:00"])
        self.assertEqual(len(venues[0]["fields"]), 1)
        chosen, = onboarding._evidence_groups(model, sources, f"{Q}, {right}", LOCALITY, selection, ())
        self.assertEqual(chosen["address"], right)

    def test_equal_street_numbers_in_different_cities_do_not_merge(self):
        left = "#12 Street 163, Phnom Penh, Cambodia"
        right = "#12 Street 163, Siem Reap, Cambodia"
        sources = {1: doc(1, Q_URL, f"{Q}\n{left}"), 2: doc(2, CUP_URL, f"{Q}\n{right}")}
        model = {"candidates": [candidate(1, Q, left), candidate(2, Q, right)]}
        selection = onboarding.Selection(("address",))
        venues = onboarding._evidence_groups(model, sources, Q, "Cambodia", selection, ())
        self.assertEqual([venue["address"] for venue in venues], [left, right])
        chosen, = onboarding._evidence_groups(model, sources, f"{Q}, {right}", "Cambodia", selection, ())
        self.assertEqual(chosen["address"], right)

    def test_same_street_address_with_distinct_sites_never_shares_branch_details(self):
        left = "Unit A1, East Mall, #12 Street 163, Phnom Penh"
        right = "Unit B2, West Mall, #12 Street 163, Phnom Penh"
        west_hours = "Opening hours: 09:00–20:00"
        sources = {
            1: doc(1, Q_URL, f"{Q}\n{left}\n{HOURS}"),
            2: doc(2, Q_MENU, f"{Q}\n{right}\n{west_hours}"),
            3: doc(3, "https://directory.example/locations",
                   f"{Q}, {left}\n{Q}, {right}, {west_hours}"),
        }
        model = {"candidates": [
            candidate(1, Q, left, claim(1, "regular_hours", "07:00–18:00", HOURS),
                      claim(2, "regular_hours", "09:00–20:00", west_hours),
                      claim(3, "regular_hours", "09:00–20:00", f"{right}, {west_hours}")),
            candidate(2, Q, right, claim(2, "regular_hours", "09:00–20:00", west_hours)),
        ]}
        selection = onboarding.Selection(("address", "hours"))
        venues = onboarding._evidence_groups(model, sources, Q, LOCALITY, selection, ())
        self.assertEqual([venue["address"] for venue in venues], [left, right])
        self.assertEqual([[field["value"] for field in venue["fields"]] for venue in venues],
                         [["07:00–18:00"], ["09:00–20:00"]])
        chosen, = onboarding._evidence_groups(model, sources, f"{Q}, {right}", LOCALITY, selection, ())
        self.assertEqual(chosen["address"], right)
        unscoped = "#12 Street 163, Phnom Penh"
        sources[4] = doc(4, "https://directory.example/q", f"{Q}\n{unscoped}")
        model["candidates"].append(candidate(4, Q, unscoped))
        self.assertFalse(onboarding._evidence_groups(model, sources, Q, LOCALITY, selection, ()))

    def test_photos_only_keeps_two_grounded_units_at_same_address(self):
        left = "Unit A1, East Mall, #12 Street 163, Phnom Penh"
        right = "Unit B2, West Mall, #12 Street 163, Phnom Penh"
        with (patch.dict(os.environ, {"KAPPY_OFFICIAL_DOMAINS": "q.example"}),
              patch.object(public_pages, "discover", return_value=[Q_URL]),
              patch.object(public_pages, "read", return_value=f"{Q}, {left}\n{Q}, {right}")):
            branches = onboarding.photo_branches(Q, LOCALITY)
            chosen = onboarding.photo_branches(f"{Q}, {right}", LOCALITY)
        self.assertEqual([item["address"] for item in branches], [left, right])
        self.assertEqual([item["address"] for item in chosen], [right])

    def test_public_maps_place_id_requires_independent_evidence(self):
        place_id = "Fixture_ID-163"
        sources = {1: doc(1, Q_URL, f"{Q}\n{Q_ADDRESS}\nPlace ID: {place_id}")}
        model = {"candidates": [candidate(1, Q, Q_ADDRESS)]}
        selection = onboarding.Selection(("address",))
        venue, = onboarding._evidence_groups(model, sources, Q, LOCALITY, selection, (), place_id=place_id)
        self.assertEqual(venue["address"], Q_ADDRESS)
        for wrong in ("Fixture_ID-16", "fixture_other"):
            self.assertFalse(onboarding._evidence_groups(model, sources, Q, LOCALITY, selection, (), place_id=wrong))

    def test_photos_only_reads_exact_branch_without_model(self):
        pin = "11.55713,104.92546"
        place_id = "Fixture_ID-163"
        link = "https://www.google.com/maps/place/Q+Specialty+Coffee/data=!3d11.55713!4d104.92546"
        urls = [Q_URL, "https://directory.example/q", CUP_URL]
        pin_label = f"{pin} Place ID: {place_id}"
        bodies = dict(zip(urls, (f"{Q}\n{Q_ADDRESS}\n{pin_label}", f"{Q}\n{Q_ALIAS}\n{pin_label}",
                                 f"CUP Specialty Coffee\n#29 Street 188, Phnom Penh\n{pin_label}")))
        with (patch.object(public_pages, "discover", return_value=urls),
              patch.object(public_pages, "read", side_effect=lambda url, _: bodies[url]),
              patch.object(research, "_ask_model") as extract):
            self.assertEqual(onboarding.photo_branches(link + f"?query_place_id={place_id}", LOCALITY),
                             [{"name": Q, "address": Q_ADDRESS}])
            self.assertEqual(onboarding.photo_branches(link + "?query_place_id=Fixture_WRONG", LOCALITY), [])
            self.assertEqual(onboarding.photo_branches(link.replace("11.55713", "11.56713"), LOCALITY), [])
            extract.assert_not_called()

    def test_screenshot_maps_street_query_matches_numbered_address_and_delivery_menu(self):
        address = "#279 Street 163, Tuol Tom Poung, Phnom Penh"
        menu_url = "https://www.foodpanda.com.kh/en/restaurant/sgrd/q-specialty-coffee-ttp"
        directory = "https://directory.example/q"
        second_report = "https://visitor.example/q"
        delivery_hours = "Delivery hours: 09:00–16:00"
        walk_in_hours = "Opening hours: 07:00–16:00"
        venue_page = f"{Q}\n{address}\n"
        bodies = {
            menu_url: venue_page + f"Delivery menu and prices\n{MENU}\n{delivery_hours}\n",
            directory: venue_page + walk_in_hours,
            second_report: venue_page + HOURS,
        }
        extraction = {"candidates": [candidate(1, Q, address,
                      claim(1, "menu_items", "Flat white", MENU),
                      claim(1, "price_examples", "$3.50", MENU),
                      claim(1, "delivery_hours", "09:00–16:00", delivery_hours),
                      claim(1, "regular_hours", "09:00–16:00", delivery_hours),
                      claim(2, "regular_hours", "07:00–16:00", walk_in_hours),
                      claim(3, "regular_hours", "07:00–18:00", HOURS))]}
        leads = [menu_url, menu_url + "?opening_type=pickup", directory, second_report]
        with (patch.object(public_pages, "discover", side_effect=[leads, [menu_url]]) as discover,
              patch.object(public_pages, "read", side_effect=lambda url, _: bodies[url] + "Provided venue evidence. " * 6),
              patch.object(public_pages, "searx", return_value=[]),
              patch.object(research, "_ask_model", return_value=extraction),
              self.assertLogs("scout.onboarding", level="INFO") as logs):
            row, = onboarding.run([Q_MAP], LOCALITY, onboarding.INFO)["results"]
        self.assertEqual(row["status"], "matched")
        self.assertEqual(discover.call_args_list[0].args[0], f"{Q}, St 163, Phnom Penh")
        venue = row["venue"]
        self.assertEqual(venue["address"], address)
        self.assertEqual({field["label"]: field["value"] for field in venue["fields"]},
                         {"Featured items": "Flat white", "Price examples": "$3.50",
                          "Delivery hours": "09:00–16:00"})
        event_text = "\n".join(logs.output)
        self.assertIn("attempted=3 readable=3", event_text)
        self.assertIn("candidates=1 matches=1", event_text)
        self.assertIn("venue_lookup_matched fields=3 contacts=0", event_text)
        for private in (Q, address, "foodpanda", "https:", "configured-gemini", HOURS):
            self.assertNotIn(private, event_text)

    def test_street_only_qualifier_does_not_merge_independent_houses_or_accept_wrong_location(self):
        _, query = research.parse_input(Q_MAP)
        candidates = (
            (Q, "#279 Street 163, Phnom Penh"),
            (Q, "#281 Street 163, Phnom Penh 120110"),
            (Q, "#279 Street 164, Phnom Penh"),
            (Q, "#279 Street 163, Battambang"),
            (Q, "#279 Street 163, Phnom Penh 120111"),
            ("R Specialty Coffee", "#279 Street 163, Phnom Penh"),
        )
        docs = {source: doc(source, f"https://directory.example/{source}", f"{name}\n{address}")
                for source, (name, address) in enumerate(candidates, 1)}
        model = {"candidates": [candidate(source, *values) for source, values in enumerate(candidates, 1)]}
        venues = onboarding._evidence_groups(model, docs, query, LOCALITY, onboarding.INFO, ())
        self.assertEqual([venue["address"] for venue in venues], [address for _, address in candidates[:2]])

    def test_photos_only_matches_street_from_same_maps_link(self):
        address = "#279 Street 163, Phnom Penh"
        sources = [Q_URL, "https://directory.example/q", CUP_URL]
        bodies = dict(zip(sources, (f"{Q}\n{address}", f"{Q}\n279 St 163, Phnom Penh",
                                    f"{Q}\n#281 Street 164, Phnom Penh")))
        with (patch.object(public_pages, "discover", return_value=sources) as discover,
              patch.object(public_pages, "read", side_effect=lambda url, _: bodies[url]),
              patch.object(research, "_ask_model") as extract):
            self.assertEqual(onboarding.photo_branches(Q_MAP, LOCALITY), [{"name": Q, "address": address}])
            self.assertIn("St 163", discover.call_args.args[0])
            extract.assert_not_called()

    def test_second_pass_upgrades_reported_walk_in_with_official_quote(self):
        reported = "https://directory.example/q"
        body = f"{Q}\n{Q_ADDRESS}\n{HOURS}\n" + "Venue information. " * 6
        extraction = [{"candidates": [candidate(source, Q, Q_ADDRESS, claim(source, "regular_hours",
                        "07:00–18:00", HOURS))]} for source in (1, 2)]
        progress = Mock()
        with (patch.dict(os.environ, {"KAPPY_OFFICIAL_DOMAINS": "q.example"}),
              patch.object(public_pages, "discover", side_effect=[[reported], [Q_URL]]) as discover,
              patch.object(public_pages, "searx", return_value=[]),
              patch.object(public_pages, "read", return_value=body),
              patch.object(research, "_ask_model", side_effect=extraction) as model):
            row, = onboarding.run([Q], LOCALITY, onboarding.Selection(("hours",)), progress=progress)["results"]
        progress.assert_called_once_with()
        self.assertEqual(model.call_count, 2)
        self.assertIn("#22 Street 240", discover.call_args.args[0])
        self.assertEqual(row["venue"]["fields"][0]["status"], "official")

    def test_full_with_official_walk_in_searches_once_for_missing_contact_and_menu(self):
        body = f"{Q}\n{Q_ADDRESS}\n{HOURS}\n" + "Venue information. " * 6
        menu_page = f"{Q}\n{Q_ADDRESS}\n{MENU}\n" + "Menu for this location. " * 6
        extraction = [{"candidates": [candidate(source, Q, Q_ADDRESS, item)]} for source, item in (
            (1, claim(1, "regular_hours", "07:00–18:00", HOURS)), (2, claim(2, "price_examples", "$3.50", MENU)))]
        progress = Mock()
        with (patch.dict(os.environ, {"KAPPY_OFFICIAL_DOMAINS": "q.example"}),
              patch.object(public_pages, "discover", side_effect=[[Q_URL], [Q_MENU]]) as discover,
              patch.object(public_pages, "searx", return_value=[]),
              patch.object(public_pages, "read", side_effect=[body, menu_page]),
              patch.object(research, "_ask_model", side_effect=extraction) as model):
            row, = onboarding.run([Q], LOCALITY, onboarding.FULL, progress=progress)["results"]
        self.assertEqual(row["status"], "matched")
        self.assertEqual(discover.call_count, 2)
        self.assertEqual(model.call_count, 2)
        self.assertIn("Menu and prices Business contact", discover.call_args.args[0])
        self.assertNotIn("Hours", discover.call_args.args[0])
        self.assertEqual([field["value"] for field in row["venue"]["fields"]], ["07:00–18:00", "$3.50"])
        progress.assert_called_once_with()

    def test_denied_search_is_not_retried_in_same_batch(self):
        denied = research.ProviderError("Configured provider is rate limited")
        with (patch.object(public_pages, "discover", return_value=[]),
              patch.object(research, "_request_json", side_effect=denied) as search,
              patch.object(research, "_ask_model") as model):
            onboarding.run([Q, "Sample Bean"], LOCALITY, onboarding.INFO)
        search.assert_called_once()
        model.assert_not_called()

    def test_direct_reader_denial_blocks_same_host_for_the_batch(self):
        aliases = [Q_URL, "https://www.q.example/another-page"]
        with (patch.object(public_pages, "discover", return_value=aliases),
              patch.object(public_pages, "searx", return_value=[]),
              patch.object(public_pages, "_reach", return_value=[]),
              patch.object(public_pages, "_invoke", return_value=public_pages.DIRECT_DENIED.encode()) as invoke,
              patch.object(research, "_ask_model") as model):
            onboarding.run([Q, "Sample Bean"], LOCALITY, onboarding.INFO)
        invoke.assert_called_once()
        model.assert_not_called()

    def test_optional_fallback_without_agent_and_no_extraction_for_unreadable_pages(self):
        del os.environ["KAPPY_AGENT_REACH_BIN"]
        with (patch.object(public_pages, "_invoke", return_value=b"") as invoke,
              patch.object(research, "_request_json", return_value={"results": [
                  {"url": Q_URL, "content": Q + " " + Q_ADDRESS + " " + HOURS}
              ]}) as search, patch.object(research, "_ask_model") as model):
            result = onboarding.run([Q], LOCALITY, onboarding.INFO)
        self.assertEqual(search.call_count, 2)
        invoke.assert_called_once()
        model.assert_not_called()
        self.assertEqual(format_result(result), [onboarding.EMPTY])
        with patch.object(public_pages, "searx", return_value=[]) as fallback:
            del os.environ["KAPPY_SEARCH_URL"]
            self.assertEqual(onboarding.run(["WILD Phnom Penh"], LOCALITY, onboarding.INFO)["mode"], "demo")
            fallback.assert_not_called()

    def test_agent_configured_but_unavailable_uses_searx_and_direct_reader(self):
        body = f"{Q}\n{Q_ADDRESS}\n{HOURS}\n" + "More real venue text. " * 5
        model_output = {"candidates": [candidate(1, Q, Q_ADDRESS, claim(1, "regular_hours", "07:00–18:00", HOURS))]}
        with (patch.dict(os.environ, {"KAPPY_OFFICIAL_DOMAINS": "q.example"}),
              patch.object(public_pages, "_invoke", side_effect=[b"", b"", body.encode()]) as invoke,
              patch.object(public_pages, "searx", return_value=[Q_URL]) as fallback,
              patch.object(research, "_ask_model", return_value=model_output)):
            result = onboarding.run([Q], LOCALITY, onboarding.Selection(("hours",)))
        self.assertIn("07:00–18:00", format_result(result)[0])
        self.assertEqual(invoke.call_count, 3)
        fallback.assert_called_once()

    def test_reach_adapter_uses_installed_web_channels_and_no_denial_fallback(self):
        deadline = time.monotonic() + 10
        fake_page = ("Readable public content. " * 8) + "[Official page](https://q.example)"
        envelope = {"ok": True, "items": [{"url": Q_URL, "text": fake_page}]}
        with patch.object(public_pages, "_invoke", return_value=json.dumps(envelope).encode()) as invoke:
            self.assertEqual(public_pages.discover(Q, deadline), [Q_URL])
            self.assertIn("Official page", public_pages.read(Q_URL, deadline))
            self.assertEqual(invoke.call_args_list[0].args[0],
                             ["/fixture/agent-reach", "web", "search", Q, "--limit", "6", "--backend", "exa"])
            self.assertEqual(invoke.call_args_list[1].args[0][-2:], [Q_URL, "/fixture/agent-reach"])
        denied = {"ok": False, "error": {"code": "PLATFORM_BLOCKED"}}
        with (patch.object(public_pages, "_invoke", return_value=json.dumps(denied).encode()) as invoke,
              patch.object(public_pages, "searx") as fallback):
            self.assertEqual(format_result(onboarding.run([Q], LOCALITY, onboarding.INFO)), [onboarding.EMPTY])
            invoke.assert_called_once()
            fallback.assert_not_called()

    def test_readable_html_omits_hidden_text(self):
        page = public_pages._Page()
        page.feed("<head><title>search title</title></head><p>Actual hours</p><script>fake hours</script>")
        self.assertEqual(public_pages._text("".join(page.parts)), "Actual hours")
        for bad in ("http://q.example", "https://maps.google.com/maps/place/Test", "https://127.0.0.1/",
                    "https://someone@q.example", "https://q.example:80"):
            self.assertEqual(public_pages.page_url(bad), "")

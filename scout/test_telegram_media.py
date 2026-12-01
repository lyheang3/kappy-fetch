from email import policy
from email.parser import BytesParser
from io import BytesIO
import json
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.test import SimpleTestCase

from catalog import images


VENUE = {"name": "Fixture Coffee", "address": "22 Street 163, Phnom Penh"}
VIEWER = SimpleNamespace(pk=41)


def photo(number, *, license_name="cc-by-4.0", credit="Fixture Author"):
    return SimpleNamespace(pk=number, credit=credit, license=license_name,
                           image_url=f"https://images.example/{number}.jpg",
                           source_url=f"https://images.example/{number}",
                           permission_url="https://creativecommons.org/licenses/by/4.0/")


class TextOnlyWorkerTests(SimpleTestCase):
    @patch.dict("sys.modules", {"PIL": None})
    @patch.object(images, "limited", return_value=False)
    @patch.object(images, "find_images", return_value=photo(None))
    def test_missing_optional_decoder_keeps_the_result_text_only(self, find, limited):
        with patch.object(images, "PublicHTTPSConnection") as connection:
            with self.assertLogs("catalog.images", level="WARNING") as diagnostics:
                self.assertEqual(images.result_photos(VIEWER, VENUE), [])
            self.assertIn("decoder_unavailable", diagnostics.output[0])
            self.assertNotIn("images.example", diagnostics.output[0])
            connection.assert_not_called()


class StorefrontEvidenceTests(SimpleTestCase):
    def test_caption_must_explicitly_identify_the_storefront_at_the_branch(self):
        metadata = {
            "ImageDescription": {"value": ""},
            "Artist": {"value": "Fixture Author"},
            "LicenseUrl": {"value": "https://creativecommons.org/licenses/by/4.0/"},
        }
        info = {"mime": "image/jpeg", "url": "https://upload.wikimedia.org/wikipedia/commons/test.jpg",
                "descriptionurl": "https://commons.wikimedia.org/wiki/File:Test.jpg", "extmetadata": metadata}
        for caption, matches in (
            ("<p>A photo of the storefront of Fixture Coffee at #22 Street 163, Phnom Penh</p>", True),
            ("Fixture Coffee's façade, #22 Street 163, Phnom Penh", True),
            ("Licensed dish at Fixture Coffee, #22 Street 163, Phnom Penh", False),
            ("Fixture Coffee storefront-themed cake, #22 Street 163, Phnom Penh", False),
            ("Storefront of Fixture Coffee Lab, #22 Street 163, Phnom Penh", False),
            ("Exterior of Fixture Coffee, #23 Street 163, Phnom Penh", False),
            ("Exterior of Fixture Coffee, #22 Street 163 or #23 Street 163, Phnom Penh", False),
        ):
            with self.subTest(caption=caption):
                metadata["ImageDescription"]["value"] = caption
                self.assertEqual(bool(images._metadata(info, VENUE["name"], ("22", "163"))), matches)


class StorefrontUploadTests(SimpleTestCase):
    def test_one_or_three_approved_images_are_decoded_and_uploaded_as_jpeg(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("The optional catalog image decoder is unavailable.")
        from catalog.bot import CatalogChat
        from scout.telegram_transport import TelegramClient

        class Branch:
            pk = 1
            closed = False
            objects = Mock()

        original = BytesIO()
        Image.new("RGBA", (32, 24), "#e27741").save(original, format="PNG")
        for count in (1, 3):
            with (
                self.subTest(count=count),
                patch.object(images, "limited", return_value=False),
                patch.object(images, "PublicHTTPSConnection") as photo_http,
                patch("scout.telegram_transport.build_opener") as telegram_http,
            ):
                branch = Branch()
                branch.photo_refs = Mock()
                refs = [photo(n, credit=f"Author {n}") for n in range(1, count + 1)]
                query = branch.photo_refs.filter.return_value
                query.order_by.return_value = refs
                query.exists.return_value = True
                Branch.objects.filter.return_value.exists.return_value = True
                page = photo_http.return_value.getresponse.return_value.__enter__.return_value
                page.status = 200
                page.headers.get_content_type.return_value = "image/png"
                page.read.return_value = original.getvalue()
                client = TelegramClient("123456:" + "fixture_" * 4)
                result = {"message_id": 1} if count == 1 else [{"message_id": n + 1} for n in range(count)]
                post = telegram_http.return_value.open
                post.return_value = BytesIO(json.dumps({"ok": True, "result": result}).encode())

                def deliver(attachments):
                    if count == 1:
                        client.attach(41, "photo", *attachments[0], parse_mode="HTML")
                    else:
                        client.album(41, attachments)
                    return True

                self.assertEqual(CatalogChat._photos(VIEWER, VENUE, branch, deliver),
                                 {ref.source_url for ref in refs})
                request = post.call_args.args[0]
                self.assertTrue(request.full_url.endswith("/sendPhoto" if count == 1 else "/sendMediaGroup"))
                mime = ("Content-Type: " + request.get_header("Content-type") + "\r\n\r\n").encode() + request.data
                parts = BytesParser(policy=policy.default).parsebytes(mime).iter_parts()
                attachments = [part for part in parts if part.get_content_type() == "image/jpeg"]
                self.assertEqual(len(attachments), count)
                for index, image in enumerate(attachments, 1):
                    with Image.open(BytesIO(image.get_payload(decode=True))) as decoded:
                        self.assertEqual((decoded.format, decoded.mode, decoded.size), ("JPEG", "RGB", (32, 24)))
                    self.assertIn(f"Author {index}".encode(), request.data)


@patch.object(images, "limited", return_value=False)
@patch.object(images, "find_images")
@patch.object(images, "fetch_photo")
class TelegramMediaTests(SimpleTestCase):
    def test_commons_photo_without_catalog_models(self, fetch, find, limited):
        approved = photo(None)
        find.return_value = approved
        fetch.return_value = b"jpeg"
        self.assertEqual(images.result_photos(VIEWER, VENUE), [{
            "content": b"jpeg", "credit": "Fixture Author", "license": approved.license,
            "source_url": approved.source_url, "permission_url": approved.permission_url,
        }])
        find.assert_called_once_with("Fixture Coffee, 22 Street 163, Phnom Penh", "Fixture Coffee")
        fetch.assert_called_once_with(approved.image_url)

    def test_skips_unapproved_source_without_fetching(self, fetch, find, limited):
        find.return_value = photo(None)
        find.return_value.image_url = "https://lh3.googleusercontent.com/photo.jpg"
        self.assertEqual(images.result_photos(VIEWER, VENUE), [])
        fetch.assert_not_called()

    def test_curated_media_is_bounded_and_rechecked_after_fetching(self, fetch, find, limited):
        class Branch:
            pk = 1
            closed = False
            objects = Mock()

        branch = Branch()
        branch.photo_refs = Mock()
        rejected = photo(1, credit="")
        approved = [photo(number) for number in range(2, 6)]
        listing, check = Mock(), Mock()
        listing.order_by.return_value = [rejected, *approved]
        check.exists.side_effect = [True, False, True]
        branch.photo_refs.filter.side_effect = [listing, check, check, check]
        Branch.objects.filter.return_value.exists.return_value = True
        fetch.side_effect = [b"first", b"revoked", b"last"]
        self.assertEqual([item["content"] for item in images.result_photos(VIEWER, VENUE, branch)], [b"first", b"last"])
        self.assertEqual(fetch.call_count, 3)
        find.assert_not_called()
        self.assertEqual(branch.photo_refs.filter.call_args_list[-1].kwargs["permission_url"], approved[2].permission_url)

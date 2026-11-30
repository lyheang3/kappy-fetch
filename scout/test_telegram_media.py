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
            self.assertEqual(images.result_photos(VIEWER, VENUE), [])
            connection.assert_not_called()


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

from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth.models import AnonymousUser, User
from django.test import TestCase, override_settings
from django.utils import timezone

from server import RequestProblem
from .models import Access, Audit, Batch, Rate
from .research_service import limited, run_research


@override_settings(ALLOWED_HOSTS=["testserver"])
class ResearchServiceTests(TestCase):
    def setUp(self):
        self.member = User.objects.create_user("member@example.test")

    @patch("scout.research_service.research.research")
    def test_approval_and_enabled_account_are_checked_before_research(self, engine):
        for user in (AnonymousUser(), self.member):
            with self.assertRaises(RequestProblem) as failed:
                run_research(user, ["WILD Phnom Penh"])
            self.assertEqual(failed.exception.status, 403)

        access = Access.objects.create(user=self.member)
        for state, enabled in (("pending", True), ("deactivated", True), ("active", False)):
            with self.subTest(state=state, enabled=enabled):
                Access.objects.filter(pk=access.pk).update(state=state)
                User.objects.filter(pk=self.member.pk).update(is_active=enabled)
                with self.assertRaises(RequestProblem) as failed:
                    run_research(self.member, ["WILD Phnom Penh"])
                self.assertEqual(failed.exception.status, 403)
        engine.assert_not_called()
        self.assertFalse(Rate.objects.exists())
        self.assertFalse(Batch.objects.exists())

    @patch("scout.research_service.research.research")
    def test_revoked_during_lookup_does_not_return_or_save_the_result(self, engine):
        access = Access.objects.create(user=self.member, state="active")

        def lookup(*args):
            Access.objects.filter(pk=access.pk).update(generation=uuid4())
            return {"mode": "demo", "results": [{"input": "WILD Phnom Penh"}]}

        engine.side_effect = lookup
        with self.assertRaises(RequestProblem) as failure:
            run_research(self.member, ["WILD Phnom Penh"])
        self.assertEqual(failure.exception.status, 403)
        self.assertFalse(Batch.objects.exists())
        self.assertFalse(Audit.objects.filter(action="research").exists())

    @patch("scout.research_service.research.research")
    def test_web_and_worker_share_research_budget_and_owner_history(self, engine):
        access = Access.objects.create(user=self.member, state="active")
        self.client.force_login(self.member)
        session = self.client.session
        session["generation"] = str(access.generation)
        session.save()
        engine.return_value = {"mode": "live", "results": [{"input": "WILD Phnom Penh"}]}
        with patch("scout.research_service.timezone.now", return_value=timezone.now()):
            for _ in range(9):
                limited(f"research:{self.member.pk}", 10)
            self.assertEqual(run_research(self.member, ["WILD Phnom Penh"]), engine.return_value)
            response = self.client.post("/api/research", {"inputs": ["WILD Phnom Penh"]},
                                        content_type="application/json")
        self.assertEqual(response.status_code, 429)
        engine.assert_called_once_with(["WILD Phnom Penh"], "Phnom Penh")
        batch = Batch.objects.get(user=self.member)
        self.assertEqual((batch.mode, batch.count, batch.result), ("live", 1, None))
        self.assertTrue(Audit.objects.filter(actor=self.member, action="research", target=batch.pk).exists())

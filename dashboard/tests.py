from datetime import date, timedelta

from django.test import TestCase, Client
from django.urls import reverse

from accounts.models import User
from beneficiaries.models import Beneficiary
from assessments.models import DailyAssessment, RehabilitationIndex


def make_beneficiary(ref, status="active"):
    return Beneficiary.objects.create(
        ref_number=ref, full_name=f"مستفيد {ref}", gender="male",
        date_of_birth=date(1990, 1, 1), admission_date=date(2025, 1, 1),
        status=status,
    )


class DashboardContextTests(TestCase):
    """لوحة المؤشرات تُرسل السياق الصحيح لليوم وأمس."""

    def setUp(self):
        self.user = User.objects.create_user(
            username="su", password="pass", is_superuser=True, is_staff=True,
        )
        self.client = Client()
        self.client.force_login(self.user)
        self.today = date.today()
        self.yesterday = self.today - timedelta(days=1)

    def _make_assessment_with_index(self, ben, day, status):
        a = DailyAssessment.objects.create(beneficiary=ben, date=day, assessed_by=self.user)
        score = 70.0 if status == "progressing" else (45.0 if status == "stable" else 30.0)
        RehabilitationIndex.objects.create(
            assessment=a, total_score=score,
            medical_psychological_score=score,
            behavioral_score=score,
            skill_technical_score=score,
            social_spiritual_score=score,
            status=status,
        )
        return a

    # ─── #7: yesterday regression warning ────────────────────────────────────

    def test_regressing_today_in_context(self):
        ben = make_beneficiary("D01")
        self._make_assessment_with_index(ben, self.today, "regressing")
        resp = self.client.get(reverse("dashboard:home"))
        self.assertIn("regressing_today", resp.context)
        self.assertEqual(len(resp.context["regressing_today"]), 1)

    def test_regressing_yesterday_in_context(self):
        ben = make_beneficiary("D02")
        self._make_assessment_with_index(ben, self.yesterday, "regressing")
        resp = self.client.get(reverse("dashboard:home"))
        self.assertIn("regressing_yesterday", resp.context)
        self.assertEqual(len(resp.context["regressing_yesterday"]), 1)

    def test_today_regressing_does_not_appear_in_yesterday_context(self):
        ben = make_beneficiary("D03")
        self._make_assessment_with_index(ben, self.today, "regressing")
        resp = self.client.get(reverse("dashboard:home"))
        # Regressing today should not pollute yesterday list
        self.assertEqual(len(resp.context["regressing_yesterday"]), 0)

    def test_yesterday_progressing_not_in_regressing_yesterday(self):
        ben = make_beneficiary("D04")
        self._make_assessment_with_index(ben, self.yesterday, "progressing")
        resp = self.client.get(reverse("dashboard:home"))
        self.assertEqual(len(resp.context["regressing_yesterday"]), 0)

    # ─── #8: yesterday toggle data in context ────────────────────────────────

    def test_yesterday_counts_in_context(self):
        ben1 = make_beneficiary("D05")
        ben2 = make_beneficiary("D06")
        self._make_assessment_with_index(ben1, self.yesterday, "progressing")
        self._make_assessment_with_index(ben2, self.yesterday, "stable")
        resp = self.client.get(reverse("dashboard:home"))
        self.assertEqual(resp.context["progressing_y"], 1)
        self.assertEqual(resp.context["stable_y"], 1)
        self.assertEqual(resp.context["regressing_y"], 0)

    def test_yesterday_axis_averages_in_context(self):
        ben = make_beneficiary("D07")
        self._make_assessment_with_index(ben, self.yesterday, "progressing")
        resp = self.client.get(reverse("dashboard:home"))
        self.assertIn("axis_averages_y", resp.context)
        self.assertIn("medical", resp.context["axis_averages_y"])

    def test_today_counts_correct(self):
        ben1 = make_beneficiary("D08")
        ben2 = make_beneficiary("D09")
        self._make_assessment_with_index(ben1, self.today, "progressing")
        self._make_assessment_with_index(ben2, self.today, "regressing")
        resp = self.client.get(reverse("dashboard:home"))
        self.assertEqual(resp.context["progressing"], 1)
        self.assertEqual(resp.context["regressing"], 1)

    def test_avg_score_y_in_context(self):
        resp = self.client.get(reverse("dashboard:home"))
        self.assertIn("avg_score_y", resp.context)
        self.assertIsInstance(resp.context["avg_score_y"], float)

    def test_yesterday_label_in_context(self):
        resp = self.client.get(reverse("dashboard:home"))
        self.assertIn("yesterday", resp.context)
        self.assertEqual(resp.context["yesterday"], self.yesterday)

from datetime import date

from django.test import TestCase, Client
from django.urls import reverse

from accounts.models import User, Role, Permission
from beneficiaries.models import Beneficiary
from centers.models import Center, Activity, ActivityField, GeneralField
from assessments.models import (
    DailyAssessment, ActivityRecord, RehabilitationIndex,
)


def _grant(role, resource, actions):
    for action in actions:
        perm, _ = Permission.objects.get_or_create(resource=resource, action=action)
        role.permissions.add(perm)


def make_beneficiary(ref="B001", name="مستفيد تجريبي"):
    return Beneficiary.objects.create(
        ref_number=ref, full_name=name, gender="male",
        date_of_birth=date(1990, 1, 1), admission_date=date(2025, 1, 1),
        status="active",
    )


class AssessmentSaveTests(TestCase):
    """يغطي الباگ الذي كان يمنع حفظ التقييم + الحفظ والتحديث."""

    def setUp(self):
        self.role = Role.objects.create(name="مدخل")
        _grant(self.role, "assessments", ["view", "add", "edit", "delete"])
        self.user = User.objects.create_user(
            username="entry", password="pass12345", full_name="مدخل بيانات",
            is_superuser=True, is_staff=True, role=self.role,
        )
        self.client = Client()
        self.client.force_login(self.user)

        self.center = Center.objects.create(
            name="المركز الصحي", slug="health", axis="medical_psychological", weight=40,
        )
        self.activity = Activity.objects.create(center=self.center, name="جلسة علاجية", slug="therapy")
        self.field = ActivityField.objects.create(
            activity=self.activity, name="الالتزام", field_key="commitment",
            field_type="rating", max_score=5, is_required=False,
        )
        self.general = GeneralField.objects.create(
            name="الحضور", field_key="attendance", field_type="rating",
            max_score=5, is_required=False,
        )
        self.beneficiary = make_beneficiary()

    def test_create_saves_activity_record_and_index(self):
        url = reverse("assessments:create")
        resp = self.client.post(url, {
            "beneficiary": self.beneficiary.pk,
            "date": date.today().isoformat(),
            "notes": "ملاحظة",
            f"activity_{self.activity.pk}_commitment": "4",
            f"activity_{self.activity.pk}___g_attendance": "5",
            f"activity_{self.activity.pk}_notes": "حضر بانتظام",
        })
        self.assertEqual(resp.status_code, 302)

        assessment = DailyAssessment.objects.get(beneficiary=self.beneficiary, date=date.today())
        rec = ActivityRecord.objects.get(assessment=assessment, activity=self.activity)
        self.assertEqual(rec.data.get("commitment"), "4")
        self.assertEqual(rec.general_data.get("attendance"), "5")
        self.assertEqual(rec.notes, "حضر بانتظام")
        self.assertAlmostEqual(rec.score, 80.0)  # 4/5
        self.assertTrue(RehabilitationIndex.objects.filter(assessment=assessment).exists())

    def test_edit_updates_existing_record(self):
        assessment = DailyAssessment.objects.create(
            beneficiary=self.beneficiary, date=date.today(), assessed_by=self.user,
        )
        ActivityRecord.objects.create(
            assessment=assessment, activity=self.activity,
            data={"commitment": "2"}, score=40.0, recorded_by=self.user,
        )
        url = reverse("assessments:edit", args=[assessment.pk])
        resp = self.client.post(url, {
            "beneficiary": self.beneficiary.pk,
            "date": date.today().isoformat(),
            "notes": "",
            f"activity_{self.activity.pk}_commitment": "5",
        })
        self.assertEqual(resp.status_code, 302)
        rec = ActivityRecord.objects.get(assessment=assessment, activity=self.activity)
        self.assertEqual(rec.data.get("commitment"), "5")
        self.assertAlmostEqual(rec.score, 100.0)

    def test_edit_prunes_emptied_record(self):
        assessment = DailyAssessment.objects.create(
            beneficiary=self.beneficiary, date=date.today(), assessed_by=self.user,
        )
        ActivityRecord.objects.create(
            assessment=assessment, activity=self.activity,
            data={"commitment": "2"}, score=40.0, recorded_by=self.user,
        )
        url = reverse("assessments:edit", args=[assessment.pk])
        self.client.post(url, {
            "beneficiary": self.beneficiary.pk,
            "date": date.today().isoformat(),
            "notes": "",
            f"activity_{self.activity.pk}_commitment": "",
        })
        self.assertFalse(
            ActivityRecord.objects.filter(assessment=assessment, activity=self.activity).exists()
        )

    def test_form_renders_correct_field_names(self):
        """تأكيد إصلاح باگ |add: الذي كان يُنتج أسماء حقول فارغة."""
        url = reverse("assessments:create")
        resp = self.client.get(url)
        content = resp.content.decode()
        self.assertIn(f'activity_{self.activity.pk}_commitment', content)
        self.assertIn(f'activity_{self.activity.pk}___g_attendance', content)

    def test_duplicate_date_uses_aggregator(self):
        """تقييمان لنفس المستفيد واليوم يندمجان في مُجمِّع واحد."""
        url = reverse("assessments:create")
        for val in ("3", "5"):
            self.client.post(url, {
                "beneficiary": self.beneficiary.pk,
                "date": date.today().isoformat(),
                f"activity_{self.activity.pk}_commitment": val,
            })
        self.assertEqual(
            DailyAssessment.objects.filter(beneficiary=self.beneficiary, date=date.today()).count(), 1
        )


class RehabIndexCalcTests(TestCase):
    def setUp(self):
        self.med = Center.objects.create(name="صحي", slug="m", axis="medical_psychological", weight=40)
        self.skill = Center.objects.create(name="حرفي", slug="s", axis="skill_technical", weight=5)
        self.act_med = Activity.objects.create(center=self.med, name="ع1", slug="a1")
        self.act_skill = Activity.objects.create(center=self.skill, name="ع2", slug="a2")
        self.ben = make_beneficiary()

    def test_weighted_total(self):
        a = DailyAssessment.objects.create(beneficiary=self.ben, date=date.today())
        ActivityRecord.objects.create(assessment=a, activity=self.act_med, score=100, max_score=100)
        ActivityRecord.objects.create(assessment=a, activity=self.act_skill, score=50, max_score=100)
        idx = RehabilitationIndex.objects.create(assessment=a)
        idx.calculate()
        self.assertAlmostEqual(idx.medical_psychological_score, 100.0)
        self.assertAlmostEqual(idx.skill_technical_score, 50.0)
        # 100*.40 + 0*.20 + 50*.20 + 0*.20 = 50
        self.assertAlmostEqual(idx.total_score, 50.0)
        self.assertEqual(idx.status, "stable")

    def test_empty_assessment_scores_zero(self):
        a = DailyAssessment.objects.create(beneficiary=self.ben, date=date.today())
        idx = RehabilitationIndex.objects.create(assessment=a)
        idx.calculate()
        self.assertEqual(idx.total_score, 0.0)
        self.assertEqual(idx.status, "regressing")

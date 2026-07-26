import json
from datetime import date, timedelta

from django.test import TestCase, Client
from django.urls import reverse

from accounts.models import User, Role, Permission
from beneficiaries.models import Beneficiary
from centers.models import Center, Activity, ActivityField, Clinic, ClinicField, GeneralField
from assessments.models import (
    DailyAssessment, ActivityRecord, ClinicRecord, RehabilitationIndex, AssessmentAuditLog,
)


# ─── helpers ─────────────────────────────────────────────────────────────────

def _grant(role, resource, actions):
    for action in actions:
        perm, _ = Permission.objects.get_or_create(resource=resource, action=action)
        role.permissions.add(perm)


def make_beneficiary(ref="B001", name="مستفيد تجريبي", status="active"):
    return Beneficiary.objects.create(
        ref_number=ref, full_name=name, gender="male",
        date_of_birth=date(1990, 1, 1), admission_date=date(2025, 1, 1),
        status=status,
    )


def make_superuser(username="admin"):
    return User.objects.create_user(
        username=username, password="pass12345", full_name="مدير",
        is_superuser=True, is_staff=True,
    )


def make_staff_user(username="staff"):
    role = Role.objects.create(name=f"دور-{username}")
    _grant(role, "assessments", ["view", "add", "edit", "delete"])
    _grant(role, "beneficiaries", ["view", "add", "edit", "delete"])
    return User.objects.create_user(
        username=username, password="pass12345", full_name="موظف",
        is_superuser=False, role=role,
    )


# ─── existing tests (unchanged) ───────────────────────────────────────────────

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
            name="التفاعل", field_key="interaction", field_type="rating",
            max_score=5, is_required=False, counts_in_score=True,
        )
        self.beneficiary = make_beneficiary()
        # Enroll the beneficiary in the activity so the filter passes
        self.beneficiary.enrolled_activities.add(self.activity)

    def test_create_saves_activity_record_and_index(self):
        url = reverse("assessments:create")
        resp = self.client.post(url, {
            "beneficiary": self.beneficiary.pk,
            "date": date.today().isoformat(),
            "notes": "ملاحظة",
            f"activity_{self.activity.pk}_commitment": "4",
            f"activity_{self.activity.pk}___g_interaction": "5",
            f"activity_{self.activity.pk}_notes": "حضر بانتظام",
        })
        self.assertEqual(resp.status_code, 302)

        assessment = DailyAssessment.objects.get(beneficiary=self.beneficiary, date=date.today())
        rec = ActivityRecord.objects.get(assessment=assessment, activity=self.activity)
        self.assertEqual(rec.data.get("commitment"), "4")
        self.assertEqual(rec.general_data.get("interaction"), "5")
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
        url = reverse("assessments:create") + f"?beneficiary={self.beneficiary.pk}"
        resp = self.client.get(url)
        content = resp.content.decode()
        self.assertIn(f'activity_{self.activity.pk}_commitment', content)

    def test_duplicate_date_uses_aggregator(self):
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


# ─── #12: excused absence skipped in calculate() ─────────────────────────────

class ExcusedAbsenceCalcTests(TestCase):
    """غياب بعذر لا يُحسب في مؤشر التأهيل (لا يُعاقَب ولا يُكافأ)."""

    def setUp(self):
        self.center = Center.objects.create(
            name="مركز", slug="c", axis="medical_psychological", weight=40,
        )
        self.activity = Activity.objects.create(center=self.center, name="نشاط", slug="a")
        self.ben = make_beneficiary()

    def test_excused_absence_excluded_from_all_axes(self):
        a = DailyAssessment.objects.create(beneficiary=self.ben, date=date.today())
        # Record with 100% score but marked excused absent
        ActivityRecord.objects.create(
            assessment=a, activity=self.activity,
            score=100, max_score=100, behavioral_score=80,
            general_data={"attendance": "غياب بعذر"},
        )
        idx = RehabilitationIndex.objects.create(assessment=a)
        idx.calculate()
        # Excused absence is skipped — all axes stay at 0
        self.assertEqual(idx.medical_psychological_score, 0.0)
        self.assertEqual(idx.behavioral_score, 0.0)
        self.assertEqual(idx.total_score, 0.0)

    def test_normal_attendance_still_scores(self):
        a = DailyAssessment.objects.create(beneficiary=self.ben, date=date.today())
        ActivityRecord.objects.create(
            assessment=a, activity=self.activity,
            score=100, max_score=100, behavioral_score=0,
            general_data={"attendance": "حضر بانتظام"},
        )
        idx = RehabilitationIndex.objects.create(assessment=a)
        idx.calculate()
        self.assertAlmostEqual(idx.medical_psychological_score, 100.0)
        # behavioral stays 0 since behavioral_score=0

    def test_mixed_excused_and_normal_only_counts_normal(self):
        center2 = Center.objects.create(name="مركز2", slug="c2", axis="skill_technical", weight=20)
        act2 = Activity.objects.create(center=center2, name="نشاط2", slug="a2")
        a = DailyAssessment.objects.create(beneficiary=self.ben, date=date.today())
        # Excused absence in first activity
        ActivityRecord.objects.create(
            assessment=a, activity=self.activity,
            score=0, max_score=100, general_data={"attendance": "غياب بعذر"},
        )
        # Normal attendance in second activity
        ActivityRecord.objects.create(
            assessment=a, activity=act2,
            score=80, max_score=100,
        )
        idx = RehabilitationIndex.objects.create(assessment=a)
        idx.calculate()
        self.assertEqual(idx.medical_psychological_score, 0.0)  # excused skipped
        self.assertAlmostEqual(idx.skill_technical_score, 80.0)  # normal counted


# ─── #6: late attendance deduction from behavioral score ─────────────────────

class LateDeductionTests(TestCase):
    """خصم دقائق التأخير من الدرجة السلوكية فقط."""

    def setUp(self):
        self.role = Role.objects.create(name="مدخل2")
        _grant(self.role, "assessments", ["view", "add", "edit", "delete"])
        self.user = User.objects.create_user(
            username="entry2", password="pass12345", is_superuser=True, role=self.role,
        )
        self.client = Client()
        self.client.force_login(self.user)

        self.center = Center.objects.create(
            name="مركز التأهيل", slug="rehab", axis="behavioral", weight=20,
        )
        self.activity = Activity.objects.create(center=self.center, name="نشاط سلوكي", slug="beh")
        ActivityField.objects.create(
            activity=self.activity, name="الالتزام", field_key="commitment",
            field_type="rating", max_score=5, is_required=False,
        )
        # Attendance field (choice, doesn't count in score)
        self.att_field = GeneralField.objects.create(
            name="الحضور", field_key="attendance", field_type="choice",
            counts_in_score=False, is_required=False,
        )
        # Behavioral rating field (counts in score)
        self.mood_field = GeneralField.objects.create(
            name="المزاج", field_key="mood", field_type="rating",
            max_score=5, counts_in_score=True, is_required=False,
        )
        self.ben = make_beneficiary(ref="B100")
        self.ben.enrolled_activities.add(self.activity)

    def _post_assessment(self, attendance, late_minutes="", mood="5"):
        resp = self.client.post(reverse("assessments:create"), {
            "beneficiary": self.ben.pk,
            "date": date.today().isoformat(),
            f"activity_{self.activity.pk}_commitment": "4",
            f"activity_{self.activity.pk}___g_attendance": attendance,
            f"activity_{self.activity.pk}___g_late_minutes": late_minutes,
            f"activity_{self.activity.pk}___g_mood": mood,
        })
        return resp

    def test_no_late_no_deduction(self):
        self._post_assessment("حضر بانتظام")
        rec = ActivityRecord.objects.get(activity=self.activity)
        # behavioral_score = 5/5 * 100 = 100%
        self.assertAlmostEqual(rec.behavioral_score, 100.0)

    def test_late_1_to_15_deducts_10_percent(self):
        self._post_assessment("حضر متأخراً", late_minutes="10")
        rec = ActivityRecord.objects.get(activity=self.activity)
        # base = 100%, deduction = 10 → 90%
        self.assertAlmostEqual(rec.behavioral_score, 90.0)

    def test_late_16_to_30_deducts_20_percent(self):
        self._post_assessment("حضر متأخراً", late_minutes="20")
        rec = ActivityRecord.objects.get(activity=self.activity)
        self.assertAlmostEqual(rec.behavioral_score, 80.0)

    def test_late_over_30_deducts_30_percent(self):
        self._post_assessment("حضر متأخراً", late_minutes="45")
        rec = ActivityRecord.objects.get(activity=self.activity)
        self.assertAlmostEqual(rec.behavioral_score, 70.0)

    def test_late_deduction_does_not_go_below_zero(self):
        self._post_assessment("حضر متأخراً", late_minutes="45", mood="1")
        rec = ActivityRecord.objects.get(activity=self.activity)
        # 1/5*100 = 20%, deduction=30 → max(0, -10) = 0
        self.assertGreaterEqual(rec.behavioral_score, 0.0)

    def test_late_minutes_stored_in_general_data(self):
        self._post_assessment("حضر متأخراً", late_minutes="15")
        rec = ActivityRecord.objects.get(activity=self.activity)
        self.assertEqual(rec.general_data.get("late_minutes"), "15")


# ─── #13: unexcused absence clears activity data ─────────────────────────────

class UnexcusedAbsenceTests(TestCase):
    """غياب بدون عذر: لا تُحفظ بيانات النشاط ودرجته صفر."""

    def setUp(self):
        self.role = Role.objects.create(name="مدخل3")
        _grant(self.role, "assessments", ["view", "add", "edit", "delete"])
        self.user = User.objects.create_user(
            username="entry3", password="pass12345", is_superuser=True, role=self.role,
        )
        self.client = Client()
        self.client.force_login(self.user)

        self.center = Center.objects.create(name="مركزX", slug="cx", axis="skill_technical", weight=20)
        self.activity = Activity.objects.create(center=self.center, name="نشاطX", slug="ax")
        ActivityField.objects.create(
            activity=self.activity, name="أداء", field_key="performance",
            field_type="rating", max_score=5,
        )
        self.att_field = GeneralField.objects.create(
            name="الحضور", field_key="attendance", field_type="choice",
            counts_in_score=False,
        )
        self.ben = make_beneficiary(ref="B200")
        self.ben.enrolled_activities.add(self.activity)

    def test_unexcused_clears_activity_scores(self):
        self.client.post(reverse("assessments:create"), {
            "beneficiary": self.ben.pk,
            "date": date.today().isoformat(),
            f"activity_{self.activity.pk}_performance": "5",
            f"activity_{self.activity.pk}___g_attendance": "غياب بدون عذر",
        })
        rec = ActivityRecord.objects.get(activity=self.activity)
        self.assertEqual(rec.data, {})        # activity data cleared
        self.assertEqual(rec.score, 0.0)      # score is zero
        self.assertEqual(rec.behavioral_score, 0.0)

    def test_unexcused_attendance_stored_in_general_data(self):
        self.client.post(reverse("assessments:create"), {
            "beneficiary": self.ben.pk,
            "date": date.today().isoformat(),
            f"activity_{self.activity.pk}___g_attendance": "غياب بدون عذر",
        })
        rec = ActivityRecord.objects.get(activity=self.activity)
        self.assertEqual(rec.general_data.get("attendance"), "غياب بدون عذر")


# ─── ClinicField.is_inverse: "lower = better" medical fields score correctly ──

class ClinicIsInverseScoringTests(TestCase):
    """حقل عيادة بدون مجال طبيعي محدد: عكسي (أقل=أفضل) يجب أن يُعكس عند الحساب."""

    def setUp(self):
        self.role = Role.objects.create(name="مدخل-عيادة")
        _grant(self.role, "assessments", ["view", "add", "edit", "delete"])
        self.user = User.objects.create_user(
            username="clinic-entry", password="pass12345", is_superuser=True, role=self.role,
        )
        self.client = Client()
        self.client.force_login(self.user)

        self.center = Center.objects.create(name="مركز طبي", slug="med-center", axis="medical_psychological")
        self.clinic = Clinic.objects.create(center=self.center, name="عيادة الألم", slug="pain-clinic")
        self.field = ClinicField.objects.create(
            clinic=self.clinic, name="شدة الألم", field_key="pain",
            field_type="rating10", is_inverse=True,
        )
        self.ben = make_beneficiary(ref="C001")

    def _post(self, value):
        return self.client.post(reverse("assessments:create"), {
            "beneficiary": self.ben.pk,
            "date": date.today().isoformat(),
            f"clinic_{self.clinic.pk}_pain": value,
        })

    def test_low_value_scores_high_when_inverse(self):
        self._post("1")  # low pain = good outcome
        rec = ClinicRecord.objects.get(clinic=self.clinic)
        # (10 - 1) / 10 * 100 = 90%
        self.assertAlmostEqual(rec.score, 90.0)

    def test_high_value_scores_low_when_inverse(self):
        self._post("9")  # high pain = bad outcome
        rec = ClinicRecord.objects.get(clinic=self.clinic)
        # (10 - 9) / 10 * 100 = 10%
        self.assertAlmostEqual(rec.score, 10.0)

    def test_value_above_max_clamped_to_zero_not_negative(self):
        self.field.field_type = "rating"  # fmax=5.0 for this type
        self.field.save()
        self._post("12")  # far above scale — inverse contribution would go negative
        rec = ClinicRecord.objects.get(clinic=self.clinic)
        self.assertGreaterEqual(rec.score, 0.0)

    def test_normal_range_field_ignores_is_inverse(self):
        self.field.normal_min = 0
        self.field.normal_max = 3
        self.field.save()
        self._post("1")  # within range regardless of direction — should score full points
        rec = ClinicRecord.objects.get(clinic=self.clinic)
        self.assertAlmostEqual(rec.score, 100.0)


# ─── #1: enrolled activities filter ─────────────────────────────────────────

class EnrolledActivitiesFilterTests(TestCase):
    """التقييم يعرض الأنشطة المعتمدة للمستفيد فقط."""

    def setUp(self):
        self.user = make_superuser(username="su1")
        self.client = Client()
        self.client.force_login(self.user)

        self.center = Center.objects.create(name="مركزE", slug="ce", axis="skill_technical", weight=20)
        self.act1 = Activity.objects.create(center=self.center, name="نشاط1", slug="e1")
        self.act2 = Activity.objects.create(center=self.center, name="نشاط2", slug="e2")
        self.act3 = Activity.objects.create(center=self.center, name="نشاط3", slug="e3")

        self.ben = make_beneficiary(ref="B300")
        self.ben.enrolled_activities.add(self.act1, self.act2)  # not act3

    def test_form_shows_only_enrolled_activities(self):
        url = reverse("assessments:create") + f"?beneficiary={self.ben.pk}"
        resp = self.client.get(url)
        content = resp.content.decode()
        self.assertIn(f'activity_{self.act1.pk}_', content)
        self.assertIn(f'activity_{self.act2.pk}_', content)
        self.assertNotIn(f'activity_{self.act3.pk}_', content)

    def test_edit_form_filters_to_enrolled_activities(self):
        a = DailyAssessment.objects.create(beneficiary=self.ben, date=date.today(), assessed_by=self.user)
        url = reverse("assessments:edit", args=[a.pk])
        resp = self.client.get(url)
        content = resp.content.decode()
        self.assertIn(f'activity_{self.act1.pk}_', content)
        self.assertNotIn(f'activity_{self.act3.pk}_', content)

    def test_beneficiary_enrolled_endpoint(self):
        url = reverse("assessments:beneficiary_enrolled", args=[self.ben.pk])
        resp = self.client.get(url)
        self.assertEqual(resp.status_code, 200)
        data = json.loads(resp.content)
        enrolled = set(data["enrolled_ids"])
        self.assertIn(self.act1.pk, enrolled)
        self.assertIn(self.act2.pk, enrolled)
        self.assertNotIn(self.act3.pk, enrolled)


# ─── #9: check existing assessment endpoint ──────────────────────────────────

class CheckExistingAssessmentTests(TestCase):
    """تحقق من وجود تقييم للمستفيد في نفس اليوم."""

    def setUp(self):
        self.user = make_superuser(username="su2")
        self.client = Client()
        self.client.force_login(self.user)
        self.ben = make_beneficiary(ref="B400")
        self.today = date.today().isoformat()

    def test_returns_warning_when_assessment_exists(self):
        DailyAssessment.objects.create(beneficiary=self.ben, date=date.today(), assessed_by=self.user)
        url = reverse("assessments:check_existing")
        resp = self.client.get(url, {"beneficiary": self.ben.pk, "date": self.today})
        self.assertEqual(resp.status_code, 200)
        content = resp.content.decode()
        self.assertIn("يوجد تقييم", content)

    def test_returns_empty_when_no_assessment(self):
        url = reverse("assessments:check_existing")
        resp = self.client.get(url, {"beneficiary": self.ben.pk, "date": self.today})
        content = resp.content.decode().strip()
        self.assertNotIn("يوجد تقييم", content)

    def test_excludes_current_assessment_in_edit_mode(self):
        a = DailyAssessment.objects.create(beneficiary=self.ben, date=date.today(), assessed_by=self.user)
        url = reverse("assessments:check_existing")
        # Passing current=a.pk should NOT trigger warning
        resp = self.client.get(url, {"beneficiary": self.ben.pk, "date": self.today, "current": a.pk})
        content = resp.content.decode()
        self.assertNotIn("يوجد تقييم", content)


# ─── #10: discharged/suspended protection ────────────────────────────────────

class DischargedProtectionTests(TestCase):
    """المستخدم العادي لا يستطيع إنشاء/تعديل/حذف تقييم لمستفيد خرج أو معلّق."""

    def setUp(self):
        self.staff = make_staff_user("staff10")
        self.client = Client()
        self.client.force_login(self.staff)

        self.center = Center.objects.create(name="مركزP", slug="cp", axis="social_spiritual", weight=20)
        self.activity = Activity.objects.create(center=self.center, name="نشاطP", slug="ap")
        self.staff.assigned_activities.add(self.activity)

        self.discharged = make_beneficiary(ref="B500", status="discharged")
        self.suspended = make_beneficiary(ref="B501", status="suspended")
        self.active = make_beneficiary(ref="B502", status="active")
        self.active.enrolled_activities.add(self.activity)

    def test_cannot_create_assessment_for_discharged(self):
        resp = self.client.post(reverse("assessments:create"), {
            "beneficiary": self.discharged.pk,
            "date": date.today().isoformat(),
        })
        # Form queryset excludes non-active → form invalid → 200 with errors
        # OR explicit check redirects → 302. Either way, no assessment created.
        self.assertIn(resp.status_code, [200, 302])
        self.assertFalse(DailyAssessment.objects.filter(beneficiary=self.discharged).exists())

    def test_cannot_create_assessment_for_suspended(self):
        resp = self.client.post(reverse("assessments:create"), {
            "beneficiary": self.suspended.pk,
            "date": date.today().isoformat(),
        })
        self.assertIn(resp.status_code, [200, 302])
        self.assertFalse(DailyAssessment.objects.filter(beneficiary=self.suspended).exists())

    def test_cannot_edit_assessment_for_discharged(self):
        # Create assessment as superuser first
        su = make_superuser("su_p")
        a = DailyAssessment.objects.create(beneficiary=self.discharged, date=date.today(), assessed_by=su)
        resp = self.client.get(reverse("assessments:edit", args=[a.pk]))
        # Should redirect away
        self.assertEqual(resp.status_code, 302)

    def test_cannot_delete_assessment_for_discharged(self):
        su = make_superuser("su_p2")
        a = DailyAssessment.objects.create(beneficiary=self.discharged, date=date.today(), assessed_by=su)
        resp = self.client.post(reverse("assessments:delete", args=[a.pk]))
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(DailyAssessment.objects.filter(pk=a.pk).exists())

    def test_superuser_can_create_for_discharged(self):
        su = make_superuser("su_p3")
        client2 = Client()
        client2.force_login(su)
        resp = client2.post(reverse("assessments:create"), {
            "beneficiary": self.discharged.pk,
            "date": date.today().isoformat(),
        })
        # Superuser bypasses protection — form may redirect after validation
        # We just check no error 403/500
        self.assertIn(resp.status_code, [200, 302])

    def test_active_beneficiary_is_not_blocked(self):
        resp = self.client.post(reverse("assessments:create"), {
            "beneficiary": self.active.pk,
            "date": date.today().isoformat(),
        })
        self.assertEqual(resp.status_code, 302)


# ─── #11: audit log before/after ─────────────────────────────────────────────

class AuditLogBeforeAfterTests(TestCase):
    """سجل التدقيق يخزن القيم قبل وبعد التعديل."""

    def setUp(self):
        self.user = make_superuser("su3")
        self.client = Client()
        self.client.force_login(self.user)

        self.center = Center.objects.create(name="مركزA", slug="ca", axis="medical_psychological", weight=40)
        self.activity = Activity.objects.create(center=self.center, name="نشاطA", slug="aa")
        ActivityField.objects.create(
            activity=self.activity, name="أداء", field_key="perf",
            field_type="rating", max_score=5,
        )
        self.ben = make_beneficiary(ref="B600")
        self.ben.enrolled_activities.add(self.activity)

    def test_edit_stores_before_after_in_audit_log(self):
        a = DailyAssessment.objects.create(beneficiary=self.ben, date=date.today(), assessed_by=self.user)
        ActivityRecord.objects.create(
            assessment=a, activity=self.activity, score=60, max_score=100,
        )
        idx = RehabilitationIndex.objects.create(assessment=a)
        idx.calculate()

        self.client.post(reverse("assessments:edit", args=[a.pk]), {
            "beneficiary": self.ben.pk,
            "date": date.today().isoformat(),
            f"activity_{self.activity.pk}_perf": "5",
        })

        log = AssessmentAuditLog.objects.filter(action="edited").first()
        self.assertIsNotNone(log)
        detail = json.loads(log.detail)
        self.assertIn("before", detail)
        self.assertIn("after", detail)
        self.assertIn("total", detail["before"])
        self.assertIn("total", detail["after"])

    def test_audit_log_view_parses_before_after(self):
        # Create a structured log entry
        a = DailyAssessment.objects.create(beneficiary=self.ben, date=date.today(), assessed_by=self.user)
        detail = json.dumps({"before": {"total": 50.0, "medical": 60.0, "behavioral": 40.0, "skill": 0.0, "social": 0.0},
                             "after": {"total": 70.0, "medical": 80.0, "behavioral": 60.0, "skill": 0.0, "social": 0.0}},
                            ensure_ascii=False)
        AssessmentAuditLog.objects.create(
            assessment=a, beneficiary_name=self.ben.full_name,
            assessment_date=date.today(), action="edited",
            performed_by=self.user, detail=detail,
        )
        resp = self.client.get(reverse("assessments:audit_log"))
        self.assertEqual(resp.status_code, 200)
        content = resp.content.decode()
        # Locale may render 70.0 as "70,0" or "70.0" depending on system locale
        self.assertTrue("70,0%" in content or "70.0%" in content, "after total not found in audit log")
        self.assertTrue("50,0%" in content or "50.0%" in content, "before total not found in audit log")


# ─── RehabilitationIndex calculation tests ────────────────────────────────────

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

    def test_behavioral_score_from_activity_record(self):
        a = DailyAssessment.objects.create(beneficiary=self.ben, date=date.today())
        ActivityRecord.objects.create(
            assessment=a, activity=self.act_med, score=0, max_score=100,
            behavioral_score=80.0,
        )
        idx = RehabilitationIndex.objects.create(assessment=a)
        idx.calculate()
        self.assertAlmostEqual(idx.behavioral_score, 80.0)


# ─── Center.weight wired into calculate() — same-axis centers combined by weight ──

class CenterWeightCalcTests(TestCase):
    def setUp(self):
        self.ben = make_beneficiary(ref="W001")

    def test_two_centers_same_axis_combined_by_weight(self):
        center_a = Center.objects.create(name="مركز أ", slug="wa", axis="skill_technical", weight=80)
        center_b = Center.objects.create(name="مركز ب", slug="wb", axis="skill_technical", weight=20)
        act_a = Activity.objects.create(center=center_a, name="نشاط أ", slug="wa1")
        act_b = Activity.objects.create(center=center_b, name="نشاط ب", slug="wb1")

        a = DailyAssessment.objects.create(beneficiary=self.ben, date=date.today())
        ActivityRecord.objects.create(assessment=a, activity=act_a, score=100, max_score=100)
        ActivityRecord.objects.create(assessment=a, activity=act_b, score=0, max_score=100)
        idx = RehabilitationIndex.objects.create(assessment=a)
        idx.calculate()
        # (100*80 + 0*20) / (80+20) = 80.0 — not the flat average (50.0)
        self.assertAlmostEqual(idx.skill_technical_score, 80.0)

    def test_two_centers_same_axis_zero_weight_falls_back_to_equal_average(self):
        center_a = Center.objects.create(name="مركز ج", slug="wc", axis="skill_technical", weight=0)
        center_b = Center.objects.create(name="مركز د", slug="wd", axis="skill_technical", weight=0)
        act_a = Activity.objects.create(center=center_a, name="نشاط ج", slug="wc1")
        act_b = Activity.objects.create(center=center_b, name="نشاط د", slug="wd1")

        a = DailyAssessment.objects.create(beneficiary=self.ben, date=date.today())
        ActivityRecord.objects.create(assessment=a, activity=act_a, score=100, max_score=100)
        ActivityRecord.objects.create(assessment=a, activity=act_b, score=0, max_score=100)
        idx = RehabilitationIndex.objects.create(assessment=a)
        idx.calculate()
        # Both weights unset (0) — falls back to a plain average of center averages
        self.assertAlmostEqual(idx.skill_technical_score, 50.0)

    def test_behavioral_axis_blends_dedicated_center_and_general_conduct(self):
        beh_center = Center.objects.create(name="مركز سلوكي", slug="beh-w", axis="behavioral", weight=50)
        other_center = Center.objects.create(name="مركز آخر", slug="other-w", axis="skill_technical", weight=50)
        beh_activity = Activity.objects.create(center=beh_center, name="نشاط سلوكي", slug="beh-act")
        other_activity = Activity.objects.create(center=other_center, name="نشاط آخر", slug="other-act")

        a = DailyAssessment.objects.create(beneficiary=self.ben, date=date.today())
        # Dedicated behavioral-axis activity — its own percentage contributes to the axis.
        ActivityRecord.objects.create(assessment=a, activity=beh_activity, score=100, max_score=100)
        # A different activity's per-session general conduct score (attendance/mood/...).
        ActivityRecord.objects.create(
            assessment=a, activity=other_activity, score=0, max_score=100, behavioral_score=60.0,
        )
        idx = RehabilitationIndex.objects.create(assessment=a)
        idx.calculate()
        # (100 [dedicated center] + 60 [general conduct]) / 2 = 80.0
        self.assertAlmostEqual(idx.behavioral_score, 80.0)

from datetime import date

from django.test import TestCase, Client
from django.urls import reverse

from accounts.models import User, Role, Permission
from beneficiaries.models import Beneficiary, AdmissionEpisode
from beneficiaries.forms import ReadmissionForm
from assessments.models import DailyAssessment, RehabilitationIndex


def _grant(role, resource, actions):
    for action in actions:
        perm, _ = Permission.objects.get_or_create(resource=resource, action=action)
        role.permissions.add(perm)


def make_beneficiary(ref="B001", status="active"):
    return Beneficiary.objects.create(
        ref_number=ref, full_name="اسم تجريبي", gender="male",
        date_of_birth=date(1990, 1, 1), admission_date=date(2025, 1, 1),
        status=status,
    )


def make_staff():
    role = Role.objects.create(name="موظف")
    _grant(role, "beneficiaries", ["view", "add", "edit", "delete"])
    return User.objects.create_user(username="staff", password="pass", is_superuser=False, role=role)


def make_superuser():
    return User.objects.create_user(username="su", password="pass", is_superuser=True, is_staff=True)


# ─── #10: discharged/suspended protection for beneficiaries ──────────────────

class BeneficiaryDischargedProtectionTests(TestCase):
    """المستخدم العادي لا يستطيع تعديل أو حذف مستفيد خرج أو معلّق."""

    def setUp(self):
        self.staff = make_staff()
        self.client = Client()
        self.client.force_login(self.staff)
        self.discharged = make_beneficiary(ref="D001", status="discharged")
        self.suspended = make_beneficiary(ref="S001", status="suspended")
        self.active = make_beneficiary(ref="A001", status="active")

    def test_staff_cannot_edit_discharged(self):
        resp = self.client.get(reverse("beneficiaries:edit", args=[self.discharged.pk]))
        self.assertEqual(resp.status_code, 302)  # redirect away

    def test_staff_cannot_edit_suspended(self):
        resp = self.client.get(reverse("beneficiaries:edit", args=[self.suspended.pk]))
        self.assertEqual(resp.status_code, 302)

    def test_staff_cannot_delete_discharged(self):
        resp = self.client.post(reverse("beneficiaries:delete", args=[self.discharged.pk]))
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(Beneficiary.objects.filter(pk=self.discharged.pk).exists())

    def test_staff_cannot_delete_suspended(self):
        resp = self.client.post(reverse("beneficiaries:delete", args=[self.suspended.pk]))
        self.assertTrue(Beneficiary.objects.filter(pk=self.suspended.pk).exists())

    def test_staff_can_edit_active(self):
        resp = self.client.get(reverse("beneficiaries:edit", args=[self.active.pk]))
        self.assertEqual(resp.status_code, 200)

    def test_superuser_can_edit_discharged(self):
        su = make_superuser()
        client2 = Client()
        client2.force_login(su)
        resp = client2.get(reverse("beneficiaries:edit", args=[self.discharged.pk]))
        self.assertEqual(resp.status_code, 200)

    def test_superuser_can_delete_discharged(self):
        su = make_superuser()
        client2 = Client()
        client2.force_login(su)
        resp = client2.post(reverse("beneficiaries:delete", args=[self.discharged.pk]))
        self.assertEqual(resp.status_code, 302)
        self.assertFalse(Beneficiary.objects.filter(pk=self.discharged.pk).exists())


def _edit_post_data(b, **overrides):
    """Full BeneficiaryForm POST payload seeded from `b`'s current field
    values, with `overrides` applied on top."""
    data = {
        "ref_number": b.ref_number, "full_name": b.full_name, "gender": b.gender,
        "date_of_birth": b.date_of_birth.isoformat(), "national_id": b.national_id,
        "phone": b.phone, "emergency_contact": b.emergency_contact,
        "emergency_phone": b.emergency_phone or "0555", "address": b.address,
        "admission_date": b.admission_date.isoformat(),
        "admission_type": b.admission_type, "beneficiary_type": b.beneficiary_type,
        "expected_discharge_date": b.expected_discharge_date.isoformat() if b.expected_discharge_date else "",
        "actual_discharge_date": b.actual_discharge_date.isoformat() if b.actual_discharge_date else "",
        "status": b.status,
        "admission_reason": b.admission_reason, "medical_history": b.medical_history,
        "notes": b.notes,
    }
    data.update(overrides)
    return data


# ─── Admission episodes / re-admission handling ───────────────────────────

class AdmissionEpisodeArchivingTests(TestCase):
    """تحويل الحالة إلى خرج/محوّل عبر نموذج التعديل ينشئ دورة دخول مؤرشفة."""

    def setUp(self):
        self.staff = make_staff()
        self.client = Client()
        self.client.force_login(self.staff)
        self.b = make_beneficiary(ref="E001", status="active")

    def test_discharge_creates_episode(self):
        data = _edit_post_data(self.b, status="discharged", actual_discharge_date="2025-06-01")
        resp = self.client.post(reverse("beneficiaries:edit", args=[self.b.pk]), data)
        self.assertEqual(resp.status_code, 302)
        episode = AdmissionEpisode.objects.get(beneficiary=self.b)
        self.assertEqual(episode.admission_date, date(2025, 1, 1))
        self.assertEqual(episode.actual_discharge_date, date(2025, 6, 1))
        self.assertEqual(episode.status_at_close, "discharged")
        self.assertEqual(episode.closed_by, self.staff)

    def test_transfer_creates_episode(self):
        data = _edit_post_data(self.b, status="transferred", actual_discharge_date="2025-06-01")
        self.client.post(reverse("beneficiaries:edit", args=[self.b.pk]), data)
        self.assertTrue(AdmissionEpisode.objects.filter(beneficiary=self.b, status_at_close="transferred").exists())

    def test_non_closing_transition_creates_no_episode(self):
        data = _edit_post_data(self.b, status="suspended")
        resp = self.client.post(reverse("beneficiaries:edit", args=[self.b.pk]), data)
        self.assertEqual(resp.status_code, 302)
        self.assertFalse(AdmissionEpisode.objects.filter(beneficiary=self.b).exists())

    def test_transferred_to_active_shows_warning_not_error(self):
        self.b.status = "transferred"
        self.b.actual_discharge_date = date(2025, 3, 1)
        self.b.save()
        data = _edit_post_data(self.b, status="active", actual_discharge_date="")
        resp = self.client.post(reverse("beneficiaries:edit", args=[self.b.pk]), data, follow=True)
        self.assertEqual(resp.status_code, 200)
        msgs = [str(m) for m in resp.context["messages"]]
        self.assertTrue(any("محوّلاً" in m for m in msgs))
        self.b.refresh_from_db()
        self.assertEqual(self.b.status, "active")


class ReadmissionTests(TestCase):
    """إعادة قبول مستفيد خرج سابقاً كدخول جديد، مع منع تداخل نطاقات التواريخ."""

    def setUp(self):
        self.staff = make_staff()
        self.client = Client()
        self.client.force_login(self.staff)
        self.b = make_beneficiary(ref="R001", status="discharged")
        self.b.actual_discharge_date = date(2025, 6, 1)
        self.b.save()
        self.episode = AdmissionEpisode.objects.create(
            beneficiary=self.b, admission_date=date(2025, 1, 1),
            admission_type="inpatient", actual_discharge_date=date(2025, 6, 1),
            status_at_close="discharged", closed_by=self.staff,
        )

    def test_readmit_date_before_last_discharge_rejected(self):
        form = ReadmissionForm(
            data={"admission_date": "2025-05-01", "admission_type": "inpatient"},
            beneficiary=self.b,
        )
        self.assertFalse(form.is_valid())
        self.assertIn("admission_date", form.errors)

    def test_readmit_date_equal_to_last_discharge_rejected(self):
        form = ReadmissionForm(
            data={"admission_date": "2025-06-01", "admission_type": "inpatient"},
            beneficiary=self.b,
        )
        self.assertFalse(form.is_valid())

    def test_readmit_success_resets_fields(self):
        self.b.is_extended = True
        self.b.extension_until = date(2025, 5, 1)
        self.b.save()
        resp = self.client.post(reverse("beneficiaries:readmit", args=[self.b.pk]), {
            "admission_date": "2025-07-01", "admission_type": "outpatient",
        })
        self.assertEqual(resp.status_code, 302)
        self.b.refresh_from_db()
        self.assertEqual(self.b.status, "active")
        self.assertEqual(self.b.admission_date, date(2025, 7, 1))
        self.assertEqual(self.b.admission_type, "outpatient")
        self.assertIsNone(self.b.actual_discharge_date)
        self.assertFalse(self.b.is_extended)
        self.assertIsNone(self.b.extension_until)

    def test_cannot_readmit_active_beneficiary(self):
        active = make_beneficiary(ref="R002", status="active")
        resp = self.client.get(reverse("beneficiaries:readmit", args=[active.pk]))
        self.assertEqual(resp.status_code, 302)


class EpisodeAssessmentSeparationTests(TestCase):
    """تقييمات كل دورة دخول تُعزل عن غيرها بحسب نطاق التاريخ فقط."""

    def setUp(self):
        self.staff = make_staff()
        self.b = make_beneficiary(ref="SEP001", status="active")
        self.b.admission_date = date(2025, 7, 1)
        self.b.save()
        self.episode = AdmissionEpisode.objects.create(
            beneficiary=self.b, admission_date=date(2025, 1, 1),
            admission_type="inpatient", actual_discharge_date=date(2025, 6, 1),
            status_at_close="discharged", closed_by=self.staff,
        )
        # assessment inside the old (archived) episode's date range
        self.old_assessment = DailyAssessment.objects.create(beneficiary=self.b, date=date(2025, 3, 1))
        RehabilitationIndex.objects.create(assessment=self.old_assessment, total_score=50)
        # assessment inside the current admission
        self.new_assessment = DailyAssessment.objects.create(beneficiary=self.b, date=date(2025, 7, 15))
        RehabilitationIndex.objects.create(assessment=self.new_assessment, total_score=80)

    def test_episode_assessments_only_include_its_own_range(self):
        episode_assessments = list(self.episode.assessments)
        self.assertEqual(episode_assessments, [self.old_assessment])
        self.assertEqual(self.episode.avg_score, 50.0)

    def test_current_admission_assessments_excludes_archived_episode(self):
        current = self.b.daily_assessments.filter(date__gte=self.b.admission_date)
        self.assertEqual(list(current), [self.new_assessment])

    def test_beneficiary_detail_view_scopes_to_current_admission(self):
        self.client = Client()
        self.client.force_login(self.staff)
        resp = self.client.get(reverse("beneficiaries:detail", args=[self.b.pk]))
        self.assertEqual(resp.status_code, 200)
        assessments = list(resp.context["assessments"])
        self.assertEqual(assessments, [self.new_assessment])

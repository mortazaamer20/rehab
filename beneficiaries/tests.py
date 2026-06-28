from datetime import date

from django.test import TestCase, Client
from django.urls import reverse

from accounts.models import User, Role, Permission
from beneficiaries.models import Beneficiary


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

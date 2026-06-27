from django.test import TestCase

from accounts.models import User, Role, Permission
from centers.models import Center, Activity, Clinic


class PermissionTests(TestCase):
    def setUp(self):
        self.role = Role.objects.create(name="مدرّب")
        view, _ = Permission.objects.get_or_create(resource="assessments", action="view")
        self.role.permissions.add(view)
        self.user = User.objects.create_user(username="t", password="x", role=self.role)

    def test_role_grants_permission(self):
        self.assertTrue(self.user.has_resource_perm("assessments", "view"))

    def test_role_denies_unlisted_permission(self):
        self.assertFalse(self.user.has_resource_perm("assessments", "delete"))

    def test_superuser_has_all_permissions(self):
        su = User.objects.create_user(username="su", password="x", is_superuser=True)
        self.assertTrue(su.has_resource_perm("anything", "delete"))

    def test_no_role_denies(self):
        u = User.objects.create_user(username="norole", password="x")
        self.assertFalse(u.has_resource_perm("assessments", "view"))


class HierarchicalAccessTests(TestCase):
    """عزل البيانات الهرمي: نشاط / مركز / مدير عام."""

    def setUp(self):
        self.c1 = Center.objects.create(name="مركز أ", slug="c1", weight=5)
        self.c2 = Center.objects.create(name="مركز ب", slug="c2", weight=5)
        self.a1 = Activity.objects.create(center=self.c1, name="نشاط 1", slug="a1")
        self.a2 = Activity.objects.create(center=self.c1, name="نشاط 2", slug="a2")
        self.a3 = Activity.objects.create(center=self.c2, name="نشاط 3", slug="a3")
        self.clinic1 = Clinic.objects.create(center=self.c1, name="عيادة", slug="cl1")

    def test_activity_supervisor_sees_only_assigned_activity(self):
        u = User.objects.create_user(username="act", password="x")
        u.assigned_activities.add(self.a1)
        acts = set(u.get_accessible_activities())
        self.assertEqual(acts, {self.a1})
        # مسؤول النشاط المحدد لا يصل للعيادات
        self.assertEqual(list(u.get_accessible_clinics()), [])

    def test_center_supervisor_sees_all_center_activities(self):
        u = User.objects.create_user(username="ctr", password="x")
        u.assigned_centers.add(self.c1)
        acts = set(u.get_accessible_activities())
        self.assertEqual(acts, {self.a1, self.a2})
        self.assertNotIn(self.a3, acts)
        self.assertIn(self.clinic1, set(u.get_accessible_clinics()))

    def test_superuser_sees_everything(self):
        su = User.objects.create_user(username="su", password="x", is_superuser=True)
        self.assertEqual(set(su.get_accessible_activities()), {self.a1, self.a2, self.a3})
        self.assertIn(self.clinic1, set(su.get_accessible_clinics()))

    def test_unassigned_user_sees_nothing(self):
        u = User.objects.create_user(username="none", password="x")
        self.assertEqual(list(u.get_accessible_activities()), [])
        self.assertEqual(list(u.get_accessible_clinics()), [])

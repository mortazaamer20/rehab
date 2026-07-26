import sqlite3
import tempfile
from datetime import date
from pathlib import Path

from django.test import SimpleTestCase, TestCase, Client, override_settings
from django.urls import reverse

from rehab_center import backup
from accounts.models import User
from beneficiaries.models import Beneficiary
from centers.models import Center, Activity, Clinic
from assessments.models import DailyAssessment, ActivityRecord, ClinicRecord


def _make_sqlite(path: Path):
    """ينشئ ملف SQLite صالحاً بجدول بسيط."""
    conn = sqlite3.connect(str(path))
    conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, v TEXT)")
    conn.execute("INSERT INTO t (v) VALUES ('hello')")
    conn.commit()
    conn.close()


class BackupTests(SimpleTestCase):
    """تعمل على قاعدة بيانات مؤقتة مستقلة (لا تلمس قاعدة بيانات الاختبار)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.backup_dir = self.root / "backups"
        self.db_path = self.root / "app.sqlite3"
        _make_sqlite(self.db_path)

    def _override(self, keep=14):
        return override_settings(
            BACKUP_DIR=self.backup_dir,
            BACKUP_KEEP=keep,
            DATABASES={"default": {
                "ENGINE": "django.db.backends.sqlite3",
                "NAME": self.db_path,
            }},
        )

    def test_create_backup_produces_file(self):
        with self._override():
            dest = backup.create_backup()
            self.assertTrue(dest.exists())
            self.assertTrue(dest.name.startswith("db_"))
            self.assertEqual(len(backup.list_backups()), 1)

    def test_prune_keeps_only_n_recent(self):
        with self._override(keep=3):
            self.backup_dir.mkdir(parents=True, exist_ok=True)
            for i in range(5):
                (self.backup_dir / f"db_2025010{i}_000000.sqlite3").write_text("x")
            removed = backup.prune_old_backups()
            self.assertEqual(removed, 2)
            self.assertEqual(len(backup.list_backups()), 3)

    def test_restore_creates_safety_backup_and_restores_data(self):
        with self._override():
            src = backup.create_backup()
            # عدّل القاعدة الحالية ثم استعِد النسخة
            conn = sqlite3.connect(str(self.db_path))
            conn.execute("UPDATE t SET v='changed'")
            conn.commit()
            conn.close()

            backup.restore_backup(src)

            conn = sqlite3.connect(str(self.db_path))
            val = conn.execute("SELECT v FROM t").fetchone()[0]
            conn.close()
            self.assertEqual(val, "hello")  # عادت للقيمة الأصلية
            # نسخة الأمان قبل الاستعادة + الأصلية
            self.assertGreaterEqual(len(backup.list_backups()), 2)

    def test_restore_missing_file_raises(self):
        with self._override():
            with self.assertRaises(FileNotFoundError):
                backup.restore_backup(self.backup_dir / "nope.sqlite3")


class DeleteBlockedWithHistoricalRecordsTests(TestCase):
    """حذف مركز/نشاط/عيادة يُمنع إذا كانت له سجلات تقييم تاريخية — يُستخدم التعطيل بدلاً من ذلك."""

    def setUp(self):
        self.user = User.objects.create_user(
            username="admin-d", password="pass12345", full_name="مدير",
            is_superuser=True, is_staff=True,
        )
        self.client = Client()
        self.client.force_login(self.user)

        self.center = Center.objects.create(name="مركز الحذف", slug="del-center", axis="skill_technical")
        self.activity = Activity.objects.create(center=self.center, name="نشاط الحذف", slug="del-activity")
        self.clinic = Clinic.objects.create(center=self.center, name="عيادة الحذف", slug="del-clinic")
        self.ben = Beneficiary.objects.create(
            ref_number="DEL001", full_name="مستفيد", gender="male",
            date_of_birth=date(1990, 1, 1), admission_date=date(2025, 1, 1),
        )

    def _add_activity_record(self):
        a = DailyAssessment.objects.create(beneficiary=self.ben, date=date.today())
        ActivityRecord.objects.create(assessment=a, activity=self.activity, score=80, max_score=100)

    def _add_clinic_record(self):
        a = DailyAssessment.objects.create(beneficiary=self.ben, date=date.today())
        ClinicRecord.objects.create(assessment=a, clinic=self.clinic, score=80, max_score=100)

    def test_center_delete_blocked_by_activity_records(self):
        self._add_activity_record()
        self.client.post(reverse("centers:center_delete", args=[self.center.pk]))
        self.assertTrue(Center.objects.filter(pk=self.center.pk).exists())

    def test_center_delete_blocked_by_clinic_records(self):
        self._add_clinic_record()
        self.client.post(reverse("centers:center_delete", args=[self.center.pk]))
        self.assertTrue(Center.objects.filter(pk=self.center.pk).exists())

    def test_center_delete_succeeds_without_records(self):
        self.client.post(reverse("centers:center_delete", args=[self.center.pk]))
        self.assertFalse(Center.objects.filter(pk=self.center.pk).exists())

    def test_activity_delete_blocked_with_records(self):
        self._add_activity_record()
        self.client.post(reverse("centers:activity_delete", args=[self.activity.pk]))
        self.assertTrue(Activity.objects.filter(pk=self.activity.pk).exists())

    def test_activity_delete_succeeds_without_records(self):
        self.client.post(reverse("centers:activity_delete", args=[self.activity.pk]))
        self.assertFalse(Activity.objects.filter(pk=self.activity.pk).exists())

    def test_clinic_delete_blocked_with_records(self):
        self._add_clinic_record()
        self.client.post(reverse("centers:clinic_delete", args=[self.clinic.pk]))
        self.assertTrue(Clinic.objects.filter(pk=self.clinic.pk).exists())

    def test_clinic_delete_succeeds_without_records(self):
        self.client.post(reverse("centers:clinic_delete", args=[self.clinic.pk]))
        self.assertFalse(Clinic.objects.filter(pk=self.clinic.pk).exists())

    def test_confirm_delete_page_shows_block_message_on_get(self):
        self._add_activity_record()
        resp = self.client.get(reverse("centers:center_delete", args=[self.center.pk]))
        self.assertContains(resp, "لا يمكن حذف")

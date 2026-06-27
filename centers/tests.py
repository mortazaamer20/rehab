import sqlite3
import tempfile
from pathlib import Path

from django.test import SimpleTestCase, override_settings

from rehab_center import backup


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

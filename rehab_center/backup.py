"""أدوات النسخ الاحتياطي لقاعدة بيانات SQLite.

تستخدم واجهة النسخ الاحتياطي المدمجة في SQLite (sqlite3 backup API) التي
تنتج نسخة سليمة ومتسقة حتى أثناء الكتابة — أأمن من نسخ الملف يدوياً،
خصوصاً مع وضع WAL.
"""
import logging
import sqlite3
from datetime import datetime
from pathlib import Path

from django.conf import settings

logger = logging.getLogger("rehab")


def _db_path() -> Path:
    return Path(settings.DATABASES["default"]["NAME"])


def create_backup() -> Path:
    """ينشئ نسخة احتياطية مختومة بالتاريخ والوقت، ويعيد مسارها."""
    backup_dir = Path(settings.BACKUP_DIR)
    backup_dir.mkdir(parents=True, exist_ok=True)

    # دقة بالميلي ثانية لتفادي تصادم الأسماء عند نسختين بنفس الثانية
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    dest = backup_dir / f"db_{timestamp}.sqlite3"

    src_conn = sqlite3.connect(str(_db_path()))
    try:
        dst_conn = sqlite3.connect(str(dest))
        try:
            with dst_conn:
                src_conn.backup(dst_conn)
        finally:
            dst_conn.close()
    finally:
        src_conn.close()

    logger.info("تم إنشاء نسخة احتياطية: %s", dest.name)
    prune_old_backups()
    return dest


def list_backups() -> list[Path]:
    """يعيد قائمة النسخ الاحتياطية من الأحدث للأقدم."""
    backup_dir = Path(settings.BACKUP_DIR)
    if not backup_dir.exists():
        return []
    return sorted(backup_dir.glob("db_*.sqlite3"), reverse=True)


def prune_old_backups() -> int:
    """يحذف النسخ الأقدم ويُبقي على آخر BACKUP_KEEP نسخة. يعيد عدد المحذوف."""
    keep = getattr(settings, "BACKUP_KEEP", 14)
    backups = list_backups()
    removed = 0
    for old in backups[keep:]:
        try:
            old.unlink()
            removed += 1
        except OSError as exc:
            logger.warning("تعذّر حذف نسخة قديمة %s: %s", old.name, exc)
    return removed


def restore_backup(path: Path) -> None:
    """يستعيد قاعدة البيانات من نسخة احتياطية (يستبدل القاعدة الحالية)."""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"ملف النسخة غير موجود: {path}")

    # نسخة أمان للقاعدة الحالية قبل الاستبدال
    safety = create_backup()
    logger.info("نسخة أمان قبل الاستعادة: %s", safety.name)

    dst_conn = sqlite3.connect(str(_db_path()))
    try:
        src_conn = sqlite3.connect(str(path))
        try:
            with dst_conn:
                src_conn.backup(dst_conn)
        finally:
            src_conn.close()
    finally:
        dst_conn.close()

    logger.info("تمت الاستعادة من: %s", path.name)

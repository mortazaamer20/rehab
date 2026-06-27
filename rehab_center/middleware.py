"""وسيط النسخ الاحتياطي التلقائي اليومي.

يفحص — مرة واحدة فقط في اليوم وبأقل تكلفة ممكنة — إن كانت قد أُخذت
نسخة احتياطية اليوم. إن لم تكن، يأخذ نسخة. مناسب للبيئة المعزولة
(offline) حيث لا يتوفر cron أو مجدول مهام.
"""
import logging
from datetime import date
from pathlib import Path

from django.conf import settings

logger = logging.getLogger("rehab")


class DailyBackupMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response
        self._last_check: date | None = None
        self._stamp = Path(settings.BACKUP_DIR) / ".last_backup"

    def __call__(self, request):
        self._maybe_backup()
        return self.get_response(request)

    def _maybe_backup(self):
        if getattr(settings, "RUNNING_TESTS", False):
            return
        today = date.today()
        # فحص داخلي رخيص: لا نلمس القرص إلا مرة واحدة في اليوم لكل عملية
        if self._last_check == today:
            return
        self._last_check = today

        try:
            if self._stamp.exists() and self._stamp.read_text().strip() == today.isoformat():
                return  # أُخِذت نسخة اليوم بالفعل
            from rehab_center.backup import create_backup
            create_backup()
            self._stamp.parent.mkdir(parents=True, exist_ok=True)
            self._stamp.write_text(today.isoformat())
        except Exception:  # النسخ الاحتياطي يجب ألا يُسقط الطلب أبداً
            logger.exception("فشل النسخ الاحتياطي التلقائي")

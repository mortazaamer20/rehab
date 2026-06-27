from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from rehab_center.backup import list_backups, restore_backup


class Command(BaseCommand):
    help = "استعادة قاعدة البيانات من نسخة احتياطية"

    def add_arguments(self, parser):
        parser.add_argument(
            "backup", nargs="?",
            help="مسار ملف النسخة، أو اسمها. اتركه فارغاً لاستعادة الأحدث.",
        )
        parser.add_argument(
            "--yes", action="store_true",
            help="تخطّي طلب التأكيد",
        )

    def handle(self, *args, **options):
        backups = list_backups()
        if not backups:
            raise CommandError("لا توجد نسخ احتياطية للاستعادة منها.")

        target = options.get("backup")
        if target:
            path = Path(target)
            if not path.exists():
                # ابحث بالاسم داخل مجلد النسخ
                matches = [b for b in backups if b.name == target]
                if not matches:
                    raise CommandError(f"لم يُعثر على النسخة: {target}")
                path = matches[0]
        else:
            path = backups[0]  # الأحدث

        if not options["yes"]:
            self.stdout.write(self.style.WARNING(
                f"سيُستبدل محتوى قاعدة البيانات الحالية بـ: {path.name}"
            ))
            confirm = input("اكتب 'نعم' للمتابعة: ").strip()
            if confirm not in ("نعم", "yes", "y"):
                self.stdout.write("أُلغيت العملية.")
                return

        restore_backup(path)
        self.stdout.write(self.style.SUCCESS(
            f"تمت الاستعادة من {path.name}. أعد تشغيل الخادم."
        ))

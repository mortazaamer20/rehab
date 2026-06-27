from django.core.management.base import BaseCommand

from rehab_center.backup import create_backup, list_backups


class Command(BaseCommand):
    help = "إنشاء نسخة احتياطية من قاعدة البيانات"

    def add_arguments(self, parser):
        parser.add_argument(
            "--list", action="store_true",
            help="عرض النسخ الاحتياطية الموجودة بدل إنشاء نسخة جديدة",
        )

    def handle(self, *args, **options):
        if options["list"]:
            backups = list_backups()
            if not backups:
                self.stdout.write("لا توجد نسخ احتياطية بعد.")
                return
            self.stdout.write(f"عدد النسخ: {len(backups)}")
            for b in backups:
                size_kb = b.stat().st_size / 1024
                self.stdout.write(f"  {b.name}  ({size_kb:.0f} KB)")
            return

        dest = create_backup()
        self.stdout.write(self.style.SUCCESS(f"تم إنشاء نسخة احتياطية: {dest}"))

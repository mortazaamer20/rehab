from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("assessments", "0003_remove_dailyassessment_appearance_and_more"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="AssessmentAuditLog",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("beneficiary_name", models.CharField(max_length=200, verbose_name="اسم المستفيد")),
                ("assessment_date", models.DateField(verbose_name="تاريخ التقييم")),
                ("action", models.CharField(choices=[("created", "أُنشئ"), ("edited", "عُدِّل"), ("deleted", "حُذف")], max_length=20, verbose_name="الإجراء")),
                ("timestamp", models.DateTimeField(auto_now_add=True, verbose_name="وقت الإجراء")),
                ("detail", models.TextField(blank=True, verbose_name="تفاصيل")),
                (
                    "assessment",
                    models.ForeignKey(
                        blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                        related_name="audit_logs", to="assessments.dailyassessment", verbose_name="التقييم"
                    ),
                ),
                (
                    "performed_by",
                    models.ForeignKey(
                        null=True, on_delete=django.db.models.deletion.SET_NULL,
                        related_name="audit_logs", to=settings.AUTH_USER_MODEL, verbose_name="بواسطة"
                    ),
                ),
            ],
            options={"verbose_name": "سجل تدقيق", "verbose_name_plural": "سجل التدقيق", "ordering": ["-timestamp"]},
        ),
    ]

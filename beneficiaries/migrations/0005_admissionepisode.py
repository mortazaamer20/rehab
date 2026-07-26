import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('beneficiaries', '0004_beneficiary_extension_until'),
    ]

    operations = [
        migrations.CreateModel(
            name='AdmissionEpisode',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('admission_date', models.DateField(verbose_name='تاريخ الدخول')),
                (
                    'admission_type',
                    models.CharField(
                        choices=[('inpatient', 'رقود'), ('outpatient', 'خارجي')],
                        max_length=20, verbose_name='نوع الدخول',
                    ),
                ),
                ('expected_discharge_date', models.DateField(blank=True, null=True, verbose_name='تاريخ الخروج المتوقع')),
                ('actual_discharge_date', models.DateField(verbose_name='تاريخ الخروج الفعلي')),
                (
                    'status_at_close',
                    models.CharField(
                        choices=[
                            ('active', 'نشط'),
                            ('discharged', 'خرج'),
                            ('suspended', 'معلّق'),
                            ('transferred', 'محوّل'),
                        ],
                        max_length=20, verbose_name='الحالة عند الإغلاق',
                    ),
                ),
                ('admission_reason', models.TextField(blank=True, verbose_name='سبب الدخول')),
                ('discharge_reason', models.TextField(blank=True, verbose_name='سبب الخروج / ملاحظات الإغلاق')),
                ('closed_at', models.DateTimeField(auto_now_add=True, verbose_name='تاريخ الإغلاق')),
                (
                    'beneficiary',
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name='admission_episodes',
                        to='beneficiaries.beneficiary',
                        verbose_name='المستفيد',
                    ),
                ),
                (
                    'closed_by',
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name='closed_admission_episodes',
                        to=settings.AUTH_USER_MODEL,
                        verbose_name='أُغلقت بواسطة',
                    ),
                ),
            ],
            options={
                'verbose_name': 'دورة دخول سابقة',
                'verbose_name_plural': 'دورات الدخول السابقة',
                'ordering': ['-admission_date'],
            },
        ),
    ]

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('beneficiaries', '0002_beneficiary_medical_history_enrolled_activities'),
    ]

    operations = [
        migrations.AddField(
            model_name='beneficiary',
            name='admission_type',
            field=models.CharField(
                choices=[('inpatient', 'رقود'), ('outpatient', 'خارجي')],
                default='inpatient', max_length=20, verbose_name='نوع الدخول',
            ),
        ),
        migrations.AddField(
            model_name='beneficiary',
            name='beneficiary_type',
            field=models.CharField(
                choices=[('civilian', 'مدني'), ('military', 'عسكري')],
                default='civilian', max_length=20, verbose_name='نوع المستفيد',
            ),
        ),
        migrations.AddField(
            model_name='beneficiary',
            name='is_extended',
            field=models.BooleanField(blank=True, default=False, verbose_name='تمديد بقاء المستفيد'),
        ),
        migrations.AlterField(
            model_name='beneficiary',
            name='emergency_phone',
            field=models.CharField(max_length=20, verbose_name='هاتف الطوارئ'),
        ),
    ]

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('beneficiaries', '0001_initial'),
        ('centers', '0003_generalfield'),
    ]

    operations = [
        migrations.AddField(
            model_name='beneficiary',
            name='medical_history',
            field=models.TextField(blank=True, verbose_name='التاريخ المرضي'),
        ),
        migrations.AddField(
            model_name='beneficiary',
            name='enrolled_activities',
            field=models.ManyToManyField(
                blank=True,
                related_name='enrolled_beneficiaries',
                to='centers.activity',
                verbose_name='الأنشطة المعتمدة',
            ),
        ),
    ]

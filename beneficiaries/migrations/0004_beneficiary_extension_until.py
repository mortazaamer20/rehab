from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('beneficiaries', '0003_beneficiary_extension_admission_type_and_more'),
    ]

    operations = [
        migrations.AddField(
            model_name='beneficiary',
            name='extension_until',
            field=models.DateField(blank=True, null=True, verbose_name='تاريخ نهاية التمديد'),
        ),
    ]

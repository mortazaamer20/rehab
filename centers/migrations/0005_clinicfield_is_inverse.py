from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('centers', '0004_activityfield_is_inverse'),
    ]

    operations = [
        migrations.AddField(
            model_name='clinicfield',
            name='is_inverse',
            field=models.BooleanField(
                blank=True,
                default=False,
                help_text='يُتجاهل إذا كان للحقل مجال طبيعي محدد (الحد الأدنى/الأعلى الطبيعي)',
                verbose_name='عكسي (أقل = أفضل)',
            ),
        ),
    ]

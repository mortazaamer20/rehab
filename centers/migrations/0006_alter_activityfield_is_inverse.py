from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('centers', '0005_clinicfield_is_inverse'),
    ]

    operations = [
        migrations.AlterField(
            model_name='activityfield',
            name='is_inverse',
            field=models.BooleanField(blank=True, default=False, verbose_name='عكسي (أقل = أفضل)'),
        ),
    ]

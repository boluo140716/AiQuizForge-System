from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("notes", "0022_note_kp_content_hash"),
    ]

    operations = [
        migrations.AddField(
            model_name="quiz",
            name="question_type_plan",
            field=models.JSONField(blank=True, default=list, verbose_name="逐题题型安排"),
        ),
    ]

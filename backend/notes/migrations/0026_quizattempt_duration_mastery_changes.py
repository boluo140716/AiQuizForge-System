from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("notes", "0025_quiz_is_practice_attempt_breakdown"),
    ]

    operations = [
        migrations.AddField(
            model_name="quizattempt",
            name="mastery_changes",
            field=models.JSONField(blank=True, default=list, verbose_name="本次掌握度变化"),
        ),
        migrations.AddField(
            model_name="quizattempt",
            name="duration_seconds",
            field=models.IntegerField(default=0, verbose_name="答题用时(秒)"),
        ),
    ]

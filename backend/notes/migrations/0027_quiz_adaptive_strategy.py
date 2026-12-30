from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("notes", "0026_quizattempt_duration_mastery_changes"),
    ]

    operations = [
        migrations.AddField(
            model_name="quiz",
            name="adaptive_strategy",
            field=models.JSONField(blank=True, default=dict, verbose_name="自适应组卷策略留痕"),
        ),
    ]

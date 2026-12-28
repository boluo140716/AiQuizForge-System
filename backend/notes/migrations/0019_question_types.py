"""支持单选题、多选题、判断题。

Quiz.question_types 记录本次出题请求的题型配置；Question.question_type 标记每题题型，
默认 single 以兼容历史题目。
"""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("notes", "0018_soft_delete"),
    ]

    operations = [
        migrations.AddField(
            model_name="quiz",
            name="question_types",
            field=models.JSONField(blank=True, default=list, verbose_name="题型配置"),
        ),
        migrations.AddField(
            model_name="question",
            name="question_type",
            field=models.CharField(
                choices=[
                    ("single", "单选题"),
                    ("multiple", "多选题"),
                    ("true_false", "判断题"),
                ],
                default="single",
                max_length=16,
                verbose_name="题型",
            ),
        ),
    ]

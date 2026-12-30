from django.db import migrations, models


def backfill_practice_and_kp(apps, schema_editor):
    """标记历史临时练习卷，并回填复习排程缺失的主知识点。"""
    Quiz = apps.get_model("notes", "Quiz")
    Question = apps.get_model("notes", "Question")
    ReviewSchedule = apps.get_model("notes", "ReviewSchedule")
    QuestionKnowledgePoint = apps.get_model("notes", "QuestionKnowledgePoint")

    practice_quiz_ids = list(
        Question.objects.filter(origin__isnull=False)
        .values_list("quiz_id", flat=True)
        .distinct()
    )
    if practice_quiz_ids:
        Quiz.objects.filter(id__in=practice_quiz_ids, note__isnull=True).update(is_practice=True)

    for row in ReviewSchedule.objects.filter(kp__isnull=True):
        link = (
            QuestionKnowledgePoint.objects.filter(question_id=row.question_id)
            .order_by("-weight", "id")
            .first()
        )
        if link is not None:
            ReviewSchedule.objects.filter(pk=row.pk).update(kp_id=link.kp_id)


class Migration(migrations.Migration):

    dependencies = [
        ("notes", "0024_quizattempt_idempotency_key"),
    ]

    operations = [
        migrations.AddField(
            model_name="quiz",
            name="is_practice",
            field=models.BooleanField(db_index=True, default=False, verbose_name="是否为临时练习卷"),
        ),
        migrations.AddField(
            model_name="quizattempt",
            name="breakdown",
            field=models.JSONField(blank=True, default=dict, verbose_name="分项统计"),
        ),
        migrations.RunPython(backfill_practice_and_kp, migrations.RunPython.noop),
    ]

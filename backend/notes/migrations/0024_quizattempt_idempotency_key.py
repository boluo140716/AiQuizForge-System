from django.conf import settings
from django.db import migrations, models


def normalize_wrong_questions(apps, schema_editor):
    """把历史副本错题折算到原始题并合并去重，恢复笔记本/标签元数据。"""
    WrongQuestion = apps.get_model('notes', 'WrongQuestion')
    for wq in WrongQuestion.objects.select_related('question__origin', 'question__quiz').all():
        origin = wq.question.origin
        if origin is None:
            continue
        target = WrongQuestion.objects.filter(user=wq.user, question=origin).first()
        if target is None:
            WrongQuestion.objects.filter(pk=wq.pk).update(question=origin, quiz=origin.quiz)
        else:
            latest = wq if wq.last_wrong_at > target.last_wrong_at else target
            WrongQuestion.objects.filter(pk=target.pk).update(
                wrong_count=target.wrong_count + wq.wrong_count,
                user_answer=latest.user_answer,
                quiz=origin.quiz,
            )
            wq.delete()


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("notes", "0023_quiz_question_type_plan"),
    ]

    operations = [
        migrations.AddField(
            model_name="quizattempt",
            name="idempotency_key",
            field=models.CharField(blank=True, max_length=128, null=True, verbose_name="提交幂等键"),
        ),
        migrations.AddConstraint(
            model_name="quizattempt",
            constraint=models.UniqueConstraint(
                fields=["user", "quiz", "idempotency_key"],
                name="uq_attempt_user_quiz_idem",
            ),
        ),
        migrations.RunPython(normalize_wrong_questions, migrations.RunPython.noop),
    ]

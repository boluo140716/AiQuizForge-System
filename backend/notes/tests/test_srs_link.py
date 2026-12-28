from django.utils import timezone

from notes.tests import BaseAPITestCase
from notes.models import (Notebook, Note, Quiz, Question, ReviewSchedule,
                          KnowledgePoint, QuestionKnowledgePoint, UserKPMastery)
from notes.srs import update_review_schedule

# 预置排程状态：已复习过两次、EF=2.5、间隔 6 天
# 下一次答对的标准 SM-2 间隔为 round(6 × 2.5) = 15 天
BASELINE_INTERVAL = 15


class SrsMasteryLinkTests(BaseAPITestCase):
    """SM-2 与知识追踪联动：掌握度高则拉长间隔，掌握度低则缩短。"""

    def setUp(self):
        super().setUp()
        self.nb = Notebook.objects.create(name='联动本', user=self.user)
        self.note = Note.objects.create(
            title='联动笔记', content_md='x' * 40, content_plain='x' * 40,
            notebook=self.nb, user=self.user,
        )
        self.quiz = Quiz.objects.create(note=self.note, user=self.user,
                                        status='completed', question_count=1)
        self.question = Question.objects.create(
            quiz=self.quiz, stem='联动题干？',
            options=['A项', 'B项', 'C项', 'D项'], answer='A', explanation='解析',
        )
        self.kp = KnowledgePoint.objects.create(user=self.user, notebook=self.nb, name='联动知识点')
        QuestionKnowledgePoint.objects.create(question=self.question, kp=self.kp)
        ReviewSchedule.objects.create(
            user=self.user, question=self.question, ease_factor=2.5,
            interval_days=6, repetitions=2, lapses=0, due_at=timezone.now(),
        )

    def _set_mastery(self, value):
        UserKPMastery.objects.create(user=self.user, kp=self.kp, p_mastery=value,
                                     attempts=5, correct=int(value * 5))

    def test_high_mastery_extends_interval(self):
        self._set_mastery(0.9)
        schedule = update_review_schedule(self.user, self.question, True)
        self.assertGreater(schedule.interval_days, BASELINE_INTERVAL)
        self.assertEqual(schedule.interval_days, round(BASELINE_INTERVAL * 1.2))

    def test_low_mastery_shortens_interval(self):
        self._set_mastery(0.2)
        schedule = update_review_schedule(self.user, self.question, True)
        self.assertLess(schedule.interval_days, BASELINE_INTERVAL)
        self.assertEqual(schedule.interval_days, max(1, round(BASELINE_INTERVAL * 0.7)))

    def test_no_mastery_keeps_standard_sm2(self):
        schedule = update_review_schedule(self.user, self.question, True)
        self.assertEqual(schedule.interval_days, BASELINE_INTERVAL)

    def test_wrong_answer_resets_regardless_of_mastery(self):
        self._set_mastery(0.9)
        schedule = update_review_schedule(self.user, self.question, False)
        self.assertEqual(schedule.interval_days, 1)
        self.assertEqual(schedule.lapses, 1)

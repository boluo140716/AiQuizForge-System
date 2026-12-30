from unittest.mock import patch

from notes.tests import BaseAPITestCase
from notes.models import (
    Notebook, Note, Quiz, Question, KnowledgePoint, NoteKnowledgePoint,
    QuestionKnowledgePoint,
)
from notes.kp import content_hash, extract_and_store_kps
from notes.task import generate_quiz, _norm_kp, _resolve_kp, _is_duplicate_stem, _norm_stem


def _q(stem, kp='进程调度算法'):
    return {
        'stem': stem,
        'options': ['先入先出调度', '时间片轮转调度', '优先级调度', '多级反馈队列'],
        'answer': 'A',
        'explanation': '这是解析内容，足够长。',
        'question_type': 'single',
        'kp': kp,
    }


class QuizGenerationP0Tests(BaseAPITestCase):
    def setUp(self):
        super().setUp()
        self.nb = Notebook.objects.create(name='操作系统', user=self.user)
        self.note = Note.objects.create(
            title='调度算法',
            content_md='# 调度\n进程调度算法包括先来先服务、时间片轮转等。',
            content_plain='进程调度算法包括先来先服务、时间片轮转、多级反馈队列等，用于分配 CPU 资源。' * 3,
            notebook=self.nb,
            user=self.user,
        )
        self.kp = KnowledgePoint.objects.create(
            user=self.user, notebook=self.nb, name='进程调度算法', description='调度'
        )
        NoteKnowledgePoint.objects.create(note=self.note, kp=self.kp)

    def _make_quiz(self, count=3):
        return Quiz.objects.create(
            note=self.note, user=self.user, question_count=count,
            status='processing', question_types=['single'],
        )

    def _run_task(self, quiz_id, questions, labels=None, seen_payloads=None, extra_urls=None):
        """直接执行 Celery 任务，AI 调用全部用桩替代。"""
        labels = labels or []

        def fake_call(url, payload, headers):
            if seen_payloads is not None:
                seen_payloads.append((url, payload))
            if url.endswith('/ai/generate-quiz'):
                return {'questions': questions}
            if url.endswith('/ai/assign-kp'):
                return {'labels': labels}
            raise AssertionError(f'unexpected url {url}')

        with patch('notes.kp.extract_and_store_kps', return_value=0), \
                patch('notes.task._call_ai_service_sync', side_effect=fake_call):
            generate_quiz.apply(args=[quiz_id]).get()

    def test_actual_count_recorded_and_duplicate_stems_filtered(self):
        """请求 3 题只回 2 题且其中 1 题与已有题干重复：只入库 1 题，题数按实际回写。"""
        old_quiz = Quiz.objects.create(note=self.note, user=self.user, status='completed')
        Question.objects.create(
            quiz=old_quiz, stem='已有的题目内容是什么？',
            options=['甲选项', '乙选项', '丙选项', '丁选项'], answer='A',
        )
        quiz = self._make_quiz(count=3)
        seen = []
        self._run_task(quiz.id, [
            _q('已有的题目内容是什么？'),          # 与旧题重复，应丢弃
            _q('进程调度算法中时间片轮转属于哪类？'),
        ], seen_payloads=seen)

        quiz.refresh_from_db()
        self.assertEqual(quiz.status, 'completed')
        self.assertEqual(quiz.question_count, 1)
        self.assertEqual(quiz.questions.count(), 1)
        self.assertIn('共 1 题', quiz.progress.get('message', ''))
        # 已出过的题干作为 exclude_stems 传给 AI 服务
        gen_payload = seen[0][1]
        self.assertIn('已有的题目内容是什么？', gen_payload['exclude_stems'])

    def test_all_questions_duplicated_marks_failed(self):
        old_quiz = Quiz.objects.create(note=self.note, user=self.user, status='completed')
        Question.objects.create(
            quiz=old_quiz, stem='完全重复的题干内容？',
            options=['甲选项', '乙选项', '丙选项', '丁选项'], answer='A',
        )
        quiz = self._make_quiz(count=2)
        self._run_task(quiz.id, [_q('完全重复的题干内容？')])

        quiz.refresh_from_db()
        self.assertEqual(quiz.status, 'failed')
        self.assertIn('重复', quiz.error_message)
        self.assertEqual(quiz.questions.count(), 0)

    def test_cancelled_quiz_is_not_resurrected(self):
        """AI 调用期间测验被取消删除：任务不能把测验写回库，也不能留下题目。"""
        quiz = self._make_quiz(count=2)
        quiz_id = quiz.id

        def fake_delete_then_return(url, payload, headers):
            Quiz.objects.filter(id=quiz_id).delete()
            return {'questions': [_q('取消后不应入库的题目？')]}

        with patch('notes.kp.extract_and_store_kps', return_value=0), \
                patch('notes.task._call_ai_service_sync', side_effect=fake_delete_then_return):
            generate_quiz.apply(args=[quiz_id]).get()

        self.assertFalse(Quiz.objects.filter(id=quiz_id).exists())
        self.assertEqual(Question.objects.filter(quiz_id=quiz_id).count(), 0)

    def test_fuzzy_kp_match_and_ai_fallback(self):
        """kp 名称带编号/空格/近义差异能匹配；无法匹配时走 AI 补标兜底。"""
        quiz = self._make_quiz(count=2)
        self._run_task(
            quiz.id,
            [
                _q('带编号和空格的知识点能匹配吗？', kp='2. 进程 调度算法'),
                _q('完全无法匹配的知识点题目？', kp='某种完全无关的术语'),
            ],
            labels=['进程调度算法'],
        )
        quiz.refresh_from_db()
        self.assertEqual(quiz.status, 'completed')
        self.assertEqual(quiz.questions.count(), 2)
        for q in quiz.questions.all():
            self.assertTrue(
                QuestionKnowledgePoint.objects.filter(question=q, kp=self.kp).exists()
            )

    def test_kp_normalization_helpers(self):
        self.assertEqual(_norm_kp('第3章 进程调度算法'), '进程调度算法')
        self.assertEqual(_norm_kp('3NF 范式'), '3nf范式')
        self.assertEqual(_norm_kp('（一）进程调度算法。'), '进程调度算法')
        entries = [(self.kp, _norm_kp(self.kp.name))]
        self.assertEqual(_resolve_kp('进程调度算法', entries), self.kp)
        self.assertEqual(_resolve_kp('进程 调度算法', entries), self.kp)
        self.assertIsNone(_resolve_kp('完全无关', entries))
        self.assertTrue(_is_duplicate_stem('已知题干', {_norm_stem('已知 题干!')}))


class FakeResponse:
    def __init__(self, names):
        self._names = names

    def raise_for_status(self):
        pass

    def json(self):
        return {'knowledge_points': [{'name': n, 'description': '说明'} for n in self._names]}


class FakeClient:
    calls = []

    def __init__(self, *args, **kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def post(self, url, json=None, headers=None):
        FakeClient.calls.append(url)
        return FakeResponse(self._names_for_call(len(FakeClient.calls)))

    @staticmethod
    def _names_for_call(idx):
        return ['调度算法'] if idx == 1 else ['更新后的知识点']


class KpRefreshTests(BaseAPITestCase):
    def setUp(self):
        super().setUp()
        self.nb = Notebook.objects.create(name='操作系统', user=self.user)
        self.note = Note.objects.create(
            title='调度', content_md='旧内容', content_plain='旧内容说明进程调度。',
            notebook=self.nb, user=self.user,
        )
        FakeClient.calls = []

    def test_kp_extracted_once_then_refreshed_after_note_change(self):
        with patch('notes.kp.httpx.Client', FakeClient):
            # 首次抽取
            n1 = extract_and_store_kps(self.note)
            self.assertEqual(n1, 1)
            self.note.refresh_from_db()
            self.assertEqual(self.note.kp_content_hash, content_hash(self.note.content_plain))
            # 内容未变：直接跳过，不再调 AI
            n2 = extract_and_store_kps(self.note)
            self.assertEqual(n2, 0)
            self.assertEqual(len(FakeClient.calls), 1)

            # 正文改动后重新抽取，旧关联被替换
            self.note.content_plain = '全新内容介绍进程同步与互斥。'
            self.note.save(update_fields=['content_plain'])
            n3 = extract_and_store_kps(self.note)
            self.assertEqual(n3, 1)
            self.assertEqual(len(FakeClient.calls), 2)
            names = list(
                NoteKnowledgePoint.objects.filter(note=self.note).values_list('kp__name', flat=True)
            )
            self.assertEqual(names, ['更新后的知识点'])
            self.note.refresh_from_db()
            self.assertEqual(self.note.kp_content_hash, content_hash(self.note.content_plain))

"""P2 生成参数测试：逐题题型计划、进度 ID、token 上限与提示词。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from schemas import QuizRequest
from llm import _resolve_type_plan, _generate_mock_questions, LLM_MAX_TOKENS
from prompt import build_prompt


def test_request_accepts_type_plan_and_progress_id():
    req = QuizRequest(
        content='x' * 30,
        count=3,
        type_plan=['single', 'multiple', 'true_false'],
        progress_quiz_id=12,
    )
    assert req.type_plan == ['single', 'multiple', 'true_false']
    assert req.progress_quiz_id == 12


def test_resolve_type_plan_prefers_valid_plan():
    plan = _resolve_type_plan(4, ['single', 'multiple'], ['single', 'single', 'multiple', 'true_false'])
    assert plan == ['single', 'single', 'multiple', 'true_false']
    # 长度不匹配时回退为按题型集合轮询
    fallback = _resolve_type_plan(4, ['single', 'multiple'], ['single'])
    assert fallback == ['single', 'multiple', 'single', 'multiple']
    # 非法题型也回退
    bad = _resolve_type_plan(2, ['single'], ['essay', 'single'])
    assert bad == ['single', 'single']


def test_mock_questions_follow_type_plan():
    plan = ['single', 'multiple', 'true_false', 'multiple']
    qs = _generate_mock_questions('内容' * 20, 4, ['single'], plan)
    assert [q['question_type'] for q in qs] == plan


def test_prompt_contains_per_question_type_assignment():
    prompt = build_prompt('内容' * 20, 3, type_plan=['single', 'multiple', 'true_false'])
    assert '题型分配' in prompt
    assert '第 2 题：多选题' in prompt
    assert '第 3 题：判断题' in prompt


def test_max_tokens_default_raised():
    assert LLM_MAX_TOKENS >= 8000


if __name__ == '__main__':
    test_request_accepts_type_plan_and_progress_id()
    test_resolve_type_plan_prefers_valid_plan()
    test_mock_questions_follow_type_plan()
    test_prompt_contains_per_question_type_assignment()
    test_max_tokens_default_raised()
    print('test_p2: 5 passed')

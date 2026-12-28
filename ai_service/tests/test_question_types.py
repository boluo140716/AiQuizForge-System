"""题型规则、结构化校验、质量门控与提示词分配的单元测试。

运行：python tests/test_question_types.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from prompt import build_prompt                              # noqa: E402
from quality import check_question                           # noqa: E402
from question_types import (                                 # noqa: E402
    normalize_question_types, plan_question_types, validate_answer,
)
from schemas import QuestionItem, QuizRequest                 # noqa: E402


def test_plan_question_types_round_robin():
    assert normalize_question_types([]) == ["single"]
    assert normalize_question_types(["single", "single", "multiple"]) == ["single", "multiple"]
    assert plan_question_types(5, ["single", "multiple", "true_false"]) == [
        "single", "multiple", "true_false", "single", "multiple"
    ]


def test_validate_answer_by_type():
    assert validate_answer("single", ["a", "b", "c", "d"], "C") == "C"
    assert validate_answer("multiple", ["a", "b", "c", "d"], "DBA") == "ABD"
    assert validate_answer("true_false", ["正确", "错误"], "B") == "B"
    for bad in [
        ("single", ["a", "b", "c", "d"], "AB"),
        ("multiple", ["a", "b", "c", "d"], "A"),
        ("multiple", ["a", "b", "c", "d"], "ABCD"),
        ("true_false", ["正确", "错误"], "C"),
        ("true_false", ["正确", "错误", "其他", "都不对"], "A"),
    ]:
        try:
            validate_answer(*bad)
        except ValueError:
            continue
        raise AssertionError(f"应拒绝的题型/答案组合被放行：{bad}")


def test_question_item_normalizes_multiple_answer():
    q = QuestionItem(
        stem="下列关于进程调度的说法哪些正确？",
        options=["FCFS 非抢占", "时间片小开销大", "RR 非抢占", "SJF 需预知长度"],
        answer="DBA",
        explanation="A、B、D 正确。",
        question_type="multiple",
    )
    assert q.answer == "ABD"


def test_quiz_request_accepts_question_types():
    req = QuizRequest(content="这是一段用于测试的笔记内容" * 5, question_types=["multiple", "true_false"])
    assert req.question_types == ["multiple", "true_false"]


def test_quality_accepts_good_multi_and_true_false():
    multi = {
        "stem": "下列关于进程调度的说法哪些正确？",
        "options": ["FCFS 非抢占", "时间片小开销大", "RR 非抢占", "SJF 需预知长度"],
        "answer": "ABD",
        "explanation": "A、B、D 正确。",
        "question_type": "multiple",
    }
    tf = {
        "stem": "判断正误：时间片越小，上下文切换开销通常越大。",
        "options": ["正确", "错误"],
        "answer": "A",
        "explanation": "A 正确，切换频率上升。",
        "question_type": "true_false",
    }
    assert check_question(multi) == []
    assert check_question(tf) == []


def test_quality_rejects_bad_multi_and_true_false():
    multi = {
        "stem": "下列关于进程调度的说法哪些正确？",
        "options": ["FCFS 非抢占", "时间片小开销大", "RR 非抢占", "SJF 需预知长度"],
        "answer": "ABCD",
        "explanation": "解析内容",
        "question_type": "multiple",
    }
    assert any("2~3" in issue for issue in check_question(multi))
    tf = {
        "stem": "判断正误：时间片越小，上下文切换开销通常越大。",
        "options": ["正确", "错误"],
        "answer": "C",
        "explanation": "解析内容",
        "question_type": "true_false",
    }
    assert check_question(tf)


def test_prompt_contains_type_plan_and_examples():
    plan = ["single", "multiple", "true_false"]
    text = build_prompt("这是一段用于测试的笔记内容。" * 10, 3, type_plan=plan)
    assert "第 1 题：单选题" in text
    assert "第 2 题：多选题" in text
    assert "第 3 题：判断题" in text
    assert "多选题示例" in text and "判断题示例" in text
    assert '"question_type": "single"' in text


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    passed = 0
    for test in tests:
        try:
            test()
            print(f"PASS {test.__name__}")
            passed += 1
        except AssertionError as e:
            print(f"FAIL {test.__name__}: {e}")
    print(f"\n{passed}/{len(tests)} passed")
    sys.exit(0 if passed == len(tests) else 1)

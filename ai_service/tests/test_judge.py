"""运行时 LLM-as-judge 抽检与跨块知识点均衡的单元测试。

运行：python tests/test_judge.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from judge import pick_sample_indices, build_judge_prompt, parse_judge_result  # noqa: E402


def test_pick_sample_indices_boundaries():
    assert pick_sample_indices(10, 2) == [0, 5]
    assert pick_sample_indices(3, 5) == [0, 1, 2]
    assert pick_sample_indices(0, 2) == []
    assert pick_sample_indices(5, 0) == []


def test_build_judge_prompt_contains_questions_and_rules():
    qs = [
        {
            "stem": "进程调度中哪种算法属于非抢占式？",
            "options": ["时间片轮转", "先来先服务", "优先级调度", "多级反馈队列"],
            "answer": "B",
            "explanation": "先来先服务不会中途剥夺 CPU。",
            "question_type": "single",
        }
    ]
    text = build_judge_prompt("笔记内容：" + "进程调度" * 20, qs)
    assert "进程调度中哪种算法属于非抢占式" in text
    assert "标准答案：B" in text
    assert "A. 时间片轮转" in text
    assert "reviews" in text


def test_parse_judge_result_only_rejects_explicit_false():
    raw = {
        "reviews": [
            {"index": 1, "ok": True, "reason": "ok"},
            {"index": 2, "ok": False, "reason": "解析与答案矛盾"},
            {"index": 3, "ok": "maybe"},
            {"index": 9, "ok": False, "reason": "越界"},
        ]
    }
    verdicts = parse_judge_result(raw, 3)
    assert verdicts[1][0] is True
    assert verdicts[2][0] is False
    assert 3 not in verdicts
    assert 9 not in verdicts
    # 兼容 pass 字段
    assert parse_judge_result({"reviews": [{"index": 1, "pass": False}]}, 1)[1][0] is False
    assert parse_judge_result(None, 1) is None
    assert parse_judge_result({"reviews": []}, 1) is None


def test_balance_by_kp_round_robin():
    from llm import _balance_by_kp
    questions = [
        {"stem": "A1", "kp": "进程调度"},
        {"stem": "A2", "kp": "进程调度"},
        {"stem": "A3", "kp": "进程调度"},
        {"stem": "B1", "kp": "死锁"},
        {"stem": "B2", "kp": "死锁"},
    ]
    balanced = _balance_by_kp(questions, 4)
    assert [q["stem"] for q in balanced] == ["A1", "B1", "A2", "B2"]
    # 无 kp 时保持原顺序截断
    plain = [{"stem": "X1"}, {"stem": "X2"}, {"stem": "X3"}]
    assert [q["stem"] for q in _balance_by_kp(plain, 2)] == ["X1", "X2"]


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

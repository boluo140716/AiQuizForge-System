"""题型判分规则（纯函数，不依赖 Django）。

- single / true_false：选项字母严格相等；
- multiple：用户所选字母与标准答案集合完全一致才得分（严格全对），
  避免部分给分导致 BKT 的二元观测失真。
"""
VALID_QUESTION_TYPES = ("single", "multiple", "true_false")
_ASCII_LETTERS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZ")


def normalize_answer(answer: str) -> str:
    """归一化为升序去重的 ASCII 字母串，例如 "DBA" -> "ABD"。"""
    letters = sorted(set(ch.upper() for ch in (answer or "") if ch.upper() in _ASCII_LETTERS))
    return "".join(letters)


def grade_answer(question_type: str, correct_answer: str, selected: str) -> bool:
    """按题型判定用户作答是否正确。"""
    expected = normalize_answer(correct_answer)
    actual = normalize_answer(selected)
    if not expected or not actual:
        return False
    return expected == actual

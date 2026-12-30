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


ERROR_LABELS = {
    "blank": "未作答",
    "missing": "漏选（无错选）",
    "extra": "漏选且多选",
    "wrong": "多选错项",
    "incorrect": "答案错误",
}


def diagnose_answer(question_type: str, correct_answer: str, selected: str):
    """错因诊断：返回 None（全对）或 blank/missing/extra/wrong/incorrect。

    仅用于结果展示与分项统计；不影响 BKT / SM-2 的二元观测口径。
    """
    expected = normalize_answer(correct_answer)
    actual = normalize_answer(selected)
    if expected and expected == actual:
        return None
    if not actual:
        return "blank"
    if question_type == "multiple" and expected:
        expected_set, actual_set = set(expected), set(actual)
        missed = expected_set - actual_set
        extra = actual_set - expected_set
        if missed and not extra:
            return "missing"
        if missed and extra:
            return "extra"
        if extra:
            return "wrong"
    return "incorrect"


def partial_score(question_type: str, correct_answer: str, selected: str) -> float:
    """参考部分得分：多选题无错选的漏选给 0.5，其余按全对 1.0 / 错答 0.0。

    该值只写入 answers_detail 与 breakdown.partial_score，不参与 QuizAttempt.score
    与 BKT 二元更新，避免改变"严格全对"的主判分口径。
    """
    error = diagnose_answer(question_type, correct_answer, selected)
    if error is None:
        return 1.0
    if question_type == "multiple" and error == "missing":
        return 0.5
    return 0.0


def build_breakdown(answers_detail) -> dict:
    """按题型汇总得分、正确数、参考部分得分，并统计错因分布。"""
    by_type = {}
    error_types = {}
    partial_total = 0.0
    for item in answers_detail:
        qtype = item.get("question_type", "single")
        bucket = by_type.setdefault(
            qtype, {"total": 0, "correct": 0, "score": 0, "partial_score": 0.0}
        )
        bucket["total"] += 1
        is_right = bool(item.get("is_right"))
        if is_right:
            bucket["correct"] += 1
            bucket["score"] += 1
        part = float(item.get("partial_score") or 0.0)
        bucket["partial_score"] += part
        partial_total += part
        error = item.get("error_type")
        if error:
            error_types[error] = error_types.get(error, 0) + 1
    for bucket in by_type.values():
        bucket["partial_score"] = round(bucket["partial_score"], 2)
    return {
        "partial_score": round(partial_total, 2),
        "by_type": by_type,
        "error_types": error_types,
    }

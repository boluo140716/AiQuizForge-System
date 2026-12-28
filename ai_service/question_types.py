"""题型规则（纯函数）：AI 服务与质量门控共用一套定义。

三种题型：
- single：四选一单选，answer 为 A-D 单字母；
- multiple：四选多，answer 为 2~3 个不重复字母的排序串（如 "ABD"）；
- true_false：判断题，两个选项，answer 为 A 或 B。
历史题目没有 question_type 字段时按 single 处理。
"""
VALID_QUESTION_TYPES = ("single", "multiple", "true_false")
DEFAULT_QUESTION_TYPES = ("single",)
_LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def normalize_question_types(types) -> list[str]:
    """去重、保序、过滤非法题型；空列表回退为默认单选。"""
    if not types:
        return list(DEFAULT_QUESTION_TYPES)
    result = []
    for item in types:
        if item in VALID_QUESTION_TYPES and item not in result:
            result.append(item)
    return result or list(DEFAULT_QUESTION_TYPES)


def plan_question_types(count: int, types) -> list[str]:
    """按题型集合轮询分配 count 道题的题型，保证多题型混出时比例可控。"""
    allowed = normalize_question_types(types)
    return [allowed[i % len(allowed)] for i in range(max(0, count))]


def expected_option_count(question_type: str) -> int:
    return 2 if question_type == "true_false" else 4


def normalize_answer(answer: str) -> str:
    """把答案归一化为升序去重的 ASCII 字母串，例如 "DBA" -> "ABD"。"""
    letters = sorted(set(
        ch.upper() for ch in (answer or "") if "A" <= ch.upper() <= "Z"
    ))
    return "".join(letters)


def validate_answer(question_type: str, options, answer: str) -> str:
    """校验并返回规范化答案；不合法时抛 ValueError。"""
    qtype = question_type or "single"
    if qtype not in VALID_QUESTION_TYPES:
        raise ValueError(f"不支持的题型：{qtype}")

    opts = list(options or [])
    expected = expected_option_count(qtype)
    if len(opts) != expected:
        raise ValueError(f"{qtype} 题型应有 {expected} 个选项，实际 {len(opts)} 个")

    normalized = normalize_answer(answer)
    allowed = set(_LETTERS[:expected])
    if not normalized or not set(normalized).issubset(allowed):
        raise ValueError(f"答案 {answer!r} 不是合法选项字母（允许 {''.join(sorted(allowed))}）")

    if qtype == "multiple":
        if not 2 <= len(normalized) <= min(3, expected):
            raise ValueError("多选题正确答案须为 2~3 个")
    elif len(normalized) != 1:
        raise ValueError(f"{qtype} 题型只能有一个正确答案")

    return normalized

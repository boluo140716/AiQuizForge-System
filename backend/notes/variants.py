"""练习卷题目变体：打乱选项顺序并同步重映射解析中的选项字母。

说明：只改变选项的排列顺序，不改写题干与选项内容；解析中引用选项编号的
孤立字母（如“因此 B 正确，A、C、D 错误”）按同一映射同步替换，
而 B+ 树、C 语言、CPU 等术语中的字母保持原样。
支持单选、多选（多答案集合同步映射）与判断题。
"""
import random
import re

from .grading import normalize_answer

# 只匹配独立的选项字母，排除与英文字母、数字或 + 相连的片段（如 B+、TCP、A3）
_LETTER_TOKEN = re.compile(r"(?<![A-Za-z0-9+])([ABCD])(?![A-Za-z0-9+])")

# 独立字母作为专有名词而非选项编号的常见情形
_TERM_TAIL = re.compile(r"^\s*(?:语言|类|型|盘|股|超|触发器|树)")


def remap_explanation_letters(explanation, letter_map):
    """把解析中的选项字母按 letter_map（旧字母 -> 新字母）同步替换。"""
    if not explanation or not letter_map:
        return explanation

    def _replace(match):
        old = match.group(1)
        if _TERM_TAIL.match(explanation[match.end():]):
            return old
        return letter_map.get(old, old)

    return _LETTER_TOKEN.sub(_replace, explanation)


def shuffle_question_options(options, answer, explanation, question_type="single", rng=None):
    """返回打乱后的 (options, answer, explanation)。

    若选项少于 2 项或答案不是合法选项字母，则不做变换，避免破坏题目。
    多选题会把答案中的每个字母按同一映射重排并重新排序拼接。
    """
    opts = list(options or [])
    answer = normalize_answer(answer)
    allowed = ("A", "B") if question_type == "true_false" else ("A", "B", "C", "D")
    if len(opts) < 2 or not answer or not set(answer).issubset(set(allowed)):
        return opts, answer, explanation

    rng = rng or random.SystemRandom()
    n = len(opts)
    old_order = list(range(n))
    new_order = old_order[:]
    rng.shuffle(new_order)
    # 保证排列确实发生变化，至少避免与原题选项顺序完全一致
    if new_order == old_order:
        new_order[0], new_order[1] = new_order[1], new_order[0]

    # new_order[new_pos] = old_pos，因此 old_pos -> new_pos 为 positions[old_pos]
    positions = [0] * n
    for new_pos, old_pos in enumerate(new_order):
        positions[old_pos] = new_pos

    letter_map = {chr(65 + i): chr(65 + positions[i]) for i in range(n)}
    new_options = [opts[old_pos] for old_pos in new_order]
    if question_type == "multiple":
        new_answer = "".join(sorted({letter_map[c] for c in answer}))
    else:
        new_answer = letter_map[answer[0]]
    new_explanation = remap_explanation_letters(explanation, letter_map)
    return new_options, new_answer, new_explanation


def inverse_option_letter_map(origin_options, variant_options):
    """由原题选项与打乱后选项推导「副本字母 -> 原题字母」映射。

    按选项内容一一匹配；选项数不等、有重复或内容变动时返回空字典，
    调用方退化为恒等映射，避免改写无法确认对应关系的历史答案。
    """
    origin = list(origin_options or [])
    variant = list(variant_options or [])
    if len(origin) != len(variant) or len(origin) < 2:
        return {}
    origin_index = {opt: i for i, opt in enumerate(origin)}
    if len(origin_index) != len(origin) or set(variant) != set(origin):
        return {}
    return {
        chr(65 + new_pos): chr(65 + origin_index[opt])
        for new_pos, opt in enumerate(variant)
    }

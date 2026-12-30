"""运行时 LLM-as-judge 抽检（轻量版）。

离线评估（E1/E2）使用完整评估流水线；运行时只在每次生成后抽取少量题目，
让模型判断「答案与解析是否自洽」「内容是否超出笔记范围」，不合格的题剔除。
抽检调用失败或解析失败时跳过，不影响出题主流程。
"""
import logging

logger = logging.getLogger(__name__)

_OPTION_LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def pick_sample_indices(total: int, max_items: int) -> list[int]:
    """均匀抽取最多 max_items 道题的下标（按下标间隔取样，结果确定可复现）。"""
    if total <= 0 or max_items <= 0:
        return []
    if total <= max_items:
        return list(range(total))
    step = total / max_items
    picked = []
    for i in range(max_items):
        idx = min(total - 1, int(i * step))
        if idx not in picked:
            picked.append(idx)
    return picked


def build_judge_prompt(content: str, questions: list[dict]) -> str:
    """构造抽检提示词：笔记节选 + 待复核题目（含标准答案与解析）。"""
    lines = []
    for i, q in enumerate(questions, 1):
        options = q.get("options") or []
        opt_text = "\n".join(
            f"  {_OPTION_LETTERS[idx]}. {opt}"
            for idx, opt in enumerate(options)
            if idx < len(_OPTION_LETTERS)
        )
        lines.append(
            f"题目 {i}\n"
            f"题型：{q.get('question_type', 'single')}\n"
            f"题干：{q.get('stem', '')}\n"
            f"选项：\n{opt_text}\n"
            f"标准答案：{q.get('answer', '')}\n"
            f"解析：{q.get('explanation', '')}"
        )
    excerpt = (content or "")[:3000]
    questions_text = "\n\n".join(lines)
    return f"""请复核下面 {len(questions)} 道测验题。依据笔记节选与题目自身信息判断：
1. 标准答案是否正确，且与解析一致（解析没有明显与答案矛盾）；
2. 题目是否基于笔记内容、没有凭空编造笔记中不存在的事实。

笔记节选：
{excerpt}

待复核题目：
{questions_text}

只输出 JSON 对象，格式：
{{"reviews": [{{"index": 1, "ok": true, "reason": "简短理由"}}, ...]}}
index 对应题目编号（从 1 开始），ok 为 true 表示通过、false 表示应剔除；reviews 必须覆盖全部 {len(questions)} 题。"""


def parse_judge_result(raw, sample_count: int) -> dict[int, tuple[bool, str]] | None:
    """解析模型判定结果，返回 {1-based index: (ok, reason)}；无法解析返回 None。

    只有明确判定 ok=false 的题才会被剔除；缺失或非法的条目按通过处理，避免误删。
    """
    if not isinstance(raw, dict):
        return None
    items = raw.get("reviews")
    if not isinstance(items, list):
        return None
    verdicts: dict[int, tuple[bool, str]] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        try:
            idx = int(item.get("index"))
        except (TypeError, ValueError):
            continue
        if not 1 <= idx <= sample_count:
            continue
        ok = item.get("ok")
        if ok is None:
            ok = item.get("pass")
        if isinstance(ok, bool):
            verdicts[idx] = (ok, str(item.get("reason") or ""))
    if not verdicts:
        return None
    return verdicts

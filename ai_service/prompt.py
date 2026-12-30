import re

MAX_CONTENT_LENGTH = 12000
CHUNK_SIZE = 3000          # 单块上限
CHUNK_TARGET = 2000        # 目标块大小
CHUNK_OVERLAP = 200        # 块间重叠，避免跨块知识点被截断

_HEADING_RE = re.compile(r'^\s{0,3}#{1,6}\s+')
_SENTENCE_END = re.compile(r'(?<=[。！？；.!?;])')


def _split_long_paragraph(text: str, max_len: int) -> list[str]:
    """把超长段落按句子边界切开，避免在句子中间截断。"""
    sentences = [s for s in _SENTENCE_END.split(text) if s]
    chunks, current = [], ""
    for sentence in sentences:
        if len(current) + len(sentence) > max_len and current:
            chunks.append(current)
            current = sentence
        else:
            current += sentence
    if current:
        chunks.append(current)
    return chunks or [text]


def split_content(
    content: str,
    chunk_size: int = CHUNK_SIZE,
    target: int = CHUNK_TARGET,
    overlap: int = CHUNK_OVERLAP,
) -> list[str]:
    """按 Markdown 标题/段落做语义分块，块间保留少量重叠。

    相比"每 3000 字硬切"，这样能：
    1) 尽量在标题/段落边界处断开，保持知识点完整；
    2) 超长段落按句子边界切，不在句子中间截断；
    3) 相邻块保留 overlap 字符，避免跨块的知识点被切断。
    """
    content = (content or "").strip()
    if not content:
        return []
    if len(content) <= chunk_size:
        return [content]

    # 1) 逐行收集，标题前加空行，形成天然语义边界
    units: list[str] = []
    for line in content.splitlines():
        line = line.rstrip()
        if not line:
            continue
        if _HEADING_RE.match(line) and units:
            units.append("\n\n" + line)
        else:
            units.append(line)

    # 2) 超长行按句子边界再切
    expanded: list[str] = []
    for unit in units:
        if len(unit) > chunk_size:
            expanded.extend(_split_long_paragraph(unit, target))
        else:
            expanded.append(unit)

    # 3) 合并为目标大小的块，相邻块保留重叠
    chunks: list[str] = []
    current = ""
    for unit in expanded:
        separator = "\n" if current else ""
        if len(current) + len(separator) + len(unit) > target and current:
            # 当前块太短（比如只有一行标题）时，跟这个 unit 合并，避免标题单独成块
            if len(current) < 100:
                current = (current + separator + unit).strip()
                continue
            chunks.append(current.strip())
            tail = current[-overlap:] if overlap > 0 else ""
            current = (tail + "\n" + unit).strip()
        else:
            current = (current + separator + unit).strip()
    if current.strip():
        chunks.append(current.strip())

    return chunks


_EXAMPLE_NOTE = """<example_note>
进程是操作系统进行资源分配的基本单位。进程调度算法分为抢占式和非抢占式两大类。
先来先服务（FCFS）是最简单的非抢占式算法，按进程到达顺序分配CPU，但可能导致"护航效应"。
短作业优先（SJF）能最小化平均等待时间，但需要预知作业长度，实际中难以实现。
时间片轮转（RR）是抢占式算法，每个进程分配固定时间片，适合分时系统，但时间片太小会导致频繁上下文切换。
多级反馈队列综合了多种策略，新进程进入最高优先级队列，用完时间片后降级，兼顾了响应时间和吞吐量。
</example_note>"""

_SINGLE_EXAMPLE = """### 单选题示例
{
    "questions": [
        {
            "stem": "以下哪种调度算法属于非抢占式？",
            "options": [
                "时间片轮转（RR）",
                "多级反馈队列",
                "先来先服务（FCFS）",
                "最短剩余时间优先（SRTF）"
            ],
            "answer": "C",
            "explanation": "先来先服务（FCFS）是非抢占式算法，一旦进程获得CPU就会一直运行到完成，不会被中途剥夺。A选项时间片轮转会在时间片用完时强制切换，属于抢占式；B选项多级反馈队列也涉及抢占；D选项SRTF是SJF的抢占式版本。",
            "question_type": "single"
        }
    ]
}"""

_MULTIPLE_EXAMPLE = """### 多选题示例
{
    "questions": [
        {
            "stem": "下列关于进程调度算法的描述，哪些是正确的？",
            "options": [
                "先来先服务（FCFS）属于非抢占式算法",
                "时间片过小时上下文切换开销会增加",
                "短作业优先（SJF）需要预知作业长度",
                "时间片轮转（RR）属于非抢占式算法"
            ],
            "answer": "ABC",
            "explanation": "A、B、C 三项均与笔记内容一致。D 错误：时间片轮转在时间片用完时会强制切换，属于抢占式算法。",
            "question_type": "multiple"
        }
    ]
}"""

_TRUE_FALSE_EXAMPLE = """### 判断题示例
{
    "questions": [
        {
            "stem": "判断正误：时间片轮转（RR）调度中，时间片设置得越小，上下文切换开销通常越大。",
            "options": ["正确", "错误"],
            "answer": "A",
            "explanation": "A 正确：时间片越小，单位时间内切换次数越多，保存与恢复进程上下文的开销随之增加，可能导致吞吐量下降。",
            "question_type": "true_false"
        }
    ]
}"""

_TYPE_NAMES = {
    "single": "单选题",
    "multiple": "多选题",
    "true_false": "判断题",
}


def _build_examples(types) -> str:
    parts = [
        "## 标准示例",
        "以下是一段笔记内容和期望的题目输出，请严格模仿其风格、难度分布、干扰项设计和解析质量：",
        _EXAMPLE_NOTE,
    ]
    if "single" in types:
        parts.append(_SINGLE_EXAMPLE)
    if "multiple" in types:
        parts.append(_MULTIPLE_EXAMPLE)
    if "true_false" in types:
        parts.append(_TRUE_FALSE_EXAMPLE)
    parts.append("请基于以上示例的风格，为下方笔记内容生成题目。")
    return "\n\n".join(parts)


def build_prompt(
    content: str,
    count: int,
    chunk_index: int = 0,
    total_chunks: int = 1,
    knowledge_points: list[str] | None = None,
    type_plan: list[str] | None = None,
    exclude_stems: list[str] | None = None,
) -> str:
    chunk_hint = ""
    if total_chunks > 1:
        chunk_hint = f"\n注意：这是笔记的第 {chunk_index + 1}/{total_chunks} 部分，请仅基于本部分内容出题，不要与其他部分重复。\n"

    kp_hint = ""
    if knowledge_points:
        kp_list = "、".join(knowledge_points)
        kp_hint = (
            f"\n## 知识点标注\n"
            f"本题库包含以下知识点：{kp_list}。\n"
            f"请为每道题标注它考察的知识点，写入 kp 字段；优先使用上面列表中的名称。\n"
        )

    exclude_hint = ""
    if exclude_stems:
        # 只放题干摘要，控制提示词长度；要求换角度、换考点，避免老题重出
        lines = [f"- {s.strip()[:60]}" for s in exclude_stems if s and s.strip()][:40]
        if lines:
            exclude_hint = (
                "\n## 避免与已有题目重复\n"
                "以下题目已经出过，本次不得再出题干相同或考点完全一致的题，请换角度、换知识点出题：\n"
                + "\n".join(lines)
                + "\n"
            )

    plan = list(type_plan) if type_plan else []
    plan = (plan + ["single"] * count)[:count]
    used_types = [t for t in dict.fromkeys(plan)]
    type_desc = "、".join(_TYPE_NAMES.get(t, "单选题") for t in used_types)
    type_hint = ""
    if len(used_types) > 1 or used_types != ["single"]:
        lines = [f"- 第 {i + 1} 题：{_TYPE_NAMES.get(t, '单选题')}" for i, t in enumerate(plan)]
        type_hint = (
            "\n## 题型分配（必须与题目顺序严格一致）\n"
            + "\n".join(lines)
            + "\n\n题型规则：\n"
            "- 单选题：4 个选项，answer 为 A/B/C/D 中的一个字母，question_type 为 single\n"
            "- 多选题：4 个选项，正确答案 2~3 个，answer 为升序拼接的字母串（如 ABD），"
            "question_type 为 multiple；不得出模棱两可或多项可争议的题目\n"
            "- 判断题：options 固定为 [\"正确\", \"错误\"]，题干是可明确判定真假的陈述句，"
            "answer 为 A（正确）或 B（错误），question_type 为 true_false；"
            "陈述必须能在笔记中找到明确依据，禁止出笔记未提及的内容\n"
        )

    return f"""你是一个专业的出题助手。请根据以下笔记内容，生成 {count} 道{type_desc}。{chunk_hint}{kp_hint}{exclude_hint}{type_hint}

## 出题原则

### 1. 难度分层
- 简单题：考察基础事实的识记，答案可直接从原文定位
- 中等题：考察概念的理解与辨析，需要一定的推理判断
- 困难题：考察知识的综合应用与分析，需要跨知识点联想
- 请合理分配三种难度，避免全部集中在同一难度

### 2. 知识点覆盖
- 先通读笔记，识别出其中 {count} 个关键知识点
- 每道题围绕不同的知识点展开，避免多道题考察同一内容

### 3. 干扰项质量
- 错误选项必须看起来"合理但错误"，对未掌握知识的学习者具有迷惑性
- 四个选项的长度、表述风格、具体程度应保持一致
- 禁止使用"以上都对"、"以上都不对"、"A和B都对"等万能选项
- 禁止选项之间存在包含关系（如 A="操作系统"，B="操作系统中的进程调度"）

### 4. 题目多样性
- 避免所有题目都是"以下哪项正确/错误"的单一形式
- 可交替使用"最可能的原因是"、"最合适的解释是"、"体现了什么"等问法

### 5. 解析质量
- 先说明正确答案为什么对，再简要指出关键错误选项的陷阱所在
- 禁止使用"根据原文可知"、"显而易见"等空洞表述

{_build_examples(used_types)}

## 格式要求
- 严格按以下 JSON 格式输出，不要包含任何其他内容（不要用 markdown 代码块包裹，直接输出纯 JSON）
- options 数组中只存选项文本，禁止包含 A. B. C. D. 等前缀标签
- question_type 字段填 single / multiple / true_false，必须与题型分配一致
- answer 字段：单选题为 A~D 单个字母；多选题为 2~3 个升序排列的字母（如 "ABD"）；判断题为 A 或 B
- kp 字段填写该题考察的知识点名称

{{
    "questions": [
        {{
            "stem": "题目内容",
            "options": ["选项内容", "选项内容", "选项内容", "选项内容"],
            "answer": "A",
            "explanation": "解析内容",
            "question_type": "single",
            "kp": "该题考察的知识点"
        }}
    ]
}}

<note_content>
{content}
</note_content>"""


def build_kp_prompt(content: str, max_points: int = 8) -> str:
    return f"""你是一个知识点抽取助手。请从下面的笔记中抽取最多 {max_points} 个核心知识点。

## 要求
- 每个知识点是一个可以独立考察的概念、原理或技能
- name 简短（不超过 20 字），不要带编号
- description 用一句话说明该知识点
- 去重，不要把同一个知识点拆成多条
- 只输出 JSON，不要输出任何其他内容

## 输出格式
{{
  "knowledge_points": [
    {{"name": "知识点名称", "description": "一句话说明"}}
  ]
}}

<note_content>
{content}
</note_content>"""
import asyncio
import difflib
import logging
import threading
from typing import List, Dict
from langchain_openai import ChatOpenAI
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.output_parsers import JsonOutputParser
from decouple import config
from prompt import build_prompt, split_content, build_kp_prompt
from schemas import QuestionItem, QuizOutput, KPOutput, AssignKPOutput, JudgeOutput
from quality import filter_by_quality, log_dropped
from question_types import plan_question_types, VALID_QUESTION_TYPES
from redis_store import publish_progress
from judge import pick_sample_indices, build_judge_prompt, parse_judge_result

logger = logging.getLogger(__name__)

USE_MOCK = config('USE_MOCK', default='false').lower() == 'true'
# 运行时 LLM-as-judge 抽检：每次生成后抽查最多 JUDGE_SAMPLE_MAX 道题复核答案与解析
JUDGE_ENABLED = config('JUDGE_ENABLED', default='true').lower() == 'true'
JUDGE_SAMPLE_MAX = config('JUDGE_SAMPLE_MAX', default=2, cast=int)
# 单次生成的最大输出 token：10 题带长解析时 4000 容易截断导致 JSON 解析失败
LLM_MAX_TOKENS = config('LLM_MAX_TOKENS', default=8000, cast=int)
_llm_client = None
_llm_client_lock = threading.Lock()


def _get_llm_client():
    global _llm_client
    if _llm_client is None:
        with _llm_client_lock:
            if _llm_client is None:
                _llm_client = ChatOpenAI(
                    model=config('LLM_MODEL', default='deepseek-v4-flash'),
                    api_key=config('LLM_API_KEY'),
                    base_url=config('LLM_BASE_URL', default='https://api.deepseek.com'),
                    temperature=0.4,
                    max_completion_tokens=LLM_MAX_TOKENS,
                    timeout=config('LLM_TIMEOUT', default=60, cast=int),
                )
    return _llm_client


def _resolve_type_plan(count: int, question_types=None, type_plan=None) -> list[str]:
    """优先使用逐题题型计划（精确分布）；否则按题型集合轮询展开。"""
    plan = list(type_plan or [])
    if len(plan) == count and all(t in VALID_QUESTION_TYPES for t in plan):
        return plan
    return plan_question_types(count, question_types)


def _generate_mock_questions(content: str, count: int, question_types: list[str] | None = None,
                             type_plan: list[str] | None = None) -> List[Dict]:
    logger.warning("当前使用模拟模式生成题目（USE_MOCK=true）")
    plan = _resolve_type_plan(count, question_types, type_plan)
    mock_questions = []
    for i, qtype in enumerate(plan, 1):
        if qtype == "true_false":
            q = {
                "stem": f"判断正误：根据笔记内容，第 {i} 条模拟陈述是否正确？",
                "options": ["正确", "错误"],
                "answer": "A",
                "explanation": f"这是第 {i} 道判断题的模拟解析。",
                "question_type": "true_false",
            }
        elif qtype == "multiple":
            q = {
                "stem": f"根据笔记内容，第 {i} 道模拟多选题有哪些正确说法？",
                "options": ["选项一", "选项二", "选项三", "选项四"],
                "answer": "AB",
                "explanation": f"这是第 {i} 道多选题的模拟解析。",
                "question_type": "multiple",
            }
        else:
            q = {
                "stem": f"根据笔记内容，第 {i} 道模拟题是什么？",
                "options": ["选项一", "选项二", "选项三", "选项四"],
                "answer": "A",
                "explanation": f"这是第 {i} 道模拟题的解析。",
                "question_type": "single",
            }
        mock_questions.append(q)
    return mock_questions


async def _generate_from_chunk(content: str, count: int, chunk_index: int, total_chunks: int,
                               knowledge_points: list[str] | None = None,
                               type_plan: list[str] | None = None,
                               exclude_stems: list[str] | None = None) -> List[Dict]:
    """对单个文本块生成题目"""
    prompt_text = build_prompt(content, count, chunk_index, total_chunks, knowledge_points,
                               type_plan, exclude_stems)
    logger.info(f"Chunk {chunk_index+1}/{total_chunks} Prompt 长度: {len(prompt_text)} 字符")

    parser = JsonOutputParser(pydantic_object=QuizOutput)

    prompt = ChatPromptTemplate.from_messages([
        ("system", "你是一个严格的出题系统，只输出 JSON 对象，不输出任何其他内容。\n\n{format_instructions}"),
        ("human", "{input}")
    ])

    chain = prompt | _get_llm_client().with_config({
        "metadata": {"run_name": "generate_quiz"}
    }) | parser

    max_retries = 3
    for attempt in range(max_retries):
        try:
            result = await asyncio.wait_for(
                asyncio.to_thread(
                    chain.invoke,
                    {
                        "input": prompt_text,
                        "format_instructions": parser.get_format_instructions()
                    }
                ),
                timeout=config('LLM_TIMEOUT', default=60, cast=int) + 30
            )
            questions = result['questions']
            logger.info(f"Chunk {chunk_index+1} 成功生成 {len(questions)} 道题目")

            if len(questions) < count and attempt < max_retries - 1:
                logger.warning(
                    f"Chunk {chunk_index+1} 生成数量不足：期望 {count} 道，实际 {len(questions)} 道，"
                    f"第 {attempt + 1} 次重试..."
                )
                continue

            if len(questions) < count:
                logger.warning(
                    f"Chunk {chunk_index+1} 生成数量不足：期望 {count} 道，实际 {len(questions)} 道，"
                    f"已重试 {max_retries} 次仍不足"
                )
            return questions

        except Exception as e:
            logger.error(f"Chunk {chunk_index+1} 生成失败（第 {attempt + 1}/{max_retries} 次）: {e}")
            if attempt < max_retries - 1:
                await asyncio.sleep(2 ** attempt)
            else:
                raise RuntimeError(f"Chunk {chunk_index+1} 在 {max_retries} 次尝试后仍无法生成有效题目。")


def _deduplicate_questions(questions: list[dict], similarity_threshold: float = 0.7) -> list[dict]:
    """题干去重：移除高度相似的题目，使用 SequenceMatcher 计算相似度"""
    if len(questions) <= 1:
        return questions
    result = []
    for q in questions:
        stem = q['stem'].strip()
        is_dup = False
        for existing in result:
            existing_stem = existing['stem'].strip()
            if stem in existing_stem or existing_stem in stem:
                is_dup = True
                break
            # 使用 SequenceMatcher 计算整体相似度（比单纯字符集重叠更准确）
            matcher = difflib.SequenceMatcher(None, stem, existing_stem)
            ratio = matcher.ratio()
            if ratio >= similarity_threshold:
                is_dup = True
                break
        if not is_dup:
            result.append(q)
    if len(result) < len(questions):
        logger.info(f"去重：{len(questions)} → {len(result)} 道题目")
    return result


async def extract_knowledge_points(content: str, max_points: int = 8) -> List[Dict]:
    """从笔记中抽取知识点，返回 [{"name":..., "description":...}]。"""
    if USE_MOCK:
        return [{"name": "示例知识点", "description": "模拟模式生成的知识点"}]

    parser = JsonOutputParser(pydantic_object=KPOutput)
    prompt = ChatPromptTemplate.from_messages([
        ("system", "你是一个只输出 JSON 的知识点抽取助手。\n\n{format_instructions}"),
        ("human", "{input}")
    ])
    chain = prompt | _get_llm_client().with_config({
        "metadata": {"run_name": "extract_kp"}
    }) | parser

    prompt_text = build_kp_prompt(content, max_points)
    result = await asyncio.wait_for(
        asyncio.to_thread(
            chain.invoke,
            {
                "input": prompt_text,
                "format_instructions": parser.get_format_instructions()
            }
        ),
        timeout=config('LLM_TIMEOUT', default=60, cast=int) + 30
    )
    return result.get('knowledge_points', [])


async def assign_knowledge_points(questions: List[str], knowledge_points: List[str]) -> List[str]:
    """批量补标：给定候选知识点与题干，返回与题干一一对应的知识点名称。

    模型未按提示在每题输出 kp 时（例如题量较大），用这一次额外调用兜底，
    避免题目入库后没有任何知识点关联、掌握度永远不更新。
    """
    if not questions or not knowledge_points:
        return [""] * len(questions)
    if USE_MOCK:
        return [knowledge_points[0]] * len(questions)

    kp_list = "、".join(knowledge_points)
    numbered = "\n".join(f"{i + 1}. {q}" for i, q in enumerate(questions))
    prompt_text = (
        f"下面是一组测验题目（单选/多选/判断）的题干，以及本题库覆盖的知识点列表。\n"
        f"知识点列表：{kp_list}\n\n"
        f"请为每道题标注它考察的知识点，必须从上面的列表中选择原文名称；"
        f"确实无法判断时输出空字符串。\n"
        f"输出 JSON：{{\"labels\": [\"与题干顺序一致的知识点名称\", ...]}}，"
        f"labels 的数量必须等于 {len(questions)}。\n\n"
        f"题目：\n{numbered}"
    )

    parser = JsonOutputParser(pydantic_object=AssignKPOutput)
    prompt = ChatPromptTemplate.from_messages([
        ("system", "你是一个只输出 JSON 的知识点标注助手。\n\n{format_instructions}"),
        ("human", "{input}")
    ])
    chain = prompt | _get_llm_client().with_config({
        "metadata": {"run_name": "assign_kp"}
    }) | parser

    try:
        result = await asyncio.wait_for(
            asyncio.to_thread(
                chain.invoke,
                {"input": prompt_text, "format_instructions": parser.get_format_instructions()}
            ),
            timeout=config('LLM_TIMEOUT', default=60, cast=int) + 30
        )
    except Exception as e:
        logger.warning(f"知识点补标失败，保留空标注: {e}")
        return [""] * len(questions)

    labels = result.get("labels", []) if isinstance(result, dict) else []
    labels = [str(x).strip() for x in labels][:len(questions)]
    labels += [""] * (len(questions) - len(labels))
    allowed = set(knowledge_points)
    fixed = [lab if lab in allowed else "" for lab in labels]
    logger.info("知识点补标完成：%s/%s 道题有标注", sum(1 for x in fixed if x), len(questions))
    return fixed


async def _fill_missing_kp(questions: List[Dict], knowledge_points: List[str] | None) -> List[Dict]:
    """给缺少 kp 的题目补标（保持顺序与原有 kp 不变）。"""
    if not questions or not knowledge_points:
        return questions
    missing_idx = [i for i, q in enumerate(questions) if not (q.get('kp') or '').strip()]
    if not missing_idx:
        return questions
    labels = await assign_knowledge_points([questions[i]['stem'] for i in missing_idx],
                                           knowledge_points)
    for idx, label in zip(missing_idx, labels):
        if label:
            questions[idx]['kp'] = label
    return questions


def _balance_by_kp(questions: list[dict], count: int) -> list[dict]:
    """跨块知识点均衡：按 kp 分组后轮询取题，避免同一知识点连续占满题位。"""
    if len(questions) <= 1 or count <= 0:
        return questions[:count]
    groups: dict[str, list[dict]] = {}
    order: list[str] = []
    no_kp: list[dict] = []
    for q in questions:
        kp = (q.get('kp') or '').strip().lower()
        if not kp:
            no_kp.append(q)
            continue
        if kp not in groups:
            groups[kp] = []
            order.append(kp)
        groups[kp].append(q)
    if len(groups) <= 1:
        return questions[:count]
    result: list[dict] = []
    idx = 0
    while len(result) < count:
        added = False
        for kp in order:
            bucket = groups[kp]
            if idx < len(bucket):
                result.append(bucket[idx])
                added = True
                if len(result) >= count:
                    break
        if not added:
            break
        idx += 1
    if len(result) < count and no_kp:
        result.extend(no_kp[:count - len(result)])
    return result


async def _review_and_filter(questions: list[dict], content: str) -> list[dict]:
    """运行时抽检：抽取少量题目交 LLM 复核，剔除答案/解析不自洽的题。

    抽检调用或解析失败时直接返回原题，不影响出题主流程。
    """
    if not questions or not JUDGE_ENABLED or JUDGE_SAMPLE_MAX <= 0:
        return questions
    sampled_idx = pick_sample_indices(len(questions), JUDGE_SAMPLE_MAX)
    if not sampled_idx:
        return questions
    sample = [questions[i] for i in sampled_idx]
    prompt_text = build_judge_prompt(content, sample)
    parser = JsonOutputParser(pydantic_object=JudgeOutput)
    prompt = ChatPromptTemplate.from_messages([
        ("system", "你是一个严格的题目审核员，只输出 JSON 对象。\n\n{format_instructions}"),
        ("human", "{input}"),
    ])
    chain = prompt | _get_llm_client().with_config({
        "metadata": {"run_name": "judge_questions"}
    }) | parser
    try:
        raw = await asyncio.wait_for(
            asyncio.to_thread(
                chain.invoke,
                {"input": prompt_text, "format_instructions": parser.get_format_instructions()}
            ),
            timeout=config('LLM_TIMEOUT', default=60, cast=int) + 30
        )
    except Exception as e:
        logger.warning(f"运行时抽检失败（跳过，不影响出题）: {e}")
        return questions

    verdicts = parse_judge_result(raw, len(sample))
    if verdicts is None:
        logger.warning("运行时抽检输出无法解析，跳过")
        return questions
    failed = {
        sampled_idx[pos - 1]: reason
        for pos, (ok, reason) in verdicts.items()
        if not ok
    }
    if not failed:
        logger.info(f"运行时抽检通过：抽查 {len(sample)} 题")
        return questions
    for i, reason in failed.items():
        logger.info(f"运行时抽检剔除：{questions[i].get('stem', '')[:30]} | {reason}")
    return [q for i, q in enumerate(questions) if i not in failed]


async def generate_quiz_questions(content: str, count: int,
                                  knowledge_points: list[str] | None = None,
                                  question_types: list[str] | None = None,
                                  exclude_stems: list[str] | None = None,
                                  type_plan: list[str] | None = None,
                                  progress_quiz_id: int | None = None) -> List[Dict]:
    """生成题目。

    不再使用结果缓存：每次「生成测验」都应产出新题（幂等由 Django 层的
    Idempotency-Key 保证）；已有题干通过 exclude_stems 提示模型避开。
    传了 progress_quiz_id 时会向 Django 的 SSE 频道发布「已生成 x/N 题」进度。
    """
    plan = _resolve_type_plan(count, question_types, type_plan)
    if USE_MOCK:
        return _generate_mock_questions(content, count, question_types, plan)

    async def _report(done: int, message: str) -> None:
        if not progress_quiz_id:
            return
        await publish_progress(int(progress_quiz_id), {
            'stage': 'generating',
            'done': max(0, min(done, count)),
            'total': count,
            'message': message,
        })

    chunks = split_content(content)
    used_stems = list(exclude_stems or [])
    all_questions: list[dict] = []

    if len(chunks) == 1:
        produced = await _generate_from_chunk(
            chunks[0], count, 0, 1, knowledge_points, plan, used_stems
        )
        all_questions.extend(produced)
        await _report(len(produced), f'已生成 {len(produced)}/{count} 题，正在质量校验')
    else:
        logger.info(f"笔记过长（{len(content)} 字符），已切分为 {len(chunks)} 块，使用 Map-Reduce 模式生成")
        questions_per_chunk = count // len(chunks)
        remainder = count % len(chunks)
        tasks = []
        offset = 0
        produced_total = 0
        for i, chunk in enumerate(chunks):
            chunk_count = questions_per_chunk + (1 if i < remainder else 0)
            if chunk_count == 0:
                continue
            chunk_plan = plan[offset:offset + chunk_count]

            async def run_chunk(_chunk=chunk, _idx=i, _cnt=chunk_count, _plan=chunk_plan):
                nonlocal produced_total
                res = await _generate_from_chunk(
                    _chunk, _cnt, _idx, len(chunks), knowledge_points, _plan, used_stems
                )
                produced_total += len(res)
                await _report(produced_total, f'已完成 {_idx + 1}/{len(chunks)} 个分块，累计生成 {produced_total} 题')
                return res

            tasks.append(run_chunk())
            offset += chunk_count

        chunk_results = await asyncio.gather(*tasks, return_exceptions=True)
        failed_chunks = 0
        for i, result_chunk in enumerate(chunk_results):
            if isinstance(result_chunk, Exception):
                logger.error(f"Chunk {i} 生成失败（已跳过，不影响其他块）: {result_chunk}")
                failed_chunks += 1
                continue
            all_questions.extend(result_chunk)
        if failed_chunks > 0:
            logger.warning(f"Map-Reduce: {failed_chunks}/{len(chunks)} 个块失败，已跳过")

    all_questions = _deduplicate_questions(all_questions)
    all_questions, dropped = filter_by_quality(all_questions)
    log_dropped(dropped, logger)

    # 分块失败 / 质量门控剔除后题目不足：用已生成题干作为 exclude_stems 补一轮差额
    if len(all_questions) < count:
        deficit = count - len(all_questions)
        logger.info(f"题目不足（{len(all_questions)}/{count}），补生成 {deficit} 道")
        retry_chunk = chunks[len(all_questions) % len(chunks)]
        extra = await _generate_from_chunk(
            retry_chunk, deficit, 0, 1, knowledge_points,
            plan_question_types(deficit, question_types),
            used_stems + [q.get('stem', '') for q in all_questions],
        )
        all_questions.extend(extra)
        all_questions = _deduplicate_questions(all_questions)
        all_questions, dropped = filter_by_quality(all_questions)
        log_dropped(dropped, logger)
        await _report(len(all_questions), f'已补齐生成 {len(all_questions)}/{count} 题')

    result = _balance_by_kp(all_questions, count)
    # 运行时抽检：剔除答案与解析自洽性有问题的题（抽检异常不影响出题）
    result = await _review_and_filter(result, content)
    result = await _fill_missing_kp(result, knowledge_points)
    logger.info(f"出题完成，共生成 {len(result)} 道题目（{len(chunks)} 块）")
    return result

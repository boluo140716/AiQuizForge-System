import asyncio
import difflib
import hashlib
import json
import logging
import threading
from typing import List, Dict
from langchain_openai import ChatOpenAI
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.output_parsers import JsonOutputParser
from decouple import config
from prompt import build_prompt, split_content, build_kp_prompt
from schemas import QuestionItem, QuizOutput, KPOutput, AssignKPOutput
from redis_store import cache_get, cache_set
from quality import filter_by_quality, log_dropped
from question_types import normalize_question_types, plan_question_types

logger = logging.getLogger(__name__)

USE_MOCK = config('USE_MOCK', default='false').lower() == 'true'
_llm_client = None
_llm_client_lock = threading.Lock()

# 缓存 TTL（秒）：同一篇笔记 + 相同题数在 TTL 内命中，避免重复调用大模型。
# 缓存存 Redis（多副本共享），键形如 llm:cache:{md5}。
_CACHE_TTL = 300

def _cache_key(content: str, count: int, knowledge_points: list[str] | None = None,
               question_types: list[str] | None = None) -> str:
    # 知识点列表与题型配置都参与缓存键：否则同一笔记不同配置会命中旧缓存
    kp_part = "|".join(knowledge_points or [])
    types_part = "|".join(normalize_question_types(question_types))
    return "llm:cache:" + hashlib.md5(f"{content}_{count}_{kp_part}_{types_part}".encode()).hexdigest()

async def _cache_get(content: str, count: int, knowledge_points: list[str] | None = None,
                     question_types: list[str] | None = None) -> list[dict] | None:
    raw = await cache_get(_cache_key(content, count, knowledge_points, question_types))
    if raw is None:
        return None
    try:
        data = json.loads(raw)
    except Exception:
        logger.warning("缓存内容解析失败，忽略本次缓存")
        return None
    logger.info(f"缓存命中，直接返回 {len(data)} 道题目")
    return data

async def _cache_set(content: str, count: int, data: list[dict], knowledge_points: list[str] | None = None,
                     question_types: list[str] | None = None):
    await cache_set(
        _cache_key(content, count, knowledge_points, question_types),
        json.dumps(data, ensure_ascii=False),
        _CACHE_TTL,
    )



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
                    max_completion_tokens=4000,
                    timeout=config('LLM_TIMEOUT', default=60, cast=int),
                )
    return _llm_client


def _generate_mock_questions(content: str, count: int, question_types: list[str] | None = None) -> List[Dict]:
    logger.warning("当前使用模拟模式生成题目（USE_MOCK=true）")
    plan = plan_question_types(count, question_types)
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
                               type_plan: list[str] | None = None) -> List[Dict]:
    """对单个文本块生成题目"""
    prompt_text = build_prompt(content, count, chunk_index, total_chunks, knowledge_points, type_plan)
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
        f"下面是一组单项选择题的题干，以及本题库覆盖的知识点列表。\n"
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


async def generate_quiz_questions(content: str, count: int,
                                  knowledge_points: list[str] | None = None,
                                  question_types: list[str] | None = None) -> List[Dict]:
    if USE_MOCK:
        return _generate_mock_questions(content, count, question_types)

    cached = await _cache_get(content, count, knowledge_points, question_types)
    if cached is not None:
        return cached

    type_plan = plan_question_types(count, question_types)
    chunks = split_content(content)

    if len(chunks) == 1:
        result = await _generate_from_chunk(chunks[0], count, 0, 1, knowledge_points, type_plan)
        result, dropped = filter_by_quality(result)
        log_dropped(dropped, logger)
        # 模型可能没在每题输出 kp：补标后再入库/缓存，避免题目失去知识点关联
        result = await _fill_missing_kp(result, knowledge_points)
        if result:
            await _cache_set(content, count, result, knowledge_points, question_types)
        return result

    logger.info(f"笔记过长（{len(content)} 字符），已切分为 {len(chunks)} 块，使用 Map-Reduce 模式生成")

    questions_per_chunk = count // len(chunks)
    remainder = count % len(chunks)

    tasks = []
    offset = 0
    for i, chunk in enumerate(chunks):
        chunk_count = questions_per_chunk + (1 if i < remainder else 0)
        if chunk_count == 0:
            continue
        tasks.append(_generate_from_chunk(
            chunk, chunk_count, i, len(chunks), knowledge_points,
            type_plan[offset:offset + chunk_count],
        ))
        offset += chunk_count

    chunk_results = await asyncio.gather(*tasks, return_exceptions=True)

    all_questions = []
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
    result = all_questions[:count]
    result = await _fill_missing_kp(result, knowledge_points)
    if result:
        await _cache_set(content, count, result, knowledge_points, question_types)
    logger.info(f"Map-Reduce 完成，共生成 {len(result)} 道题目（{len(chunks)} 块并发）")
    return result

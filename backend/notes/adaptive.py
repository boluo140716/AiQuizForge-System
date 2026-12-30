"""自适应选题：按知识点掌握度（最近发展区）挑选题目。

选题采用「一次预聚合 + 覆盖集合倒排索引 + 懒更新最大堆」的增量贪心：
静态特征（知识点、掌握度、错题/冷却标记）只计算一次；每轮选中一题后，
只重算受该主知识点覆盖变化影响的候选选题分，保持与逐轮全量重算等价。
"""
import heapq
import logging
import random
from collections import defaultdict

from django.core.cache import cache

from notes.models import KnowledgePoint, Question, UserKPMastery, WrongQuestion
from notes.scoring import (
    DEFAULT_MASTERY, OBSERVED_CONFIDENCE, ZPD_FLOOR,
    question_score, zpd_factor,
)

logger = logging.getLogger(__name__)

# 错题加权：在最近发展区与覆盖奖励之外，适度提高曾答错题目的入选优先级
WRONG_BONUS = 0.2
# 近期组卷软冷却：降低刚练过原题的入选分，题池较小时仍可被选中
RECENT_PENALTY = 0.35
RECENT_HISTORY_SIZE = 40
RECENT_TTL_SECONDS = 86400

FOCUS_PRESETS = {
    "balanced": {"label": "综合均衡", "target": 0.5, "coverage_weight": 0.3, "wrong_bonus": 0.2},
    "weak": {"label": "薄弱巩固", "target": 0.35, "coverage_weight": 0.1, "wrong_bonus": 0.2},
    "wrong": {"label": "错题优先", "target": 0.5, "coverage_weight": 0.15, "wrong_bonus": 0.6},
}


def _recent_cache_key(user):
    return f"adaptive:recent:{user.id}"


def _mastery_map(user):
    return dict(
        UserKPMastery.objects.filter(user=user).values_list("kp_id", "p_mastery")
    )


def _wrong_origin_ids(user):
    """用户错题对应的原始题目标识集合（练习卷副本题统一折算到原题）。"""
    rows = WrongQuestion.objects.filter(user=user).select_related("question").values_list(
        "question__origin_id", "question_id"
    )
    return {origin_id or question_id for origin_id, question_id in rows}


def _recent_origin_ids(user):
    """读取最近组卷抽中的原始题 ID（软冷却用）；缓存异常不阻断组卷。"""
    try:
        return set(cache.get(_recent_cache_key(user)) or [])
    except Exception as e:
        logger.warning("读取自适应近期组卷记录失败: %s", e)
        return set()


def _remember_selected(user, selected):
    """记录本次抽中的原始题 ID，只保留最近 40 条，有效期 24 小时。"""
    try:
        key = _recent_cache_key(user)
        previous = list(cache.get(key) or [])
        current = [q.origin_id or q.id for q in selected]
        merged = (previous + current)[-RECENT_HISTORY_SIZE:]
        cache.set(key, merged, RECENT_TTL_SECONDS)
    except Exception as e:
        logger.warning("写入自适应近期组卷记录失败: %s", e)


def covered_kp_details(user, kp_ids):
    """覆盖知识点详情：ID、名称与当前 BKT 掌握度（供前端展示与接口留痕）。"""
    ids = sorted(set(kp_ids))
    if not ids:
        return []
    names = dict(
        KnowledgePoint.objects.filter(id__in=ids).values_list("id", "name")
    )
    mastery = _mastery_map(user)
    return [
        {
            "kp_id": kp_id,
            "kp_name": names.get(kp_id, f"知识点#{kp_id}"),
            "mastery": round(mastery.get(kp_id, DEFAULT_MASTERY), 3),
            "observed": kp_id in mastery,
        }
        for kp_id in ids
    ]


def _candidate_features(question, mastery, wrong_origin_ids, recent_ids, preset):
    """预聚合单题静态特征：只读取一次知识点关联与错题/冷却标记。"""
    links = list(question.kp_links.all())
    kp_ids = [link.kp_id for link in links]
    target = preset["target"]

    kp_details = []
    local_mastery = {}
    for link in links:
        observed = link.kp_id in mastery
        p = mastery.get(link.kp_id, DEFAULT_MASTERY)
        local_mastery[link.kp_id] = p
        kp_details.append({
            "kp_id": link.kp_id,
            "kp_name": link.kp.name,
            "mastery": round(p, 3),
            "observed": observed,
            "zpd": round(zpd_factor(p, target), 3),
        })

    # 主导知识点：只按 ZPD×置信度选，不受覆盖奖励影响，用于主知识点覆盖统计
    primary_kp = None
    primary_val = -1.0
    for d in kp_details:
        val = max(d["zpd"], ZPD_FLOOR) * (1.0 if d["observed"] else OBSERVED_CONFIDENCE)
        if val > primary_val:
            primary_kp, primary_val = d["kp_id"], val

    canonical_id = question.origin_id or question.id
    is_wrong = canonical_id in wrong_origin_ids
    recently_practiced = canonical_id in recent_ids

    wrong_bonus = 0.0
    if is_wrong:
        avg_p = (
            sum(d["mastery"] for d in kp_details) / len(kp_details)
            if kp_details else DEFAULT_MASTERY
        )
        # 掌握度回升后错题加权自然衰减，避免已掌握的旧错题长期霸占题池
        wrong_bonus = preset["wrong_bonus"] * (1.0 - min(1.0, avg_p))

    observed_kps = [d for d in kp_details if d["observed"]]
    tail_reasons = []
    if any(d["zpd"] >= 0.5 for d in observed_kps):
        tail_reasons.append("最近发展区匹配")
    elif observed_kps and any(d["zpd"] < 0.25 for d in observed_kps):
        tail_reasons.append("薄弱知识点补强")

    return {
        "origin_id": canonical_id,
        "kp_ids": kp_ids,
        "mastery": local_mastery,
        "kp_details": kp_details,
        "primary_kp_id": primary_kp,
        "is_wrong": is_wrong,
        "wrong_bonus": wrong_bonus,
        "recently_practiced": recently_practiced,
        "tail_reasons": tail_reasons,
    }


def _evaluate_features(features, covered_kp_ids, preset):
    """按当前覆盖集合计算选题分与可解释依据（纯内存，无数据库访问）。"""
    score = question_score(
        features["mastery"], features["kp_ids"], covered_kp_ids,
        target=preset["target"],
        coverage_weight=preset["coverage_weight"],
        multi_kp_agg="mean",
        observed_confidence=OBSERVED_CONFIDENCE,
        zpd_floor=ZPD_FLOOR,
    )

    reasons = []
    if features["is_wrong"] and features["wrong_bonus"] >= 0.05:
        score += features["wrong_bonus"]
        reasons.append("错题巩固")
    if any(kp_id not in covered_kp_ids for kp_id in features["kp_ids"]):
        reasons.append("覆盖新知识点")
    reasons.extend(features["tail_reasons"])
    if not reasons:
        reasons.append("冷启动探索")
    if features["recently_practiced"]:
        score -= RECENT_PENALTY

    return {
        "origin_id": features["origin_id"],
        "score": round(score, 3),
        "primary_kp_id": features["primary_kp_id"],
        "kp_details": features["kp_details"],
        "reasons": reasons,
        "recently_practiced": features["recently_practiced"],
        "is_wrong": features["is_wrong"],
    }


def _score_candidate(question, mastery, covered_kp_ids, wrong_origin_ids,
                     recent_ids, preset):
    """计算单题选题分与可解释依据（兼容逐题调用，供单测与调试使用）。"""
    features = _candidate_features(question, mastery, wrong_origin_ids, recent_ids, preset)
    return _evaluate_features(features, covered_kp_ids, preset)


def select_adaptive_questions(user, *, note=None, notebook=None, count=5,
                              focus="balanced", question_types=None,
                              record_recent=True):
    """增量贪心选择：优先掌握度接近目标区的 KP，覆盖不同主知识点并软冷却近期已练题。

    返回 (选中的题目列表, 覆盖到的主 kp_id 集合)。每题的选题依据挂在
    `question._adaptive_selection`，供接口返回给前端展示。
    """
    preset = FOCUS_PRESETS.get(focus, FOCUS_PRESETS["balanced"])

    # 只从原始题（origin 为空）选题：临时练习卷副本题不进入候选池，
    # 避免重复题干、缺失知识点关联或反复抽到最新副本。
    qs = (
        Question.objects.filter(
            quiz__user=user, quiz__status="completed", origin__isnull=True
        )
        .prefetch_related("kp_links__kp")
        .order_by("-id")
    )
    if note is not None:
        qs = qs.filter(quiz__note=note)
    if notebook is not None:
        qs = qs.filter(quiz__note__notebook_id=notebook.id)
    if question_types:
        qs = qs.filter(question_type__in=question_types)

    # 按题干去重（重练/多次生成可能产生副本）
    seen = set()
    candidates = []
    for q in qs:
        key = (q.stem or "").strip()
        if key in seen:
            continue
        seen.add(key)
        candidates.append(q)

    # 同分随机化，避免退化成按 -id 固定顺序抽题；随机顺序即堆的 tie-break 序号
    random.shuffle(candidates)

    mastery = _mastery_map(user)
    wrong_origin_ids = _wrong_origin_ids(user)
    recent_ids = _recent_origin_ids(user)

    # 一次预聚合所有静态特征，后续只按覆盖集合增量重算
    features = [
        _candidate_features(q, mastery, wrong_origin_ids, recent_ids, preset)
        for q in candidates
    ]
    covered = set()
    details = [_evaluate_features(f, covered, preset) for f in features]
    scores = [d["score"] for d in details]

    # 倒排索引：新增一个已覆盖主知识点时，只影响包含该知识点的候选
    kp_to_indices = defaultdict(list)
    for idx, f in enumerate(features):
        for kp_id in set(f["kp_ids"]):
            kp_to_indices[kp_id].append(idx)

    # 懒更新最大堆：(-score, 随机序, 候选下标)，与「逐轮全量稳定排序」结果等价
    heap = [(-scores[i], i, i) for i in range(len(candidates))]
    heapq.heapify(heap)
    chosen = set()
    selected = []

    while len(selected) < count and heap:
        neg_score, _, idx = heapq.heappop(heap)
        if idx in chosen or abs(-neg_score - scores[idx]) > 1e-9:
            continue  # 已选或过期条目
        detail, question = details[idx], candidates[idx]
        question._adaptive_selection = detail
        selected.append(question)
        chosen.add(idx)

        primary_kp = detail["primary_kp_id"]
        if primary_kp is not None and primary_kp not in covered:
            covered.add(primary_kp)
            for affected in kp_to_indices.get(primary_kp, ()):
                if affected in chosen:
                    continue
                d = _evaluate_features(features[affected], covered, preset)
                details[affected] = d
                scores[affected] = d["score"]
                heapq.heappush(heap, (-scores[affected], affected, affected))

    if record_recent and selected:
        _remember_selected(user, selected)

    return selected, covered

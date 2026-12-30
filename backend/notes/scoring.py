"""自适应选题打分（纯函数，不依赖 Django）。

默认参数与 `backend/scripts/simulate_e2.py` 的实验口径一致；生产选题
（`notes/adaptive.py`）显式传入观测置信度、多知识点聚合方式与 zpd 底分，
在不改动离线实验结果的前提下修正打分退化问题。
"""
DEFAULT_MASTERY = 0.30
TARGET_MASTERY = 0.5
OBSERVED_CONFIDENCE = 0.30  # 无 BKT 观测记录的知识点按 0.3 置信度折算
ZPD_FLOOR = 0.05            # zpd 底分，避免远离目标时全部题同分 0


def zpd_factor(p: float, target: float = TARGET_MASTERY) -> float:
    """最近发展区因子：掌握度越接近 target，分数越高（0.5 -> 1，0/1 -> 0）。"""
    return max(0.0, 1.0 - abs(p - target) * 2.0)


def kp_score(kp_masteries: dict, kp_id, covered_kp_ids,
             default: float = DEFAULT_MASTERY,
             target: float = TARGET_MASTERY,
             coverage_weight: float = 0.3,
             observed_confidence: float = 1.0,
             zpd_floor: float = 0.0) -> float:
    """单个知识点的选题分：ZPD 匹配度 + 未覆盖奖励。

    observed_confidence < 1 时，未观测（无 BKT 记录）的知识点按置信度折减，
    避免冷启动假设值压过已确认的薄弱知识点。
    """
    observed = kp_id in kp_masteries
    p = kp_masteries.get(kp_id, default)
    confidence = 1.0 if observed else observed_confidence
    zpd = max(zpd_factor(p, target), zpd_floor) * confidence
    coverage = 1.0 if kp_id not in covered_kp_ids else 0.0
    return (1.0 - coverage_weight) * zpd + coverage_weight * coverage


def question_score(kp_masteries: dict, kp_ids, covered_kp_ids,
                   default: float = DEFAULT_MASTERY,
                   target: float = TARGET_MASTERY,
                   coverage_weight: float = 0.3,
                   *,
                   multi_kp_agg: str = "max",
                   observed_confidence: float = 1.0,
                   zpd_floor: float = 0.0) -> float:
    """一道题的得分：掌握度接近 target 优先，同时奖励未覆盖的知识点。

    coverage_weight 越大越鼓励"覆盖新知识点"；越小越专注"最近发展区"。
    multi_kp_agg='mean' 时对题内多个知识点取均值，避免一题含单个 ZPD
    知识点就拿到满分；默认 'max' 保持 E2 离线实验口径不变。
    """
    if not kp_ids:
        return 0.1  # 没打标签的题，低优先级

    values = [
        kp_score(kp_masteries, kp_id, covered_kp_ids,
                 default=default, target=target,
                 coverage_weight=coverage_weight,
                 observed_confidence=observed_confidence,
                 zpd_floor=zpd_floor)
        for kp_id in kp_ids
    ]
    if multi_kp_agg == "mean":
        return sum(values) / len(values)
    return max(values)

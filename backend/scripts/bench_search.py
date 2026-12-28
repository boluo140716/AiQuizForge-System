# -*- coding: utf-8 -*-
"""E3 补充实验：笔记检索的 LIKE 与 FULLTEXT 性能对比（在 backend 容器内运行）。

设计要点（避免把基准做成"全表命中"的假象）：
1. 数据集 3000 条中文笔记；其中约 1% 的笔记含"低命中率关键词"（如量子纠缠、
   拓扑绝缘体），其余为高频主题词（死锁、进程调度等）；
2. 计时复刻 DRF 分页的真实开销：`count()` + 取前 10 条（分页会先 COUNT）；
3. 每个关键词先预热 2 次，再测 20 次，报告均值与 P95；
4. 同时记录命中条数，说明选择性。

用法（容器内）：python scripts/bench_search.py
"""

import os
import random
import statistics
import sys
import time
from datetime import datetime

import django

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.contrib.auth import get_user_model  # noqa: E402
from django.db.models import Q  # noqa: E402

from notes.models import Note, Notebook  # noqa: E402

N_NOTES = 3000
# 选择性梯度：低命中率（约 1%）、中（约 5%）、高（约 27%）
RARE_KEYWORDS = ["量子纠缠", "拓扑绝缘体", "费米子"]
COMMON_KEYWORDS = ["死锁"]
REPEAT = 30
WARMUP = 2

TOPICS = [
    "死锁的四个必要条件是互斥、占有并等待、不可抢占与循环等待",
    "进程调度算法包括先来先服务、短作业优先、时间片轮转与多级反馈队列",
    "数据库事务具有原子性、一致性、隔离性与持久性四个特性",
    "TCP 三次握手用于建立连接，四次挥手用于释放连接",
    "间隔重复依据遗忘曲线安排复习，SM-2 用难度因子递推间隔",
    "索引可以加速查询，但会增加写入成本并占用存储空间",
    "乐观锁与悲观锁适用于不同并发冲突概率的场景",
    "幂等设计让重复请求产生与一次请求相同的效果",
    "消息队列解耦生产者与消费者，但需要处理重复投递",
    "向量检索把文本映射为向量，按相似度召回候选片段",
]

SQL = "MATCH(notes.title, notes.content_plain) AGAINST (%s IN BOOLEAN MODE)"


def ensure_dataset():
    User = get_user_model()
    user, _ = User.objects.get_or_create(
        username="bench_search", defaults={"email": "bench@example.com"})
    existing = Note.objects.filter(user=user)
    # 旧数据集（不含低命中率关键词）直接重建，保证基准口径一致
    stale = existing.count() >= N_NOTES and (
        not existing.filter(content_plain__icontains="量子纠缠").exists()
        or not existing.filter(content_plain__icontains="费米子").exists()
    )
    if stale:
        existing.delete()
        print("检测到旧数据集，已清空重建")
    if Note.objects.filter(user=user).count() >= N_NOTES:
        return user
    notebook, _ = Notebook.objects.get_or_create(user=user, name="检索基准")
    random.seed(42)
    batch = []
    for i in range(N_NOTES):
        body = "".join(random.choice(TOPICS) for _ in range(3))
        # 约 1% 的笔记埋入低命中率关键词
        if i % 100 == 7:
            body += "本文补充讨论量子纠缠在量子信息中的角色。"
        if i % 100 == 63:
            body += "拓扑绝缘体的表面态具有受拓扑保护的特性。"
        if i % 20 == 5:
            body += "费米子在低温下服从费米—狄拉克统计。"
        batch.append(Note(
            title=f"笔记 {i:04d} {random.choice(TOPICS)[:8]}",
            content_md=body,
            content_plain=body,
            notebook=notebook,
            user=user,
            tags=["bench"],
        ))
    Note.objects.bulk_create(batch, batch_size=500)
    print(f"已构造数据集：{Note.objects.filter(user=user).count()} 条笔记（用户 bench_search）")
    return user


def like_qs(user, kw):
    return Note.objects.filter(user=user).filter(
        Q(title__icontains=kw) | Q(content_plain__icontains=kw))


def ft_qs(user, kw):
    return Note.objects.filter(user=user).extra(
        where=[SQL], params=[f'"{kw}"'])


def bench(qs_factory, user, kw):
    """分两段计时：COUNT（分页必做）与取前 10 条。"""
    for _ in range(WARMUP):
        qs = qs_factory(user, kw)
        qs.count()
        list(qs.values_list("id", flat=True)[:10])
    count_ms, fetch_ms, counts = [], [], []
    for _ in range(REPEAT):
        qs = qs_factory(user, kw)
        t0 = time.perf_counter()
        n = qs.count()
        t1 = time.perf_counter()
        list(qs.values_list("id", flat=True)[:10])
        t2 = time.perf_counter()
        count_ms.append((t1 - t0) * 1000)
        fetch_ms.append((t2 - t1) * 1000)
        counts.append(n)
    total = [c + f for c, f in zip(count_ms, fetch_ms)]
    p95 = statistics.quantiles(total, n=20)[-1] if len(total) > 1 else total[0]
    return (statistics.mean(count_ms), statistics.mean(fetch_ms),
            statistics.mean(total), p95, counts[-1])


def main():
    user = ensure_dataset()
    rows = []
    for kw in RARE_KEYWORDS + COMMON_KEYWORDS:
        lc, lf, lt, lp, ln = bench(like_qs, user, kw)
        fc, ff, ft, fp, fn = bench(ft_qs, user, kw)
        rows.append((kw, ln, lc, lf, lt, lp, fc, ff, ft, fp))
        print(f"{kw}: 命中 {ln} | LIKE 合计 {lt:.1f}ms（count {lc:.1f}/fetch {lf:.1f}）"
              f" | FULLTEXT 合计 {ft:.1f}ms（count {fc:.1f}/fetch {ff:.1f}）")

    lines = [
        "# E3 补充：笔记检索 LIKE vs FULLTEXT",
        "",
        f"- 时间：{datetime.now():%Y-%m-%d %H:%M}",
        f"- 数据集：{N_NOTES} 条中文笔记；关键词选择性见表（1% / 5% / 27% 三档）",
        f"- 计时口径：复刻分页行为，COUNT 与取前 10 条分段计时；每词预热 {WARMUP} 次后测 {REPEAT} 次",
        "- 改造前：`title LIKE %kw% OR content_plain LIKE %kw%`（DRF SearchFilter，全表扫描）",
        "- 改造后：`MATCH(title, content_plain) AGAINST('\"kw\"' IN BOOLEAN MODE)`（ngram 全文索引）",
        "",
        "| 关键词 | 命中 | LIKE COUNT | LIKE 取页 | LIKE 合计 | FULLTEXT COUNT | FULLTEXT 取页 | FULLTEXT 合计 | 合计提速 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for kw, n, lc, lf, lt, lp, fc, ff, ft, fp in rows:
        lines.append(f"| {kw} | {n} | {lc:.1f} | {lf:.1f} | {lt:.1f} | {fc:.1f} | {ff:.1f} | {ft:.1f} | {lt / ft:.1f}× |")
    low = [r for r in rows if r[1] < 100]
    high = [r for r in rows if r[1] >= 100]
    if low:
        lines += ["", "**低命中率关键词**平均合计：LIKE "
                      f"{statistics.mean([r[4] for r in low]):.1f} ms → FULLTEXT "
                      f"{statistics.mean([r[8] for r in low]):.1f} ms，"
                      f"提速约 {statistics.mean([r[4] for r in low]) / statistics.mean([r[8] for r in low]):.1f} 倍。"]
    if high:
        lines += ["", "**高命中率关键词**平均合计：LIKE "
                      f"{statistics.mean([r[4] for r in high]):.1f} ms → FULLTEXT "
                      f"{statistics.mean([r[8] for r in high]):.1f} ms，"
                      f"提速约 {statistics.mean([r[4] for r in high]) / statistics.mean([r[8] for r in high]):.1f} 倍；"
                      "命中集越大，MATCH 的相关度计算开销越明显，这类查询应配合更强的过滤条件使用。"]
    print("\n".join(lines))


if __name__ == "__main__":
    main()

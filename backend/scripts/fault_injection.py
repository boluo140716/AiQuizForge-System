# -*- coding: utf-8 -*-
"""E4 故障注入实验：验证可靠性机制（在 backend 容器内运行）。

覆盖三个场景：
A. 看门狗回收 —— 注入心跳超时的"进行中"任务，调用定时任务，应为 failed 且写明原因；
B. 失败留档（DLQ）—— 注入一次最终失败，应写入 failed_task 表并带异常信息；
C. 指数退避与抖动 —— 校验第 1/2/3 次重试的等待时间落在预期区间。

输出：stdout 打印结果表；退出码 0 = 全部通过。
用法（容器内）：python scripts/fault_injection.py
"""

import os
import sys
from datetime import timedelta

import django

# 脚本位于 /app/scripts 下，需把项目根 /app 加进 import 路径才能找到 config
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.utils import timezone  # noqa: E402

from notes.models import FailedTask, Note, Quiz  # noqa: E402
from notes.task import _fail_quiz, _retry_countdown, reap_stuck_quizzes  # noqa: E402

results = []


def record(name, ok, detail):
    results.append((name, ok, detail))
    print(f"{'PASS' if ok else 'FAIL'} | {name} | {detail}")


def main():
    note = Note.objects.first()
    if note is None:
        raise SystemExit("数据库里没有笔记，无法注入（先运行 seed 或建一条笔记）")
    user = note.user
    created = []

    # ---- A. 看门狗回收 ----
    stale = Quiz.objects.create(
        note=note, user=user, question_count=3, status="processing",
        heartbeat_at=timezone.now() - timedelta(minutes=11),
    )
    created.append(stale)
    reclaimed = reap_stuck_quizzes()
    stale.refresh_from_db()
    ok = stale.status == "failed" and "看门狗" in (stale.error_message or "")
    record("A 看门狗回收僵死任务", ok,
           f"心跳超时 11 分钟，回收 {reclaimed} 条，status={stale.status}")

    # ---- B. 失败留档（DLQ）----
    before = FailedTask.objects.count()
    doomed = Quiz.objects.create(
        note=note, user=user, question_count=3, status="processing",
        heartbeat_at=timezone.now(),
    )
    created.append(doomed)
    _fail_quiz(doomed, "注入测试：模拟重试耗尽的最终失败", retries=3)
    after = FailedTask.objects.count()
    latest = FailedTask.objects.order_by("-id").first()
    ok = (after == before + 1 and latest is not None
          and "注入测试" in (latest.error or ""))
    record("B 最终失败写入 DLQ", ok,
           f"failed_task 新增 {after - before} 条，retries={getattr(latest, 'retries', '-')}")

    # ---- C. 指数退避 + 抖动 ----
    vals = [_retry_countdown(0), _retry_countdown(1), _retry_countdown(2)]
    bounds = [(60, 90), (120, 150), (240, 270)]
    ok = all(lo <= v <= hi for v, (lo, hi) in zip(vals, bounds))
    record("C 指数退避与抖动", ok, f"三次重试等待 {vals} 秒（期望区间 60–90 / 120–150 / 240–270）")

    # 清理注入的测验（DLQ 记录保留，作为实验证据）
    for q in created:
        q.delete()

    passed = sum(1 for _, ok, _ in results if ok)
    print(f"\n结果：{passed}/{len(results)} 项通过")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())

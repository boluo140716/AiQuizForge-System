# -*- coding: utf-8 -*-
"""历史数据回填：为缺少知识点关联的题目补标，并重放作答记录重建掌握度。

背景：模型并非每次都在每题输出 kp；早期生成的部分测验因此没有任何
QuestionKnowledgePoint 记录，导致答题后掌握度永远为空、学习分析页空白。

两步：
1. 补标：按笔记分组，调用 AI 服务 /ai/assign-kp，把返回的知识点名称与本题库
   知识点精确匹配后建立关联；
2. 重放：按作答时间顺序回放 answers_detail，调用 update_mastery 重建掌握度
   （只对尚无任何掌握度记录的用户执行，避免重复计数）。

用法（容器内）：python scripts/backfill_question_kp.py
"""

import os
import sys

import django

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

import httpx  # noqa: E402
from django.conf import settings  # noqa: E402

from notes.mastery import update_mastery  # noqa: E402
from notes.models import (KnowledgePoint, Question, QuestionKnowledgePoint,  # noqa: E402
                          QuizAttempt, UserKPMastery)

BATCH = 20


def call_assign(stems, kp_names):
    resp = httpx.post(
        settings.AI_SERVICE_URL + "/api/v1/ai/assign-kp",
        json={"questions": stems, "knowledge_points": kp_names},
        headers={"Authorization": f"Bearer {settings.AI_SERVICE_TOKEN}"},
        timeout=httpx.Timeout(10.0, read=180.0),
    )
    resp.raise_for_status()
    return resp.json().get("labels", [])


def backfill_links():
    pending = list(
        Question.objects.filter(kp_links__isnull=True)
        .select_related("quiz__note")
        .order_by("quiz__note_id", "id")
    )
    print(f"待补标题目：{len(pending)} 道")
    if not pending:
        return 0

    by_note = {}
    for q in pending:
        by_note.setdefault(q.quiz.note_id, []).append(q)

    total_linked = 0
    for note_id, questions in by_note.items():
        kps = list(KnowledgePoint.objects.filter(note_links__note_id=note_id).values_list("name", flat=True))
        if not kps:
            print(f"  笔记 {note_id}：无知识点，跳过 {len(questions)} 道题")
            continue
        kp_map = {name: kp for name, kp in KnowledgePoint.objects.filter(
            note_links__note_id=note_id).values_list("name", "id")}
        kp_objs = {kp.name: kp for kp in KnowledgePoint.objects.filter(id__in=kp_map.values())}
        linked = 0
        for i in range(0, len(questions), BATCH):
            batch = questions[i:i + BATCH]
            labels = call_assign([q.stem for q in batch], kps)
            for q, label in zip(batch, labels):
                kp = kp_objs.get((label or "").strip())
                if kp is not None:
                    QuestionKnowledgePoint.objects.get_or_create(question=q, kp=kp)
                    linked += 1
        total_linked += linked
        print(f"  笔记 {note_id}：{linked}/{len(questions)} 道题补标成功（候选知识点 {len(kps)} 个）")
    print(f"补标完成：共 {total_linked} 条题目—知识点关联")
    return total_linked


def replay_mastery():
    """对没有任何掌握度记录的用户，按作答历史重放，重建掌握度。"""
    users = {a.user for a in QuizAttempt.objects.select_related("user")}
    replayed_users = 0
    for user in users:
        if UserKPMastery.objects.filter(user=user).exists():
            continue
        attempts = QuizAttempt.objects.filter(user=user).order_by("completed_at")
        if not attempts.exists():
            continue
        for attempt in attempts:
            for item in attempt.answers_detail or []:
                question = Question.objects.filter(id=item.get("question_id")).first()
                if question is None:
                    continue
                is_right = bool(item.get("is_right"))
                for link in question.kp_links.all():
                    update_mastery(user, link.kp, is_right)
        rows = UserKPMastery.objects.filter(user=user).count()
        print(f"  用户 {user.username}：重放 {attempts.count()} 次作答，生成 {rows} 条掌握度")
        replayed_users += 1
    if not replayed_users:
        print("  无需重放（用户均已有掌握度记录）")


if __name__ == "__main__":
    print("=== 步骤 1：补标题目知识点 ===")
    backfill_links()
    print("\n=== 步骤 2：重放作答重建掌握度 ===")
    replay_mastery()

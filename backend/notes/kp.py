"""知识点抽取：调用 AI 服务，把结果写入知识库。"""
import hashlib
import logging

import httpx
from django.conf import settings
from django.db import transaction

from notes.models import KnowledgePoint, Note, NoteKnowledgePoint

logger = logging.getLogger(__name__)


def content_hash(text: str) -> str:
    """笔记正文指纹：内容变化后用于判断旧知识点是否过期。"""
    return hashlib.md5((text or "").encode("utf-8")).hexdigest()


def extract_and_store_kps(note, trace_id: str = "", force: bool = False) -> int:
    """抽取笔记的知识点并入库。返回新增的笔记-知识点关联数。

    - 正文未变且已有知识点时跳过（避免每次出题重复调用大模型）；
    - 正文改过（哈希不一致）时重新抽取，并用新结果替换旧的笔记-知识点关联；
    - 这是"非关键路径"——失败不能让出题失败，所以调用方要 try/except。
    """
    current_hash = content_hash(note.content_plain)
    has_links = NoteKnowledgePoint.objects.filter(note=note).exists()
    if not force and has_links and note.kp_content_hash == current_hash:
        return 0

    url = settings.AI_SERVICE_URL + "/api/v1/ai/extract-kp"
    headers = {
        "Authorization": f"Bearer {settings.AI_SERVICE_TOKEN}",
        "Content-Type": "application/json",
        "X-Trace-Id": trace_id,
    }
    payload = {"content": note.content_plain, "max_points": 8}

    with httpx.Client(timeout=httpx.Timeout(10.0, read=120.0)) as client:
        response = client.post(url, json=payload, headers=headers)
        response.raise_for_status()
        data = response.json()

    items = []
    for item in data.get("knowledge_points", []):
        name = (item.get("name") or "").strip()
        if name:
            items.append((name, item.get("description", "")))
    if not items:
        # 抽取结果为空视为失败：保留旧关联与旧哈希，下次再试
        logger.warning("知识点抽取返回为空，保留原有知识点 note=%s", note.id)
        return 0

    count = 0
    with transaction.atomic():
        # 正文已变：先解除旧的笔记-知识点关联（知识点本身与历史题目的关联保留）
        NoteKnowledgePoint.objects.filter(note=note).delete()
        for name, description in items:
            kp, _ = KnowledgePoint.objects.get_or_create(
                user=note.user,
                notebook=note.notebook,
                name=name,
                defaults={"description": description},
            )
            _, created = NoteKnowledgePoint.objects.get_or_create(note=note, kp=kp)
            if created:
                count += 1
        # 用 update 写哈希，避免触发 Note.updated_at 变化
        Note.objects.filter(pk=note.pk).update(kp_content_hash=current_hash)
        note.kp_content_hash = current_hash
    return count

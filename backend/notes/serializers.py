import html
import re

from rest_framework import serializers
from .models import (
    Note, Notebook, NoteVersion, Quiz, Question, WrongQuestion, QuizAttempt, ReviewSchedule,
)
from .utils import md_to_plain_text

MAX_TAGS = 10
MAX_TAG_LENGTH = 20
MAX_VERSIONS = 20


def normalize_tags(raw_tags):
    """规范化标签：去空白、去空项、大小写不敏感去重、限数量和长度。"""
    if raw_tags is None:
        return []
    if not isinstance(raw_tags, list):
        raise serializers.ValidationError('标签格式不正确，应为字符串数组。')
    cleaned = []
    seen = set()
    for item in raw_tags:
        if not isinstance(item, str):
            raise serializers.ValidationError('标签必须是字符串。')
        tag = item.strip()
        if not tag:
            continue
        if len(tag) > MAX_TAG_LENGTH:
            raise serializers.ValidationError(f'单个标签不能超过 {MAX_TAG_LENGTH} 个字符。')
        key = tag.lower()
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(tag)
    if len(cleaned) > MAX_TAGS:
        raise serializers.ValidationError(f'标签最多 {MAX_TAGS} 个。')
    return cleaned


def build_snippet(text, keyword, radius=42):
    """生成搜索摘要：截取首个命中词附近片段并转义，命中词用 <mark> 包裹。"""
    text = text or ''
    tokens = [t for t in re.split(r'\s+', (keyword or '').strip()) if t]
    if not tokens or not text:
        return ''
    pattern = re.compile('|'.join(re.escape(t) for t in sorted(tokens, key=len, reverse=True)), re.I)
    m = pattern.search(text)
    if not m:
        return ''
    start = max(0, m.start() - radius)
    end = min(len(text), m.end() + radius)
    segment = text[start:end]
    parts = []
    last = 0
    for hit in pattern.finditer(segment):
        parts.append(html.escape(segment[last:hit.start()]))
        parts.append('<mark>' + html.escape(hit.group(0)) + '</mark>')
        last = hit.end()
    parts.append(html.escape(segment[last:]))
    prefix = '…' if start > 0 else ''
    suffix = '…' if end < len(text) else ''
    return prefix + ''.join(parts) + suffix


class NotebookSerializer(serializers.ModelSerializer):
    """笔记本序列化器"""
    note_count = serializers.SerializerMethodField(read_only=True)

    class Meta:
        model = Notebook
        fields = ['id', 'name', 'note_count', 'position', 'created_at']
        read_only_fields = ['id', 'created_at', 'user', 'position']

    def get_note_count(self, obj):
        count = getattr(obj, '_note_count', None)
        return count if count is not None else obj.notes.count()

    def validate_name(self, value):
        value = (value or '').strip()
        if not value:
            raise serializers.ValidationError('笔记本名称不能为空。')
        if len(value) > 255:
            raise serializers.ValidationError('笔记本名称不能超过 255 个字符。')
        user = self.context['request'].user
        instance = getattr(self, 'instance', None)
        qs = Notebook.objects.filter(name=value, user=user)
        if instance:  # 更新时排除自身
            qs = qs.exclude(pk=instance.pk)
        if qs.exists():
            raise serializers.ValidationError("你已经有同名笔记本了，请换一个名字。")
        return value


class NoteListSerializer(serializers.ModelSerializer):
    notebook_name = serializers.CharField(source='notebook.name', read_only=True)
    snippet = serializers.SerializerMethodField()

    class Meta:
        model = Note
        fields = [
            'id', 'title', 'notebook', 'notebook_name', 'tags',
            'is_pinned', 'created_at', 'updated_at', 'snippet',
        ]

    def get_snippet(self, obj):
        kw = self.context.get('search') or ''
        if not kw:
            return ''
        return build_snippet(obj.content_plain, kw)


class NoteDetailSerializer(serializers.ModelSerializer):
    notebook_name = serializers.CharField(source='notebook.name', read_only=True)

    class Meta:
        model = Note
        fields = [
            'id', 'title', 'notebook', 'notebook_name', 'tags',
            'content_md', 'content_plain', 'is_pinned', 'created_at', 'updated_at',
        ]
        read_only_fields = ['user', 'created_at', 'updated_at', 'content_plain']


class NoteVersionSerializer(serializers.ModelSerializer):
    class Meta:
        model = NoteVersion
        fields = ['id', 'title', 'content_md', 'tags', 'created_at']


class NoteCreateUpdateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Note
        fields = ['title', 'notebook', 'tags', 'content_md', 'is_pinned']

    def validate_title(self, value):
        value = (value or '').strip()
        if not value:
            raise serializers.ValidationError('标题不能为空。')
        return value

    def validate_notebook(self, value):
        request = self.context.get('request')
        if request is not None and value.user_id != request.user.id:
            raise serializers.ValidationError('无效的笔记本。')
        return value

    def validate_tags(self, value):
        return normalize_tags(value)

    @staticmethod
    def _changed(instance, validated_data):
        for field in ('title', 'content_md', 'tags'):
            if field in validated_data and validated_data[field] != getattr(instance, field):
                return True
        return False

    def _snapshot(self, instance):
        NoteVersion.objects.create(
            note=instance,
            user=instance.user,
            title=instance.title,
            content_md=instance.content_md,
            content_plain=instance.content_plain,
            tags=instance.tags or [],
        )
        old_ids = list(
            NoteVersion.objects.filter(note=instance)
            .order_by('-created_at', '-id')
            .values_list('id', flat=True)[MAX_VERSIONS:]
        )
        if old_ids:
            NoteVersion.objects.filter(id__in=old_ids).delete()

    def create(self, validated_data):
        user = self.context['request'].user
        validated_data['content_plain'] = md_to_plain_text(validated_data.get('content_md', ''))
        validated_data['user'] = user
        validated_data.setdefault('tags', [])
        return super().create(validated_data)

    def update(self, instance, validated_data):
        if 'content_md' in validated_data:
            validated_data['content_plain'] = md_to_plain_text(validated_data['content_md'])
        # 仅当正文/标题/标签变化时保存一份修改前的历史版本；只切置顶不产生版本
        if self._changed(instance, validated_data):
            self._snapshot(instance)
        return super().update(instance, validated_data)


VALID_QUESTION_TYPES = ('single', 'multiple', 'true_false')


def plan_from_counts(counts: dict) -> list:
    """把 {题型: 数量} 展开成交替排列的逐题题型计划，保证各题型数量与请求一致。"""
    remaining = {t: int(counts.get(t, 0) or 0) for t in VALID_QUESTION_TYPES}
    plan = []
    while any(v > 0 for v in remaining.values()):
        for t in VALID_QUESTION_TYPES:
            if remaining[t] > 0:
                plan.append(t)
                remaining[t] -= 1
    return plan


class GenerateQuizSerializer(serializers.Serializer):
    question_count = serializers.IntegerField(default=5, min_value=1, max_value=10)
    question_types = serializers.ListField(
        child=serializers.ChoiceField(choices=Question.QUESTION_TYPE_CHOICES),
        required=False,
        default=list,
        allow_empty=True,
    )
    # 可选：按题型指定数量，如 {"single": 5, "multiple": 2, "true_false": 1}；
    # 提供时各题型数量之和必须等于 question_count，优先级高于 question_types 的轮询分配。
    question_type_counts = serializers.DictField(
        child=serializers.IntegerField(min_value=0, max_value=10),
        required=False,
    )

    def validate_question_types(self, value):
        # 去重保序，空列表回退默认单选
        result = list(dict.fromkeys(value))
        return result or ['single']

    def validate(self, attrs):
        count = attrs['question_count']
        types = attrs.get('question_types') or ['single']
        # multipart/QueryDict 请求下缺失的 DictField 会得到 {}，视同未提供
        counts = attrs.get('question_type_counts') or None
        if counts is not None:
            bad_keys = [k for k in counts if k not in VALID_QUESTION_TYPES]
            if bad_keys:
                raise serializers.ValidationError(
                    {'question_type_counts': f'不支持的题型：{"、".join(bad_keys)}'}
                )
            total = sum(int(v) for v in counts.values())
            if total != count:
                raise serializers.ValidationError(
                    {'question_type_counts': f'各题型数量之和为 {total}，应等于题目数量 {count}'}
                )
            plan = plan_from_counts(counts)
            attrs['question_type_plan'] = plan
            attrs['question_types'] = list(dict.fromkeys(plan)) or ['single']
        else:
            attrs['question_type_plan'] = [types[i % len(types)] for i in range(count)]
        return attrs
    
class QuizListSerializer(serializers.ModelSerializer):
    note_title = serializers.SerializerMethodField()
    attempt_count = serializers.SerializerMethodField()
    best_score = serializers.SerializerMethodField()
    last_attempt_at = serializers.SerializerMethodField()

    class Meta:
        model = Quiz
        fields = ['id', 'note_id', 'note_title', 'is_practice', 'question_count', 'status', 'error_message',
                  'progress', 'created_at', 'attempt_count', 'best_score', 'last_attempt_at']

    def get_note_title(self, obj):
        # 自适应练习卷不绑定单篇笔记，给出可读标题而非空值
        return obj.note.title if obj.note_id else '自适应练习卷'

    def get_attempt_count(self, obj):
        return getattr(obj, '_attempt_count', 0)

    def get_best_score(self, obj):
        return getattr(obj, '_best_score', 0)

    def get_last_attempt_at(self, obj):
        return getattr(obj, '_last_attempt_at', None)

class QuizStatusSerializer(serializers.ModelSerializer):
    class Meta:
        model=Quiz
        fields=['id','note_id','status','error_message','created_at','question_count','progress','question_types']

class QuestionSerializer(serializers.ModelSerializer):
    class Meta:
        model=Question
        fields=['id','stem','options','question_type']

class QuestionWithAnswerSerializer(serializers.ModelSerializer):
    class Meta:
        model = Question
        fields = ['id', 'stem', 'options', 'answer', 'explanation', 'question_type', 'origin_id']


# ===== 题目手工编辑校验（与 AI 服务 question_types.py 规则保持一致） =====
QUESTION_TYPE_CHOICES = ('single', 'multiple', 'true_false')


def _expected_option_count(qtype):
    return 2 if qtype == 'true_false' else 4


def _normalize_answer(raw):
    return ''.join(sorted(set(ch.upper() for ch in (raw or '') if 'A' <= ch.upper() <= 'Z')))


def validate_question_payload(data):
    """校验并规范化题目字段；返回规范化后的 dict，不合法时抛 ValidationError。"""
    errors = {}
    qtype = data.get('question_type') or 'single'
    if qtype not in QUESTION_TYPE_CHOICES:
        errors['question_type'] = '不支持的题型'

    stem = (data.get('stem') or '').strip()
    if len(stem) < 5:
        errors['stem'] = '题干至少 5 个字符'
    if len(stem) > 2000:
        errors['stem'] = '题干不能超过 2000 个字符'

    options = data.get('options')
    if not isinstance(options, list):
        errors['options'] = '选项必须是字符串数组'
        options = []
    options = [str(o).strip() for o in options]
    if qtype in QUESTION_TYPE_CHOICES:
        expected = _expected_option_count(qtype)
        if len(options) != expected:
            errors['options'] = f'{qtype} 题型应有 {expected} 个选项，实际 {len(options)} 个'
        if any(not o for o in options):
            errors['options'] = '选项不能为空'
        if len(options) > 1 and len({o.lower() for o in options}) != len(options):
            errors['options'] = '存在重复选项'

    answer = _normalize_answer(data.get('answer'))
    if qtype in QUESTION_TYPE_CHOICES:
        allowed = set('ABCDEFGHIJKLMNOPQRSTUVWXYZ'[:_expected_option_count(qtype)])
        if not answer or not set(answer).issubset(allowed):
            errors['answer'] = '答案不是合法的选项字母'
        elif qtype == 'multiple':
            if not 2 <= len(answer) <= 3:
                errors['answer'] = '多选题答案须为 2~3 个字母'
        elif len(answer) != 1:
            errors['answer'] = '该题型只能有一个正确答案'

    explanation = (data.get('explanation') or '').strip()
    if len(explanation) > 4000:
        errors['explanation'] = '解析不能超过 4000 个字符'

    if errors:
        raise serializers.ValidationError(errors)
    return {
        'stem': stem,
        'options': options,
        'answer': answer,
        'explanation': explanation,
        'question_type': qtype,
    }


class QuestionUpdateSerializer(serializers.Serializer):
    """手工编辑题目：全部字段可选，部分更新也走完整校验。"""
    stem = serializers.CharField(required=False, max_length=2000)
    options = serializers.ListField(child=serializers.CharField(), required=False)
    answer = serializers.CharField(required=False, max_length=10)
    explanation = serializers.CharField(required=False, allow_blank=True, max_length=4000)
    question_type = serializers.CharField(required=False, max_length=16)

class AnswerItemSerializer(serializers.Serializer):
    question_id = serializers.IntegerField(required=True)
    # allow_blank：允许未作答的题提交空串（前端未答完也可交卷，未答按答错计分）
    selected = serializers.CharField(required=True, max_length=10, allow_blank=True)

class SubmitAnswerSerializer(serializers.Serializer):
    answers = serializers.ListField(child=AnswerItemSerializer(), min_length=1)
    duration_seconds = serializers.IntegerField(required=False, min_value=0, max_value=86400, default=0)

class QuizAttemptSerializer(serializers.ModelSerializer):
    class Meta:
        model=QuizAttempt
        fields=['id','quiz','score','total','correct_rate','answers_detail','breakdown',
                'mastery_changes','duration_seconds','completed_at']

class WrongQuestionSerializer(serializers.ModelSerializer):
    question_stem = serializers.CharField(source='question.stem', read_only=True)
    question_options = serializers.JSONField(source='question.options', read_only=True)
    question_answer = serializers.CharField(source='question.answer', read_only=True)
    question_explanation = serializers.CharField(source='question.explanation', read_only=True)
    question_type = serializers.CharField(source='question.question_type', read_only=True)
    quiz_id = serializers.IntegerField(source='quiz.id', read_only=True)
    note_title = serializers.CharField(source='quiz.note.title', read_only=True)
    notebook_id = serializers.IntegerField(source='quiz.note.notebook_id', read_only=True)
    notebook_name = serializers.CharField(source='quiz.note.notebook.name', read_only=True)
    tags = serializers.JSONField(source='quiz.note.tags', read_only=True)
    knowledge_points = serializers.SerializerMethodField()
    next_review_at = serializers.SerializerMethodField()

    class Meta:
        model = WrongQuestion
        fields = [
            'id', 'question', 'question_stem', 'question_options',
            'question_answer', 'question_explanation', 'question_type',
            'quiz_id', 'note_title', 'notebook_id', 'notebook_name', 'tags',
            'knowledge_points', 'next_review_at',
            'user_answer', 'wrong_count', 'last_wrong_at'
        ]

    def get_knowledge_points(self, obj):
        return [link.kp.name for link in obj.question.kp_links.all()]

    def get_next_review_at(self, obj):
        reviews = getattr(obj.question, 'user_reviews', None)
        if reviews is None:
            reviews = ReviewSchedule.objects.filter(user=obj.user, question=obj.question)
        first = reviews[0] if reviews else None
        return first.due_at.isoformat() if first else None





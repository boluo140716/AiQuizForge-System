from pydantic import BaseModel, Field, field_validator, model_validator
from typing import List, Literal, Optional
from question_types import VALID_QUESTION_TYPES, validate_answer

class QuizRequest(BaseModel):  # 生成题目请求模型
    content: str=Field(...,min_length=20,description="用户输入的笔记内容")
    count: int=Field(default=5,ge=1,le=10,description="生成的题目数量,1-10之间")
    knowledge_points: List[str] = Field(default_factory=list, description="可选：本题库覆盖的知识点名称")
    question_types: List[Literal["single", "multiple", "true_false"]] = Field(
        default_factory=lambda: ["single"],
        description="可选：本题要生成的题型集合，按轮询分配；为空时默认单选",
    )
    type_plan: List[Literal["single", "multiple", "true_false"]] = Field(
        default_factory=list,
        description="可选：逐题题型安排，长度等于 count 时按此精确分配（如 5 单选 + 2 多选 + 1 判断）",
    )
    exclude_stems: List[str] = Field(
        default_factory=list,
        description="可选：该笔记已出过的题干，本次生成应避开",
    )
    progress_quiz_id: Optional[int] = Field(
        default=None,
        description="可选：生成过程中向该测验 ID 的 SSE 频道发布已生成题数进度",
    )

class QuestionItem(BaseModel):  # 选择题项模型
    stem: str=Field(...,min_length=5,description="题干")
    options: List[str]=Field(...,min_items=2,max_items=4,description="选项列表")
    answer: str=Field(...,description="正确答案：单选/判断为单字母，多选为2~3个字母的排序串")
    explanation: str=Field(...,min_length=5,description="解析")
    kp: str = Field(default="", description="该题考察的知识点名称")
    question_type: Literal["single", "multiple", "true_false"] = Field(
        default="single", description="题型：单选/多选/判断"
    )

    @model_validator(mode='after')
    def validate_by_type(self):
        self.answer = validate_answer(self.question_type, self.options, self.answer)
        return self

    @field_validator('options')
    @classmethod
    def validate_options(cls, v: List[str]) -> List[str]:
        for i, opt in enumerate(v):
            if not opt or not opt.strip():
                raise ValueError(f'第 {i+1} 个选项不能为空')
            if len(opt.strip()) < 2:
                raise ValueError(f'第 {i+1} 个选项内容过短（至少2个字符）')
        return v

    @field_validator('stem', 'explanation')
    @classmethod
    def validate_not_empty(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError('字段不能为空或仅包含空白字符')
        return v.strip()

class QuizOutput(BaseModel):
    questions: List[QuestionItem] = Field(..., description="题目列表")

class QuizResponse(BaseModel):  # 生成题目响应模型
    questions: List[QuestionItem]


class KPRequest(BaseModel):
    content: str = Field(..., min_length=20, description="笔记内容")
    max_points: int = Field(default=8, ge=1, le=20, description="最多抽取几个知识点")


class KPItem(BaseModel):
    name: str = Field(..., min_length=2, max_length=100, description="知识点名称")
    description: str = Field(default="", description="一句话说明")


class KPOutput(BaseModel):
    knowledge_points: List[KPItem] = Field(default_factory=list)


class KPResponse(BaseModel):
    knowledge_points: List[KPItem] = Field(default_factory=list)


class AssignKPRequest(BaseModel):
    """批量补标请求：给定候选知识点与一批题干，返回一一对应的知识点名称。"""
    questions: List[str] = Field(..., min_length=1, description="题干列表")
    knowledge_points: List[str] = Field(..., min_length=1, description="候选知识点名称")


class AssignKPOutput(BaseModel):
    labels: List[str] = Field(default_factory=list, description="与题干一一对应的知识点名称，无法判断留空")


class AssignKPResponse(BaseModel):
    labels: List[str] = Field(default_factory=list)


class JudgeItem(BaseModel):
    index: int = Field(..., ge=1, description="题目编号（从 1 开始）")
    ok: bool = Field(..., description="是否通过复核")
    reason: str = Field(default="", description="理由")


class JudgeOutput(BaseModel):
    reviews: List[JudgeItem] = Field(default_factory=list, description="逐题复核结果")
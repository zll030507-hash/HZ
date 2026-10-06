"""知识库数据模型：实体的新增 / 修改 / 输出，检索结果（带引用出处），盲区问题。设计见 docs/knowledge-db.md。

价格一律以"分"为单位的整数保存，避免小数误差；换算成元只在输出给展示层时进行。
"""
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

Category = Literal["coach", "course", "campus", "org", "policy", "faq"]   # 数据库不做 CHECK 限制，扩展时只改这里
Visibility = Literal["public", "internal"]     # public：家长端可检索；internal：仅机构内部
Audience = Literal["parent", "staff"]          # 检索方：家长端只能看到 public
Origin = Literal["file", "admin_edited", "admin_new"]   # 资料来源：来自文件 / 后台改过 / 后台新增


def _check_relative_path(value: str | None) -> str | None:
    """物料路径只允许相对路径，不允许 ../ 越界或绝对路径。"""
    if value is None:
        return None
    parts = value.replace("\\", "/").split("/")
    if value.startswith(("/", "\\")) or ":" in value or ".." in parts:
        raise ValueError("file_path 必须是相对路径，且不能包含 ..")
    return value


class EntityIn(BaseModel):
    """新增实体。entity_id 由系统生成，不接受外部传入。"""
    model_config = ConfigDict(extra="forbid")

    category: Category
    code: str | None = Field(None, min_length=1, max_length=40)   # 业务编号（如 T001、C03），导入时据此去重；创建后不可修改
    name: str = Field(min_length=1, max_length=50)
    title: str = Field("", max_length=100)
    tags: list[str] = Field(default_factory=list, max_length=10)
    target_ages: str = Field("", max_length=30)
    pedagogy_highlight: str = Field("", max_length=2000)   # 教学理念 / 风格
    body: str = Field("", max_length=4000)                 # 正文（如问答的答案、政策条款）；不得包含价格
    questions: list[str] = Field(default_factory=list, max_length=20)   # 常见问法：每条单独作为检索切片，口语对口语匹配
    trial_price_fen: int | None = Field(None, ge=0)
    original_price_fen: int | None = Field(None, ge=0)
    attrs: dict[str, Any] = Field(default_factory=dict)    # 各类别特有参数（课时包、早鸟、时段、资质等），不进入检索
    file_path: str | None = None
    visibility: Visibility = "public"

    _path = field_validator("file_path")(_check_relative_path)


class EntityPatch(BaseModel):
    """修改实体：只更新传入的字段。"""
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(None, min_length=1, max_length=50)
    title: str | None = Field(None, max_length=100)
    tags: list[str] | None = Field(None, max_length=10)
    target_ages: str | None = Field(None, max_length=30)
    pedagogy_highlight: str | None = Field(None, max_length=2000)
    body: str | None = Field(None, max_length=4000)
    questions: list[str] | None = Field(None, max_length=20)
    trial_price_fen: int | None = Field(None, ge=0)
    original_price_fen: int | None = Field(None, ge=0)
    attrs: dict[str, Any] | None = None
    file_path: str | None = None
    visibility: Visibility | None = None
    is_active: bool | None = None
    admin_questions: list[str] | None = Field(None, max_length=20)   # 后台触发词；常见问法 = 文件触发词 + 后台触发词

    _path = field_validator("file_path")(_check_relative_path)


class Entity(EntityIn):
    model_config = ConfigDict(extra="forbid")

    entity_id: str
    is_active: bool
    created_at: str
    updated_at: str
    origin: Origin = "file"
    file_questions: list[str] = Field(default_factory=list)    # 来自文件的常见问法 / 触发词（只读）
    admin_questions: list[str] = Field(default_factory=list)   # 后台添加的触发词


class Citation(BaseModel):
    source_file: str      # 来源文件的相对路径；手工录入的实体为 "entities"
    locator: str          # 位置，如 "基本资料""常见问题·试听与报名""第 3 页"


class SearchHit(BaseModel):
    entity_id: str
    code: str | None = None   # 业务编号（如 F07）；手工录入的资料可能没有
    entity_name: str
    category: str
    chunk_id: str         # 命中的子切片
    score: float          # 0～1：问题中的双字词有多少比例出现在子切片里
    matched_text: str     # 子切片原文
    context: str          # 父切片原文：组装提示词时用它，避免断章取义
    citation: Citation


class SearchResult(BaseModel):
    query: str            # 已脱敏
    hits: list[SearchHit]
    best_score: float
    missed: bool          # 最高分低于阈值：已记入盲区表


class GapQuery(BaseModel):
    id: int
    query: str
    count: int
    best_score: float
    status: Literal["open", "resolved"]
    first_seen: str
    last_seen: str


# ---------- 盲区补录（管理后台） ----------
class GapAnswerIn(BaseModel):
    """写答案：问题默认用家长原话（超过 50 字时必须改写）；分类显示在出处里，如"常见问题·价格与服务"。"""
    model_config = ConfigDict(extra="forbid")

    question: str | None = Field(None, min_length=1, max_length=50)
    answer: str = Field(min_length=1, max_length=4000)
    label: str = Field("后台补录", min_length=1, max_length=20)
    extra_questions: list[str] = Field(default_factory=list, max_length=10)


class GapLinkIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entity_id: str = Field(min_length=1)


class GapPage(BaseModel):
    items: list[GapQuery]
    total: int


class MaybeAnswered(BaseModel):
    gap_id: int
    query: str
    entity_id: str            # 现在能答上这条盲区的资料（"一并关联"用）
    code: str | None
    name: str
    score: float


class GapResult(BaseModel):
    entity: Entity
    also_answered: list[MaybeAnswered]   # 处理后其他盲区里现在也能答上的（只提示，需教务确认）

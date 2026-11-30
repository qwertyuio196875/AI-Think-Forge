"""成品（generation）的请求 / 响应模型。

规格 §4：`generations(id, task_id, plan_id, format, file_path, template_used, created_at)`。
术语（GLOSSARY）**成品**：方案确认后生成的最终文件。
ADR-0007 决策 2 / 8（工单 #45）：成品只收 Word 与 Markdown 大纲两种格式；
模板管理切除后不再有模板请求 / 响应模型，模板是 Word 导出的内部依赖。
"""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, model_validator


class GenerationFormat(str, Enum):
    """成品格式（ADR-0007 决策 2：Word 与 Markdown 大纲；演示文稿 / PDF 已切除）。

    - `docx`：Word 成品（大纲导出 / 填充后的正文成品）；
    - `markdown`：Markdown 大纲（跳过填充，把方案正文原样落成 `.md`）。
    """

    docx = "docx"
    markdown = "markdown"


class GenerationSource(str, Enum):
    """成品来源（规格 §4：新增一列记录某次生成是否来自填充）。

    - `outline`：**大纲导出**——直接把方案正文渲染成文件（跳过填充）；
    - `body`：**正文成品**——来自填充写出的章节正文。

    术语（GLOSSARY）把两者明确区分开，因此它们在成品记录里必须是两个不同的值，
    不能靠文件名猜。中文标签由后端统一给，前端不另写一套翻译。
    """

    outline = "outline"
    body = "body"


GENERATION_SOURCE_LABELS: dict[str, str] = {
    "outline": "大纲导出",
    "body": "正文成品",
}


class GenerationRequest(BaseModel):
    """生成请求：格式（缺省按 `docx` 生成 Word 成品）。

    模板与演示主题不再是请求参数：模板管理 / 演示主题已随 ADR-0007 切除，
    Word 一律用内置默认模板。整体可省略（不传 body 即按默认格式 `docx`）。
    """

    model_config = ConfigDict(extra="forbid")

    format: GenerationFormat = GenerationFormat.docx


class Generation(BaseModel):
    """成品记录（对外字段集）。"""

    model_config = ConfigDict(extra="forbid")

    id: int
    task_id: int
    plan_id: int
    # 读模型放宽：旧库迁移刻意保留 html / pptx / pdf 遗留行（见 database.py），
    # 严格枚举会让一条旧行把整个成品列表打成 500，同任务正常 docx 也一起看不见；
    # 未知格式原样回传，由前端兜底文案展示。写入端（GenerationRequest）仍是严格枚举。
    format: GenerationFormat | str
    file_path: str
    template_used: str
    # 来源（正文成品 / 大纲导出）。这一列现在由后端给出，#18 收口文件名前缀时
    # 前端就能据此把两者一眼分开。
    source: GenerationSource = GenerationSource.outline
    source_label: str = GENERATION_SOURCE_LABELS["outline"]
    created_at: str

    @model_validator(mode="after")
    def _derive_source_label(self) -> Generation:
        """中文标签永远由来源派生：不让「状态说正文、标签说大纲」这种事发生。"""
        self.source_label = GENERATION_SOURCE_LABELS.get(self.source.value, self.source.value)
        return self


class GenerationResponse(Generation):
    """生成结果：记录 + 产物元数据。

    Word 一轨：样式是否贴合模板、缺哪些样式、标题数、完整性检查结论；
    Markdown 一轨：标题数、完整性检查结论。两轨共用一个响应模型，
    字段各自按格式填充（默认值保证另一轨不缺字段）。
    """

    template_style_applied: bool = False
    missing_styles: list[str] = Field(default_factory=list)
    headings: int = 0
    integrity_ok: bool


class GenerationListResponse(BaseModel):
    """某任务的成品列表（供成品卡渲染）。"""

    model_config = ConfigDict(extra="forbid")

    items: list[Generation]
    total: int

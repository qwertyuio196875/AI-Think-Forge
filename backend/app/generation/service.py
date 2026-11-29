"""成品生成编排：解析模板 → 写入 → 完整性检查 → 记录。

顺序是有意的：**先确认产物合格，再落库**。任何一步失败都不会留下成品记录，
也不会留下可被误认为成品的不完整文件（规格 US 22「结构损坏的成品不会被交到我手上」）。

本模块的**渲染**不做模型调用：成品是把**已确认的结构化方案**确定性渲染成文件，方案内容早已由
拷问流程定稿（这是「未经确认的推测绝不变成成品」的另一面）。**填充**（把大纲扩写成正文）
会调模型，但那是 `app.fill` 模块的职责，与这里的渲染是两条独立的路径（ADR-0006 决策一）。

两轨（ADR-0007 决策 2：演示文稿链路切除，只保留两种成品）：
- Word：模板机制（`app.generation.word` / `templates`）——模板是 Word 导出的**内部依赖**，
  用户不再自备模板，一律用内置最小默认模板；
- Markdown 大纲：方案正文原样落成 `.md`，不走模板、不调模型。

**两种输入**（规格 §2「/generations 的行为不因填充而改变，只是新增一种输入」）：
- 方案原文 → **大纲导出**（`generations.source = outline`）；
- 已填充的章节正文 → **正文成品**（`generations.source = body`，仅 Word 一轨）。
两者共用同一条「先确认产物合格再落库」的纪律，只是源文本与来源标记不同。
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from app import config
from app.db.generation_repository import SOURCE_BODY, GenerationRepository
from app.generation.plan_document import heading_count, parse_plan_blocks
from app.generation.templates import BUILTIN_TEMPLATE_REL, ensure_builtin_template
from app.generation.word import build_word_deliverable, verify_word_deliverable

FORMAT_DOCX = "docx"
FORMAT_MARKDOWN = "markdown"

# Markdown 大纲不走模板：成品记录里的固定字面量（`generations.template_used`）。
MARKDOWN_NO_TEMPLATE = "plain-text"

# 正文成品文件名前缀。与「大纲导出」的 `outline-` 前缀对称，一眼能分清哪份是成品。
BODY_FILE_PREFIX = "body-"

# 大纲导出文件名前缀（工单 18）。术语（GLOSSARY）：**大纲导出**是跳过填充、直接把
# 方案正文渲染成的成品，与填充后的正文成品是两种产物。前缀必须写在文件名里，
# 因为用户是从文件管理器里双击打开的——只靠 `generations.source` 他看不见。
OUTLINE_FILE_PREFIX = "outline-"


def generate_word_deliverable(
    *,
    task_id: int,
    plan: dict,
    data_dir: str | Path,
    templates_dir: str | Path,
    generation_repository: GenerationRepository,
) -> dict:
    """生成一份 Word 成品并记录；返回记录 + 产物元数据。

    模板一律用内置最小默认模板（ADR-0007 决策 8：模板管理已切除，模板解析是
    Word 导出的内部依赖，用户不再自备模板）。
    """
    template_path = ensure_builtin_template(templates_dir)

    output_dir = Path(data_dir) / config.DELIVERABLES_SUBDIR / str(task_id)
    output_path = _unique_output_path(
        output_dir, plan["id"], suffix=".docx", prefix=OUTLINE_FILE_PREFIX
    )

    build = build_word_deliverable(plan["content_md"], template_path, output_path)
    try:
        verify_word_deliverable(build)
    except Exception:
        # 结构损坏：丢弃产物，绝不交付、绝不落库（负测「不产生成品文件」）。
        output_path.unlink(missing_ok=True)
        raise

    record = generation_repository.create(
        task_id=task_id,
        plan_id=plan["id"],
        format=FORMAT_DOCX,
        file_path=str(output_path),
        template_used=BUILTIN_TEMPLATE_REL,
    )

    return {
        **record,
        "template_style_applied": build.template_style_applied,
        "missing_styles": list(build.missing_styles),
        "headings": build.headings,
        "integrity_ok": True,
    }


def generate_body_word_deliverable(
    *,
    task_id: int,
    plan: dict,
    body_md: str,
    data_dir: str | Path,
    templates_dir: str | Path,
    generation_repository: GenerationRepository,
) -> dict:
    """由**已填充的章节正文**生成一份 Word 成品并记录（工单 10）。

    与大纲导出走同一条纪律：**先确认产物合格，再落库**；失败删半成品、不落库。
    差别只有两处：源文本是正文而非方案正文、成品记录的 `source` 是 `body`。

    `body_md` 由 `app.fill.document.compose_body_markdown` 组装（章标题由系统给），
    本函数只负责渲染与记录，不关心正文从哪来。
    """
    template_path = ensure_builtin_template(templates_dir)

    output_dir = Path(data_dir) / config.DELIVERABLES_SUBDIR / str(task_id)
    output_path = _unique_output_path(
        output_dir, plan["id"], suffix=".docx", prefix=BODY_FILE_PREFIX
    )

    build = build_word_deliverable(body_md, template_path, output_path)
    try:
        verify_word_deliverable(build)
    except Exception:
        # 结构损坏：丢弃产物，绝不交付、绝不落库（规格 US 22）。
        output_path.unlink(missing_ok=True)
        raise

    record = generation_repository.create(
        task_id=task_id,
        plan_id=plan["id"],
        format=FORMAT_DOCX,
        file_path=str(output_path),
        template_used=BUILTIN_TEMPLATE_REL,
        source=SOURCE_BODY,
    )

    return {
        **record,
        "template_style_applied": build.template_style_applied,
        "missing_styles": list(build.missing_styles),
        "headings": build.headings,
        "integrity_ok": True,
    }


def generate_markdown_deliverable(
    *,
    task_id: int,
    plan: dict,
    data_dir: str | Path,
    generation_repository: GenerationRepository,
) -> dict:
    """生成一份 **Markdown 大纲**并记录；返回记录 + 产物元数据。

    大纲导出 = 跳过填充，把方案正文**原样**写成 `.md`：不调模型、不走模板，
    文件名带 `outline-` 前缀（工单 18）。完整性检查 = 回读产物与源文本逐字比对，
    不一致即丢弃产物、不落库（与 Word 一轨同一条「先确认合格再落库」纪律）。
    """
    output_dir = Path(data_dir) / config.DELIVERABLES_SUBDIR / str(task_id)
    output_path = _unique_output_path(
        output_dir, plan["id"], suffix=".md", prefix=OUTLINE_FILE_PREFIX
    )

    content_md = plan["content_md"]
    output_path.parent.mkdir(parents=True, exist_ok=True)
    # 先写临时文件再原子替换：中途失败不会留下半成品被当成成品文件。
    # `newline=""` 禁用换行翻译：落盘字节与方案正文逐字一致（回读比对才可作完整性检查）。
    temp_path = output_path.with_name(output_path.name + ".part")
    temp_path.write_text(content_md, encoding="utf-8", newline="")
    temp_path.replace(output_path)

    try:
        verify_markdown_deliverable(output_path, content_md)
    except Exception:
        # 回读不符：丢弃产物，绝不交付、绝不落库（规格 US 22）。
        output_path.unlink(missing_ok=True)
        raise

    record = generation_repository.create(
        task_id=task_id,
        plan_id=plan["id"],
        format=FORMAT_MARKDOWN,
        file_path=str(output_path),
        template_used=MARKDOWN_NO_TEMPLATE,
    )

    return {
        **record,
        "headings": heading_count(parse_plan_blocks(content_md)),
        "integrity_ok": True,
    }


def verify_markdown_deliverable(output_path: Path, content_md: str) -> None:
    """**回读产物**做完整性检查：落盘内容必须与源文本逐字一致。

    按字节回读（不做换行翻译），保证「磁盘上的文件」本身与方案正文一致。
    """
    try:
        written = output_path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise DeliverableIntegrityError(f"产物无法读回：{exc}") from exc
    if written != content_md:
        raise DeliverableIntegrityError("产物内容与方案正文不一致，已丢弃")


class DeliverableIntegrityError(Exception):
    """产物完整性检查未通过：结构损坏 / 内容不符，不交付。"""


def _unique_output_path(
    output_dir: Path, plan_id: int, *, suffix: str, prefix: str = ""
) -> Path:
    """成品文件名：来源前缀 + 方案号 + 时间戳；同秒重复生成时追加序号，不覆盖已有成品。

    `prefix` 是**来源前缀**，必须由调用方显式给出：
    - 大纲导出用 `outline-`（工单 18）；
    - 正文成品用 `body-`（工单 10）。
    不给缺省值会让一次漏传就产出「身份不明」的文件，所以这里保留空串兜底只为兼容
    既有测试的调用形态，两条生产路径都显式传。
    """
    stamp = datetime.now(UTC).strftime("%Y%m%d%H%M%S")
    candidate = output_dir / f"{prefix}plan-{plan_id}-{stamp}{suffix}"
    order = 1
    while candidate.exists():
        order += 1
        candidate = output_dir / f"{prefix}plan-{plan_id}-{stamp}-{order}{suffix}"
    return candidate

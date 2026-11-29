"""成品生成入口（硬闸门 + Word / Markdown 大纲双轨管线）。

规格 User Story 10 / 术语「方案确认」：**只有方案被用户显式确认后**才进入正式生成，
未获批准的内容永不写出。本入口的职责就是把这条闸门落在**服务端**——不能只靠前端
不显示按钮（前端不显示是 UI 约定，不是安全边界）。

判定读规格 §4 的 `plans.status` 与工单 13 的待确认事项清单：
- 无方案，或方案仍为 `draft` → 409（拒绝生成，且不产生任何成品）；
- 存在 `open`（未处置）的待确认事项 → 409（未确认的推测不得进入下游，规格 US 9）。
  这一条在正常流程里已由「确认方案」入口拦在前面（见 `plan/confirm`，TB-10 修）；此处保留
  同一判定作**纵深防御**：无论方案如何变成 confirmed，只要还有未定条目就不放行；
- 已 `confirmed` 且无未定条目 → 按 `format` 交对应成品管线（ADR-0007 决策 2）。

格式只收 `docx` 与 `markdown` 两种（ADR-0007 决策 2 / 4：演示文稿与 PDF 已切除）。
其它取值在进入本路由前就被请求模型拒绝（422，`detail` 说明可选范围）；`markdown`
为大纲导出，`docx` 走模板管线。

闸门通过后仍可能失败，且失败一律**明确报错、不产出成品**：
- 完整性检查未通过（产物结构损坏 / 内容不符）→ 500，产物已丢弃（规格 US 22）。
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, status

from app.api.deps import (
    DataDirDep,
    GenerationRepositoryDep,
    OpenItemRepositoryDep,
    PlanRepositoryDep,
    TaskRepositoryDep,
    TemplatesDirDep,
)
from app.api.errors import require_task
from app.api.gates import require_confirmed_plan
from app.generation.service import (
    generate_markdown_deliverable,
    generate_word_deliverable,
)
from app.generation.word import DeliverableIntegrityError
from app.models.generation import (
    Generation,
    GenerationFormat,
    GenerationListResponse,
    GenerationRequest,
    GenerationResponse,
)

router = APIRouter(prefix="/tasks", tags=["generations"])


def _require_confirmed_plan(
    task_id: int, task_repository, plan_repository, open_item_repository
) -> dict:
    """闸门判定：返回已确认且无未定条目的方案；否则抛 404/409。

    判据已抽到 `app.api.gates.require_confirmed_plan`（填充入口复用同一套），这里只固定
    「生成」用途的措辞，行为与抽走之前完全一致。
    """
    return require_confirmed_plan(
        task_id, task_repository, plan_repository, open_item_repository, purpose="generate"
    )


@router.post(
    "/{task_id}/generations",
    status_code=status.HTTP_201_CREATED,
    response_model=GenerationResponse,
)
def request_generation(
    task_id: int,
    task_repository: TaskRepositoryDep,
    plan_repository: PlanRepositoryDep,
    open_item_repository: OpenItemRepositoryDep,
    generation_repository: GenerationRepositoryDep,
    data_dir: DataDirDep,
    templates_dir: TemplatesDirDep,
    payload: GenerationRequest | None = None,
) -> GenerationResponse:
    """请求生成成品：方案未确认、或仍有未定的待确认事项时，在服务端拒绝。"""
    plan = _require_confirmed_plan(
        task_id, task_repository, plan_repository, open_item_repository
    )

    request = payload or GenerationRequest()

    if request.format is GenerationFormat.markdown:
        try:
            result = generate_markdown_deliverable(
                task_id=task_id,
                plan=plan,
                data_dir=data_dir,
                generation_repository=generation_repository,
            )
        except DeliverableIntegrityError as exc:
            # 回读不符：产物已由服务层丢弃（规格 US 22）。
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"成品完整性检查未通过，已丢弃产物：{exc}",
            ) from exc

        return GenerationResponse(**result)

    try:
        result = generate_word_deliverable(
            task_id=task_id,
            plan=plan,
            data_dir=data_dir,
            templates_dir=templates_dir,
            generation_repository=generation_repository,
        )
    except DeliverableIntegrityError as exc:
        # 结构损坏的成品不交付（规格 US 22）；产物已由服务层丢弃。
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"成品完整性检查未通过，已丢弃产物：{exc}",
        ) from exc

    return GenerationResponse(**result)


@router.get("/{task_id}/generations", response_model=GenerationListResponse)
def list_generations(
    task_id: int,
    task_repository: TaskRepositoryDep,
    generation_repository: GenerationRepositoryDep,
) -> GenerationListResponse:
    """某任务已生成的成品记录（供成品卡渲染；含每次实际所用模板）。"""
    require_task(task_repository, task_id)

    items = [Generation(**record) for record in generation_repository.list_for_task(task_id)]
    return GenerationListResponse(items=items, total=len(items))

"""API 路由聚合：全部挂在 `/api` 前缀下。

ADR-0007（工单 #45）：演示文稿（deck / pageplans）与模板管理（templates）、
演示主题设置路由已切除。工单 #46：`providers` 路由删除，新增 `settings`
（单份模型配置 GET / PUT / 连接测试）。
"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.routes import (
    deliverables,
    fill,
    generations,
    grilling,
    health,
    history,
    knowledge,
    sections,
    settings,
    tasks,
)

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(settings.router)
api_router.include_router(tasks.router)
api_router.include_router(history.router)
api_router.include_router(grilling.router)
api_router.include_router(knowledge.router)
api_router.include_router(generations.router)
api_router.include_router(deliverables.router)
api_router.include_router(sections.router)
api_router.include_router(fill.router)

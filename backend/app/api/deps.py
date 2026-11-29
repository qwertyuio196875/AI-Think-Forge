"""FastAPI 依赖注入位置。

业务依赖（任务仓库、密钥库、模型配置读取器、模型客户端、嵌入客户端）
集中在此声明，测试用 `app.dependency_overrides[<函数>]` 替换即可注入替身。
工单 #46：多供应商体系收口为单份模型配置（`app.model_config`），
`ProviderRepository` 与 `ProviderModelClientFactory` 依赖随之删除。
ADR-0007（工单 #45）：页面规划 / 模板登记仓库与 PPT 截图 / PDF 打印渲染器
随对应功能切除，不再提供这些依赖。
"""

from __future__ import annotations

from typing import Annotated

import httpx
from fastapi import Depends, Request

from app.db.embedding_repository import EmbeddingRepository
from app.db.fill_task_repository import FillTaskRepository
from app.db.generation_repository import GenerationRepository
from app.db.knowledge_repository import KnowledgeRepository
from app.db.message_repository import MessageRepository
from app.db.open_item_repository import OpenItemRepository
from app.db.plan_repository import PlanRepository
from app.db.plan_revision_repository import PlanRevisionRepository
from app.db.plan_section_repository import PlanSectionRepository
from app.db.task_repository import TaskRepository
from app.model_config import ModelConfigReader
from app.providers.embedding_client import EmbeddingClient
from app.providers.key_store import KeyStore
from app.providers.model_client import ModelClient
from app.retrieval.service import RetrievalService


def get_db_path(request: Request) -> str:
    """当前应用的 SQLite 库路径（由 create_app 写入 app.state）。"""
    return request.app.state.db_path


def get_data_dir(request: Request) -> str:
    """当前应用的运行时数据目录（成品落盘位置，`data/` 白名单）。"""
    return request.app.state.data_dir


def get_templates_dir(request: Request) -> str:
    """当前应用的模板目录（内置默认模板落盘位置，`templates/` 白名单）。"""
    return request.app.state.templates_dir


def get_task_repository(db_path: str = Depends(get_db_path)) -> TaskRepository:
    """任务仓库依赖。"""
    return TaskRepository(db_path)


def get_message_repository(db_path: str = Depends(get_db_path)) -> MessageRepository:
    """对话消息仓库依赖（拷问轮次的提问与回答同序落库）。"""
    return MessageRepository(db_path)


def get_plan_repository(db_path: str = Depends(get_db_path)) -> PlanRepository:
    """结构化方案仓库依赖（draft/confirmed + 确认时间）。"""
    return PlanRepository(db_path)


def get_open_item_repository(db_path: str = Depends(get_db_path)) -> OpenItemRepository:
    """待确认事项仓库依赖（来源轮次 / 条目 / 状态）。"""
    return OpenItemRepository(db_path)


def get_plan_revision_repository(db_path: str = Depends(get_db_path)) -> PlanRevisionRepository:
    """方案版本记录仓库依赖（对话式修订留痕，旧版本不可丢）。"""
    return PlanRevisionRepository(db_path)


def get_plan_section_repository(
    db_path: str = Depends(get_db_path),
) -> PlanSectionRepository:
    """成品章节仓库依赖（一章一行，唯一键「方案 + 序号」）。"""
    return PlanSectionRepository(db_path)


def get_generation_repository(db_path: str = Depends(get_db_path)) -> GenerationRepository:
    """成品（成品文件）读写依赖（表未落地时只读计数仍计 0）。"""
    return GenerationRepository(db_path)


def get_knowledge_repository(db_path: str = Depends(get_db_path)) -> KnowledgeRepository:
    """知识库仓库依赖（来源 / 文档 / 分块三表的唯一读写入口，只认不隶属任务的资料）。"""
    return KnowledgeRepository(db_path)


def get_embedding_repository(db_path: str = Depends(get_db_path)) -> EmbeddingRepository:
    """向量仓库依赖（`embeddings` 表的唯一写入 / 校验读取入口）。"""
    return EmbeddingRepository(db_path)


def get_fill_task_repository(db_path: str = Depends(get_db_path)) -> FillTaskRepository:
    """填充任务记录仓库依赖（`fill_tasks` 表的唯一写入入口）。"""
    return FillTaskRepository(db_path)


def get_key_store(request: Request) -> KeyStore:
    """密钥库依赖（默认写 Windows 凭据管理器；测试注入内存替身）。"""
    return request.app.state.key_store


def get_model_client(request: Request) -> ModelClient:
    """模型客户端依赖（fake 注入点 1）。"""
    return request.app.state.model_client


def get_model_config_reader(request: Request) -> ModelConfigReader:
    """模型配置读取器依赖（`.env` > 界面保存值 > 空，每字段现解析）。"""
    return request.app.state.model_config_reader


def get_model_test_http_client(request: Request) -> httpx.Client | None:
    """连接测试的 httpx 客户端注入接缝（默认 None＝真实连接）。

    测试在 `app.state.model_test_http_client` 放 MockTransport 客户端，
    保证 `POST /api/settings/model/test` 在进程内可测、不出网。
    """
    return getattr(request.app.state, "model_test_http_client", None)


def get_embedding_client(request: Request) -> EmbeddingClient:
    """嵌入客户端依赖（fake 注入点 3）。

    生产默认按单份模型配置构造百炼客户端（保存后无需重启）；
    测试注入确定性假向量，**绝不让普通测试真的调外部嵌入服务**。
    """
    return request.app.state.embedding_client


def get_retrieval_service(
    request: Request,
    db_path: str = Depends(get_db_path),
) -> RetrievalService:
    """知识库检索服务依赖（工单 21 / 23）。

    每次请求构造一个：它无状态、只持有库路径与嵌入客户端，构造代价可忽略。
    为什么不缓存到 `app.state`：缓存会让「换嵌入模型后重建索引」这类操作需要额外
    的失效逻辑，而这层本来就没有值得省的初始化成本。

    嵌入客户端从 `request.app.state` 直接取（与 `get_embedding_client` 同一个来源），
    这样本函数只需要一个 `Depends`，不必为第二个依赖再写一次默认参数。
    """
    return RetrievalService(db_path=db_path, embedding_client=request.app.state.embedding_client)


# Annotated 别名：路由以类型标注声明依赖，避免在参数默认值里调用 Depends。
TaskRepositoryDep = Annotated[TaskRepository, Depends(get_task_repository)]
MessageRepositoryDep = Annotated[MessageRepository, Depends(get_message_repository)]
PlanRepositoryDep = Annotated[PlanRepository, Depends(get_plan_repository)]
OpenItemRepositoryDep = Annotated[OpenItemRepository, Depends(get_open_item_repository)]
PlanRevisionRepositoryDep = Annotated[PlanRevisionRepository, Depends(get_plan_revision_repository)]
PlanSectionRepositoryDep = Annotated[PlanSectionRepository, Depends(get_plan_section_repository)]
GenerationRepositoryDep = Annotated[GenerationRepository, Depends(get_generation_repository)]
FillTaskRepositoryDep = Annotated[FillTaskRepository, Depends(get_fill_task_repository)]
KnowledgeRepositoryDep = Annotated[KnowledgeRepository, Depends(get_knowledge_repository)]
EmbeddingRepositoryDep = Annotated[EmbeddingRepository, Depends(get_embedding_repository)]
DataDirDep = Annotated[str, Depends(get_data_dir)]
TemplatesDirDep = Annotated[str, Depends(get_templates_dir)]
KeyStoreDep = Annotated[KeyStore, Depends(get_key_store)]
ModelClientDep = Annotated[ModelClient, Depends(get_model_client)]
ModelConfigReaderDep = Annotated[ModelConfigReader, Depends(get_model_config_reader)]
ModelTestHttpClientDep = Annotated[httpx.Client | None, Depends(get_model_test_http_client)]
EmbeddingClientDep = Annotated[EmbeddingClient, Depends(get_embedding_client)]
RetrievalServiceDep = Annotated[RetrievalService, Depends(get_retrieval_service)]

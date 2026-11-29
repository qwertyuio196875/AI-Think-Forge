"""单配置模型设置的请求 / 响应模型（工单 #46）。

响应永不回传密钥，只给 `has_key`；`sources` 标注每字段生效来源
（`env` / `saved` / `default`），env 命中的字段界面只读。
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from app.providers.errors import ConnectionCategory


class ModelConfigResponse(BaseModel):
    """GET / PUT /api/settings/model 响应：四项配置（除密钥）+ 存在性 + 来源。"""

    base_url: str
    model: str
    embedding_model: str
    has_key: bool
    sources: dict[str, str]


class ModelConfigUpdate(BaseModel):
    """PUT /api/settings/model 与 POST /api/settings/model/test 的请求体。

    字段省略 = 不动 / 用已解析值；空串 = 清除保存值（test 中视为未提供）。
    """

    model_config = ConfigDict(extra="forbid")

    base_url: str | None = None
    model: str | None = None
    embedding_model: str | None = None
    api_key: str | None = None


class ConnectionTestResult(BaseModel):
    """连接测试结果（沿用旧 provider 测试的形状，分类见 errors.py）。"""

    ok: bool
    category: ConnectionCategory
    message: str

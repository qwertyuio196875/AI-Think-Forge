"""模型设置路由（工单 #46）：GET / PUT /api/settings/model + 连接测试。

单份 OpenAI 兼容配置（base_url / api_key / 对话模型 / 嵌入模型）：
- 读取顺序 `.env` > 界面保存值 > 空；env 命中的字段 PUT 不覆盖，GET 标 `env`。
- 密钥只进系统凭据管理器（`KeyStore`），永不写 SQLite、不入响应、不入日志。
- 连接测试用传入值（优先）或已解析配置发一次最小 chat 请求，失败按
  `providers/errors.py` 分类为可读中文结果，不回堆栈。
"""

from __future__ import annotations

import logging

import httpx
from fastapi import APIRouter, HTTPException, status

from app.api.deps import KeyStoreDep, ModelConfigReaderDep, ModelTestHttpClientDep
from app.model_config import ModelConfigReader
from app.models.settings import (
    ConnectionTestResult,
    ModelConfigResponse,
    ModelConfigUpdate,
)
from app.providers.errors import ConnectionCategory, classify_exception
from app.providers.key_store import KeyStore, KeyStoreUnavailableError
from app.providers.openai_client import OpenAICompatibleClient

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/settings/model", tags=["settings"])

# 连接测试的最小探针（沿用旧 provider 测试的 prompt）。
# 输出上限不能太小：带推理过程的模型会把预算耗在思考上，16 个 token 会被判成
# 「输出被截断」的假失败（真实联调时 qwen/deepseek 系列均复现）。
CONNECTION_TEST_PROMPT = "ping"
CONNECTION_TEST_MAX_TOKENS = 512
CONNECTION_TEST_TIMEOUT_SECONDS = 30.0

# 分类 -> 可读中文前缀（上游消息追加在后，帮助用户自行核对）。
_CATEGORY_LABELS: dict[ConnectionCategory, str] = {
    ConnectionCategory.network_error: "无法连接到该 Base URL，请检查网络与地址",
    ConnectionCategory.auth_error: "认证失败，请检查 API Key 是否正确",
    ConnectionCategory.model_error: "模型名无效，请检查模型名是否与服务商一致",
    ConnectionCategory.insufficient_balance: "账户余额不足，请检查服务商账单",
    ConnectionCategory.rate_limited: "请求频率受限，请稍后重试",
    ConnectionCategory.request_error: "请求被拒绝",
    ConnectionCategory.server_error: "服务端错误，请稍后重试",
}

# 字段 -> 界面文案（未配置提示里列出缺哪几项）。
_FIELD_LABELS = {"base_url": "Base URL", "model": "对话模型", "api_key": "API Key"}


def _to_response(reader: ModelConfigReader, key_store: KeyStore) -> ModelConfigResponse:
    config = reader.resolve()
    return ModelConfigResponse(
        base_url=config.base_url,
        model=config.model,
        embedding_model=config.embedding_model,
        has_key=bool(config.api_key) or key_store.has_key(),
        sources=dict(config.sources),
    )


@router.get("", response_model=ModelConfigResponse)
def get_model_config(reader: ModelConfigReaderDep, key_store: KeyStoreDep) -> ModelConfigResponse:
    """返回当前生效配置与每字段来源；永不回传密钥。"""
    return _to_response(reader, key_store)


@router.put("", response_model=ModelConfigResponse)
def update_model_config(
    payload: ModelConfigUpdate,
    reader: ModelConfigReaderDep,
    key_store: KeyStoreDep,
) -> ModelConfigResponse:
    """保存非敏感三项到 settings 表；api_key 字段非空时写入凭据管理器。

    只提交请求体里**显式出现**的字段（`exclude_unset`）：清除密钥时前端只发
    `{api_key: ""}`，若不区分「未提供」与「空串」，base_url/model/embedding_model
    会被连带清空。env 命中的字段跳过不覆盖；`api_key=""` 表示删除已保存密钥。
    """
    reader.save(payload.model_dump(exclude_unset=True))
    if payload.api_key is not None:
        key = payload.api_key.strip()
        try:
            if key:
                key_store.set_key(key)
            else:
                key_store.delete_key()
        except KeyStoreUnavailableError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return _to_response(reader, key_store)


@router.post("/test", response_model=ConnectionTestResult)
def test_model_config(
    payload: ModelConfigUpdate,
    reader: ModelConfigReaderDep,
    key_store: KeyStoreDep,
    http_client: ModelTestHttpClientDep,
) -> ConnectionTestResult:
    """连接测试：传入值优先、否则用已解析配置，发一次最小 chat 请求。

    刻意捕获所有异常——分类上报就是本接口的职责；未配置时不发起网络调用，
    直接返回可读的「未配置」结果。
    """
    config = reader.resolve()
    base_url = (payload.base_url or config.base_url).strip()
    model = (payload.model or config.model).strip()
    api_key = (payload.api_key or config.api_key or "").strip()

    missing = [
        _FIELD_LABELS[name]
        for name, value in (
            ("base_url", base_url),
            ("model", model),
            ("api_key", api_key),
        )
        if not value
    ]
    if missing:
        return ConnectionTestResult(
            ok=False,
            category=ConnectionCategory.request_error,
            message="尚未配置：" + "、".join(missing) + "。请在设置页填写或写入 .env。",
        )

    client = OpenAICompatibleClient(
        base_url=base_url,
        model_name=model,
        api_key=api_key,
        http_client=http_client,
    )
    try:
        client.complete(
            [{"role": "user", "content": CONNECTION_TEST_PROMPT}],
            max_tokens=CONNECTION_TEST_MAX_TOKENS,
            timeout=CONNECTION_TEST_TIMEOUT_SECONDS,
        )
    except (httpx.HTTPError, OSError) as exc:
        category, detail = classify_exception(exc)
        logger.warning("连接测试失败 category=%s", category.value)
        label = _CATEGORY_LABELS.get(category, "连接失败")
        message = f"{label}（{detail}）" if detail else label
        return ConnectionTestResult(ok=False, category=category, message=message)
    except Exception as exc:  # noqa: BLE001 — 测试接口必须吞掉一切失败并归类
        category, detail = classify_exception(exc)
        logger.warning("连接测试失败 category=%s", category.value)
        message = detail or "连接失败"
        return ConnectionTestResult(ok=False, category=category, message=message)

    return ConnectionTestResult(ok=True, category=ConnectionCategory.ok, message="连接成功")

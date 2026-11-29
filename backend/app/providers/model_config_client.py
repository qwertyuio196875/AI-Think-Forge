"""单配置模型客户端（工单 #46）：`app.state.model_client` 的默认实现。

取代 `ProviderBackedModelClient`：不再有 provider 表 / 默认行 / 任务级覆盖，
每次 `complete()` 从 `ModelConfigReader.resolve()` 现取 base_url / 模型名 / 密钥，
构造 `OpenAICompatibleClient` 委托调用——界面保存或 .env 修改后无需重启即生效。
"""

from __future__ import annotations

import httpx

from app.model_config import ModelConfigReader
from app.providers.model_client import ModelCallError
from app.providers.openai_client import (
    DEFAULT_MAX_TOKENS,
    DEFAULT_TIMEOUT_SECONDS,
    OpenAICompatibleClient,
)

# 未配置时的可读提示（路由层转 502 detail；引导去设置页或 .env）。
NO_CONFIG_MESSAGE = (
    "尚未配置模型：请在设置页填写 Base URL 与模型名（密钥可在设置页保存，"
    "或写入 .env 的 THINKFORGE_API_KEY）"
)


class ModelConfigClient:
    """从模型配置读取器解析参数、内部挂真实 httpx 直连客户端的 `ModelClient`。"""

    def __init__(
        self,
        reader: ModelConfigReader,
        *,
        http_client: httpx.Client | None = None,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
        max_tokens: int = DEFAULT_MAX_TOKENS,
    ) -> None:
        self.reader = reader
        self._http_client = http_client
        self._timeout_seconds = timeout_seconds
        self._max_tokens = max_tokens

    def _client(self, model: str | None = None) -> OpenAICompatibleClient:
        config = self.reader.resolve()
        base_url = config.base_url.strip()
        model_name = (model or config.model).strip()
        if not base_url or not model_name:
            raise ModelCallError(NO_CONFIG_MESSAGE)
        return OpenAICompatibleClient(
            base_url=base_url,
            model_name=model_name,
            api_key=config.api_key,
            timeout_seconds=self._timeout_seconds,
            max_tokens=self._max_tokens,
            http_client=self._http_client,
        )

    def complete(
        self,
        messages: list[dict],
        *,
        model: str | None = None,
        max_tokens: int | None = None,
        timeout: float | None = None,
    ) -> str:
        """每次调用现解析配置；`model` 显式传入时优先于配置中的对话模型。"""
        return self._client(model).complete(
            messages, model=model, max_tokens=max_tokens, timeout=timeout
        )

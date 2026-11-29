"""模型 API 密钥的存取（工单 #46 起：全应用单条目）。

密钥只进系统凭据管理器（Windows Credential Manager，经 `keyring` 库），
**永不**写 SQLite / 源码 / Git / 前端 / 日志。旧「按 provider 名多条目」
（`ThinkForge/provider/<name>`）已随多供应商体系删除。

条目固定：service=`ThinkForge/model`，username=`api_key`。
"""

from __future__ import annotations

import logging
from typing import Protocol

logger = logging.getLogger(__name__)

SERVICE_NAME = "ThinkForge/model"
KEY_USERNAME = "api_key"


class KeyStoreUnavailableError(RuntimeError):
    """凭据管理器不可用：保存密钥失败，提示改用 .env（绝不吞成成功）。"""


class KeyStore(Protocol):
    """单条目密钥存取接口（fake 注入接缝）。"""

    def set_key(self, api_key: str) -> None:
        """写入或覆盖唯一的模型 API 密钥。"""

    def get_key(self) -> str | None:
        """读取密钥；未配置或后端异常时按未配置处理（返回 None）。"""

    def delete_key(self) -> None:
        """删除已保存的密钥（幂等）。"""

    def has_key(self) -> bool:
        """是否已保存密钥。"""


class KeyringKeyStore:
    """基于 `keyring` 的单条目实现；测试用桩模块注入 `keyring_module`。"""

    def __init__(self, keyring_module: object | None = None) -> None:
        if keyring_module is None:
            import keyring as default_keyring

            keyring_module = default_keyring
        self._keyring = keyring_module

    def set_key(self, api_key: str) -> None:
        try:
            self._keyring.set_password(SERVICE_NAME, KEY_USERNAME, api_key)  # type: ignore[attr-defined]
        except Exception as exc:
            # 保存失败必须让调用方知道：返回可读错误提示改用 .env，不吞成成功。
            raise KeyStoreUnavailableError(
                "系统凭据管理器不可用，无法保存密钥：请把 THINKFORGE_API_KEY 写入 .env 后重启应用"
            ) from exc

    def get_key(self) -> str | None:
        try:
            value = self._keyring.get_password(SERVICE_NAME, KEY_USERNAME)  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001 — 读失败按未配置处理（调用方走 env / 空值路径），不阻断流程
            logger.warning("读取密钥失败，按未配置处理")
            return None
        return value or None

    def delete_key(self) -> None:
        try:
            self._keyring.delete_password(SERVICE_NAME, KEY_USERNAME)  # type: ignore[attr-defined]
        except Exception as exc:  # noqa: BLE001 — 条目不存在等删除异常按幂等处理
            logger.debug("删除密钥异常按幂等忽略：%s", exc)

    def has_key(self) -> bool:
        return bool(self.get_key())

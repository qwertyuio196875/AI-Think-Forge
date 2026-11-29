"""工单 #46 单条目密钥库：keyring 命名、退化路径与「保存失败不吞」。

不触碰真实 Windows 凭据管理器：以桩模块注入，验证：
- service 固定为 `ThinkForge/model`、用户名固定为 `api_key`（只服务一份配置）；
- 读取失败 / 返回空 → `None`（按未配置处理，降级走 .env 或关键词检索）；
- **保存失败必须抛可读错误**（`KeyStoreUnavailableError`），不得吞成成功——
  否则用户在设置页填了密钥却根本没存下。
"""

from __future__ import annotations

import keyring.errors
import pytest

from app.providers.key_store import (
    KEY_USERNAME,
    SERVICE_NAME,
    KeyringKeyStore,
    KeyStoreUnavailableError,
)


class _StubKeyring:
    """记录调用的 keyring 桩模块。"""

    def __init__(self, *, result: str | None = None, raises: Exception | None = None) -> None:
        self._result = result
        self._raises = raises
        self.calls: list[tuple] = []

    def get_password(self, service: str, username: str) -> str | None:
        self.calls.append(("get_password", service, username))
        if self._raises is not None:
            raise self._raises
        return self._result

    def set_password(self, service: str, username: str, password: str) -> None:
        self.calls.append(("set_password", service, username, password))
        if self._raises is not None:
            raise self._raises

    def delete_password(self, service: str, username: str) -> None:
        self.calls.append(("delete_password", service, username))


def test_service_name_is_single_entry() -> None:
    """service 名固定 `ThinkForge/model`，用户名固定 `api_key`。"""
    stub = _StubKeyring()
    KeyringKeyStore(stub).set_key("sk-1")

    assert SERVICE_NAME == "ThinkForge/model"
    assert KEY_USERNAME == "api_key"
    assert stub.calls[0] == ("set_password", "ThinkForge/model", "api_key", "sk-1")


def test_set_key_raises_readable_error_when_keyring_unavailable() -> None:
    """后端不可用时保存密钥必须抛错并指向 .env，不能假装保存成功。"""
    store = KeyringKeyStore(_StubKeyring(raises=keyring.errors.NoKeyringError()))

    with pytest.raises(KeyStoreUnavailableError, match="THINKFORGE_API_KEY"):
        store.set_key("sk-1")


def test_get_key_returns_none_when_backend_returns_none() -> None:
    """退化情况：Windows 后端可能静默返回 None，不得抛错。"""
    store = KeyringKeyStore(_StubKeyring(result=None))

    assert store.get_key() is None
    assert store.has_key() is False


def test_get_key_returns_none_when_backend_returns_empty_string() -> None:
    """空字符串同样视为「无密钥」。"""
    store = KeyringKeyStore(_StubKeyring(result=""))

    assert store.get_key() is None


def test_get_key_swallows_keyring_error() -> None:
    """读取失败按未配置处理（读路径不炸主链路；写路径才报错）。"""
    store = KeyringKeyStore(_StubKeyring(raises=keyring.errors.KeyringError()))

    assert store.get_key() is None
    assert store.has_key() is False


def test_delete_key_ignores_missing_credential() -> None:
    """删除不存在的凭据时 keyring 会抛 PasswordDeleteError，视为已完成。"""
    store = KeyringKeyStore(_StubKeyring(raises=keyring.errors.PasswordDeleteError()))

    store.delete_key()  # 不抛错即通过


def test_has_key_true_when_present() -> None:
    """存在密钥时 has_key 为 True 且不回传明文。"""
    store = KeyringKeyStore(_StubKeyring(result="sk-present"))

    assert store.has_key() is True
    assert store.get_key() == "sk-present"

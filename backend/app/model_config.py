"""单份 OpenAI 兼容模型配置（工单 #46）：`.env` > 界面保存值 > 空。

取代旧的「多供应商（provider）」体系：全应用只有四个配置项——
`base_url` / `api_key` / 对话模型 `model` / 嵌入模型 `embedding_model`。

- 来源优先级按**字段**解析：环境变量命中即生效（标记 `env`，界面只读）；
  否则读 `settings` 表的保存值（key 形如 `model_config.base_url`）；再否则为空。
- 密钥不落 SQLite：保存值走系统凭据管理器（`app.providers.key_store`），
  读取顺序同样是 env（`THINKFORGE_API_KEY`）> keyring > 空。
- 每次 `resolve()` 现取，界面保存后无需重启即生效。
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from app.db.database import connect
from app.providers.key_store import KeyStore

# 统一后的环境变量名（旧的 THINKFORGE_EMBEDDING_BASE_URL/_API_KEY 已废弃）。
ENV_BASE_URL = "THINKFORGE_BASE_URL"
ENV_API_KEY = "THINKFORGE_API_KEY"
ENV_MODEL = "THINKFORGE_MODEL"
ENV_EMBEDDING_MODEL = "THINKFORGE_EMBEDDING_MODEL"

# 非敏感三项在 `settings` 表里的 key 前缀（不新建表）。
SETTINGS_PREFIX = "model_config."

SOURCE_ENV = "env"
SOURCE_SAVED = "saved"
SOURCE_DEFAULT = "default"

# (字段名, env 变量名, settings key)；api_key 不在其中——它不落库。
_PLAIN_FIELDS: tuple[tuple[str, str, str], ...] = (
    ("base_url", ENV_BASE_URL, f"{SETTINGS_PREFIX}base_url"),
    ("model", ENV_MODEL, f"{SETTINGS_PREFIX}model"),
    ("embedding_model", ENV_EMBEDDING_MODEL, f"{SETTINGS_PREFIX}embedding_model"),
)


@dataclass(frozen=True)
class ModelConfig:
    """解析后的单份模型配置。`sources` 记录每字段来源（env/saved/default）。"""

    base_url: str = ""
    api_key: str | None = None
    model: str = ""
    embedding_model: str = ""
    sources: Mapping[str, str] = field(default_factory=dict)


class ModelConfigReader:
    """按字段解析 env → settings 表保存值 → 空；密钥另走 key_store。"""

    def __init__(
        self,
        db_path: str | Path,
        key_store: KeyStore,
        env: Mapping[str, str] | None = None,
    ) -> None:
        self._db_path = db_path
        self._key_store = key_store
        self._env: Mapping[str, str] = os.environ if env is None else env

    def resolve(self) -> ModelConfig:
        """现取一份配置（含来源标记），供 GET 展示与各客户端每次调用解析。"""
        saved = self._saved_values()
        values: dict[str, str] = {}
        sources: dict[str, str] = {}
        for name, env_key, setting_key in _PLAIN_FIELDS:
            env_value = (self._env.get(env_key) or "").strip()
            if env_value:
                values[name], sources[name] = env_value, SOURCE_ENV
                continue
            saved_value = (saved.get(setting_key) or "").strip()
            values[name] = saved_value
            sources[name] = SOURCE_SAVED if saved_value else SOURCE_DEFAULT

        env_key_value = (self._env.get(ENV_API_KEY) or "").strip()
        if env_key_value:
            api_key, sources["api_key"] = env_key_value, SOURCE_ENV
        else:
            stored = self._key_store.get_key()
            api_key = stored or None
            sources["api_key"] = SOURCE_SAVED if stored else SOURCE_DEFAULT

        return ModelConfig(
            base_url=values["base_url"],
            api_key=api_key,
            model=values["model"],
            embedding_model=values["embedding_model"],
            sources=sources,
        )

    def save(self, values: Mapping[str, str | None]) -> ModelConfig:
        """保存界面提交的三项非敏感配置；env 命中的字段不覆盖（保持 env 优先）。

        传入空串表示清除保存值；未出现在 `values` 里的字段不动。
        """
        with connect(self._db_path) as connection:
            for name, env_key, setting_key in _PLAIN_FIELDS:
                if name not in values:
                    continue
                if (self._env.get(env_key) or "").strip():
                    # env 命中时保存值本就不生效，也避免 PUT 悄悄改写界面显示。
                    continue
                value = (values[name] or "").strip()
                if value:
                    connection.execute(
                        "INSERT INTO settings (key, value) VALUES (?, ?) "
                        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                        (setting_key, value),
                    )
                else:
                    connection.execute("DELETE FROM settings WHERE key = ?", (setting_key,))
            connection.commit()
        return self.resolve()

    def _saved_values(self) -> dict[str, str]:
        with connect(self._db_path) as connection:
            rows = connection.execute(
                "SELECT key, value FROM settings WHERE key LIKE ?",
                (f"{SETTINGS_PREFIX}%",),
            ).fetchall()
        return {row["key"]: row["value"] or "" for row in rows}

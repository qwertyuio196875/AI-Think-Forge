"""工单 #46 单份模型配置：读取优先级、设置 API、密钥纪律与旧库迁移。

覆盖：
- `ModelConfigReader.resolve()`：每字段 `.env` > settings 表保存值 > 空，来源标注；
- `save()`：env 命中字段不覆盖、空串清除保存值；
- `GET/PUT /api/settings/model`：永不回传密钥、密钥只进（内存替身）凭据管理器；
- keyring 不可用时保存密钥返回可读错误（409），不吞成成功；
- 旧库迁移：providers 表 / `providers_seeded_v1` 标记 / `tasks.provider_id` 列被清理，
  既有任务行保留。
"""

from __future__ import annotations

import sqlite3

from fakes import InMemoryKeyStore, fake_key

from app.db.database import init_db
from app.model_config import (
    ENV_API_KEY,
    ENV_BASE_URL,
    ENV_EMBEDDING_MODEL,
    ENV_MODEL,
    ModelConfigReader,
)


def _reader(tmp_path, key_store=None, env=None) -> ModelConfigReader:
    db_path = str(tmp_path / "cfg.db")
    init_db(db_path)
    return ModelConfigReader(db_path, key_store or InMemoryKeyStore(), env=env or {})


# --------------------------------------------------------------------------- #
# 读取器：env > 保存值 > 空
# --------------------------------------------------------------------------- #


def test_resolve_env_wins_and_is_labelled(tmp_path) -> None:
    """四项全走 env 时值为 env 内容，来源标 `env`；密钥同样 env 优先。"""
    reader = _reader(
        tmp_path,
        env={
            ENV_BASE_URL: "https://env.example.com/v1",
            ENV_MODEL: "env-model",
            ENV_EMBEDDING_MODEL: "env-embed",
            ENV_API_KEY: "sk-env",
        },
    )

    config = reader.resolve()

    assert config.base_url == "https://env.example.com/v1"
    assert config.model == "env-model"
    assert config.embedding_model == "env-embed"
    assert config.api_key == "sk-env"
    assert set(config.sources.values()) == {"env"}


def test_resolve_falls_back_to_saved_values(tmp_path) -> None:
    """没有 env 时用 settings 表保存值，来源标 `saved`；密钥来自 KeyStore。"""
    key_store = InMemoryKeyStore()
    reader = _reader(tmp_path, key_store)
    reader.save({"base_url": "https://saved.example.com", "model": "saved-model"})
    key_store.set_key(fake_key("saved"))

    config = reader.resolve()

    assert config.base_url == "https://saved.example.com"
    assert config.model == "saved-model"
    assert config.embedding_model == ""
    assert config.api_key == fake_key("saved")
    assert config.sources["base_url"] == "saved"
    assert config.sources["embedding_model"] == "default"


def test_resolve_empty_when_nothing_configured(tmp_path) -> None:
    """两层都没有：空值 + 来源 `default`，由上层决定降级。"""
    config = _reader(tmp_path).resolve()

    assert config.base_url == ""
    assert config.model == ""
    assert config.api_key is None
    assert config.sources == {
        "base_url": "default",
        "model": "default",
        "embedding_model": "default",
        "api_key": "default",
    }


def test_save_skips_env_fields_and_clears_empty(tmp_path) -> None:
    """env 命中的字段保存时被跳过；空串把已保存值删掉（等于清除）。"""
    reader = _reader(tmp_path, env={ENV_MODEL: "env-model"})

    reader.save({"base_url": "https://a.example.com", "model": "ignored"})
    assert reader.resolve().model == "env-model"
    assert reader.resolve().base_url == "https://a.example.com"

    reader.save({"base_url": ""})
    assert reader.resolve().base_url == ""


def test_saved_values_never_touch_api_key(tmp_path) -> None:
    """save() 只处理非敏感三项；即使传了 api_key 也绝不落 SQLite。"""
    reader = _reader(tmp_path)

    reader.save({"api_key": fake_key("leak")})  # type: ignore[dict-item]

    connection = sqlite3.connect(str(tmp_path / "cfg.db"))
    try:
        rows = connection.execute("SELECT value FROM settings").fetchall()
    finally:
        connection.close()

    assert all(fake_key("leak") not in value for (value,) in rows)


# --------------------------------------------------------------------------- #
# 设置 API：GET / PUT（经 TestClient 进程内接缝）
# --------------------------------------------------------------------------- #


def test_get_returns_fields_sources_and_has_key_never_the_key(client, app) -> None:
    """GET 永不回传密钥，只给 has_key；保存后 has_key 为 True。"""
    assert client.get("/api/settings/model").json() == {
        "base_url": "",
        "model": "",
        "embedding_model": "",
        "has_key": False,
        "sources": {
            "base_url": "default",
            "model": "default",
            "embedding_model": "default",
            "api_key": "default",
        },
    }

    put = client.put(
        "/api/settings/model",
        json={"base_url": "https://b.example.com", "api_key": fake_key("ui")},
    )

    assert put.status_code == 200
    body = put.json()
    assert body["base_url"] == "https://b.example.com"
    assert body["has_key"] is True
    for response_text in (put.text, client.get("/api/settings/model").text):
        assert fake_key("ui") not in response_text


def test_put_env_field_is_not_overwritten(client, app, db_path, key_store) -> None:
    """env 命中的字段：PUT 提交新值也保持 env 值，且来源标 `env`（只读）。"""
    app.state.model_config_reader = ModelConfigReader(
        db_path, key_store, env={"THINKFORGE_MODEL": "env-model"}
    )

    response = client.put("/api/settings/model", json={"model": "typed-over"})

    assert response.json()["model"] == "env-model"
    assert response.json()["sources"]["model"] == "env"


def test_put_api_key_empty_string_deletes_key(client, app, key_store) -> None:
    """`api_key=""` 语义是删除已保存密钥，不是保存空串。"""
    client.put("/api/settings/model", json={"api_key": fake_key("to-delete")})
    assert key_store.api_key == fake_key("to-delete")

    body = client.put("/api/settings/model", json={"api_key": ""}).json()

    assert body["has_key"] is False
    assert key_store.api_key is None


def test_put_clearing_key_keeps_other_saved_fields(client, key_store) -> None:
    """清除密钥只发 `{api_key: ""}`：PUT 只保存请求体里显式出现的字段，不得顺带清空其余三项。"""
    client.put(
        "/api/settings/model",
        json={
            "base_url": "https://keep.example.com",
            "model": "keep-model",
            "embedding_model": "keep-embed",
            "api_key": fake_key("keep"),
        },
    )

    body = client.put("/api/settings/model", json={"api_key": ""}).json()

    assert body["has_key"] is False
    assert key_store.api_key is None
    assert body["base_url"] == "https://keep.example.com"
    assert body["model"] == "keep-model"
    assert body["embedding_model"] == "keep-embed"


def test_put_key_when_keyring_unavailable_is_409(client, app, db_path) -> None:
    """keyring 不可用：返回可读错误提示改用 .env，绝不吞成保存成功。"""
    from app.api.deps import get_key_store

    broken = InMemoryKeyStore(raise_on_set=True)
    app.dependency_overrides[get_key_store] = lambda: broken
    app.state.model_config_reader = ModelConfigReader(db_path, broken, env={})

    response = client.put("/api/settings/model", json={"api_key": fake_key("nope")})

    assert response.status_code == 409
    assert "凭据管理器不可用" in response.json()["detail"]
    assert fake_key("nope") not in response.text


def test_put_rejects_unknown_fields(client) -> None:
    """请求体 extra=forbid：拼错的字段直接 422，不静默忽略。"""
    response = client.put("/api/settings/model", json={"kind": "turbo"})

    assert response.status_code == 422


# --------------------------------------------------------------------------- #
# 旧库迁移：providers 残留清理（幂等）
# --------------------------------------------------------------------------- #


def _make_legacy_db(path: str) -> None:
    """手造升级前形态：providers 表 + 播种标记 + tasks.provider_id 列与数据。"""
    connection = sqlite3.connect(path)
    try:
        connection.executescript(
            """
            CREATE TABLE tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                kind TEXT NOT NULL,
                title TEXT,
                provider_id INTEGER,
                status TEXT NOT NULL DEFAULT 'in_progress',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE providers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                base_url TEXT NOT NULL,
                model_name TEXT NOT NULL,
                is_default INTEGER NOT NULL DEFAULT 0,
                kind TEXT
            );
            CREATE TABLE settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            INSERT INTO tasks (kind, title, provider_id, created_at, updated_at)
            VALUES ('creation', '旧任务', 2, 'x', 'x');
            INSERT INTO providers (name, base_url, model_name, is_default)
            VALUES ('DeepSeek 主流程', 'https://api.deepseek.com', 'deepseek-flash', 1);
            INSERT INTO settings (key, value) VALUES ('providers_seeded_v1', '1');
            """
        )
        connection.commit()
    finally:
        connection.close()


def test_legacy_provider_residue_is_migrated_out(tmp_path) -> None:
    """init_db 后：表、标记、列都没了，任务行还在（数据无损）。"""
    db_path = str(tmp_path / "legacy.db")
    _make_legacy_db(db_path)

    init_db(db_path)
    # 幂等：再跑一次不炸
    init_db(db_path)

    connection = sqlite3.connect(db_path)
    connection.row_factory = sqlite3.Row
    try:
        tables = {
            row[0]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        columns = {
            row["name"] for row in connection.execute("SELECT name FROM pragma_table_info('tasks')")
        }
        flag = connection.execute(
            "SELECT 1 FROM settings WHERE key = 'providers_seeded_v1'"
        ).fetchone()
        rows = connection.execute("SELECT title, status FROM tasks ORDER BY id").fetchall()
    finally:
        connection.close()

    assert "providers" not in tables
    assert "provider_id" not in columns
    assert flag is None
    assert [(row["title"], row["status"]) for row in rows] == [("旧任务", "in_progress")]


def test_dotenv_loader_sets_missing_keys_without_overriding(tmp_path, monkeypatch) -> None:
    """config 导入期的 .env 装载：缺省补上、已有不覆盖、注释与坏行忽略。"""
    import os

    from app.config import _load_dotenv_file

    env_file = tmp_path / ".env"
    env_file.write_text(
        "# 注释行\nTHINKFORGE_DOTENV_PROBE=from-file\n没有等号的一行\n",
        encoding="utf-8",
    )
    monkeypatch.delenv("THINKFORGE_DOTENV_PROBE", raising=False)
    _load_dotenv_file(env_file)
    assert os.environ.get("THINKFORGE_DOTENV_PROBE") == "from-file"

    monkeypatch.setenv("THINKFORGE_DOTENV_PROBE", "from-process")
    _load_dotenv_file(env_file)
    assert os.environ["THINKFORGE_DOTENV_PROBE"] == "from-process"

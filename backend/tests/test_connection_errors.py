"""#46 配置错误分类与连接测试。

两层：
1. 纯函数（`classify_status` / `classify_exception` / `parse_error_body`）独立单测，
   依据 03-deepseek-facts.md §5 的「HTTP 状态码 + error.type」真值表；
   不使用 `error.code`（DeepSeek 恒为 invalid_request_error）。
2. `POST /api/settings/model/test` 经 API 接缝驱动：注入 MockTransport 假传输，
   成功一例 + 三类失败各一例 + 传入值优先 + 未配置可读错误（零真实花费、不联网）。
"""

from __future__ import annotations

import httpx
import pytest
from fakes import fake_key

from app.providers.errors import (
    ConnectionCategory,
    classify_exception,
    classify_status,
    parse_error_body,
)
from app.providers.model_client import chat_completions_url

TEST_URL = "https://api.deepseek.com/chat/completions"


# --------------------------------------------------------------------------- #
# 纯函数：错误分类真值表
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("status_code", "error_type", "message", "expected"),
    [
        (None, None, "connection refused", ConnectionCategory.network_error),
        (401, "authentication_error", "Authentication Fails", ConnectionCategory.auth_error),
        (401, None, "Authentication Fails (governor)", ConnectionCategory.auth_error),
        (400, "invalid_request_error", "Model Not Exist", ConnectionCategory.model_error),
        (400, "invalid_request_error", "unknown model: foo", ConnectionCategory.model_error),
        (
            400,
            "invalid_request_error",
            "max_tokens is out of range",
            ConnectionCategory.request_error,
        ),
        (422, "invalid_request_error", "invalid parameter", ConnectionCategory.request_error),
        (402, None, "insufficient balance", ConnectionCategory.insufficient_balance),
        (429, None, "rate limited", ConnectionCategory.rate_limited),
        (500, None, "internal error", ConnectionCategory.server_error),
        (503, None, "service unavailable", ConnectionCategory.server_error),
    ],
)
def test_classify_status_truth_table(
    status_code: int | None,
    error_type: str | None,
    message: str,
    expected: ConnectionCategory,
) -> None:
    """状态码 + error.type 决定分类；error.code 不参与分支。"""
    assert classify_status(status_code, error_type, message) is expected


def test_parse_error_body_handles_json_envelope() -> None:
    """标准错误信封取 error.type 与 error.message。"""
    body = '{"error":{"message":"Model Not Exist","type":"invalid_request_error","code":"invalid_request_error"}}'

    error_type, message = parse_error_body(body)

    assert error_type == "invalid_request_error"
    assert message == "Model Not Exist"


def test_parse_error_body_handles_plain_text() -> None:
    """GET /models 的 401 是纯文本，解析必须防御性回退。"""
    error_type, message = parse_error_body("Authentication Fails (governor)")

    assert error_type is None
    assert message == "Authentication Fails (governor)"


def test_parse_error_body_handles_empty_body() -> None:
    """空响应体不抛错。"""
    assert parse_error_body("") == (None, "")
    assert parse_error_body("   ") == (None, "")


def test_network_exception_maps_to_network_error() -> None:
    """httpx 连接异常（无状态码）归为 network_error。"""
    category, _ = classify_exception(httpx.ConnectError("all connections failed"))

    assert category is ConnectionCategory.network_error


def test_timeout_exception_maps_to_network_error() -> None:
    """读 / 连接超时同样是无状态码的网络类失败。"""
    category, _ = classify_exception(httpx.ReadTimeout("timed out"))

    assert category is ConnectionCategory.network_error


def test_http_status_exception_maps_by_status() -> None:
    """带响应体的 HTTPStatusError 按状态码 + error.type 分类。"""
    error = httpx.HTTPStatusError(
        "client error",
        request=httpx.Request("POST", TEST_URL),
        response=httpx.Response(
            401,
            text='{"error":{"message":"Authentication Fails","type":"authentication_error"}}',
            request=httpx.Request("POST", TEST_URL),
        ),
    )

    category, message = classify_exception(error)

    assert category is ConnectionCategory.auth_error
    assert message == "Authentication Fails"


def test_chat_completions_url_tolerates_v1_suffix() -> None:
    """base_url 容忍客户端自动补 /v1：只补 chat 路径，不删既有 /v1。"""
    assert chat_completions_url("https://api.deepseek.com") == (
        "https://api.deepseek.com/chat/completions"
    )
    assert chat_completions_url("https://api.deepseek.com/") == (
        "https://api.deepseek.com/chat/completions"
    )
    assert chat_completions_url("https://api.deepseek.com/v1") == (
        "https://api.deepseek.com/v1/chat/completions"
    )


# --------------------------------------------------------------------------- #
# 连接测试：API 接缝 + 注入假传输（不联网）
# --------------------------------------------------------------------------- #


BASE = "https://api.deepseek.com"


def _use_config(client, api_key: str = "sk-probe") -> None:
    """把单份配置经 PUT 保存（走真实读取器 → settings 表 + 内存密钥库）。"""
    response = client.put(
        "/api/settings/model",
        json={
            "base_url": BASE,
            "model": "deepseek-flash",
            "api_key": api_key,
        },
    )
    assert response.status_code == 200


def _inject_transport(app, handler) -> None:
    app.state.model_test_http_client = httpx.Client(transport=httpx.MockTransport(handler))


def test_connection_test_success(client, app) -> None:
    """成功路径：ok + 可读消息；探针打到 chat/completions 并带上密钥。"""
    _use_config(client, "sk-probe")
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        return httpx.Response(200, json={"choices": [{"message": {"content": "pong"}}]})

    _inject_transport(app, handler)

    response = client.post("/api/settings/model/test", json={})

    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["category"] == "ok"
    assert seen["url"] == chat_completions_url(BASE)
    assert seen["auth"] == "Bearer sk-probe"
    # 密钥永不回传（决策 3）：GET/PUT/test 的响应体都不含明文
    assert "sk-probe" not in response.text
    assert "sk-probe" not in client.get("/api/settings/model").text


def test_connection_test_network_error(client, app) -> None:
    """地址不可达：network_error + 中文提示，不回堆栈。"""
    _use_config(client)

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    _inject_transport(app, handler)

    body = client.post("/api/settings/model/test", json={}).json()

    assert body["ok"] is False
    assert body["category"] == "network_error"
    assert "无法连接" in body["message"]
    assert "Traceback" not in body["message"]


def test_connection_test_auth_error(client, app) -> None:
    """鉴权失败：401 → auth_error，消息带「认证失败」。"""
    _use_config(client, "sk-bad")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            401,
            text='{"error":{"message":"Authentication Fails","type":"authentication_error"}}',
        )

    _inject_transport(app, handler)

    body = client.post("/api/settings/model/test", json={}).json()

    assert body["ok"] is False
    assert body["category"] == "auth_error"
    assert "认证失败" in body["message"]


def test_connection_test_model_error(client, app) -> None:
    """模型名无效：400 + invalid_request_error → model_error。"""
    _use_config(client)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            text='{"error":{"message":"Model Not Exist","type":"invalid_request_error",'
            '"code":"invalid_request_error"}}',
        )

    _inject_transport(app, handler)

    body = client.post("/api/settings/model/test", json={}).json()

    assert body["ok"] is False
    assert body["category"] == "model_error"
    assert "模型名无效" in body["message"]


def test_connection_test_uses_payload_over_saved(client, app) -> None:
    """传入值优先于已保存配置：未保存任何配置也能用表单里的值直接测。"""
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        return httpx.Response(200, json={"choices": [{"message": {"content": "pong"}}]})

    _inject_transport(app, handler)

    body = client.post(
        "/api/settings/model/test",
        json={
            "base_url": "https://typed.example.com/v1",
            "model": "some-model",
            "api_key": fake_key("typed"),
        },
    ).json()

    assert body["ok"] is True
    assert seen["url"] == "https://typed.example.com/v1/chat/completions"
    assert seen["auth"] == "Bearer " + fake_key("typed")


def test_connection_test_without_config_is_readable(client, app) -> None:
    """什么都没配：不发起网络调用，直接返回列出缺项的未配置结果。"""
    called = False

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        raise AssertionError("未配置时不应发起请求")

    _inject_transport(app, handler)

    body = client.post("/api/settings/model/test", json={}).json()

    assert called is False
    assert body["ok"] is False
    assert body["category"] == "request_error"
    assert "尚未配置" in body["message"]
    assert "Base URL" in body["message"]

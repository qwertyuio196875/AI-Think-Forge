"""资料分析链路移除后的存在性验证（ADR-0007 决策 3；工单 #44）。

验收：界面与接口里不再有「资料分析」这条路。路由已从注册表摘除，因此
`/api/analysis/**` 一律 404（由 `/api/**` 的通用 JSON 404 承接，不冒充别的资源）。
"""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_analysis_routes_are_gone(client: TestClient) -> None:
    """旧分析接口全部 404，且响应体仍是统一的 JSON 404 结构。"""
    probes = [
        ("GET", "/api/analysis/sources"),
        ("POST", "/api/analysis/sources"),
        ("GET", "/api/analysis/sources/1"),
        ("POST", "/api/analysis/sources/1/analyze"),
        ("GET", "/api/analysis/sources/1/summary"),
        ("POST", "/api/analysis/sources/1/summary/word"),
        ("GET", "/api/analysis/summary-deliverables/1"),
        ("POST", "/api/analysis/sources/url"),
    ]
    for method, path in probes:
        response = getattr(client, method.lower())(path)
        assert response.status_code == 404, f"{method} {path}"
        assert response.json()["detail"], f"{method} {path} 应带统一的 JSON detail"


def test_knowledge_routes_survive_analysis_removal(client: TestClient) -> None:
    """分析移除不影响知识库路由：来源清单仍可读（空库 total = 0）。"""
    body = client.get("/api/knowledge/sources").json()
    assert body["total"] == 0
    assert body["items"] == []

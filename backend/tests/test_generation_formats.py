"""成品格式的对外契约（工单 #45 / ADR-0007 决策 2 / 4）。

生成接口只接受 `docx` 与 `markdown` 两种格式；演示文稿（html / pptx）与 PDF
已随 ADR-0007 切除。本文件钉住：
- 请求已切除的格式 → 422，`detail` 说明可选范围（不给「功能坏了」的错觉）；
- 请求体携带已删除的模板 / 主题参数 → 422（`extra="forbid"`，参数面同步收窄）；
- 缺省请求 → 按 `docx` 生成（既有行为不变）。
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from fakes import ScriptedModelClient
from fastapi.testclient import TestClient

IDEA = "帮我准备一份面向新员工的产品培训"

PLAN_MD = (
    "# 结构化方案\n\n"
    "## 目标\n让新员工在入职两周内掌握产品全貌。\n\n"
    "## 章节\n- 标题：产品全景 ｜ 要点：从三个真实场景切入讲清主线 ｜ 建议字数：600\n"
)


def _frontier_json(*triples: tuple[str, str, str]) -> str:
    frontier = [
        {"title": title, "body": body, "recommended_answer": answer}
        for title, body, answer in triples
    ]
    return json.dumps({"frontier": frontier}, ensure_ascii=False)


def _confirmed_task(client: TestClient, scripted: ScriptedModelClient) -> int:
    """走完拷问 → 收敛 → 确认方案，返回已确认方案的任务 id。"""
    scripted.set_sequence(
        _frontier_json(("Q", "正文", "推荐")),
        json.dumps({"frontier": []}, ensure_ascii=False),
        PLAN_MD,
    )
    task_id = client.post("/api/grilling/tasks", json={"idea": IDEA}).json()["task"]["id"]
    client.post(
        f"/api/grilling/tasks/{task_id}/answers", json={"round_no": 1, "answers": ["答"]}
    )
    client.post(f"/api/grilling/tasks/{task_id}/advance")
    assert client.post(f"/api/grilling/tasks/{task_id}/plan/confirm").status_code == 200
    return task_id


def test_removed_formats_are_rejected_with_supported_range(
    grilling_client: TestClient, scripted_model_client: ScriptedModelClient
) -> None:
    """html / pptx / pdf 都不再是合法格式：422，且 detail 说明支持范围。"""
    task_id = _confirmed_task(grilling_client, scripted_model_client)

    for removed in ("html", "pptx", "pdf"):
        response = grilling_client.post(
            f"/api/tasks/{task_id}/generations", json={"format": removed}
        )

        assert response.status_code == 422, f"{removed} 应被请求模型拒绝"
        detail = str(response.json()["detail"])
        # 说明支持范围：两种合法格式都要出现在校验错误里。
        assert "docx" in detail
        assert "markdown" in detail


def test_template_and_theme_parameters_are_no_longer_accepted(
    grilling_client: TestClient, scripted_model_client: ScriptedModelClient
) -> None:
    """模板与演示主题随管理入口切除：请求体里出现即 422（参数面同步收窄）。"""
    task_id = _confirmed_task(grilling_client, scripted_model_client)

    with_template = grilling_client.post(
        f"/api/tasks/{task_id}/generations", json={"template": "corp.docx"}
    )
    assert with_template.status_code == 422

    with_theme = grilling_client.post(
        f"/api/tasks/{task_id}/generations", json={"theme": "slate"}
    )
    assert with_theme.status_code == 422


def test_default_request_still_produces_docx(
    grilling_client: TestClient, scripted_model_client: ScriptedModelClient
) -> None:
    """不带请求体 = 按默认格式 `docx` 生成（既有行为不变）。"""
    task_id = _confirmed_task(grilling_client, scripted_model_client)

    response = grilling_client.post(f"/api/tasks/{task_id}/generations")

    assert response.status_code == 201
    assert response.json()["format"] == "docx"


def test_legacy_format_row_still_lists_without_breaking_the_task(
    client: TestClient, db_path: Path
) -> None:
    """旧库遗留的 `html` 成品行不得把整个列表打成 500：读模型原样回传，同任务 docx 照常可见。"""
    with sqlite3.connect(db_path) as connection:
        connection.execute(
            "INSERT INTO tasks (id, kind, title, status, created_at, updated_at) "
            "VALUES (1, 'creation', '旧任务', 'in_progress', "
            "'2026-10-01T00:00:00+00:00', '2026-10-01T00:00:00+00:00')"
        )
        connection.execute(
            "INSERT INTO plans (id, task_id, round_no, content_md, status) "
            "VALUES (1, 1, 0, '# 方案', 'confirmed')"
        )
        # 迁移后的 CHECK 只收 docx / markdown：挂起 CHECK 塞入 html，
        # 等价于工单 #45 迁移里「旧行原样保留」的产物。
        connection.execute("PRAGMA ignore_check_constraints = ON")
        connection.executemany(
            "INSERT INTO generations (id, task_id, plan_id, format, file_path, "
            "template_used, source, created_at) VALUES (?, 1, 1, ?, ?, ?, ?, ?)",
            [
                (
                    1,
                    "docx",
                    "a.docx",
                    "_builtin/minimal-default.docx",
                    "outline",
                    "2026-10-02T00:00:00+00:00",
                ),
                (2, "html", "a.html", "deck-theme:slate", "outline", "2026-10-03T00:00:00+00:00"),
            ],
        )
        connection.execute("PRAGMA ignore_check_constraints = OFF")
        connection.commit()

    response = client.get("/api/tasks/1/generations")

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 2
    by_format = {item["format"]: item for item in body["items"]}
    assert set(by_format) == {"docx", "html"}
    legacy = by_format["html"]
    assert legacy["file_path"] == "a.html"
    assert legacy["template_used"] == "deck-theme:slate"
    assert legacy["source"] == "outline"
    assert legacy["source_label"] == "大纲导出"
    assert legacy["created_at"] == "2026-10-03T00:00:00+00:00"

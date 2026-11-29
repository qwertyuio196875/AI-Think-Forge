"""Word 成品完整性检查（规格 US 22；接缝 = 进程内 HTTP + 服务层直调）。

「先确认产物合格，再落库」是所有成品轨的同一纪律：结构损坏的产物被丢弃、
不落库、磁盘上不留半成品。内置默认模板的生成与样式映射由 `test_generation_word.py`
覆盖；本文件钉住完整性检查本身的行为。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from docx import Document
from fakes import ScriptedModelClient
from fastapi.testclient import TestClient

from app.generation.service import verify_word_deliverable
from app.generation.templates import ensure_builtin_template
from app.generation.word import DeliverableIntegrityError, build_word_deliverable

IDEA = "帮我准备一份面向新员工的产品培训"

# 短方案：H1 / H2 / H3 + 正文 + 列表，够验证样式映射与回退分支。
PLAN_MD = (
    "# 方案\n\n"
    "## 目标\n掌握产品全貌。\n\n"
    "### 定位\n从场景切入。\n\n"
    "- 早晨开工\n"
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


def _deliverable_files(data_dir: Path) -> list[Path]:
    root = data_dir / "deliverables"
    return sorted(root.rglob("*.docx")) if root.is_dir() else []


def test_builtin_default_template_is_usable_without_registration(
    grilling_client: TestClient, scripted_model_client: ScriptedModelClient
) -> None:
    """模板管理切除后开箱仍可用：内置最小默认模板兜底，并记录在成品里。"""
    task_id = _confirmed_task(grilling_client, scripted_model_client)

    generated = grilling_client.post(f"/api/tasks/{task_id}/generations")

    assert generated.status_code == 201
    assert generated.json()["template_used"] == "_builtin/minimal-default.docx"


# --- 完整性检查（规格 US 22）---------------------------------------------------


def test_integrity_check_rejects_corrupted_artifact(tmp_path: Path) -> None:
    """产物结构损坏（截断的 zip）→ 完整性检查报错，不交付。"""
    template = ensure_builtin_template(tmp_path / "templates")
    output = tmp_path / "out" / "plan.docx"

    build = build_word_deliverable(PLAN_MD, template, output)
    verify_word_deliverable(build)  # 合格产物先通过

    raw = output.read_bytes()
    output.write_bytes(raw[: len(raw) // 2])

    with pytest.raises(DeliverableIntegrityError):
        verify_word_deliverable(build)


def test_broken_artifact_is_discarded_and_not_recorded(
    grilling_client: TestClient,
    scripted_model_client: ScriptedModelClient,
    data_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """完整性检查未通过时不交付：产物被丢弃、不落库，客户端拿到明确的 5xx。"""

    def _always_broken(build) -> None:
        raise DeliverableIntegrityError("模拟：章节数不符")

    monkeypatch.setattr("app.generation.service.verify_word_deliverable", _always_broken)

    task_id = _confirmed_task(grilling_client, scripted_model_client)
    response = grilling_client.post(f"/api/tasks/{task_id}/generations")

    assert response.status_code == 500
    assert "完整性检查未通过" in response.json()["detail"]
    assert grilling_client.get(f"/api/tasks/{task_id}/generations").json()["total"] == 0
    assert _deliverable_files(data_dir) == []


def test_markdown_deliverable_roundtrips_plan_verbatim(
    grilling_client: TestClient, scripted_model_client: ScriptedModelClient
) -> None:
    """Markdown 大纲：方案正文原样落成 .md，回读逐字一致，标题数如实返回。"""
    task_id = _confirmed_task(grilling_client, scripted_model_client)
    plan_md = grilling_client.get(f"/api/grilling/tasks/{task_id}/plan").json()["content_md"]

    response = grilling_client.post(
        f"/api/tasks/{task_id}/generations", json={"format": "markdown"}
    )

    assert response.status_code == 201
    body = response.json()
    assert body["format"] == "markdown"
    assert body["integrity_ok"] is True
    assert body["template_used"] == "plain-text"
    # 方案落库会去首尾空白，故以方案接口的读回为基准逐字比对。
    assert Path(body["file_path"]).read_text(encoding="utf-8") == plan_md
    # 标题数按唯一计量入口现算：H1 + H2 + H3 共 3 个。
    assert body["headings"] == 3


def test_markdown_broken_artifact_is_discarded_and_not_recorded(
    grilling_client: TestClient,
    scripted_model_client: ScriptedModelClient,
    data_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Markdown 轨回读不符同样不交付：产物丢弃、不落库。"""

    def _always_broken(path, content_md: str) -> None:
        raise DeliverableIntegrityError("模拟：内容不一致")

    monkeypatch.setattr(
        "app.generation.service.verify_markdown_deliverable", _always_broken
    )

    task_id = _confirmed_task(grilling_client, scripted_model_client)
    response = grilling_client.post(
        f"/api/tasks/{task_id}/generations", json={"format": "markdown"}
    )

    assert response.status_code == 500
    assert "完整性检查未通过" in response.json()["detail"]
    assert grilling_client.get(f"/api/tasks/{task_id}/generations").json()["total"] == 0

    root = data_dir / "deliverables"
    md_files = list(root.rglob("*.md")) if root.is_dir() else []
    assert md_files == []


def test_document_builtin_template_styles_are_complete(tmp_path: Path) -> None:
    """内置模板至少定义六类样式（Word 写入样式映射的前提）。"""
    template = ensure_builtin_template(tmp_path / "templates")

    document = Document(str(template))
    for required in ("Heading 1", "Heading 2", "Heading 3", "Normal", "List Bullet", "Table Grid"):
        assert required in document.styles, f"内置模板缺少样式：{required}"

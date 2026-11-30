"""旧库 CHECK 收窄与遗留表清理（工单 #45 / ADR-0007 决策 2 / 3 / 4 / 8）。

`_narrow_generations_format_check` 沿用「新建 → COPY → 弃旧 → 改名」的重建先例：
- 旧库遗留的 html / pptx / pdf 成品行**原样保留**（不做行级清理）；
- 收窄后新写入只允许 docx 与 markdown（CHECK 拒绝旧格式）；
- `page_plans` / `templates` / `summaries` / `summary_deliverables` 遗留表在启动建表时
  清除，不留孤儿表（后两张是资料分析链路遗留，子表先删）。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from app.db.database import init_db


def _build_legacy_db(db_path: Path) -> None:
    """手工搭一个「收窄前」的旧库：旧格式 CHECK、遗留行、遗留表。"""
    connection = sqlite3.connect(str(db_path))
    try:
        connection.executescript(
            """
            CREATE TABLE tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                kind TEXT NOT NULL CHECK (kind IN ('creation', 'analysis')),
                title TEXT,
                status TEXT NOT NULL DEFAULT 'in_progress',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE plans (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                task_id INTEGER NOT NULL REFERENCES tasks(id),
                round_no INTEGER NOT NULL,
                content_md TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'draft',
                confirmed_at TEXT
            );
            CREATE TABLE generations (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                task_id       INTEGER NOT NULL,
                plan_id       INTEGER NOT NULL,
                format        TEXT NOT NULL CHECK (format IN ('docx', 'html', 'pptx', 'pdf')),
                file_path    TEXT NOT NULL,
                template_used TEXT NOT NULL,
                page_plan_id  INTEGER,
                created_at    TEXT NOT NULL
            );
            CREATE TABLE page_plans (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                task_id INTEGER NOT NULL,
                plan_id INTEGER NOT NULL,
                target_pages INTEGER NOT NULL,
                pages_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE templates (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                format TEXT NOT NULL,
                is_default INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );
            -- 资料分析链路遗留（ADR-0007 决策 3）：summary_deliverables 引用 summaries，
            -- 清理必须子表先删。
            CREATE TABLE summaries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                task_id INTEGER NOT NULL REFERENCES tasks(id),
                content_md TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE summary_deliverables (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                summary_id INTEGER NOT NULL REFERENCES summaries(id),
                format TEXT NOT NULL,
                file_path TEXT NOT NULL
            );
            INSERT INTO tasks (id, kind, title, created_at, updated_at)
                VALUES (1, 'creation', '旧任务', '2026-10-01T00:00:00+00:00',
                        '2026-10-01T00:00:00+00:00');
            INSERT INTO plans (id, task_id, round_no, content_md)
                VALUES (1, 1, 0, '# 方案');
            """
        )
        # 三个旧格式的成品行 + 一个 docx 行：全部必须原样活过迁移。
        connection.executemany(
            "INSERT INTO generations (id, task_id, plan_id, format, file_path, "
            "template_used, page_plan_id, created_at) VALUES (?, 1, 1, ?, ?, ?, ?, ?)",
            [
                (1, "docx", "a.docx", "_builtin/minimal-default.docx", None,
                 "2026-10-01T00:00:00+00:00"),
                (2, "html", "a.html", "deck-theme:slate", None,
                 "2026-10-02T00:00:00+00:00"),
                (3, "pptx", "a.pptx", "deck-theme:slate", 7,
                 "2026-10-03T00:00:00+00:00"),
                (4, "pdf", "a.pdf", "deck-theme:slate", 7,
                 "2026-10-04T00:00:00+00:00"),
            ],
        )
        connection.execute(
            "INSERT INTO page_plans (id, task_id, plan_id, target_pages, pages_json, "
            "created_at) VALUES (1, 1, 1, 8, '[]', '2026-10-01T00:00:00+00:00')"
        )
        connection.execute(
            "INSERT INTO templates (id, name, format, is_default, created_at) "
            "VALUES (1, 'corp.docx', 'docx', 1, '2026-10-01T00:00:00+00:00')"
        )
        connection.execute(
            "INSERT INTO summaries (id, task_id, content_md, created_at) "
            "VALUES (1, 1, '旧分析摘要', '2026-10-01T00:00:00+00:00')"
        )
        connection.execute(
            "INSERT INTO summary_deliverables (id, summary_id, format, file_path) "
            "VALUES (1, 1, 'docx', 'legacy-summary.docx')"
        )
        connection.commit()
    finally:
        connection.close()


def test_legacy_rows_survive_and_new_writes_are_narrowed(tmp_path: Path) -> None:
    """旧格式行原样保留；新写入只收 docx / markdown；遗留表被清除。"""
    db_path = tmp_path / "legacy.db"
    _build_legacy_db(db_path)

    init_db(db_path)  # 幂等迁移发生在这里

    connection = sqlite3.connect(str(db_path))
    connection.row_factory = sqlite3.Row
    try:
        rows = connection.execute(
            "SELECT id, format, file_path, template_used FROM generations ORDER BY id"
        ).fetchall()
        assert [(row["id"], row["format"]) for row in rows] == [
            (1, "docx"),
            (2, "html"),
            (3, "pptx"),
            (4, "pdf"),
        ]

        # 新写入：docx / markdown 都允许；旧格式一律被 CHECK 拒绝。
        connection.execute(
            "INSERT INTO generations (task_id, plan_id, format, file_path, "
            "template_used, created_at) VALUES (1, 1, 'markdown', 'b.md', 'plain-text', ?)",
            ("2026-11-01T00:00:00+00:00",),
        )
        for legacy_format in ("html", "pptx", "pdf"):
            with pytest.raises(sqlite3.IntegrityError):
                connection.execute(
                    "INSERT INTO generations (task_id, plan_id, format, file_path, "
                    "template_used, created_at) VALUES (1, 1, ?, 'x', 'x', ?)",
                    (legacy_format, "2026-11-01T00:00:00+00:00"),
                )

        # 遗留表不再存在（不留孤儿表），幂等重跑无副作用。
        names = {
            row["name"]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        assert "page_plans" not in names
        assert "templates" not in names
        assert "summaries" not in names
        assert "summary_deliverables" not in names
        assert "generations" in names
        connection.commit()
    finally:
        connection.close()

    init_db(db_path)  # 第二次运行：无副作用
    with sqlite3.connect(str(db_path)) as connection:
        total = connection.execute("SELECT COUNT(*) FROM generations").fetchone()[0]
    assert total == 5  # 四条旧行 + 一条新写入的 markdown 行


def test_fresh_db_only_allows_current_formats(tmp_path: Path) -> None:
    """新库直接按收窄后的 CHECK 建表：markdown 可写，旧格式不可写。"""
    db_path = tmp_path / "fresh.db"
    init_db(db_path)

    connection = sqlite3.connect(str(db_path))
    try:
        connection.execute(
            "INSERT INTO generations (task_id, plan_id, format, file_path, "
            "template_used, created_at) VALUES (1, 1, 'markdown', 'a.md', 'plain-text', ?)",
            ("2026-11-01T00:00:00+00:00",),
        )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO generations (task_id, plan_id, format, file_path, "
                "template_used, created_at) VALUES (1, 1, 'html', 'a.html', 'x', ?)",
                ("2026-11-01T00:00:00+00:00",),
            )
        connection.commit()
    finally:
        connection.close()

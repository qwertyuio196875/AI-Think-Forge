"""知识库资料的数据访问（工单 19；ADR-0005；ADR-0007 决策 3 / 5）。

知识库不新建表族：资料仍是 `sources`，以 **`task_id IS NULL`** 表示「不属于任何
任务」。文档与分块复用 `documents` / `document_chunks`（分块即检索粒度）。
资料分析链路移除后（ADR-0007 决策 3），本仓库是这三张表唯一的写入入口；
分析专属的 `summaries` / `summary_deliverables` 两张表不再建（见 `app.db.database`）。

表结构见 `app.db.database`。所有 JSON 字段以字符串落库，读出时由调用方解析；
这样 SQLite 不依赖 JSON1 扩展，行为在各平台一致。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.db.database import connect, utcnow_iso

# 索引状态取值域（API 同名字段，中文标签由路由层映射，见 models/knowledge.py）。
INDEX_STATUS_STORED = "stored"
INDEX_STATUS_INDEXING = "indexing"
INDEX_STATUS_FAILED = "failed"


class KnowledgeRepository:
    """`sources` / `documents` / `document_chunks` 的唯一读写入口。

    知识库视角的查询只认 `sources.task_id IS NULL`；历史库中隶属于（已删）资料
    分析任务的旧行不会被知识库清单读到，也不会被知识库删除。
    """

    def __init__(self, db_path: str | Path) -> None:
        self._db_path = str(db_path)

    # --- 来源 ---------------------------------------------------------------

    def create_source(
        self,
        kind: str,
        ref: str,
        *,
        meta: dict[str, Any] | None = None,
    ) -> dict:
        """登记知识库资料：`task_id` 为空，初始状态「索引中」。

        建分块前先用 `index_status="indexing"` 落库，让「索引中」在进程中途可见。
        """
        now = utcnow_iso()
        with connect(self._db_path) as connection:
            cursor = connection.execute(
                """
                INSERT INTO sources (kind, ref, meta_json, task_id, index_status, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    kind,
                    ref,
                    json.dumps(meta or {}, ensure_ascii=False),
                    None,
                    INDEX_STATUS_INDEXING,
                    now,
                ),
            )
            connection.commit()
            row = connection.execute(
                "SELECT * FROM sources WHERE id = ?", (cursor.lastrowid,)
            ).fetchone()
        return _decode_source(dict(row))

    def set_index_status(
        self,
        source_id: int,
        status: str,
        *,
        message: str | None = None,
    ) -> dict | None:
        """更新索引状态；`stored` / `failed` 时记录完成时间。"""
        now = utcnow_iso()
        indexed_at = now if status in (INDEX_STATUS_STORED, INDEX_STATUS_FAILED) else None
        with connect(self._db_path) as connection:
            cursor = connection.execute(
                """
                UPDATE sources
                   SET index_status = ?, index_message = ?, indexed_at = ?
                 WHERE id = ? AND task_id IS NULL
                """,
                (status, message, indexed_at, source_id),
            )
            connection.commit()
            if cursor.rowcount == 0:
                return None
        return self.get(source_id)

    def delete(self, source_id: int) -> int | None:
        """删除一份知识库资料及其全部派生数据（单事务，按依赖顺序删）。

        返回被连带清掉的分块数；来源不存在或已属于某个任务（`task_id` 非空）时返回
        `None`——知识库接口绝不删除任务挂载的历史来源数据。
        """
        with connect(self._db_path) as connection:
            row = connection.execute(
                "SELECT id FROM sources WHERE id = ? AND task_id IS NULL",
                (source_id,),
            ).fetchone()
            if row is None:
                return None

            document_ids = [
                item["id"]
                for item in connection.execute(
                    "SELECT id FROM documents WHERE source_id = ?", (source_id,)
                ).fetchall()
            ]
            deleted_chunks = 0
            for document_id in document_ids:
                connection.execute(
                    """
                    DELETE FROM embeddings
                     WHERE chunk_id IN (
                        SELECT id FROM document_chunks WHERE document_id = ?
                     )
                    """,
                    (document_id,),
                )
                cursor = connection.execute(
                    "DELETE FROM document_chunks WHERE document_id = ?", (document_id,)
                )
                deleted_chunks += int(cursor.rowcount or 0)
            connection.execute("DELETE FROM documents WHERE source_id = ?", (source_id,))
            connection.execute("DELETE FROM sources WHERE id = ?", (source_id,))
            connection.commit()
        return deleted_chunks

    # --- 文档 ---------------------------------------------------------------

    def create_document(
        self,
        source_id: int,
        path: str,
        *,
        parse_status: str = "pending",
        parse_message: str | None = None,
        heading_source: str | None = None,
        parser: str | None = None,
        encoding: str | None = None,
        headings: int = 0,
        images: int = 0,
        unrecognized: dict | None = None,
        unrecognized_parts: list[dict] | None = None,
    ) -> dict:
        """登记文档；解析结果（含解析器标识与未识别契约）一并落库。"""
        now = utcnow_iso()
        with connect(self._db_path) as connection:
            cursor = connection.execute(
                """
                INSERT INTO documents (
                    source_id, path, parse_status, parse_message, heading_source,
                    parser, encoding, headings, images, unrecognized_json,
                    unrecognized_parts_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    source_id,
                    path,
                    parse_status,
                    parse_message,
                    heading_source,
                    parser,
                    encoding,
                    headings,
                    images,
                    _dump(unrecognized),
                    json.dumps(unrecognized_parts or [], ensure_ascii=False),
                    now,
                ),
            )
            connection.commit()
            row = connection.execute(
                "SELECT * FROM documents WHERE id = ?", (cursor.lastrowid,)
            ).fetchone()
        return _decode_document(dict(row))

    def update_document(
        self,
        document_id: int,
        *,
        path: str | None = None,
        parse_status: str | None = None,
        parse_message: str | None = None,
        clear_parse_message: bool = False,
        heading_source: str | None = None,
        parser: str | None = None,
        encoding: str | None = None,
        headings: int | None = None,
        images: int | None = None,
        unrecognized: dict | None = None,
        unrecognized_parts: list[dict] | None = None,
    ) -> dict | None:
        """部分更新文档解析结果；只更新显式传入的字段。

        `clear_parse_message=True` 显式清空上一次的失败说明（重新解析成功后必须清掉，
        否则界面会一直挂着旧的错误文案）；它比「传 None 表示清空」更不易误用。
        """
        fields: dict[str, Any] = {}
        if path is not None:
            fields["path"] = path
        if parse_status is not None:
            fields["parse_status"] = parse_status
        if clear_parse_message:
            fields["parse_message"] = None
        elif parse_message is not None:
            fields["parse_message"] = parse_message
        if heading_source is not None:
            fields["heading_source"] = heading_source
        if parser is not None:
            fields["parser"] = parser
        if encoding is not None:
            fields["encoding"] = encoding
        if headings is not None:
            fields["headings"] = headings
        if images is not None:
            fields["images"] = images
        if unrecognized is not None:
            fields["unrecognized_json"] = _dump(unrecognized)
        if unrecognized_parts is not None:
            fields["unrecognized_parts_json"] = json.dumps(
                unrecognized_parts, ensure_ascii=False
            )

        if not fields:
            return self.get_document(document_id)

        # 列名只能来自上面的固定字典（防注入不靠字符串拼接）；值经参数绑定。
        assignments = ", ".join(_DOCUMENT_FIELD_SQL[column] for column in fields)
        with connect(self._db_path) as connection:
            cursor = connection.execute(
                f"UPDATE documents SET {assignments} WHERE id = ?",
                (*fields.values(), document_id),
            )
            connection.commit()
            if cursor.rowcount == 0:
                return None
            row = connection.execute(
                "SELECT * FROM documents WHERE id = ?", (document_id,)
            ).fetchone()
        return _decode_document(dict(row))

    def get_document(self, document_id: int) -> dict | None:
        """按 id 读取文档。"""
        with connect(self._db_path) as connection:
            row = connection.execute(
                "SELECT * FROM documents WHERE id = ?", (document_id,)
            ).fetchone()
        return _decode_document(dict(row)) if row is not None else None

    def get_document_for_source(self, source_id: int) -> dict | None:
        """取某来源最新的一份文档。"""
        with connect(self._db_path) as connection:
            row = connection.execute(
                "SELECT * FROM documents WHERE source_id = ? ORDER BY id DESC LIMIT 1",
                (source_id,),
            ).fetchone()
        return _decode_document(dict(row)) if row is not None else None

    # --- 分块 ---------------------------------------------------------------

    def add_chunks(self, document_id: int, chunks: list[dict]) -> int:
        """批量写入分块（单事务）；返回写入条数。"""
        if not chunks:
            return 0
        rows = [
            (
                document_id,
                chunk["seq"],
                chunk["text"],
                json.dumps(chunk.get("locator") or {}, ensure_ascii=False),
            )
            for chunk in chunks
        ]
        with connect(self._db_path) as connection:
            connection.executemany(
                """
                INSERT INTO document_chunks (document_id, seq, text, locator_json)
                VALUES (?, ?, ?, ?)
                """,
                rows,
            )
            connection.commit()
        return len(rows)

    def replace_chunks(self, document_id: int, chunks: list[dict]) -> int:
        """以新分块替换某文档的全部分块（单事务，连带丢弃旧嵌入）。

        重建索引时文档 id 保持不变（引用与嵌入都指向分块，重建必然是整份重切）；
        旧嵌入随旧分块一并删除，避免向量与文本错位。
        """
        with connect(self._db_path) as connection:
            connection.execute(
                """
                DELETE FROM embeddings
                 WHERE chunk_id IN (
                    SELECT id FROM document_chunks WHERE document_id = ?
                 )
                """,
                (document_id,),
            )
            connection.execute("DELETE FROM document_chunks WHERE document_id = ?", (document_id,))
            connection.commit()
        return self.add_chunks(document_id, chunks)

    def list_chunks(self, document_id: int) -> list[dict]:
        """按 seq 升序返回某文档的全部分块。"""
        with connect(self._db_path) as connection:
            rows = connection.execute(
                "SELECT * FROM document_chunks WHERE document_id = ? ORDER BY seq ASC",
                (document_id,),
            ).fetchall()
        return [_decode_chunk(dict(row)) for row in rows]

    def count_chunks(self, document_id: int) -> int:
        """某文档的分块数。"""
        with connect(self._db_path) as connection:
            row = connection.execute(
                "SELECT COUNT(*) AS total FROM document_chunks WHERE document_id = ?",
                (document_id,),
            ).fetchone()
        return int(row["total"])

    # --- 知识库视角的读取 ----------------------------------------------------

    def get(self, source_id: int) -> dict | None:
        """按 id 读取一份知识库资料；属于任务的来源在这里视作不存在。"""
        with connect(self._db_path) as connection:
            row = connection.execute(
                "SELECT * FROM sources WHERE id = ? AND task_id IS NULL", (source_id,)
            ).fetchone()
        return _decode_source(dict(row)) if row is not None else None

    def get_record(self, source_id: int) -> dict:
        """读取一份资料及其最新文档与分块数（上传 / 重建后回显用）。"""
        source = self.get(source_id)
        if source is None:
            raise KeyError(source_id)
        document = self.get_document_for_source(source_id)
        return {
            "source": source,
            "document": document,
            "chunk_count": (
                self.count_chunks(document["id"]) if document is not None else 0
            ),
        }

    def list_sources(self, *, limit: int, offset: int) -> tuple[list[dict], int]:
        """知识库清单：按 `sources.id DESC` 分页，带最新文档与分块数。

        返回 `(items, total)`；每项含 `source` / `document`（可为 None）/ `chunk_count`。
        未解析出文档的资料（解析直接失败）也会出现在清单里，只是 `document` 为 None，
        这正是「资料本身仍可看可读、失败状态明确可见」的落点。
        """
        with connect(self._db_path) as connection:
            rows = connection.execute(
                "SELECT * FROM sources WHERE task_id IS NULL ORDER BY id DESC LIMIT ? OFFSET ?",
                (limit, offset),
            ).fetchall()
            total_row = connection.execute(
                "SELECT COUNT(*) AS total FROM sources WHERE task_id IS NULL"
            ).fetchone()

        items: list[dict] = []
        for row in rows:
            source = _decode_source(dict(row))
            document = self.get_document_for_source(source["id"])
            items.append(
                {
                    "source": source,
                    "document": document,
                    "chunk_count": (
                        self.count_chunks(document["id"]) if document is not None else 0
                    ),
                }
            )
        return items, int(total_row["total"])

    def list_reindex_targets(self) -> list[int]:
        """全部知识库资料的 id（重建索引用，按 id 升序稳定）。"""
        with connect(self._db_path) as connection:
            rows = connection.execute(
                "SELECT id FROM sources WHERE task_id IS NULL ORDER BY id ASC"
            ).fetchall()
        return [int(row["id"]) for row in rows]


# `update_document` 的合法列 → SET 片段。列名永不来自调用方输入，
# SQL 里的标识符因此不需要（也不允许）运行时拼接。
_DOCUMENT_FIELD_SQL: dict[str, str] = {
    "path": "path = ?",
    "parse_status": "parse_status = ?",
    "parse_message": "parse_message = ?",
    "heading_source": "heading_source = ?",
    "parser": "parser = ?",
    "encoding": "encoding = ?",
    "headings": "headings = ?",
    "images": "images = ?",
    "unrecognized_json": "unrecognized_json = ?",
    "unrecognized_parts_json": "unrecognized_parts_json = ?",
}


def _dump(value: dict | None) -> str | None:
    """JSON 序列化（None 保持 NULL，表示「没有这一项」）。"""
    return json.dumps(value, ensure_ascii=False) if value is not None else None


def _loads(value: str | None, default):
    """JSON 反序列化；空值回退默认，避免历史脏数据让读取整体失败。"""
    if not value:
        return default
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return default


def _decode_source(record: dict) -> dict:
    record["meta"] = _loads(record.pop("meta_json", None), {})
    return record


def _decode_document(record: dict) -> dict:
    record["unrecognized"] = _loads(record.pop("unrecognized_json", None), None)
    record["unrecognized_parts"] = _loads(
        record.pop("unrecognized_parts_json", None), []
    )
    return record


def _decode_chunk(record: dict) -> dict:
    record["locator"] = _loads(record.pop("locator_json", None), {})
    return record

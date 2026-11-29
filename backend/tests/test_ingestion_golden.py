"""知识库摄入迁移（工单 43）的口径与依赖守卫测试。

两个公开契约：

- **分块口径**：检索侧解析 + 分块对固定样例产出的分块，必须与迁移前的实现
  完全一致。期望值不是从当前代码倒推，而是迁移前用旧实现生成的金样快照
  （`fixtures/chunking-golden/golden.json`）——独立的事实来源，钉住
  「同一份文件前后分块边界相同」。
- **依赖方向**：检索侧（`app/retrieval` 全包）与知识库摄入路由
  （`app/api/routes/knowledge.py`）不再从资料分析模块（`app.analysis`）导入
  任何解析或分块类型；解析与分块在检索侧有自己的实现（ADR-0007）。
"""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

from app.retrieval.chunking import build_chunks
from app.retrieval.parsing import parse_document

# 金样目录相对仓库根。测试从仓库根跑（pyproject 的 testpaths 已固定）。
GOLDEN_DIR = Path(__file__).resolve().parents[2] / "fixtures" / "chunking-golden"

# 依赖守卫的扫描面：检索侧全包 + 知识库摄入路由。
RETRIEVAL_SOURCES = sorted((Path(__file__).resolve().parents[1] / "app" / "retrieval").glob("*.py"))
KNOWLEDGE_ROUTE_SOURCE = (
    Path(__file__).resolve().parents[1] / "app" / "api" / "routes" / "knowledge.py"
)


def _golden() -> dict:
    """读取金样快照；解析失败让测试直接失败，不静默返回空。"""
    return json.loads((GOLDEN_DIR / "golden.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("filename", sorted(_golden()["files"]), ids=str)
def test_retrieval_side_chunks_match_pre_migration_golden(filename: str) -> None:
    """同一份文件，检索侧产出的分块与迁移前的金样逐字相同（seq / 正文 / 定位）。"""
    entry = _golden()["files"][filename]
    parsed = parse_document(GOLDEN_DIR / filename, entry["format"])
    chunks = build_chunks(parsed.blocks, parsed.format)

    actual = [{"seq": c.seq, "text": c.text, "locator": c.locator} for c in chunks]
    assert actual == entry["chunks"], f"{filename} 的分块边界与迁移前不一致"


def test_golden_covers_all_supported_formats() -> None:
    """金样恰好覆盖摄入支持的三种格式，口径一致性对每种格式都有证据。"""
    assert sorted(_golden()["files"]) == ["sample.docx", "sample.md", "sample.txt"]


def _imports_analysis(source: Path) -> bool:
    """AST 检查一个模块是否从 `app.analysis` 导入任何名字（含子模块）。"""
    tree = ast.parse(source.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            if any(
                alias.name == "app.analysis" or alias.name.startswith("app.analysis.")
                for alias in node.names
            ):
                return True
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if node.level == 0 and (module == "app.analysis" or module.startswith("app.analysis.")):
                return True
    return False


@pytest.mark.parametrize(
    "source", RETRIEVAL_SOURCES + [KNOWLEDGE_ROUTE_SOURCE], ids=lambda path: path.name
)
def test_retrieval_side_does_not_import_analysis_module(source: Path) -> None:
    """检索侧与知识库摄入路由不再依赖资料分析模块的解析与分块实现。"""
    assert not _imports_analysis(source), f"{source.name} 仍从 app.analysis 导入"

"""Word 默认模板：内置最小默认模板的按需生成。

ADR-0007 决策 8（工单 #45）：模板管理（登记 / 上传 / 全局默认 / 任务级临时覆盖）已切除，
用户不再自备模板；模板解析降级为 Word 导出的**内部依赖**——一律使用内置最小默认模板，
首次运行时按需生成，保证开箱可用。

保留的调研结论（A2 陷阱 2）：模板里只在 `w:lsdException`（潜在样式）出现、PKG 里无实体
定义的标题样式取不到（`docx/styles/style.py` 的 `no style with name`）。内置模板以
python-docx 自带 default.docx 为底显式重设样式（其样式表已是实体定义），写前仍有
`'Heading 1' in document.styles` 探测兜底（见 `word.py`），失败走两段式回退。
"""

from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.oxml.ns import qn
from docx.shared import Pt

# 内置最小默认模板：保证开箱可用。落在 `templates/_builtin/` 下，首次运行时按需生成。
BUILTIN_DIR_NAME = "_builtin"
BUILTIN_TEMPLATE_NAME = "minimal-default.docx"
BUILTIN_TEMPLATE_REL = f"{BUILTIN_DIR_NAME}/{BUILTIN_TEMPLATE_NAME}"

# 内置模板至少定义的六类样式：Heading 1~3 / 正文 / 列表 / 表格。
REQUIRED_STYLES = ("Heading 1", "Heading 2", "Heading 3", "Normal", "List Bullet", "Table Grid")

# 内置模板里显式给出的格式。
_HEADING_SIZES = {1: 20, 2: 16, 3: 14}
_BODY_SIZE = 11
# 中文字形走 eastAsia 字体标记，否则 Word 会用默认宋体渲染中文（模板形同虚设）。
_BODY_FONT = "微软雅黑"


def ensure_builtin_template(templates_dir: str | Path) -> Path:
    """幂等生成内置最小默认模板，返回其路径（已存在则直接返回，不重写）。"""
    path = builtin_template_path(templates_dir)
    if path.is_file():
        return path

    path.parent.mkdir(parents=True, exist_ok=True)
    _build_minimal_default(path)
    return path


def builtin_template_path(templates_dir: str | Path) -> Path:
    """内置最小默认模板的完整路径。"""
    return Path(templates_dir) / BUILTIN_DIR_NAME / BUILTIN_TEMPLATE_NAME


def _build_minimal_default(path: Path) -> None:
    """用 python-docx 生成最小默认模板：显式定义六类样式。

    以 python-docx 自带 default.docx 为底（其样式表已是实体定义，非潜在样式），
    **显式重设**标题级别、正文与列表的字号 / 加粗 / 中文字体，使「内置模板」在
    外观上确实是一份模板，而不是空壳。先写临时文件再原子替换，避免半成品被读到。
    """
    document = Document()

    for level, size in _HEADING_SIZES.items():
        heading = document.styles[f"Heading {level}"]
        heading.font.size = Pt(size)
        heading.font.bold = True
        _apply_east_asian_font(heading.font, _BODY_FONT)

    body = document.styles["Normal"]
    body.font.size = Pt(_BODY_SIZE)
    _apply_east_asian_font(body.font, _BODY_FONT)

    # 列表与表格样式在 python-docx 自带模板里已定义；此处只确认可被模板机制取到，
    # 让「至少定义六类样式」成为显式契约而非隐含继承。
    for name in ("List Bullet", "Table Grid"):
        document.styles[name]

    temp_path = path.with_suffix(".tmp.docx")
    document.save(str(temp_path))
    temp_path.replace(path)


def _apply_east_asian_font(font, font_name: str) -> None:
    """给样式的字体同时设置西文与中文（eastAsia）字形名。"""
    font.name = font_name
    rpr = font.element.get_or_add_rPr()
    rfonts = rpr.get_or_add_rFonts()
    rfonts.set(qn("w:eastAsia"), font_name)

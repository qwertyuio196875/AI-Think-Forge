"""收口端到端冒烟脚本（工单 #48）：对**已运行的后端**跑三组真实冒烟。

前置条件：
- 后端服务已启动（默认 ``http://127.0.0.1:8720``，可用 ``SMOKE_BASE_URL`` 覆盖）；
- 模型服务配置为**真实可用**的 Key（脚本会经 ``/api/settings/model/test`` 实打实调用模型）；
- 本机 7890 代理可能干扰本地回环，脚本显式用 ``ProxyHandler({})`` 绕过一切代理。

环境变量（缺任何一项直接打印中文错误并以退出码 2 结束，不发送任何请求）：
- ``SMOKE_BASE_URL``         后端地址，默认 ``http://127.0.0.1:8720``
- ``SMOKE_API_BASE_URL``     模型服务 Base URL
- ``SMOKE_API_KEY``          模型服务 API Key
- ``SMOKE_MODEL``            对话模型名
- ``SMOKE_EMBEDDING_MODEL``  嵌入模型名

用法（仓库根目录）::

    .\\backend\\.venv\\Scripts\\python.exe backend\\scripts\\smoke_closeout.py
    # 不联网自检（只校验请求体字段与 app.models 一致）：
    $env:PYTHONPATH="backend"; .\\backend\\.venv\\Scripts\\python.exe backend\\scripts\\smoke_closeout.py --self-check

退出码：0 全部通过；1 某一步 FAIL（含连接失败）；2 环境变量缺失。
"""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid
from io import BytesIO
from pathlib import Path

import docx

# Windows 控制台默认 GBK，中文输出会乱码甚至崩溃，统一切到 UTF-8。
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

BASE_URL = os.environ.get("SMOKE_BASE_URL", "http://127.0.0.1:8720").rstrip("/")
TARGET_LENGTH = 1200
MAX_ROUNDS = 12

IDEA = (
    "给团队写一份内部分享：为什么我们把资料分析、演示文稿这些支线砍掉，"
    "只保留『理清思路』这一条主链路"
)
# 收敛靠用户明确关闸：只顺着推荐答会引出下一轮新问题，所以每条回答都
# 带一句「不再补充、按现有信息出方案」，模拟一个知道该收手的真实用户。
CLOSING = "没有更多补充，请不要再追问，按现有信息直接产出方案。"
FALLBACK_ANSWER = "就按推荐方向定，细节在方案里展开。"

# 嵌入模型可留空：留空时知识库会明确降级为关键词检索（#46 AC⑤），
# 冒烟照常跑，只是 retrieval_status 应显示降级而不是向量命中。
ENV_LABELS = {
    "SMOKE_API_BASE_URL": "模型服务 Base URL",
    "SMOKE_API_KEY": "API Key",
    "SMOKE_MODEL": "对话模型",
}
OPTIONAL_ENV_LABELS = {"SMOKE_EMBEDDING_MODEL": "嵌入模型（可留空）"}


class SmokeFailure(Exception):
    """某一步断言失败；main 统一打印 FAIL 并退出 1。"""


def check(name: str, cond: object, detail: str = "") -> None:
    """统一的断言出口：通过打 PASS，失败抛 SmokeFailure（消息自带 FAIL 前缀）。"""
    suffix = f"：{detail}" if detail else ""
    if not cond:
        raise SmokeFailure(f"FAIL {name}{suffix}")
    print(f"PASS {name}{suffix}", flush=True)


def mask_key(key: str) -> str:
    """密钥只留后四位（common.md 脱敏口径）。"""
    return "***" if len(key) <= 4 else f"***{key[-4:]}"


def _masked(body: object) -> object:
    if not isinstance(body, dict):
        return body
    return {
        k: (mask_key(v) if k == "api_key" and isinstance(v, str) else v) for k, v in body.items()
    }


# 显式空代理：绕开本机 7890 等系统代理对回环地址的干扰。
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def call(
    method: str,
    path: str,
    body: dict | None = None,
    *,
    raw_body: bytes | None = None,
    content_type: str | None = None,
    timeout: float = 60,
    raw: bool = False,
) -> tuple[int, object]:
    """发一次请求，返回 (状态码, JSON 解析结果或字节)。HTTPError 的响应体也照常解析。"""
    data: bytes | None = raw_body
    headers: dict[str, str] = {"Accept": "application/json"}
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    elif content_type:
        headers["Content-Type"] = content_type
    shown = json.dumps(_masked(body), ensure_ascii=False)[:200] if body is not None else ""
    print(f"→ {method} {path} {shown}", flush=True)

    request = urllib.request.Request(BASE_URL + path, data=data, method=method, headers=headers)
    try:
        with OPENER.open(request, timeout=timeout) as response:
            status_code, payload = response.status, response.read()
    except urllib.error.HTTPError as exc:  # 4xx/5xx：读响应体继续走断言
        status_code, payload = exc.code, exc.read()

    if raw:
        return status_code, payload
    try:
        return status_code, json.loads(payload.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return status_code, {"_raw": payload[:200].decode("utf-8", "replace")}


def call_model_step(
    method: str,
    path: str,
    body: dict | None = None,
    *,
    timeout: float = 300,
    attempts: int = 3,
) -> tuple[int, object]:
    """模型参与的步骤允许重试：真实模型偶尔漏字段/被截断，502 时状态未提交，
    照产品给用户的提示「请重试」重发即可；4xx 与解析成功的响应立即返回。"""
    code, resp = call(method, path, body, timeout=timeout)
    for _ in range(attempts - 1):
        if code != 502:
            break
        print(f"  502 重试：{detail_text(resp)}", flush=True)
        time.sleep(3)
        code, resp = call(method, path, body, timeout=timeout)
    return code, resp


def detail_text(payload: object) -> str:
    """错误响应里的可读文案（FastAPI 的 detail 优先，其余整体截断）。"""
    if isinstance(payload, dict) and "detail" in payload:
        return str(payload["detail"])
    return json.dumps(payload, ensure_ascii=False)[:300]


def upload(path: str, filename: str, payload: bytes, *, timeout: float = 180) -> tuple[int, object]:
    """multipart 上传（字段名 file），手写 boundary，不引新依赖。"""
    boundary = f"smoke{uuid.uuid4().hex}"
    preamble = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
        "Content-Type: application/octet-stream\r\n\r\n"
    ).encode()
    epilogue = f"\r\n--{boundary}--\r\n".encode()
    return call(
        "POST",
        path,
        raw_body=preamble + payload + epilogue,
        content_type=f"multipart/form-data; boundary={boundary}",
        timeout=timeout,
    )


# --- 请求体构造（冒烟与 --self-check 共用同一份字面量，防止两处漂移） -------------


def start_payload(idea: str) -> dict:
    return {"idea": idea}


def answers_payload(round_no: int, answers: list[str | None]) -> dict:
    return {"round_no": round_no, "answers": answers, "rejected_chunk_ids": []}


def config_payload(cfg: dict) -> dict:
    return {
        "base_url": cfg["base_url"],
        "api_key": cfg["api_key"],
        "model": cfg["model"],
        "embedding_model": cfg["embedding_model"],
    }


def resolve_payload() -> dict:
    return {"status": "confirmed"}


def fill_payload() -> dict:
    return {"target_length": TARGET_LENGTH}


def generation_payload(fmt: str) -> dict:
    return {"format": fmt}


# --- 1) 配置冒烟 --------------------------------------------------------------


def smoke_config(cfg: dict) -> None:
    code, current = call("GET", "/api/settings/model")
    check("GET /api/settings/model", code == 200, f"字段来源={current.get('sources')}")

    body = config_payload(cfg)
    code, updated = call("PUT", "/api/settings/model", body)
    check(
        "PUT /api/settings/model",
        code == 200,
        f"HTTP {code} 来源={updated.get('sources')} has_key={updated.get('has_key')}"
        if code == 200
        else f"HTTP {code} {detail_text(updated)}",
    )

    code, tested = call("POST", "/api/settings/model/test", body, timeout=90)
    test_ok = code == 200 and bool(isinstance(tested, dict) and tested.get("ok"))
    check(
        "POST /api/settings/model/test",
        test_ok,
        str(tested.get("message")) if isinstance(tested, dict) else str(tested),
    )

    code, after = call("GET", "/api/settings/model")
    # ModelConfigResponse 根本没有 api_key 字段，只有 has_key（app/models/settings.py）；
    # 断言收紧为：顶层无该键，且整份响应里找不到真实密钥的任何片段。
    leaked = cfg["api_key"] and cfg["api_key"] in json.dumps(after, ensure_ascii=False)
    check(
        "GET /api/settings/model 不回显密钥",
        code == 200 and "api_key" not in after and after.get("has_key") is True and not leaked,
        f"顶层键={sorted(after)} has_key={after.get('has_key')}",
    )


# --- 2) 主链路冒烟 ------------------------------------------------------------


def smoke_main_chain() -> tuple[int, int]:
    """拷问收敛 → 方案确认 → 章节/填充 → docx/markdown 成品。返回 (task_id, 首章 seq)。"""
    code, start = call_model_step("POST", "/api/grilling/tasks", start_payload(IDEA), timeout=300)
    check(
        "POST /api/grilling/tasks",
        code in (200, 201),  # 路由实际返回 201
        f"task_id={start['task']['id']} 首轮 {len(start['round']['frontier'])} 问"
        if code in (200, 201)
        else f"HTTP {code} {detail_text(start)}",
    )
    task_id = int(start["task"]["id"])
    rnd = start["round"]

    converged = False
    for _ in range(MAX_ROUNDS):
        round_no = int(rnd["round_no"])
        questions = rnd.get("frontier") or []
        answers = [(q.get("recommended_answer") or FALLBACK_ANSWER) + CLOSING for q in questions]
        code, _resp = call(
            "POST",
            f"/api/grilling/tasks/{task_id}/answers",
            answers_payload(round_no, answers),
            timeout=120,
        )
        check(f"POST answers 第 {round_no} 轮", code == 200, f"{len(answers)} 答")

        code, adv = call_model_step("POST", f"/api/grilling/tasks/{task_id}/advance", timeout=300)
        check(
            f"POST advance 第 {round_no} 轮",
            code == 200,
            f"converged={adv.get('converged')}"
            if code == 200
            else f"HTTP {code} {detail_text(adv)}",
        )
        if adv.get("converged"):
            converged = True
            break
        rnd = adv.get("next_round") or {}
    check(f"拷问在 {MAX_ROUNDS} 轮内收敛", converged, f"task_id={task_id}")

    code, plan = call("GET", f"/api/grilling/tasks/{task_id}/plan")
    content_len = len(plan.get("content_md") or "")
    check("GET plan 有方案", code == 200 and content_len > 0, f"content_md {content_len} 字")

    code, open_items = call("GET", f"/api/grilling/tasks/{task_id}/open-items")
    check(
        "GET open-items",
        code == 200,
        f"共 {open_items.get('total')} 条"
        if code == 200
        else f"HTTP {code} {detail_text(open_items)}",
    )
    for item in open_items.get("items", []):
        if item.get("status") != "open":
            continue
        code, resp = call(
            "POST",
            f"/api/grilling/tasks/{task_id}/open-items/{item['id']}/resolve",
            resolve_payload(),
        )
        check(
            f"POST open-items/{item['id']}/resolve",
            code == 200,
            f"status={resp.get('status')}" if code == 200 else f"HTTP {code} {detail_text(resp)}",
        )

    code, confirmed = call("POST", f"/api/grilling/tasks/{task_id}/plan/confirm", timeout=120)
    check(
        "POST plan/confirm",
        code == 200 and confirmed.get("status") == "confirmed",
        f"HTTP {code} status={confirmed.get('status')}"
        if code == 200
        else f"HTTP {code} {detail_text(confirmed)}",
    )

    code, sections = call("GET", f"/api/tasks/{task_id}/sections")
    check(
        "GET sections 章节数 ≥1",
        code == 200 and sections.get("total", 0) >= 1,
        f"{sections.get('total')} 章" if code == 200 else f"HTTP {code} {detail_text(sections)}",
    )
    first_seq = int(sections["items"][0]["seq"])

    code, alloc = call("POST", f"/api/tasks/{task_id}/fill/allocation", fill_payload())
    items = alloc.get("items", []) if isinstance(alloc, dict) else []
    check(
        "POST fill/allocation",
        code == 200
        and alloc.get("total") == len(items) >= 1
        and all(i.get("target_length", 0) > 0 for i in items),
        f"total={alloc.get('total')} 各章字数={[i.get('target_length') for i in items][:8]}",
    )

    # /fill/run 要求已有进行中的填充任务（否则 409），先 POST /fill 登记。
    code, fill = call("POST", f"/api/tasks/{task_id}/fill", fill_payload())
    check(
        "POST /fill 登记填充任务",
        code == 200 and fill.get("id"),
        f"fill_id={fill.get('id')} target={fill.get('target_length')}"
        if code == 200
        else f"HTTP {code} {detail_text(fill)}",
    )

    code, run = call_model_step("POST", f"/api/tasks/{task_id}/fill/run", timeout=600)
    run_status = run.get("status") if isinstance(run, dict) else None
    run_detail = (
        f"status={run.get('status_label')} {run.get('completed_sections')}/{run.get('total_sections')} 章"
        f" 实际字数={run.get('actual_length')} 偏差={run.get('deviation_ratio')}"
        if code == 200
        else f"HTTP {code} {detail_text(run)}"
    )
    if run_status != "completed":
        run_detail += f" error={run.get('error')}"
    # 该端点是同步串行写完才返回的（app/fill/serial），无需轮询。
    check("POST fill/run 全部完成", code == 200 and run_status == "completed", run_detail)

    smoke_deliverables(task_id)
    return task_id, first_seq


def smoke_deliverables(task_id: int) -> None:
    """两种格式的成品：生成 → 下载字节 → 打开断言非空。"""
    code, gen = call(
        "POST", f"/api/tasks/{task_id}/generations", generation_payload("docx"), timeout=180
    )
    check(
        "POST generations docx",
        code in (200, 201),  # 路由实际返回 201
        f"generation_id={gen.get('id')}"
        if code in (200, 201)
        else f"HTTP {code} {detail_text(gen)}",
    )
    code, blob = call("GET", f"/api/deliverables/{gen['id']}", raw=True)
    check(
        "GET deliverables docx 是 zip",
        code == 200 and blob[:2] == b"PK",
        f"{len(blob)} 字节，魔数={blob[:2]!r}",
    )
    document = docx.Document(BytesIO(blob))
    text = "\n".join(p.text for p in document.paragraphs)
    check("docx 段落数 > 0", len(document.paragraphs) > 0, f"{len(document.paragraphs)} 段")
    print(f"docx 前 200 字：{text[:200]}", flush=True)

    code, gen = call(
        "POST", f"/api/tasks/{task_id}/generations", generation_payload("markdown"), timeout=180
    )
    check(
        "POST generations markdown",
        code in (200, 201),
        f"generation_id={gen.get('id')}"
        if code in (200, 201)
        else f"HTTP {code} {detail_text(gen)}",
    )
    code, blob = call("GET", f"/api/deliverables/{gen['id']}", raw=True)
    md_text = blob.decode("utf-8", "replace")
    check(
        "markdown 下载非空且含 #",
        code == 200 and bool(md_text.strip()) and "#" in md_text,
        f"{len(blob)} 字节",
    )
    print(f"markdown 前 200 字：{md_text[:200]}", flush=True)


# --- 3) 知识库冒烟 ------------------------------------------------------------

_FACT = (
    "本团队于 2026 年 11 月决定把产品收口为「理清思路」单一主链路，"
    "资料分析与演示文稿两条支线全部移除，相关入口同步下线。"
)


def smoke_knowledge(task_id: int, first_seq: int) -> None:
    # 资料正文取「本章标题 + 要点」：检索查询正是这段文字（fill/service.py 的
    # sections/references 用 title + key_points 做 query），这样才能证明引用可命中。
    code, sections = call("GET", f"/api/tasks/{task_id}/sections")
    items = sections.get("items", []) if isinstance(sections, dict) else []
    section = next((i for i in items if int(i.get("seq", 0)) == first_seq), {})
    fact = (f"{section.get('title', '')} {section.get('key_points', '')}\n\n{_FACT}").strip()
    uploaded: list[int] = []
    try:
        with tempfile.TemporaryDirectory() as tmp_dir:
            md_path = Path(tmp_dir) / "smoke_note.md"
            md_path.write_text(f"# 收口决定\n\n{fact}\n", encoding="utf-8")
            txt_path = Path(tmp_dir) / "smoke_note.txt"
            txt_path.write_text(f"{fact}\n", encoding="utf-8")
            docx_path = Path(tmp_dir) / "smoke_note.docx"
            document = docx.Document()
            document.add_heading("收口决定", level=1)
            document.add_paragraph(fact)
            document.save(docx_path)

            for path in (md_path, txt_path, docx_path):
                code, resp = upload("/api/knowledge/sources", path.name, path.read_bytes())
                item = resp.get("item", {}) if isinstance(resp, dict) else {}
                if item:
                    uploaded.append(int(item["source_id"]))
                check(
                    f"POST knowledge/sources {path.name}",
                    code in (200, 201) and bool(item),  # 路由实际返回 201
                    f"source_id={item.get('source_id')} 索引状态={item.get('index_status_label')}"
                    f" 分块={item.get('chunk_count')}"
                    if item
                    else f"HTTP {code} {detail_text(resp)}",
                )

        code, listing = call("GET", "/api/knowledge/sources?limit=100")
        by_id = {i.get("source_id"): i for i in listing.get("items", [])}
        missing = [sid for sid in uploaded if sid not in by_id]
        check(
            "GET knowledge/sources 三份都在", code == 200 and not missing, f"缺 {missing or '无'}"
        )
        for sid in uploaded:
            item = by_id.get(sid, {})
            print(
                f"  资料 {sid} {item.get('name')}：{item.get('index_status_label')}"
                f"（{item.get('index_status')}）分块 {item.get('chunk_count')}",
                flush=True,
            )

        fake_pdf = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\ntrailer\n<< >>\n%%EOF\n"
        code, resp = upload("/api/knowledge/sources", "smoke_fake.pdf", fake_pdf)
        rejected_detail = detail_text(resp)
        check(
            "假 PDF 被拒（HTTP 400 + 中文可读）",
            code == 400 and bool(re.search(r"[\u4e00-\u9fff]", rejected_detail)),
            f"HTTP {code} detail={rejected_detail}",
        )

        code, refs = call(
            "POST", f"/api/tasks/{task_id}/sections/{first_seq}/references", timeout=180
        )
        cards = refs.get("cards", []) if isinstance(refs, dict) else []
        check(
            f"POST sections/{first_seq}/references 能召回引用",
            code == 200 and len(cards) >= 1,
            f"retrieval_status={refs.get('retrieval_status')} 卡片 {len(cards)} 条"
            if code == 200
            else f"HTTP {code} {detail_text(refs)}",
        )
        if cards:
            first = cards[0]
            check(
                "引用可追溯到上传的资料",
                "smoke_note" in str(first.get("name", "")),
                f"chunk_id={first.get('chunk_id')} 来源={first.get('name')}",
            )
            print(
                f"  首条卡片：chunk_id={first.get('chunk_id')} 来源={first.get('name')}"
                f" 正文前 80 字={first.get('text', '')[:80]}",
                flush=True,
            )
    finally:
        for source_id in uploaded:
            # 收尾尽力而为：删除失败只打印，不影响主判定。
            try:
                code, _resp = call("DELETE", f"/api/knowledge/sources/{source_id}")
                print(f"清理资料 {source_id}: HTTP {code}", flush=True)
            except OSError as exc:
                print(f"清理资料 {source_id} 失败：{exc}", flush=True)


# --- --self-check（不联网） ----------------------------------------------------


def load_config() -> dict:
    missing = [
        f"{name}（{label}）" for name, label in ENV_LABELS.items() if not os.environ.get(name)
    ]
    if missing:
        print("缺少环境变量，冒烟未启动：" + "、".join(missing), flush=True)
        sys.exit(2)
    return {
        "base_url": os.environ["SMOKE_API_BASE_URL"],
        "api_key": os.environ["SMOKE_API_KEY"],
        "model": os.environ["SMOKE_MODEL"],
        "embedding_model": os.environ.get("SMOKE_EMBEDDING_MODEL", ""),
    }


# 脚本解析响应时会读取的字段 → 断言这些字段确实在响应模型里（响应模型都是 extra="forbid"）。
RESPONSE_FIELDS = {
    "GrillingStartResponse": ("task", "round"),
    "AdvanceResponse": ("converged", "next_round"),
    "ModelConfigResponse": ("sources", "has_key"),
    "ConnectionTestResult": ("ok", "message"),
    "OpenItemListResponse": ("items", "total"),
    "OpenItem": ("id", "status"),
    "Plan": ("content_md", "status"),
    "PlanSectionListResponse": ("items", "total"),
    "FillAllocationResponse": ("items", "total"),
    "FillResponse": ("id", "target_length"),
    "SerialFillResponse": ("status", "completed_sections", "total_sections", "actual_length"),
    "GenerationResponse": ("id",),
    "KnowledgeUploadResponse": ("item",),
    "KnowledgeSourceItem": ("source_id", "index_status", "index_status_label", "chunk_count"),
    "SectionReferencesResponse": ("cards", "retrieval_status"),
}


def self_check() -> None:
    """把脚本实际发送的每种请求体灌进 app.models 的请求模型（extra="forbid"，字段名不符即报错）。"""
    from app.models.fill import (
        FillAllocationResponse,
        FillRequest,
        FillResponse,
        SerialFillResponse,
    )
    from app.models.generation import GenerationRequest, GenerationResponse
    from app.models.grilling import (
        AdvanceResponse,
        AnswerSubmitRequest,
        GrillingStartRequest,
        GrillingStartResponse,
    )
    from app.models.knowledge import KnowledgeSourceItem, KnowledgeUploadResponse
    from app.models.open_items import OpenItem, OpenItemListResponse, OpenItemResolveRequest
    from app.models.plan import Plan
    from app.models.plan_section import PlanSectionListResponse
    from app.models.settings import ConnectionTestResult, ModelConfigResponse, ModelConfigUpdate

    fake_cfg = {
        "base_url": "https://example.invalid/v1",
        # 故意不用 sk- 前缀：避免触发密钥扫描器，这只是一个假值占位。
        "api_key": "selfcheck-placeholder-value",
        "model": "some-chat-model",
        "embedding_model": "some-embedding-model",
    }
    request_cases = [
        ("GrillingStartRequest", GrillingStartRequest, start_payload(IDEA)),
        ("AnswerSubmitRequest", AnswerSubmitRequest, answers_payload(1, ["回答一", None])),
        ("ModelConfigUpdate", ModelConfigUpdate, config_payload(fake_cfg)),
        ("OpenItemResolveRequest", OpenItemResolveRequest, resolve_payload()),
        ("FillRequest", FillRequest, fill_payload()),
        ("GenerationRequest(docx)", GenerationRequest, generation_payload("docx")),
        ("GenerationRequest(markdown)", GenerationRequest, generation_payload("markdown")),
    ]
    for name, model, payload in request_cases:
        shown = {k: (mask_key(v) if k == "api_key" else v) for k, v in payload.items()}
        try:
            model(**payload)
            ok, detail = True, json.dumps(shown, ensure_ascii=False)[:120]
        except Exception as exc:  # noqa: BLE001 — 自检要汇总所有字段不符，不中断
            ok, detail = False, f"{type(exc).__name__}: {exc}"
        check(f"请求体与 {name} 匹配", ok, detail)

    response_models = {
        "GrillingStartResponse": GrillingStartResponse,
        "AdvanceResponse": AdvanceResponse,
        "ModelConfigResponse": ModelConfigResponse,
        "ConnectionTestResult": ConnectionTestResult,
        "OpenItemListResponse": OpenItemListResponse,
        "OpenItem": OpenItem,
        "Plan": Plan,
        "PlanSectionListResponse": PlanSectionListResponse,
        "FillAllocationResponse": FillAllocationResponse,
        "FillResponse": FillResponse,
        "SerialFillResponse": SerialFillResponse,
        "GenerationResponse": GenerationResponse,
        "KnowledgeUploadResponse": KnowledgeUploadResponse,
        "KnowledgeSourceItem": KnowledgeSourceItem,
        "SectionReferencesResponse": None,  # cards 是 list[dict]，见下
    }
    for name, keys in RESPONSE_FIELDS.items():
        model = response_models[name]
        if model is None:
            from app.models.fill import SectionReferencesResponse

            model = SectionReferencesResponse
        fields = set(model.model_fields)
        check(f"响应字段 {name} 含 {keys}", set(keys) <= fields, f"实际={sorted(fields)}")


# --- 入口 ----------------------------------------------------------------------


def main() -> None:
    if "--self-check" in sys.argv:
        try:
            self_check()
        except SmokeFailure as exc:
            print(exc, flush=True)
            sys.exit(1)
        print("SELF-CHECK 全部通过（未联网）", flush=True)
        sys.exit(0)

    cfg = load_config()
    print(
        f"目标服务：{BASE_URL} 模型={cfg['model']} 嵌入={cfg['embedding_model']}"
        f" Key={mask_key(cfg['api_key'])}",
        flush=True,
    )
    try:
        print("\n=== 1) 配置冒烟 ===", flush=True)
        smoke_config(cfg)
        print("\n=== 2) 主链路冒烟 ===", flush=True)
        task_id, first_seq = smoke_main_chain()
        print("\n=== 3) 知识库冒烟 ===", flush=True)
        smoke_knowledge(task_id, first_seq)
    except SmokeFailure as exc:
        print(exc, flush=True)
        sys.exit(1)
    except urllib.error.URLError as exc:  # 连不上服务也算 FAIL
        print(f"FAIL 无法连接 {BASE_URL}：{exc.reason}", flush=True)
        sys.exit(1)
    print("\n冒烟全部通过", flush=True)


if __name__ == "__main__":
    main()

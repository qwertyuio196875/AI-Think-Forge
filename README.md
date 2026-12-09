# AI-Think-Forge（理清思路）

**把一句模糊的想法，打磨成一份可交付的成品。**

![Python](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688?logo=fastapi&logoColor=white)
![Vue](https://img.shields.io/badge/Vue-3.5-42B883?logo=vuedotjs&logoColor=white)
![Backend tests](https://img.shields.io/badge/backend_tests-435-2EA043)
![Frontend tests](https://img.shields.io/badge/frontend_tests-116-2EA043)
![Status](https://img.shields.io/badge/status-v1.2-0B7285)

AI-Think-Forge（理清思路）是一个运行在 Windows 单机上的 AI 思考收敛工具。

大多数 AI 写作工具从一句话直接跳到成品；理清思路把中间那一步——**把需求问清楚**——做成可检查、可修改、可复现的流程：拷问式对话收敛需求 → 结构化方案 → 显式确认 → 逐章写作 → Word / Markdown。

整个应用只有一个工作台页面：顶栏的「历史与知识库」打开左抽屉、「新任务」随时另起一个任务，右上齿轮是模型配置；主区是一条主链路（拷问 → 方案确认 → 填充 → 导出）。任务、对话、方案与章节落本地 SQLite，上传资料与成品落 `data/`。模型配置只有一份（OpenAI 兼容），密钥存系统凭据管理器或 `.env`，不写数据库。

> 唯一的外发通道是模型与嵌入调用：提示词和待索引文本会发送给所配置的服务商。除此之外不联网。

## 界面

![工作台：任务列表与一句话发起](docs/screenshots/workbench.jpg)

*工作台：一个页面装下任务列表、当前进展与一句话发起。*

![拷问对话：每轮前沿问题与推荐答案](docs/screenshots/grilling-rounds.jpg)

*拷问对话：每轮只问当前能问的问题，每题附推荐答案；轮次可折叠复查。*

![历史与知识库抽屉](docs/screenshots/history-drawer.jpg)

*历史与知识库：全部任务、进行中、已完成与回收站都在左抽屉，不跳页。*

## 核心能力

| 阶段 | 能做什么 | 关键约束 |
| --- | --- | --- |
| 拷问与方案 | 每轮只问「现在就能问」的前沿问题，每题附推荐答案；可继续追问、对话式修订 | 方案必须显式确认；未处置的待确认事项会拦住确认与生成 |
| 知识库与引用 | 上传 MD / TXT / DOCX 资料入库，在拷问与填充时检索命中片段；引用默认全选、逐条可取消 | 嵌入不可用降级关键词检索；双失败明示「本次未使用知识库」 |
| 填充正文 | 按成品章节逐章扩写；可中断、续写、单章重写 | 300–20000 字；各章分摊之和恒等于目标；±15% 偏差只对最短章重试一次 |
| 成品导出 | Word 正文（.docx，内置默认排版）与 Markdown 大纲（`outline-` 前缀） | 只出这两种；需要 PDF 时用浏览器打印 Word |
| 任务管理 | 状态自动保存、重启续作、软删除与回收站 | 删除前先展示影响范围；已删除任务不出现在工作台 |
| 模型配置 | 右上角弹窗填四项并「测试连接」，保存后即时生效 | 全局一份 OpenAI 兼容配置；`.env` 优先于界面保存值 |

## 工作流

```mermaid
flowchart LR
    A[一句想法 / 一段描述] --> B[拷问：每轮前沿问题]
    B --> C{结构化方案}
    C -->|继续修订| B
    C -->|显式确认| D[成品章节]
    D --> E{下一步}
    E -->|填充正文| F[逐章写作]
    E -->|仅导出大纲| G[outline- Markdown / Word 大纲]
    F --> H[Word 正文 / Markdown 大纲]
    G --> H
    K[(知识库)] -.->|检索引用| B
    K -.->|检索引用| F
```

1. 用一句话或一段描述发起任务。
2. 答完每一轮问题；拿不准的题可以「暂时跳过」，它会进入待确认事项。
3. 收敛后检查方案，直接修订或确认。
4. 选「填充为正文」逐章写，或「仅导出大纲」先拿文件。
5. 选格式（Word / Markdown）下载成品；不跳页、不换入口。

完整交互架构图：[ThinkForge 整体架构图](docs/thinkforge-architecture.html)——17 个组件、23 条关系，可缩放、点击查看源码行号。

## 工程亮点与设计取舍

这个项目刻意做成「一条主链路讲得透」，而不是功能广。下面几条是简历里会写到的点，以及各自付出的代价。

| 亮点 | 做法 | 换来的取舍 |
| --- | --- | --- |
| 拷问规则移植进仓库 | 拷问规则与提示词资产是仓库里的可版本化文件，由 LangGraph 状态机驱动，不调外部 Agent CLI、不依赖技能包 | 问题质量的上限取决于规则资产的维护，不靠模型自由发挥；换来的是流程可测、可回放 |
| 方案显式确认当闸门 | 未处置的待确认事项会同时拦住方案确认与正文生成，模型推测不得直接进成品 | 用户必须多点一次「确认」，步骤变长；换来的是生成前有一个人能负责的检查点 |
| 轻量级本地 RAG | 分块复用同一套参数，向量存 SQLite、numpy 暴力余弦，零新增依赖零外部服务；嵌入不可用时降级二元组关键词检索并明示降级 | 语料规模上万块后才需要换 ANN 与分词器；换来的是安装即用、检索链路能整条讲清 |
| 引用可撤销 | 检索命中以折叠卡片给出文件名、段落号与相关性，默认全选、逐条可取消，成品只列实际使用的来源 | 多一层交互；换来的是「模型把自己的检索结果当用户观点写进正文」这个风险有闸门 |
| 字数预算分摊到章 | 各章字数之和恒等于目标字数，±15% 偏差只对最短章重试一次，可中断、续写、单章重写 | 串行逐章比一次长文生成慢；换来的是长文可控、断点可续、超长不失控 |
| 主动收口而不是堆功能 | 砍掉 PPT、PDF、资料分析链路与多供应商路由，交付只留 Word 与 Markdown，不再下载 Chromium（见 ADR-0007） | 失去了「能出 PPT / PDF」的卖点，被问到时须能说明是主动收口；换来的是单屏一条主链路能讲透 |
| 测试接缝放在 HTTP 边界 | 进程内客户端驱动 API，不起真实端口、不联网、不开浏览器；模型与嵌入都是 fake | 不覆盖真实模型输出的语义质量，由人工看证据链验收；换来的是全量测试零花费、可离线重复跑 |

边界也一并收窄：只监听 `127.0.0.1`、只跑 Windows 单机、单人使用，知识库只收 `.md` / `.txt` / `.docx`，不做 OCR。

## 快速开始

### 环境

| 依赖 | 要求 |
| --- | --- |
| 操作系统 | Windows 10 / 11 |
| Python | 3.12+ |
| Node.js | 20+（仅构建前端需要） |
| 模型服务 | 任意 OpenAI 兼容服务，全应用共用一份配置；嵌入模型留空时默认 `text-embedding-v4` |

### 安装

```powershell
git clone https://github.com/qwertyuio196875/AI-Think-Forge.git
cd AI-Think-Forge

python -m venv backend\.venv
backend\.venv\Scripts\python.exe -m pip install -e ".[dev]"

cd frontend
npm install
npm run build
cd ..
```

> 依赖的唯一来源是根目录 `pyproject.toml`；`-e ".[dev]"` 一次装齐运行时依赖与 `pytest` / `ruff`，不另设 `requirements.txt`。不装 Chromium，也没有 PDF / PPT 渲染依赖。

### 启动

双击 `启动.bat`。它会启动后端并托管已构建的前端，自动打开 <http://127.0.0.1:8720>。

开发时可分开跑：

```powershell
# 终端 1：后端
cd backend
.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8720

# 终端 2：前端（http://localhost:5173，直连 8720 的 API）
cd frontend
npm run dev
```

### 配置模型

全应用只有一份 OpenAI 兼容配置：Base URL、API 密钥、对话模型、嵌入模型四项，每个字段按「`.env` → 界面保存值 → 空」的顺序读取；`.env` 提供的字段在弹窗里标为只读。

```powershell
Copy-Item .env.example .env   # 可选：不想用 .env 就直接在弹窗里填写
```

| `.env` 键 | 含义 |
| --- | --- |
| `THINKFORGE_BASE_URL` | OpenAI 兼容端点（客户端自动补 `/chat/completions`） |
| `THINKFORGE_API_KEY` | API 密钥 |
| `THINKFORGE_MODEL` | 对话模型名（拷问、方案、填充共用） |
| `THINKFORGE_EMBEDDING_MODEL` | 嵌入模型名（复用上方 Base URL 与密钥） |
| `THINKFORGE_DB_PATH` | SQLite 路径（可选，默认 `data/thinkforge.db`） |

点右上角齿轮打开模型配置，填四项并点「连接测试」——测试用的是当前输入框里的值，未保存也能先验证；失败会区分鉴权、限流、网络错误等情形，返回可读中文提示。密钥只写入 Windows 凭据管理器（凭据管理器不可用时会明确报错，提示改用 `.env`）；界面、SQLite、日志都不出现明文 Key。

## 技术栈

完整版本约束见 `pyproject.toml` 与 `frontend/package.json`。

| 层 | 选型 |
| --- | --- |
| 运行环境 | Windows 10 / 11 · Python 3.12+ · Node.js 20+（仅构建前端） |
| 后端框架 | FastAPI 0.115+ · Uvicorn 0.32+ · Pydantic 2.9+ · SQLite |
| 流程编排 | LangGraph 1.2+ 编排拷问循环（分析输入 → 生成前沿问题 → 落库）；方案显式确认作为闸门拦住填充与生成，轮次与消息落 SQLite，重启后按消息恢复进度 |
| 模型接入 | `httpx` 0.27+ 直连 OpenAI 兼容接口；`keyring` 25.4+ 将密钥存系统凭据管理器 |
| 前端 | Vue 3.5 · TypeScript 5.6 · Vite 5.4 · Vue Router 4.4 · Element Plus 2.8 |
| 资料解析 | python-docx · markdown-it-py · charset-normalizer（只收 .md / .txt / .docx） |
| 内容生成 | python-docx（Word 正文，内置默认排版）· Markdown 大纲 |
| 检索 | 向量存 SQLite，numpy 1.26+ 暴力余弦；嵌入不可用时降级关键词检索 |
| 测试与检查 | pytest 8.3+ · ruff 0.7+ · vue-tsc 2.1+ · Node.js `node --test` |
| 依赖管理 | 后端 `pyproject.toml`、前端 `package.json`；不另设 `requirements.txt` |

## 项目结构

```text
backend/
  app/
    api/          # HTTP 路由与依赖注入
    grilling/     # 拷问状态机：前沿问题、收敛、方案修订
    fill/         # 逐章填充：字数分摊、偏差、分段、引用
    sections/     # 成品章节切分与只读章节表
    retrieval/    # 知识库摄入（md/txt/docx）、分块、向量与关键词检索
    generation/   # Word 正文与 Markdown 大纲导出
    providers/    # OpenAI 兼容客户端、单配置密钥与连接错误分类
    db/ · models/ · security/ · config.py · model_config.py
  tests/          # 435 项，进程内 HTTP + fake 注入
  scripts/        # smoke_closeout.py：真实服务 + 真实模型的收口冒烟
frontend/
  src/{layouts,views,components,api,utils}
  tests/          # 116 项纯函数测试
docs/
  adr/            # 架构决策记录 0001–0007
  agents/         # issue 跟踪、分诊标签、领域文档约定
  screenshots/    # README 引用的运行界面截图
fixtures/         # 中文语料与分块夹具
data/             # 运行时数据（gitignored）
templates/        # 运行时生成的内置 Word 排版模板（gitignored）
启动.bat
```

## 核心 API

完整接口见运行后的 Swagger：<http://127.0.0.1:8720/docs>（共 37 条路径）。

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| GET / PUT | `/api/settings/model` | 读取 / 保存四项模型配置 |
| POST | `/api/settings/model/test` | 用当前值测试连接 |
| POST | `/api/grilling/tasks` | 发起任务与第一轮拷问 |
| POST | `/api/grilling/tasks/{id}/answers` | 提交本轮回答与取消的引用 |
| POST | `/api/grilling/tasks/{id}/advance` | 推进到下一轮或产出方案 |
| POST | `/api/grilling/tasks/{id}/plan/confirm` | 确认方案（生成闸门） |
| POST | `/api/tasks/{id}/fill/allocation` | 计算各章字数分摊 |
| POST | `/api/tasks/{id}/sections/{seq}/fill` | 填充单章 |
| POST | `/api/tasks/{id}/generations` | 生成 Word 或 Markdown（`format` 只收 `docx` / `markdown`） |
| GET | `/api/deliverables/{id}` | 下载成品 |
| POST | `/api/knowledge/sources` | 上传资料入知识库（.md / .txt / .docx） |
| GET | `/api/knowledge/sources` | 知识库清单与索引状态 |

## 测试

```powershell
# 后端（仓库根）
backend\.venv\Scripts\python.exe -m pytest
backend\.venv\Scripts\python.exe -m ruff check backend

# 前端
cd frontend
npm run test:unit
npm run type-check
npm run build

# 收口冒烟（需先起 8720 服务并配好模型；不联网的先跑自检）
backend\.venv\Scripts\python.exe backend\scripts\smoke_closeout.py --self-check
```

- 后端 435 项、前端 116 项；`ruff` 全绿，`vue-tsc` 零错误。
- 测试接缝在 HTTP API 边界：进程内客户端驱动，不起真实端口、不联网、不启动浏览器。
- 模型与嵌入都是可注入的 fake；测试零真实花费。
- 不对模型输出的语义质量做自动断言——语义由人看证据链验收。

## 安全与边界

- 只监听 `127.0.0.1`，同网段其他设备无法访问；CORS 仅放行本机开发端口。
- 上传只收 `.md` / `.txt` / `.docx`（单文件 50 MB），落盘路径不越出 `data/` 白名单；`.pdf`、`.pptx` 等直接拒绝并说明原因。
- 密钥只进 Windows 凭据管理器或 `.env`；SQLite、日志、接口响应都不出现明文 Key。
- 不做 OCR：扫描件与纯图片没有文本层，入库时明确标为「索引失败」并给出原因，不猜内容。
- 首次使用真实 Key 前，建议先点一次模型配置里的「连接测试」。

## 文档与决策

- [GLOSSARY.md](GLOSSARY.md)：领域术语表（权威口径）。
- [docs/adr/](docs/adr/)：架构决策记录 0001–0007，含被取代的旧结论与原因；0007 记录了本次收口的全部取舍。
- [docs/agents/](docs/agents/)：issue 跟踪、分诊标签与领域文档约定。


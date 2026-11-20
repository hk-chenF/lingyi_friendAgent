

# AI 伴侣平台（ai-companion）

跨平台、跨设备的 AI 伴侣：Web / 桌面 / 移动 / 智能设备共享同一套服务端对话能力。

- 选型基准：[ai-companion-tech-stack.md](./ai-companion-tech-stack.md)（技术决策变更时同步更新该文档）
- **LLM 工程指南**：[ai-companion-llm-engineering-guide.md](./ai-companion-llm-engineering-guide.md)
  ——提示词工程 / 向量记忆 RAG / 微调（Fine-tuning）三层技术，行业内怎么做、本项目怎么实现
- **桌面端 + 主动呼唤方案**：[ai-companion-desktop-proactive-plan.md](./ai-companion-desktop-proactive-plan.md)
  ——Electron 桌面客户端与「零一主动呼唤」（时间窗发呼 / 24h 无回复自动终止）的设计与验收

```
Web / 桌面 / 移动（瘦客户端，REST + SSE）
        │
        ▼
核心服务 FastAPI（唯一自研服务）
  ├─ 账号（注册 / 登录 JWT）/ 会话消息（增量同步游标）
  ├─ 提示词引擎（人设 + 版本化模板，启动种子）
  ├─ 记忆系统（L1 工作记忆 / L2 滚动摘要 / L3 向量情景 / L4 画像）
  ├─ SSE 流式对话（start / delta / done / error 事件协议）
  ├─ 异步后处理（摘要 / 画像抽取 / 向量入库，进程内队列）
  └─ 主动呼唤调度器（时间窗发呼 / 回复转正常会话 / 24h 无回复过期只留记录）
        │
        ▼
LiteLLM（多厂商统一调用） ── GLM / DeepSeek / Qwen / OpenAI
        +
PostgreSQL 17（pgvector）+ Redis 8
```

## 技术栈与锁定版本

| 层级 | 选型 | 版本 |
|------|------|------|
| 语言 / 运行时 | Python | 3.12+（本机 3.13.3） |
| Web 框架 | FastAPI + Uvicorn | 0.162.0 / 0.54.0 |
| 校验 / 配置 | Pydantic v2 + pydantic-settings | 2.14.2 / 2.16.2 |
| ORM / 迁移 | SQLAlchemy 2.0（async）+ Alembic | 2.1.8 / 1.20.1 |
| 数据库驱动 | asyncpg | 0.32.0 |
| LLM 网关 | LiteLLM（Router 库形态内嵌） | 1.108.0 |
| 流式协议 | SSE（sse-starlette） | 3.6.0 |
| 缓存 | Redis（redis-py async） | 8（镜像）/ 8.1.0（客户端） |
| 鉴权 | PyJWT | 2.15.1 |
| 提示词渲染 | Jinja2 | 3.1.6 |
| 结构化日志 | structlog | 26.1.0 |
| 向量 | PostgreSQL + pgvector（镜像内置） | pg17 / 0.5.1（SQLAlchemy 类型） |
| 前端 | Next.js（App Router）+ React + Tailwind CSS v4 | 16.4.5 / 19.3.1 / 4.3.4 |
| 前端渲染 | react-markdown + KaTeX + react-virtuoso（SSE 解析自研） | 10.1.0 / 0.19.1 / 4.18.20 |
| 桌面端 | Electron + Vite + React（组件自 frontend 平移，托盘/系统通知） | 45.x / 8.x / 19.3.1 |
| 质量 | ruff + mypy + pytest | 0.17.3 / 2.4.1 / 9.2.0 |

## 需要安装的工具（下载清单）

> 2026-11 在本机检测到的状态已标注。版本不必完全一致，用各官网当前稳定版即可；
> PostgreSQL 与 Redis **无需单独安装**，由 Docker Compose 提供（pgvector 镜像内置向量扩展）。

| 工具 | 推荐版本 | 本机状态 | 下载地址 |
|------|---------|---------|---------|
| Python | 3.12 / 3.13 稳定版 | ✅ 3.13.3 已装 | https://www.python.org/downloads/windows/ |
| Node.js | 22 LTS（或当前 Active LTS） | ✅ 22.23.2 已装 | https://nodejs.org/ |
| Docker Desktop | 最新稳定版（Windows，WSL2 后端） | ✅ 29.8.0 已装 | https://www.docker.com/products/docker-desktop/ |
| Git | 最新稳定版 | ✅ 2.44.0 已装 | https://git-scm.com/download/win |
| VS Code（可选） | 最新稳定版 | 自行确认 | https://code.visualstudio.com/ |
| DBeaver / pgAdmin（可选） | 最新稳定版 | 未装 | https://dbeaver.io / https://www.pgadmin.org |

也就是说：**当前机器已经具备全部前置条件**，无需再下载系统级工具。

## 快速开始

以下命令按 **CMD（cmd.exe）** 语法给出；Git Bash 用户把 `activate.bat` 换成
`source .venv/Scripts/activate`、反斜杠路径换成正斜杠即可。

### 0. 初始化

```bat
copy .env.example .env
```

`.env` 默认值即可跑通基础设施与后端启动；要启用对话，再填任一厂商的 API Key
（`ZHIPU_API_KEY` / `DEEPSEEK_API_KEY` / `DASHSCOPE_API_KEY` / `OPENAI_API_KEY`）。
**启用 L3 向量记忆**需要智谱或阿里的 Key（embedding 模型），见下方配置说明。

### 1. 启动基础设施（postgres + redis）

```bat
docker compose up -d
docker compose ps
```

两个容器都应为 healthy。

### 2. 后端

```bat
cd backend
python -m venv .venv
.venv\Scripts\activate.bat
pip install -r requirements-dev.txt
```

数据库迁移（首次；初始迁移已入库，直接 upgrade 即可）：

```bat
alembic upgrade head
```

启动开发服务器：

```bat
uvicorn app.main:app --reload
```

- 接口文档：http://127.0.0.1:8000/docs
- 启动时自动播种：2 个默认人设（小满 / 阿哲）+ 系统提示词模板 v1（幂等）
- 健康检查：`GET /api/v1/health`（db / redis 状态）

### 3. 前端

```bat
cd frontend
npm install
copy .env.example .env.local
npm run dev
```

打开 http://localhost:3000 → 注册账号 → 左侧选人设开聊（回复逐字流式出现）。

### 4. 桌面端（Electron，可选）

```bat
cd desktop
npm install
copy .env.example .env.local
npm run dev
```

体验与 Web 端一致（同一套 REST + SSE API），额外提供：系统托盘（关窗最小化）、
零一主动呼唤的 Windows 系统通知（点击唤起窗口）、任务栏闪烁、单实例。
详见 [desktop/README.md](./desktop/README.md)。

### 5. 质量工具（backend/ 目录下，venv 已激活）

```bat
pytest                :: 69 个测试（不依赖真实数据库）
ruff check .          :: lint
ruff format .         :: 格式化
mypy app              :: 类型检查
```

### 一键全栈（可选）

```bat
docker compose --profile full up --build
```

## 超级管理员账号密码
superadmin

SuperAdmin@2026

## 目录结构

```
.
├── ai-companion-tech-stack.md          # 选型基准文档（唯一事实源）
├── ai-companion-llm-engineering-guide.md  # LLM 工程指南（提示词/RAG/微调，行业做法↔本项目实现）
├── docker-compose.yml                  # postgres(pgvector) + redis + app(--profile full)
├── .env.example                        # 环境变量模板（compose 与后端共用）
├── backend/                            # FastAPI 服务端（唯一自研服务）
│   ├── requirements.txt                # 运行时依赖（锁定版本）
│   ├── requirements-dev.txt            # 开发依赖（pytest/ruff/mypy）
│   ├── pyproject.toml                  # ruff / mypy / pytest 工具配置
│   ├── Dockerfile                      # app 容器镜像
│   ├── alembic.ini                     # 迁移配置（URL 由 .env 注入）
│   ├── alembic/                        # env.py（async）+ versions/0001_initial.py
│   ├── app/
│   │   ├── main.py                     # 应用入口（lifespan / CORS / 路由 / 启动种子）
│   │   ├── startup.py                  # 幂等种子：默认人设 + 提示词模板 v1
│   │   ├── config.py                   # pydantic-settings 配置
│   │   ├── logging.py                  # structlog 结构化日志
│   │   ├── api/                        # HTTP 层
│   │   │   ├── deps.py                 # get_db / get_current_user_id / get_api_key_id
│   │   │   └── v1/endpoints/           # health / auth / personas / conversations(SSE)
│   │   ├── core/                       # 自研核心（产品壁垒）
│   │   │   ├── context/                # builder.py 组装编排 + assembler.py 纯函数
│   │   │   ├── memory/                 # 四层记忆：working / summary / episodic / profile
│   │   │   ├── prompts/                # 渲染引擎 + 内置模板（chat_system v1）
│   │   │   └── security.py             # JWT + 密码哈希（PBKDF2）
│   │   ├── llm/                        # gateway.py（对话/补全+日志）+ embeddings.py（向量化）
│   │   ├── models/                     # SQLAlchemy 模型（11 张核心表）
│   │   ├── schemas/                    # Pydantic 请求 / 响应模型
│   │   ├── db/                         # async engine / session / redis 客户端
│   │   └── jobs/                       # 进程内后台任务：rolling_summary /
│   │       ├── scheduler.py            #   memory_extraction / episodic_embedding
│   │       └── tasks/proactive.py      # 主动呼唤：调度循环 / 生成 / 过期清扫
│   └── tests/                          # pytest（61 个，不依赖真实数据库）
├── frontend/                           # Next.js 瘦客户端
│   ├── app/                            # App Router（layout / page / globals.css）
│   ├── components/                     # AuthForm / ChatApp（含 30s 轮询）/ MessageBubble
│   ├── lib/                            # api.ts（REST+SSE client）/ sse.ts（解析）/ types.ts
│   ├── package.json                    # 依赖按 2026-11 稳定版锁定范围
│   └── .env.example                    # NEXT_PUBLIC_API_BASE
└── desktop/                            # Electron 桌面瘦客户端（组件自 frontend 平移）
    ├── electron/                       # main.cjs（窗口/托盘/通知/单实例）+ preload.cjs
    ├── src/                            # Vite + React 渲染进程（含主动呼唤轮询）
    ├── build/icon.png                  # 托盘 / 窗口图标
    └── README.md                       # 运行方式与差异说明
```

## 配置说明（.env）

| 变量 | 说明 | 默认 |
|------|------|------|
| `APP_ENV` | dev / staging / prod（影响日志格式） | dev |
| `APP_DATABASE_URL` | 异步 PG 连接串（本地直连 / 容器内指向服务名，compose 自动覆盖） | localhost:5432/ai_companion |
| `APP_REDIS_URL` | Redis 连接串 | localhost:6379/0 |
| `APP_JWT_SECRET` | JWT 签名密钥（生产必换） | dev 占位 |
| `APP_JWT_EXPIRE_MINUTES` | JWT 有效期 | 7 天 |
| `APP_CORS_ORIGINS` | 允许的前端来源（JSON 数组） | 3000 + 桌面端 5173 / app://ai-companion |
| `APP_DEFAULT_MODEL` | 默认模型别名：glm / deepseek-chat / qwen-plus / gpt-4o-mini | glm |
| `APP_LLM_TIMEOUT_SECONDS` / `APP_LLM_NUM_RETRIES` | 网关超时 / 重试 | 120 / 2 |
| `APP_LITELLM_MODELS` | 可选，JSON 完全覆盖 Router 模型列表 | 空 |
| `APP_EMBEDDING_PROVIDER` | L3 向量记忆的 embedding 厂商：auto / zhipu / dashscope / disabled | auto |
| `APP_EMBEDDING_DIMENSIONS` | 向量维度（须与 embeddings 表 Vector(1024) 一致） | 1024 |
| `ZHIPU_API_KEY` 等 | 厂商 Key，配一家即可对话；L3 需智谱或阿里 Key | 空 |
| `APP_PROACTIVE_ENABLED` | 主动呼唤总开关 | true |
| `APP_PROACTIVE_TIMEZONE` | 时间窗判定时区 | Asia/Shanghai |
| `APP_PROACTIVE_MAX_PER_DAY` | 每用户每日主动呼唤上限 | 2 |
| `APP_PROACTIVE_EXPIRE_HOURS` | 无回复自动终止时限（小时，联调可设 0.02） | 24 |
| `APP_PROACTIVE_WINDOWS` | 可选，JSON 覆盖默认时间窗（午间/下午茶/晚间/周末早/夜间） | 内置 5 窗 |
| `APP_PROACTIVE_HOLIDAY_START/END` | 节假日祝福时段（命中节日的早上） | 08:30 / 10:30 |
| `APP_PROACTIVE_HOLIDAYS` | 可选，JSON 覆盖默认节日表（公历+农历，可加生日/纪念日） | 内置 15 节日 |
| `POSTGRES_USER/PASSWORD/DB` | compose 的 postgres 容器初始化 | ai_companion |

> embedding 说明：`auto` 时按已配 Key 自动挑（智谱 embedding-3 → 阿里
> text-embedding-v3，两者都是 1024 维）。只有 DeepSeek / OpenAI Key 时 L3 自动
> 降级关闭（对话不受影响，只是没有跨会话向量记忆），因为 DeepSeek 不提供
> embedding 接口、OpenAI 的 text-embedding-3-small 是 1536 维与表结构不符。

## 实现状态

**一期已完成**（本次交付）：注册 / 登录（JWT）、人设管理 + 启动种子、会话与消息
CRUD（`updated_at` 增量游标）、**SSE 流式对话闭环**（事件协议 start / delta /
done / error）、提示词版本化（模板 v1 入库，DB 缺行回退内置常量）、四层记忆端到端
（L1 原文 / L2 滚动摘要 / L3 pgvector 向量情景 / L4 画像抽取，后三者走异步任务）、
`llm_call_logs` 调用日志、前端完整对话界面（登录注册 / 人设选择 / 会话列表 /
流式 Markdown 渲染 / 长列表虚拟化）、ruff + mypy 全绿。

**桌面端 + 主动呼唤已完成**（2026-11-17，方案见
[ai-companion-desktop-proactive-plan.md](./ai-companion-desktop-proactive-plan.md)）：
Electron 桌面客户端（托盘 / 系统通知 / 单实例，体验与 Web 一致）、零一主动呼唤
（5 个默认时间窗自动发呼、`POST /proactive/trigger` 手动触发、用户回复转正常
会话、24h 无回复自动删会话只留呼唤记录）、Web 与桌面两端 30 秒轮询感知、
61 个后端测试全绿。

**节假日祝福已完成**（2026-11-20，主动呼唤的扩展）：命中节日（公历：元旦/
情人节/愚人节/劳动节/520/儿童节/国庆/平安夜/圣诞；农历经 zhdate 转换：除夕/
春节/元宵/端午/七夕/中秋）当天早上 08:30–10:30 以最高优先级发祝福，即使挂着
未回复的普通呼唤也会送；`APP_PROACTIVE_HOLIDAYS` 可覆盖节日表、加自定义纪念日
（生日等）。客户端零改动（走同一条呼唤轮询管线，语音朗读自动生效）。
69 个后端测试全绿。

**明确推迟**（技术栈文档 §6 / §7）：客户端 Key 校验与限流、Langfuse 监控、
独立 LiteLLM Proxy、ARQ 任务队列、WebSocket、electron-builder 安装包、K8s。

## 常见问题

- **端口被占**：改 `docker-compose.yml` 里 `ports` 的宿主机侧端口，并同步改 `.env` 的连接串。
- **数据库连不上**：确认 Docker Desktop 正在运行、`docker compose ps` 两容器 healthy。
- **换默认模型**：改 `.env` 的 `APP_DEFAULT_MODEL`；要自定义型号/地址用 `APP_LITELLM_MODELS`。
- **对话 503「未配置任何 LLM 厂商 API Key」**：`.env` 里至少填一家的 Key 并重启后端。
- **想验证记忆系统**：聊 8 条以上消息后，`llm_call_logs` / `memory_summaries` /
  `memory_facts` / `embeddings` 表会陆续出现数据（后两类需要 embedding Key）。
- **改了提示词模板**：直接改 `backend/app/core/prompts/templates.py` 的常量只影响
  兜底；正式做法是往 `prompt_versions` 插新版本并发布（见 LLM 工程指南 §1.3）。
- **迁移改动后重新生成**：`alembic revision --autogenerate -m "描述"`（先改 `app/models/`）。
- **CMD 激活 venv**：`.venv\Scripts\activate.bat`；Git Bash 是 `source .venv/Scripts/activate`。
- **控制台中文乱码**：`chcp 65001` 切 UTF-8。

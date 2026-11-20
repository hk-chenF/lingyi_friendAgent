# AI 伴侣平台 · 技术栈说明

> **版本**：v1.1（2026-11）
> **适用范围**：第一阶段（服务端对话框架 + Web 对话）及后续 12 个月演进
> **性质**：选型基准文档，后续技术决策变更时同步更新本文件
>
> **v1.1 变更**（一期对话闭环落地）：
> ① L3 情景记忆（pgvector 向量检索）从二期提前到一期实现（简版：整轮切片 + cosine 阈值过滤）；
> ② 前端流式消费由 Vercel AI SDK `useChat` 改为自研 SSE 解析（`frontend/lib/sse.ts`）——
> 服务端 SSE 事件协议是自定义的（start/delta/done/error），`useChat` 只认 AI SDK 私有流格式，
> 对接需写适配层，不如 60 行自研解析直接；`ai` / `@ai-sdk/react` 依赖已移除。

---

## 1. 项目定位与平台职责

**产品形态**：跨平台、跨设备的 AI 伴侣。Web / 桌面 / 移动 / 智能设备共享同一套服务端对话能力。

**服务端平台（本项目）职责清单**：

| # | 职责 | 实现策略 |
|---|------|---------|
| 1 | 统一接入各大厂商 LLM API（GLM / DeepSeek / Qwen / OpenAI…） | 开源方案，不自研 |
| 2 | 系统提示词（人设）包装与版本化管理 | 模板机制自研，版本管理自研（二期接 Langfuse） |
| 3 | 向量存储 | pgvector，不自研 |
| 4 | 记忆系统（工作记忆 / 摘要 / 画像 / RAG） | **自研（产品核心壁垒）** |
| 5 | AI 数据存储（账号 / 会话 / 消息 / 调用日志） | PostgreSQL，schema 自研 |
| 6 | 平台监控（调用追踪 / 成本 / 延迟） | 一期日志表，二期 Langfuse |
| 7 | 对外 API 再分发（客户端 Key / 限流 / 配额） | 自研轻量 Key 体系，二期可换 LiteLLM Proxy virtual keys |

**阶段目标**：

- **一期（MVP）**：Web 对话闭环 + 提示词版本化 + 记忆一期（工作记忆 / 滚动摘要 / 简版画像）
- **二期**：多端 API 分发、RAG 情景记忆、Langfuse 监控、独立网关
- **三期**：语音对话（Realtime API / WebRTC）、主动消息、智能设备接入

---

## 2. 总体架构

### 2.1 架构原则

1. **胖服务端、瘦客户端**：会话、消息、人设、记忆、提示词版本只存在于服务端，任何客户端不持有权威数据
2. **单一事实源 + 增量同步**：客户端通过游标（`updated_at`）增量拉取，多端天然一致
3. **网关能力用现成的，核心逻辑自研**：LLM 网关、监控、向量库直接采用成熟开源方案；上下文组装引擎、分层记忆、提示词渲染是产品壁垒，必须自研
4. **单机起步，抽象预留**：所有"将来可能替换"的组件（向量库、任务队列、LLM 网关形态）在代码层留接口抽象，不提前部署复杂设施

### 2.2 架构图

```
Web / 桌面 / 移动 / 智能设备（瘦客户端）
        │  REST + SSE（OpenAPI 规范，各端生成 SDK）
        ▼
┌────────────────────────────────────────┐
│      核心服务 FastAPI（唯一自研服务）      │
│  ├─ 账号 / 设备 / 客户端 Key / 限流       │
│  ├─ 会话与消息管理（增量同步游标）         │
│  ├─ 提示词引擎（人设 + 记忆 + 上下文组装） │
│  ├─ 记忆系统（四层，见 §4.3）            │
│  └─ 异步后处理（记忆抽取 / 滚动摘要）      │
└────────────────────────────────────────┘
   │              │               │
   ▼              ▼               ▼
 LiteLLM       Langfuse       PostgreSQL 16+
(多厂商统一    (调用追踪/成本/   + pgvector
 调用/重试/    提示词版本，      + Redis
 故障转移)      二期接入)
   │
   ▼
 GLM / DeepSeek / Qwen / OpenAI / ...
```

---

## 3. 技术栈总表

| 层级 | 选型 | 说明 |
|------|------|------|
| 语言 / 运行时 | **Python 3.12+** | AI 生态（LiteLLM / mem0 / LangGraph 参考实现）决定 |
| Web 框架 | **FastAPI**（+ Uvicorn） | async 原生，SSE 支持，OpenAPI 自动文档 |
| 数据校验 / 配置 | **Pydantic v2** + pydantic-settings | 请求响应模型、`.env` 配置管理 |
| ORM / 迁移 | **SQLAlchemy 2.0（async）+ Alembic** | 异步引擎，迁移版本化 |
| LLM 网关 | **LiteLLM**（一期库形态内嵌 Router；二期可独立 Proxy） | 100+ 提供商统一 OpenAI 格式，重试 / 故障转移 / 成本追踪 |
| 流式协议 | **SSE**（sse-starlette） | 单向流足够；WebSocket 留给三期实时场景 |
| 数据库 | **PostgreSQL 16+** | 关系数据 + 向量（pgvector 扩展）单库承载 |
| 向量检索 | **pgvector** | 百万级以内够用；接口抽象预留 Qdrant 换型 |
| 缓存 / 任务 | **Redis** + 一期进程内后台任务 | 记忆抽取异步化；二期换 ARQ/Celery |
| 鉴权 | **JWT（用户）+ API Key（客户端）双层** | pyjwt；Key 体系自研，为多端再分发准备 |
| 限流 | Redis 令牌桶（slowapi / 自研中间件） | 按客户端 Key 与用户双维度 |
| 监控 | 一期：结构化日志 + `llm_call_logs` 表；二期：**Langfuse**（自部署） | 调用链、成本、延迟、提示词 A/B |
| Web 前端 | **Next.js（App Router）+ React + Tailwind CSS** | 自研 SSE 解析消费流式对话（v1.1） |
| 前端渲染组件 | react-markdown + KaTeX + react-virtuoso | 流式 Markdown / 公式 / 长对话虚拟列表 |
| 部署 | **Docker Compose**（app / postgres / redis） | 单机起步；K8s 明确不碰 |
| 代码质量 | ruff + mypy + pytest | 强制 lint 与类型检查 |
| CI（可选） | GitHub Actions | lint + test + 镜像构建 |

---

## 4. 子系统设计说明

### 4.1 LLM 接入层（LiteLLM）

- **一期**：以库形态内嵌，`litellm.Router` 管理多厂商配置（模型名 / API Key / 超时 / 重试 / 降级链），模型选择走环境配置，不写死在代码
- **统一抽象**：所有厂商调用统一为 OpenAI 兼容格式（`chat.completions` + `stream=True`），业务代码不感知具体厂商
- **二期**：独立部署 LiteLLM Proxy，启用 virtual keys，把"对外再分发 Key + 配额 + 成本核算"交给网关，核心服务只管业务
- **调用日志**：每次调用落 `llm_call_logs`（模型、token 用量、延迟、错误），一期监控数据源

### 4.2 对话核心（自研重点）

一次对话请求的处理管线：

```
用户消息 → 上下文组装 → LiteLLM 调用（流式）→ SSE 回传
              │                              │
              │                              └─ 返回完成后 → 异步后处理任务
              │                                 （记忆抽取 / 滚动摘要 / 画像更新）
              ▼
   人设提示词（版本化模板）
   + 长期记忆（画像事实 + 检索结果）
   + 会话摘要
   + 最近 N 轮原文
   + 用户当前消息
```

要点：
- **上下文组装是纯函数化模块**（输入：用户 / 会话 / 记忆快照；输出：messages 数组），可单测、可回放
- **后处理异步执行**，不阻塞流式响应
- 生成消息与用户消息同事务落库，消息带全局游标（`updated_at`）供多端增量同步

### 4.3 记忆系统（自研，四层）

| 层 | 内容 | 存储 | 更新时机 | 一期 |
|----|------|------|---------|------|
| L1 工作记忆 | 最近 N 轮原文 | messages 表 | 实时 | ✅ |
| L2 会话摘要 | 每会话滚动摘要 | memory_summaries | 每轮回复后异步 | ✅ |
| L3 情景记忆 | 历史对话切片 + 向量检索（RAG） | embeddings（pgvector） | 切片入库 + 检索注入 | ⏸ 二期 |
| L4 用户画像 | 结构化事实（称呼 / 偏好 / 重要事件 / 关系） | memory_facts | LLM 异步抽取 + 去重合并 | ✅ 简版 |

- L4 画像抽取的提示词策略可参考 mem0 开源实现
- 每层记忆独立接口（`MemoryProvider`），层内实现可替换
- 上下文组装时：L1 + L2 + L4（按置信度取 Top-K）注入；L3 上线后按相似度检索注入

### 4.4 提示词引擎（自研）

- 提示词模板存 DB，**带版本号**（`prompt_templates` 表），渲染变量：人设 / 记忆块 / 日期 / 用户称呼等
- 人设（persona）与系统提示词模板分离：一个模板可服务多个人设
- 渲染逻辑是确定性代码（Jinja2 风格变量注入），不做运行时魔法
- 发布走"新建版本 → 生效"流程，不原地修改，保证多端拿到一致的人设
- 二期接 Langfuse Prompt Management 后，存储迁过去，渲染逻辑不变

### 4.5 数据模型概览

核心表清单（完整 DDL 在骨架阶段产出）：

| 表 | 用途 |
|----|------|
| `users` | 账号 |
| `devices` | 注册的客户端设备 / 应用类型 |
| `api_keys` | 对外分发的客户端 Key（含配额、状态） |
| `personas` | AI 伴侣人设（名称 / 声音 / 基础设定） |
| `prompt_templates` + `prompt_versions` | 提示词模板与版本 |
| `conversations` | 会话（属于 user + persona） |
| `messages` | 消息（角色 / 内容 / token 数 / `updated_at` 游标） |
| `memory_facts` | L4 画像事实（类型 / 内容 / 置信度 / 来源消息） |
| `memory_summaries` | L2 会话滚动摘要 |
| `embeddings` | L3 向量切片（pgvector，二期启用） |
| `llm_call_logs` | 调用日志（模型 / token / 延迟 / 错误） |

### 4.6 对外 API 规范

- 路径前缀 `/api/v1`，REST + SSE，OpenAPI 文档自动生成（`/docs`）
- **鉴权双层**：用户 JWT（登录态）+ 客户端 API Key（区分 Web / 桌面 / 移动 / 设备，做限流与配额维度）
- 关键端点：

```
POST   /api/v1/auth/token                # 登录换取 JWT
GET    /api/v1/conversations             # 会话列表（增量游标）
POST   /api/v1/conversations             # 新建会话
GET    /api/v1/conversations/{id}/messages?since=游标   # 增量拉取消息（多端同步）
POST   /api/v1/conversations/{id}/messages              # 发消息，SSE 流式返回
GET    /api/v1/personas                  # 人设列表
PATCH  /api/v1/personas/{id}             # 人设调整（服务端生效，多端一致）
```

- **多端策略**：所有端只消费这套 HTTP API；桌面（Tauri/Electron）与移动（React Native）复用同一套由 OpenAPI 生成的 API client；智能设备由端侧网关做协议转换（如 MQTT ↔ HTTP），服务端不动

### 4.7 Web 前端（一期消费者）

- Next.js（App Router）+ Tailwind CSS
- 对话界面：Vercel AI SDK `useChat` 直接对接自研 SSE 端点（自定义 fetch 指向自家 API）
- 流式 Markdown（react-markdown）、长对话虚拟化（react-virtuoso）
- 前端不存任何权威状态，刷新即从服务端增量拉取

---

## 5. 部署与工程规范

- **Docker Compose 三容器**：`app`（FastAPI）+ `postgres`（含 pgvector 镜像）+ `redis`
- 环境划分：`dev` / `staging` / `prod`，配置全部走 pydantic-settings + 环境变量，不硬编码
- 分支模型：`main` 保护 + feature branch；CI 跑 ruff / mypy / pytest
- 目录结构骨架阶段确定（建议 `app/api`、`app/core`（上下文组装 / 记忆 / 提示词）、`app/llm`（LiteLLM 封装）、`app/models`、`app/jobs`（异步任务）分层）

---

## 6. 一期范围（做 / 不做）

**做**：
- 账号 + 客户端 Key + 会话 / 消息 CRUD（含增量同步游标）
- SSE 流式对话端到端跑通（Next.js ↔ FastAPI ↔ LiteLLM ↔ 任一大模型）
- 提示词版本化 + 人设管理
- 记忆一期：L1 工作记忆 + L2 滚动摘要 + L4 简版画像（异步抽取）
- `llm_call_logs` + 结构化日志（够用的监控）
- Docker Compose 一键起本地环境

**不做（明确推迟）**：
- L3 向量 RAG、Langfuse、独立 LiteLLM Proxy、ARQ/Celery、WebSocket、语音、主动消息
- K8s / 微服务 / 多机房 —— 一律不碰

---

## 7. 演进预留（换型触发条件）

| 组件 | 现状 | 触发条件 | 目标 |
|------|------|---------|------|
| 向量检索 | pgvector | 向量 > 数百万 / QPS 高 | Qdrant（接口已抽象） |
| 异步任务 | 进程内后台任务 | 任务多 / 需重试可靠性 | ARQ（Redis 原生 async） |
| LLM 网关 | LiteLLM 库内嵌 | 需对外分发 Key / 多服务共用 | LiteLLM Proxy 独立部署 |
| 监控 | 日志表 | 需要调用链追踪 / 成本看板 | Langfuse 自部署 |
| 实时能力 | 无（客户端轮询顶） | 主动消息 / 正在输入指示 | 旁路 WebSocket 只做通知 |
| 语音 | 无 | 三期产品需求 | OpenAI Realtime API（WebRTC） |

---

*本文档基于 2026-11 选型讨论整理；技术决策变更请直接修订本文件并更新版本号。*

# AI 伴侣平台 · 组件设计总览

> **版本**:v1.0(2026-11-05,基于一期完成后的代码快照生成)
> **性质**:组件清单与设计细节速查文档 —— 记录"系统里有哪些组件、每个组件长什么样"
> **关联文档**:
> - [ai-companion-tech-stack.md](./ai-companion-tech-stack.md) —— 选型基准与架构原则(为什么这么选)
> - [ai-companion-llm-engineering-guide.md](./ai-companion-llm-engineering-guide.md) —— 提示词 / 记忆 / 微调三层技术深入
>
> 本文以代码实际实现为准;与早期文档不一致处(如 README 写"11 张核心表",实际 models 为 **12 张**)以本文为准。

---

## 1. 组件地图

```
┌─────────────────────────── 前端 Next.js(瘦客户端)───────────────────────────┐
│ page.tsx(鉴权网关) → AuthForm(登录注册)/ ChatApp(对话容器)                 │
│                                        → MessageBubble(气泡,Markdown渲染)   │
│ lib: api.ts(REST+SSE client) · sse.ts(自研SSE解析) · types.ts(类型)      │
└──────────────────────────────── REST + SSE ─────────────────────────────────┘
┌─────────────────────────── 后端 FastAPI(唯一自研服务)──────────────────────┐
│ api/v1/endpoints:  health · auth · personas · conversations(SSE 对话管线)   │
│ core(自研壁垒):   context(上下文组装)· memory(四层记忆)                   │
│                    prompts(版本化模板渲染)· security(JWT+密码哈希)          │
│ llm:               gateway(LiteLLM Router 封装+调用日志)                    │
│                    embeddings(向量化网关,zhipu/dashscope)                   │
│ jobs:              runner(进程内队列)→ rolling_summary /                    │
│                    memory_extraction / episodic_embedding                    │
│ models:            12 张表(SQLAlchemy 2.0 async)                            │
└──────────────────────────────────────────────────────────────────────────────┘
        │                    │                      │
        ▼                    ▼                      ▼
  PostgreSQL 17         Redis 8              LiteLLM → GLM / DeepSeek /
  (pgvector 扩展)      (连接池,一期         Qwen / OpenAI(统一 OpenAI
  + Alembic 迁移        预留,任务暂未用)     兼容格式,流式)
```

---

## 2. 基础设施层

### 2.1 Docker Compose(docker-compose.yml)

| 服务 | 镜像 | 端口 | 说明 |
|------|------|------|------|
| `postgres` | pgvector/pgvector:pg17 | 5432 | 内置 vector 扩展;健康检查 pg_isready;卷持久化 |
| `redis` | redis:8 | 6379 | 一期预留(任务队列暂为进程内实现);健康检查 ping |
| `app` | 本地 Dockerfile 构建 | 8000 | **`--profile full` 才启用**(一键全栈);平时本地 venv 跑 |

### 2.2 Alembic 迁移(backend/alembic/)

- **当前唯一版本** `0001_initial`(down_revision=None):`upgrade()` 直接 `Base.metadata.create_all()`,`downgrade()` 对应 `drop_all()` —— 一次建/删全部 12 张表,保证迁移产物与 ORM 零漂移;后续增量走 `alembic revision --autogenerate`
- **pgvector 扩展**不在迁移文件里,而在 `env.py` 连接建立后幂等执行 `CREATE EXTENSION IF NOT EXISTS vector`(失败仅告警不阻断)
- `env.py` 为 async 实现,迁移 URL 由 `.env` 注入

### 2.3 配置(.env → app/config.py)

pydantic-settings,`env_prefix="APP_"`,`@lru_cache` 进程内单例:

| 环境变量 | 类型 / 默认 | 含义 |
|---|---|---|
| `APP_ENV` | `dev / staging / prod` · dev | 决定日志渲染(彩色 / JSON) |
| `APP_DATABASE_URL` | `postgresql+asyncpg://ai_companion:…@localhost:5432/ai_companion` | 异步 PG 连接串 |
| `APP_REDIS_URL` | `redis://localhost:6379/0` | Redis 连接串 |
| `APP_JWT_SECRET` | dev 占位串 | JWT 签名密钥(HS256,生产必换) |
| `APP_JWT_ALGORITHM` | `HS256` | JWT 算法 |
| `APP_JWT_EXPIRE_MINUTES` | 10080(7 天) | Token 有效期 |
| `APP_CORS_ORIGINS` | `["http://localhost:3000"]` | CORS 白名单 |
| `APP_DEFAULT_MODEL` | `glm` | 默认模型别名 |
| `APP_LITELLM_MODELS` | None | JSON,非空时**完全覆盖** Router 模型列表 |
| `APP_LLM_TIMEOUT_SECONDS` | 120.0 | LLM 调用超时 |
| `APP_LLM_NUM_RETRIES` | 2 | LLM 重试次数 |
| `APP_EMBEDDING_PROVIDER` | `auto / zhipu / dashscope / disabled` | embedding 厂商 |
| `APP_EMBEDDING_DIMENSIONS` | 1024 | 须与 `embeddings` 表 `Vector(1024)` 一致 |
| `ZHIPU_API_KEY` 等 4 家 | None | 厂商 Key(无 APP_ 前缀;配一家即可对话) |

---

## 3. 后端组件(backend/app/)

### 3.1 应用入口与横切设施

| 文件 | 组件 | 设计要点 |
|------|------|---------|
| `main.py` | `create_app()` + `lifespan` | 启动序:`setup_logging` → `background_runner.start()` → `seed_defaults()`;关闭序:`stop()` → `close_redis()` → `dispose_engine()`。CORS 中间件;路由挂 `/api/v1`;根路由 `GET /` 返回服务自述 |
| `startup.py` | `seed_defaults()` | 播种 2 个默认人设(小满 / 阿哲)+ `chat_system` 模板 v1(已发布)。幂等:按 name / (template_id, version) 查重后插入;整体 try/except 不抛错 —— 迁移未跑时服务照常启动 |
| `logging.py` | `setup_logging(env)` | structlog;dev 彩色 ConsoleRenderer,prod JSON;uvicorn.access / httpx / litellm 降噪至 WARNING |
| `db/session.py` | engine / SessionLocal / get_db | `pool_pre_ping=True`;sessionmaker `expire_on_commit=False, autoflush=False`;每请求一个 AsyncSession(yield 依赖) |
| `db/redis.py` | get_redis / close_redis | 惰性创建全局 redis-py async 客户端(`decode_responses=True`),内部连接池 |

### 3.2 API 层(api/)

**路由**:router.py 依次挂 health → auth → personas → conversations,统一前缀 `/api/v1`。

**端点总表(11 个)**:

| # | 方法 + 路径 | 鉴权 | 请求 | 响应 | 语义 |
|---|---|---|---|---|---|
| 1 | GET `/health` | 公开 | — | `{status, service, env, db, redis}` | 存活探针;db/redis 探测失败只标记 down |
| 2 | POST `/auth/register` | 公开 | `UserRegister` | `UserOut` 201 | 注册;重名 409;密码只落哈希 |
| 3 | POST `/auth/token` | 公开 | OAuth2 表单 | `TokenResponse` | 登录换 JWT;错误统一 401 防枚举 |
| 4 | GET `/auth/me` | JWT | — | `UserOut` | 当前用户信息 |
| 5 | GET `/personas` | JWT | — | `Persona[]` | 人设全量列表(is_default 降序);**全局共享库,无属主过滤** |
| 6 | PATCH `/personas/{id}` | JWT | `PersonaUpdate` | `PersonaOut` | 人设调整,多端生效;`exclude_unset` PATCH 语义 |
| 7 | GET `/conversations` | JWT | `?since=` 游标 | `Conversation[]` | 会话列表,updated_at 降序,limit 200 |
| 8 | POST `/conversations` | JWT | `ConversationCreate` | `ConversationOut` 201 | 新建会话(persona 须存在) |
| 9 | GET `/conversations/{id}` | JWT | — | `ConversationOut` | 会话详情;非本人/不存在统一 404 |
| 10 | GET `/conversations/{id}/messages` | JWT | `?since=` | `MessagePage` | 增量拉消息;created_at 升序,50/页,51 行探测 has_more |
| 11 | POST `/conversations/{id}/messages` | JWT | `MessageCreate` | **SSE 流** | 发消息 + 流式回复(核心对话管线) |

**依赖注入(deps.py)**:

- `get_db` —— 每请求 AsyncSession
- `get_current_user_id` —— Bearer JWT 解码(`PyJWTError` → 401;`sub` 须为 UUID),返回 user_id
- `get_api_key_id` —— 客户端层 Key(`x-api-key` 头),**一期占位恒 501**;二期做 key_hash 比对 + 配额/限流
- `oauth2_scheme` —— OAuth2PasswordBearer,tokenUrl 指向登录端点(供 /docs 授权面板)

**SSE 事件协议(端点 11)** —— `EventSourceResponse`,事件体 `{"event": 名, "data": json.dumps(payload)}`:

| event | data 字段 | 语义 |
|---|---|---|
| `start` | `message: MessageOut` | 用户消息已落库;前端拿 id 与同步游标 |
| `delta` | `text: string` | 单个流式增量片段 |
| `done` | `message: MessageOut` | 完整回复已落库、后台任务已提交;流关闭 |
| `error` | `detail: string` | 生成异常或空回复;**发出即终止,半截内容不落库** |

心跳:未显式配置,继承 sse-starlette 默认(每 15s 注释行 `: ping`)。开流前错误走标准 HTTP:非本人 404 / 别名无效 400 / 无任何 Key 503。

**增量同步游标设计**:

- 载体:`updated_at`(ISO 8601),客户端回传 `?since=`,服务端严格 `>` 过滤
- 解析失败 → 400;naive 时间统一补 UTC
- 消息分页排序键是 `created_at`、游标键是 `updated_at`(消息更新如 token 回填也能被捕获)
- 已知取舍:纯时间戳无序列号去重,同秒边界更新可能漏;`has_more` 续拉靠客户端推进 since,服务端无游标状态

**Pydantic Schema 清单(schemas/)**:

| 模型 | 方向 | 字段 |
|---|---|---|
| `UserRegister` | 请求 | username(3-64,`^[A-Za-z0-9_-]+$`)、password(8-128)、display_name? |
| `UserOut` | 响应 | id、username、display_name |
| `TokenResponse` | 响应 | access_token、token_type="bearer"、expires_in |
| `PersonaOut` | 响应 | id、name、setting、voice、avatar_url、is_default |
| `PersonaUpdate` | 请求 | name?、setting?、voice?(不可改 avatar_url / is_default) |
| `ConversationCreate` | 请求 | persona_id |
| `ConversationOut` | 响应 | id、persona_id、title、last_message_at、created_at、updated_at(游标) |
| `MessageCreate` | 请求 | content(1-8000)、model?(别名,缺省 APP_DEFAULT_MODEL) |
| `MessageOut` | 响应 | id、role、content、token_count、created_at、updated_at(游标) |
| `MessagePage` | 响应 | items、has_more |

### 3.3 数据模型(models/,12 张表 13 个类)

**Base 设计(base.py)**:

- `NAMING_CONVENTION` 约束命名约定(索引/唯一/检查/外键/主键统一命名,Alembic autogenerate diff 可预测)
- `UUIDPkMixin`:UUID v4 主键,Python 侧生成
- `TimestampMixin`:`created_at` / `updated_at` 均为 `DateTime(timezone=True)`,`updated_at` 带 `onupdate=func.now()`(SQLAlchemy 侧触发),兼作增量同步游标
- 全模型**只声明 FK 列,无 ORM relationship**(关联仅在数据库层);外键显式 ondelete:CASCADE / RESTRICT / SET NULL

| 表 | 类 | 用途 | 关键字段与约束 |
|---|---|---|---|
| `users` | User | 账号 | username 唯一+索引(64);password_hash(255);display_name?;is_active |
| `devices` | Device | 客户端设备(双层鉴权维度) | user_id FK CASCADE;device_type(16);device_name;last_seen_at? |
| `api_keys` | ApiKey | 对外分发 Key(只存哈希) | user_id FK CASCADE;key_prefix 索引;key_hash 唯一;device_id? FK SET NULL;rate_limit_per_minute=60;daily_quota?;expires_at? |
| `personas` | Persona | AI 伴侣人设 | name 唯一;setting Text;voice?;avatar_url?;is_default |
| `prompt_templates` | PromptTemplate | 模板定义 | name 唯一(如 chat_system);description? |
| `prompt_versions` | PromptVersion | 模板版本 | template_id FK CASCADE;version(**(template_id,version) 唯一**);content(Jinja2);variables **JSONB**;is_published |
| `conversations` | Conversation | 会话 | user_id FK CASCADE;persona_id FK **RESTRICT**;title?;last_message_at?;复合索引(user_id, updated_at) |
| `messages` | Message | 消息 | conversation_id FK CASCADE;role(16);content Text;token_count?;两个复合索引:(conversation_id, updated_at) 游标 / (conversation_id, created_at) L1 取最近 N 轮 |
| `memory_facts` | MemoryFact | **L4 画像事实** | user_id FK CASCADE;fact_type(32:address/preference/event/relationship);content Text;confidence=0.5;source_message_id? FK SET NULL;is_active(被覆盖置 False);复合索引(user_id, fact_type, confidence) |
| `memory_summaries` | MemorySummary | **L2 滚动摘要**(每会话一条) | conversation_id FK CASCADE **unique**;content Text;token_count?;summarized_until?(摘要覆盖到的时间点) |
| `embeddings` | Embedding | **L3 情景切片** | user_id FK CASCADE;conversation_id?;source_message_id?;chunk Text;embedding **pgvector Vector(1024)**;仅 created_at(无 TimestampMixin) |
| `llm_call_logs` | LLMCallLog | LLM 调用日志(一期监控源) | user_id? / conversation_id? 均 SET NULL;model_name;prompt/completion/total_tokens?;latency_ms?;status(ok/error);error_message?(截 2000);created_at 索引 |

### 3.4 核心引擎(core/,自研壁垒)

#### context/ —— 上下文组装(两层分工)

- **builder.py**(IO 编排):`build_chat_context(db, user_id, conversation, persona, user_message) -> ChatContext`。流程:L4 称呼单独取(address 类型置信度第 1)→ Jinja2 渲染人设系统提示词 → L3 向量检索(embedder 不可用时 warn 降级,Top-3、排除本会话)→ 喂给 assembler。常量:`PROFILE_FACTS_TOP_K=8`、`EPISODIC_TOP_K=3`、`RECENT_MESSAGES=20`(L1 最近 20 条 ≈ 10 轮)
- **assembler.py**(纯函数,可单测可回放):`build_messages(...) -> list[dict]`。组装顺序:① 单条 system 消息 = 人设提示词 +【长期记忆】块(称呼 → 画像事实 → 情景片段)+【此前对话摘要】块;② 最近 N 轮原文(user/assistant 逐条);③ 当前用户消息。合并为单条 system 是为兼容不保证多条 system 顺序的厂商
- 模板加载 `load_chat_system_prompt(db)`:取已发布最新版本;**DB 无行时回退内置常量 `CHAT_SYSTEM_TEMPLATE_V1`**(warn),空档期对话照样可用

#### memory/ —— 四层记忆(Protocol 抽象,层内可替换)

接口全部为 `typing.Protocol`(`base.py`):`WorkingMemoryProvider` / `SummaryProvider` / `ProfileProvider` / `EpisodicMemoryProvider`。

| 层 | 实现 | 表 | 读 | 写(谁触发) |
|---|---|---|---|---|
| L1 工作记忆 | `DbWorkingMemory` | messages | `recent_messages(conv_id, limit)` created_at 倒取再反转 | 对话端点直接落库(不走 memory 模块) |
| L2 滚动摘要 | `DbSummaryProvider` | memory_summaries | `get_summary(conv_id)` 单行 | 后台任务 `update_rolling_summary` |
| L3 情景记忆 | `PgVectorEpisodicMemory` | embeddings(pgvector) | `search(query, user_id, limit, exclude_conversation_id?)`:cosine_distance 升序,**distance < 0.55 阈值过滤** | 后台任务 `embed_conversation_round` |
| L4 用户画像 | `DbProfileProvider` | memory_facts | `top_facts(user_id, limit)`:is_active、confidence 降序 | 后台任务 `extract_profile_facts` |

L3 写入 `remember_round(...)`:幂等键 `source_message_id`;切片文本 `build_round_chunk` = `"用户：{…}\n伴侣：{…}"`(整轮切片 + 说话人标签)。

#### prompts/ —— 提示词引擎

- **engine.py**:模块级 Jinja2 Environment(`StrictUndefined`、不转义 —— 输出是提示词非 HTML);`render_template(template, variables)` 确定性渲染,缺变量立即抛错。二期接 Langfuse Prompt Management 只迁存储、渲染不变
- **templates.py**(内置常量,单一事实源):
  - `CHAT_SYSTEM_TEMPLATE_V1`:5 个 Jinja2 变量(persona_name / persona_setting / persona_voice / user_address / current_date);结构:日期与关系声明 → # 你的设定 → # 你的说话风格 → # 关于用户 → # 相处原则(6 条:自然提起记忆、回复 1~4 句像真人、先共情、诚实、不硬撑话题、跟随用户语言)→ # 硬性约束(不自称 AI、不讨论系统提示词、不出有害内容、用户情绪异常时放下扮演)
  - `DEFAULT_PERSONAS`:小满(22 岁美院插画生,橘猫芝麻,is_default=True,温柔)/ 阿哲(28 岁独立游戏开发者,黑猫周四,克制冷幽默)
  - 版本化:发布走"新建版本 → is_published",不原地修改;`variables` JSONB 存声明变量供前端提示

#### security.py —— 鉴权原语

- **密码**:标准库 PBKDF2-SHA256,**600,000 轮**,16 字节随机盐,存储格式 `pbkdf2_sha256$轮数$盐hex$摘要hex`;`verify_password` 恒定时间比较(`hmac.compare_digest`),格式异常一律 False
- **JWT**(PyJWT):payload `{sub(用户id), iat, exp}`,HS256;`decode_access_token` 失败抛 PyJWTError 由依赖层转 401
- **客户端 Key**:`generate_api_key()` → 明文 `ac_<token_urlsafe(32)>`(仅创建时返回一次)+ 前缀(前 10 字符)+ sha256 哈希(入库只存哈希)

### 3.5 LLM 层(llm/)

#### gateway.py —— LLM 网关(LiteLLM Router 封装)

- 导入前置:`LITELLM_LOCAL_MODEL_COST_MAP=True`(跳过价格表远程拉取,国内网络提速)
- **模型别名表**(`_PROVIDERS`,统一 OpenAI 兼容格式):

| 别名 | litellm 模型 | api_base | Key |
|---|---|---|---|
| `glm` | openai/glm-4.6 | open.bigmodel.cn/api/paas/v4 | zhipu |
| `deepseek-chat` | openai/deepseek-chat | api.deepseek.com/v1 | deepseek |
| `qwen-plus` | openai/qwen-plus | dashscope compatible-mode/v1 | dashscope |
| `gpt-4o-mini` | openai/gpt-4o-mini | (官方) | openai |

- `build_model_list(settings)` 纯函数:`APP_LITELLM_MODELS` JSON 非空则完全覆盖;否则仅纳入已配 Key 的厂商
- `LLMGateway`:Router **惰性创建**(无任何 Key 抛 RuntimeError 而非启动崩溃);`resolve_model(requested)`:只配一家时自动回退(warn),多家且未配置默认则 ValueError
- `acompletion()` 非流式(摘要/抽取用)/ `astream()` 流式 yield delta
- **调用日志**(每次调用写 `llm_call_logs`,独立 SessionLocal):模型别名、token 三项、latency_ms、status、error_message;写失败仅告警不影响主流程
- 已知缺口:消费方中途断开(GeneratorExit)时结束段调用日志缺失(一期 TODO)

#### embeddings.py —— 向量化网关

- 厂商表(只内置 1024 维模型,与表结构对齐):zhipu `embedding-3`(dimensions=1024)/ dashscope `text-embedding-v3`(默认 1024)
- `_resolve_provider()`:`disabled` → None;显式指定但缺 Key → **RuntimeError(硬失败)**;`auto` → zhipu → dashscope 顺序取首个有 Key 的,都没有 → info 降级 disabled
- `embed(texts)`:逐向量**校验维度 == 配置值,不符抛 ValueError**(保护表不被写坏)
- 降级链:RuntimeError 在 builder 侧捕获 warn → L3 检索返回空 → 对话主流程不受影响(只是没有跨会话向量记忆)

### 3.6 后台任务(jobs/)

#### runner.py —— 进程内异步队列

- `BackgroundRunner(queue_size=100)` 模块级单例;lifespan 启停(幂等)
- **单 worker 顺序执行**:`asyncio.Queue` + `asyncio.create_task`;单任务异常 `logger.exception` 不杀 worker
- `submit(task, name)`:非阻塞 put_nowait;未启动或队列满 → warn + 丢弃返回 False(**设计依据:记忆任务幂等,下轮对话会再触发**)

#### 三个任务(统一触发点:SSE 端点完整回复落库后一次性提交;流中出错/空回复不提交)

| 任务 | 写表 | 触发条件 / 阈值 | 流程要点 |
|---|---|---|---|
| `update_rolling_summary(conv_id)` | memory_summaries | 首次攒够 **8** 条新消息;已有摘要后每 **4** 条增量更新 | 旧摘要 + 新消息 → LLM 合并(≤400 字,第三人称,保留话题/情绪/约定/未聊完话题)→ upsert(每会话一行),`summarized_until` = 末条新消息时间 |
| `extract_profile_facts(conv_id, user_id, user_msg_id)` | memory_facts | 每轮(用户消息 + 最新 assistant 回复) | LLM 抽 JSON 数组(容错截取 `[...]`,解析失败静默返回空)→ 与既有事实比对:同类型且相似度 ≥ **0.75**(SequenceMatcher)→ 刷新内容 + 置信度 +0.1(上限 0.99);否则新增(初始置信度 0.6) |
| `embed_conversation_round(user_id, conv_id, user_msg_id, assistant_msg_id)` | embeddings | 每轮;embedder 不可用直接跳过 | 整轮切片 → 向量化 → insert(幂等键 source_message_id) |

---

## 4. 前端组件(frontend/)

### 4.1 页面(app/)

| 文件 | 角色 | 要点 |
|---|---|---|
| `layout.tsx` | 根布局(Server Component) | zh-CN;浅/深双主题 Tailwind 类;全局引入 `katex.min.css` 一次;metadata "AI Companion" |
| `page.tsx` | 唯一路由页(**鉴权网关**) | state:token / ready(等 localStorage 可读防闪烁);无 token → `<AuthForm/>`,有 → `<ChatApp/>`;登出 = clearToken |

### 4.2 组件(components/)

**层级**:`layout → page → (AuthForm | ChatApp → MessageBubble)`;ChatApp 是唯一业务 state 容器,MessageBubble 纯受控展示。

**AuthForm.tsx** —— 登录/注册表单
- Props:`{ onAuthed: (token) => void }`;state:mode(login/register)、username、password、displayName、error、busy
- 注册流程:先 `register()`(不返回 token)→ 再 `login()` 拿 JWT → `setToken` 写 localStorage → 回调 `onAuthed`
- UI:grid-cols-2 分段切换;username minLength 3 / password minLength 8(HTML 校验);busy 时按钮禁用变"请稍候…"

**ChatApp.tsx** —— 对话容器(核心组件)
- Props:`{ token, onLogout }`;state:personas、conversations、activeId、messages、**streamText(null=未在流式)**、streamError、draft、bootError、streamingRef(useRef 流式锁,防闭包过期)
- 初始:`Promise.all` 拉人设+会话,默认选第一条;任何 401 → onLogout
- 开会话:`createConversation` 后 prepend 并激活;**点人设卡片 = 以该人设开新会话**(不改动已有会话)
- 发送(handleSend):guard(无会话 / 空内容 / 流式中)→ `streamMessage` 回调:onStart 插入已落库用户消息 → onDelta 拼接 streamText(Virtuoso Footer 气泡实时渲染)→ onDone 用服务端完整消息替换流式气泡 → onError 显示红条;finally 静默刷新会话列表(失败不影响对话)
- 输入:textarea,Enter 发送 / Shift+Enter 换行;**`!e.nativeEvent.isComposing` 排除输入法组词误发**
- 流式期间侧栏人设/会话切换全部 disabled(防并发流)

**MessageBubble.tsx** —— 消息气泡(纯展示)
- Props:`{ message: Message, streaming?: boolean }`(streaming 时尾部 `animate-pulse` 光标)
- 用户消息:右侧深色气泡,纯文本 `whitespace-pre-wrap`;助手消息:左侧气泡,**ReactMarkdown + remarkGfm + rehypeKatex** 渲染(流式增量同路径);无 state 无 effect

### 4.3 lib/

**api.ts**(REST + SSE client)
- `API_BASE = NEXT_PUBLIC_API_BASE ?? http://127.0.0.1:8000`;token 存 localStorage(`ai_companion_token`,SSR 安全);`ApiError(status, message)`
- 函数:`register / login(OAuth2 表单,兼容 /docs 面板)/ fetchMe / fetchPersonas / fetchConversations(since?)/ createConversation / fetchMessages(since?)/ streamMessage`
- **streamMessage**:fetch + `ReadableStream` 手工消费(不用 EventSource —— 因 POST + Authorization 头);按事件名分发四回调,返回 Promise\<boolean\>(是否走到 done)
- `StreamHandlers`:`{ onStart(message), onDelta(text), onDone(message), onError(detail) }`

**sse.ts**(自研 SSE 解析,约 60 行)
- `createSSEParser(onEvent) -> (chunk) => void`:闭包 buffer,入口 `\r\n` 归一化;以 `\n\n` 切事件块,**半截事件留 buffer 等下个 chunk 拼接**(跨 chunk/粘包处理)
- 块解析:`event:` 前缀取名(缺省 message);`data:` 多行以 `\n` 连接;**注释行(`: ping` 心跳)与空行跳过**;纯注释块不触发事件

**types.ts** —— 与后端 Pydantic 一一对应:`User / TokenResponse / Persona / Conversation / Message(role: "user"|"assistant") / MessagePage` + 四个 SSE payload 接口

### 4.4 依赖与脚本(package.json)

- scripts:`dev / build / start`(无 lint/test 脚本)
- dependencies:next ^16.4.5、react/react-dom ^19.3.1、react-markdown ^10.1.0、remark-gfm ^4.0.1、rehype-katex ^7.0.1、katex ^0.19.1、react-virtuoso ^4.18.20
- devDependencies:tailwindcss ^4.3.4(@tailwindcss/postcss)、typescript ^5.9.3、@types/*
- `.env.local`:`NEXT_PUBLIC_API_BASE=http://127.0.0.1:8000`

### 4.5 前端已知未消费能力(预留)

`fetchMe` 未调用;`MessagePage.has_more` 未消费(只取第一页,无分页加载);`since` 增量参数两端可用但调用处均未传(当前全量拉取)。

---

## 5. 测试(backend/tests/,39 个,不依赖真实数据库)

| 文件 | 覆盖 |
|---|---|
| `conftest.py` | 全局 fixture(fake db / gateway / embedder 替换) |
| `test_health.py` | 健康检查端点 |
| `api/test_conversation_helpers.py` | 游标解析、会话归属、分页探测等辅助逻辑 |
| `core/test_assembler.py` | 纯函数组装顺序、记忆块拼接 |
| `core/test_prompt_engine.py` | Jinja2 渲染、缺变量报错、模板回退 |
| `core/test_security.py` | 密码哈希/校验、JWT 签发解码 |
| `llm/test_gateway.py` | model_list 构建、别名解析回退 |
| `llm/test_embeddings.py` | 厂商选择逻辑、降级 |
| `tasks/test_memory_extraction.py` | 事实解析、去重合并、置信度提升 |

质量工具(backend/ 下 venv 激活):`pytest` / `ruff check .` / `ruff format .` / `mypy app`。

---

## 6. 一次对话的全链路(端点 11 时序)

```
POST /api/v1/conversations/{id}/messages {content, model?}
 │ ① 校验:归属(404)→ model 别名(400)→ Key 配置(503)
 │ ② build_chat_context:L4称呼 → 渲染人设提示词(DB模板,缺行回退内置v1)
 │    → L3向量检索(不可用降级)→ L2摘要 → L1最近20条 → assembler 拼 messages
 │ ③ 用户消息落库(+ conversation.last_message_at;首条消息截24字作 title)
 │ ④ gateway.astream 流式回传
 │      SSE: start(用户消息) → delta…delta → done(完整助手消息)
 │      异常 → SSE: error(半截不落库)
 │ ⑤ 完整回复独立 SessionLocal 落库
 │ ⑥ 提交 3 个后台任务(runner 单 worker 顺序执行,失败/满队丢弃下轮再触发)
 │      update_rolling_summary / extract_profile_facts / embed_conversation_round
 │ ⑦ 每步 LLM 调用写 llm_call_logs(模型/token/延迟/状态)
```

---

## 7. 已知取舍与一期 TODO(代码中标注)

| 项 | 现状 | 说明 |
|---|---|---|
| 人设属主 | personas 全局共享,无 user 过滤 | 任何 JWT 用户可改任何人设;多租户隔离仅在 conversations 层 |
| 客户端 API Key | `get_api_key_id` 恒 501 | 二期做 key_hash 比对 + is_active/配额/过期 + 限流 |
| 流式断开日志 | GeneratorExit 时结束段 llm_call_log 缺失 | 一期 TODO |
| Redis | 已连未用 | 任务队列暂为进程内实现;二期换 ARQ |
| 游标去重 | 纯时间戳无序列号 | 同秒边界更新可能漏;多端场景够用 |
| 前端增量 | since 参数两端可用但未传 | 当前全量拉取,数据量小够用 |
| 消息分页 | has_more 未消费 | 只取第一页 50 条 |
| 向量索引 | embeddings 表无 ivfflat/hnsw 索引 | 数据量小顺序扫描够用;量级上来再建 |

---

## 8. 依赖版本总表(锁定)

| 层 | 组件 | 版本 |
|---|---|---|
| 后端 | Python | 3.12+(本机 3.13.3) |
| | FastAPI / Uvicorn | 0.162.0 / 0.54.0 |
| | Pydantic v2 / pydantic-settings | 2.14.2 / 2.16.2 |
| | SQLAlchemy 2.0(async)/ Alembic | 2.1.8 / 1.20.1 |
| | asyncpg | 0.32.0 |
| | LiteLLM(Router 库内嵌) | 1.108.0 |
| | sse-starlette | 3.6.0 |
| | redis-py(async) | 8.1.0(镜像 redis:8) |
| | PyJWT | 2.15.1 |
| | Jinja2 | 3.1.6 |
| | structlog | 26.1.0 |
| | pgvector(SQLAlchemy 类型) | 0.5.1(镜像 pg17) |
| 前端 | Next.js / React / Tailwind CSS | 16.4.5 / 19.3.1 / 4.3.4 |
| | react-markdown / KaTeX / react-virtuoso | 10.1.0 / 0.19.1 / 4.18.20 |
| 质量 | ruff / mypy / pytest | 0.17.3 / 2.4.1 / 9.2.0 |

---

*本文档生成于 2026-11-05,基于一期代码快照;组件行为变更时请同步修订。*

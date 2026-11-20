# 桌面客户端 + 零一主动呼唤 实施方案

> 状态:**已实施并验证**(2026-11-17;后端 61 单测全绿、ruff/mypy 全绿,trigger/自动发呼/回复转正常/过期清扫均实测通过,桌面端 dev 启动验证通过)
> 日期:2026-11-17
> 关联文档:[ai-companion-tech-stack.md](./ai-companion-tech-stack.md) · [ai-companion-components.md](./ai-companion-components.md) · [ai-companion-memory-import-guide.md](./ai-companion-memory-import-guide.md)

## 0. 背景与目标

当前 AI 伴侣只有 Web 端(Next.js,`frontend/`)。后端 API 天生为多端设计:

- JWT 鉴权(`POST /api/v1/auth/token`,7 天有效期)
- `since` 游标增量同步(`GET /conversations?since=` / `GET /conversations/{id}/messages?since=`)
- `devices` 表已预留 `desktop` 设备类型,`api_keys` 表已建(客户端层鉴权暂为 501 占位,本期沿用 JWT)

本方案新增两块能力:

| # | 能力 | 说明 |
|---|------|------|
| A | **桌面客户端** | Electron + React,目录 `desktop/`,复用 Web 端组件与 API/SSE 层,体验与 Web 一致,额外提供系统托盘 + 桌面通知 |
| B | **零一主动呼唤** | 后端定时任务在设定时间窗以零一的人设主动生成一条消息,写入一个专用新会话;服务端只写一次,所有终端(Web + 桌面)通过轮询同步到**同一条**呼唤;用户回复则转为正常会话继续聊;**24 小时无回复则删除该会话、仅保留呼唤记录** |

已确认的选型决策:

- 桌面端技术栈:**Electron + React**(复用 Web 端现成组件,无新增工具链;Tauri 需 Rust、pywebview 桌面能力薄,均不选)
- 主动呼唤感知范围:**桌面端 + Web 端都实时感知**(两端都加 30 秒轮询 + 通知)

---

## 1. Part B:后端主动呼唤(核心)

### 1.1 数据模型 — 新表 `proactive_invitations`

新文件 `backend/app/models/proactive.py`(注册进 `models/__init__.py`),复用现有 `UUIDPkMixin + TimestampMixin`(`app/models/base.py`):

| 字段 | 类型 | 说明 |
|------|------|------|
| id | UUID PK | 复用 Mixin |
| user_id | UUID FK → users (CASCADE) | |
| persona_id | UUID FK → personas (RESTRICT) | |
| conversation_id | UUID FK → conversations,**ON DELETE SET NULL** | 过期删会话后记录仍在 |
| window_key | String,**unique(user_id, window_key)** | 如 `2026-11-17:weekday_tea`,天然幂等:重启/多 tick 不重发 |
| window | String(32) | 窗口类型:`weekday_lunch` 等 |
| content | Text | 呼唤消息原文——"只保留的记录"就是它 |
| status | String(16) | `pending` / `responded` / `expired` |
| sent_at | DateTime(tz) | 发出时间 |
| responded_at | DateTime(tz),可空 | 用户首次回复时间 |
| expires_at | DateTime(tz) | = sent_at + EXPIRE_HOURS(默认 24h) |
| created_at / updated_at | | 复用 Mixin |

新增 Alembic 迁移 `backend/alembic/versions/0002_proactive_invitations.py`(按现有 `0001_initial.py` 风格)。

> 消息本体复用现有 `messages` 表、`role="assistant"`——**前端 `MessageRole` 类型无需扩展**,`MessageBubble` 无需改动。

### 1.2 配置 — `backend/app/config.py` + 根目录 `.env.example`

```ini
# ── 主动呼唤(零一 proactive)──
APP_PROACTIVE_ENABLED=true
APP_PROACTIVE_TIMEZONE=Asia/Shanghai     # zoneinfo(stdlib),无新依赖
APP_PROACTIVE_MAX_PER_DAY=2              # 每用户每日呼唤上限
APP_PROACTIVE_EXPIRE_HOURS=24            # float;联调测试可设 0.02(≈72 秒)
# APP_PROACTIVE_WINDOWS=                 # JSON,可完全覆盖默认时间窗
```

同时 `cors_origins` 默认值追加两项(桌面端跨域):

- `http://localhost:5173` — Electron dev(Vite dev server)
- `app://ai-companion` — Electron 打包后自定义协议(见 §2.3)

**默认时间窗**(贴合零一人设——27 岁咖啡师、与用户是青梅竹马的女朋友;具体内容按性格自由发挥):

| window | 时段 | 场景基调 |
|--------|------|----------|
| `weekday_lunch` | 周一~五 12:00–13:20 | 午间问候,提醒吃饭休息 |
| `weekday_tea` | 周一~五 15:00–16:30 | 下午茶时间(咖啡师本行) |
| `weekday_evening` | 周一~五 19:00–21:00 | 下班后的关心 |
| `weekend_morning` | 周六日 09:30–11:00 | 周末早安 |
| `night_care` | 每天 22:00–23:00 | 催你早点睡 |

窗口 JSON 结构:`[{"window": "weekday_tea", "days": [1,2,3,4,5], "start": "15:00", "end": "16:30", "scene": "下午茶时间…"}, …]`(days 用 ISO 星期,1=周一;scene 是喂给 LLM 的场景基调)。

### 1.3 调度器 — 新文件 `backend/app/jobs/scheduler.py`

**不引 APScheduler**,按现有 `BackgroundRunner`(`app/jobs/runner.py`)同款风格自写 asyncio 循环任务(60 秒 tick),挂入 `app/main.py::lifespan`,与 background_runner 同处启停:

```
lifespan:
  setup_logging → background_runner.start() → proactive_scheduler.start() → seed_defaults()
  finally: proactive_scheduler.stop() → background_runner.stop() → close_redis → dispose_engine
```

每个 tick 做两件事(`APP_PROACTIVE_ENABLED=false` 时整个循环不启动):

**① 发呼(dispatch)**

1. 用 `zoneinfo` 取当前本地时间,找出命中的窗口(可能为空)
2. 遍历活跃用户(`users.is_active`),逐个判断,任一不满足即跳过:
   - 今日(本地日期)已发出的呼唤数 < `MAX_PER_DAY`
   - 当前没有 `pending` 状态的呼唤(一次只挂一个未回应的)
   - `(user_id, window_key)` 不存在(unique 约束兜底,IntegrityError 直接吞掉)
3. **触发时刻打散**:`fire_at = window_start + hash(user_id, window_key) % jitter_minutes`,其中 `jitter = min(30, 窗口时长一半)`;`now >= fire_at` 才真正发。确定性哈希 → 重启不漂移、不重发,也避免所有用户在窗口开始那一秒同时收到
4. 命中则执行 §1.4 的生成流程;单用户失败只记 structlog 日志,不中断循环

**② 过期清扫(expire sweep)**

- 查 `status=pending AND expires_at < now` 的 invitation:
  1. 标记 `expired`
  2. 调 `purge_conversation_memory`(`app/core/memory/archive.py`,与 DELETE 端点同款)清理由它产生的记忆
  3. 删除 conversation(消息/滚动摘要/向量切片随外键级联删除)
  4. invitation 的 `conversation_id` 因 SET NULL 置空,**记录(content)保留**

> 单实例部署下无需 Redis 锁;unique(user_id, window_key) 已保证重启/重复 tick 幂等。

### 1.4 呼唤内容生成 — 新文件 `backend/app/jobs/tasks/proactive.py`

完整复用现有对话管线,**不改 `build_chat_context` / `assembler`**:

1. 新建 `Conversation(user_id, persona_id=默认人设)`,title 暂空
2. 组装**场景指令**(合成文本,不落库),作为 `user_message` 传入:

   ```python
   build_chat_context(db, user_id=…, conversation=…, persona=…,
                      user_message=场景指令)
   ```

   场景指令示例:

   > 现在是周一下午三点半,下午茶时间。你主动给飞哥哥发一条消息:可以分享店里的事、问候他、或提醒他照顾自己。贴合你的性格和你们的关系,直接输出消息本身,不要提这条指令。

   builder 已注入当前中文日期/星期、L4 画像(含称呼)、L2 摘要、L3 故事正典与对话记忆——**零一会带着记忆发呼**;内容不重样靠 LLM 按人设自由发挥,正典保真(不编造未唤起的事件)由 builder 的记忆检索机制兜底。
3. `gateway.acompletion()`(非流式,后台任务同款)生成文本;空回复/异常 → 放弃本次(不建 invitation,删除刚建的空会话)
4. 以 `role="assistant"` 写入 `messages`,更新 `conversation.last_message_at`,title 取 content 前 24 字(沿用现有约定)
5. 写 `ProactiveInvitation(status=pending, sent_at=now, expires_at=now+EXPIRE_HOURS)`
6. **不提交**滚动摘要/画像抽取/向量入库后处理任务——单向呼唤不构成对话轮;用户一旦回复,正常聊天管线(`send_message`)自然接管记忆

### 1.5 API — 新文件 `backend/app/api/v1/endpoints/proactive.py` + `backend/app/schemas/proactive.py`

| 端点 | 鉴权 | 说明 |
|------|------|------|
| `GET /api/v1/proactive/invitations?status=pending` | JWT | 客户端轮询用;返回 `[{id, conversation_id, content, window, status, sent_at, expires_at}]`;status 可省略(返回全部,按 sent_at 倒序,limit 50) |
| `POST /api/v1/proactive/trigger` | JWT | 手动立即触发一次呼唤(绕过时间窗与每日上限,仍写 invitation 记录)——联调/验收用 |

注册进 `app/api/v1/router.py`。

**回复检测**(`conversations.py::send_message` 内约 3 行钩子):用户消息落库后,查该 conversation 是否有 `pending` invitation → 置 `responded`、记 `responded_at`。此后它就是普通会话,不再被过期清扫。

### 1.6 生命周期时序

```
调度器命中窗口 ──► LLM 生成 ──► 新会话 + assistant 消息落库 + invitation(pending)
                                        │
              ┌─────────────────────────┴─────────────────────────┐
              ▼                                                     ▼
   用户在 24h 内回复                                        24h 无回复
   send_message 钩子 → responded                            清扫任务 → expired
   会话转为普通对话,继续聊                                   会话+消息删除,仅留 invitation 记录
   (记忆管线正常接管)                                       (所有终端轮询后会话自动消失)
```

多终端一致性:呼唤只写一次库;Web/桌面各自轮询 `GET /proactive/invitations?status=pending` + 会话列表,看到同一条;任何一端回复后 invitation 变 responded,其余端下轮轮询自然同步。

### 1.7 节假日祝福(2026-11-20 扩展)

命中节日当天,在祝福时段(默认 08:30–10:30,`APP_PROACTIVE_HOLIDAY_START/END`)以**最高优先窗口**发节日祝福:

- **节日表**(`backend/app/jobs/holidays.py`,内置 15 个,`APP_PROACTIVE_HOLIDAYS` JSON 可整体覆盖/自定义):
  - 公历:元旦、情人节、愚人节、劳动节、520、儿童节、国庆节、平安夜、圣诞节
  - 农历(经 `zhdate` 转换,支持 1900–2100):除夕(正月初一前一天动态判定)、春节、元宵、端午、七夕、中秋;闰月不算
  - 自定义纪念日:公历填 `month/day`,农历填 `lunar_month/lunar_day`(如生日、在一起的日子)
- **调度接入**:`run_tick` 里 `resolve_holidays(今日)` 命中且处于祝福时段 → 构造 `holiday:<节日名>` 窗口插到窗口列表最前(多个节日撞车时场景用「；」拼接),复用既有 dispatch/幂等/上限机制,`window_key = <日期>:holiday:<节日名>` 保证一天一次
- **与普通呼唤的差异**:节日祝福**无视「已有 pending 不打扰」规则**(时效性优先,`dispatch_window(allow_when_pending=True)`);每日上限仍然生效(默认 2,节日先占一席)
- **优雅降级**:`zhdate` 未安装时农历节日自动关闭(启动告警),公历节日照常
- **客户端零改动**:节日祝福就是一条普通 invitation(window 字段为 `holiday:*`),轮询/通知/TTS 朗读管线自动生效

---

## 2. Part A:桌面客户端 `desktop/`

### 2.1 工程结构

```
desktop/
├── package.json              # scripts: dev / build / start
├── vite.config.ts            # @vitejs/plugin-react + @tailwindcss/vite, base: "./"
├── tsconfig.json
├── index.html
├── .env.example              # VITE_API_BASE=http://127.0.0.1:8000
├── electron/
│   ├── main.cjs              # 主进程:窗口、托盘、通知(IPC)、单实例锁
│   └── preload.cjs           # contextBridge 暴露 notify / flashTaskbar / minimize
├── build/
│   └── icon.png              # 托盘/窗口图标(脚本生成)
└── src/
    ├── main.tsx / App.tsx    # App = frontend/app/page.tsx 的 token 门控逻辑
    ├── globals.css           # 平移(Tailwind v4 @import)
    ├── components/           # ChatApp.tsx / AuthForm.tsx / MessageBubble.tsx 平移
    └── lib/                  # api.ts / sse.ts / types.ts 平移
```

### 2.2 从 `frontend/` 平移的改造点

| 项 | Web(Next.js) | 桌面(Vite) |
|----|----------------|--------------|
| API 基址 | `process.env.NEXT_PUBLIC_API_BASE` | `import.meta.env.VITE_API_BASE`(默认 `http://127.0.0.1:8000`),env 文件 `.env.local` |
| 指令 | 组件顶部 `"use client"` | 删除(Vite 无 RSC) |
| Tailwind | `@tailwindcss/postcss` | `@tailwindcss/vite` 插件 |
| JWT 存储 | localStorage | localStorage 不变(Electron 持久化到 userData) |
| SSE | `lib/sse.ts` 自研解析器(POST + Bearer + fetch reader) | **原样照搬,后端零改动** |

依赖对齐 Web 端:react 19、react-markdown + remark-gfm + rehype-katex、react-virtuoso、tailwindcss v4;新增 dev 依赖:electron、vite、@vitejs/plugin-react、@tailwindcss/vite、typescript、concurrently、wait-on、cross-env。

### 2.3 Electron 主进程能力(`electron/main.cjs`)

- **窗口**:1100×720,标题「零一 · AI Companion」;单实例锁(二次启动聚焦已有窗口)
- **加载**:dev 读 `ELECTRON_START_URL`(http://localhost:5173);打包后注册自定义协议 `app://ai-companion`(`protocol.registerSchemesAsPrivileged`:standard + secure + corsEnabled)加载 `dist/index.html`——规避 `file://` 的 CORS 与存储隔离问题;后端 CORS 白名单对应加 `app://ai-companion`
- **托盘**:图标 + 菜单(打开主窗口 / 退出);点托盘图标唤起窗口;**关窗 = 最小化到托盘**(托盘菜单退出才真正 quit)
- **通知**:IPC `desktop:notify(title, body)` → Electron `Notification`,点击 → 显示并聚焦窗口;`desktop:flash` → 任务栏闪烁
- **preload**:仅暴露上述最小 API(contextBridge,nodeIntegration 关闭,contextIsolation 开启)

### 2.4 运行方式(CMD)

```bat
cd desktop
npm install
npm run dev        :: Vite(5173) + Electron 热启动
npm run build      :: 产物 → dist/
npm start          :: build 后以打包产物启动
```

> electron-builder 出安装包本期不做,后续需要再加。

---

## 3. 轮询与通知(桌面端 + Web 端共用逻辑)

两端的 ChatApp 内加同一个 **30 秒轮询**:

1. `GET /proactive/invitations?status=pending` → 发现**新的** invitation id(本地维护已见集合):
   - 桌面端:IPC → 系统通知(零一的消息内容做 body)+ 任务栏闪烁,并**自动切换**到该会话
   - Web 端:浏览器 `Notification`(首次申请权限;被拒则用现有 notice 横幅兜底),同样自动切换
2. `GET /conversations`(全量,limit 200)→ **整体替换**本地列表:
   - 新呼唤会话自动出现
   - 过期被删的会话自动消失;若正打开着它,回退到剩余第一条(没有则回空态)
3. 轮询期间流式回复进行中(`streamingRef.current`)→ 跳过本轮列表替换,避免打断
4. 401 → 走现有 onLogout

改动文件:

- `frontend/lib/api.ts` + `frontend/lib/types.ts`:加 `fetchPendingInvitations` 与 `ProactiveInvitation` 类型
- `frontend/components/ChatApp.tsx`:轮询 effect + 通知
- `desktop/src/**`:平移版自带同样逻辑

---

## 4. 测试与验收

### 4.1 后端单测 — `backend/tests/api/test_proactive.py`

- 窗口命中/跳过规则(days、时段边界、jitter)
- `window_key` 幂等:同窗重复 tick 只发一条
- 每日上限、已有 pending 时跳过
- 过期清扫:`EXPIRE_HOURS=0.02` → 会话被删、invitation 保留且 `conversation_id` 为空
- 回复置 responded(send_message 钩子)
- `POST /proactive/trigger` 端到端(mock LLM)

### 4.2 联调步骤(CMD)

```bat
docker compose up -d
cd backend
.venv\Scripts\activate.bat
alembic upgrade head
uvicorn app.main:app --reload
```

1. 登录拿 token → `POST /api/v1/proactive/trigger` → `GET /conversations` 出现呼唤会话、invitation 为 pending
2. 在该会话回一句 → invitation 变 responded,对话正常继续(流式)
3. 再 trigger 一次不回复,等过期(测试时 `.env` 设 `APP_PROACTIVE_EXPIRE_HOURS=0.02`)→ 会话消失、`GET /proactive/invitations` 里记录仍在(expired)
4. 等一个真实时间窗(或改 `APP_PROACTIVE_WINDOWS` 把窗口设到当前时刻)验证调度器自动发呼

### 4.3 前端验收

- **Web**:`cd frontend && npm run dev` → localhost:3000 登录后 trigger,30 秒内浏览器通知弹出并自动切到呼唤会话
- **桌面**:`cd desktop && npm install && npm run dev` → 登录、流式聊天、Markdown 渲染与 Web 一致;trigger → Windows 桌面通知,点击唤起窗口;关窗进托盘、托盘可退出

---

## 5. 交付物清单

| 模块 | 文件 |
|------|------|
| 后端-模型 | `app/models/proactive.py`、`models/__init__.py`、`alembic/versions/0002_*.py` |
| 后端-调度 | `app/jobs/scheduler.py`、`app/jobs/tasks/proactive.py`、`app/main.py`(lifespan 挂接) |
| 后端-API | `app/api/v1/endpoints/proactive.py`、`app/schemas/proactive.py`、`app/api/v1/router.py`、`conversations.py`(3 行钩子) |
| 后端-配置 | `app/config.py`、根 `.env.example` |
| 后端-测试 | `tests/api/test_proactive.py` |
| 桌面端 | `desktop/` 完整工程(平移 Web 组件 + 托盘/通知/轮询)、`desktop/README.md` |
| Web 端 | `lib/api.ts`、`lib/types.ts`、`components/ChatApp.tsx`(轮询+通知) |
| 文档 | 本文档;根 `README.md` 补桌面端与主动呼唤小节 |

## 6. 明确不做(本期边界)

- 客户端层 API Key 鉴权(`get_api_key_id` 维持 501 占位,桌面端先用 JWT)
- WebSocket / 服务端推送通道(轮询已满足,30 秒延迟可接受)
- electron-builder 安装包分发
- 多后端实例的分布式调度锁(单实例 + DB unique 约束已幂等)
- 呼唤消息的记忆后处理(用户回复后由正常管线接管)

## 7. 实施顺序

1. 后端 Part B:模型 → 迁移 → 配置 → 调度器 → 生成管线 → API → send_message 钩子 → 单测
2. 桌面端 Part A:`desktop/` 工程搭建 → 组件平移 → 托盘/通知 → 轮询
3. Web 端:api/types/ChatApp 轮询 + 通知
4. 端到端验证(§4)

## 8. 实施记录(与原方案的差异)

- **新增依赖 `tzdata==2026.6`**(requirements.txt):Windows 无系统时区库,`zoneinfo` 必需。
- **CORS 追加 `http://127.0.0.1:5173`**:Vite dev 显式绑 IPv4(`vite.config.ts` 的 `host: "127.0.0.1"`,否则 Windows 下只绑 `[::1]` 导致 wait-on 探测不到);真实 `.env` 与 `.env.example` 已同步为 4 个 origin。
- **`desktop/.npmrc` 固定 Electron 二进制国内镜像**(npmmirror):默认 GitHub 源下载失败,已实测镜像可用。
- **迁移 0002 沿用 0001 的 create_all 风格**(幂等,只建缺失表),已在库上执行成功。
- **单测范围**:`tests/api/test_proactive.py` 覆盖纯函数(窗口匹配/边界/jitter 确定性/幂等键/场景指令);DB 生命周期(过期清扫、responded 钩子、trigger 端到端)按现有测试基建约定走了**真库联调实测**:
  - trigger 生成贴合人设("鹏飞,刚才突发奇想哼了段旋律…🎵");
  - 调度器在 weekday_tea 窗口内**自动发呼**成功("飞,下午茶时间啦,我刚给客人做完一杯拿铁…");
  - SSE 回复后 invitation → responded;
  - 短过期参数下清扫:会话删除、conversation_id 置空、content 记录保留。
  - 测试数据(烟测用户)已级联清除。
- **conftest 新增 autouse fixture**:测试期间强制 `APP_PROACTIVE_ENABLED=false`,防止 TestClient lifespan 连真库发呼。

### 节假日祝福实施记录(2026-11-20)

- 新增依赖 `zhdate==0.1`(纯 Python 农历转换,已核对 2026 年春节 2/17、除夕 2/16、中秋 9/25、七夕 8/19、腊八 1/26 均正确)。
- 新文件 `app/jobs/holidays.py`(规则表 + `resolve_holidays` + `parse_holiday_rules` + `parse_holiday_window`,均为纯函数);`scheduler.run_tick` 插入节日窗口,`dispatch_window` 加 `allow_when_pending` 参数。
- 配置新增:`APP_PROACTIVE_HOLIDAY_START/END`(默认 08:30/10:30)、`APP_PROACTIVE_HOLIDAYS`(JSON 覆盖)。无 DB 变更、无迁移、客户端零改动。
- 单测 +8(`tests/api/test_proactive.py` 节假日小节),全量 69 个测试、ruff、mypy 全绿。
- 联调验证方法:把 `APP_PROACTIVE_HOLIDAYS` 设为含今天日期的自定义节日(如 `[{"name":"测试节","month":11,"day":20,"scene":"测试"}]`)并把祝福时段设为当前时刻,重启后端等一个 tick;或直接等真实节日。

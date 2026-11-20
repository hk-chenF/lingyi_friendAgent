# 记忆导入操作手册（各层级规范）

> 配套文档：原理见《ai-companion-llm-engineering-guide.md》§2.3（四层记忆）。
> 本文只讲**操作**：什么信息改什么文件、跑什么命令、怎么验证。
> 命令均为 CMD 语法；除特别说明外，都在 `backend` 目录、venv 已激活的窗口执行。

---

## 0. 总览：五类信息、三条导入通道

| 想给她的信息 | 层 | 存储位置 | 改什么文件 | 跑什么命令 | 生效方式 |
|---|---|---|---|---|---|
| 性格、成因、关系模式 | 人设层 | `personas` 表 | `app/core/prompts/templates.py` | 无 | **重启后端**（种子 upsert 自动同步） |
| 她的经历、你们的共同故事 | L3 故事正典 | `embeddings` 表（`conversation_id IS NULL`） | `seeds/lingyi-stories.md` | `python scripts\seed_stories.py ...` | **即时**，无需重启 |
| 你的称呼、偏好、事件、人际 | L4 画像 | `memory_facts` 表 | 无（对话习得）或 SQL | 无需命令 / psql | 对话后异步抽取，即时 |
| 最近对话上下文 | L1 工作记忆 | `messages` 表 | — | — | 全自动 |
| 会话摘要 / 对话片段记忆 | L2 / L3 对话行 | `memory_summaries` / `embeddings` | — | — | 全自动 |

**分工原则**：设定管「她是什么样的人」，故事正典管「她记得什么事」，L4 管「她知道你的什么事」。
设定与故事是**正典**（手工维护，系统永不改动）；L4 / L1 / L2 / L3 对话行是**习得**（系统自动维护，随对话生长）。

---

## 1. 人设设定（性格 / 关系模式）

### 1.1 改什么

文件：`backend/app/core/prompts/templates.py` → `DEFAULT_PERSONAS` → 零一的 `setting` / `voice`。

`setting` 内容分工（写错层会互相打架）：

| 该写进 setting | 不该写进 setting |
|---|---|
| 基本盘（姓名/年龄/职业/宠物） | 具体经历故事 → 故事库（§2） |
| 性格锚点：**成因→结果**，每条两三句 | 用户的事实（称呼/职业/喜好）→ L4（§3） |
| 喜好与习惯（稳定人设的一部分） | 大段编年史（模型遵循度低、浪费上下文） |
| 关系模式：什么关系、认识多久、亲昵程度、称呼方式、撒娇/斗嘴边界 | |
| 记忆规则（元指令，已有 4 条，一般不动） | |

### 1.2 命令

无导入命令。**重启后端**即自动同步（种子是 upsert，`templates.py` 是人设唯一事实源）：

```cmd
:: 后端窗口 Ctrl+C 停掉，然后
cd /d D:\ProgramFile\learn\projectSpace\backend
.venv\Scripts\activate.bat
uvicorn app.main:app --reload
```

### 1.3 验证

- 启动日志出现 `seed_persona_updated`（有变更时）；
- 或查库确认：

```cmd
docker exec ai-companion-postgres psql -U ai_companion -d ai_companion -c "SELECT name, length(setting), updated_at FROM personas;"
```

### 1.4 注意

- 每次重启都会以文件为准覆盖库里的 `setting`/`voice`——**不要**用 SQL 直接改人设（会被下次重启冲掉），改文件才是正路；
- 系统提示词模板（`prompt_versions`）不在此列：模板仍走「新建版本→生效」，重启不会覆盖。

---

## 2. 故事正典（她的经历 / 你们的共同故事）

### 2.1 写什么

文件：`backend/seeds/lingyi-stories.md`。条目规范：

- 每条以 `## ` 开头 = 一个事件；标题带时间，如 `## 2023年10月·你们第一次见面`；
- 一条 = 一个完整事件：时间 + 人物 + 发生了什么 + 她当时的感受，**100~200 字**；
- **第二人称「你」**叙述（她读的是「自己的记忆」）；
- **自包含**：不写「如前所述」，每条独立成立（检索时单条注入）；
- `## ` 之前的内容（文件头注释）不入库。

### 2.2 命令

```cmd
cd /d D:\ProgramFile\learn\projectSpace\backend
.venv\Scripts\activate.bat
python scripts\seed_stories.py --user superadmin --file seeds\lingyi-stories.md
```

- `--user` 必须是 `users` 表的 **username**（登录名，当前唯一账号 `superadmin`），不是显示名；
- 每次改完 md **重跑一次**即可，语义是**全量替换**：文件是唯一正典，旧故事行全部删掉重建；
- 安全性：先向量化成功才删旧数据，中途失败旧故事原样保留；
- **无需重启后端**，下一句话即生效。

### 2.3 验证

```cmd
docker exec ai-companion-postgres psql -U ai_companion -d ai_companion -c "SELECT count(*) AS story_rows FROM embeddings WHERE conversation_id IS NULL;"
```

行数应等于 md 里 `## ` 条目数。再开新对话抽查：问故事里写过的事，她应按内容回答。

### 2.4 调参（唤起效果不好时）

文件：`backend/app/core/memory/episodic.py` 顶部常量，改完重启后端：

| 症状 | 调整 |
|---|---|
| 写了的故事答不上来（没唤起） | `STORY_MAX_DISTANCE` 0.62 → 0.68 逐步放宽 |
| 乱关联不相干的记忆 | 同参数收紧到 0.55~0.58 |
| 每次注入的故事太少/太多 | `builder.py` 的 `STORY_TOP_K`（当前 2） |

---

## 3. L4 用户画像（称呼 / 偏好 / 事件 / 人际）

### 3.1 推荐路径：对话习得（零操作）

直接在聊天里说，回复完成后异步任务自动抽取入库：

- 「以后叫我陈鹏飞」→ `address` 事实 → 之后每次对话她都用这个称呼；
- 「我不吃香菜」「我在做后端开发」→ `preference` / `event`；
- 同一事实**重复提到会提升置信度**（新事实 0.6 起，重复 +0.1，封顶 0.99）；注入时按置信度取 Top-8。

### 3.2 验证 / 查看当前画像

```cmd
docker exec ai-companion-postgres psql -U ai_companion -d ai_companion -c "SELECT fact_type, content, confidence FROM memory_facts WHERE user_id=(SELECT id FROM users WHERE username='superadmin') AND is_active ORDER BY confidence DESC;"
```

（此查询无中文字面量，CMD 内联安全；**含中文条件**的 SQL 见 §6 的 GBK 坑。）

### 3.3 手动插入（少用，仅限不便对话告知的事实）

含中文的 SQL **必须走 UTF-8 编码的 .sql 文件**（CMD 内联中文会变 GBK 字节，和库对不上）：

```sql
-- insert-fact.sql（UTF-8 保存，项目根目录）
INSERT INTO memory_facts (id, user_id, fact_type, content, confidence, is_active)
VALUES (
  gen_random_uuid(),
  (SELECT id FROM users WHERE username = 'superadmin'),
  'preference',
  '用户不吃香菜',
  0.95,
  true
);
```

```cmd
docker exec -i ai-companion-postgres psql -U ai_companion -d ai_companion < insert-fact.sql
```

- `id` 必须显式给 `gen_random_uuid()`（ORM 的默认值只在 Python 层生效）；
- `content` 写成**以「用户」开头的第三人称短句**（与自动抽取格式一致）；
- 置信度给 0.9+ 才能稳定进 Top-8。

### 3.4 修正 / 删除

软删除（与设计一致，被覆盖的事实置 `is_active=false`）：

```sql
UPDATE memory_facts SET is_active = false
 WHERE user_id = (SELECT id FROM users WHERE username = 'superadmin')
   AND content = '用户不吃香菜';
```

### 3.5 红线

手动插的事实**可能被自动抽取覆盖**：后续对话中若抽出同类型、相似度 ≥0.75 的事实，会直接刷新这条的 content。
所以——**设定性质的信息永远不要放 L4**：她的事和你们的事放故事库（§2），她怎么对你放 setting（§1）；L4 只放「可以被对话自然更新」的用户事实。

---

## 4. 自动层（无需导入，但要知道怎么清零）

| 层 | 机制 | 想清掉时 |
|---|---|---|
| L1 工作记忆 | 每次组装取当前会话最近 20 条原文 | **开新对话**即归零 |
| L2 滚动摘要 | 每会话一条，回复后异步更新 | 随会话删除级联清掉 |
| L3 对话行 | 每轮对话回复后自动向量化入库（带 `conversation_id`） | 随会话删除级联清掉 |

删除某个会话及其全部记忆痕迹（消息 / 摘要 / 对话向量行；**故事正典和人设不受影响**）：

```sql
-- delete-conversation.sql（UTF-8；会话 id 从前端 URL 或 conversations 表查）
DELETE FROM conversations WHERE id = '会话uuid';
```

```cmd
docker exec -i ai-companion-postgres psql -U ai_companion -d ai_companion < delete-conversation.sql
```

---

## 5. 命令速查

```cmd
:: ── 启动（两个 CMD 窗口）──────────────────────────────
:: 窗口1 后端（改了 templates.py / episodic.py 常量后需重启）
cd /d D:\ProgramFile\learn\projectSpace\backend
.venv\Scripts\activate.bat
uvicorn app.main:app --reload

:: 窗口2 前端
cd /d D:\ProgramFile\learn\projectSpace\frontend
npm run dev

:: ── 基础设施（容器没起时，项目根目录）────────────────
docker compose up -d
docker compose ps        :: 两个容器应为 healthy

:: ── 记忆导入 ─────────────────────────────────────────
:: 人设：改 templates.py → 重启后端（无命令）
:: 故事：改 seeds\lingyi-stories.md →
python scripts\seed_stories.py --user superadmin --file seeds\lingyi-stories.md
:: L4：聊天里直接说（推荐）；或 UTF-8 .sql 文件 + docker exec -i ... psql < file.sql
```

---

## 6. 常见故障

| 症状 | 原因 | 解法 |
|---|---|---|
| `ModuleNotFoundError: No module named 'structlog'` 等 | 用了全局 Python，venv 未激活 | `.venv\Scripts\activate.bat`（提示符出现 `(.venv)` 前缀），或直接 `.venv\Scripts\python.exe ...` |
| `activate.bat：无法加载模块".venv"` | 开的是 PowerShell 不是 CMD | 换 CMD；或 PowerShell 里用 `.\.venv\Scripts\Activate.ps1` |
| `[错误] 用户不存在：xxx` | `--user` 传了显示名/真名 | 用 `users` 表的 username（`superadmin`） |
| `[错误] embedding 未启用` | `.env` 缺 `ZHIPU_API_KEY` / `DASHSCOPE_API_KEY` | 配任一 Key 后重启后端 |
| `batch size ... not be larger than 10` | 历史问题：DashScope 单请求限 10 条 | 已修复（网关自动分批），更新代码后重跑即可 |
| 对话报 `模型 'glm' 未配置` | `.env` 的 `APP_DEFAULT_MODEL` 与实际配置的厂商 Key 不匹配 | 改成 `deepseek-chat` / `qwen-plus`，或补配 `ZHIPU_API_KEY`；改 `.env` 后**重启后端** |
| 故事写了但对话中唤不起 | 检索阈值偏紧 | §2.4 调 `STORY_MAX_DISTANCE` |
| 含中文的 UPDATE/DELETE 影响 0 行 | CMD 内联中文按 GBK 进容器，与 UTF-8 库内容对不上 | 一律改用 UTF-8 编码的 .sql 文件重定向执行 |

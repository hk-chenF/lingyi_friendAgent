# AI Companion · Web 前端

技术栈：Next.js（App Router）+ React + Tailwind CSS v4。
前端是瘦客户端：不存任何权威状态（JWT 除外），刷新后从服务端拉取（技术栈文档 §4.7）。

## 快速开始（CMD）

```bat
npm install
copy .env.example .env.local
npm run dev
```

打开 http://localhost:3000 → 注册账号 → 左侧选人设开聊。

## 结构

| 文件 | 职责 |
|------|------|
| `app/page.tsx` | 入口：有 JWT 进对话界面，没有进登录 / 注册 |
| `components/AuthForm.tsx` | 登录 / 注册（OAuth2 表单 → JWT 存 localStorage） |
| `components/ChatApp.tsx` | 主界面：人设选择 + 会话列表（侧栏）+ 流式对话 |
| `components/MessageBubble.tsx` | 消息气泡：用户纯文本，伴侣 react-markdown 流式渲染 |
| `lib/api.ts` | REST + SSE API client（401 统一登出、增量游标封装） |
| `lib/sse.ts` | SSE 流解析器（跨 chunk 半截事件、ping 注释行） |
| `lib/types.ts` | 与后端 Pydantic 契约对应的 TS 类型 |

## 流式协议

对话端点 `POST {API_BASE}/api/v1/conversations/{id}/messages` 返回 SSE，
事件协议定义在后端 `app/api/v1/endpoints/conversations.py` 模块 docstring：

```
event=start  data={"message": Message}   # 已落库的用户消息
event=delta  data={"text": "…"}          # 流式增量
event=done   data={"message": Message}   # 已落库的完整回复
event=error  data={"detail": "…"}        # 出错即终止
```

> 为什么不用 Vercel AI SDK `useChat`：它只认 AI SDK 私有的流格式，对接自定义
> SSE 协议要写适配层，不如 `lib/sse.ts` 的 60 行解析直接（技术栈文档 v1.1
> 变更记录）。`react-virtuoso` 承担长对话虚拟列表，`react-markdown` +
> `remark-gfm` + `rehype-katex` 承担流式 Markdown / 公式渲染。

API 契约以 FastAPI 自动生成的 OpenAPI 文档为准：`{API_BASE}/docs`。

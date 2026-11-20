# AI 伴侣 · 桌面端(Electron + React)

方案文档:[../ai-companion-desktop-proactive-plan.md](../ai-companion-desktop-proactive-plan.md) §2。

瘦客户端:全部状态在服务端,本端只做 REST + POST-SSE(与 `frontend/` 同一套 API),
外加桌面能力:系统托盘、桌面通知(零一主动呼唤时提醒)、任务栏闪烁、单实例。

## 运行(CMD)

前置:后端已启动(`uvicorn app.main:app`,默认 `http://127.0.0.1:8000`)。

```bat
cd desktop
npm install

:: 开发:Vite(5173) + Electron 热启动
npm run dev

:: 生产模式跑一遍:先构建 dist/ 再以自定义协议 app://ai-companion 加载
npm run build
npm start
```

## 配置

复制 `.env.example` 为 `.env.local`,可改后端地址:

```ini
VITE_API_BASE=http://127.0.0.1:8000
```

后端 CORS 需允许(默认已含,见根目录 `.env.example` 的 `APP_CORS_ORIGINS`):

- `http://localhost:5173` — dev
- `app://ai-companion` — 打包运行

## 与 Web 端的差异

| 项 | 说明 |
|----|------|
| 组件 | 从 `frontend/` 平移(ChatApp / AuthForm / MessageBubble / lib),UI 与交互一致 |
| 主动呼唤 | 30s 轮询 `GET /proactive/invitations?status=pending`;新呼唤 → Windows 系统通知 + 任务栏闪烁 + 自动切到该会话 |
| 关窗行为 | 最小化到托盘(托盘菜单「退出」才真正退出) |
| 令牌 | 仍存 localStorage(Electron 持久化到 userData) |

## 目录

```
desktop/
├── electron/main.cjs       # 主进程:窗口/托盘/通知/单实例/自定义协议
├── electron/preload.cjs    # contextBridge:notify / flash
├── build/icon.png          # 托盘与窗口图标
└── src/                    # 渲染进程(Vite + React + Tailwind v4)
```

> 本期不做 electron-builder 安装包分发;需要时再加 `pack`/`dist` 脚本。

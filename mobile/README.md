# 零一 · 手机端（Android APK）

AI 伴侣平台移动端：**Capacitor 壳 + React(Vite) 界面副本 + Java 前台服务**。

- 界面从 `frontend/` 平移（同桌面端 `desktop/` 的模式），针对手机做了抽屉式侧栏、
  安全区、触屏操作适配；web 端与桌面端代码零改动
- 瘦客户端：REST + SSE 直连后端（地址在 `.env` 的 `VITE_API_BASE`，构建期烘入）
- **消息/语音提醒**：Android 原生前台服务（`ProactiveService.java`）在 App 退后台、
  锁屏后仍每 30s 轮询 `GET /proactive/invitations?status=pending`，发现零一的主动呼唤
  弹系统通知；语音开关开启时再调 `POST /tts/synthesize` 合成并朗读

## 目录结构

```
mobile/
├── capacitor.config.ts     # appId com.aicompanion.mobile / appName 零一 / androidScheme http
├── .env                    # VITE_API_BASE（生产服务器地址）
├── src/                    # React 界面（平移自 frontend，含 lib/native.ts 原生桥）
├── dist/                   # vite build 产物 → cap sync 装入 APK
└── android/                # Capacitor Android 工程
    ├── keystore.properties # release 签名口令（已 gitignore，勿提交/丢失）
    └── app/src/main/java/com/aicompanion/mobile/
        ├── ProactiveMonitorPlugin.java  # JS 桥插件（start/stop/updateConfig/requestPermissions）
        ├── ProactiveService.java        # 前台服务：轮询 + 系统通知 + TTS 朗读
        ├── MonitorStore.java            # 配置/去重状态持久化（SharedPreferences）
        └ BootReceiver.java              # 开机/应用更新自启
```

## 构建 APK（Windows CMD）

前置：Node ≥20、JDK ≥17、Android SDK（platform-tools + platforms;android-35 + build-tools;35.0.0），
`android/local.properties` 里 `sdk.dir` 指向本机 SDK。

```bat
cd /d D:\ProgramFile\learn\projectSpace\mobile
npm install
npm run apk:release
```

产物：`android\app\build\outputs\apk\release\app-release.apk`，传到手机直接安装
（自签证书，安装时允许「未知来源」即可）。

其他命令：

```bat
npm run dev          :: 浏览器手机模拟预览（localhost:5174，原生桥自动 no-op）
npm run build        :: 仅构建 web 产物
npm run sync         :: 构建 + 同步进 android 工程
npm run apk:debug    :: debug 包（无需签名配置，开发调试用）
```

## 服务器前置条件

后端 CORS 白名单需包含 APK 的 WebView 来源 `http://localhost`：
`/opt/ai-companion/.env` 的 `APP_CORS_ORIGINS` 追加后 `docker compose restart app`。

## 使用须知（保活与局限）

- 首次登录会请求**通知权限**（Android 13+），拒绝则收不到后台提醒
- 登录后通知栏会出现常驻通知「零一 正在留意新消息」——这是前台服务保活手段，勿关闭
- **建议把 App 加入电池优化白名单**：设置 → 电池 →  unrestricted/无限制，
  并在最近任务里下拉锁定 App。否则深度休眠（Doze）下轮询会被推迟
- 已知局限（自建轮询方案预期内）：用户手动划掉 App 或系统强杀进程后收不到提醒，
  重新打开 App 即恢复；开机后服务自动恢复（BootReceiver）
- JWT 有效期 7 天，过期后服务自动停止，App 内重新登录即恢复

## 提醒链路说明

| 场景 | 提醒方式 |
|---|---|
| App 前台 | JS 30s 轮询 → 页内横幅 + 自动切到呼唤会话 + 进入会话时朗读问候 |
| App 后台/锁屏（进程活着） | 原生前台服务轮询 → 系统通知 + （语音开）整段 TTS 朗读 |
| 进程被杀/划掉 | 收不到（无第三方离线推送通道） |

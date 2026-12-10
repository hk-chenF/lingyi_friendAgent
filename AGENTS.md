## 项目概述
AI 伴侣平台（ai-companion / 产品名「零一」）：跨平台、跨设备的 AI 伴侣，Web / 桌面 / 移动 / 后端共享同一套对话能力。核心特色：人设对话（SSE 流式）、L1-L4 分层记忆（向量 RAG）、主动呼唤调度（时间窗发呼）、TTS 按句流式朗读、语音对话（桌面端/移动端麦克风录音 → ASR 识别 → 自动发送 → 流式回答并朗读）。

## 技术栈
- backend：Python 3.12 + FastAPI 0.162 / SQLAlchemy 2.0(async) + Alembic + LiteLLM(内嵌) + PostgreSQL 17(pgvector) + Redis 8；依赖用 pip + venv（requirements.txt）
- frontend（web 主端）：Next.js 16（App Router，`output: "export"` 静态导出）+ React 19 + Tailwind v4；pnpm 管理
- desktop：Electron 45 + Vite + React（桌面托盘/系统通知；web 端组件平移）
- mobile：Capacitor 7 + React(Vite) + Java 前台服务（Android APK；web 端组件平移）
- voice-lab：TTS 实验脚本 + 音频素材（非技术项目，不进 subprojects）

## 目录结构
```
/workspace/projects
├── .coze                  # 根 .coze（平台唯一入口，subprojects 列表）
├── .preview               # 预览端口声明（expose_port=5000，gitignore）
├── scripts/               # 预览/部署包装脚本（含 frontend 定位）
├── docs/                  # 文档（badge-learning-plan.md 胸章硬件学习计划、badge-learning-mindmap.html 交互思维导图）
├── backend/               # FastAPI 核心服务（子项目，不可预览）
├── frontend/              # Next.js web 主端（子项目，可预览）
├── desktop/               # Electron 桌面端（子项目，平台不可部署/预览）
├── mobile/                # Capacitor 移动端（子项目，浏览器可预览）
└── voice-lab/             # TTS 实验素材（非 subproject）
```

## 关键入口 / 核心模块
- backend：`uvicorn app.main:app`（backend/ 下运行，端口 8000；需先起 PG/Redis docker compose）；`app/api/v1/router.py` 注册 api_router；`app/startup.py` 播种默认人设/提示词
- frontend：`app/page.tsx` 入口（有 JWT 进对话界面）；`components/AuthForm.tsx` 登录注册；`components/ChatApp.tsx` 主界面（根布局用 `.app-frame` 类 = dvh 视口，移动端软键盘不遮挡输入框；输入框 auto-resize 上限 128px≈5 行、超出内部滚动）；`components/MessageBubble.tsx` 消息气泡（**伴侣消息点击重读**：短按 → `speak()` 整段朗读，长按 550ms → 保留系统文本选择/复制，pointer 位移 >10px 判拖动取消；仅语音开关开启且非流式中响应）；`lib/api.ts` REST+SSE 客户端；`lib/sse.ts` SSE 流解析
- 对话协议：POST `/api/v1/conversations/{id}/messages` 返回 SSE（start/delta/done/error）
- 主动呼唤：`GET /proactive/invitations?status=pending`；TTS：`POST /tts/synthesize`、`/tts/stream`
- 语音识别（语音对话输入）：`POST /asr/transcribe`（multipart `file`=WAV，返回 `{"text"}`）；后端 `app/asr/` 走百炼 Paraformer **WebSocket 实时识别 API**（`wss://dashscope.aliyuncs.com/api-ws/v1/inference`，paraformer-realtime-v2，run-task→二进制音频→finish-task，sentence_end=true 拼接最终文本），复用 DASHSCOPE_API_KEY（`APP_ASR_API_KEY` 可覆盖）。注意：百炼 OpenAI 兼容模式**没有** `audio/transcriptions` 端点（404），不要走该路径；非 PCM WAV 输入由镜像内 ffmpeg 兜底转码
- 语音对话两端口径：`desktop/src/lib/asr.ts` 与 `mobile/src/lib/asr.ts` 镜像——`startRecording()`（MediaRecorder，webm 优先）→ 停止后经 AudioContext 统一转 16kHz 16bit 单声道 WAV → `transcribeAudio()` 上传 → 识别成功即 `sendMessage()` 自动发送；Android 由 Capacitor 7 内置 `BridgeWebChromeClient.onPermissionRequest` 自动申请 RECORD_AUDIO 并放行（**不要在 MainActivity 覆写 WebChromeClient**），`asr.ts` 对 getUserMedia 失败做了文案映射（NotAllowedError=权限被拒 / NotReadableError=设备占用）

## 运行与预览
- 根 `.coze` 为平台入口，`[dev]`（scripts/preview_*.sh）启 frontend 预览（端口从 .preview 读，固定 5000）；frontend 需 `pnpm install`
- 后端依赖 PostgreSQL + Redis（docker compose，沙箱无 docker 时无法起全链路）；LLM 对话需厂商 API Key（.env 的 ZHIPU/DEEPSEEK/DASHSCOPE/OPENAI）；语音对话另需 DASHSCOPE_API_KEY（TTS 用专属工作空间 Key，ASR 用标准 DASHSCOPE Key，两者不同，都见 config.py）
- backend/desktop 为 preview disabled（后端需基础依赖、桌面端为 Electron GUI）；mobile 为 web 类型（vite dev 浏览器可预览，但初始化主预览由 frontend 承担）

## 生产服务器（用户自建，阿里云）
- **地址**：`47.117.152.252`（阿里云 ECS，CentOS 7，1.7G 内存；SSH root@47.117.152.252:22，凭据在 `~/.ssh`/沙箱外，不入版本库）
- **部署方式**：`/opt/ai-companion/` 下 Docker Compose 三服务 + 独立 nginx 容器（`docker run` 方式、restart=unless-stopped，非 compose 管理）
  - `ai-companion-app`：uvicorn 后端，`-p 8000:8000` 公网映射，绑定 .env 配置
  - `ai-companion-postgres`：pgvector/pg17，仅 `127.0.0.1:5432`
  - `ai-companion-redis`：redis:8-alpine，仅 `127.0.0.1:6379`
  - `ai-companion-web`：nginx:stable，`-p 80:80` 公网映射，挂载 `/opt/ai-companion/out -> /usr/share/nginx/html`（前端静态产物）
- **服务入口**：公网 `http://47.117.152.252`（前端，title AI Companion）、`http://47.117.152.252:8000/docs`（后端 OpenAPI，均公网 200 可达）
- **.env 键位**：APP_JWT_SECRET / CORS（已含 `http://47.117.152.252`）/ APP_DEFAULT_MODEL=deepseek-chat / LLM Key（ZHIPU/DEEPSEEK/DASHSCOPE/OPENAI_API_KEY）/ APP_TTS_* / APP_ASR_ENDPOINT、APP_ASR_MODEL（ASR 复用 DASHSCOPE_API_KEY，可选 APP_ASR_API_KEY 覆盖）；日志显示有大量 "Invalid HTTP request" WARNING（外部扫描或 nginx 探测 8000 端口所致，不影响服务）
- **前端出更新流程**：本地 frontend `NEXT_PUBLIC_API_BASE=http://47.117.152.252:8000 pnpm build`（output: export；**必须显式指定**——frontend/.env 的 `NEXT_PUBLIC_API_BASE=http://127.0.0.1:8000` 仅供本地 dev，next build 会把 .env 值静态注入生产 JS，漏指定会导致公网页面登录请求打到用户本机 127.0.0.1 而报错）→ 部署前 `grep -r "127.0.0.1:8000" out/_next/static/chunks/` 应无结果 → 将 `frontend/out/*` 同步到服务器 `/opt/ai-companion/out/` → nginx 无需重启（静态文件直接生效）

## TTS 音色（零一的声音）
- **当前定版（2026-12-10）**：`qwen-audio-3.1-tts-flash-lycute1-119825696a87445d917194dbeb2f00c3`，合成模型 `qwen-audio-3.1-tts-flash`，采样率 **48kHz**（`APP_TTS_SAMPLE_RATE`，数字味比 24k 更少）；用户试听 AIFEEL 六组样本后选定
- **音色与模型强绑定**：复刻音色 ID 前缀即其绑定模型名，换音色必须同步换 `APP_TTS_MODEL`，跨模型用会失败
- **历史沿革**：①`longanhuan_v3.1`（吟诵带伴奏直接复刻，语速慢、有伴奏残留，已弃用）→ ②用户平台复刻 `qwen-audio-3.0-tts-plus-vd-bailian-…`（3.0-plus，AI 感/合成音强，已弃用）→ ③voice-lab 用 Demucs(htdemucs) 从 `assets/lingyi-source.m4a` 分离出干净人声（`assets/lingyi-vocals-separated.wav`，句间停顿 -62dB 干净）复刻 lycute1/lycute2，经 AI 感对比实验选 lycute1
- **韵律指令（2026-12-10 定版）**：`APP_TTS_INSTRUCTION=用日常聊天的语气自然地说，语速平稳流畅，随意放松，像和朋友说话，不要朗诵腔`（本地与服务器 .env 均已固化，经 4 变体 A/B 用户选定）。经验：对 lycute1 轻量「自然口语」指令有效；用户否决了往"懒洋洋/欠"人设方向的更强指令（"get 不到人类的点"）——**宁自然勿做作，韵律指令要克制**
- **已知局限（用户指出）**：素材是 29s《望海潮》吟诵拖腔，只有吟诵韵律基因，复杂语言环境（疑问/情绪起伏大/长句）仍可能露馅吟诵腔；根治路径 = 用户未来录一段 20-30s 自然说话素材重跑「分离→复刻→对比」全流程
- **48kHz 牵连三端**：后端 sample_rate 走 `tts_sample_rate`（config.py 默认 48000）；流式 `/tts/stream` 是裸 PCM 块，frontend/desktop/mobile 三端 `lib/voice.ts` 的 `SAMPLE_RATE` 常量必须与后端一致（已同步 48000；minify 后为 `48e3`）；整段 `/tts/synthesize` 走 HTMLAudioElement 播完整 WAV，自适应无需改
- **voice-lab 资产**：`cute_clone.py`（复刻+同台词 A/B 样本脚本，读根 .env）、`aifeel_compare.py`（AI 感对比实验）；复刻素材 `cute/clone-raw-17s.wav`（原速）/`cute/clone-fast-12s.wav`（1.4x）；lycute1=原速素材（定版）、lycute2=提速素材（未采用）；对比样本 `assets/aifeel-*.wav`
- **沙箱重置后重跑分离**：`pip3 install torch torchaudio --index-url https://download.pytorch.org/whl/cpu && pip3 install demucs` → `python3 -m demucs.separate -n htdemucs --two-stems=vocals -o voice-lab/sep voice-lab/lingyi-source.m4a`（该素材人声/伴奏全压中置，相位法无效，必须 AI 分离；pip 下载 PyPI 会超时，加 `--timeout 120 --retries 10`）
- **上线同步（已完成 2026-12-10）**：服务器 `/opt/ai-companion/.env` 已切 lycute1 三件套（Key sk-ws-…H.XLPHRYP + MODEL 3.1-flash + VOICE lycute1），backend 代码（48kHz + 新 config）已重新部署（tar→scp→compose build）；端到端验证 `/tts/synthesize` 返回 200 audio/wav 48kHz；验证账号 ttsvoicechk / TtsCheck@20261209；原 .env 备份 `.env.bak-tts-20261209`

## 移动端 APK 打包与分发
- **构建环境**（沙箱已装）：JDK 21（`/usr/lib/jvm/java-21-openjdk-amd64`，Capacitor 7 要求 21）+ Android SDK `/opt/android-sdk`（cmdline-tools/platforms;android-35/build-tools;34.0.0、35.0.0）
- **打包命令**：`mobile/` 下 `VITE_API_BASE=http://47.117.152.252:8000 npm run build` → `npx cap sync android` → `JAVA_HOME=… ANDROID_HOME=/opt/android-sdk gradlew -p mobile/android assembleDebug`；产物 `mobile/android/app/build/outputs/apk/debug/app-debug.apk`
- **沙箱重置后需重装构建环境**（/usr/lib/jvm、/opt/android-sdk、sshpass 会被清，工作区文件不受影响）：`apt-get install openjdk-21-jdk-headless sshpass` → 腾讯镜像下 `commandlinetools-linux-11076708_latest.zip` 解到 `/opt/android-sdk/cmdline-tools/latest` → `sdkmanager --licenses` + `--install "platform-tools" "platforms;android-35" "build-tools;34.0.0" "build-tools;35.0.0"`
- **覆盖升级机制**：Android 安装器对同包名（com.aicompanion.mobile）同签名 APK 自动覆盖安装并保留数据；前提是签名一致 + versionCode 不降级。签名已固化：`mobile/android/app/debug.keystore` 入库（.gitignore 加了 `!app/debug.keystore` 例外，口令为 Android 公开标准值 android，build.gradle 显式 signingConfigs.debug 指向它）——今后每次打包签名一致，互相覆盖升级；若手机装过其他签名的包需卸载重装一次。发版需递增 `app/build.gradle` 的 versionCode/versionName
- **分发渠道**：APK 复制到 `frontend/public/downloads/`，预览地址 `/downloads/…` 可下载；**当前上架 v1.2.2**：`http://47.117.152.252/downloads/lingyi-mobile-v1.2.2.apk`（2026-12-10 上传，versionCode=5/versionName 1.2.2，v1.2.1 因 TTS 采样率 48kHz 三端同步发版；v1.2.1 文件仍在服务器）。**v1.2.3 已打包待部署**（versionCode=6，内容见「常见问题」键盘遮挡修复 + 点击重读平移），APK 在 `frontend/public/downloads/lingyi-mobile-v1.2.3.apk`，frontend `lib/api.ts` APK_FILENAME 已同步，web 产物已重新 build（服务器同步因缺 SSH 密码未执行，部署时 out/ 整体 scp 覆盖即可）。App 侧栏底部显示「零一 vX.Y.Z」（来源 package.json version，vite.config define 注入 `import.meta.env.VITE_APP_VERSION`）。**web 端下载栏**：frontend 登录后对话界面侧栏底部「📱 手机版下载」按钮，点击弹二维码弹窗（qrcode 库 `QRCode.toDataURL` 生成、APK 直链可点击下载）；APK 直链由 `frontend/lib/api.ts` 的 `export const APK_FILENAME` + `window.location.origin` 派生（同 nginx /downloads/ 托管，不硬编码域名）。**发版同步**：mobile/package.json version + android/app/build.gradle versionCode/versionName + APK 文件名 + `frontend/lib/api.ts` 的 APK_FILENAME；web 端 UI 版本显示（ChatApp 侧栏下载栏）从 APK_FILENAME 经 `APK_VERSION` 派生（2026-12-10 修复：曾硬编码 v1.2.1 导致显示不同步）——发版只改上述四处，UI 显示自动跟随，漏改 APK_FILENAME 会导致 web 端二维码/直链/版本显示全错。沙箱装了 sshpass，凭据由用户提供后可直连服务器部署
- **服务器部署流程（ASR/后端更新）**：`tar czf /tmp/backend-deploy.tgz --exclude=… backend` → scp 到服务器 → `cd /opt/ai-companion && tar xzf` 解包覆盖 → `docker compose --profile full up -d --build app`（1.7G 内存机器构建约 5-8 分钟，requirements 变更会重跑 pip 层；未变则几十秒）；服务器 .env 的 APP_CORS_ORIGINS 已含 `http://localhost`（APK WebView 来源，勿删）；端到端回环验证可用 e2e_probe 测试账号（TTS 合成→ASR 识别）

## 用户偏好与长期约束
- **项目总规则：不引入 coze 依赖**：写代码、做方案时不得添加任何 coze（Coze CLI / SDK / 平台组件 / 环境变量）依赖到业务代码、运行链路或依赖清单中；项目产物必须脱离平台后仍可独立开发、构建、运行。coze 相关内容仅允许存在于平台专属层（根 .coze / .preview / scripts/ 预览部署包装脚本），且不影响项目本身的运行
- Node 子项目统一 pnpm（存量有 npm 的 package-lock.json，迁移方案与用户确认后处理）
- **双 remote（GitHub + Gitee）**：`origin` = GitHub `hk-chenF/lingyi_friendAgent`，`gitee` = Gitee `fieeer/zero-one-hyper-aggregate-agent`（HTTPS，凭据存 `~/.git-credentials`，沙箱无 Gitee SSH key）；推送时两个仓库都推（`git push origin main && git push gitee main`），保持两端同步
- 端口约束：预览对外只暴露 5000；9000 为系统保留禁用；不 kill 9000
- 前端调用后端地址走 `NEXT_PUBLIC_API_BASE`（.env 环境变量），代码不硬编码域名/IP

## 常见问题和预防
- 前端 401：JWT 过期统一登出（lib/api.ts 处理）；后端未起时预览可渲染登录页但登录/对话不可用
- **前端 out/ 部署陷阱**：整体替换 `/opt/ai-companion/out`（rm -rf + 解包）会让运行中的 nginx 容器 bind mount 挂到旧 inode，公网全 403/404——必须 `docker restart ai-companion-web` 重新挂载；日常更新用 scp 覆盖即可（不删目录），但要定期对账清理旧 build 残留 chunk（scp 不删除多余文件，旧 chunk 可能被缓存页面继续请求）；next build 前确认 public/ 下的 APK 已就位（build 拷贝 public/ 进 out/，后补的文件要手动 cp 进 out/downloads/）
- 服务器 .env 的 `APP_TTS_INSTRUCTION` 已清空（2026-12-09 用户拍板去掉方言指令，普通话自然朗读）；如需方言场景再按需临时下发
- TTS 换音色：复刻音色绑定 APP_TTS_MODEL 不能跨模型用（voice ID 前缀即绑定模型），必须连 APP_TTS_MODEL 一起改；服务器 .env 两行同步后 recreate app 容器
- 沙箱重置会丢 `.env`（API Key）与 sshpass/`~/.git-credentials`，工作区文件不受影响；Key 需向用户重新收集（TTS 专属 Key 为 sk-ws- 开头那把）
- L3 向量记忆需智谱/阿里 embedding Key；只配 DeepSeek/OpenAI 时自动降级关闭向量记忆
- static export（frontend `output: "export"`）：`next dev` 不受影响，生产由静态服务器托管 out/
- 语音识别 503「语音识别未配置」= 后端 .env 缺 DASHSCOPE_API_KEY（或 APP_ASR_API_KEY），只影响语音输入，文字对话与朗读不受影响
- Android WebView 的 getUserMedia 需要 **RECORD_AUDIO + MODIFY_AUDIO_SETTINGS** 双权限：RECORD_AUDIO 是运行时权限（Capacitor 首次录音自动弹窗），MODIFY_AUDIO_SETTINGS 是 normal 权限必须 Manifest 声明，**缺失时报 "could not start audio source"**（v1.1 修复此问题 → v1.2）；首次点「🎤 语音」会弹系统麦克风授权，拒绝后无法录音，拒绝勾选「不再询问」时需去系统设置手动开启
- **软键盘遮挡输入框（v1.2.3 修复）**：旧版 Manifest 未声明 `windowSoftInputMode`（默认 adjustPan）+ Android 15 强制 edge-to-edge 后 `adjustResize` 失效，双重原因导致键盘盖住 WebView 底部输入框。修复 = Manifest 显式 `adjustResize` + MainActivity 对 `android.R.id.content` 加 IME insets padding 监听（Capacitor 7 默认 `adjustMarginsForEdgeToEdge=disable`，无 insets listener，不冲突）；API<30 查不到 ime insets 恒 0，走系统 adjustResize，监听无副作用。输入框同时加 auto-resize（上限 128px≈5 行、内部滚动）；主布局用 `.app-frame`（vh fallback + dvh），国产机老 WebView（realme 实测 Chrome 99~110，不认识 dvh/oklch）回落 vh 由原生 resize 兜底
- Electron 未设 permissionRequestHandler 时默认放行渲染进程麦克风；iOS/旧内核 WebView 不支持 webm 解码时 `blobToWav` 抛错降级原样上传，识别由上游尽力而为
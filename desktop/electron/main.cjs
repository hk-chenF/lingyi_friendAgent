/**
 * Electron 主进程(方案文档 §2.3)。
 *
 * - dev:ELECTRON_START_URL 指向 Vite dev server(http://localhost:5173)
 * - 打包:注册自定义协议 app://ai-companion(standard+secure+corsEnabled)加载
 *   dist/index.html —— 规避 file:// 的 CORS 与存储隔离问题;后端 CORS
 *   白名单已含该 origin(app/config.py)
 * - 托盘:关窗 = 隐藏到托盘,托盘菜单「退出」才真正 quit
 * - IPC:desktop:notify(系统通知,点击唤起窗口)/ desktop:flash(任务栏闪烁)
 */

const {
  app,
  BrowserWindow,
  Menu,
  Notification,
  Tray,
  ipcMain,
  nativeImage,
  net,
  protocol,
} = require("electron");
const path = require("node:path");
const { pathToFileURL } = require("node:url");

const DEV_URL = process.env.ELECTRON_START_URL || "";
const DIST_DIR = path.join(__dirname, "..", "dist");
const ICON_PATH = path.join(__dirname, "..", "build", "icon.png");
const APP_SCHEME = "app";
const APP_HOST = "ai-companion";

// 必须在 app ready 之前注册自定义协议特权
protocol.registerSchemesAsPrivileged([
  {
    scheme: APP_SCHEME,
    privileges: {
      standard: true,
      secure: true,
      corsEnabled: true,
      supportFetchAPI: true,
      stream: true,
    },
  },
]);

// Windows 通知需要 AppUserModelID(开发态也设置,行为一致)
app.setAppUserModelId("com.ai-companion.desktop");

let mainWindow = null;
let tray = null;
let quitting = false;

// ── 单实例锁:二次启动聚焦已有窗口 ──────────────────────────────
if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on("second-instance", () => showWindow());
}

function showWindow() {
  if (!mainWindow) return;
  if (!mainWindow.isVisible()) mainWindow.show();
  if (mainWindow.isMinimized()) mainWindow.restore();
  mainWindow.focus();
}

function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1100,
    height: 720,
    minWidth: 720,
    minHeight: 480,
    title: "零一 · AI Companion",
    icon: ICON_PATH,
    webPreferences: {
      preload: path.join(__dirname, "preload.cjs"),
      contextIsolation: true,
      nodeIntegration: false,
    },
  });

  if (DEV_URL) {
    mainWindow.loadURL(DEV_URL);
  } else {
    mainWindow.loadURL(`${APP_SCHEME}://${APP_HOST}/index.html`);
  }

  // 关窗 = 最小化到托盘;托盘菜单「退出」才真正退出
  mainWindow.on("close", (event) => {
    if (!quitting) {
      event.preventDefault();
      mainWindow.hide();
    }
  });
  mainWindow.on("closed", () => {
    mainWindow = null;
  });
}

function createTray() {
  const icon = nativeImage.createFromPath(ICON_PATH).resize({ width: 16, height: 16 });
  tray = new Tray(icon);
  tray.setToolTip("零一 · AI Companion");
  tray.setContextMenu(
    Menu.buildFromTemplate([
      { label: "打开主窗口", click: () => showWindow() },
      { type: "separator" },
      {
        label: "退出",
        click: () => {
          quitting = true;
          app.quit();
        },
      },
    ]),
  );
  tray.on("click", () => showWindow());
}

function registerIpc() {
  ipcMain.on("desktop:notify", (_event, title, body) => {
    if (!Notification.isSupported()) return;
    const notification = new Notification({
      title: String(title || "AI Companion"),
      body: String(body || ""),
    });
    notification.on("click", () => showWindow());
    notification.show();
  });
  ipcMain.on("desktop:flash", () => {
    if (mainWindow && !mainWindow.isFocused()) mainWindow.flashFrame(true);
  });
}

app.whenReady().then(() => {
  // 隐藏顶部菜单栏(File/Edit/View…):聊天窗口不需要,与 Web 端观感一致;
  // 副作用是 Ctrl+R / Ctrl+Shift+I 等默认快捷键失效,需要时注释掉本行调试
  Menu.setApplicationMenu(null);

  if (!DEV_URL) {
    // app://ai-companion/<path> → dist/<path>(带目录穿越防护)
    protocol.handle(APP_SCHEME, (request) => {
      const url = new URL(request.url);
      const rel = decodeURIComponent(url.pathname).replace(/^\/+/, "") || "index.html";
      const filePath = path.join(DIST_DIR, rel);
      if (!filePath.startsWith(DIST_DIR)) {
        return new Response("forbidden", { status: 403 });
      }
      return net.fetch(pathToFileURL(filePath).href);
    });
  }
  createWindow();
  createTray();
  registerIpc();
});

// 托盘常驻:所有窗口关闭也不退出
app.on("window-all-closed", () => {});
app.on("before-quit", () => {
  quitting = true;
});

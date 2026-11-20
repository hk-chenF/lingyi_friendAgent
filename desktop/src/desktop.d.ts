/** preload(electron/preload.cjs)经 contextBridge 暴露的桌面能力。 */

interface DesktopBridge {
  /** 系统通知;点击通知由主进程唤起并聚焦窗口 */
  notify: (title: string, body: string) => void;
  /** 任务栏闪烁(窗口未聚焦时生效) */
  flash: () => void;
}

declare global {
  interface Window {
    desktop?: DesktopBridge; // 浏览器里直接打开 Vite dev server 时为 undefined
  }
}

export {};

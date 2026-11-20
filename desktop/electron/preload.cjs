/** preload:contextBridge 只暴露最小桌面能力(通知 / 任务栏闪烁)。 */

const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("desktop", {
  /** 系统通知;点击通知由主进程唤起窗口 */
  notify: (title, body) => ipcRenderer.send("desktop:notify", title, body),
  /** 任务栏闪烁(窗口未聚焦时) */
  flash: () => ipcRenderer.send("desktop:flash"),
});

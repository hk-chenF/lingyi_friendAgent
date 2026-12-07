/**
 * Capacitor 原生桥（仅手机 App 内生效，浏览器预览里全部为 no-op）。
 *
 * Android 原生侧（mobile/android/.../ProactiveService.kt）跑一个前台服务：
 * App 退后台 / 锁屏后仍每 30s 轮询 GET /proactive/invitations?status=pending，
 * 收到零一的主动呼唤时弹系统通知，并按语音开关调 /tts/synthesize 朗读。
 * JS 侧只需在登录/登出/切换语音开关时同步配置给原生服务。
 */

export interface MonitorConfig {
  /** 后端根地址，如 http://47.117.152.252:8000 */
  apiBase: string;
  /** 用户 JWT（Bearer） */
  token: string;
  /** 是否语音朗读提醒 */
  voiceOn: boolean;
  /** 通知标题用的人设名（默认「零一」） */
  personaName?: string;
}

interface ProactiveMonitorPlugin {
  start(options: MonitorConfig): Promise<void>;
  stop(): Promise<void>;
  updateConfig(options: Partial<MonitorConfig>): Promise<void>;
  requestPermissions(): Promise<{ granted: boolean }>;
}

interface CapacitorGlobal {
  isNativePlatform?: () => boolean;
  Plugins?: Record<string, unknown>;
}

declare global {
  interface Window {
    Capacitor?: CapacitorGlobal;
  }
}

function plugin(): ProactiveMonitorPlugin | null {
  const cap = window.Capacitor;
  if (!cap?.isNativePlatform?.()) return null;
  return (cap.Plugins?.ProactiveMonitor as ProactiveMonitorPlugin | undefined) ?? null;
}

/** 当前是否运行在手机 App（Capacitor 原生容器）内 */
export function isNativeApp(): boolean {
  return plugin() !== null;
}

/** 登录成功后调用：申请通知权限并启动前台服务。失败不阻塞聊天主流程。 */
export async function startMonitor(config: MonitorConfig): Promise<void> {
  const monitor = plugin();
  if (!monitor) return;
  try {
    await monitor.requestPermissions();
    await monitor.start(config);
  } catch {
    // 原生服务启动失败（如用户拒绝通知权限）不影响 App 前台使用
  }
}

/** 登出时调用：停止前台服务并清除保存的 token */
export async function stopMonitor(): Promise<void> {
  try {
    await plugin()?.stop();
  } catch {
    // 忽略
  }
}

/** 语音开关等配置变化时同步给原生服务 */
export async function updateMonitor(config: Partial<MonitorConfig>): Promise<void> {
  try {
    await plugin()?.updateConfig(config);
  } catch {
    // 忽略
  }
}

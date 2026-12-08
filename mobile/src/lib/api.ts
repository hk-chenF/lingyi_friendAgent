/** 后端 REST + SSE API client（瘦客户端：不存权威状态，一切以服务端为准）。 */

import {
  createSSEParser,
  type SSEEventHandler,
} from "./sse";
import type {
  Conversation,
  ConversationArchiveResult,
  Message,
  MessagePage,
  Persona,
  ProactiveInvitation,
  TokenResponse,
  User,
} from "./types";

/** 后端根地址：vite build 时由 mobile/.env 的 VITE_API_BASE 烘入（导出给原生桥传给前台服务） */
export const API_BASE: string = import.meta.env.VITE_API_BASE ?? "http://127.0.0.1:8000";
const API_ROOT = `${API_BASE}/api/v1`;

export const TOKEN_STORAGE_KEY = "ai_companion_token";

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export function getToken(): string | null {
  if (typeof window === "undefined") return null;
  return window.localStorage.getItem(TOKEN_STORAGE_KEY);
}

export function setToken(token: string): void {
  window.localStorage.setItem(TOKEN_STORAGE_KEY, token);
}

export function clearToken(): void {
  window.localStorage.removeItem(TOKEN_STORAGE_KEY);
}

async function request<T>(
  path: string,
  options: { method?: string; body?: unknown; token?: string | null } = {},
): Promise<T> {
  const { method = "GET", body, token } = options;
  const headers: Record<string, string> = {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (token) headers["Authorization"] = `Bearer ${token}`;

  const response = await fetch(`${API_ROOT}${path}`, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!response.ok) {
    let detail = `请求失败（HTTP ${response.status}）`;
    try {
      const payload = (await response.json()) as { detail?: string };
      if (payload?.detail) detail = String(payload.detail);
    } catch {
      // 非 JSON 错误体，保留默认文案
    }
    throw new ApiError(response.status, detail);
  }
  if (response.status === 204) return undefined as T; // DELETE 无响应体
  return (await response.json()) as T;
}

// ── 鉴权 ──────────────────────────────────────────────────────────

// 注册入口已移除：账号统一在开发环境创建（后端 /auth/register 仍保留供脚本建号）
export async function login(username: string, password: string): Promise<TokenResponse> {
  // 后端是 OAuth2 表单端点（/docs 授权面板兼容）
  const response = await fetch(`${API_ROOT}/auth/token`, {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({ username, password }),
  });
  if (!response.ok) {
    let detail = "登录失败";
    try {
      const payload = (await response.json()) as { detail?: string };
      if (payload?.detail) detail = payload.detail;
    } catch {
      // 保留默认文案
    }
    throw new ApiError(response.status, detail);
  }
  return (await response.json()) as TokenResponse;
}

export async function fetchMe(token: string): Promise<User> {
  return request<User>("/auth/me", { token });
}

// ── 人设与会话 ────────────────────────────────────────────────────

export async function fetchPersonas(token: string): Promise<Persona[]> {
  return request<Persona[]>("/personas", { token });
}

export async function fetchConversations(
  token: string,
  since?: string,
): Promise<Conversation[]> {
  const query = since ? `?since=${encodeURIComponent(since)}` : "";
  return request<Conversation[]>(`/conversations${query}`, { token });
}

export async function createConversation(
  token: string,
  personaId: string,
): Promise<Conversation> {
  return request<Conversation>("/conversations", {
    method: "POST",
    body: { persona_id: personaId },
    token,
  });
}

export async function deleteConversation(
  token: string,
  conversationId: string,
): Promise<void> {
  await request<void>(`/conversations/${conversationId}`, {
    method: "DELETE",
    token,
  });
}

export async function archiveConversation(
  token: string,
  conversationId: string,
): Promise<ConversationArchiveResult> {
  return request<ConversationArchiveResult>(
    `/conversations/${conversationId}/archive`,
    { method: "POST", token },
  );
}

export async function fetchMessages(
  token: string,
  conversationId: string,
  since?: string,
): Promise<MessagePage> {
  const query = since ? `?since=${encodeURIComponent(since)}` : "";
  return request<MessagePage>(`/conversations/${conversationId}/messages${query}`, {
    token,
  });
}

// ── 主动呼唤(方案文档 §3:30 秒轮询)──────────────────────────────

export async function fetchPendingInvitations(
  token: string,
): Promise<ProactiveInvitation[]> {
  return request<ProactiveInvitation[]>("/proactive/invitations?status=pending", {
    token,
  });
}

// ── TTS 语音朗读 ──────────────────────────────────────────────────

/** 整段合成返回 WAV Blob（voice.ts 播放用；契约见后端 endpoints/tts.py）。 */
export async function synthesizeSpeech(token: string, text: string): Promise<Blob> {
  const response = await fetch(`${API_ROOT}/tts/synthesize`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${token}`,
    },
    body: JSON.stringify({ text }),
  });
  if (!response.ok) {
    let detail = `语音合成失败（HTTP ${response.status}）`;
    try {
      const payload = (await response.json()) as { detail?: string };
      if (payload?.detail) detail = String(payload.detail);
    } catch {
      // 非 JSON 错误体，保留默认文案
    }
    throw new ApiError(response.status, detail);
  }
  return response.blob();
}

function base64ToBytes(b64: string): Uint8Array {
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i += 1) bytes[i] = bin.charCodeAt(i);
  return bytes;
}

// ── ASR 语音识别（语音对话输入）──────────────────────────────────

/** 整段识别：上传 WAV（16kHz 16bit 单声道，见 lib/asr.ts），返回识别文字。
 * 契约见后端 endpoints/asr.py。 */
export async function transcribeAudio(token: string, audio: Blob): Promise<string> {
  const form = new FormData();
  form.append("file", audio, "speech.wav");
  const response = await fetch(`${API_ROOT}/asr/transcribe`, {
    method: "POST",
    headers: { Authorization: `Bearer ${token}` },
    body: form,
  });
  if (!response.ok) {
    let detail = `语音识别失败（HTTP ${response.status}）`;
    try {
      const payload = (await response.json()) as { detail?: string };
      if (payload?.detail) detail = String(payload.detail);
    } catch {
      // 非 JSON 错误体，保留默认文案
    }
    throw new ApiError(response.status, detail);
  }
  return ((await response.json()) as { text?: string }).text ?? "";
}

/** 流式合成（voice.ts 分句泵用）：每句 POST /tts/stream，
 * audio 事件的 base64 块解码后逐块回调；done 结束，error 抛 ApiError。
 * 契约见后端 endpoints/tts.py。 */
export async function streamSynthesizeSpeech(
  token: string,
  text: string,
  onAudio: (chunk: Uint8Array) => void,
  signal?: AbortSignal,
): Promise<void> {
  const response = await fetch(`${API_ROOT}/tts/stream`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "text/event-stream",
      Authorization: `Bearer ${token}`,
    },
    body: JSON.stringify({ text }),
    signal,
  });
  if (!response.ok || !response.body) {
    let detail = `语音流式合成失败（HTTP ${response.status}）`;
    try {
      const payload = (await response.json()) as { detail?: string };
      if (payload?.detail) detail = String(payload.detail);
    } catch {
      // 非 JSON 错误体，保留默认文案
    }
    throw new ApiError(response.status, detail);
  }

  let errorDetail: string | null = null;
  const parser = createSSEParser((event) => {
    if (event.event === "audio") {
      onAudio(base64ToBytes((JSON.parse(event.data) as { data: string }).data));
    } else if (event.event === "error") {
      errorDetail = (JSON.parse(event.data) as { detail: string }).detail;
    }
  });
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      parser(decoder.decode(value, { stream: true }));
    }
  } finally {
    reader.releaseLock();
  }
  if (errorDetail) throw new ApiError(502, errorDetail);
}

// ── 流式对话 ──────────────────────────────────────────────────────

export interface StreamHandlers {
  onStart: (message: Message) => void;
  onDelta: (text: string) => void;
  onDone: (message: Message) => void;
  onError: (detail: string) => void;
}

/** 发送消息并消费 SSE 流；返回值表示流是否正常走完（done）。 */
export async function streamMessage(
  token: string,
  conversationId: string,
  content: string,
  handlers: StreamHandlers,
): Promise<boolean> {
  const response = await fetch(
    `${API_ROOT}/conversations/${conversationId}/messages`,
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "text/event-stream",
        Authorization: `Bearer ${token}`,
      },
      body: JSON.stringify({ content }),
    },
  );
  if (!response.ok || !response.body) {
    let detail = `对话请求失败（HTTP ${response.status}）`;
    try {
      const payload = (await response.json()) as { detail?: string };
      if (payload?.detail) detail = String(payload.detail);
    } catch {
      // 流式错误体可能非 JSON
    }
    handlers.onError(detail);
    return false;
  }

  const dispatch: SSEEventHandler = (event) => {
    try {
      if (event.event === "start") {
        handlers.onStart((JSON.parse(event.data) as { message: Message }).message);
      } else if (event.event === "delta") {
        handlers.onDelta((JSON.parse(event.data) as { text: string }).text);
      } else if (event.event === "done") {
        handlers.onDone((JSON.parse(event.data) as { message: Message }).message);
        finished = true;
      } else if (event.event === "error") {
        handlers.onError((JSON.parse(event.data) as { detail: string }).detail);
      }
    } catch {
      handlers.onError("响应流解析失败");
    }
  };
  const parser = createSSEParser(dispatch);

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let finished = false;
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      parser(decoder.decode(value, { stream: true }));
    }
  } finally {
    reader.releaseLock();
  }
  return finished;
}

export const apiBase = API_BASE;

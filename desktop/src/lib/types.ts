/** 与后端 app/schemas 的 Pydantic 契约一一对应。 */

export interface User {
  id: string;
  username: string;
  display_name: string | null;
}

export interface TokenResponse {
  access_token: string;
  token_type: string;
  expires_in: number;
}

export interface Persona {
  id: string;
  name: string;
  setting: string;
  voice: string | null;
  avatar_url: string | null;
  is_default: boolean;
}

export interface Conversation {
  id: string;
  persona_id: string;
  title: string | null;
  last_message_at: string | null;
  created_at: string;
  updated_at: string;
}

export type MessageRole = "user" | "assistant";

export interface Message {
  id: string;
  role: MessageRole;
  content: string;
  token_count: number | null;
  created_at: string;
  updated_at: string;
}

export interface MessagePage {
  items: Message[];
  has_more: boolean;
}

/** POST /conversations/{id}/archive 的结果；summary=null 表示空会话直接删除。 */
export interface ConversationArchiveResult {
  conversation_id: string;
  summary: string | null;
}

/** GET /proactive/invitations 的一行（后端 app/schemas/proactive.py）。 */
export interface ProactiveInvitation {
  id: string;
  conversation_id: string | null; // 过期被删会话后为 null，记录仍在
  persona_id: string;
  window: string;
  content: string;
  status: "pending" | "responded" | "expired";
  sent_at: string;
  responded_at: string | null;
  expires_at: string;
}

/** SSE 事件负载（对话端点模块 docstring 里的协议）。 */
export interface StreamStartPayload {
  message: Message;
}

export interface StreamDeltaPayload {
  text: string;
}

export interface StreamDonePayload {
  message: Message;
}

export interface StreamErrorPayload {
  detail: string;
}

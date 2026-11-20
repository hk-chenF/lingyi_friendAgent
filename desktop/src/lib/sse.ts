/** SSE 流解析（消费后端 POST /conversations/{id}/messages 的流式响应）。

后端事件协议（见 app/api/v1/endpoints/conversations.py docstring）：
    event=start  data={"message": Message}   已落库的用户消息
    event=delta  data={"text": "…"}          流式增量
    event=done   data={"message": Message}   已落库的完整回复
    event=error  data={"detail": "…"}        出错即终止

sse-starlette 会周期性发 `: ping` 注释行，按 SSE 规范忽略。
*/

export interface SSEEvent {
  event: string;
  data: string;
}

export type SSEEventHandler = (event: SSEEvent) => void;

/** 增量喂数据、按块切事件的解析器（处理跨 chunk 的半截事件）。 */
export function createSSEParser(onEvent: SSEEventHandler): (chunk: string) => void {
  let buffer = "";
  return (chunk: string) => {
    buffer += chunk.replace(/\r\n/g, "\n");
    let boundary = buffer.indexOf("\n\n");
    while (boundary !== -1) {
      const block = buffer.slice(0, boundary);
      buffer = buffer.slice(boundary + 2);
      const parsed = parseEventBlock(block);
      if (parsed) onEvent(parsed);
      boundary = buffer.indexOf("\n\n");
    }
  };
}

function parseEventBlock(block: string): SSEEvent | null {
  let event = "message"; // SSE 规范：缺省事件名
  let data = "";
  for (const line of block.split("\n")) {
    if (!line || line.startsWith(":")) continue; // 空行 / 注释（ping）
    if (line.startsWith("event:")) {
      event = line.slice(6).trim();
    } else if (line.startsWith("data:")) {
      data += (data ? "\n" : "") + line.slice(5).trim();
    }
  }
  if (!data) return null;
  return { event, data };
}

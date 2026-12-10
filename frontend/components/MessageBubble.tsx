"use client";

import { useCallback, useRef } from "react";
import ReactMarkdown from "react-markdown";
import rehypeKatex from "rehype-katex";
import remarkGfm from "remark-gfm";

import type { Message } from "@/lib/types";
import { speak } from "@/lib/voice";

/** 长按超过该阈值视为文本选择（复制），不触发点击重读 */
const LONG_PRESS_MS = 550;
/** 按下后移动超过该距离视为拖动（滚动/框选），不算点击 */
const MOVE_TOLERANCE_PX = 10;

/** 单条消息气泡：用户右侧纯文本，伴侣左侧 Markdown（流式增量同样渲染）。
 * 伴侣消息点击重读（语音开关开启时）：短按朗读整条，长按留给系统文本选择，互不干扰。 */
export default function MessageBubble({
  message,
  streaming = false,
  token,
  voiceOn,
}: {
  message: Message;
  streaming?: boolean;
  token: string;
  voiceOn: boolean;
}) {
  const isUser = message.role === "user";
  const pressTimer = useRef<number | null>(null);
  const pressing = useRef(false);
  const longPressed = useRef(false);
  const pressOrigin = useRef({ x: 0, y: 0 });

  const cancelPress = useCallback(() => {
    if (pressTimer.current !== null) {
      window.clearTimeout(pressTimer.current);
      pressTimer.current = null;
    }
  }, []);

  const handlePointerDown = useCallback(
    (e: React.PointerEvent<HTMLDivElement>) => {
      if (e.pointerType === "mouse" && e.button !== 0) return;
      pressing.current = true;
      longPressed.current = false;
      pressOrigin.current = { x: e.clientX, y: e.clientY };
      cancelPress();
      pressTimer.current = window.setTimeout(() => {
        longPressed.current = true; // 长按：交给系统文本选择，跳过朗读
      }, LONG_PRESS_MS);
    },
    [cancelPress],
  );

  const handlePointerMove = useCallback(
    (e: React.PointerEvent<HTMLDivElement>) => {
      if (!pressing.current) return;
      const { x, y } = pressOrigin.current;
      if (
        Math.abs(e.clientX - x) > MOVE_TOLERANCE_PX ||
        Math.abs(e.clientY - y) > MOVE_TOLERANCE_PX
      ) {
        cancelPress(); // 拖动（滚动/框选）不算点击
      }
    },
    [cancelPress],
  );

  const handlePointerUp = useCallback(() => {
    if (!pressing.current) return;
    pressing.current = false;
    cancelPress();
    if (longPressed.current) return;
    void speak(token, message.content);
  }, [cancelPress, message.content, token]);

  const handlePointerCancel = useCallback(() => {
    pressing.current = false;
    cancelPress();
  }, [cancelPress]);

  // 仅伴侣消息、非流式中、语音开关开启时可点击重读
  const readable = !isUser && !streaming && voiceOn;
  const bubbleProps = readable
    ? {
        onPointerDown: handlePointerDown,
        onPointerMove: handlePointerMove,
        onPointerUp: handlePointerUp,
        onPointerCancel: handlePointerCancel,
        title: "点击重读 · 长按选择文字",
      }
    : {};

  return (
    <div className={`flex ${isUser ? "justify-end" : "justify-start"}`}>
      <div
        {...bubbleProps}
        className={`max-w-[85%] rounded-2xl px-4 py-2.5 text-sm leading-relaxed ${
          isUser
            ? "rounded-br-md bg-neutral-900 text-white dark:bg-neutral-100 dark:text-neutral-900"
            : "rounded-bl-md border border-neutral-200 bg-white dark:border-neutral-800 dark:bg-neutral-900"
        } ${readable ? "cursor-pointer" : ""}`}
      >
        {isUser ? (
          <p className="whitespace-pre-wrap break-words">{message.content}</p>
        ) : (
          <div className="break-words">
            <ReactMarkdown remarkPlugins={[remarkGfm]} rehypePlugins={[rehypeKatex]}>
              {message.content}
            </ReactMarkdown>
            {streaming && (
              <span className="ml-0.5 inline-block h-4 w-2 animate-pulse bg-neutral-400 align-text-bottom" />
            )}
          </div>
        )}
      </div>
    </div>
  );
}
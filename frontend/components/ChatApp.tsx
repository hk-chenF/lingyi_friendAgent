"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Virtuoso } from "react-virtuoso";

import MessageBubble from "@/components/MessageBubble";
import QRCode from "qrcode";
import {
  ApiError,
  APK_FILENAME,
  APK_VERSION,
  archiveConversation,
  createConversation,
  deleteConversation,
  fetchConversations,
  fetchMessages,
  fetchPendingInvitations,
  fetchPersonas,
  streamMessage,
} from "@/lib/api";
import type { Conversation, Message, Persona, ProactiveInvitation } from "@/lib/types";
import {
  getVoiceEnabled,
  setVoiceEnabled,
  speak,
  startStreamSpeech,
  stopSpeaking,
  type StreamSpeechSession,
} from "@/lib/voice";

/** 主动呼唤轮询间隔(方案文档 §3;服务端不推送,靠增量同步) */
const POLL_INTERVAL_MS = 30_000;

export default function ChatApp({
  token,
  onLogout,
}: {
  token: string;
  onLogout: () => void;
}) {
  const [personas, setPersonas] = useState<Persona[]>([]);
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [messages, setMessages] = useState<Message[]>([]);
  const [streamText, setStreamText] = useState<string | null>(null); // null = 未在流式
  const [streamError, setStreamError] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const inputRef = useRef<HTMLTextAreaElement | null>(null);
  // 输入框随内容自动增高（上限 128px≈5 行），超出后内部滚动；避免输入法遮挡由 dvh 布局兜底
  const resizeInput = useCallback(() => {
    const el = inputRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 128)}px`;
  }, []);
  useEffect(() => {
    resizeInput();
  }, [draft, resizeInput]);
  const [bootError, setBootError] = useState<string | null>(null);
  const [archivingId, setArchivingId] = useState<string | null>(null); // 归档中的会话（LLM 蒸馏需要几秒）
  const [notice, setNotice] = useState<string | null>(null); // 归档结果等一次性提示
  const [voiceOn, setVoiceOn] = useState<boolean>(getVoiceEnabled); // 语音朗读开关（localStorage 持久化）
  const voiceOnRef = useRef(voiceOn);
  voiceOnRef.current = voiceOn;
  // 主动呼唤 pending 列表：进入呼唤会话时朗读问候用（区别于通知用的 seenInvitationIds）
  const [pendingInvitations, setPendingInvitations] = useState<ProactiveInvitation[]>([]);
  const spokenInvitationIds = useRef<Set<string>>(new Set());
  // 手机版下载栏：二维码 + APK 直链（APK 与 web 站同源，nginx /downloads/ 静态托管）
  const [qrOpen, setQrOpen] = useState(false);
  const [apkUrl, setApkUrl] = useState("");
  const [qrDataUrl, setQrDataUrl] = useState<string | null>(null);
  const streaming = streamText !== null;
  const streamingRef = useRef(false);

  // APK 直链基于当前站点 origin（同 nginx /downloads/），不硬编码域名
  useEffect(() => {
    setApkUrl(`${window.location.origin}/downloads/${APK_FILENAME}`);
  }, []);
  useEffect(() => {
    if (!qrOpen || !apkUrl) return;
    QRCode.toDataURL(apkUrl, { width: 220, margin: 1 })
      .then(setQrDataUrl)
      .catch(() => setQrDataUrl(null));
  }, [qrOpen, apkUrl]);
  // 流式朗读会话：文字流增量喂给它分句合成，语音与文字同步（voice.ts）
  const speechSessionRef = useRef<StreamSpeechSession | null>(null);

  // 轮询闭包里读最新人设,避免 stale closure
  const personasRef = useRef<Persona[]>([]);
  personasRef.current = personas;
  // null = 首轮只登记不提醒(避免刚登录就把历史 pending 全部弹通知)
  const seenInvitationIds = useRef<Set<string> | null>(null);

  // ── 初始加载：人设 + 会话列表 ──
  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const [personaList, conversationList] = await Promise.all([
          fetchPersonas(token),
          fetchConversations(token),
        ]);
        if (cancelled) return;
        setPersonas(personaList);
        setConversations(conversationList);
        if (conversationList.length > 0) setActiveId(conversationList[0].id);
      } catch (exc) {
        if (cancelled) return;
        if (exc instanceof ApiError && exc.status === 401) onLogout();
        else setBootError(exc instanceof Error ? exc.message : "加载失败");
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [token, onLogout]);

  // ── 切换会话：拉取该会话消息 ──
  useEffect(() => {
    stopSpeaking(); // 切会话不延续上一段朗读
    if (!activeId) {
      setMessages([]);
      return;
    }
    let cancelled = false;
    (async () => {
      try {
        const page = await fetchMessages(token, activeId);
        if (!cancelled) setMessages(page.items);
      } catch (exc) {
        if (!cancelled && exc instanceof ApiError && exc.status === 401) onLogout();
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [activeId, token, onLogout]);

  // ── 30s 轮询：主动呼唤通知 + 会话列表同步(方案文档 §3)──
  useEffect(() => {
    // 浏览器通知权限：问一次；被拒则回退页面内 notice 横幅
    if (typeof Notification !== "undefined" && Notification.permission === "default") {
      Notification.requestPermission().catch(() => {});
    }

    let cancelled = false;

    function notifyInvitation(invitation: ProactiveInvitation) {
      const personaName =
        personasRef.current.find((p) => p.id === invitation.persona_id)?.name ??
        "AI Companion";
      const body =
        invitation.content.length > 100
          ? `${invitation.content.slice(0, 100)}…`
          : invitation.content;
      if (
        typeof Notification !== "undefined" &&
        Notification.permission === "granted"
      ) {
        new Notification(personaName, { body });
      } else {
        showNotice(`${personaName} 来找你了：${body}`);
      }
    }

    async function poll() {
      if (streamingRef.current) return; // 流式回复期间不打扰
      try {
        const [pending, refreshed] = await Promise.all([
          fetchPendingInvitations(token),
          fetchConversations(token),
        ]);
        if (cancelled) return;

        // pending 呼唤存 state：供「点进呼唤会话朗读问候」effect 使用
        setPendingInvitations(pending);
        // 会话列表整体替换：新呼唤出现、24h 过期被删的会话消失
        setConversations(refreshed);
        setActiveId((prev) =>
          prev && refreshed.some((c) => c.id === prev)
            ? prev
            : (refreshed[0]?.id ?? null),
        );

        if (seenInvitationIds.current === null) {
          seenInvitationIds.current = new Set(pending.map((i) => i.id));
          return;
        }
        for (const invitation of pending) {
          if (seenInvitationIds.current.has(invitation.id)) continue;
          seenInvitationIds.current.add(invitation.id);
          notifyInvitation(invitation);
          // 自动切到呼唤会话(消息由 activeId effect 拉取)
          if (invitation.conversation_id) setActiveId(invitation.conversation_id);
        }
      } catch (exc) {
        if (!cancelled && exc instanceof ApiError && exc.status === 401) onLogout();
        // 其他网络抖动：静默跳过本轮
      }
    }

    void poll();
    const timer = window.setInterval(() => void poll(), POLL_INTERVAL_MS);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [token, onLogout]);

  // ── 主动呼唤：用户点进呼唤会话时，零一开口朗读问候（仅语音开关开启时；每条只读一次）──
  useEffect(() => {
    if (!activeId || !voiceOn) return;
    const invitation = pendingInvitations.find(
      (i) => i.conversation_id === activeId && !spokenInvitationIds.current.has(i.id),
    );
    if (!invitation) return;
    spokenInvitationIds.current.add(invitation.id);
    void speak(token, invitation.content);
  }, [activeId, pendingInvitations, voiceOn, token]);

  const personaById = useMemo(
    () => new Map(personas.map((p) => [p.id, p])),
    [personas],
  );
  const activeConversation = conversations.find((c) => c.id === activeId) ?? null;
  const activePersona = activeConversation
    ? (personaById.get(activeConversation.persona_id) ?? null)
    : null;

  const handleUnauthorized = useCallback(
    (exc: unknown) => {
      if (exc instanceof ApiError && exc.status === 401) onLogout();
    },
    [onLogout],
  );

  async function selectPersona(persona: Persona) {
    // 点击伙伴 = 回到 TA 最近的一次对话；从没聊过才新建（一人一性格持续相处）
    const existing = conversations.find((c) => c.persona_id === persona.id);
    if (existing) {
      setActiveId(existing.id);
      return;
    }
    await createConversationFor(persona);
  }

  async function createConversationFor(persona: Persona) {
    try {
      const conversation = await createConversation(token, persona.id);
      setConversations((prev) => [conversation, ...prev]);
      setActiveId(conversation.id);
      setStreamError(null);
    } catch (exc) {
      handleUnauthorized(exc);
      setStreamError(exc instanceof Error ? exc.message : "创建会话失败");
    }
  }

  function handleNewConversation() {
    // 手动为当前伙伴开新对话；尚未选中会话时用默认人设兜底
    const persona = activePersona ?? personas.find((p) => p.is_default) ?? personas[0];
    if (persona) void createConversationFor(persona);
  }

  function removeConversation(id: string) {
    // 从列表移除；若正是当前会话，切到剩余最近的一条（没有则回到空态）
    const rest = conversations.filter((c) => c.id !== id);
    setConversations(rest);
    if (activeId === id) setActiveId(rest[0]?.id ?? null);
  }

  async function handleDeleteConversation(conversation: Conversation) {
    if (!window.confirm("删除这段对话？AI 对这段对话的记忆也会一并消失。")) return;
    try {
      await deleteConversation(token, conversation.id);
      removeConversation(conversation.id);
    } catch (exc) {
      handleUnauthorized(exc);
      setStreamError(exc instanceof Error ? exc.message : "删除失败");
    }
  }

  async function handleArchiveConversation(conversation: Conversation) {
    const ok = window.confirm(
      "提炼归档这段对话？原文将删除，基本过程和结论会存入 AI 的长期记忆，之后聊到相关话题时能回想起来。",
    );
    if (!ok) return;
    setArchivingId(conversation.id);
    try {
      const result = await archiveConversation(token, conversation.id);
      removeConversation(conversation.id);
      showNotice(
        result.summary
          ? `已归档，AI 记住了：${result.summary}`
          : "空对话已直接删除。",
      );
    } catch (exc) {
      handleUnauthorized(exc);
      setStreamError(exc instanceof Error ? exc.message : "归档失败");
    } finally {
      setArchivingId(null);
    }
  }

  function showNotice(text: string) {
    setNotice(text);
    // 几秒后自动消失；换了新提示则由新的定时器接管
    window.setTimeout(() => setNotice((current) => (current === text ? null : current)), 8000);
  }

  function handleToggleVoice() {
    const next = !voiceOn;
    setVoiceOn(next);
    setVoiceEnabled(next); // 关闭时内部会 stopSpeaking()，在途合成一并作废
  }

  async function handleSend() {
    const content = draft.trim();
    if (!activeId || !content || streamingRef.current) return;
    setDraft("");
    setStreamError(null);
    stopSpeaking(); // 发新消息即打断上一条还在播的朗读
    // 语音开关开启：开一路流式朗读会话——边出字边分句合成，语音紧跟文字
    speechSessionRef.current = voiceOnRef.current ? startStreamSpeech(token) : null;
    streamingRef.current = true;
    setStreamText("");
    try {
      await streamMessage(token, activeId, content, {
        onStart: (message) => setMessages((prev) => [...prev, message]),
        onDelta: (text) => {
          setStreamText((prev) => (prev ?? "") + text);
          speechSessionRef.current?.push(text); // 攒够一句立即送合成
        },
        onDone: (message) => {
          setStreamText(null);
          setMessages((prev) => [...prev, message]);
          speechSessionRef.current?.finish(); // 冲出无标点收尾的残余缓冲
          speechSessionRef.current = null;
        },
        onError: (detail) => {
          setStreamText(null);
          setStreamError(detail);
          speechSessionRef.current?.finish();
          speechSessionRef.current = null;
        },
      });
    } catch (exc) {
      handleUnauthorized(exc);
      setStreamError(exc instanceof Error ? exc.message : "网络错误");
      setStreamText(null);
    } finally {
      streamingRef.current = false;
      // 刷新会话列表（标题 / 时间戳可能已被服务端更新）
      try {
        const refreshed = await fetchConversations(token);
        setConversations((prev) => {
          const knownIds = new Set(refreshed.map((c) => c.id));
          return [...refreshed, ...prev.filter((c) => !knownIds.has(c.id))];
        });
      } catch {
        // 会话列表刷新失败不影响对话
      }
    }
  }

  return (
    <div className="app-frame flex overflow-hidden">
      {/* ── 侧栏：伙伴 + 会话列表（手动新建 / 归档 / 删除） ── */}
      <aside className="flex w-72 shrink-0 flex-col border-r border-neutral-200 bg-white dark:border-neutral-800 dark:bg-neutral-900">
        <div className="flex items-center justify-between border-b border-neutral-200 px-4 py-3 dark:border-neutral-800">
          <span className="font-semibold">AI Companion</span>
          <button
            type="button"
            onClick={onLogout}
            className="text-xs text-neutral-500 hover:text-neutral-900 dark:hover:text-neutral-100"
          >
            退出登录
          </button>
        </div>

        <div className="border-b border-neutral-200 p-3 dark:border-neutral-800">
          <p className="mb-2 text-xs font-medium text-neutral-400">选择一位伙伴</p>
          <div className="space-y-2">
            {personas.map((persona) => (
              <button
                key={persona.id}
                type="button"
                onClick={() => void selectPersona(persona)}
                disabled={streaming}
                className="w-full rounded-xl border border-neutral-200 p-3 text-left transition-colors hover:border-neutral-400 disabled:opacity-50 dark:border-neutral-700 dark:hover:border-neutral-500"
              >
                <span className="text-sm font-semibold">{persona.name}</span>
                <p className="mt-1 line-clamp-2 text-xs leading-relaxed text-neutral-500 dark:text-neutral-400">
                  {persona.setting}
                </p>
              </button>
            ))}
            {personas.length === 0 && !bootError && (
              <p className="text-xs text-neutral-400">人设加载中…</p>
            )}
          </div>
        </div>

        <div className="flex items-center justify-between px-4 pt-3 pb-1">
          <span className="text-xs font-medium text-neutral-400">对话</span>
          <button
            type="button"
            onClick={handleNewConversation}
            disabled={streaming || personas.length === 0}
            className="text-xs text-neutral-500 hover:text-neutral-900 disabled:opacity-50 dark:hover:text-neutral-100"
          >
            + 新建对话
          </button>
        </div>

        <div className="flex-1 overflow-y-auto p-2">
          {conversations.map((conversation) => {
            const persona = personaById.get(conversation.persona_id);
            const isActive = conversation.id === activeId;
            const rowBusy = streaming || archivingId !== null;
            return (
              <div key={conversation.id} className="group relative mb-1">
                <button
                  type="button"
                  onClick={() => setActiveId(conversation.id)}
                  disabled={rowBusy}
                  className={`w-full rounded-lg px-3 py-2 pr-20 text-left transition-colors disabled:opacity-60 ${
                    isActive
                      ? "bg-neutral-100 dark:bg-neutral-800"
                      : "hover:bg-neutral-50 dark:hover:bg-neutral-800/50"
                  }`}
                >
                  <p className="truncate text-sm font-medium">
                    {conversation.title ?? "新对话"}
                  </p>
                  <p className="mt-0.5 truncate text-xs text-neutral-400">
                    {persona ? persona.name : ""} · {formatTime(conversation.last_message_at)}
                  </p>
                </button>
                <div className="absolute right-1.5 top-1/2 flex -translate-y-1/2 gap-0.5 opacity-0 transition-opacity group-hover:opacity-100 group-focus-within:opacity-100">
                  <button
                    type="button"
                    onClick={() => void handleArchiveConversation(conversation)}
                    disabled={rowBusy}
                    title="提炼归档：过程与结论存入记忆后删除原文"
                    className="rounded px-1.5 py-1 text-[11px] text-neutral-500 transition-colors hover:bg-neutral-200 hover:text-neutral-800 disabled:opacity-50 dark:text-neutral-400 dark:hover:bg-neutral-700 dark:hover:text-neutral-100"
                  >
                    {archivingId === conversation.id ? "归档中" : "归档"}
                  </button>
                  <button
                    type="button"
                    onClick={() => void handleDeleteConversation(conversation)}
                    disabled={rowBusy}
                    title="删除对话及其全部记忆"
                    className="rounded px-1.5 py-1 text-[11px] text-neutral-500 transition-colors hover:bg-red-50 hover:text-red-600 disabled:opacity-50 dark:text-neutral-400 dark:hover:bg-red-950/40 dark:hover:text-red-400"
                  >
                    删除
                  </button>
                </div>
              </div>
            );
          })}
        </div>
        {/* ── 手机版下载栏 ── */}
        <div className="border-t border-neutral-200 px-3 py-2 dark:border-neutral-800">
          <button
            type="button"
            onClick={() => setQrOpen(true)}
            className="flex w-full items-center justify-between rounded-lg px-3 py-2 text-sm text-neutral-600 transition-colors hover:bg-neutral-100 dark:text-neutral-300 dark:hover:bg-neutral-800"
          >
            <span>📱 手机版下载</span>
            <span className="text-[11px] text-neutral-400">{APK_VERSION}</span>
          </button>
          {qrOpen && (
            <div
              className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4"
              onClick={() => setQrOpen(false)}
            >
              <div
                className="w-[280px] rounded-2xl bg-white p-5 text-center shadow-xl dark:bg-neutral-900"
                onClick={(e) => e.stopPropagation()}
              >
                <h3 className="text-base font-semibold text-neutral-800 dark:text-neutral-100">
                  下载「零一」手机版
                </h3>
                <div className="mt-4 flex h-[220px] items-center justify-center">
                  {qrDataUrl ? (
                    // eslint-disable-next-line @next/next/no-img-element
                    <img src={qrDataUrl} alt="扫码下载 APK" className="h-[220px] w-[220px]" />
                  ) : (
                    <p className="text-xs text-neutral-400">
                      {apkUrl ? "生成二维码…" : "二维码生成失败，请用下方链接下载"}
                    </p>
                  )}
                </div>
                <p className="mt-3 break-all text-[11px] leading-4 text-neutral-400">{apkUrl}</p>
                <a
                  href={apkUrl}
                  download
                  className="mt-4 block rounded-lg bg-neutral-900 px-4 py-2 text-sm font-medium text-white transition-colors hover:bg-neutral-700 dark:bg-white dark:text-neutral-900 dark:hover:bg-neutral-200"
                >
                  直接下载 APK
                </a>
                <button
                  type="button"
                  onClick={() => setQrOpen(false)}
                  className="mt-2 w-full rounded-lg px-4 py-2 text-xs text-neutral-500 transition-colors hover:bg-neutral-100 dark:hover:bg-neutral-800"
                >
                  关闭
                </button>
              </div>
            </div>
          )}
        </div>
      </aside>

      {/* ── 主区：当前会话 ── */}
      <main className="flex min-w-0 flex-1 flex-col">
        <header className="flex items-center justify-between gap-3 border-b border-neutral-200 px-6 py-3 dark:border-neutral-800">
          <div className="min-w-0">
            <h1 className="text-base font-semibold">
              {activePersona ? activePersona.name : "AI Companion"}
            </h1>
            {activePersona?.voice && (
              <p className="mt-0.5 line-clamp-1 text-xs text-neutral-400">
                {activePersona.voice}
              </p>
            )}
          </div>
          <button
            type="button"
            onClick={handleToggleVoice}
            title={
              voiceOn
                ? "关闭语音：AI 回复与呼唤问候不再朗读"
                : "开启语音：AI 回复整段朗读，点进呼唤会话时读出问候"
            }
            className={`shrink-0 rounded-lg border px-3 py-1.5 text-xs font-medium transition-colors ${
              voiceOn
                ? "border-neutral-900 bg-neutral-900 text-white dark:border-neutral-100 dark:bg-neutral-100 dark:text-neutral-900"
                : "border-neutral-300 text-neutral-500 hover:border-neutral-400 dark:border-neutral-700 dark:text-neutral-400 dark:hover:border-neutral-500"
            }`}
          >
            {voiceOn ? "🔊 语音开" : "🔇 语音关"}
          </button>
        </header>

        <div className="min-h-0 flex-1">
          {bootError && (
            <p className="mx-auto mt-10 max-w-md rounded-lg bg-red-50 px-4 py-3 text-center text-sm text-red-600 dark:bg-red-950/40 dark:text-red-400">
              {bootError}
            </p>
          )}
          {!activeId && !bootError && (
            <div className="mx-auto mt-10 max-w-md text-center text-sm text-neutral-400">
              从左侧选择一位伙伴，开始你们的第一次对话吧。
              <br />
              聊过的事 TA 会慢慢记住。
            </div>
          )}
          {activeId && !bootError && (
            <Virtuoso
              key={activeId}
              className="h-full"
              followOutput="smooth"
              initialTopMostItemIndex={Math.max(0, messages.length - 1)}
              data={messages}
              itemContent={(_, message) => (
                <div className="mx-auto max-w-2xl px-6 py-1.5">
                  <MessageBubble message={message} token={token} voiceOn={voiceOn} />
                </div>
              )}
              components={{
                Footer: () =>
                  streamText !== null ? (
                    <div className="mx-auto max-w-2xl px-6 py-1.5">
                      <MessageBubble
                        streaming
                        token={token}
                        voiceOn={voiceOn}
                        message={{
                          id: "streaming",
                          role: "assistant",
                          content: streamText,
                          token_count: null,
                          created_at: new Date().toISOString(),
                          updated_at: new Date().toISOString(),
                        }}
                      />
                    </div>
                  ) : null,
              }}
            />
          )}
        </div>

        {notice && (
          <div className="border-t border-sky-100 bg-sky-50 px-6 py-2 text-sm text-sky-700 dark:border-sky-900/50 dark:bg-sky-950/30 dark:text-sky-300">
            <p className="mx-auto max-w-2xl line-clamp-3">{notice}</p>
          </div>
        )}
        {streamError && (
          <div className="border-t border-red-100 bg-red-50 px-6 py-2 text-sm text-red-600 dark:border-red-900/50 dark:bg-red-950/30 dark:text-red-400">
            {streamError}
          </div>
        )}

        <footer className="border-t border-neutral-200 p-4 dark:border-neutral-800">
          <div className="mx-auto flex max-w-2xl items-end gap-3">
            <textarea
              ref={inputRef}
              value={draft}
              onChange={(e) => {
                setDraft(e.target.value);
                resizeInput();
              }}
              onKeyDown={(e) => {
                // Enter 发送；中文输入法组词中的 Enter 不算（isComposing）
                if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                  e.preventDefault();
                  void handleSend();
                }
              }}
              rows={1}
              placeholder={activeId ? "说点什么…" : "先在左侧选择伙伴"}
              disabled={!activeId}
              className="max-h-32 min-h-11 flex-1 resize-none overflow-y-auto rounded-xl border border-neutral-300 bg-white px-4 py-2.5 text-sm outline-none focus:border-neutral-500 disabled:opacity-60 dark:border-neutral-700 dark:bg-neutral-900"
            />
            <button
              type="button"
              onClick={() => void handleSend()}
              disabled={!activeId || streaming || !draft.trim()}
              className="h-11 rounded-xl bg-neutral-900 px-5 text-sm font-semibold text-white transition-opacity disabled:opacity-40 dark:bg-neutral-100 dark:text-neutral-900"
            >
              {streaming ? "回复中…" : "发送"}
            </button>
          </div>
        </footer>
      </main>
    </div>
  );
}

function formatTime(iso: string | null): string {
  if (!iso) return "";
  const date = new Date(iso);
  const now = new Date();
  const sameDay = date.toDateString() === now.toDateString();
  const time = `${String(date.getHours()).padStart(2, "0")}:${String(date.getMinutes()).padStart(2, "0")}`;
  return sameDay ? time : `${date.getMonth() + 1}月${date.getDate()}日 ${time}`;
}

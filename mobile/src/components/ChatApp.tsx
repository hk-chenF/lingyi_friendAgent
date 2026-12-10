import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Virtuoso } from "react-virtuoso";

import MessageBubble from "@/components/MessageBubble";
import {
  API_BASE,
  ApiError,
  archiveConversation,
  createConversation,
  deleteConversation,
  fetchConversations,
  fetchMessages,
  fetchPendingInvitations,
  fetchPersonas,
  streamMessage,
  transcribeAudio,
} from "@/lib/api";
import { startRecording, type RecordingSession } from "@/lib/asr";
import { isNativeApp, startMonitor, stopMonitor, updateMonitor } from "@/lib/native";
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
// 构建时由 vite.config define 注入（来源 package.json version）
const APP_VERSION = (import.meta.env.VITE_APP_VERSION ?? "") as string;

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
  // 输入框随内容自动增高（上限 128px≈5 行），超出后内部滚动；键盘遮挡由原生层 IME insets 修复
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
  // 语音对话输入：recording 非空 = 正在录音（含已录秒数）；asrBusy = 识别中
  const [asrBusy, setAsrBusy] = useState(false);
  const [recording, setRecording] = useState<{ seconds: number } | null>(null);
  const recorderRef = useRef<RecordingSession | null>(null);
  const micTimerRef = useRef<number | null>(null);
  // 录音最长 240s（对齐后端识别模型时长上限），到点自动收声
  const MAX_RECORD_SECONDS = 240;
  const [drawerOpen, setDrawerOpen] = useState(false); // 手机抽屉侧栏：默认收起，汉堡按钮滑出
  // 主动呼唤 pending 列表：进入呼唤会话时朗读问候用（区别于通知用的 seenInvitationIds）
  const [pendingInvitations, setPendingInvitations] = useState<ProactiveInvitation[]>([]);
  const spokenInvitationIds = useRef<Set<string>>(new Set());
  const streaming = streamText !== null;
  const streamingRef = useRef(false);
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

  // ── 原生前台服务：App 退后台/锁屏后仍轮询主动呼唤，弹系统通知 + 语音朗读（native.ts）──
  // 登录后启动并下发 token/语音开关；登出或组件卸载即停止。浏览器预览里全部 no-op。
  useEffect(() => {
    if (!isNativeApp()) return;
    void startMonitor({
      apiBase: API_BASE,
      token,
      voiceOn: voiceOnRef.current,
      personaName: "零一",
    });
    return () => {
      void stopMonitor();
    };
  }, [token]);

  // 语音开关变化同步给原生服务（后台收到呼唤时是否朗读跟随此开关）
  useEffect(() => {
    void updateMonitor({ voiceOn });
  }, [voiceOn]);

  // ── 30s 轮询：主动呼唤通知 + 会话列表同步(方案文档 §3)──
  useEffect(() => {
    let cancelled = false;

    // App 在前台时提醒走页内横幅；后台的系统通知/语音由原生前台服务负责，两边不重复
    function notifyInvitation(invitation: ProactiveInvitation) {
      const personaName =
        personasRef.current.find((p) => p.id === invitation.persona_id)?.name ??
        "零一";
      const body =
        invitation.content.length > 100
          ? `${invitation.content.slice(0, 100)}…`
          : invitation.content;
      showNotice(`${personaName} 来找你了：${body}`);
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
    setDrawerOpen(false); // 选完即收起抽屉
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
      setDrawerOpen(false); // 新建会话后收起抽屉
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

  // ── 语音对话输入：点击开始录音，再点结束 → 识别 → 自动发送 ──

  function handleMicCancel() {
    if (micTimerRef.current !== null) {
      window.clearInterval(micTimerRef.current);
      micTimerRef.current = null;
    }
    recorderRef.current?.cancel();
    recorderRef.current = null;
    setRecording(null);
  }

  async function handleMicStart() {
    if (!activeId || streamingRef.current || asrBusy) return;
    try {
      recorderRef.current = await startRecording();
    } catch (exc) {
      setStreamError(exc instanceof Error ? exc.message : "无法开始录音：请检查麦克风权限");
      return;
    }
    const startAt = Date.now();
    setRecording({ seconds: 0 });
    micTimerRef.current = window.setInterval(() => {
      const seconds = Math.floor((Date.now() - startAt) / 1000);
      setRecording({ seconds });
      if (seconds >= MAX_RECORD_SECONDS) void handleMicStop(); // 到点上限自动收声
    }, 1000);
  }

  async function handleMicStop() {
    if (micTimerRef.current !== null) {
      window.clearInterval(micTimerRef.current);
      micTimerRef.current = null;
    }
    const session = recorderRef.current;
    recorderRef.current = null;
    setRecording(null);
    if (!session) return;
    setAsrBusy(true);
    try {
      const audio = await session.stop();
      if (!audio) return; // 无有效数据（开始即取消等）
      const text = (await transcribeAudio(token, audio)).trim();
      if (!text) {
        setStreamError("没有听清，请再说一遍");
        return;
      }
      await sendMessage(text); // 识别成功即自动发送，零一直接回答并朗读
    } catch (exc) {
      handleUnauthorized(exc);
      setStreamError(exc instanceof Error ? exc.message : "语音识别失败");
    } finally {
      setAsrBusy(false);
    }
  }

  // 组件卸载时（登出/退出）结束在途录音
  useEffect(
    () => () => {
      handleMicCancel();
    },
    [],
  );

  function handleSend() {
    const content = draft.trim();
    if (content) void sendMessage(content);
  }

  /** 发送一条消息（文字按钮 / 语音识别共用；流式回复 + 语音朗读） */
  async function sendMessage(content: string) {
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
    <div className="relative app-frame flex overflow-hidden">
      {/* ── 遮罩：点击关闭抽屉 ── */}
      {drawerOpen && (
        <div
          className="fixed inset-0 z-30 bg-[rgba(0,0,0,0.45)]"
          onClick={() => setDrawerOpen(false)}
          aria-hidden
        />
      )}
      {/* ── 抽屉侧栏：伙伴 + 会话列表（手机版由桌面端固定侧栏改为滑出式） ── */}
      <aside
        /* 旧内核 WebView（<Chrome 104）不认识 v4 的 translate 属性，
           抽屉隐藏改用 left 偏移实现，全内核兼容 */
        className={`fixed inset-y-0 z-40 flex w-72 shrink-0 flex-col border-r border-neutral-200 bg-white pt-[env(safe-area-inset-top)] transition-[left] duration-200 dark:border-neutral-800 dark:bg-neutral-900 ${
          drawerOpen ? "left-0" : "-left-72"
        }`}
      >
        <div className="flex items-center justify-between border-b border-neutral-200 px-4 py-3 dark:border-neutral-800">
          <span className="font-semibold">零一</span>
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
                  onClick={() => {
                    setActiveId(conversation.id);
                    setDrawerOpen(false);
                  }}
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
                {/* 触屏无 hover：归档/删除常显 */}
                <div className="absolute inset-y-0 right-1.5 flex items-center gap-0.5">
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

        <p className="mt-auto border-t border-neutral-200 px-4 py-2 text-[11px] text-neutral-400 dark:border-neutral-800 dark:text-neutral-500">
          零一 {APP_VERSION ? `v${APP_VERSION}` : "dev"}
        </p>
      </aside>

      {/* ── 主区：当前会话 ── */}
      <main className="flex min-w-0 flex-1 flex-col">
        <header className="flex items-center justify-between gap-3 border-b border-neutral-200 px-3 py-3 pt-[calc(0.75rem+env(safe-area-inset-top))] dark:border-neutral-800">
          <div className="flex min-w-0 items-center gap-1">
            {/* 汉堡按钮：滑出抽屉侧栏 */}
            <button
              type="button"
              onClick={() => setDrawerOpen(true)}
              aria-label="打开侧栏"
              className="-ml-1 shrink-0 rounded-lg p-2 text-neutral-500 active:bg-neutral-100 dark:text-neutral-400 dark:active:bg-neutral-800"
            >
              <svg
                width="20"
                height="20"
                viewBox="0 0 20 20"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.8"
                strokeLinecap="round"
              >
                <path d="M3 5h14M3 10h14M3 15h14" />
              </svg>
            </button>
            <div className="min-w-0">
              <h1 className="text-base font-semibold">
                {activePersona ? activePersona.name : "零一"}
              </h1>
              {activePersona?.voice && (
                <p className="mt-0.5 line-clamp-1 text-xs text-neutral-400">
                  {activePersona.voice}
                </p>
              )}
            </div>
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
            <div className="mx-auto mt-10 max-w-md px-6 text-center text-sm text-neutral-400">
              点左上角菜单选择一位伙伴，开始你们的第一次对话吧。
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
                <div className="mx-auto max-w-2xl px-3 py-1.5">
                  <MessageBubble message={message} token={token} voiceOn={voiceOn} />
                </div>
              )}
              components={{
                Footer: () =>
                  streamText !== null ? (
                    <div className="mx-auto max-w-2xl px-3 py-1.5">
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
          <div className="border-t border-sky-100 bg-sky-50 px-3 py-2 text-sm text-sky-700 dark:border-sky-900/50 dark:bg-sky-950/30 dark:text-sky-300">
            <p className="mx-auto max-w-2xl line-clamp-3">{notice}</p>
          </div>
        )}
        {streamError && (
          <div className="border-t border-red-100 bg-red-50 px-3 py-2 text-sm text-red-600 dark:border-red-900/50 dark:bg-red-950/30 dark:text-red-400">
            {streamError}
          </div>
        )}

        <footer className="border-t border-neutral-200 p-4 pb-[calc(1rem+env(safe-area-inset-bottom))] dark:border-neutral-800">
          <div className="mx-auto flex max-w-2xl items-end gap-2">
            {/* 语音对话输入：点一下开始录音，再说完了点一下结束 → 识别 → 自动发送 */}
            <button
              type="button"
              onClick={() => (recording ? void handleMicStop() : void handleMicStart())}
              onContextMenu={(e) => {
                // 长按/右键 = 取消本次录音（误触时兜底）
                if (recording) {
                  e.preventDefault();
                  handleMicCancel();
                }
              }}
              disabled={(!activeId || streaming || asrBusy) && !recording}
              title={
                recording
                  ? `正在听…再点一下结束并发送（右键/长按取消）`
                  : asrBusy
                    ? "正在识别…"
                    : "语音对话：点一下开始录音，说完再点一下发送给零一"
              }
              className={`flex h-11 shrink-0 items-center gap-1.5 rounded-xl border px-3 text-sm font-medium transition-colors disabled:opacity-40 ${
                recording
                  ? "border-red-500 bg-red-50 text-red-600 dark:bg-red-950/40 dark:text-red-400"
                  : "border-neutral-300 text-neutral-600 hover:border-neutral-400 dark:border-neutral-700 dark:text-neutral-300 dark:hover:border-neutral-500"
              }`}
            >
              {asrBusy ? (
                "识别中…"
              ) : recording ? (
                <>
                  <span className="h-2 w-2 animate-pulse rounded-full bg-red-500" />
                  {recording.seconds}s · 结束
                </>
              ) : (
                "🎤 语音"
              )}
            </button>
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
              placeholder={activeId ? "说点什么…" : "先在菜单里选择伙伴"}
              disabled={!activeId}
              className="max-h-32 min-h-11 flex-1 resize-none overflow-y-auto rounded-xl border border-neutral-300 bg-white px-4 py-2.5 text-sm outline-none focus:border-neutral-500 disabled:opacity-60 dark:border-neutral-700 dark:bg-neutral-900"
            />
            <button
              type="button"
              onClick={() => void handleSend()}
              disabled={!activeId || streaming || asrBusy || recording !== null || !draft.trim()}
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

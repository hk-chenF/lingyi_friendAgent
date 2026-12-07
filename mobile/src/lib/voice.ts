/** 语音朗读：全局开关（localStorage 持久化）+ 单实例播放。
 *
 * 两条播放路径（同一时刻只有一路声音，新朗读永远打断旧的）：
 * - 对话回复（2026-11 流式改造）：文字流按标点切句，每句 POST /tts/stream，
 *   base64 音频块（24kHz 16bit 单声道 PCM，每句首块带 WAV 头）喂 Web Audio
 *   无缝排队播放——语音与文字同步流式说，滞后约一句；
 * - 主动呼唤问候：整段 POST /tts/synthesize 拿完整 WAV，用 HTMLAudioElement 播。
 * 开关关闭时，AI 回复与主动呼唤问候都不朗读。
 */

import { streamSynthesizeSpeech, synthesizeSpeech } from "./api";

export const VOICE_PREF_KEY = "ai_companion_voice_on";

/** 单次送合成的最大字数，与后端 TTSSynthesizeRequest 上限一致 */
const MAX_SPEAK_CHARS = 2000;
/** 分句缓冲上限：迟迟等不到标点也要送合成，避免语音落后文字太远 */
const MAX_PENDING_CHARS = 150;
/** 上游合成固定 24kHz 16bit 单声道（见后端 synthesizer.py） */
const SAMPLE_RATE = 24000;

let current: HTMLAudioElement | null = null;
// 播放代际：新朗读 / 关开关 / 切会话时 +1，令在途合成与分句会话作废
let generation = 0;

// ── Web Audio 流式播放状态 ──
let audioCtx: AudioContext | null = null;
let nextStartTime = 0; // 无缝调度游标：下一块 PCM 的起播时刻
let activeSources: AudioBufferSourceNode[] = [];
let streamController: AbortController | null = null;

export function getVoiceEnabled(): boolean {
  if (typeof window === "undefined") return false;
  // 手机端默认开启：语音提醒是移动端核心诉求（web 端副本仍默认关）
  return window.localStorage.getItem(VOICE_PREF_KEY) !== "0";
}

export function setVoiceEnabled(on: boolean): void {
  window.localStorage.setItem(VOICE_PREF_KEY, on ? "1" : "0");
  if (!on) stopSpeaking();
}

export function stopSpeaking(): void {
  generation += 1;
  disposeAudio();
  stopStreamAudio();
}

// ── 路径一：整段合成播放（主动呼唤问候） ──────────────────────────

/** 整段合成并播放；失败只 console.warn（朗读是增强功能，不打扰对话）。 */
export async function speak(token: string, text: string): Promise<void> {
  const content = text.trim().slice(0, MAX_SPEAK_CHARS);
  if (!content) return;
  generation += 1;
  const gen = generation;
  disposeAudio();
  stopStreamAudio();
  try {
    const blob = await synthesizeSpeech(token, content);
    if (gen !== generation) return; // 已被打断（关开关 / 新朗读 / 切会话）
    const url = URL.createObjectURL(blob);
    const audio = new Audio(url);
    current = audio;
    audio.onended = () => {
      if (current === audio) disposeAudio();
    };
    await audio.play();
  } catch (exc) {
    if (gen === generation) console.warn("voice: 朗读失败", exc);
  }
}

function disposeAudio(): void {
  if (current) {
    current.pause();
    if (current.src.startsWith("blob:")) URL.revokeObjectURL(current.src);
    current = null;
  }
}

// ── 路径二：对话回复流式朗读（分句泵 + Web Audio 无缝排队） ────────

export interface StreamSpeechSession {
  /** 喂入文字流增量：内部按标点切句，切出的整句立即送合成 */
  push(chunkText: string): void;
  /** 文字流结束：把剩余缓冲（无标点收尾的尾巴）送出 */
  finish(): void;
}

/** 开启一路流式朗读会话；自动打断上一路声音。
 * 句子级请求按 Promise 链顺序执行，保证播放顺序 = 文字顺序。 */
export function startStreamSpeech(token: string): StreamSpeechSession {
  generation += 1;
  const gen = generation;
  disposeAudio();
  stopStreamAudio();
  primeAudio(); // 在发送按钮的手势内提前创建/解锁 AudioContext，避免异步回调里 resume 被拒
  const controller = new AbortController();
  streamController = controller;

  let buffer = "";
  let chain: Promise<void> = Promise.resolve();

  const speakSentence = (sentence: string): void => {
    chain = chain.then(async () => {
      if (gen !== generation) return; // 会话已作废（被打断/关开关）
      let first = true; // 每句是独立合成流：首块自带 WAV RIFF 头
      try {
        await streamSynthesizeSpeech(
          token,
          sentence,
          (bytes) => {
            if (gen !== generation) return;
            schedulePCM(stripWavHeader(bytes, first));
            first = false;
          },
          controller.signal,
        );
      } catch (exc) {
        if (gen === generation && !isAbortError(exc)) {
          console.warn("voice: 流式朗读失败（跳过该句）", exc);
        }
      }
    });
  };

  const drain = (): void => {
    for (;;) {
      const m = /[。！？!?；;…\n]/.exec(buffer);
      if (!m) break;
      const sentence = buffer.slice(0, m.index + 1).trim();
      buffer = buffer.slice(m.index + 1);
      if (hasSpeechChars(sentence)) speakSentence(sentence.slice(0, MAX_SPEAK_CHARS));
    }
    if (buffer.length >= MAX_PENDING_CHARS) {
      const sentence = buffer.trim();
      buffer = "";
      if (hasSpeechChars(sentence)) speakSentence(sentence.slice(0, MAX_SPEAK_CHARS));
    }
  };

  return {
    push(chunkText: string) {
      if (gen !== generation) return;
      buffer += chunkText;
      drain();
    },
    finish() {
      if (gen !== generation) return;
      const rest = buffer.trim();
      buffer = "";
      if (hasSpeechChars(rest)) speakSentence(rest.slice(0, MAX_SPEAK_CHARS));
    },
  };
}

/** 有实际可朗读内容（汉字/字母/数字），过滤纯标点、纯符号片段 */
function hasSpeechChars(text: string): boolean {
  return /[\u4e00-\u9fffA-Za-z0-9]/.test(text);
}

function isAbortError(exc: unknown): boolean {
  return exc instanceof DOMException && exc.name === "AbortError";
}

function stopStreamAudio(): void {
  if (streamController) {
    streamController.abort();
    streamController = null;
  }
  for (const src of activeSources) {
    src.onended = null;
    try {
      src.stop();
    } catch {
      // 尚未 start 或已结束的 source，忽略
    }
    src.disconnect();
  }
  activeSources = [];
  nextStartTime = 0;
}

function ensureContext(): AudioContext {
  if (!audioCtx) {
    try {
      audioCtx = new AudioContext({ sampleRate: SAMPLE_RATE });
    } catch {
      // 旧内核 WebView 不支持指定采样率：用系统采样率建上下文，播放时重采样
      audioCtx = new AudioContext();
    }
  }
  if (audioCtx.state === "suspended") void audioCtx.resume();
  return audioCtx;
}

/** 在用户手势内调用：提前创建并解锁 AudioContext（失败静默，播放时还会再试） */
export function primeAudio(): void {
  try {
    ensureContext();
  } catch {
    // 忽略：schedulePCM 时会再次尝试并上报错误
  }
}

/** 语音失败上报：ChatApp 监听该事件弹页内横幅，手机上能看到失败原因 */
function reportVoiceError(detail: string): void {
  window.dispatchEvent(new CustomEvent("ai-voice-error", { detail }));
}

/** 每句合成流的首块带 WAV 容器头（RIFF/fmt/data），剥壳取纯 PCM；后续块本身就是 PCM。 */
function stripWavHeader(bytes: Uint8Array, isFirst: boolean): Uint8Array {
  if (!isFirst) return bytes;
  const tag = (offset: number): string =>
    String.fromCharCode(bytes[offset], bytes[offset + 1], bytes[offset + 2], bytes[offset + 3]);
  if (bytes.length < 44 || tag(0) !== "RIFF") return bytes;
  let offset = 12;
  while (offset + 8 <= bytes.length) {
    const id = tag(offset);
    const size = new DataView(bytes.buffer, bytes.byteOffset + offset + 4, 4).getUint32(0, true);
    if (id === "data") return bytes.slice(offset + 8);
    offset += 8 + size + (size % 2);
  }
  return bytes.slice(44); // 兜底：按标准 44 字节头剥
}

/** PCM（16bit LE）→ AudioBuffer，按调度游标无缝接排；游标落后于播放头时重新对齐。 */
function schedulePCM(pcm: Uint8Array): void {
  const sampleCount = Math.floor(pcm.length / 2);
  if (sampleCount === 0) return;
  const ctx = ensureContext();
  const buf = ctx.createBuffer(1, sampleCount, SAMPLE_RATE);
  const channel = buf.getChannelData(0);
  const view = new DataView(pcm.buffer, pcm.byteOffset, sampleCount * 2);
  for (let i = 0; i < sampleCount; i += 1) channel[i] = view.getInt16(i * 2, true) / 32768;
  const src = ctx.createBufferSource();
  src.buffer = buf;
  src.connect(ctx.destination);
  const lead = ctx.currentTime + 0.05; // 首块/断档后留 50ms 余量再起播
  if (nextStartTime < lead) nextStartTime = lead;
  src.start(nextStartTime);
  nextStartTime += buf.duration;
  activeSources.push(src);
  src.onended = () => {
    activeSources = activeSources.filter((s) => s !== src);
    src.disconnect();
  };
}

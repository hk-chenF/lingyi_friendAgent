/** 语音朗读：全局开关（localStorage 持久化）+ 单实例播放。
 *
 * 方案（2026-11 需求）：AI 回复流式文字出完（done）后，把完整文本一次性
 * POST /tts/synthesize 合成完整 WAV 再播放——不按 delta 分句合成，保证语音
 * 完整不断续；新朗读永远打断旧的（同一时刻只有一路声音）。
 * 开关关闭时，AI 回复与主动呼唤问候都不朗读。
 */

import { synthesizeSpeech } from "./api";

export const VOICE_PREF_KEY = "ai_companion_voice_on";

/** 单次送合成的最大字数，与后端 TTSSynthesizeRequest 上限一致 */
const MAX_SPEAK_CHARS = 2000;

let current: HTMLAudioElement | null = null;
// 播放代际：新朗读 / 关开关 / 切会话时 +1，令在途合成请求作废
let generation = 0;

export function getVoiceEnabled(): boolean {
  if (typeof window === "undefined") return false;
  return window.localStorage.getItem(VOICE_PREF_KEY) === "1";
}

export function setVoiceEnabled(on: boolean): void {
  window.localStorage.setItem(VOICE_PREF_KEY, on ? "1" : "0");
  if (!on) stopSpeaking();
}

export function stopSpeaking(): void {
  generation += 1;
  disposeAudio();
}

/** 整段合成并播放；失败只 console.warn（朗读是增强功能，不打扰对话）。 */
export async function speak(token: string, text: string): Promise<void> {
  const content = text.trim().slice(0, MAX_SPEAK_CHARS);
  if (!content) return;
  generation += 1;
  const gen = generation;
  disposeAudio();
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

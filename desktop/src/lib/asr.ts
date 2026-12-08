/** 语音对话输入：录音 → 16kHz 16bit 单声道 WAV → POST /asr/transcribe 识别。
 *
 * 采集用 MediaRecorder（webm/opus 优先，iOS WebView 回退 mp4），停止后经
 * AudioContext 解码并按 16kHz 重采样编码 WAV：容器与采样率跨端可控，
 * 后端与识别模型（qwen3-asr-flash）最稳。
 * 解码失败时原样返回原始容器（webm/mp4），交给后端尽力而为——语音是增强
 * 功能，不做致命错误（错误由 ChatApp 提示，不阻塞文字对话）。
 * 与 mobile/src/lib/asr.ts 镜像结构（两端平移）。Electron 默认放行
 * 渲染进程的 getUserMedia（未设 permissionRequestHandler 时自动批准）。
 */

export const ASR_TARGET_RATE = 16000;

export interface RecordingSession {
  /** 结束录音并返回识别用音频 Blob；已取消/已结束时返回 null */
  stop(): Promise<Blob | null>;
  /** 放弃本次录音：停止轨道、丢弃数据 */
  cancel(): void;
}

export function isVoiceInputSupported(): boolean {
  return (
    typeof navigator !== "undefined" &&
    !!navigator.mediaDevices?.getUserMedia &&
    typeof MediaRecorder !== "undefined"
  );
}

let decodeCtx: AudioContext | null = null;

function getDecodeContext(): AudioContext {
  if (!decodeCtx) {
    const Ctor =
      window.AudioContext ??
      (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
    if (!Ctor) throw new Error("当前环境不支持音频解码");
    decodeCtx = new Ctor();
  }
  if (decodeCtx.state === "suspended") void decodeCtx.resume();
  return decodeCtx;
}

function pickMimeType(): string | null {
  const candidates = [
    "audio/webm;codecs=opus",
    "audio/webm",
    "audio/mp4",
    "audio/ogg;codecs=opus",
  ];
  for (const mime of candidates) {
    if (MediaRecorder.isTypeSupported(mime)) return mime;
  }
  return null;
}

/** 开始录音（请求麦克风权限）；不支持/被拒时抛错 */
export async function startRecording(): Promise<RecordingSession> {
  if (!isVoiceInputSupported()) {
    throw new Error("当前环境不支持录音（需浏览器麦克风权限）");
  }
  let stream: MediaStream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: true });
  } catch (exc) {
    // getUserMedia 失败根因映射（NotAllowedError=权限被拒，NotReadableError=设备占用）
    const name = (exc as DOMException)?.name;
    if (name === "NotAllowedError") {
      throw new Error("麦克风权限被拒绝：请在系统设置中允许本应用使用麦克风后重试");
    }
    if (name === "NotReadableError") {
      throw new Error("麦克风被其他应用占用，请关闭占用麦克风的软件后重试");
    }
    if (name === "NotFoundError" || name === "OverconstrainedError") {
      throw new Error("未检测到可用麦克风设备");
    }
    throw exc;
  }
  let recorder: MediaRecorder;
  const mime = pickMimeType();
  try {
    recorder = mime ? new MediaRecorder(stream, { mimeType: mime }) : new MediaRecorder(stream);
  } catch {
    recorder = new MediaRecorder(stream);
  }
  const chunks: Blob[] = [];
  recorder.ondataavailable = (e) => {
    if (e.data && e.data.size > 0) chunks.push(e.data);
  };
  const stopped = new Promise<void>((resolve) => {
    recorder.onstop = () => resolve();
  });
  recorder.start(250);

  let finished = false;
  const teardown = () => {
    for (const track of stream.getTracks()) {
      try {
        track.stop();
      } catch {
        // 轨道已结束，忽略
      }
    }
  };

  return {
    async stop(): Promise<Blob | null> {
      if (finished) return null;
      finished = true;
      if (recorder.state !== "inactive") recorder.stop();
      await stopped;
      teardown();
      if (chunks.length === 0) return null;
      const raw = new Blob(chunks, { type: recorder.mimeType });
      try {
        return await blobToWav(raw);
      } catch (exc) {
        console.warn("voice input: WAV 转换失败，原样上传", exc);
        return raw;
      }
    },
    cancel() {
      if (finished) return;
      finished = true;
      if (recorder.state !== "inactive") {
        try {
          recorder.stop();
        } catch {
          // 忽略
        }
      }
      teardown();
    },
  };
}

/** 任意容器音频 → 16kHz 16bit 单声道 WAV */
export async function blobToWav(raw: Blob): Promise<Blob> {
  const arrayBuffer = await raw.arrayBuffer();
  const audio = await getDecodeContext().decodeAudioData(arrayBuffer);
  return encodeWav(audio.getChannelData(0), audio.sampleRate);
}

/** Float32 采样 → WAV（线性插值重采样到 16kHz；说话场景可接受，无第三方依赖） */
function encodeWav(samples: Float32Array, sourceRate: number): Blob {
  const ratio = sourceRate / ASR_TARGET_RATE;
  const outLen = Math.max(1, Math.round(samples.length / ratio));
  const pcm = new Int16Array(outLen);
  for (let i = 0; i < outLen; i += 1) {
    const s = samples[Math.min(samples.length - 1, Math.floor(i * ratio))] ?? 0;
    pcm[i] = s < 0 ? Math.max(-32768, Math.round(s * 32768)) : Math.min(32767, Math.round(s * 32767));
  }
  const buffer = new ArrayBuffer(44 + pcm.length * 2);
  const view = new DataView(buffer);
  const writeStr = (offset: number, text: string) => {
    for (let i = 0; i < text.length; i += 1) view.setUint8(offset + i, text.charCodeAt(i));
  };
  writeStr(0, "RIFF");
  view.setUint32(4, 36 + pcm.length * 2, true);
  writeStr(8, "WAVE");
  writeStr(12, "fmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true); // PCM
  view.setUint16(22, 1, true); // 单声道
  view.setUint32(24, ASR_TARGET_RATE, true);
  view.setUint32(28, ASR_TARGET_RATE * 2, true); // 16bit 单声道字节率
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  writeStr(36, "data");
  view.setUint32(40, pcm.length * 2, true);
  new Int16Array(buffer, 44).set(pcm);
  return new Blob([buffer], { type: "audio/wav" });
}
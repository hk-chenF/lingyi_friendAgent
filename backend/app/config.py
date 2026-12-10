"""应用配置（pydantic-settings）。

所有配置经环境变量 / 仓库根目录 `.env` 注入，不在代码中硬编码（§5）。
本地开发从 backend/ 目录启动时，`../.env` 即仓库根目录的 .env。
"""

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=("../.env", ".env"),
        env_file_encoding="utf-8",
        env_prefix="APP_",
        extra="ignore",
    )

    # ── 应用基础 ──
    env: Literal["dev", "staging", "prod"] = "dev"
    database_url: str = "postgresql+asyncpg://ai_companion:ai_companion@localhost:5432/ai_companion"
    redis_url: str = "redis://localhost:6379/0"

    # ── 鉴权（JWT，用户层）──
    # 默认值仅开发用（HS256 建议 ≥ 32 字节，避免 PyJWT 告警）；生产从 .env 注入
    jwt_secret: str = "dev-only-insecure-secret-change-me!"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60 * 24 * 7

    # ── CORS ──
    # 3000=web 前端;5173=桌面端 dev(Vite);app://ai-companion=桌面端打包后自定义协议
    cors_origins: list[str] = [
        "http://localhost:3000",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "app://ai-companion",
    ]

    # ── LLM 网关（§4.1）──
    default_model: str = "glm"  # Router 模型别名
    litellm_models: str | None = None  # JSON 字符串，完整覆盖 Router model_list
    llm_timeout_seconds: float = 120.0
    llm_num_retries: int = 2

    # ── Embedding（L3 情景记忆向量化，§4.3）──
    # auto：按已配置的厂商 Key 自动挑选（zhipu → dashscope）；
    # disabled：关闭 L3（检索返回空、入库任务跳过）
    embedding_provider: Literal["auto", "zhipu", "dashscope", "disabled"] = "auto"
    # 必须与 embeddings 表的 Vector(1024) 一致；换维度需同步改表
    embedding_dimensions: int = 1024

    # ── 主动呼唤（零一 proactive，方案文档 §1.2）──
    proactive_enabled: bool = True
    proactive_timezone: str = "Asia/Shanghai"  # zoneinfo 时区名
    proactive_max_per_day: int = 2  # 每用户每日呼唤上限
    proactive_expire_hours: float = 24.0  # 无回复自动终止时限；联调可设 0.02
    proactive_tick_seconds: float = 60.0  # 调度循环间隔
    proactive_windows: str | None = None  # JSON，完整覆盖默认时间窗（见 scheduler.py）
    # 节假日祝福：命中节日（公历+农历，见 jobs/holidays.py）的早上在下列时段发祝福
    proactive_holiday_start: str = "08:30"
    proactive_holiday_end: str = "10:30"
    proactive_holidays: str | None = None  # JSON，覆盖默认节日表（可加生日/纪念日）

    # ── TTS 语音合成（qwen-audio-3.1-tts-flash · 北京专属 MaaS 端点）──
    # APP_TTS_API_KEY / APP_TTS_VOICE_LINGYI 任一缺失则不启用（/tts/synthesize 返回 503）
    # 专属端点的工作空间 Key（与 DASHSCOPE_API_KEY 是两把不同的 Key）
    tts_api_key: str | None = None
    tts_endpoint: str = "https://llm-t4uw991kzquqjyv8.cn-beijing.maas.aliyuncs.com"
    tts_model: str = "qwen-audio-3.1-tts-flash"
    # 百炼控制台创建的零一复刻音色 ID；创建时绑定 tts_model，不能跨模型使用
    # 2026-12-09 定版：qwen-audio-3.1-tts-flash-lycute1-119825696a87445d917194dbeb2f00c3
    # （voice-lab 用 Demucs 分离人声素材复刻；48kHz 采样率比 24kHz 数字味更少）
    tts_voice_lingyi: str | None = None
    # 合成采样率：48000 音质更润；改此值必须同步三端 lib/voice.ts 的 SAMPLE_RATE
    tts_sample_rate: int = 48000
    # 配音改编：合成前用快速 LLM 把回复改编成「口语台词 + 情绪指令」（app/tts/adapter.py）；
    # 关闭或改编失败时回退「清洗管线 + 下面 tts_instruction 默认指令」
    tts_rewrite_enabled: bool = True
    tts_rewrite_model: str | None = None  # None = 用网关默认模型（APP_DEFAULT_MODEL）
    tts_rewrite_timeout_seconds: float = 30.0
    # 合成语气指令：默认空 = 不下发 instruction 字段。
    # 2026-11-20 A/B 实测：无指令裸表现最自然，任何指令都显做作；
    # 仅特殊场景（如诗词吟诵）由调用方显式传入或经 APP_TTS_INSTRUCTION 覆盖
    tts_instruction: str = ""
    # 合成后变速倍率（ffmpeg atempo，不变调）：复刻音色源素材是诗词吟诵，
    # 天生语速偏慢，>1 提速到日常说话节奏；1.0 = 关闭。ffmpeg 缺失时自动跳过并告警
    tts_speed: float = 1.0

    # ── ASR 语音识别（语音对话输入，百炼 OpenAI 兼容 audio/transcriptions）──
    # 复用 DASHSCOPE_API_KEY（与 TTS 专属工作空间 Key 是两把不同的 Key）；
    # 未配置时 POST /asr/transcribe 返回 503（文字对话不受影响）。
    # 客户端统一把录音转成 16kHz 16bit 单声道 WAV 后整段上传，前端/后端无需流式
    asr_api_key: str | None = None  # 可选覆盖键；缺省回退 dashscope_api_key
    asr_endpoint: str = "wss://dashscope.aliyuncs.com/api-ws/v1/inference"
    asr_model: str = "paraformer-realtime-v2"  # WS 实时识别，支持任意采样率

    # ── 厂商 API Key（无 APP_ 前缀，沿用各平台惯用变量名）──
    deepseek_api_key: str | None = Field(default=None, validation_alias="DEEPSEEK_API_KEY")
    zhipu_api_key: str | None = Field(default=None, validation_alias="ZHIPU_API_KEY")
    dashscope_api_key: str | None = Field(default=None, validation_alias="DASHSCOPE_API_KEY")
    openai_api_key: str | None = Field(default=None, validation_alias="OPENAI_API_KEY")


@lru_cache
def get_settings() -> Settings:
    return Settings()

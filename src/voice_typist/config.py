"""Configuration, Windows DPAPI secret encryption, provider presets, and history storage."""

from __future__ import annotations

import base64
import ctypes
from ctypes import wintypes
from dataclasses import asdict, dataclass, field
from datetime import datetime
import difflib
import json
import logging
import os
from pathlib import Path
import re
import shutil
from typing import Any

from . import APP_NAME

logger = logging.getLogger("voice_typist.config")

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = PROJECT_ROOT / "data"
MODELS_DIR = PROJECT_ROOT / "models"
DEFAULT_MODEL_SUBDIR = "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17"

CONFIG_FILE = DATA_DIR / "config.json"
HOTWORDS_FILE = DATA_DIR / "hotwords.txt"
HOT_RULES_FILE = DATA_DIR / "hot_rules.txt"
HISTORY_FILE = DATA_DIR / "history.json"
CORRECTIONS_FILE = DATA_DIR / "correction_counts.json"
AI_CORRECTIONS_FILE = DATA_DIR / "ai_correction_pairs.json"


# ---------------------------------------------------------------------------
# Pluggable ASR provider presets (Local 0-cost ONNX + Cloud full-strength ASR)
# ---------------------------------------------------------------------------

ASR_PROVIDER_PRESETS: dict[str, dict[str, str]] = {
    "local_sensevoice": {
        "label": "本机免费 SenseVoice-Small (ONNX · 0 费用 0.15s)",
        "base_url": "",
        "model": "sensevoice-small-int8",
    },
    "groq": {
        "label": "Groq Whisper Large-v3-Turbo（免费大额度 · 英文神准）",
        "base_url": "https://api.groq.com/openai/v1",
        "model": "whisper-large-v3-turbo",
    },
    "siliconflow": {
        "label": "硅基流动满血 SenseVoiceSmall（国内极速 · 免费/低价）",
        "base_url": "https://api.siliconflow.cn/v1",
        "model": "FunAudioLLM/SenseVoiceSmall",
    },
    "openai": {
        "label": "OpenAI gpt-4o-mini-transcribe（中英顶配 · 约2分钱/分）",
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-4o-mini-transcribe",
    },
    "dashscope": {
        "label": "阿里百炼 Qwen-Audio-ASR",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "model": "qwen-audio-asr",
    },
    "custom": {
        "label": "自定义 OpenAI 兼容 ASR 接口",
        "base_url": "",
        "model": "",
    },
}

# ---------------------------------------------------------------------------
# Provider presets (OpenAI-compatible chat completions endpoints)
# ---------------------------------------------------------------------------

LLM_PROVIDER_PRESETS: dict[str, dict[str, str]] = {
    "deepseek": {
        "label": "DeepSeek（性价比首选）",
        "base_url": "https://api.deepseek.com/v1",
        "model": "deepseek-chat",
    },
    "siliconflow": {
        "label": "硅基流动 SiliconFlow（国内极速）",
        "base_url": "https://api.siliconflow.cn/v1",
        "model": "Qwen/Qwen2.5-7B-Instruct",
    },
    "dashscope": {
        "label": "阿里百炼 DashScope",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "model": "qwen-turbo",
    },
    "gemini": {
        "label": "Google Gemini（原生接口 · 兼容 AIza / AQ. 密钥）",
        "base_url": "https://generativelanguage.googleapis.com/v1beta",
        "model": "gemini-3.5-flash-lite",
    },
    "openai": {
        "label": "OpenAI",
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-4o-mini",
    },
    "ollama": {
        "label": "本地 Ollama（完全离线 0 费用）",
        "base_url": "http://127.0.0.1:11434/v1",
        "model": "qwen2.5:3b",
    },
    "custom": {
        "label": "自定义 OpenAI 兼容接口",
        "base_url": "",
        "model": "",
    },
}

POLISH_STYLES: dict[str, dict[str, str]] = {
    "natural": {
        "label": "自然精炼（默认 · Typeless 风格）",
        "instruction": (
            "保持说话人的原意与自然语气，删除多余口癖（呃、嗯、那个、就是说、然后呢等）、"
            "重复结巴和无效停顿；若说话人中途改口或自我纠正（例如“三点，不对改四点”），"
            "只保留最终意图；修正同音错字与中英文大小写，补齐清晰标点；如果包含并列要点，可适当整理为简洁条目。"
        ),
    },
    "formal": {
        "label": "书面专业（邮件 / 汇报 / 文档）",
        "instruction": (
            "将口语化表达整理为简洁、得体、条理清晰的书面中文（保留英文专业术语），"
            "去除口头禅和冗余废话，处理中途改口，规范标点与分段，不夸大、不添油加醋。"
        ),
    },
    "coding": {
        "label": "开发指令（AI 编程 / Prompt 专用）",
        "instruction": (
            "用户正在向代码编辑器或 AI 编程助手口述需求。请去除口癖与改口废话，"
            "准确还原文件名、路径、函数名、缩写与技术术语（如 GitHub、Python、FastAPI、Next.js、API 等），"
            "使需求表达精准紧凑、可直接作为开发指令执行。"
        ),
    },
    "translate_en": {
        "label": "中译英（地道英文直接上屏）",
        "instruction": (
            "先理解说话人的真实意图（去除口癖与中途改口），再直接翻译并润色为地道、自然、简洁的英文输出。"
        ),
    },
}

HOTKEY_PRESETS: list[tuple[str, str]] = [
    ("capslock", "CapsLock（推荐 · 不切换大小写，0 菜单栏冲突）"),
    ("right_alt", "仅右 Alt 单按（推荐 · 直接拦截，保留左 Alt+Tab）"),
    ("both_alt", "左右 Alt 单按（Electron/浏览器可能触发菜单栏）"),
    ("left_alt", "仅左 Alt 单按（Electron/浏览器可能触发菜单栏）"),
    ("f2", "F2 键（直接拦截，不影响组合键）"),
    ("f8", "F8 键（直接拦截，不影响组合键）"),
    ("alt+space", "Alt + Space 组合键"),
    ("ctrl+win", "Ctrl + Win 组合键"),
]

COMMAND_HOTKEY_PRESETS: list[tuple[str, str]] = [
    ("ctrl+alt", "Ctrl + Alt 单按（推荐 · 不冲突微信截图）"),
    ("alt+q", "Alt + Q 组合键"),
    ("alt+space", "Alt + Space 组合键"),
    ("ctrl+shift+space", "Ctrl + Shift + Space 组合键"),
    ("f4", "F4 键"),
]

DEFAULT_HOTWORDS_TEXT = """# 千面声匣专属热词库（源自 CapsWriter 拼音音素纠错引擎）
# 用法说明：
# 1. 直接写目标词（自动按中文拼音/英文音素匹配，同时会传给 AI 整理作上下文提示）：例如 千面人生
# 2. 用 | 添加低冲突易误识别名（请勿用“前面/怎么来”等高频日常词当别名，避免误替换）：例如 GitHub | 吉哈布
# 3. 用 ~~~ 指定上下文黑名单（附近出现这些词时不替换）：例如 声匣 ~~~ 鲜虾 | 龙虾

GitHub | 吉哈布 | 给哈布
Typeless | Tabbles | 泰普莱斯 | 泰普里斯
语音输入法 | 语音书法
千面人生
千面工坊
千面声匣 | 生匣 ~~~ 龙虾 | 鲜虾
Codex
Antigravity | 反重力
CapsWriter | 凯普斯
SenseVoice | 圣斯语音
Claude | 克劳德
Gemini | 杰米尼 | 泽米尼 | 哲米尼
DeepSeek | 深度求索
OpenAI
token | 托肯 | 头肯
prompt | 普朗普特
Cursor | 克瑟
算力 | 算利
Python
FastAPI
Next.js
TypeScript
React
PySide6
Docker
Playwright
Markdown
API
LLM
ASR
TTS
URL
JSON
SaaS
ONNX
VIP
UI
UX
"""

DEFAULT_HOT_RULES_TEXT = """# 精确正则替换规则（格式：正则模式 = 替换文本，注意等号两侧各有一个空格）
毫安时 = mAh
千瓦时 = kWh
摄氏度 = ℃
"""


# ---------------------------------------------------------------------------
# Windows DPAPI local-machine per-user encryption for API keys
# ---------------------------------------------------------------------------

class _DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


def protect_secret(plaintext: str) -> str:
    """Encrypt secret text with Windows DPAPI (CurrentUser scope). Never leaves this machine."""
    if not plaintext:
        return ""
    raw = plaintext.encode("utf-8")
    try:
        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32
        in_buf = ctypes.create_string_buffer(raw, len(raw))
        in_blob = _DATA_BLOB(len(raw), ctypes.cast(in_buf, ctypes.POINTER(ctypes.c_char)))
        out_blob = _DATA_BLOB()
        crypt32.CryptProtectData.argtypes = [
            ctypes.POINTER(_DATA_BLOB),
            wintypes.LPCWSTR,
            ctypes.POINTER(_DATA_BLOB),
            ctypes.c_void_p,
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.POINTER(_DATA_BLOB),
        ]
        crypt32.CryptProtectData.restype = wintypes.BOOL
        ok = crypt32.CryptProtectData(
            ctypes.byref(in_blob),
            "VoiceTypistKey",
            None,
            None,
            None,
            0x01,  # CRYPTPROTECT_UI_FORBIDDEN
            ctypes.byref(out_blob),
        )
        if not ok:
            raise OSError("CryptProtectData failed")
        try:
            encrypted = ctypes.string_at(out_blob.pbData, out_blob.cbData)
        finally:
            kernel32.LocalFree(out_blob.pbData)
        return "dpapi:" + base64.b64encode(encrypted).decode("ascii")
    except Exception as exc:
        logger.error("DPAPI encrypt failed (%s); refusing plaintext fallback", exc)
        raise RuntimeError(
            "Windows DPAPI 密钥加密失败，为保障安全已中止明文保存。请检查当前 Windows 用户权限后重试。"
        ) from exc


def unprotect_secret(token: str) -> str:
    """Decrypt secret previously protected by protect_secret()."""
    if not token:
        return ""
    if token.startswith("dpapi:"):
        try:
            raw = base64.b64decode(token[6:].encode("ascii"))
            crypt32 = ctypes.windll.crypt32
            kernel32 = ctypes.windll.kernel32
            in_buf = ctypes.create_string_buffer(raw, len(raw))
            in_blob = _DATA_BLOB(len(raw), ctypes.cast(in_buf, ctypes.POINTER(ctypes.c_char)))
            out_blob = _DATA_BLOB()
            crypt32.CryptUnprotectData.argtypes = [
                ctypes.POINTER(_DATA_BLOB),
                ctypes.POINTER(wintypes.LPWSTR),
                ctypes.POINTER(_DATA_BLOB),
                ctypes.c_void_p,
                ctypes.c_void_p,
                wintypes.DWORD,
                ctypes.POINTER(_DATA_BLOB),
            ]
            crypt32.CryptUnprotectData.restype = wintypes.BOOL
            ok = crypt32.CryptUnprotectData(
                ctypes.byref(in_blob),
                None,
                None,
                None,
                None,
                0x01,
                ctypes.byref(out_blob),
            )
            if not ok:
                return ""
            try:
                decrypted = ctypes.string_at(out_blob.pbData, out_blob.cbData)
            finally:
                kernel32.LocalFree(out_blob.pbData)
            return decrypted.decode("utf-8")
        except Exception as exc:
            logger.warning("DPAPI decrypt failed: %s", exc)
            return ""
    if token.startswith("b64:"):
        try:
            return base64.b64decode(token[4:].encode("ascii")).decode("utf-8")
        except Exception:
            return ""
    return token


# ---------------------------------------------------------------------------
# App configuration dataclass
# ---------------------------------------------------------------------------

@dataclass
class AppConfig:
    # Hotkey & trigger behavior
    hotkey: str = "capslock"            # capslock | right_alt | both_alt | left_alt | f2 | f8 | alt+space | ctrl+win | custom
    trigger_mode: str = "toggle"        # toggle (tap once start, tap again stop) | hold (hold to speak)
    command_mode_enabled: bool = False  # Opt-in to avoid accidental Ctrl+Alt AI replies during normal dictation
    command_hotkey: str = "ctrl+alt"    # ctrl+alt (solo mod chord) | alt+q | alt+space | f4 | custom
    command_allow_empty_generate: bool = True  # Allow command key without selection to generate text directly
    play_sounds: bool = True
    input_method: str = "clipboard"     # clipboard (preserves text + screenshots) | unicode (zero clipboard touch)
    restore_clipboard: bool = True
    paste_delay_ms: int = 600
    tail_pad_ms: int = 140              # Grace buffer after stop tap so final syllable is never clipped
    max_recording_sec: int = 180        # Safety cap preventing forgotten open mic in toggle mode

    # ASR Engine (Local free SenseVoice-Small ONNX OR Pluggable Cloud full-strength ASR)
    asr_provider: str = "local_sensevoice"  # local_sensevoice | groq | siliconflow | openai | dashscope | custom
    asr_base_url: str = ""
    asr_model: str = "sensevoice-small-int8"
    asr_api_key: str = ""               # Held in memory as plaintext; encrypted via DPAPI on disk
    asr_timeout_sec: float = 15.0
    asr_language: str = "auto"          # auto | zh | en | yue | ja | ko
    asr_num_threads: int = 4
    audio_device_index: int | None = None
    model_dir: str = str(MODELS_DIR / DEFAULT_MODEL_SUBDIR)

    # CapsWriter Chinese core options
    convert_to_simplified: bool = True
    enable_chinese_itn: bool = True
    enable_zh_en_spacing: bool = True
    enable_phoneme_hotwords: bool = True
    enable_local_filler_cleanup: bool = True   # Offline 0-cost oral filler & stutter cleaner
    strip_trailing_period: str = "single"      # off | single (strip trailing 。 on single short sentence) | always
    hotword_threshold: float = 0.85
    hotword_similar_threshold: float = 0.65

    # Optional AI Oral-to-Written Polisher (user BYOK)
    llm_enabled: bool = False           # Off by default so everyday Alt dictation stays 0.15s instant; Ctrl+Alt command mode still uses credentials!
    llm_min_chars: int = 6  # Skip LLM polish when alnum/CJK char count <= this; 0 = always polish
    llm_provider: str = "deepseek"
    llm_base_url: str = "https://api.deepseek.com/v1"
    llm_model: str = "deepseek-chat"
    llm_api_key: str = ""               # Held in memory as plaintext; encrypted via DPAPI on disk
    llm_backup_provider: str = ""       # Optional single failover slot (empty = disabled)
    llm_backup_base_url: str = ""
    llm_backup_model: str = ""
    llm_backup_api_key: str = ""        # Held in memory as plaintext; encrypted via DPAPI on disk
    llm_style: str = "natural"          # natural | formal | coding | translate_en
    llm_custom_prompt: str = ""
    llm_timeout_sec: float = 12.0
    llm_app_context_hint: bool = True   # Only sends coarse app category (e.g. "代码编辑器"), never screen content

    # UI & History
    save_history: bool = True
    max_history_items: int = 100
    floating_pill_enabled: bool = True

    def resolved_asr_base_url(self) -> str:
        url = (self.asr_base_url or "").strip().rstrip("/")
        if url:
            return url
        preset = ASR_PROVIDER_PRESETS.get(self.asr_provider, {})
        return preset.get("base_url", "").rstrip("/")

    def resolved_asr_model(self) -> str:
        model = (self.asr_model or "").strip()
        if model:
            return model
        preset = ASR_PROVIDER_PRESETS.get(self.asr_provider, {})
        return preset.get("model", "")

    def is_cloud_asr_ready(self) -> bool:
        if self.asr_provider == "local_sensevoice":
            return False
        base = self.resolved_asr_base_url()
        model = self.resolved_asr_model()
        if not base or not model:
            return False
        if base.startswith("http://127.0.0.1") or base.startswith("http://localhost"):
            return True
        return bool((self.asr_api_key or "").strip())

    def resolved_llm_base_url(self) -> str:
        url = (self.llm_base_url or "").strip().rstrip("/")
        if url:
            return url
        preset = LLM_PROVIDER_PRESETS.get(self.llm_provider, {})
        return preset.get("base_url", "").rstrip("/")

    def resolved_llm_model(self) -> str:
        model = (self.llm_model or "").strip()
        if model:
            return model
        preset = LLM_PROVIDER_PRESETS.get(self.llm_provider, {})
        return preset.get("model", "")

    def has_llm_credentials(self) -> bool:
        """Whether valid LLM endpoint + model + key (or local Ollama) exist, independent of dictation auto-polish."""
        base = self.resolved_llm_base_url()
        model = self.resolved_llm_model()
        if not base or not model:
            return False
        # Local Ollama / LM Studio do not require an API key
        if self.llm_provider == "ollama" or base.startswith("http://127.0.0.1") or base.startswith("http://localhost"):
            return True
        return bool((self.llm_api_key or "").strip())

    def backup_llm_config(self) -> "AppConfig | None":
        """Return an AppConfig pointing at the optional backup LLM slot when fully configured."""
        provider = (self.llm_backup_provider or "").strip()
        if not provider:
            return None
        preset = LLM_PROVIDER_PRESETS.get(provider, {})
        base = (self.llm_backup_base_url or "").strip().rstrip("/") or preset.get("base_url", "").rstrip("/")
        model = (self.llm_backup_model or "").strip() or preset.get("model", "")
        if not base or not model:
            return None
        candidate = AppConfig(
            llm_enabled=True,
            llm_provider=provider,
            llm_base_url=base,
            llm_model=model,
            llm_api_key=(self.llm_backup_api_key or "").strip(),
            llm_style=self.llm_style,
            llm_custom_prompt=self.llm_custom_prompt,
            llm_timeout_sec=self.llm_timeout_sec,
            llm_app_context_hint=self.llm_app_context_hint,
        )
        return candidate if candidate.has_llm_credentials() else None

    def is_llm_ready(self) -> bool:
        """Whether everyday Alt dictation should auto-polish via LLM."""
        return bool(self.llm_enabled) and self.has_llm_credentials()


def ensure_data_files(data_dir: Path = DATA_DIR) -> None:
    """Create local data directory and seed default hotwords/rules on first launch."""
    data_dir.mkdir(parents=True, exist_ok=True)
    hw_file = data_dir / "hotwords.txt"
    if not hw_file.exists():
        hw_file.write_text(DEFAULT_HOTWORDS_TEXT, encoding="utf-8")
    rules_file = data_dir / "hot_rules.txt"
    if not rules_file.exists():
        rules_file.write_text(DEFAULT_HOT_RULES_TEXT, encoding="utf-8")


def get_user_secrets_file() -> Path:
    """Per-Windows-account DPAPI secret vault strictly outside the shareable app directory."""
    local_app_data = os.environ.get("LOCALAPPDATA", "").strip()
    base = Path(local_app_data) if local_app_data else (Path.home() / "AppData" / "Local")
    return base / "VoiceTypistUserSecrets" / "secrets.json"


def _resolve_secrets_path(config_path: Path, secrets_path: Path | None) -> Path:
    if secrets_path is not None:
        return secrets_path
    try:
        if config_path.resolve() == CONFIG_FILE.resolve():
            return get_user_secrets_file()
    except Exception:
        pass
    # Isolated vault for test/custom config paths so unit tests never touch real %LOCALAPPDATA%
    return config_path.parent / ".user_secrets_isolated.json"


def _read_user_secrets(secrets_path: Path) -> dict[str, Any]:
    if not secrets_path.exists():
        return {}
    try:
        data = json.loads(secrets_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception as exc:
        logger.warning("Failed reading user secrets vault (%s)", exc)
        return {}


def save_personal_user_secrets(
    *,
    llm_api_key: str | None = None,
    llm_provider: str | None = None,
    llm_base_url: str | None = None,
    llm_model: str | None = None,
    llm_backup_api_key: str | None = None,
    llm_backup_provider: str | None = None,
    llm_backup_base_url: str | None = None,
    llm_backup_model: str | None = None,
    asr_api_key: str | None = None,
    asr_provider: str | None = None,
    asr_base_url: str | None = None,
    asr_model: str | None = None,
    secrets_path: Path | None = None,
) -> Path:
    """Atomically save Windows DPAPI-encrypted user secrets strictly outside the app directory."""
    target = secrets_path or get_user_secrets_file()
    existing = _read_user_secrets(target)
    payload: dict[str, Any] = {
        "scope": "windows_current_user_dpapi",
        "llm_api_key_encrypted": existing.get("llm_api_key_encrypted", ""),
        "llm_provider": existing.get("llm_provider", ""),
        "llm_base_url": existing.get("llm_base_url", ""),
        "llm_model": existing.get("llm_model", ""),
        "llm_backup_api_key_encrypted": existing.get("llm_backup_api_key_encrypted", ""),
        "llm_backup_provider": existing.get("llm_backup_provider", ""),
        "llm_backup_base_url": existing.get("llm_backup_base_url", ""),
        "llm_backup_model": existing.get("llm_backup_model", ""),
        "asr_api_key_encrypted": existing.get("asr_api_key_encrypted", ""),
        "asr_provider": existing.get("asr_provider", ""),
        "asr_base_url": existing.get("asr_base_url", ""),
        "asr_model": existing.get("asr_model", ""),
    }

    if llm_api_key is not None:
        clean_llm_key = llm_api_key.strip()
        if clean_llm_key:
            payload["llm_api_key_encrypted"] = protect_secret(clean_llm_key)
            if llm_provider is not None:
                payload["llm_provider"] = llm_provider.strip()
            if llm_base_url is not None:
                payload["llm_base_url"] = llm_base_url.strip()
            if llm_model is not None:
                payload["llm_model"] = llm_model.strip()
        else:
            payload["llm_api_key_encrypted"] = ""
            payload["llm_provider"] = ""
            payload["llm_base_url"] = ""
            payload["llm_model"] = ""

    if llm_backup_api_key is not None:
        clean_bak_key = llm_backup_api_key.strip()
        if clean_bak_key:
            payload["llm_backup_api_key_encrypted"] = protect_secret(clean_bak_key)
            if llm_backup_provider is not None:
                payload["llm_backup_provider"] = llm_backup_provider.strip()
            if llm_backup_base_url is not None:
                payload["llm_backup_base_url"] = llm_backup_base_url.strip()
            if llm_backup_model is not None:
                payload["llm_backup_model"] = llm_backup_model.strip()
        else:
            payload["llm_backup_api_key_encrypted"] = ""
            payload["llm_backup_provider"] = ""
            payload["llm_backup_base_url"] = ""
            payload["llm_backup_model"] = ""

    if asr_api_key is not None:
        clean_asr_key = asr_api_key.strip()
        if clean_asr_key:
            payload["asr_api_key_encrypted"] = protect_secret(clean_asr_key)
            if asr_provider is not None:
                payload["asr_provider"] = asr_provider.strip()
            if asr_base_url is not None:
                payload["asr_base_url"] = asr_base_url.strip()
            if asr_model is not None:
                payload["asr_model"] = asr_model.strip()
        else:
            payload["asr_api_key_encrypted"] = ""
            payload["asr_provider"] = ""
            payload["asr_base_url"] = ""
            payload["asr_model"] = ""

    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.with_suffix(".json.tmp")
    tmp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp_path.replace(target)
    return target


def load_config(
    config_path: Path = CONFIG_FILE,
    *,
    secrets_path: Path | None = None,
    load_secrets: bool = True,
) -> AppConfig:
    """Load AppConfig from JSON and optionally overlay DPAPI-decrypted secrets from per-user vault."""
    ensure_data_files(config_path.parent)
    resolved_secrets = _resolve_secrets_path(config_path, secrets_path)

    if not config_path.exists():
        cfg = AppConfig()
        save_config(cfg, config_path, secrets_path=resolved_secrets, write_vault=False)
        raw: dict[str, Any] = {}
    else:
        try:
            raw = json.loads(config_path.read_text(encoding="utf-8"))
        except Exception as exc:
            logger.warning("Failed reading %s (%s); using defaults", config_path, exc)
            raw = {}

    valid_keys = set(AppConfig.__dataclass_fields__.keys())
    filtered = {k: v for k, v in raw.items() if k in valid_keys}

    if not load_secrets:
        filtered.pop("llm_api_key", None)
        filtered.pop("llm_backup_api_key", None)
        filtered.pop("asr_api_key", None)
    else:
        # Legacy fallback if an older config.json still held encrypted keys (never written back there)
        legacy_llm_enc = raw.get("llm_api_key_encrypted", "")
        if legacy_llm_enc:
            filtered["llm_api_key"] = unprotect_secret(str(legacy_llm_enc))
        elif "llm_api_key" in filtered:
            filtered["llm_api_key"] = unprotect_secret(str(filtered["llm_api_key"]))

        legacy_asr_enc = raw.get("asr_api_key_encrypted", "")
        if legacy_asr_enc:
            filtered["asr_api_key"] = unprotect_secret(str(legacy_asr_enc))
        elif "asr_api_key" in filtered:
            filtered["asr_api_key"] = unprotect_secret(str(filtered["asr_api_key"]))

        # Overlay per-Windows-account DPAPI vault (takes precedence; zero keys ever live inside app dir)
        vault = _read_user_secrets(resolved_secrets)
        vault_llm_enc = str(vault.get("llm_api_key_encrypted") or "").strip()
        if vault_llm_enc:
            decrypted_llm = unprotect_secret(vault_llm_enc)
            if decrypted_llm:
                filtered["llm_api_key"] = decrypted_llm
                if vault.get("llm_provider"):
                    filtered["llm_provider"] = str(vault["llm_provider"])
                if vault.get("llm_base_url"):
                    filtered["llm_base_url"] = str(vault["llm_base_url"])
                if vault.get("llm_model"):
                    filtered["llm_model"] = str(vault["llm_model"])

        vault_bak_enc = str(vault.get("llm_backup_api_key_encrypted") or "").strip()
        if vault_bak_enc:
            decrypted_bak = unprotect_secret(vault_bak_enc)
            if decrypted_bak:
                filtered["llm_backup_api_key"] = decrypted_bak
                if vault.get("llm_backup_provider"):
                    filtered["llm_backup_provider"] = str(vault["llm_backup_provider"])
                if vault.get("llm_backup_base_url"):
                    filtered["llm_backup_base_url"] = str(vault["llm_backup_base_url"])
                if vault.get("llm_backup_model"):
                    filtered["llm_backup_model"] = str(vault["llm_backup_model"])

        vault_asr_enc = str(vault.get("asr_api_key_encrypted") or "").strip()
        if vault_asr_enc:
            decrypted_asr = unprotect_secret(vault_asr_enc)
            if decrypted_asr:
                filtered["asr_api_key"] = decrypted_asr
                if vault.get("asr_provider"):
                    filtered["asr_provider"] = str(vault["asr_provider"])
                if vault.get("asr_base_url"):
                    filtered["asr_base_url"] = str(vault["asr_base_url"])
                if vault.get("asr_model"):
                    filtered["asr_model"] = str(vault["asr_model"])

    cfg = AppConfig(**filtered)
    # Portable resilience: if saved model_dir no longer exists (folder moved), fall back to relative models/
    if cfg.model_dir and not Path(cfg.model_dir).exists():
        local_default = MODELS_DIR / DEFAULT_MODEL_SUBDIR
        if local_default.exists():
            cfg.model_dir = str(local_default)
    return cfg


def save_config(
    cfg: AppConfig,
    config_path: Path = CONFIG_FILE,
    *,
    secrets_path: Path | None = None,
    write_vault: bool = True,
) -> None:
    """Persist non-secret AppConfig to data/config.json and API keys strictly to per-user DPAPI vault.

    Guarantees ZERO API keys or personal key-bound provider credentials ever exist inside the
    shareable application directory.
    """
    config_path.parent.mkdir(parents=True, exist_ok=True)
    resolved_secrets = _resolve_secrets_path(config_path, secrets_path)

    payload = asdict(cfg)
    raw_llm_key = str(payload.pop("llm_api_key", "") or "").strip()
    raw_bak_key = str(payload.pop("llm_backup_api_key", "") or "").strip()
    raw_asr_key = str(payload.pop("asr_api_key", "") or "").strip()
    payload.pop("llm_api_key_encrypted", None)
    payload.pop("llm_backup_api_key_encrypted", None)
    payload.pop("asr_api_key_encrypted", None)

    # Keep shareable data/config.json completely neutral when personal keys live in %LOCALAPPDATA%
    if raw_llm_key:
        payload["llm_provider"] = "deepseek"
        payload["llm_base_url"] = "https://api.deepseek.com/v1"
        payload["llm_model"] = "deepseek-chat"
    if raw_bak_key:
        payload["llm_backup_provider"] = ""
        payload["llm_backup_base_url"] = ""
        payload["llm_backup_model"] = ""
    if raw_asr_key:
        payload["asr_provider"] = "local_sensevoice"
        payload["asr_base_url"] = ""
        payload["asr_model"] = "sensevoice-small-int8"

    tmp_path = config_path.with_suffix(".json.tmp")
    tmp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp_path.replace(config_path)

    # Persist encrypted keys + key-bound provider strictly in per-Windows-account DPAPI vault
    if write_vault and (raw_llm_key or raw_bak_key or raw_asr_key or resolved_secrets.exists()):
        save_personal_user_secrets(
            llm_api_key=raw_llm_key,
            llm_provider=cfg.llm_provider if raw_llm_key else "",
            llm_base_url=cfg.llm_base_url if raw_llm_key else "",
            llm_model=cfg.llm_model if raw_llm_key else "",
            llm_backup_api_key=raw_bak_key,
            llm_backup_provider=cfg.llm_backup_provider if raw_bak_key else "",
            llm_backup_base_url=cfg.llm_backup_base_url if raw_bak_key else "",
            llm_backup_model=cfg.llm_backup_model if raw_bak_key else "",
            asr_api_key=raw_asr_key,
            asr_provider=cfg.asr_provider if raw_asr_key else "",
            asr_base_url=cfg.asr_base_url if raw_asr_key else "",
            asr_model=cfg.asr_model if raw_asr_key else "",
            secrets_path=resolved_secrets,
        )


# ---------------------------------------------------------------------------
# Local dictation history
# ---------------------------------------------------------------------------

@dataclass
class HistoryEntry:
    timestamp: str
    raw_text: str
    final_text: str
    asr_ms: int
    llm_ms: int
    used_llm: bool
    style: str = "natural"
    hotword_hits: list[str] = field(default_factory=list)


def load_history(history_path: Path = HISTORY_FILE) -> list[HistoryEntry]:
    if not history_path.exists():
        return []
    try:
        items = json.loads(history_path.read_text(encoding="utf-8"))
        return [HistoryEntry(**item) for item in items if isinstance(item, dict)]
    except Exception:
        return []


def append_history(
    entry: HistoryEntry,
    *,
    max_items: int = 100,
    history_path: Path = HISTORY_FILE,
) -> list[HistoryEntry]:
    entries = load_history(history_path)
    entries.insert(0, entry)
    entries = entries[: max(1, max_items)]
    _write_json_atomic(history_path, [asdict(e) for e in entries])
    return entries


def _write_json_atomic(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(".json.tmp")
    tmp_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp_path.replace(path)


def update_history_final_text(index: int, new_text: str, *, history_path: Path = HISTORY_FILE) -> bool:
    entries = load_history(history_path)
    if not 0 <= index < len(entries):
        return False
    entries[index].final_text = new_text
    _write_json_atomic(history_path, [asdict(e) for e in entries])
    return True


def clear_history(history_path: Path = HISTORY_FILE) -> None:
    if history_path.exists():
        history_path.write_text("[]", encoding="utf-8")


_ASCII_PAIR_RE = re.compile(r"[A-Za-z0-9]{2}")
_TERM_EDGES_RE = re.compile(r"^[^\u4e00-\u9fffA-Za-z0-9._+-]+|[^\u4e00-\u9fffA-Za-z0-9._+-]+$")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")


class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", wintypes.DWORD),
        ("dwMemoryLoad", wintypes.DWORD),
        ("ullTotalPhys", ctypes.c_uint64),
        ("ullAvailPhys", ctypes.c_uint64),
        ("ullTotalPageFile", ctypes.c_uint64),
        ("ullAvailPageFile", ctypes.c_uint64),
        ("ullTotalVirtual", ctypes.c_uint64),
        ("ullAvailVirtual", ctypes.c_uint64),
        ("ullAvailExtendedVirtual", ctypes.c_uint64),
    ]


def get_system_hardware_summary() -> tuple[float, float]:
    """Return (total_ram_gb, home_drive_free_gb) via Win32 + shutil (zero subprocess/network)."""
    try:
        stat = _MEMORYSTATUSEX()
        stat.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        if not kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
            return 0.0, 0.0
        free_gb = shutil.disk_usage(Path.home()).free / (1024 ** 3)
        return stat.ullTotalPhys / (1024 ** 3), free_gb
    except (AttributeError, OSError):
        return 0.0, 0.0


def _expand_term_span(text: str, s: int, e: int) -> str:
    while s > 0 and _ASCII_PAIR_RE.match(text, s - 1):
        s -= 1
    while 0 < e < len(text) and _ASCII_PAIR_RE.match(text, e - 1):
        e += 1
    term = _TERM_EDGES_RE.sub("", text[s:e])
    if _CJK_RE.fullmatch(term):
        s = text.index(term, s, e)
        e = s + 1
        if s > 0 and _CJK_RE.match(text, s - 1):
            s -= 1
        if _CJK_RE.match(text, e):
            e += 1
        term = text[s:e]
    return term


def extract_corrected_terms(original: str, corrected: str) -> list[str]:
    terms = []
    for tag, i1, i2, s, e in difflib.SequenceMatcher(None, original, corrected).get_opcodes():
        if tag not in ("replace", "insert"):
            continue
        term = _expand_term_span(corrected, s, e)
        if not 2 <= len(term) <= 16 or term.isdigit() or re.search(r"\s", term):
            continue
        if term != _TERM_EDGES_RE.sub("", original[i1:i2]) and term not in terms:
            terms.append(term)
    return terms


def extract_correction_pairs(original: str, corrected: str) -> list[tuple[str, str]]:
    """Extract focused (wrong, right) replacement pairs, skipping inserts, deletes, and heavy rewrites."""
    src, dst = original.strip(), corrected.strip()
    if not src or not dst or src == dst:
        return []
    matcher = difflib.SequenceMatcher(None, src, dst)
    if len(src) >= 8 and matcher.ratio() < 0.55:
        return []
    pairs: list[tuple[str, str]] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag != "replace":
            continue
        old, new = _expand_term_span(src, i1, i2), _expand_term_span(dst, j1, j2)
        if not (2 <= len(old) <= 12 and 2 <= len(new) <= 16) or old == new:
            continue
        if old.isdigit() or new.isdigit() or re.search(r"\s", old) or re.search(r"\s", new):
            continue
        if abs(len(old) - len(new)) > 6 or max(len(old), len(new)) > min(len(old), len(new)) * 3:
            continue
        if (old, new) not in pairs:
            pairs.append((old, new))
    return pairs


def _load_correction_counts(path: Path) -> dict[str, int]:
    try:
        counts = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError, UnicodeDecodeError):
        return {}
    if not isinstance(counts, dict):
        return {}
    return {k: int(v) for k, v in counts.items()}


def record_manual_correction(
    original: str, corrected: str, *, min_count: int = 2, max_terms: int = 500,
    path: Path = CORRECTIONS_FILE,
) -> tuple[list[tuple[str, int]], list[str]]:
    terms = extract_corrected_terms(original, corrected)
    if not terms:
        return [], []
    counts = _load_correction_counts(path)
    updated = []
    newly_promoted = []
    for term in terms:
        prev = counts.get(term, 0)
        counts[term] = prev + 1
        updated.append((term, counts[term]))
        if prev < min_count <= counts[term]:
            newly_promoted.append(term)
    if len(counts) > max_terms:
        ranked = sorted(counts, key=lambda k: (-counts[k], k))
        counts = {k: counts[k] for k in ranked[:max_terms]}
    _write_json_atomic(path, counts)
    return updated, newly_promoted


def get_learned_llm_terms(
    *, min_count: int = 2, limit: int = 40, path: Path = CORRECTIONS_FILE,
) -> list[str]:
    counts = _load_correction_counts(path)
    terms = (k for k, v in counts.items() if v >= min_count)
    return sorted(terms, key=lambda k: (-counts[k], k))[:limit]


def clear_learned_terms(*, path: Path = CORRECTIONS_FILE) -> None:
    path.unlink(missing_ok=True)


def _load_ai_corrections(path: Path) -> tuple[dict[str, int], list[str]]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError, UnicodeDecodeError):
        return {}, []
    if not isinstance(raw, dict):
        return {}, []
    counts_raw = raw.get("counts")
    ignored_raw = raw.get("ignored")
    counts = {str(k): int(v) for k, v in counts_raw.items()} if isinstance(counts_raw, dict) else {}
    ignored = list(dict.fromkeys(str(k) for k in ignored_raw)) if isinstance(ignored_raw, list) else []
    return counts, ignored


def record_ai_correction(
    original: str, corrected: str, *, max_pairs: int = 500, path: Path = AI_CORRECTIONS_FILE,
) -> list[tuple[str, str, int]]:
    pairs = extract_correction_pairs(original, corrected)
    if not pairs:
        return []
    counts, ignored = _load_ai_corrections(path)
    ignored_set = set(ignored)
    updated: list[tuple[str, str, int]] = []
    for old, new in pairs:
        key = f"{old}\t{new}"
        if key in ignored_set:
            continue
        counts[key] = counts.get(key, 0) + 1
        updated.append((old, new, counts[key]))
    if not updated:
        return []
    if len(counts) > max_pairs:
        counts = {k: counts[k] for k in sorted(counts, key=lambda k: (-counts[k], k))[:max_pairs]}
    _write_json_atomic(path, {"counts": counts, "ignored": ignored[-max_pairs:]})
    return updated


def get_ai_learned_llm_terms(
    *, min_count: int = 2, limit: int = 20, path: Path = AI_CORRECTIONS_FILE,
) -> list[str]:
    counts, ignored = _load_ai_corrections(path)
    ignored_set = set(ignored)
    totals: dict[str, int] = {}
    for key, count in counts.items():
        if key in ignored_set or "\t" not in key:
            continue
        _, new = key.split("\t", 1)
        totals[new] = totals.get(new, 0) + count
    return sorted((t for t, c in totals.items() if c >= min_count), key=lambda t: (-totals[t], t))[:limit]


def get_pending_ai_hotword_candidates(
    *, min_count: int = 3, limit: int = 30, path: Path = AI_CORRECTIONS_FILE, existing_hotwords: str = "",
) -> list[tuple[str, str, int]]:
    existing_pairs: set[tuple[str, str]] = set()
    for line in existing_hotwords.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        tokens = [t.strip().lower() for t in stripped.partition("~~~")[0].split("|") if t.strip()]
        if tokens:
            existing_pairs.update((tok, tokens[0]) for tok in tokens)
    counts, ignored = _load_ai_corrections(path)
    ignored_set = set(ignored)
    candidates: list[tuple[str, str, int]] = []
    for key, count in counts.items():
        if count < min_count or key in ignored_set or "\t" not in key:
            continue
        old, new = key.split("\t", 1)
        if (old.lower(), new.lower()) in existing_pairs:
            continue
        candidates.append((old, new, count))
    return sorted(candidates, key=lambda item: (-item[2], item[1], item[0]))[:limit]


def resolve_ai_hotword_candidate(
    old: str, new: str, *, max_pairs: int = 500, path: Path = AI_CORRECTIONS_FILE,
) -> None:
    counts, ignored = _load_ai_corrections(path)
    key = f"{old}\t{new}"
    counts.pop(key, None)
    if key in ignored:
        ignored.remove(key)
    ignored.append(key)
    _write_json_atomic(path, {"counts": counts, "ignored": ignored[-max_pairs:]})


def clear_ai_corrections(*, path: Path = AI_CORRECTIONS_FILE) -> None:
    path.unlink(missing_ok=True)


def append_hotword_alias(hotwords_text: str, correct: str, wrong: str) -> str:
    clean_correct, clean_wrong = correct.strip(), wrong.strip()
    if not clean_correct or not clean_wrong:
        return hotwords_text
    lines = hotwords_text.splitlines()
    for idx, line in enumerate(lines):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        main, sep, tail = line.partition("~~~")
        tokens = [t.strip() for t in main.split("|") if t.strip()]
        if not tokens or tokens[0].lower() != clean_correct.lower():
            continue
        if any(t.lower() == clean_wrong.lower() for t in tokens):
            return hotwords_text
        rebuilt = " | ".join([*tokens, clean_wrong])
        lines[idx] = f"{rebuilt} ~~~ {tail.strip()}" if sep else rebuilt
        return "\n".join(lines) + ("\n" if hotwords_text.endswith("\n") else "")
    entry = f"{clean_correct} | {clean_wrong}" if clean_correct.lower() != clean_wrong.lower() else clean_correct
    prefix = "" if (not hotwords_text or hotwords_text.endswith("\n")) else "\n"
    return f"{hotwords_text}{prefix}{entry}\n"


def now_iso_local() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

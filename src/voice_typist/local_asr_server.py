"""Strictly loopback-only (127.0.0.1) local offline SenseVoice + CapsWriter ASR HTTP bridge.

Exposes ONLY `/health` and `/transcribe` on 127.0.0.1 for local offline speech-to-text
without reading, touching, or proxying any cloud LLM credentials or DPAPI secrets.
"""

from __future__ import annotations

import base64
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import os
import sys
import threading
from typing import Any
from urllib.parse import urlparse

from .asr_engine import LocalSenseVoiceEngine, decode_wav_bytes_to_float32
from .config import DATA_DIR, DEFAULT_MODEL_SUBDIR, HOT_RULES_FILE, HOTWORDS_FILE, MODELS_DIR, load_config
from .text_pipeline import ChineseTextPipeline

logger = logging.getLogger("voice_typist.local_asr_server")

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 18765
MAX_REQUEST_BYTES = 18 * 1024 * 1024  # 18 MB max WAV base64 (~5 min mono 16kHz)


class LocalAsrBridgeService:
    """Thread-safe shared local SenseVoice recognizer + dynamic CapsWriter hotword pipeline."""

    def __init__(self) -> None:
        # Strictly skip DPAPI vault decryption: the offline ASR bridge never touches user secrets
        cfg = load_config(load_secrets=False)
        model_dir = cfg.model_dir if cfg.model_dir else str(MODELS_DIR / DEFAULT_MODEL_SUBDIR)
        self.asr = LocalSenseVoiceEngine(
            model_dir,
            language="auto",
            num_threads=max(2, int(cfg.asr_num_threads or 4)),
        )
        self._base_hotwords = (
            HOTWORDS_FILE.read_text(encoding="utf-8") if HOTWORDS_FILE.exists() else ""
        )
        self._hotwords_mtime = HOTWORDS_FILE.stat().st_mtime if HOTWORDS_FILE.exists() else 0.0
        self._base_rules = (
            HOT_RULES_FILE.read_text(encoding="utf-8") if HOT_RULES_FILE.exists() else ""
        )
        self._pipeline = ChineseTextPipeline(
            hotword_threshold=0.80,
            similar_threshold=0.62,
            convert_to_simplified=True,
            enable_chinese_itn=True,
            enable_zh_en_spacing=True,
            enable_phoneme_hotwords=True,
            enable_local_filler_cleanup=True,
            strip_trailing_period="off",
        )
        self._pipeline.update_rules(self._base_rules)
        self._pipeline.update_hotwords(self._base_hotwords)
        self._hotword_cache_key = ""
        self._hw_lock = threading.Lock()

    def warmup(self) -> None:
        self.asr.load()

    def _sync_dynamic_hotwords_locked(self, extra_hotwords: list[str] | None) -> None:
        disk_mtime = HOTWORDS_FILE.stat().st_mtime if HOTWORDS_FILE.exists() else 0.0
        if disk_mtime != self._hotwords_mtime:
            self._base_hotwords = (
                HOTWORDS_FILE.read_text(encoding="utf-8") if HOTWORDS_FILE.exists() else ""
            )
            self._hotwords_mtime = disk_mtime
            self._hotword_cache_key = ""

        cleaned: list[str] = []
        seen: set[str] = set()
        for item in extra_hotwords or []:
            w = str(item or "").strip()
            if 2 <= len(w) <= 24 and w not in seen:
                seen.add(w)
                cleaned.append(w)
        cache_key = "\n".join(cleaned)
        if cache_key == self._hotword_cache_key:
            return

        merged = self._base_hotwords
        if cleaned:
            merged = (merged.rstrip() + "\n" + "\n".join(cleaned) + "\n") if merged.strip() else "\n".join(cleaned)
        self._pipeline.update_hotwords(merged)
        self._hotword_cache_key = cache_key

    def transcribe_wav_base64(
        self,
        audio_b64: str,
        *,
        hotwords: list[str] | None = None,
        clean_fillers: bool = True,
    ) -> dict[str, Any]:
        wav_bytes = base64.b64decode(audio_b64, validate=True)
        samples, sr = decode_wav_bytes_to_float32(wav_bytes)
        asr_res = self.asr.transcribe(samples, sample_rate=sr)
        if not asr_res.text:
            return {
                "ok": True,
                "raw_text": "",
                "text": "",
                "asr_ms": asr_res.elapsed_ms,
                "duration_sec": round(asr_res.duration_sec, 2),
                "hotword_hits": [],
                "similar_hotwords": [],
            }
        # Serialize pipeline hotword sync + clean_fillers toggle + process across concurrent requests
        with self._hw_lock:
            self._sync_dynamic_hotwords_locked(hotwords)
            self._pipeline.enable_local_filler_cleanup = bool(clean_fillers)
            zh_res = self._pipeline.process(asr_res.text, for_llm=not clean_fillers)
        return {
            "ok": True,
            "raw_text": asr_res.text,
            "text": zh_res.text,
            "asr_ms": asr_res.elapsed_ms,
            "duration_sec": round(asr_res.duration_sec, 2),
            "hotword_hits": [f"{orig}→{hw}" for orig, hw, _ in zh_res.matched_hotwords],
            "similar_hotwords": zh_res.similar_hotwords,
        }


def _parse_allowed_loopback_origins(env_value: str | None = None) -> set[str]:
    """Parse optional comma-separated loopback Origin allowlist from QIANMIAN_VOICE_ALLOWED_ORIGINS."""
    raw = os.environ.get("QIANMIAN_VOICE_ALLOWED_ORIGINS", "") if env_value is None else env_value
    allowed: set[str] = set()
    for part in raw.split(","):
        candidate = part.strip().rstrip("/")
        if not candidate:
            continue
        parsed = urlparse(candidate)
        if (
            parsed.scheme == "http"
            and (parsed.hostname or "").lower() in ("127.0.0.1", "localhost")
            and parsed.port is not None
        ):
            allowed.add(f"http://{parsed.hostname.lower()}:{parsed.port}")
    return allowed


def _resolve_trusted_cors_origin(
    handler: BaseHTTPRequestHandler,
    *,
    allowed_origins: set[str] | None = None,
) -> tuple[bool, str]:
    """Validate loopback client, Host header, and optional browser Origin.

    Returns `(is_trusted, cors_origin_to_echo)`. `cors_origin_to_echo` is empty when
    no browser `Origin` header was sent.
    """
    client_ip = handler.client_address[0] if handler.client_address else ""
    if client_ip not in ("127.0.0.1", "::1"):
        return False, ""
    host = (handler.headers.get("Host") or "").strip().lower()
    if host:
        host_only = host.split(":", 1)[0]
        if host_only not in ("127.0.0.1", "localhost"):
            return False, ""
    origin = (handler.headers.get("Origin") or "").strip()
    if origin:
        parsed = urlparse(origin)
        if (
            parsed.scheme != "http"
            or (parsed.hostname or "").lower() not in ("127.0.0.1", "localhost")
            or parsed.port is None
        ):
            return False, ""
        normalized = f"http://{parsed.hostname.lower()}:{parsed.port}"
        allowlist = _parse_allowed_loopback_origins() if allowed_origins is None else allowed_origins
        if normalized not in allowlist:
            return False, ""
        return True, normalized
    return True, ""


def _is_trusted_loopback_request(
    handler: BaseHTTPRequestHandler,
    *,
    allowed_origins: set[str] | None = None,
) -> bool:
    """Block DNS-rebinding and unauthorized browser CSRF against local loopback endpoints."""
    ok, _ = _resolve_trusted_cors_origin(handler, allowed_origins=allowed_origins)
    return ok


def make_handler(service: LocalAsrBridgeService, *, allowed_origins: set[str] | None = None):
    class _Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args) -> None:
            logger.debug(format, *args)

        def _send_cors_headers(self, cors_origin: str) -> None:
            if cors_origin:
                self.send_header("Access-Control-Allow-Origin", cors_origin)
                self.send_header("Vary", "Origin")

        def _send_json(self, code: int, payload: dict, *, cors_origin: str = "") -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self._send_cors_headers(cors_origin)
            self.end_headers()
            self.wfile.write(body)

        def _read_json_body(self, max_bytes: int, *, cors_origin: str = "") -> dict | None:
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0 or length > max_bytes:
                self._send_json(400, {"ok": False, "error": "invalid_payload_size"}, cors_origin=cors_origin)
                return None
            raw = self.rfile.read(length)
            data = json.loads(raw.decode("utf-8"))
            if not isinstance(data, dict):
                self._send_json(400, {"ok": False, "error": "invalid_json_object"}, cors_origin=cors_origin)
                return None
            return data

        def do_OPTIONS(self) -> None:
            ok, cors_origin = _resolve_trusted_cors_origin(self, allowed_origins=allowed_origins)
            if not ok or not cors_origin:
                self._send_json(403, {"ok": False, "error": "loopback_origin_forbidden"})
                return
            self.send_response(204)
            self._send_cors_headers(cors_origin)
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_GET(self) -> None:
            ok, cors_origin = _resolve_trusted_cors_origin(self, allowed_origins=allowed_origins)
            if not ok:
                self._send_json(403, {"ok": False, "error": "loopback_origin_forbidden"})
                return
            if self.path == "/health":
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "engine": "sensevoice-small-int8",
                        "model_ready": service.asr._recognizer is not None,
                    },
                    cors_origin=cors_origin,
                )
                return
            self._send_json(404, {"ok": False, "error": "not_found"}, cors_origin=cors_origin)

        def do_POST(self) -> None:
            ok, cors_origin = _resolve_trusted_cors_origin(self, allowed_origins=allowed_origins)
            if not ok:
                self._send_json(403, {"ok": False, "error": "loopback_origin_forbidden"})
                return

            if self.path == "/transcribe":
                try:
                    data = self._read_json_body(MAX_REQUEST_BYTES, cors_origin=cors_origin)
                    if data is None:
                        return
                    audio_b64 = str(data.get("audio_base64") or "")
                    if not audio_b64:
                        self._send_json(400, {"ok": False, "error": "audio_base64_required"}, cors_origin=cors_origin)
                        return
                    hotwords = data.get("hotwords")
                    if not isinstance(hotwords, list):
                        hotwords = None
                    clean_fillers = bool(data.get("clean_fillers", True))
                    result = service.transcribe_wav_base64(
                        audio_b64,
                        hotwords=hotwords,
                        clean_fillers=clean_fillers,
                    )
                    self._send_json(200, result, cors_origin=cors_origin)
                except Exception as exc:
                    logger.exception("Local ASR bridge transcribe error")
                    self._send_json(500, {"ok": False, "error": str(exc)}, cors_origin=cors_origin)
                return

            self._send_json(404, {"ok": False, "error": "not_found"}, cors_origin=cors_origin)

    return _Handler


def run_server(port: int = DEFAULT_PORT) -> None:
    handlers: list[logging.Handler] = []
    if sys.stderr is not None:
        handlers.append(logging.StreamHandler(sys.stderr))
    else:
        try:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            handlers.append(logging.FileHandler(DATA_DIR / "local_asr_bridge.log", mode="w", encoding="utf-8"))
        except Exception:
            handlers.append(logging.NullHandler())
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=handlers,
    )
    service = LocalAsrBridgeService()
    service.warmup()
    # Strictly loopback 127.0.0.1 only — never exposed on LAN or external interfaces
    server = ThreadingHTTPServer((DEFAULT_HOST, int(port)), make_handler(service))
    logger.info("Local SenseVoice ASR bridge listening on http://%s:%d", DEFAULT_HOST, int(port))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    p = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else DEFAULT_PORT
    run_server(p)

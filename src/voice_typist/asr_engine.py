"""Local offline SenseVoice-Small (ONNX int8) ASR engine via sherpa-onnx.

Zero cloud dependency, zero pickle loading (pure .onnx + tokens.txt only).
Includes silence trimming and energy-aware chunking for recordings longer than 25s.
"""

from __future__ import annotations

from dataclasses import dataclass
import io
import logging
from pathlib import Path
import threading
import time
import wave
import httpx
import numpy as np

from .config import AppConfig
from .llm_polisher import validate_endpoint_url

logger = logging.getLogger("voice_typist.asr")

SAMPLE_RATE = 16000
MIN_AUDIO_SEC = 0.18
SILENCE_RMS_THRESHOLD = 0.0025
MAX_CHUNK_SEC = 24.0
MIN_CHUNK_SEC = 14.0


@dataclass(frozen=True)
class AsrResult:
    text: str
    elapsed_ms: int
    duration_sec: float


def trim_silence(
    samples: np.ndarray,
    *,
    sample_rate: int = SAMPLE_RATE,
    threshold: float = 0.004,
    pad_ms: int = 180,
) -> np.ndarray:
    """Trim leading and trailing silence while preserving a gentle speech margin."""
    if samples.size == 0:
        return samples
    frame_len = max(1, int(sample_rate * 0.02))  # 20ms windows
    num_frames = samples.size // frame_len
    if num_frames <= 1:
        return samples

    trimmed = samples[: num_frames * frame_len].reshape(num_frames, frame_len)
    rms = np.sqrt(np.mean(trimmed * trimmed, axis=1))
    active = np.flatnonzero(rms >= threshold)
    if active.size == 0:
        return np.empty(0, dtype=np.float32)

    pad_frames = max(1, int(pad_ms / 20))
    start_frame = max(0, int(active[0]) - pad_frames)
    end_frame = min(num_frames, int(active[-1]) + 1 + pad_frames)
    start_idx = start_frame * frame_len
    end_idx = min(samples.size, end_frame * frame_len)
    return samples[start_idx:end_idx]


def extract_active_speech(samples: np.ndarray, *, sample_rate: int = SAMPLE_RATE) -> np.ndarray:
    """Trim silence and validate active-frame speech so leading pauses never drop quiet utterances."""
    wav = np.asarray(samples, dtype=np.float32)
    if wav.ndim > 1:
        wav = wav[:, 0]
    min_samples = int(MIN_AUDIO_SEC * sample_rate)
    if wav.size < min_samples:
        return np.empty(0, dtype=np.float32)
    frame_len = max(1, int(sample_rate * 0.02))
    num_frames = wav.size // frame_len
    if num_frames <= 0:
        return np.empty(0, dtype=np.float32)
    frame_rms = np.sqrt(np.mean(wav[: num_frames * frame_len].reshape(num_frames, frame_len) ** 2, axis=1))
    if int(np.count_nonzero(frame_rms >= SILENCE_RMS_THRESHOLD)) < 3:
        return np.empty(0, dtype=np.float32)
    trimmed = trim_silence(wav, sample_rate=sample_rate, threshold=SILENCE_RMS_THRESHOLD)
    return trimmed if trimmed.size >= min_samples else np.empty(0, dtype=np.float32)


def normalize_quiet_speech(
    samples: np.ndarray,
    *,
    target_peak: float = 0.65,
    max_gain: float = 6.0,
) -> np.ndarray:
    """Gently boost quiet far-field speech without distorting loud speech or amplifying silence."""
    if samples.size == 0:
        return samples
    peak = float(np.max(np.abs(samples)))
    if peak <= 1e-4 or peak >= target_peak:
        return samples
    gain = min(max_gain, target_peak / peak)
    if gain <= 1.05:
        return samples
    return np.clip(samples * gain, -1.0, 1.0).astype(np.float32, copy=False)


def split_audio_for_sensevoice(
    samples: np.ndarray,
    *,
    sample_rate: int = SAMPLE_RATE,
    max_chunk_sec: float = MAX_CHUNK_SEC,
    min_chunk_sec: float = MIN_CHUNK_SEC,
) -> list[np.ndarray]:
    """Split long audio at quietest energy valleys so SenseVoice handles 1-2 min speech cleanly."""
    max_samples = int(max_chunk_sec * sample_rate)
    min_samples = int(min_chunk_sec * sample_rate)
    if samples.size <= max_samples:
        return [samples]

    chunks: list[np.ndarray] = []
    pos = 0
    total = samples.size
    win = int(0.1 * sample_rate)  # 100ms RMS search step

    while pos < total:
        remaining = total - pos
        if remaining <= max_samples:
            chunks.append(samples[pos:total])
            break

        search_start = pos + min_samples
        search_end = min(total, pos + max_samples)
        best_cut = search_end
        best_rms = float("inf")

        cursor = search_start
        while cursor + win <= search_end:
            seg = samples[cursor : cursor + win]
            rms = float(np.sqrt(np.mean(seg * seg)))
            if rms < best_rms:
                best_rms = rms
                best_cut = cursor + win // 2
            cursor += win

        chunks.append(samples[pos:best_cut])
        pos = best_cut

    return chunks


class LocalSenseVoiceEngine:
    """Thread-safe wrapper around sherpa_onnx.OfflineRecognizer.from_sense_voice."""

    def __init__(
        self,
        model_dir: Path | str,
        *,
        language: str = "auto",
        num_threads: int = 4,
    ) -> None:
        self.model_dir = Path(model_dir)
        self.language = language or "auto"
        self.num_threads = max(1, int(num_threads))
        self._recognizer = None
        self._lock = threading.Lock()
        self._loaded_signature: tuple[str, str, int] | None = None

    def resolve_model_files(self) -> tuple[Path, Path]:
        """Locate verified pure ONNX weights + tokens.txt inside model_dir."""
        if not self.model_dir.exists():
            raise FileNotFoundError(f"模型目录不存在：{self.model_dir}")
        tokens = self.model_dir / "tokens.txt"
        if not tokens.is_file():
            raise FileNotFoundError(f"缺少词表文件：{tokens}")

        for candidate_name in ("model.int8.onnx", "model.onnx"):
            candidate = self.model_dir / candidate_name
            if candidate.is_file() and candidate.suffix.lower() == ".onnx":
                return candidate, tokens

        raise FileNotFoundError(
            f"模型目录中未找到 model.int8.onnx 或 model.onnx：{self.model_dir}"
        )

    def is_model_available(self) -> bool:
        try:
            self.resolve_model_files()
            return True
        except FileNotFoundError:
            return False

    def load(self) -> None:
        """Load ONNX recognizer into RAM once (idempotent)."""
        sig = (str(self.model_dir), self.language, self.num_threads)
        with self._lock:
            if self._recognizer is not None and self._loaded_signature == sig:
                return
            model_path, tokens_path = self.resolve_model_files()
            t0 = time.perf_counter()
            import sherpa_onnx

            logger.info("Loading local SenseVoice ONNX model from %s ...", model_path.name)
            self._recognizer = sherpa_onnx.OfflineRecognizer.from_sense_voice(
                model=str(model_path),
                tokens=str(tokens_path),
                language=self.language,
                use_itn=True,
                num_threads=self.num_threads,
                provider="cpu",
                debug=False,
            )
            self._loaded_signature = sig
            logger.info("SenseVoice model ready in %.2fs", time.perf_counter() - t0)

    def reload_if_needed(self, *, model_dir: Path | str, language: str, num_threads: int) -> None:
        self.model_dir = Path(model_dir)
        self.language = language or "auto"
        self.num_threads = max(1, int(num_threads))
        self.load()

    def transcribe(self, samples: np.ndarray, sample_rate: int = SAMPLE_RATE) -> AsrResult:
        """Transcribe float32 mono waveform in memory."""
        if samples is None or samples.size == 0:
            return AsrResult(text="", elapsed_ms=0, duration_sec=0.0)

        duration_sec = float(np.asarray(samples).shape[0]) / float(sample_rate)
        trimmed = extract_active_speech(samples, sample_rate=sample_rate)
        if trimmed.size == 0:
            return AsrResult(text="", elapsed_ms=0, duration_sec=duration_sec)

        normalized = normalize_quiet_speech(trimmed)
        self.load()
        t0 = time.perf_counter()
        chunks = split_audio_for_sensevoice(normalized, sample_rate=sample_rate)
        parts: list[str] = []

        with self._lock:
            recognizer = self._recognizer
            if recognizer is None:
                raise RuntimeError("SenseVoice recognizer failed to initialize")
            for chunk in chunks:
                stream = recognizer.create_stream()
                stream.accept_waveform(sample_rate, chunk)
                recognizer.decode_stream(stream)
                piece = (stream.result.text or "").strip()
                if piece:
                    parts.append(piece)

        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        return AsrResult(
            text=" ".join(parts).strip() if len(parts) > 1 else (parts[0] if parts else ""),
            elapsed_ms=elapsed_ms,
            duration_sec=duration_sec,
        )


def encode_float32_to_wav_bytes(samples: np.ndarray, sample_rate: int = SAMPLE_RATE) -> bytes:
    """Encode mono float32 waveform directly into in-memory PCM16 WAV bytes (0 temp files, 0 ffmpeg)."""
    wav = np.asarray(samples, dtype=np.float32)
    if wav.ndim > 1:
        wav = wav[:, 0]
    pcm = np.clip(wav * 32767.0, -32768, 32767).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm.tobytes())
    return buf.getvalue()


def decode_wav_bytes_to_float32(wav_bytes: bytes) -> tuple[np.ndarray, int]:
    """Decode standard PCM16 WAV bytes into mono float32 numpy array (pure stdlib, 0 ffmpeg)."""
    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        sr = int(wf.getframerate())
        channels = int(wf.getnchannels())
        sampwidth = int(wf.getsampwidth())
        raw = wf.readframes(wf.getnframes())
    if sampwidth != 2:
        raise ValueError(f"Unsupported WAV sample width: {sampwidth * 8} bit (expected 16-bit PCM)")
    pcm = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if channels > 1:
        pcm = pcm.reshape(-1, channels)[:, 0]
    return pcm, sr


class CloudAsrEngine:
    """OpenAI-compatible cloud ASR adapter (Groq Whisper / SiliconFlow SenseVoice / OpenAI / DashScope)."""

    def __init__(self, http_client: httpx.Client | None = None) -> None:
        self._injected_client = http_client

    def _endpoint(self, base_url: str) -> str:
        clean = validate_endpoint_url(base_url)
        if clean.endswith("/audio/transcriptions"):
            return clean
        return f"{clean}/audio/transcriptions"

    def transcribe(
        self,
        samples: np.ndarray,
        cfg: AppConfig,
        *,
        sample_rate: int = SAMPLE_RATE,
        hotword_terms: list[str] | None = None,
    ) -> AsrResult | None:
        """Transcribe via configured OpenAI-compatible cloud ASR; returns None on error for local fallback."""
        if not cfg.is_cloud_asr_ready():
            return None
        duration_sec = float(np.asarray(samples).shape[0]) / float(sample_rate)
        trimmed = extract_active_speech(samples, sample_rate=sample_rate)
        if trimmed.size == 0:
            return AsrResult(text="", elapsed_ms=0, duration_sec=duration_sec)

        normalized = normalize_quiet_speech(trimmed)
        wav_bytes = encode_float32_to_wav_bytes(normalized, sample_rate=sample_rate)

        t0 = time.perf_counter()
        try:
            url = self._endpoint(cfg.resolved_asr_base_url())
            model = cfg.resolved_asr_model()
            headers: dict[str, str] = {}
            if cfg.asr_api_key.strip():
                headers["Authorization"] = f"Bearer {cfg.asr_api_key.strip()}"

            data: dict[str, str] = {"model": model}
            lang = (cfg.asr_language or "auto").strip().lower()
            if lang and lang != "auto":
                data["language"] = lang

            # Feed top dictionary terms as Whisper/OpenAI prompt hints so English tech terms land crisply!
            terms = [t.strip() for t in (hotword_terms or []) if t.strip()][:28]
            if terms:
                data["prompt"] = "以下是中英混合简体中文口述，可能包含专词：" + "、".join(terms)
            else:
                data["prompt"] = "以下是中英混合简体中文自然对话，请保留英文技术专词。"

            files = {"file": ("speech.wav", wav_bytes, "audio/wav")}
            timeout = max(6.0, float(cfg.asr_timeout_sec))

            if self._injected_client is not None:
                resp = self._injected_client.post(
                    url, headers=headers, data=data, files=files, timeout=timeout
                )
            else:
                with httpx.Client(timeout=timeout, trust_env=True) as client:
                    resp = client.post(url, headers=headers, data=data, files=files)

            if resp.status_code != 200:
                logger.warning("Cloud ASR HTTP %s: %s", resp.status_code, resp.text[:160])
                return None

            parsed = resp.json()
            text = str(parsed.get("text") or "").strip()
            elapsed_ms = int((time.perf_counter() - t0) * 1000)
            return AsrResult(text=text, elapsed_ms=elapsed_ms, duration_sec=duration_sec)
        except Exception as exc:
            logger.warning("Cloud ASR failed (%s); falling back to local SenseVoice", exc)
            return None

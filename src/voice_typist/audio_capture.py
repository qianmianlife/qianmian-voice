"""Pure-RAM microphone audio capture and zero-conflict Windows winsound cues.

Upgrades in v1.1:
- Pre-synthesized in-memory WAV chimes played via native Windows `winsound` (SND_MEMORY | SND_ASYNC),
  so audio feedback takes <1ms and NEVER collides with PortAudio / Bluetooth / Realtek mic capture.
- Optional tail grace buffer (`tail_pad_ms`) on stop() so the final syllable is never clipped.
- Optional max recording timeout callback to prevent forgotten open mic in toggle mode.
"""

from __future__ import annotations

import io
import logging
import math
import threading
import time
from typing import Callable
import wave
import numpy as np

logger = logging.getLogger("voice_typist.audio")

SAMPLE_RATE = 16000
CHANNELS = 1
BLOCK_SIZE = 512  # 32ms blocks -> ~31 FPS waveform updates

_CHIME_CACHE: dict[str, bytes] = {}


def _build_chime_wav_bytes(notes: list[tuple[float, float]], gain: float, sr: int = 24000) -> bytes:
    """Synthesize a click-free soft chime directly into an in-memory PCM16 WAV buffer."""
    segments: list[np.ndarray] = []
    for freq, dur in notes:
        n = int(sr * dur)
        t = np.linspace(0.0, dur, n, endpoint=False, dtype=np.float32)
        env = np.sin(np.pi * t / dur) ** 0.75
        wave_f = np.sin(2.0 * math.pi * freq * t) * env * gain
        segments.append(wave_f)
    pcm = np.clip(np.concatenate(segments) * 32767.0, -32768, 32767).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())
    return buf.getvalue()


def _get_chime_bytes(kind: str) -> bytes:
    if kind not in _CHIME_CACHE:
        specs: dict[str, tuple[list[tuple[float, float]], float]] = {
            "start": ([(587.33, 0.050), (880.00, 0.065)], 0.14),   # Soft D5 -> A5
            "stop": ([(783.99, 0.045), (523.25, 0.060)], 0.12),    # Soft G5 -> C5
            "done": ([(659.25, 0.040), (987.77, 0.060)], 0.11),    # Crisp E5 -> B5
            "cancel": ([(392.00, 0.055), (311.13, 0.070)], 0.12),  # Gentle low cancel
            "error": ([(329.63, 0.080), (261.63, 0.100)], 0.14),   # Error cue
        }
        notes, gain = specs.get(kind, specs["error"])
        _CHIME_CACHE[kind] = _build_chime_wav_bytes(notes, gain)
    return _CHIME_CACHE[kind]


def play_chime(kind: str) -> None:
    """Play subtle non-blocking chime via Windows native winsound (0 PortAudio conflict)."""
    try:
        import winsound

        wav_bytes = _get_chime_bytes(kind)
        winsound.PlaySound(wav_bytes, winsound.SND_MEMORY | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
    except Exception:
        pass


def list_input_devices() -> list[tuple[int, str]]:
    """Return available microphone input devices as (index, display_name)."""
    try:
        import sounddevice as sd

        devices = sd.query_devices()
        default_in = sd.default.device[0] if sd.default.device is not None else -1
        result: list[tuple[int, str]] = []
        seen_names: set[str] = set()
        for idx, dev in enumerate(devices):
            if int(dev.get("max_input_channels", 0)) <= 0:
                continue
            name = str(dev.get("name", f"麦克风 #{idx}")).strip()
            host_idx = dev.get("hostapi", 0)
            try:
                host_name = sd.query_hostapis(host_idx).get("name", "")
            except Exception:
                host_name = ""
            dedup_key = f"{name}|{host_name}"
            if dedup_key in seen_names:
                continue
            seen_names.add(dedup_key)
            suffix = "（系统默认）" if idx == default_in else ""
            label = f"{name} [{host_name}]{suffix}" if host_name else f"{name}{suffix}"
            result.append((idx, label))
        return result
    except Exception as exc:
        logger.warning("Failed listing audio input devices: %s", exc)
        return []


class AudioRecorder:
    """Thread-safe pure-RAM 16kHz mono float32 recorder with real-time RMS level & safety cap."""

    def __init__(
        self,
        *,
        sample_rate: int = SAMPLE_RATE,
        device_index: int | None = None,
        on_level: Callable[[float], None] | None = None,
        on_max_duration: Callable[[], None] | None = None,
        max_duration_sec: int = 180,
    ) -> None:
        self.sample_rate = sample_rate
        self.device_index = device_index
        self.on_level = on_level
        self.on_max_duration = on_max_duration
        self.max_duration_sec = max(15, int(max_duration_sec))
        self._lock = threading.Lock()
        self._chunks: list[np.ndarray] = []
        self._total_samples = 0
        self._limit_triggered = False
        self._stream = None
        self._recording = False

    @property
    def is_recording(self) -> bool:
        with self._lock:
            return self._recording

    def start(self, device_index: int | None = None) -> None:
        import sounddevice as sd

        with self._lock:
            if self._recording:
                return
            if device_index is not None:
                self.device_index = device_index
            self._chunks = []
            self._total_samples = 0
            self._limit_triggered = False
            max_samples = self.sample_rate * self.max_duration_sec

            def _callback(indata: np.ndarray, frames: int, time_info, status) -> None:
                if status:
                    logger.debug("Audio input status: %s", status)
                mono = np.array(indata[:, 0], dtype=np.float32, copy=True)
                trigger_cap = False
                with self._lock:
                    if not self._recording:
                        return
                    self._chunks.append(mono)
                    self._total_samples += mono.size
                    if self._total_samples >= max_samples and not self._limit_triggered:
                        self._limit_triggered = True
                        trigger_cap = True
                if self.on_level is not None:
                    rms = float(np.sqrt(np.mean(mono * mono)))
                    level = min(1.0, max(0.0, (rms - 0.002) / 0.10))
                    try:
                        self.on_level(level)
                    except Exception:
                        pass
                if trigger_cap and self.on_max_duration is not None:
                    threading.Thread(target=self.on_max_duration, daemon=True).start()

            stream_kwargs = {
                "samplerate": self.sample_rate,
                "channels": CHANNELS,
                "dtype": "float32",
                "blocksize": BLOCK_SIZE,
                "callback": _callback,
            }
            if self.device_index is not None:
                stream_kwargs["device"] = self.device_index

            try:
                self._stream = sd.InputStream(**stream_kwargs)
                self._recording = True
                self._stream.start()
            except Exception:
                if "device" in stream_kwargs:
                    stream_kwargs.pop("device", None)
                    self._stream = sd.InputStream(**stream_kwargs)
                    self._recording = True
                    self._stream.start()
                else:
                    self._recording = False
                    self._stream = None
                    raise

    def stop(self, *, tail_pad_ms: int = 0) -> np.ndarray:
        """Stop recording (with optional short tail grace period to avoid clipping final syllable)."""
        if tail_pad_ms > 0 and self.is_recording:
            time.sleep(min(0.35, tail_pad_ms / 1000.0))

        with self._lock:
            self._recording = False
            stream = self._stream
            self._stream = None
            chunks = self._chunks
            self._chunks = []
            self._total_samples = 0

        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception as exc:
                logger.debug("Ignoring stream close error: %s", exc)

        if not chunks:
            return np.empty(0, dtype=np.float32)
        return np.concatenate(chunks, axis=0).astype(np.float32, copy=False)

    def cancel(self) -> None:
        """Abort active recording immediately and discard buffered audio from RAM."""
        self.stop(tail_pad_ms=0)

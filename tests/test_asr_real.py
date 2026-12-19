"""Real local SenseVoice-Small (ONNX int8) inference benchmark & chunker tests."""

from pathlib import Path
import base64
import httpx
import pytest
import wave
import numpy as np

from voice_typist.asr_engine import (
    CloudAsrEngine,
    LocalSenseVoiceEngine,
    SAMPLE_RATE,
    decode_wav_bytes_to_float32,
    encode_float32_to_wav_bytes,
    extract_active_speech,
    normalize_quiet_speech,
    split_audio_for_sensevoice,
    trim_silence,
)
from voice_typist.config import AppConfig, DEFAULT_MODEL_SUBDIR, MODELS_DIR
from voice_typist.local_asr_server import LocalAsrBridgeService
from voice_typist.text_pipeline import ChineseTextPipeline


def _read_wav_float32(path: Path) -> tuple[np.ndarray, int]:
    with wave.open(str(path), "rb") as wf:
        sr = wf.getframerate()
        frames = wf.readframes(wf.getnframes())
        pcm = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
        if wf.getnchannels() > 1:
            pcm = pcm.reshape(-1, wf.getnchannels())[:, 0]
        return pcm, sr


def test_silence_rejection_and_long_audio_chunker():
    silence = np.zeros(SAMPLE_RATE * 2, dtype=np.float32)
    assert trim_silence(silence).size == 0
    assert extract_active_speech(silence).size == 0

    # Faint noise floor & single 10ms key click must be rejected
    rng_n = np.random.default_rng(7)
    hiss = rng_n.normal(0, 0.0008, SAMPLE_RATE * 2).astype(np.float32)
    assert extract_active_speech(hiss).size == 0
    click = np.zeros(SAMPLE_RATE * 2, dtype=np.float32)
    click[1000:1160] = 0.05
    assert extract_active_speech(click).size == 0

    # 6s silence + 0.4s quiet speech (overall RMS ~0.0012 < 0.0025) MUST be kept
    delayed = np.zeros(int(SAMPLE_RATE * 6.4), dtype=np.float32)
    delayed[SAMPLE_RATE * 6 :] = 0.005
    assert extract_active_speech(delayed).size >= int(SAMPLE_RATE * 0.4)

    # Simulate a 55-second recording with quiet pauses at 20s and 42s
    rng = np.random.default_rng(42)
    wav = (rng.normal(0, 0.05, SAMPLE_RATE * 55)).astype(np.float32)
    wav[SAMPLE_RATE * 20 : int(SAMPLE_RATE * 20.5)] = 0.0
    wav[SAMPLE_RATE * 42 : int(SAMPLE_RATE * 42.5)] = 0.0
    chunks = split_audio_for_sensevoice(wav, sample_rate=SAMPLE_RATE)
    assert len(chunks) == 3
    assert sum(c.size for c in chunks) == wav.size

    # Soft peak normalization boosts quiet speech cleanly up to cap without clipping loud speech
    quiet = np.full(1000, 0.05, dtype=np.float32)
    boosted = normalize_quiet_speech(quiet, target_peak=0.65, max_gain=6.0)
    assert np.isclose(float(np.max(np.abs(boosted))), 0.30, atol=1e-4)
    loud = np.full(1000, 0.80, dtype=np.float32)
    assert np.array_equal(normalize_quiet_speech(loud), loud)


def test_real_sensevoice_chinese_and_english_recognition():
    model_dir = MODELS_DIR / DEFAULT_MODEL_SUBDIR
    zh_wav = model_dir / "test_wavs" / "zh.wav"
    en_wav = model_dir / "test_wavs" / "en.wav"
    if not (zh_wav.is_file() and en_wav.is_file()):
        pytest.skip("Local SenseVoice ONNX weights not downloaded; run `python scripts/download_model.py`.")

    engine = LocalSenseVoiceEngine(model_dir, language="auto", num_threads=4)
    pipeline = ChineseTextPipeline()

    zh_audio, zh_sr = _read_wav_float32(zh_wav)
    zh_res = engine.transcribe(zh_audio, sample_rate=zh_sr)
    zh_final = pipeline.process(zh_res.text).text
    print(f"\n[REAL ASR ZH] {zh_res.elapsed_ms} ms ({zh_res.duration_sec:.2f}s audio) -> {zh_final}")
    assert len(zh_final) >= 6
    assert zh_res.elapsed_ms < 5000

    en_audio, en_sr = _read_wav_float32(en_wav)
    en_res = engine.transcribe(en_audio, sample_rate=en_sr)
    en_final = pipeline.process(en_res.text).text
    print(f"[REAL ASR EN] {en_res.elapsed_ms} ms ({en_res.duration_sec:.2f}s audio) -> {en_final}")
    assert len(en_final) >= 6
    assert en_res.elapsed_ms < 5000


def test_cloud_asr_adapter_mocked_and_local_bridge_wav_roundtrip():
    # WAV encode -> decode roundtrip (zero ffmpeg!)
    t = np.linspace(0, 0.5, int(SAMPLE_RATE * 0.5), endpoint=False, dtype=np.float32)
    tone = (0.3 * np.sin(2 * np.pi * 440.0 * t)).astype(np.float32)
    wav_bytes = encode_float32_to_wav_bytes(tone, SAMPLE_RATE)
    assert wav_bytes[:4] == b"RIFF"
    decoded, sr = decode_wav_bytes_to_float32(wav_bytes)
    assert sr == SAMPLE_RATE
    assert decoded.size == tone.size

    # Mocked Groq Cloud ASR (0 paid API calls!)
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer gsk-mock"
        assert "audio/transcriptions" in str(request.url)
        return httpx.Response(200, json={"text": "这样耗费的 token 多吗？"})

    cfg = AppConfig(
        asr_provider="groq",
        asr_base_url="https://api.groq.com/openai/v1",
        asr_model="whisper-large-v3-turbo",
        asr_api_key="gsk-mock",
    )
    res = CloudAsrEngine(http_client=httpx.Client(transport=httpx.MockTransport(handler))).transcribe(
        tone, cfg, hotword_terms=["token", "GitHub"]
    )
    assert res is not None
    assert "token" in res.text


def test_local_asr_bridge_real_wav():
    # Real local bridge service decoding official zh.wav via base64
    zh_wav = MODELS_DIR / DEFAULT_MODEL_SUBDIR / "test_wavs" / "zh.wav"
    if not zh_wav.is_file():
        pytest.skip("Local SenseVoice ONNX weights not downloaded; run `python scripts/download_model.py`.")
    b64 = base64.b64encode(zh_wav.read_bytes()).decode("ascii")
    svc = LocalAsrBridgeService()
    out = svc.transcribe_wav_base64(b64, hotwords=["开饭时间"])
    assert out["ok"] is True
    assert len(out["text"]) >= 6

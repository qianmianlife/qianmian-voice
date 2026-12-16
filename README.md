# QianmianVoice (千面声匣)

[![CI](https://github.com/qianmianlife/qianmian-voice/actions/workflows/ci.yml/badge.svg)](https://github.com/qianmianlife/qianmian-voice/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Platform: Windows](https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D6.svg)](https://github.com/qianmianlife/qianmian-voice)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB.svg)](pyproject.toml)

**English** | **[简体中文](README_ZH.md)**

> A **local-first, zero-backdoor, privacy-hardened AI voice dictation & voice-command rewriter for Windows** — an open-source alternative to paid tools like Typeless / Wispr Flow, built with **SenseVoice-Small (ONNX int8)**, audited **CapsWriter-Offline** Chinese NLP, a non-activating obsidian floating waveform pill, and optional OpenAI-compatible / Ollama polishing.

![QianmianVoice (千面声匣) UI Preview](assets/preview.png)

---

## Key Features

- **100% Offline, Free Local ASR (~150 ms latency)**: Powered by `sherpa-onnx` + `SenseVoice-Small (int8 ONNX)` supporting Chinese, English, Cantonese, Japanese, and Korean with automatic silence trimming, quiet-speech normalization, and energy-valley chunking for long dictation.
- **Typeless-Style AI Oral-to-Written Polishing (Optional)**: Strips hesitation fillers, self-corrections, and stutters while preserving intent. Supports DeepSeek, SiliconFlow, DashScope, Google Gemini, OpenAI, custom OpenAI-compatible APIs, or **100% offline local Ollama**.
- **Selected-Text Voice Rewrite & Translation (`Ctrl + Alt`)**: Highlight any text in any app, press `Ctrl + Alt`, speak a command (e.g., *"Translate to natural English"*, *"Make this more concise"*, *"Turn into 3 bullet points"*), and press `Alt` to replace it in place. With no text selected, `Ctrl + Alt` generates new text directly at the cursor.
- **Screenshot-Safe Clipboard Preservation**: Injects dictated text into any Windows app while backing up and restoring your previous clipboard contents (both text and screenshots/images).
- **Non-Activating Obsidian Floating Waveform Pill**: Real-time audio level bars with zero focus stealing — your cursor stays locked in your IDE, browser, chat app, or document.
- **Strong Chinese & Mixed-Language Post-Processing**: Phoneme/pinyin fuzzy hotwords with alias & context-blacklist rules, regex substitutions, idiom-aware Chinese ITN (spoken numbers → Arabic numerals without breaking idioms like `一心一意`), Zh-En spacing, and Traditional → Simplified conversion.
- **Auditable Zero-Backdoor Security**: Enforced by `tests/test_security_audit.py` on every commit (no `subprocess`, `pickle`, `winreg`, telemetry SDKs, or unapproved hosts; non-keylogger `WH_KEYBOARD_LL` hook; Windows DPAPI `CurrentUser` secret vault isolated outside the app folder).

---

## Quick Start (Windows 10 / 11)

### 1. Clone & Install

```powershell
git clone https://github.com/qianmianlife/qianmian-voice.git
cd qianmian-voice

python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
```

### 2. Download the Offline SenseVoice Model (~230 MB, one-time)

```powershell
python scripts/download_model.py
```

This fetches the official `k2-fsa/sherpa-onnx` `SenseVoice-Small (int8 ONNX)` archive from GitHub Releases into `models/`, blocks unsafe tar links/paths, and verifies the SHA-256 digests of `model.int8.onnx` and `tokens.txt`.

### 3. Launch

- **Silent tray launch (no console window)**: double-click `launch.vbs` (or run `pythonw -m voice_typist`)
- **Create a Desktop shortcut**: run `powershell -ExecutionPolicy Bypass -File .\创建桌面快捷方式.ps1`
- **Debug console launch**: run `启动声匣（调试日志）.bat` or `qianmian-voice`

---

## Default Controls

| Action | Default Hotkey | Pill Color |
| :--- | :--- | :--- |
| Start / stop voice dictation | Solo tap **Left Alt** or **Right Alt** | Emerald Green |
| Voice-command rewrite selected text (or generate at cursor) | **`Ctrl + Alt`** → speak → **`Alt`** | Violet Gold |
| Cancel current recording | **`Esc`** or click `✕` on the floating pill | Dismissed |
| Open Settings / Hotwords / History / Security tab | Double-click system tray icon | Settings Window |

All hotkeys, trigger modes (toggle vs. push-to-talk), ASR backends, LLM polish styles, and custom hotwords can be customized inside the PySide6 settings dialog.

---

## Architecture Overview

```text
src/voice_typist/
├── app.py                # Single-process desktop orchestrator & single-instance mutex
├── asr_engine.py         # Local SenseVoice ONNX + silence trim + energy-valley chunker + Cloud ASR adapter
├── audio_capture.py      # Pure-RAM microphone capture via sounddevice
├── config.py             # Settings persistence + Windows DPAPI CurrentUser secret vault
├── llm_polisher.py       # Typeless-style oral polisher, selected-text voice rewriter & Ollama detector
├── local_asr_server.py   # Strictly loopback-only (127.0.0.1) offline ASR bridge (`/health`, `/transcribe`)
├── text_pipeline.py      # Unified Chinese NLP post-processing & offline filler cleanup
├── win_hotkey.py         # Auditable Win32 WH_KEYBOARD_LL state machine (non-keylogger)
├── win_injector.py       # Screenshot-safe clipboard backup/restore & Win32 input injection
├── chinese_core/         # Audited MIT Chinese NLP core (derived from CapsWriter-Offline) + Apache-2.0 OpenCC
└── ui/
    ├── floating_pill.py  # Non-activating obsidian-glass floating waveform capsule
    ├── settings_dialog.py# Dark-theme Settings, Hotwords, History & Security Transparency UI
    └── tray_icon.py      # High-DPI native Windows system tray controller
```

---

## Verification & Automated Security Audit

Run the full test suite locally:

```powershell
pytest -v
```

The test suite verifies:
- **Zero-Backdoor AST Audit** (`tests/test_security_audit.py`) — blocks forbidden imports/evals, unapproved hosts, and keystroke logging; runs PySide6 offscreen UI smoke tests.
- **DPAPI Secret Isolation** (`tests/test_dpapi_config.py`) — guarantees zero plaintext or encrypted API keys in `data/config.json`.
- **Hotkey State Machine** (`tests/test_hotkey_state.py`) — verifies solo `Alt` tap, `Alt+Tab` / `Ctrl+Alt` pass-through, push-to-talk, and `Esc` cancel.
- **Chinese NLP Pipeline** (`tests/test_chinese_pipeline.py`) — verifies pinyin fuzzy hotwords, context blacklists, Chinese ITN, Zh-En spacing, and offline filler cleanup.
- **LLM Polisher & Cloud ASR** (`tests/test_llm_polisher.py`, `tests/test_asr_real.py`) — mocked offline tests + optional real SenseVoice benchmark when local weights are present.

See [SECURITY.md](SECURITY.md) for the full threat model and vulnerability reporting instructions.

---

## Credits & Open-Source Attribution

QianmianVoice stands on the shoulders of great open-source work:

- **[HaujetZhao/CapsWriter-Offline](https://github.com/HaujetZhao/CapsWriter-Offline)** (MIT) — vendored offline Chinese NLP modules in `src/voice_typist/chinese_core/` (phoneme fuzzy hotwords, regex rules, idiom-aware Chinese ITN, Zh-En formatter).
- **[opencc-python-reimplemented (OpenCC)](https://github.com/yichen0831/opencc-python)** (Apache-2.0, pip dependency) — Traditional → Simplified Chinese conversion.
- **[k2-fsa/sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx)** (Apache-2.0) & **[FunAudioLLM/SenseVoice](https://github.com/FunAudioLLM/SenseVoice)** (source: MIT; separately downloaded `SenseVoice-Small` pretrained weights: [FunASR `MODEL_LICENSE`](https://github.com/modelscope/FunASR#license)) — offline ONNX speech recognition engine and pretrained weights.

See [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md) for the full vendored MIT notice and complete license breakdown of pip dependencies and downloaded model weights.

---

## License & Maintainer

Released under the [MIT License](LICENSE).

Crafted and open-sourced by **QianmianLife (千面人生 / 千面工坊)** — [qianmianlife.com](https://qianmianlife.com).

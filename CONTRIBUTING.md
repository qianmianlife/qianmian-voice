# Contributing to QianmianVoice (千面声匣)

Thank you for helping improve QianmianVoice! Contributions—bug reports, Chinese/English ASR hotword edge cases, UI polish, and PRs—are very welcome.

## Development Setup (Windows 10 / 11, Python 3.11+)

```powershell
git clone https://github.com/qianmianlife/qianmian-voice.git
cd qianmian-voice

python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"

# Optional: download the offline SenseVoice-Small (int8 ONNX, ~230 MB) model
python scripts/download_model.py
```

## Running Tests

```powershell
pytest -v
```

Notes:
- All unit tests, mocked LLM/ASR tests, DPAPI secret isolation tests, hotkey state-machine tests, PySide6 offscreen UI smoke tests, and the **AST zero-backdoor security audit** run without requiring model weights or paid API keys.
- Real SenseVoice local inference tests automatically run when `models/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17/` is present and skip cleanly otherwise.

## Engineering & Security Guardrails

Before opening a Pull Request, please make sure:

1. **Zero-Backdoor Audit Passes**: Do not add `subprocess`, `pickle`, `urllib.request`, `requests`, `winreg`, telemetry SDKs, or unexpected external URLs under `src/voice_typist/`. Keep standalone setup utilities (like model downloaders) under `scripts/`.
2. **Never Log Keystrokes or Secrets**: `src/voice_typist/win_hotkey.py` must never log key events, and `data/config.json` must never persist API keys.
3. **Preserve Upstream Attribution**: Do not remove copyright or license notices inside `src/voice_typist/chinese_core/` or `THIRD_PARTY_LICENSES.md`.
4. **Keep PRs Focused**: Include regression tests in `tests/` for any bug fix or new pipeline/hotkey behavior.

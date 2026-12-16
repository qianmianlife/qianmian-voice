# Security Policy

QianmianVoice (千面声匣) is designed as a **local-first, zero-backdoor, zero-telemetry** desktop voice dictation tool for Windows. Because global hotkey hooks and microphone access require high user trust, security guarantees are enforced by automated tests on every commit.

## Built-In Security Architecture

1. **Automated Zero-Backdoor AST Audit (`tests/test_security_audit.py`)**
   - Every Python module under `src/voice_typist/` is parsed via Python `ast` in CI.
   - Forbidden imports (`subprocess`, `pickle`, `marshal`, `winreg`, `requests`, `socket`, `urllib.request`, `sentry_sdk`, `posthog`) and dynamic execution calls (`eval`, `exec`, `__import__`, `os.system`, `os.popen`) fail the test suite immediately.
   - Hardcoded URL hosts inside runtime code are restricted to an explicit provider allowlist (user-configured LLM/ASR APIs and `127.0.0.1` / `localhost`).

2. **Non-Keylogger Global Hotkey Design (`src/voice_typist/win_hotkey.py`)**
   - Uses Win32 `WH_KEYBOARD_LL` via `ctypes` solely to detect the configured trigger hotkey and `Esc`.
   - Never logs, stores, or transmits unrelated keystrokes (verified by `test_hotkey_module_does_not_log_keystrokes`).

3. **Pure ONNX Offline ASR (No Pickle Execution Risk)**
   - Local recognition loads only `model.int8.onnx` and `tokens.txt` through `sherpa-onnx`.
   - Audio stays in RAM during capture and transcription; no raw audio files are written or uploaded when using local ASR.

4. **Fail-Closed Windows DPAPI Credential Isolation (`src/voice_typist/config.py`)**
   - Optional LLM/Cloud-ASR API keys are encrypted with Windows DPAPI (`CryptProtectData`, `CurrentUser` scope) and stored outside the application directory under `%LOCALAPPDATA%\VoiceTypistUserSecrets\secrets.json`.
   - If DPAPI encryption fails, `protect_secret()` fails closed (raises `RuntimeError`) and never falls back to plaintext/base64 storage.
   - `data/config.json` never stores plaintext or encrypted API keys (verified by `tests/test_dpapi_config.py`).

5. **Loopback-Only Local Offline ASR Bridge (`src/voice_typist/local_asr_server.py`)**
   - The optional local HTTP bridge binds strictly to `127.0.0.1` and exposes **only** `/health` and `/transcribe` for offline SenseVoice ASR.
   - It never reads, exposes, or proxies LLM API keys or DPAPI secrets, and blocks cross-origin browser requests by default unless explicitly allowlisted via `QIANMIAN_VOICE_ALLOWED_ORIGINS`.

6. **Safe Model Downloader (`scripts/download_model.py`)**
   - Rejects non-`http(s)` URLs, blocks tar symlinks/hardlinks/special files/path traversal (CVE-2007-4559), and verifies official SHA-256 digests for `model.int8.onnx` and `tokens.txt`.

## Reporting a Vulnerability

If you discover a security issue (for example, an unintended outbound request, credential leak, clipboard race, or privilege escalation vector):

- **Do not** disclose exploit details in a public issue before a fix is ready.
- Open a private security advisory via **GitHub Security Advisories** on `qianmianlife/qianmian-voice` (Repository → **Security** → **Report a vulnerability**).
- Include reproduction steps, affected file/line, and Windows/Python version. We aim to acknowledge reports within 48 hours and ship a verified fix with a regression test.

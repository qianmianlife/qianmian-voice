"""Tests for Windows DPAPI secret protection, config persistence, and history."""

import ctypes
import json
import pytest

from voice_typist.config import (
    AppConfig,
    HistoryEntry,
    append_history,
    load_config,
    load_history,
    protect_secret,
    save_config,
    unprotect_secret,
)


def test_dpapi_roundtrip_and_zero_key_in_app_config(tmp_path):
    secret = "sk-super-secret-voice-typist-key-12345"
    protected = protect_secret(secret)
    assert protected.startswith("dpapi:")
    assert secret not in protected
    assert unprotect_secret(protected) == secret

    app_dir = tmp_path / "shareable_app" / "data"
    cfg_path = app_dir / "config.json"
    vault_path = tmp_path / "windows_localappdata" / "secrets.json"

    cfg = AppConfig(
        hotkey="both_alt",
        llm_api_key=secret,
        llm_provider="gemini",
        llm_base_url="https://generativelanguage.googleapis.com/v1beta",
        llm_model="gemini-2.5-flash",
    )
    save_config(cfg, cfg_path, secrets_path=vault_path)

    # Shareable app config.json MUST contain ZERO keys (not even encrypted!) and neutral provider
    raw_json = cfg_path.read_text(encoding="utf-8")
    assert secret not in raw_json
    assert "dpapi:" not in raw_json
    parsed = json.loads(raw_json)
    assert "llm_api_key" not in parsed
    assert "llm_api_key_encrypted" not in parsed
    assert "asr_api_key" not in parsed
    assert "asr_api_key_encrypted" not in parsed
    assert parsed["llm_provider"] == "deepseek"

    # Per-Windows-account vault outside the app directory stores DPAPI ciphertext + personal model
    vault_raw = vault_path.read_text(encoding="utf-8")
    assert secret not in vault_raw
    vault_parsed = json.loads(vault_raw)
    assert vault_parsed["llm_api_key_encrypted"].startswith("dpapi:")
    assert vault_parsed["llm_provider"] == "gemini"
    assert vault_parsed["llm_model"] == "gemini-2.5-flash"

    # On the owner's account (vault present): seamlessly restores personal Gemini config + decrypted key
    loaded_owner = load_config(cfg_path, secrets_path=vault_path)
    assert loaded_owner.llm_api_key == secret
    assert loaded_owner.llm_provider == "gemini"
    assert loaded_owner.llm_model == "gemini-2.5-flash"
    assert loaded_owner.hotkey == "both_alt"

    # When copied to another person's PC (no vault): ZERO key & clean neutral defaults
    other_pc_vault = tmp_path / "other_pc_localappdata" / "secrets.json"
    loaded_friend = load_config(cfg_path, secrets_path=other_pc_vault)
    assert loaded_friend.llm_api_key == ""
    assert loaded_friend.llm_provider == "deepseek"
    assert loaded_friend.is_llm_ready() is False


def test_history_append_and_cap(tmp_path):
    h_path = tmp_path / "history.json"
    for i in range(5):
        append_history(
            HistoryEntry(
                timestamp=f"2026-11-23 00:00:0{i}",
                raw_text=f"raw-{i}",
                final_text=f"final-{i}",
                asr_ms=250,
                llm_ms=0,
                used_llm=False,
            ),
            max_items=3,
            history_path=h_path,
        )
    entries = load_history(h_path)
    assert len(entries) == 3
    assert entries[0].final_text == "final-4"
    assert entries[2].final_text == "final-2"


def test_load_config_missing_file_preserves_existing_vault(tmp_path):
    secret = "sk-keep-my-existing-vault-secret"
    cfg_path = tmp_path / "fresh_clone" / "data" / "config.json"
    vault_path = tmp_path / "windows_localappdata" / "secrets.json"

    save_config(
        AppConfig(llm_api_key=secret, llm_provider="openai", llm_model="gpt-4o-mini"),
        cfg_path,
        secrets_path=vault_path,
    )
    cfg_path.unlink()  # Simulate deleting config.json or cloning a fresh directory

    reloaded = load_config(cfg_path, secrets_path=vault_path)
    assert cfg_path.is_file()
    assert reloaded.llm_api_key == secret
    assert reloaded.llm_provider == "openai"
    assert reloaded.llm_model == "gpt-4o-mini"


def test_protect_secret_fails_closed_when_dpapi_errors(monkeypatch):
    class _BrokenCrypt32:
        def CryptProtectData(self, *args, **kwargs):
            return 0

    monkeypatch.setattr(ctypes.windll, "crypt32", _BrokenCrypt32(), raising=False)
    with pytest.raises(RuntimeError, match="DPAPI"):
        protect_secret("sk-must-never-fallback-to-base64")

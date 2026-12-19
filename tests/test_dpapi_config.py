"""Tests for Windows DPAPI secret protection, config persistence, and history."""

import ctypes
import json
import pytest

from voice_typist.app import should_polish_transcript
from voice_typist.config import (
    AppConfig,
    HistoryEntry,
    append_history,
    append_hotword_alias,
    clear_ai_corrections,
    clear_learned_terms,
    extract_corrected_terms,
    extract_correction_pairs,
    get_ai_learned_llm_terms,
    get_learned_llm_terms,
    get_pending_ai_hotword_candidates,
    get_system_hardware_summary,
    load_config,
    load_history,
    protect_secret,
    record_ai_correction,
    record_manual_correction,
    resolve_ai_hotword_candidate,
    save_config,
    unprotect_secret,
    update_history_final_text,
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


def test_update_history_final_text(tmp_path):
    path = tmp_path / "history.json"
    entry = HistoryEntry("now", "raw", "old", 20, 0, False)
    append_history(entry, history_path=path)
    assert update_history_final_text(0, "new", history_path=path)
    assert not path.with_suffix(".json.tmp").exists()
    for index in (-1, 1):
        assert not update_history_final_text(index, "invalid", history_path=path)
    assert load_history(path) == [HistoryEntry("now", "raw", "new", 20, 0, False)]


def test_extract_corrected_terms():
    assert extract_corrected_terms("保证不了一次性", "保证不了一致性") == ["一致性"]
    assert extract_corrected_terms("不够丰富，风境", "不够丰富，分镜") == ["分镜"]
    assert extract_corrected_terms("用CODX", "用Codex") == ["Codex"]
    assert extract_corrected_terms("第1", "第2") == []
    assert extract_corrected_terms("相同", "相同") == []


def test_learned_terms(tmp_path):
    path = tmp_path / "counts.json"
    for term in ("Codex", "分镜"):
        assert record_manual_correction("", term, path=path) == ([(term, 1)], [])
        assert term not in get_learned_llm_terms(path=path)
        assert record_manual_correction("", term, path=path) == ([(term, 2)], [term])
    assert record_manual_correction("", "分镜", path=path) == ([("分镜", 3)], [])
    assert get_learned_llm_terms(path=path) == ["分镜", "Codex"]
    clear_learned_terms(path=path)
    assert not path.exists()
    assert get_learned_llm_terms(path=path) == []


def test_should_polish_transcript():
    assert not should_polish_transcript("<|zh|>好的。", llm_ready=True, min_chars=6)
    assert not should_polish_transcript("<|zh|>好的，AB12。", llm_ready=True, min_chars=6)
    assert should_polish_transcript("好的，AB123。", llm_ready=True, min_chars=6)
    assert should_polish_transcript("好", llm_ready=True, min_chars=0)
    assert not should_polish_transcript("好的，AB123。", llm_ready=False, min_chars=0)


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


def test_ai_dual_pool_corrections_and_alias_merge(tmp_path):
    assert extract_correction_pairs("用CODX写代码", "用Codex写代码") == [("CODX", "Codex")]
    assert extract_correction_pairs("保证不了一次性", "保证不了一致性") == [("一次性", "一致性")]
    assert extract_correction_pairs("不够丰富，风境", "不够丰富，分镜") == [("风境", "分镜")]
    assert extract_correction_pairs("那个今天开会", "今天开会。") == []
    assert extract_correction_pairs("今天天气不错我们去公园散步吧", "明天要下雨还是在家加班写代码") == []

    ai_path = tmp_path / "ai_pairs.json"
    record_ai_correction("用CODX", "用Codex", path=ai_path)
    assert get_ai_learned_llm_terms(path=ai_path) == []
    record_ai_correction("用CODX", "用Codex", path=ai_path)
    assert get_ai_learned_llm_terms(path=ai_path) == ["Codex"]
    assert get_pending_ai_hotword_candidates(path=ai_path) == []
    record_ai_correction("用CODX", "用Codex", path=ai_path)
    assert get_pending_ai_hotword_candidates(path=ai_path) == [("CODX", "Codex", 3)]
    assert get_pending_ai_hotword_candidates(path=ai_path, existing_hotwords="Codex | CODX ~~~ 别改") == []

    resolve_ai_hotword_candidate("CODX", "Codex", path=ai_path)
    assert record_ai_correction("用CODX", "用Codex", path=ai_path) == []
    assert get_pending_ai_hotword_candidates(path=ai_path) == []
    clear_ai_corrections(path=ai_path)
    assert not ai_path.exists()

    merged = append_hotword_alias("Codex | 扣得 ~~~ 别改\n", "Codex", "CODX")
    assert merged == "Codex | 扣得 | CODX ~~~ 别改\n"
    assert append_hotword_alias(merged, "Codex", "codex") == merged
    assert append_hotword_alias("分镜", "GitHub", "吉哈布") == "分镜\nGitHub | 吉哈布\n"
    assert append_hotword_alias("", "Codex", "codex") == "Codex\n"


def test_get_system_hardware_summary():
    import sys

    ram_gb, free_gb = get_system_hardware_summary()
    assert isinstance(ram_gb, float) and isinstance(free_gb, float)
    assert ram_gb >= 0 and free_gb >= 0
    if sys.platform == "win32":
        assert ram_gb > 0


def test_backup_llm_dpapi_roundtrip_and_clear(tmp_path):
    primary_key = "sk-primary-secret-0001"
    backup_key = "AIzaSy-backup-secret-0002"
    cfg_path = tmp_path / "data" / "config.json"
    vault_path = tmp_path / "vault" / "secrets.json"

    cfg = AppConfig(
        llm_enabled=True,
        llm_provider="siliconflow",
        llm_base_url="https://api.siliconflow.cn/v1",
        llm_model="Qwen/Qwen2.5-7B-Instruct",
        llm_api_key=primary_key,
        llm_backup_provider="gemini",
        llm_backup_base_url="https://generativelanguage.googleapis.com/v1beta",
        llm_backup_model="gemini-3.5-flash-lite",
        llm_backup_api_key=backup_key,
    )
    save_config(cfg, cfg_path, secrets_path=vault_path)
    raw_cfg = cfg_path.read_text(encoding="utf-8")
    assert backup_key not in raw_cfg
    assert "dpapi:" not in raw_cfg
    parsed = json.loads(raw_cfg)
    assert parsed["llm_backup_provider"] == ""
    assert "llm_backup_api_key" not in parsed

    loaded = load_config(cfg_path, secrets_path=vault_path)
    assert loaded.llm_backup_api_key == backup_key
    bak = loaded.backup_llm_config()
    assert bak is not None and bak.llm_provider == "gemini" and bak.llm_model == "gemini-3.5-flash-lite"

    # Without secrets (e.g. shared folder): backup slot is empty and inactive
    assert load_config(cfg_path, secrets_path=tmp_path / "none.json").backup_llm_config() is None

    # Disabling backup clears it from vault while keeping primary intact
    loaded.llm_backup_provider = ""
    loaded.llm_backup_api_key = ""
    save_config(loaded, cfg_path, secrets_path=vault_path)
    reloaded = load_config(cfg_path, secrets_path=vault_path)
    assert reloaded.llm_api_key == primary_key
    assert reloaded.backup_llm_config() is None

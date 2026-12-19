"""Automated zero-backdoor AST security audit + PySide6 offscreen UI smoke test."""

import ast
import importlib.util
import io
import os
from pathlib import Path
import re
import tarfile
from types import SimpleNamespace
import pytest

SRC_ROOT = Path(__file__).resolve().parents[1] / "src" / "voice_typist"

FORBIDDEN_IMPORTS = {
    "subprocess",
    "pickle",
    "marshal",
    "winreg",
    "requests",
    "socket",
    "sentry_sdk",
    "posthog",
    "urllib.request",
}

FORBIDDEN_CALLS = {
    "eval",
    "exec",
    "__import__",
    "os.system",
    "os.popen",
}

ALLOWED_URL_HOSTS = {
    "api.deepseek.com",
    "api.siliconflow.cn",
    "dashscope.aliyuncs.com",
    "generativelanguage.googleapis.com",
    "aiplatform.googleapis.com",
    "api.openai.com",
    "api.groq.com",
    "ollama.com",
    "127.0.0.1:11434",
    "127.0.0.1",
    "localhost",
}


def _docstring_node_ids(tree: ast.AST) -> set[int]:
    ids: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            if (
                node.body
                and isinstance(node.body[0], ast.Expr)
                and isinstance(node.body[0].value, ast.Constant)
                and isinstance(node.body[0].value.value, str)
            ):
                ids.add(id(node.body[0].value))
    return ids


def test_zero_backdoor_ast_security_audit():
    py_files = list(SRC_ROOT.rglob("*.py"))
    assert len(py_files) >= 12

    url_re = re.compile(r"https?://([A-Za-z0-9.\-:]+)")
    violations: list[str] = []

    for path in py_files:
        rel = str(path.relative_to(SRC_ROOT))
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=rel)
        doc_ids = _docstring_node_ids(tree)

        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root_mod = alias.name.split(".", 1)[0]
                    if alias.name in FORBIDDEN_IMPORTS or root_mod in FORBIDDEN_IMPORTS:
                        violations.append(f"{rel}:{node.lineno}: forbidden import {alias.name}")
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                root_mod = mod.split(".", 1)[0]
                if mod in FORBIDDEN_IMPORTS or root_mod in FORBIDDEN_IMPORTS:
                    violations.append(f"{rel}:{node.lineno}: forbidden import-from {mod}")
            elif isinstance(node, ast.Call):
                if isinstance(node.func, ast.Name) and node.func.id in FORBIDDEN_CALLS:
                    violations.append(f"{rel}:{node.lineno}: forbidden call {node.func.id}()")
                elif isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name):
                    dotted = f"{node.func.value.id}.{node.func.attr}"
                    if dotted in FORBIDDEN_CALLS:
                        violations.append(f"{rel}:{node.lineno}: forbidden call {dotted}()")
            elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in doc_ids:
                for m in url_re.finditer(node.value):
                    host = m.group(1).lower()
                    if host not in ALLOWED_URL_HOSTS:
                        violations.append(f"{rel}:{node.lineno}: unexpected URL host {host}")

    assert violations == [], "AST security audit violations:\n" + "\n".join(violations)


def test_hotkey_module_does_not_log_keystrokes():
    hk_text = (SRC_ROOT / "win_hotkey.py").read_text(encoding="utf-8")
    assert "logger.info" not in hk_text
    assert "logger.debug" not in hk_text
    assert "vkCode" in hk_text


def test_pyside6_ui_offscreen_smoke():
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtWidgets import QApplication
    from voice_typist.config import AppConfig
    from voice_typist.ui.floating_pill import FloatingPillWidget
    from voice_typist.ui.settings_dialog import QuickHotwordDialog, SettingsDialog
    from voice_typist.ui.tray_icon import build_tray_icon

    app = QApplication.instance() or QApplication([])
    pill = FloatingPillWidget()
    pill.show_state("recording", "测试聆听中")
    pill.show_state("command_recording", "指令改写（已选 18 字）")
    pill.set_audio_level(0.6)
    pill.hide_pill()

    icon = build_tray_icon("command")
    assert not icon.isNull()

    dlg = SettingsDialog(
        AppConfig(),
        on_save=lambda *args: None,
        is_autostart_fn=lambda: False,
    )
    assert dlg.tabs.count() == 5
    dlg._on_ollama_detected("not_running", [])
    assert not dlg.ollama_help_widget.isHidden()
    assert dlg.ollama_copy_cmd_btn.isHidden()
    dlg._on_ollama_detected("no_models", [])
    assert not dlg.ollama_copy_cmd_btn.isHidden()
    assert dlg.backup_api_box.isHidden()
    dlg.chk_backup_llm.setChecked(True)
    assert not dlg.backup_api_box.isHidden()
    dlg.apply_btn.click()
    assert "已保存并立即生效" in dlg.status_hint.text()
    idx_before = dlg.provider_combo.currentIndex()
    val_before = dlg.llm_min_chars_spin.value()
    wheel = QWheelEvent(
        QPointF(4, 4), QPointF(4, 4), QPoint(0, 0), QPoint(0, 120),
        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False,
    )
    QApplication.sendEvent(dlg.provider_combo, wheel)
    assert not wheel.isAccepted()
    QApplication.sendEvent(dlg.llm_min_chars_spin, wheel)
    assert dlg.provider_combo.currentIndex() == idx_before
    assert dlg.llm_min_chars_spin.value() == val_before
    dlg.close()

    qhw = QuickHotwordDialog()
    qhw.correct_edit.setText("GitHub")
    qhw.wrong_edit.setText("电话不 | 吉哈布")
    assert qhw.build_hotword_line() == "GitHub | 电话不 | 吉哈布"
    qhw.close()
    pill._fade_anim.stop()
    pill._anim_timer.stop()
    pill.close()
    dlg.deleteLater()
    qhw.deleteLater()
    pill.deleteLater()
    app.processEvents()
    assert app is not None


def test_local_asr_bridge_has_no_llm_proxy_and_blocks_unauthorized_origin():
    from voice_typist.local_asr_server import (
        LocalAsrBridgeService,
        _is_trusted_loopback_request,
        _parse_allowed_loopback_origins,
    )

    bridge_src = (SRC_ROOT / "local_asr_server.py").read_text(encoding="utf-8")
    assert "/personal-llm" not in bridge_src
    assert "personal_llm" not in bridge_src
    assert not hasattr(LocalAsrBridgeService, "personal_llm_complete")

    # Non-browser loopback call (no Origin) allowed
    req_local = SimpleNamespace(client_address=("127.0.0.1", 50000), headers={"Host": "127.0.0.1:18765"})
    assert _is_trusted_loopback_request(req_local, allowed_origins=set()) is True

    # Any browser Origin is denied by default unless explicitly allowlisted
    req_unlisted = SimpleNamespace(
        client_address=("127.0.0.1", 50001),
        headers={"Host": "127.0.0.1:18765", "Origin": "http://localhost:5173"},
    )
    assert _is_trusted_loopback_request(req_unlisted, allowed_origins=set()) is False

    # External host / DNS rebinding / remote Origin always denied
    req_evil = SimpleNamespace(
        client_address=("127.0.0.1", 50002),
        headers={"Host": "evil.example", "Origin": "https://evil.example"},
    )
    assert _is_trusted_loopback_request(req_evil, allowed_origins={"http://localhost:8080"}) is False

    # Explicitly allowlisted loopback Origin passes
    allow = _parse_allowed_loopback_origins("http://localhost:8080, https://evil.com:443")
    assert allow == {"http://localhost:8080"}
    req_ok = SimpleNamespace(
        client_address=("127.0.0.1", 50003),
        headers={"Host": "127.0.0.1:18765", "Origin": "http://localhost:8080"},
    )
    assert _is_trusted_loopback_request(req_ok, allowed_origins=allow) is True


def test_download_model_blocks_symlink_hardlink_traversal_and_bad_sha256(tmp_path):
    script_path = Path(__file__).resolve().parents[1] / "scripts" / "download_model.py"
    spec = importlib.util.spec_from_file_location("download_model_mod", script_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    # Reject non-http(s) URL schemes
    for bad_url in ("file:///etc/passwd", "ftp://example.com/a.tar.bz2", ""):
        with pytest.raises(ValueError):
            mod.validate_download_url(bad_url)

    # 1) Block symlink traversal (CVE-2007-4559)
    sym_tar = tmp_path / "symlink_attack.tar.bz2"
    with tarfile.open(sym_tar, "w:bz2") as tf:
        link = tarfile.TarInfo("escape_link")
        link.type = tarfile.SYMTYPE
        link.linkname = str(tmp_path)
        tf.addfile(link)
    with pytest.raises(RuntimeError, match="non-regular"):
        mod._safe_extract_tar(sym_tar, tmp_path / "out_sym")

    # 2) Block hardlink entry
    hard_tar = tmp_path / "hardlink_attack.tar.bz2"
    with tarfile.open(hard_tar, "w:bz2") as tf:
        hl = tarfile.TarInfo("hard_escape")
        hl.type = tarfile.LNKTYPE
        hl.linkname = "target.txt"
        tf.addfile(hl)
    with pytest.raises(RuntimeError, match="non-regular"):
        mod._safe_extract_tar(hard_tar, tmp_path / "out_hard")

    # 3) Block dot-dot traversal
    dot_tar = tmp_path / "dotdot_attack.tar.bz2"
    with tarfile.open(dot_tar, "w:bz2") as tf:
        info = tarfile.TarInfo("../pwned.txt")
        data = b"bad"
        info.size = len(data)
        tf.addfile(info, io.BytesIO(data))
    with pytest.raises(RuntimeError, match="unsafe archive path"):
        mod._safe_extract_tar(dot_tar, tmp_path / "out_dot")

    # 4) Reject tampered model checksum
    fake_dir = tmp_path / "fake_model"
    fake_dir.mkdir()
    (fake_dir / "model.int8.onnx").write_bytes(b"tampered")
    (fake_dir / "tokens.txt").write_bytes(b"tampered")
    errs = mod.verify_model_checksums(fake_dir)
    assert len(errs) == 2
    assert all("SHA-256 mismatch" in e for e in errs)


def test_autostart_vbs_supports_unicode_chinese_paths(tmp_path, monkeypatch):
    from voice_typist import app as app_mod

    cn_root = tmp_path / "中文目录测试" / "千面声匣"
    cn_root.mkdir(parents=True)
    startup_vbs = tmp_path / "Startup" / "VoiceTypist_AutoStart.vbs"

    monkeypatch.setattr(app_mod, "PROJECT_ROOT", cn_root)
    monkeypatch.setattr(app_mod, "_startup_vbs_path", lambda: startup_vbs)

    assert app_mod.set_autostart_enabled(True) is True
    assert startup_vbs.is_file()
    content = startup_vbs.read_text(encoding="utf-16")
    assert "中文目录测试" in content
    assert "PYTHONPATH" in content
    assert app_mod.set_autostart_enabled(False) is True
    assert not startup_vbs.exists()


def test_local_asr_bridge_never_reads_dpapi_secrets_and_handles_cors(monkeypatch):
    from http.server import ThreadingHTTPServer
    import threading
    import httpx
    from voice_typist import config as cfg_mod
    from voice_typist.local_asr_server import LocalAsrBridgeService, make_handler

    def _forbid(*args, **kwargs):
        raise AssertionError("LocalAsrBridgeService must NEVER read or decrypt DPAPI secrets")

    monkeypatch.setattr(cfg_mod, "unprotect_secret", _forbid)
    monkeypatch.setattr(cfg_mod, "_read_user_secrets", _forbid)

    svc = LocalAsrBridgeService()
    server = ThreadingHTTPServer(
        ("127.0.0.1", 0),
        make_handler(svc, allowed_origins={"http://localhost:8080"}),
    )
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{port}"
        with httpx.Client(timeout=5.0) as client:
            # Allowlisted loopback Origin: OPTIONS preflight succeeds with CORS headers
            r_opt_ok = client.options(
                f"{base}/transcribe",
                headers={"Origin": "http://localhost:8080"},
            )
            assert r_opt_ok.status_code == 204
            assert r_opt_ok.headers.get("access-control-allow-origin") == "http://localhost:8080"
            assert "POST" in r_opt_ok.headers.get("access-control-allow-methods", "")

            # Unlisted Origin: OPTIONS and GET both rejected with 403
            r_opt_bad = client.options(
                f"{base}/transcribe",
                headers={"Origin": "http://localhost:5173"},
            )
            assert r_opt_bad.status_code == 403

            r_get_ok = client.get(
                f"{base}/health",
                headers={"Origin": "http://localhost:8080"},
            )
            assert r_get_ok.status_code == 200
            assert r_get_ok.headers.get("access-control-allow-origin") == "http://localhost:8080"
            body = r_get_ok.json()
            assert body["ok"] is True
            assert "personal_llm_ready" not in body

            # Removed LLM proxy route returns 404
            r_removed = client.post(f"{base}/personal-llm", json={"messages": []})
            assert r_removed.status_code == 404
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2.0)

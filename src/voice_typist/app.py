"""Single-process desktop orchestrator for QianmianVoice (千面声匣)."""

from __future__ import annotations

import ctypes
import logging
import os
from pathlib import Path
import re
import sys
import threading
import time

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QMessageBox

from . import __version__
from .asr_engine import CloudAsrEngine, LocalSenseVoiceEngine
from .audio_capture import AudioRecorder, play_chime
from .config import (
    APP_NAME,
    AppConfig,
    DATA_DIR,
    HOT_RULES_FILE,
    HOTWORDS_FILE,
    HistoryEntry,
    PROJECT_ROOT,
    append_history,
    ensure_data_files,
    get_ai_learned_llm_terms,
    get_learned_llm_terms,
    load_config,
    load_history,
    now_iso_local,
    record_ai_correction,
    save_config,
)
from .llm_polisher import LlmPolisher
from .text_pipeline import (
    ChineseTextPipeline,
    apply_trailing_period_policy,
    clean_oral_fillers_offline,
)
from .ui.floating_pill import FloatingPillWidget
from .ui.settings_dialog import QuickHotwordDialog, SettingsDialog
from .ui.tray_icon import VoiceTrayController
from .win_hotkey import GlobalHotkeyListener
from .win_injector import (
    capture_selected_text,
    detect_foreground_app_category,
    get_clipboard_text,
    get_foreground_window,
    paste_text_to_focused_input,
    restore_focus_if_self_owned,
)

logger = logging.getLogger("voice_typist.app")

_STARTUP_VBS_NAME = "VoiceTypist_AutoStart.vbs"


def should_polish_transcript(raw_text: str, *, llm_ready: bool, min_chars: int) -> bool:
    if not llm_ready:
        return False
    if min_chars <= 0:
        return True
    cleaned = ChineseTextPipeline.strip_sensevoice_tags(raw_text)
    return len(re.findall(r"[\u4e00-\u9fffA-Za-z0-9]", cleaned)) > min_chars


def _startup_vbs_path() -> Path:
    appdata = os.environ.get("APPDATA", "")
    return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" / _STARTUP_VBS_NAME


def is_autostart_enabled() -> bool:
    try:
        return _startup_vbs_path().is_file()
    except Exception:
        return False


def _resolve_pythonw() -> Path:
    """Resolve the active pythonw.exe across .venv, conda, uv, or system Python installs."""
    exe = Path(sys.executable)
    sibling = exe.with_name("pythonw.exe")
    if sibling.is_file():
        return sibling
    venv_pyw = PROJECT_ROOT / ".venv" / "Scripts" / "pythonw.exe"
    if venv_pyw.is_file():
        return venv_pyw
    return exe


def set_autostart_enabled(enabled: bool) -> bool:
    """Create or remove a clean zero-console Startup .vbs launcher (no registry edits)."""
    target = _startup_vbs_path()
    try:
        if not enabled:
            target.unlink(missing_ok=True)
            return True
        target.parent.mkdir(parents=True, exist_ok=True)
        pythonw = _resolve_pythonw()
        src_dir = PROJECT_ROOT / "src"
        vbs = (
            'Set WshShell = CreateObject("WScript.Shell")\n'
            f'WshShell.CurrentDirectory = "{PROJECT_ROOT}"\n'
            'Set env = WshShell.Environment("Process")\n'
            f'env("PYTHONPATH") = "{src_dir}"\n'
            f'WshShell.Run """{pythonw}"" -m voice_typist", 0, False\n'
        )
        # Windows wscript.exe natively reads UTF-16 (with BOM), supporting Unicode/Chinese paths safely
        target.write_text(vbs, encoding="utf-16")
        return True
    except Exception as exc:
        logger.warning("Failed updating startup item: %s", exc)
        return False


class _UiBridge(QObject):
    """Thread-safe Qt signal bridge from background audio/hotkey/ASR threads to UI thread."""

    hotkey_action = Signal(str)
    audio_level = Signal(float)
    pill_state = Signal(str, str, str, int)
    tray_state = Signal(str)
    model_ready = Signal(bool, str)


class VoiceTypistApp:
    """Main desktop controller wiring hotkey -> RAM audio -> SenseVoice -> Chinese Core -> LLM -> Paste."""

    def __init__(self, qt_app: QApplication) -> None:
        self.qt_app = qt_app
        ensure_data_files(DATA_DIR)
        self.cfg = load_config()
        self._single_instance_mutex = None

        self._bridge = _UiBridge()
        self._bridge.hotkey_action.connect(self._handle_hotkey_action_on_ui)
        self._bridge.audio_level.connect(self._on_audio_level_ui)
        self._bridge.pill_state.connect(self._on_pill_state_ui)
        self._bridge.tray_state.connect(self._on_tray_state_ui)
        self._bridge.model_ready.connect(self._on_model_ready_ui)

        self._state_lock = threading.Lock()
        self._busy_processing = False
        self._starting_command = False
        self._last_busy_hint_at = 0.0
        self._session_mode = "dictate"  # dictate | command
        self._captured_selection = ""
        self._active_app_category: str | None = None
        self._target_hwnd: int = 0
        self._settings_dialog: SettingsDialog | None = None
        self._last_final_text: str = ""
        existing_hist = load_history()
        if existing_hist:
            self._last_final_text = existing_hist[0].final_text

        # Core engines
        self.asr = LocalSenseVoiceEngine(
            self.cfg.model_dir,
            language=self.cfg.asr_language,
            num_threads=self.cfg.asr_num_threads,
        )
        self.cloud_asr = CloudAsrEngine()
        self.text_pipeline = ChineseTextPipeline(
            hotword_threshold=self.cfg.hotword_threshold,
            similar_threshold=self.cfg.hotword_similar_threshold,
            convert_to_simplified=self.cfg.convert_to_simplified,
            enable_chinese_itn=self.cfg.enable_chinese_itn,
            enable_zh_en_spacing=self.cfg.enable_zh_en_spacing,
            enable_phoneme_hotwords=self.cfg.enable_phoneme_hotwords,
            enable_local_filler_cleanup=self.cfg.enable_local_filler_cleanup,
            strip_trailing_period=self.cfg.strip_trailing_period,
        )
        self._reload_hotwords_from_disk()
        self.polisher = LlmPolisher()
        self.recorder = AudioRecorder(
            device_index=self.cfg.audio_device_index,
            on_level=self._bridge.audio_level.emit,
            on_max_duration=lambda: self._bridge.hotkey_action.emit("stop"),
            max_duration_sec=self.cfg.max_recording_sec,
        )

        # UI
        self.pill = FloatingPillWidget()
        self.pill.finish_clicked.connect(lambda: self._handle_hotkey_action_on_ui("stop"))
        self.pill.cancel_clicked.connect(lambda: self._handle_hotkey_action_on_ui("cancel"))

        self.tray = VoiceTrayController(
            self.cfg,
            on_toggle_record=lambda: self._handle_hotkey_action_on_ui("toggle"),
            on_copy_last=self._copy_last_result,
            on_quick_add_hotword=self._quick_add_hotword,
            on_open_settings=self.open_settings,
            on_toggle_llm=self._quick_toggle_llm,
            on_select_style=self._quick_select_style,
            on_toggle_autostart=self._quick_toggle_autostart,
            on_restart=self.restart,
            on_quit=self.shutdown,
            is_autostart_fn=is_autostart_enabled,
        )
        self.tray.sync_config(self.cfg, is_autostart_enabled())

        # Global Win32 hotkey listener
        self.hotkey_listener = GlobalHotkeyListener(
            hotkey_spec=self.cfg.hotkey,
            trigger_mode=self.cfg.trigger_mode,
            command_hotkey_spec=(
                self.cfg.command_hotkey if self.cfg.command_mode_enabled else None
            ),
            on_action=self._bridge.hotkey_action.emit,
        )
        self.hotkey_listener.start()
        logger.info(
            "QianmianVoice v%s UI started: tray_visible=%s, hook_handle=%s, hotkey=%s, cmd_hotkey=%s",
            __version__,
            self.tray.tray.isVisible(),
            bool(self.hotkey_listener._hook_handle),
            self.cfg.hotkey,
            self.cfg.command_hotkey if self.cfg.command_mode_enabled else "disabled",
        )

        self._start_model_warmup()

    def _reload_hotwords_from_disk(self) -> None:
        hw_text = HOTWORDS_FILE.read_text(encoding="utf-8") if HOTWORDS_FILE.exists() else ""
        rules_text = HOT_RULES_FILE.read_text(encoding="utf-8") if HOT_RULES_FILE.exists() else ""
        self.text_pipeline.update_hotwords(hw_text)
        self.text_pipeline.update_rules(rules_text)

    def _start_model_warmup(self) -> None:
        self._emit_pill("loading", "千面声匣 · 正在预热本地中文语音模型...", "", 0)

        def _worker() -> None:
            try:
                self.asr.load()
                self._bridge.model_ready.emit(True, "")
            except Exception as exc:
                logger.exception("Model warmup failed")
                self._bridge.model_ready.emit(False, str(exc))

        threading.Thread(target=_worker, daemon=True, name="asr-warmup").start()

    def _on_model_ready_ui(self, ok: bool, err: str) -> None:
        if ok:
            if self.cfg.is_llm_ready():
                mode = "AI 整理就绪"
            elif self.cfg.has_llm_credentials():
                mode = "0.15s 极速直出 · AI 指令就绪"
            else:
                mode = "本地免费模式"
            hk_hint = "左右 Alt" if self.cfg.hotkey == "both_alt" else self.cfg.hotkey
            self._emit_pill("done", f"千面声匣已就绪 · 按 {hk_hint} 开始说话", mode, 2600)
            self.tray.notify(APP_NAME, f"已就绪（{mode}），按 {hk_hint} 开始/结束语音输入")
        else:
            self._emit_pill(
                "error",
                f"本地模型未就绪：{err}（请先运行 python scripts/download_model.py）",
                "",
                6000,
            )

    def _emit_pill(self, state: str, label: str, sublabel: str = "", auto_hide_ms: int = 0) -> None:
        self._bridge.pill_state.emit(state, label, sublabel, auto_hide_ms)

    def _on_pill_state_ui(self, state: str, label: str, sublabel: str, auto_hide_ms: int) -> None:
        if not self.cfg.floating_pill_enabled and state != "error":
            return
        if state == "idle":
            self.pill.hide_pill()
        else:
            self.pill.show_state(state, label, sublabel=sublabel, auto_hide_ms=auto_hide_ms)

    def _on_audio_level_ui(self, level: float) -> None:
        if self.pill.isVisible():
            self.pill.set_audio_level(level)

    def _on_tray_state_ui(self, state: str) -> None:
        self.tray.set_state(state)

    # ------------------------------------------------------------------
    # Hotkey state transitions
    # ------------------------------------------------------------------
    def _handle_hotkey_action_on_ui(self, action: str) -> None:
        if action == "cancel":
            if self.recorder.is_recording:
                self.recorder.cancel()
                self._session_mode = "dictate"
                self._captured_selection = ""
                self.hotkey_listener.sync_recording_state(False)
                self._bridge.tray_state.emit("idle")
                if self.cfg.play_sounds:
                    play_chime("cancel")
                self._emit_pill("notice", "已取消本次录音", "", 1100)
            return

        if action == "cmd_toggle":
            if self.recorder.is_recording:
                self._stop_and_process()
            else:
                self._start_command_recording()
            return

        if action == "toggle":
            if self.recorder.is_recording:
                self._stop_and_process()
            else:
                self._start_recording()
        elif action == "start":
            if not self.recorder.is_recording:
                self._start_recording()
        elif action == "stop":
            if self.recorder.is_recording:
                self._stop_and_process()

    def _notify_busy(self) -> None:
        now = time.monotonic()
        if now - self._last_busy_hint_at < 0.6:
            return
        self._last_busy_hint_at = now
        if self.cfg.play_sounds:
            play_chime("cancel")
        self._emit_pill("polishing", "上一句还在处理中，请稍候...", "", 1600)

    def _start_command_recording(self) -> None:
        if not self.cfg.command_mode_enabled:
            self.hotkey_listener.sync_recording_state(False)
            return
        with self._state_lock:
            busy = self._busy_processing or self._starting_command
            if not busy:
                self._starting_command = True
        if busy:
            self.hotkey_listener.sync_recording_state(False)
            self._notify_busy()
            return

        if not self.cfg.has_llm_credentials():
            with self._state_lock:
                self._starting_command = False
            self.hotkey_listener.sync_recording_state(False)
            if self.cfg.play_sounds:
                play_chime("error")
            self._emit_pill(
                "notice",
                "指令改写需先配置 AI 接口（双击托盘 → AI 口语整理）",
                "",
                2800,
            )
            return

        cfg_snapshot = self.cfg
        self._target_hwnd = get_foreground_window()

        def _capture_and_start() -> None:
            try:
                app_cat = detect_foreground_app_category() if cfg_snapshot.llm_app_context_hint else None
                selected = capture_selected_text()
                if not selected and not cfg_snapshot.command_allow_empty_generate:
                    self.hotkey_listener.sync_recording_state(False)
                    if cfg_snapshot.play_sounds:
                        play_chime("cancel")
                    self._emit_pill("notice", "请先用鼠标选中要改写的文字", "", 2000)
                    return

                self._active_app_category = app_cat
                self._captured_selection = selected
                self._session_mode = "command"
                self.recorder.start(device_index=cfg_snapshot.audio_device_index)
                self.hotkey_listener.sync_recording_state(True)
                self._bridge.tray_state.emit("command")
                if cfg_snapshot.play_sounds:
                    play_chime("start")
                if selected:
                    self._emit_pill(
                        "command_recording",
                        f"指令改写（已选 {len(selected)} 字）· 说完按 Alt 执行",
                        "",
                        0,
                    )
                else:
                    self._emit_pill(
                        "command_recording",
                        "AI 语音生成 · 说出需求，按 Alt 执行",
                        "",
                        0,
                    )
            except Exception as exc:
                logger.exception("Failed starting command rewrite recording")
                self._session_mode = "dictate"
                self._captured_selection = ""
                self.hotkey_listener.sync_recording_state(False)
                self._bridge.tray_state.emit("idle")
                if cfg_snapshot.play_sounds:
                    play_chime("error")
                self._emit_pill("error", f"指令模式启动失败：{exc}", "", 3000)
            finally:
                with self._state_lock:
                    self._starting_command = False

        threading.Thread(target=_capture_and_start, daemon=True, name="cmd-capture").start()

    def _start_recording(self) -> None:
        with self._state_lock:
            busy = self._busy_processing or self._starting_command
        if busy:
            self.hotkey_listener.sync_recording_state(False)
            self._notify_busy()
            return
        try:
            self._session_mode = "dictate"
            self._captured_selection = ""
            self._target_hwnd = get_foreground_window()
            self._active_app_category = (
                detect_foreground_app_category() if self.cfg.llm_app_context_hint else None
            )
            self.recorder.start(device_index=self.cfg.audio_device_index)
            self.hotkey_listener.sync_recording_state(True)
            self._bridge.tray_state.emit("recording")
            if self.cfg.play_sounds:
                play_chime("start")
            hk = {
                "right_alt": "右Alt",
                "left_alt": "左Alt",
                "capslock": "Caps",
            }.get(self.cfg.hotkey, "Alt" if "alt" in self.cfg.hotkey else self.cfg.hotkey.upper())
            hint = f"聆听中 · {hk}" if self.cfg.trigger_mode == "toggle" else "聆听中 · 松开上屏"
            self._emit_pill("recording", hint, "", 0)
        except Exception as exc:
            logger.exception("Failed starting microphone capture")
            self.hotkey_listener.sync_recording_state(False)
            self._bridge.tray_state.emit("idle")
            if self.cfg.play_sounds:
                play_chime("error")
            self._emit_pill("error", f"麦克风启动失败：{exc}", "", 3200)

    def _stop_and_process(self) -> None:
        with self._state_lock:
            if self._busy_processing:
                return
            self._busy_processing = True

        self.hotkey_listener.sync_recording_state(False)
        if self.cfg.play_sounds:
            play_chime("stop")

        self._bridge.tray_state.emit("processing")
        asr_pill_label = (
            f"识别中（{self.cfg.asr_provider}）..."
            if self.cfg.is_cloud_asr_ready()
            else "本地识别中..."
        )
        self._emit_pill("transcribing", asr_pill_label, "", 0)

        app_category = self._active_app_category
        target_hwnd = self._target_hwnd
        self._target_hwnd = 0
        session_mode = self._session_mode
        captured_selection = self._captured_selection
        self._session_mode = "dictate"
        self._captured_selection = ""
        cfg_snapshot = self.cfg

        def _pipeline_worker() -> None:
            try:
                audio = self.recorder.stop(tail_pad_ms=cfg_snapshot.tail_pad_ms)
                t_all = time.perf_counter()
                asr_res = None
                if cfg_snapshot.is_cloud_asr_ready():
                    asr_res = self.cloud_asr.transcribe(
                        audio,
                        cfg_snapshot,
                        hotword_terms=self.text_pipeline.get_all_hotword_terms(),
                    )
                if asr_res is None:
                    asr_res = self.asr.transcribe(audio)
                if not asr_res.text:
                    self._emit_pill("notice", "未检测到清晰语音", "", 1300)
                    return

                # ----------------------------------------------------------
                # Branch A: Selection Command Rewrite / Translation / Generate
                # ----------------------------------------------------------
                if session_mode == "command":
                    zh_inst = self.text_pipeline.process(asr_res.text, for_llm=True)
                    instruction = zh_inst.text
                    if not instruction:
                        self._emit_pill("notice", "未检测到有效语音指令", "", 1500)
                        return
                    action_lbl = "AI 改写/翻译中..." if captured_selection else "AI 语音生成中..."
                    self._emit_pill("polishing", action_lbl, f"{asr_res.elapsed_ms}ms", 0)
                    rw_res = self.polisher.rewrite_selection(
                        instruction,
                        cfg_snapshot,
                        selected_text=captured_selection,
                        similar_hotwords=zh_inst.similar_hotwords,
                        all_hotwords=list(dict.fromkeys(get_learned_llm_terms() + get_ai_learned_llm_terms() + self.text_pipeline.get_all_hotword_terms())),
                        app_category=app_category,
                    )
                    if not rw_res.used_llm or not rw_res.text:
                        if cfg_snapshot.play_sounds:
                            play_chime("error")
                        self._emit_pill("error", rw_res.error_note or "AI 改写失败，未修改原文", "", 3000)
                        return

                    final_text = rw_res.text
                    self._last_final_text = final_text
                    # Always use screenshot-safe clipboard paste for multi-line / selection replacement
                    if target_hwnd and self._settings_dialog is None:
                        restore_focus_if_self_owned(target_hwnd)
                    pasted = paste_text_to_focused_input(
                        final_text,
                        input_method="clipboard",
                        restore_clipboard=cfg_snapshot.restore_clipboard,
                        restore_delay_ms=cfg_snapshot.paste_delay_ms,
                    )
                    if cfg_snapshot.save_history:
                        raw_record = (
                            f"[指令] {instruction}\n[原文] {captured_selection}"
                            if captured_selection
                            else f"[生成指令] {instruction}"
                        )
                        append_history(
                            HistoryEntry(
                                timestamp=now_iso_local(),
                                raw_text=raw_record,
                                final_text=final_text,
                                asr_ms=asr_res.elapsed_ms,
                                llm_ms=rw_res.elapsed_ms,
                                used_llm=True,
                                style="rewrite" if captured_selection else "generate",
                                hotword_hits=[f"{orig}→{hw}" for orig, hw, _ in zh_inst.matched_hotwords],
                            ),
                            max_items=cfg_snapshot.max_history_items,
                        )
                    total_sec = time.perf_counter() - t_all
                    preview = final_text.replace("\n", " ")
                    if len(preview) > 22:
                        preview = preview[:22] + "…"
                    if pasted:
                        if cfg_snapshot.play_sounds:
                            play_chime("done")
                        prefix = "已替换：" if captured_selection else "已生成："
                        self._emit_pill("done", f"{prefix}{preview}", f"AI {total_sec:.2f}s", 1900)
                    else:
                        msg = (
                            "请直接按 Ctrl+V 粘贴（已保留在剪贴板）"
                            if get_clipboard_text() == final_text
                            else "粘贴失败，可右键托盘复制上一条"
                        )
                        self._emit_pill("error", msg, "", 2800)
                    return

                # ----------------------------------------------------------
                # Branch B: Normal Dictation
                # ----------------------------------------------------------
                will_use_llm = should_polish_transcript(
                    asr_res.text, llm_ready=cfg_snapshot.is_llm_ready(), min_chars=cfg_snapshot.llm_min_chars,
                )
                zh_res = self.text_pipeline.process(asr_res.text, for_llm=will_use_llm)
                local_text = zh_res.text
                if not local_text:
                    self._emit_pill("notice", "未检测到有效文字", "", 1300)
                    return

                final_text = local_text
                llm_ms = 0
                used_llm = False
                notice_note = ""

                if will_use_llm:
                    self._emit_pill("polishing", "AI 润色中...", f"{asr_res.elapsed_ms}ms", 0)
                    pol_res = self.polisher.polish(
                        local_text,
                        cfg_snapshot,
                        similar_hotwords=zh_res.similar_hotwords,
                        all_hotwords=list(dict.fromkeys(get_learned_llm_terms() + get_ai_learned_llm_terms() + self.text_pipeline.get_all_hotword_terms())),
                        app_category=app_category,
                    )
                    llm_ms = pol_res.elapsed_ms
                    used_llm = pol_res.used_llm
                    notice_note = pol_res.error_note
                    if used_llm:
                        final_text = apply_trailing_period_policy(
                            pol_res.text or local_text,
                            cfg_snapshot.strip_trailing_period,
                        )
                    else:
                        fallback_clean = (
                            clean_oral_fillers_offline(local_text)
                            if cfg_snapshot.enable_local_filler_cleanup
                            else local_text
                        )
                        final_text = apply_trailing_period_policy(
                            fallback_clean, cfg_snapshot.strip_trailing_period
                        )

                self._last_final_text = final_text
                if target_hwnd and self._settings_dialog is None:
                    restore_focus_if_self_owned(target_hwnd)
                pasted = paste_text_to_focused_input(
                    final_text,
                    input_method=cfg_snapshot.input_method,
                    restore_clipboard=cfg_snapshot.restore_clipboard,
                    restore_delay_ms=cfg_snapshot.paste_delay_ms,
                )

                if cfg_snapshot.save_history:
                    hits = [f"{orig}→{hw}" for orig, hw, _ in zh_res.matched_hotwords]
                    append_history(
                        HistoryEntry(
                            timestamp=now_iso_local(),
                            raw_text=asr_res.text,
                            final_text=final_text,
                            asr_ms=asr_res.elapsed_ms,
                            llm_ms=llm_ms,
                            used_llm=used_llm,
                            style=cfg_snapshot.llm_style,
                            hotword_hits=hits,
                        ),
                        max_items=cfg_snapshot.max_history_items,
                    )
                    if used_llm and final_text != local_text:
                        record_ai_correction(local_text, final_text)

                total_sec = time.perf_counter() - t_all
                preview = final_text.replace("\n", " ")
                if len(preview) > 14:
                    preview = preview[:14] + "…"
                if pasted:
                    if cfg_snapshot.play_sounds:
                        play_chime("done")
                    label = f"已上屏：{preview}" if not notice_note else f"{notice_note}：{preview}"
                    badge = f"{'AI' if used_llm else '本地'} {total_sec:.2f}s"
                    self._emit_pill("done", label, badge, 1700)
                else:
                    msg = (
                        "请直接按 Ctrl+V 粘贴（已保留在剪贴板）"
                        if get_clipboard_text() == final_text
                        else "上屏失败，可右键托盘复制上一条"
                    )
                    self._emit_pill("error", msg, "", 2800)
            except Exception as exc:
                logger.exception("Voice pipeline failed")
                if cfg_snapshot.play_sounds:
                    play_chime("error")
                self._emit_pill("error", f"识别出错：{exc}", "", 3200)
            finally:
                with self._state_lock:
                    self._busy_processing = False
                self._bridge.tray_state.emit("idle")

        threading.Thread(target=_pipeline_worker, daemon=True, name="voice-pipeline").start()

    # ------------------------------------------------------------------
    # Settings & quick actions
    # ------------------------------------------------------------------
    def _copy_last_result(self) -> None:
        if self._last_final_text:
            QGuiApplication.clipboard().setText(self._last_final_text)
            self._emit_pill("done", "已复制上一条结果到剪贴板", "", 1500)
        else:
            self._emit_pill("notice", "还没有转写记录", "", 1400)

    def _quick_add_hotword(self) -> None:
        self.hotkey_listener.set_paused(True)
        try:
            dlg = QuickHotwordDialog()
            if dlg.exec() == QuickHotwordDialog.DialogCode.Accepted:
                line = dlg.build_hotword_line()
                existing = HOTWORDS_FILE.read_text(encoding="utf-8") if HOTWORDS_FILE.exists() else ""
                sep = "" if (not existing or existing.endswith("\n")) else "\n"
                HOTWORDS_FILE.write_text(f"{existing}{sep}{line}\n", encoding="utf-8")
                self._reload_hotwords_from_disk()
                self._emit_pill("done", f"已加入热词：{line}", "", 1800)
        finally:
            self.hotkey_listener.set_paused(False)

    def open_settings(self, tab_index: int = 0) -> None:
        if self._settings_dialog is not None and self._settings_dialog.isVisible():
            self._settings_dialog.tabs.setCurrentIndex(tab_index)
            self._settings_dialog.raise_()
            self._settings_dialog.activateWindow()
            return
        dlg = SettingsDialog(
            self.cfg,
            on_save=self._apply_saved_settings,
            is_autostart_fn=is_autostart_enabled,
            on_pause_hook=self.hotkey_listener.set_paused,
            on_hotwords_changed=self._reload_hotwords_from_disk,
        )
        dlg.tabs.setCurrentIndex(tab_index)
        self._settings_dialog = dlg
        dlg.exec()
        self.hotkey_listener.set_paused(False)
        self._settings_dialog = None

    def _apply_saved_settings(
        self,
        new_cfg: AppConfig,
        hotwords_text: str,
        hot_rules_text: str,
        autostart: bool,
    ) -> None:
        old_asr_sig = (self.cfg.model_dir, self.cfg.asr_language, self.cfg.asr_num_threads)
        self.cfg = new_cfg
        save_config(new_cfg)
        HOTWORDS_FILE.write_text(hotwords_text, encoding="utf-8")
        HOT_RULES_FILE.write_text(hot_rules_text, encoding="utf-8")
        set_autostart_enabled(autostart)

        self.text_pipeline.convert_to_simplified = new_cfg.convert_to_simplified
        self.text_pipeline.enable_chinese_itn = new_cfg.enable_chinese_itn
        self.text_pipeline.enable_zh_en_spacing = new_cfg.enable_zh_en_spacing
        self.text_pipeline.enable_phoneme_hotwords = new_cfg.enable_phoneme_hotwords
        self.text_pipeline.enable_local_filler_cleanup = new_cfg.enable_local_filler_cleanup
        self.text_pipeline.strip_trailing_period = new_cfg.strip_trailing_period
        self.text_pipeline.phoneme_corrector.threshold = new_cfg.hotword_threshold
        self.text_pipeline.phoneme_corrector.similar_threshold = new_cfg.hotword_similar_threshold
        self._reload_hotwords_from_disk()

        self.recorder.device_index = new_cfg.audio_device_index
        self.recorder.max_duration_sec = max(15, int(new_cfg.max_recording_sec))
        self.hotkey_listener.reconfigure(
            new_cfg.hotkey,
            new_cfg.trigger_mode,
            command_hotkey_spec=(
                new_cfg.command_hotkey if new_cfg.command_mode_enabled else None
            ),
        )
        self.tray.sync_config(new_cfg, is_autostart_enabled())

        new_asr_sig = (new_cfg.model_dir, new_cfg.asr_language, new_cfg.asr_num_threads)
        if new_asr_sig != old_asr_sig:
            threading.Thread(
                target=self.asr.reload_if_needed,
                kwargs={
                    "model_dir": new_cfg.model_dir,
                    "language": new_cfg.asr_language,
                    "num_threads": new_cfg.asr_num_threads,
                },
                daemon=True,
            ).start()

        self._emit_pill("done", "设置与热词已生效", "", 1500)

    def _quick_toggle_llm(self, enabled: bool) -> None:
        self.cfg.llm_enabled = enabled
        save_config(self.cfg)
        self.tray.sync_config(self.cfg, is_autostart_enabled())
        if enabled and not self.cfg.is_llm_ready():
            self._emit_pill("notice", "请在设置中填写 AI 接口 Key（当前仍本地直出）", "", 2400)
        else:
            msg = "已开启 AI 口语整理" if enabled else "已切换为纯本地 0 费用直出"
            self._emit_pill("done", msg, "", 1500)

    def _quick_select_style(self, style: str) -> None:
        self.cfg.llm_style = style
        save_config(self.cfg)
        self.tray.sync_config(self.cfg, is_autostart_enabled())

    def _quick_toggle_autostart(self, enabled: bool) -> None:
        set_autostart_enabled(enabled)
        self.tray.sync_config(self.cfg, is_autostart_enabled())

    def _release_mutex(self) -> None:
        handle = self._single_instance_mutex
        if handle and isinstance(handle, int):
            try:
                ctypes.windll.kernel32.CloseHandle(handle)
            except Exception:
                pass
            self._single_instance_mutex = None

    def restart(self) -> None:
        """Cleanly release hook & mutex, spawn a fresh pythonw instance, and quit."""
        self.shutdown()
        self._release_mutex()
        try:
            pythonw = _resolve_pythonw()
            ctypes.windll.shell32.ShellExecuteW(
                None,
                "open",
                str(pythonw),
                "-m voice_typist",
                str(PROJECT_ROOT),
                0,
            )
        except Exception as exc:
            logger.warning("Restart launch failed: %s", exc)

    def shutdown(self) -> None:
        try:
            self.recorder.cancel()
        except Exception:
            pass
        try:
            self.hotkey_listener.stop()
        except Exception:
            pass
        self.pill.hide_pill()
        self.tray.tray.hide()
        self.qt_app.quit()


def _acquire_single_instance_mutex():
    """Prevent accidental double-launch creating duplicate global hooks."""
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        ctypes.set_last_error(0)
        mutex = kernel32.CreateMutexW(None, False, "Local\\VoiceTypist_ShengXia_SingleInstance")
        if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
            if mutex:
                kernel32.CloseHandle(mutex)
            return None
        return mutex
    except Exception:
        return True


def run_app() -> int:
    mutex = _acquire_single_instance_mutex()
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName(APP_NAME)

    if mutex is None:
        QMessageBox.information(None, APP_NAME, f"「{APP_NAME}」已经在后台运行，请查看右下角系统托盘图标。")
        return 0

    ensure_data_files(DATA_DIR)
    log_path = DATA_DIR / "app.log"
    handlers: list[logging.Handler] = [
        logging.FileHandler(log_path, encoding="utf-8", mode="w"),
    ]
    if sys.stderr is not None:
        handlers.append(logging.StreamHandler(sys.stderr))
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=handlers,
    )

    controller = VoiceTypistApp(app)
    controller._single_instance_mutex = mutex
    app.aboutToQuit.connect(lambda: (controller.hotkey_listener.stop(), controller._release_mutex()))
    return app.exec()

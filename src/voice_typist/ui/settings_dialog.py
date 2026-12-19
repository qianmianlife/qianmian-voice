"""Sleek dark PySide6 Settings, Hotwords Glossary, History, and Security Transparency dialog."""

from __future__ import annotations

import os
from pathlib import Path
import threading
from typing import Callable

from PySide6.QtCore import QEvent, QObject, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication, QKeyEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..audio_capture import list_input_devices
from ..config import (
    APP_NAME,
    ASR_PROVIDER_PRESETS,
    AppConfig,
    COMMAND_HOTKEY_PRESETS,
    DATA_DIR,
    HOT_RULES_FILE,
    HOTKEY_PRESETS,
    HOTWORDS_FILE,
    LLM_PROVIDER_PRESETS,
    POLISH_STYLES,
    HistoryEntry,
    append_hotword_alias,
    clear_ai_corrections,
    clear_history,
    clear_learned_terms,
    get_ai_learned_llm_terms,
    get_learned_llm_terms,
    get_pending_ai_hotword_candidates,
    get_system_hardware_summary,
    get_user_secrets_file,
    load_history,
    record_manual_correction,
    resolve_ai_hotword_candidate,
    update_history_final_text,
)
from ..llm_polisher import LlmPolisher, probe_local_ollama
from ..win_hotkey import vk_to_friendly_name

OLLAMA_DOWNLOAD_URL = "https://ollama.com/download/windows"
OLLAMA_DEFAULT_PULL_CMD = "ollama run qwen2.5:3b"

DARK_QSS = """
QDialog, QWidget {
    background-color: #07050E;
    color: #FAF5EE;
    font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
    font-size: 13px;
}
QScrollArea, QScrollArea > QWidget > QWidget {
    background-color: #100B1C;
    border: none;
}
QTabWidget::pane {
    border: 1px solid rgba(235, 208, 167, 0.16);
    border-radius: 12px;
    background-color: #100B1C;
    padding: 8px;
}
QTabBar::tab {
    background-color: #100B1C;
    color: #A99D98;
    padding: 8px 16px;
    margin-right: 4px;
    border-top-left-radius: 9px;
    border-top-right-radius: 9px;
    border: 1px solid rgba(235, 208, 167, 0.12);
    border-bottom: none;
}
QTabBar::tab:hover {
    color: #FAF5EE;
    background-color: #181129;
}
QTabBar::tab:selected {
    background-color: #181129;
    color: #EBD0A7;
    border-color: rgba(235, 208, 167, 0.34);
    font-weight: 600;
}
QGroupBox {
    background-color: #100B1C;
    border: 1px solid rgba(235, 208, 167, 0.16);
    border-radius: 10px;
    margin-top: 12px;
    padding: 12px 12px 10px 12px;
    font-weight: 600;
    color: #DFC092;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 6px;
}
QLabel {
    background: transparent;
}
QLineEdit, QPlainTextEdit, QComboBox, QSpinBox, QDoubleSpinBox, QListWidget {
    background-color: #140E22;
    border: 1px solid rgba(235, 208, 167, 0.18);
    border-radius: 7px;
    padding: 6px 8px;
    color: #FAF5EE;
    selection-background-color: rgba(223, 192, 146, 0.28);
    selection-color: #FAF5EE;
}
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {
    border: 1px solid #EBD0A7;
}
QComboBox QAbstractItemView {
    background-color: #140E22;
    color: #FAF5EE;
    border: 1px solid rgba(235, 208, 167, 0.30);
    selection-background-color: rgba(223, 192, 146, 0.22);
    selection-color: #F7E2B6;
    outline: none;
}
QListWidget::item {
    padding: 4px 6px;
    border-radius: 5px;
}
QListWidget::item:selected {
    background-color: rgba(223, 192, 146, 0.18);
    color: #F7E2B6;
}
QPushButton {
    background-color: #181129;
    border: 1px solid rgba(235, 208, 167, 0.22);
    border-radius: 8px;
    padding: 7px 14px;
    color: #FAF5EE;
}
QPushButton:hover {
    background-color: #211838;
    border-color: rgba(235, 208, 167, 0.48);
    color: #F7E2B6;
}
QPushButton:disabled {
    background-color: #120D1F;
    border-color: rgba(235, 208, 167, 0.08);
    color: #6F646B;
}
QPushButton#primaryBtn {
    background-color: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #E7CDA0, stop:0.56 #C99F67, stop:1 #9D723F);
    color: #1A120B;
    border: 1px solid rgba(247, 226, 182, 0.42);
    font-weight: 700;
}
QPushButton#primaryBtn:hover {
    background-color: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #F2DCBA, stop:0.56 #D8B079, stop:1 #B0834C);
}
QPushButton#primaryBtn:disabled {
    background-color: #2B221A;
    border-color: rgba(235, 208, 167, 0.10);
    color: #7A6B5C;
}
QCheckBox {
    background: transparent;
    spacing: 8px;
    color: #EAE0D5;
}
QLabel#mutedHint {
    color: #A99D98;
    font-size: 12px;
}
QScrollBar:vertical {
    background: transparent;
    width: 7px;
    margin: 2px;
}
QScrollBar::handle:vertical {
    background: rgba(235, 208, 167, 0.24);
    border-radius: 3px;
    min-height: 28px;
}
QScrollBar::handle:vertical:hover {
    background: rgba(235, 208, 167, 0.44);
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
    background: none;
    height: 0px;
}
QScrollBar:horizontal {
    background: transparent;
    height: 7px;
    margin: 2px;
}
QScrollBar::handle:horizontal {
    background: rgba(235, 208, 167, 0.24);
    border-radius: 3px;
    min-width: 28px;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {
    background: none;
    width: 0px;
}
"""


class HotkeyCaptureButton(QPushButton):
    """Click once, then press any single key or modifier+key combo to record a custom hotkey."""

    captured = Signal(str)

    def __init__(self, on_capture_toggle: Callable[[bool], None] | None = None) -> None:
        super().__init__("录制自定义快捷键")
        self._capturing = False
        self._on_capture_toggle = on_capture_toggle
        self.clicked.connect(self._toggle_capture)

    def _toggle_capture(self) -> None:
        self._capturing = not self._capturing
        if self._capturing:
            self.setText("请按下任意按键或组合键...（Esc 退出）")
            self.setFocus()
            if self._on_capture_toggle:
                self._on_capture_toggle(True)
        else:
            self._finish_capture(None)

    def _finish_capture(self, spec: str | None) -> None:
        self._capturing = False
        self.setText("录制自定义快捷键")
        if self._on_capture_toggle:
            self._on_capture_toggle(False)
        if spec:
            self.captured.emit(spec)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if not self._capturing:
            super().keyPressEvent(event)
            return
        if event.key() == Qt.Key.Key_Escape:
            self._finish_capture(None)
            return
        vk = int(event.nativeVirtualKey())
        if vk <= 0:
            return
        key_token = vk_to_friendly_name(vk)
        mods = event.modifiers()
        mod_parts: list[str] = []
        is_pure_mod = key_token in (
            "left_alt", "right_alt", "left_ctrl", "right_ctrl", "left_shift", "right_shift", "win"
        )
        if not is_pure_mod:
            if mods & Qt.KeyboardModifier.ControlModifier:
                mod_parts.append("ctrl")
            if mods & Qt.KeyboardModifier.AltModifier:
                mod_parts.append("alt")
            if mods & Qt.KeyboardModifier.ShiftModifier:
                mod_parts.append("shift")
            if mods & Qt.KeyboardModifier.MetaModifier:
                mod_parts.append("win")
        spec = "+".join(mod_parts + [key_token]) if mod_parts else key_token
        self._finish_capture(spec)


class QuickHotwordDialog(QDialog):
    """Lightweight 1-second dialog to add a misrecognized word pair directly to hotwords.txt."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"{APP_NAME} · 快加纠错热词")
        self.resize(440, 210)
        self.setStyleSheet(DARK_QSS)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        hint = QLabel("输入正确的词（必填）和刚才被听错的词（选填，多个用 | 隔开），保存后立即生效：")
        hint.setObjectName("mutedHint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        form = QFormLayout()
        self.correct_edit = QLineEdit()
        self.correct_edit.setPlaceholderText("例如：GitHub 或 人工智能")
        self.wrong_edit = QLineEdit()
        self.wrong_edit.setPlaceholderText("例如：吉哈布 | 给哈布（勿用高频日常词，留空则自动拼音匹配）")
        form.addRow("正确写法：", self.correct_edit)
        form.addRow("易错别名：", self.wrong_edit)
        layout.addLayout(form)

        row = QHBoxLayout()
        row.addStretch(1)
        cancel_btn = QPushButton("取消")
        cancel_btn.clicked.connect(self.reject)
        ok_btn = QPushButton("加入热词库")
        ok_btn.setObjectName("primaryBtn")
        ok_btn.clicked.connect(self._validate_and_accept)
        row.addWidget(cancel_btn)
        row.addWidget(ok_btn)
        layout.addLayout(row)

    def _validate_and_accept(self) -> None:
        if not self.correct_edit.text().strip():
            QMessageBox.warning(self, "提示", "请先输入正确写法")
            return
        self.accept()

    def build_hotword_line(self) -> str:
        target = self.correct_edit.text().strip()
        aliases = [p.strip() for p in self.wrong_edit.text().split("|") if p.strip()]
        if aliases:
            return " | ".join([target] + aliases)
        return target


class SettingsDialog(QDialog):
    """Main tabbed configuration, hotword glossary, history, and security audit dialog."""

    test_finished = Signal(bool, str)
    backup_test_finished = Signal(bool, str)
    ollama_detected = Signal(str, list)

    def __init__(
        self,
        cfg: AppConfig,
        *,
        on_save: Callable[[AppConfig, str, str, bool], None],
        is_autostart_fn: Callable[[], bool],
        on_pause_hook: Callable[[bool], None] | None = None,
        on_hotwords_changed: Callable[[], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._cfg = cfg
        self._on_save = on_save
        self._is_autostart_fn = is_autostart_fn
        self._on_pause_hook = on_pause_hook
        self._on_hotwords_changed = on_hotwords_changed
        self._polisher = LlmPolisher()

        self.setWindowTitle(f"{APP_NAME} · 设置、词库与历史")
        self.resize(780, 640)
        self.setStyleSheet(DARK_QSS)

        self.test_finished.connect(self._on_llm_test_result)
        self.backup_test_finished.connect(self._on_backup_llm_test_result)
        self.ollama_detected.connect(self._on_ollama_detected)

        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(16, 14, 16, 14)
        root_layout.setSpacing(12)

        self.tabs = QTabWidget()
        root_layout.addWidget(self.tabs, 1)

        self._build_general_tab()
        self._build_llm_tab()
        self._build_hotwords_tab()
        self._build_history_tab()
        self._build_security_tab()
        for cls in (QComboBox, QSpinBox, QDoubleSpinBox):
            for widget in self.findChildren(cls):
                widget.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
                widget.installEventFilter(self)

        # Bottom action bar
        btn_row = QHBoxLayout()
        self.status_hint = QLabel("非敏感偏好保存在本地 data/；API 密钥单独加密存于当前 Windows 账号保险箱，软件目录零残留。")
        self.status_hint.setObjectName("mutedHint")
        self.status_hint.setWordWrap(True)
        btn_row.addWidget(self.status_hint, 1)

        cancel_btn = QPushButton("关闭")
        cancel_btn.clicked.connect(self.reject)
        self.apply_btn = QPushButton("保存并应用")
        self.apply_btn.clicked.connect(self._save_settings_only)
        save_btn = QPushButton("保存并关闭")
        save_btn.setObjectName("primaryBtn")
        save_btn.clicked.connect(self._save_and_close)
        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(self.apply_btn)
        btn_row.addWidget(save_btn)
        root_layout.addLayout(btn_row)

        self._load_values_into_ui()

    # ------------------------------------------------------------------
    # Tab 1: Hotkeys, Audio & CapsWriter Chinese Engine
    # ------------------------------------------------------------------
    def _build_general_tab(self) -> None:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(10)

        hk_box = QGroupBox("热键与录音交互")
        hk_form = QFormLayout(hk_box)
        hk_form.setSpacing(10)

        hk_row = QHBoxLayout()
        self.hotkey_combo = QComboBox()
        for code, label in HOTKEY_PRESETS:
            self.hotkey_combo.addItem(label, code)
        self.hotkey_combo.setMinimumWidth(240)
        self.custom_hotkey_edit = QLineEdit()
        self.custom_hotkey_edit.setPlaceholderText("当前热键标识（如 both_alt / f2 / alt+space）")
        self.capture_btn = HotkeyCaptureButton(on_capture_toggle=self._on_pause_hook)
        self.capture_btn.captured.connect(self._on_custom_hotkey_captured)
        self.hotkey_combo.currentIndexChanged.connect(self._on_hotkey_preset_changed)
        hk_row.addWidget(self.hotkey_combo)
        hk_row.addWidget(self.capture_btn)
        hk_form.addRow("快捷预设：", hk_row)
        hk_form.addRow("生效键值：", self.custom_hotkey_edit)

        self.trigger_mode_combo = QComboBox()
        self.trigger_mode_combo.addItem("单按切换（按一次开始，再按一次结束上屏 · 推荐）", "toggle")
        self.trigger_mode_combo.addItem("按住说话（按住录音，松开立即识别上屏）", "hold")
        hk_form.addRow("触发方式：", self.trigger_mode_combo)

        # Secondary Command Rewrite Hotkey (Selection Rewrite / Translation / AI Generation)
        cmd_top = QHBoxLayout()
        self.chk_cmd_enabled = QCheckBox("启用「选中文字语音改写/翻译」（需配置 AI 接口）")
        self.chk_cmd_empty_gen = QCheckBox("未选中时支持直接语音生成")
        cmd_top.addWidget(self.chk_cmd_enabled)
        cmd_top.addWidget(self.chk_cmd_empty_gen)
        cmd_top.addStretch(1)
        hk_form.addRow("指令改写：", cmd_top)

        cmd_row = QHBoxLayout()
        self.cmd_hotkey_combo = QComboBox()
        for code, label in COMMAND_HOTKEY_PRESETS:
            self.cmd_hotkey_combo.addItem(label, code)
        self.cmd_hotkey_combo.setMinimumWidth(240)
        self.cmd_hotkey_edit = QLineEdit()
        self.cmd_hotkey_edit.setPlaceholderText("指令键（如 ctrl+alt / alt+q / f4）")
        self.cmd_hotkey_edit.setMaximumWidth(145)
        self.cmd_capture_btn = HotkeyCaptureButton(on_capture_toggle=self._on_pause_hook)
        self.cmd_capture_btn.setText("录指令键")
        self.cmd_capture_btn.captured.connect(self._on_custom_cmd_hotkey_captured)
        self.cmd_hotkey_combo.currentIndexChanged.connect(self._on_cmd_hotkey_preset_changed)
        cmd_row.addWidget(self.cmd_hotkey_combo, 1)
        cmd_row.addWidget(self.cmd_hotkey_edit)
        cmd_row.addWidget(self.cmd_capture_btn)
        hk_form.addRow("指令热键：", cmd_row)

        tip = QLabel("提示：录音中按 Esc 可随时取消；单按左右 Alt 不触菜单栏；Ctrl+Alt 单按自动放行微信截图(Ctrl+Alt+A)等三键组合。")
        tip.setObjectName("mutedHint")
        tip.setWordWrap(True)
        hk_form.addRow("", tip)
        layout.addWidget(hk_box)

        audio_box = QGroupBox("麦克风与语音识别引擎（本地免费 / 云端满血中英混读一键切换）")
        audio_form = QFormLayout(audio_box)
        audio_form.setSpacing(8)

        dev_row = QHBoxLayout()
        self.mic_combo = QComboBox()
        refresh_mic_btn = QPushButton("刷新设备")
        refresh_mic_btn.clicked.connect(self._populate_microphones)
        dev_row.addWidget(self.mic_combo, 1)
        dev_row.addWidget(refresh_mic_btn)
        audio_form.addRow("输入麦克风：", dev_row)

        self.asr_provider_combo = QComboBox()
        for key, meta in ASR_PROVIDER_PRESETS.items():
            self.asr_provider_combo.addItem(meta["label"], key)
        self.asr_provider_combo.currentIndexChanged.connect(self._on_asr_provider_changed)
        audio_form.addRow("识别引擎：", self.asr_provider_combo)

        self.cloud_asr_panel = QWidget()
        cloud_asr_layout = QHBoxLayout(self.cloud_asr_panel)
        cloud_asr_layout.setContentsMargins(0, 0, 0, 0)
        cloud_asr_layout.setSpacing(6)
        self.asr_base_url_edit = QLineEdit()
        self.asr_base_url_edit.setPlaceholderText("ASR Base URL（如 https://api.groq.com/openai/v1）")
        self.asr_model_edit = QLineEdit()
        self.asr_model_edit.setPlaceholderText("模型名（如 whisper-large-v3-turbo）")
        self.asr_model_edit.setMaximumWidth(195)
        self.asr_api_key_edit = QLineEdit()
        self.asr_api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.asr_api_key_edit.setPlaceholderText("ASR API Key（DPAPI 加密，失败自动回退本地）")
        cloud_asr_layout.addWidget(self.asr_base_url_edit, 1)
        cloud_asr_layout.addWidget(self.asr_model_edit)
        cloud_asr_layout.addWidget(self.asr_api_key_edit, 1)
        audio_form.addRow("云端配置：", self.cloud_asr_panel)

        lang_row = QHBoxLayout()
        self.lang_combo = QComboBox()
        for code, label in [
            ("auto", "中英日韩粤 自动检测（推荐）"),
            ("zh", "强制普通话"),
            ("en", "强制英文"),
            ("yue", "粤语"),
            ("ja", "日语"),
            ("ko", "韩语"),
        ]:
            self.lang_combo.addItem(label, code)
        self.threads_spin = QSpinBox()
        self.threads_spin.setRange(1, 16)
        lang_row.addWidget(self.lang_combo, 1)
        lang_row.addWidget(QLabel("本地线程："))
        lang_row.addWidget(self.threads_spin)
        audio_form.addRow("语言设置：", lang_row)
        layout.addWidget(audio_box)

        zh_box = QGroupBox("CapsWriter 中文强效后处理与体验")
        zh_layout = QVBoxLayout(zh_box)
        row1 = QHBoxLayout()
        self.chk_simplified = QCheckBox("繁体自动转简体")
        self.chk_itn = QCheckBox("中文数字转阿拉伯数字（成语保护）")
        self.chk_spacing = QCheckBox("中英文自动加空格 & 拼读合并")
        row1.addWidget(self.chk_simplified)
        row1.addWidget(self.chk_itn)
        row1.addWidget(self.chk_spacing)
        zh_layout.addLayout(row1)

        row2 = QHBoxLayout()
        self.chk_hotwords = QCheckBox("拼音音素模糊热词纠错")
        self.chk_filler_clean = QCheckBox("离线 0 费用智能去口癖与结巴")
        self.hw_thresh_spin = QDoubleSpinBox()
        self.hw_thresh_spin.setRange(0.60, 0.98)
        self.hw_thresh_spin.setSingleStep(0.05)
        self.hw_thresh_spin.setDecimals(2)
        row2.addWidget(self.chk_hotwords)
        row2.addWidget(self.chk_filler_clean)
        row2.addWidget(QLabel("热词阈值："))
        row2.addWidget(self.hw_thresh_spin)
        row2.addStretch(1)
        zh_layout.addLayout(row2)

        row_mode = QHBoxLayout()
        row_mode.addWidget(QLabel("句末句号："))
        self.punc_policy_combo = QComboBox()
        self.punc_policy_combo.addItem("单句自动去尾句号（聊天自然 · 推荐）", "single")
        self.punc_policy_combo.addItem("保留全部标点", "off")
        self.punc_policy_combo.addItem("总是去除尾句号", "always")
        row_mode.addWidget(self.punc_policy_combo, 1)
        row_mode.addWidget(QLabel("上屏方式："))
        self.input_method_combo = QComboBox()
        self.input_method_combo.addItem("安全粘贴（保留文字与截图 · 推荐）", "clipboard")
        self.input_method_combo.addItem("纯 Unicode 直输（零剪贴板触碰）", "unicode")
        row_mode.addWidget(self.input_method_combo, 1)
        zh_layout.addLayout(row_mode)

        row3 = QHBoxLayout()
        self.chk_sounds = QCheckBox("零冲突提示音")
        self.chk_pill = QCheckBox("多屏悬浮波形胶囊")
        self.chk_restore_clip = QCheckBox("粘贴后还原文字/截图剪贴板")
        self.chk_autostart = QCheckBox("开机自启动")
        row3.addWidget(self.chk_sounds)
        row3.addWidget(self.chk_pill)
        row3.addWidget(self.chk_restore_clip)
        row3.addWidget(self.chk_autostart)
        zh_layout.addLayout(row3)
        layout.addWidget(zh_box)
        layout.addStretch(1)

        self.tabs.addTab(tab, "热键与引擎")

    # ------------------------------------------------------------------
    # Tab 2: AI Oral-to-Written Polisher
    # ------------------------------------------------------------------
    def _build_llm_tab(self) -> None:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(10)

        self.chk_llm_enabled = QCheckBox("开启普通 Alt 听写自动 AI 润色（关闭时 0.15s 极速直出；不影响 Ctrl+Alt 选中改写）")
        layout.addWidget(self.chk_llm_enabled)

        min_row = QHBoxLayout()
        min_row.addWidget(QLabel("短句直出阈值："))
        self.llm_min_chars_spin = QSpinBox()
        self.llm_min_chars_spin.setRange(0, 30)
        self.llm_min_chars_spin.setSuffix(" 字以内本地 0.15s 直出（0 = 全部润色）")
        min_row.addWidget(self.llm_min_chars_spin)
        min_row.addStretch(1)
        layout.addLayout(min_row)

        api_box = QGroupBox("接口配置（OpenAI 兼容，自填 Key，完全独立）")
        form = QFormLayout(api_box)
        form.setSpacing(9)

        self.provider_combo = QComboBox()
        for key, meta in LLM_PROVIDER_PRESETS.items():
            self.provider_combo.addItem(meta["label"], key)
        self.provider_combo.currentIndexChanged.connect(self._on_provider_changed)
        form.addRow("服务商预设：", self.provider_combo)

        self.base_url_edit = QLineEdit()
        self.base_url_edit.setPlaceholderText("例如：https://api.deepseek.com/v1 或 http://127.0.0.1:11434/v1")
        form.addRow("Base URL：", self.base_url_edit)

        self.model_edit = QLineEdit()
        self.model_edit.setPlaceholderText("例如：deepseek-chat / qwen-turbo / Qwen/Qwen2.5-7B-Instruct")
        form.addRow("模型名称：", self.model_edit)

        key_row = QHBoxLayout()
        self.api_key_edit = QLineEdit()
        self.api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key_edit.setPlaceholderText("粘贴你的 API Key（本地 Ollama 可留空）")
        self.show_key_btn = QPushButton("显示")
        self.show_key_btn.setCheckable(True)
        self.show_key_btn.toggled.connect(
            lambda checked: (
                self.api_key_edit.setEchoMode(
                    QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
                ),
                self.show_key_btn.setText("隐藏" if checked else "显示"),
            )
        )
        self.test_llm_btn = QPushButton("测试连接")
        self.test_llm_btn.clicked.connect(self._run_llm_test)
        self.detect_ollama_btn = QPushButton("探测本机 Ollama")
        self.detect_ollama_btn.clicked.connect(self._run_ollama_detect)
        key_row.addWidget(self.api_key_edit, 1)
        key_row.addWidget(self.show_key_btn)
        key_row.addWidget(self.test_llm_btn)
        key_row.addWidget(self.detect_ollama_btn)
        form.addRow("API Key：", key_row)

        self.test_status_label = QLabel("")
        self.test_status_label.setObjectName("mutedHint")
        self.test_status_label.setWordWrap(True)
        self.test_status_label.setTextFormat(Qt.TextFormat.PlainText)
        form.addRow("", self.test_status_label)

        self.ollama_help_widget = QWidget()
        oh_row = QHBoxLayout(self.ollama_help_widget)
        oh_row.setContentsMargins(0, 2, 0, 0)
        oh_row.setSpacing(8)
        self.ollama_guide_btn = QPushButton("查看配置提醒与官网下载")
        self.ollama_guide_btn.clicked.connect(self._show_ollama_guide_dialog)
        self.ollama_copy_cmd_btn = QPushButton("复制拉模型命令")
        self.ollama_copy_cmd_btn.clicked.connect(self._copy_ollama_pull_cmd)
        self.ollama_open_models_btn = QPushButton("打开模型目录")
        self.ollama_open_models_btn.clicked.connect(self._open_ollama_models_dir)
        oh_row.addWidget(self.ollama_guide_btn)
        oh_row.addWidget(self.ollama_copy_cmd_btn)
        oh_row.addWidget(self.ollama_open_models_btn)
        oh_row.addStretch(1)
        self.ollama_help_widget.setVisible(False)
        form.addRow("", self.ollama_help_widget)
        layout.addWidget(api_box)

        self.chk_backup_llm = QCheckBox("启用 1 个备用接口（主接口限流/用完/超时自动切换；请仅填免费接口，切勿填付费密钥）")
        self.chk_backup_llm.toggled.connect(self._on_backup_llm_toggled)
        layout.addWidget(self.chk_backup_llm)

        self.backup_api_box = QGroupBox("备用接口配置（密钥同样单独加密存于系统账号保险箱）")
        b_form = QFormLayout(self.backup_api_box)
        b_form.setSpacing(7)
        self.backup_provider_combo = QComboBox()
        for key, meta in LLM_PROVIDER_PRESETS.items():
            self.backup_provider_combo.addItem(meta["label"], key)
        self.backup_provider_combo.currentIndexChanged.connect(self._on_backup_provider_changed)
        b_form.addRow("备用服务商：", self.backup_provider_combo)

        self.backup_base_url_edit = QLineEdit()
        self.backup_base_url_edit.setPlaceholderText("例如：https://generativelanguage.googleapis.com/v1beta")
        b_form.addRow("Base URL：", self.backup_base_url_edit)

        self.backup_model_edit = QLineEdit()
        self.backup_model_edit.setPlaceholderText("例如：Qwen/Qwen2.5-7B-Instruct 或 gemini-3.5-flash-lite")
        b_form.addRow("模型名称：", self.backup_model_edit)

        bk_row = QHBoxLayout()
        self.backup_api_key_edit = QLineEdit()
        self.backup_api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.backup_api_key_edit.setPlaceholderText("粘贴备用 API Key（本地 Ollama 可留空）")
        self.show_backup_key_btn = QPushButton("显示")
        self.show_backup_key_btn.setCheckable(True)
        self.show_backup_key_btn.toggled.connect(
            lambda checked: (
                self.backup_api_key_edit.setEchoMode(
                    QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
                ),
                self.show_backup_key_btn.setText("隐藏" if checked else "显示"),
            )
        )
        self.test_backup_llm_btn = QPushButton("测试备用")
        self.test_backup_llm_btn.clicked.connect(self._run_backup_llm_test)
        bk_row.addWidget(self.backup_api_key_edit, 1)
        bk_row.addWidget(self.show_backup_key_btn)
        bk_row.addWidget(self.test_backup_llm_btn)
        b_form.addRow("API Key：", bk_row)

        self.backup_status_label = QLabel("")
        self.backup_status_label.setObjectName("mutedHint")
        self.backup_status_label.setWordWrap(True)
        self.backup_status_label.setTextFormat(Qt.TextFormat.PlainText)
        b_form.addRow("", self.backup_status_label)
        self.backup_api_box.setVisible(False)
        layout.addWidget(self.backup_api_box)

        style_box = QGroupBox("整理风格与场景提示")
        s_form = QFormLayout(style_box)
        self.style_combo = QComboBox()
        for key, meta in POLISH_STYLES.items():
            self.style_combo.addItem(meta["label"], key)
        s_form.addRow("默认风格：", self.style_combo)

        self.chk_app_hint = QCheckBox("传递当前应用类别提示（仅传“代码编辑器/即时聊天”等类别词，绝不读取屏幕内容）")
        s_form.addRow("", self.chk_app_hint)

        self.custom_prompt_edit = QPlainTextEdit()
        self.custom_prompt_edit.setPlaceholderText("可选：补充你的个人风格偏好，例如“技术讨论尽量保留英文原词，不要翻译变量名”")
        self.custom_prompt_edit.setMaximumHeight(95)
        s_form.addRow("补充要求：", self.custom_prompt_edit)
        layout.addWidget(style_box)
        layout.addStretch(1)
        scroll.setWidget(tab)

        self.tabs.addTab(scroll, "AI 口语整理")

    # ------------------------------------------------------------------
    # Tab 3: Hotwords & Rules (CapsWriter Phoneme RAG format)
    # ------------------------------------------------------------------
    def _build_hotwords_tab(self) -> None:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(8)

        hint = QLabel(
            "拼音音素热词（源自 CapsWriter）：每行一个词；可用 | 补充低冲突易误识别名（如 GitHub | 吉哈布，勿用日常高频词以免误杀），"
            "用 ~~~ 指定上下文黑名单。关闭强制拼音替换时，前 30 个主词仍会传给 AI 整理作上下文纠错参考。"
        )
        hint.setObjectName("mutedHint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self.hotwords_edit = QPlainTextEdit()
        layout.addWidget(self.hotwords_edit, 3)

        pending_box = QGroupBox("AI 自动纠错待审核候选（同词纠偏满 3 次，确认后才进入离线热词）")
        p_layout = QVBoxLayout(pending_box)
        p_layout.setSpacing(6)
        self.pending_hw_list = QListWidget()
        self.pending_hw_list.setMaximumHeight(92)
        p_layout.addWidget(self.pending_hw_list)
        p_row = QHBoxLayout()
        self.approve_hw_btn = QPushButton("加入离线热词")
        self.approve_hw_btn.setObjectName("primaryBtn")
        self.approve_hw_btn.clicked.connect(self._approve_pending_hotword)
        self.ignore_hw_btn = QPushButton("忽略")
        self.ignore_hw_btn.clicked.connect(self._ignore_pending_hotword)
        self.pending_hw_status = QLabel("")
        self.pending_hw_status.setObjectName("mutedHint")
        p_row.addWidget(self.approve_hw_btn)
        p_row.addWidget(self.ignore_hw_btn)
        p_row.addWidget(self.pending_hw_status, 1)
        p_layout.addLayout(p_row)
        layout.addWidget(pending_box)

        rule_lbl = QLabel("精确正则替换规则（格式：原模式 = 替换文本，等号两侧各留 1 个空格）：")
        rule_lbl.setObjectName("mutedHint")
        layout.addWidget(rule_lbl)

        self.hot_rules_edit = QPlainTextEdit()
        self.hot_rules_edit.setMaximumHeight(110)
        layout.addWidget(self.hot_rules_edit, 1)

        self.tabs.addTab(tab, "专属热词库")

    # ------------------------------------------------------------------
    # Tab 4: Local Dictation History
    # ------------------------------------------------------------------
    def _build_history_tab(self) -> None:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(8)

        top = QHBoxLayout()
        self.chk_save_history = QCheckBox("在本地保存最近 100 条转写记录（仅存本机 data/history.json）")
        top.addWidget(self.chk_save_history, 1)
        refresh_btn = QPushButton("刷新")
        refresh_btn.clicked.connect(self._reload_history_list)
        clear_learned_btn = QPushButton("重置学习词")
        clear_learned_btn.clicked.connect(self._clear_learned_clicked)
        clear_btn = QPushButton("清空记录")
        clear_btn.clicked.connect(self._clear_history_clicked)
        top.addWidget(refresh_btn)
        top.addWidget(clear_learned_btn)
        top.addWidget(clear_btn)
        layout.addLayout(top)

        self.history_list = QListWidget()
        self.history_list.currentRowChanged.connect(self._on_history_selected)
        layout.addWidget(self.history_list, 2)

        detail_box = QGroupBox("详情对比与手动纠错学习")
        d_layout = QVBoxLayout(detail_box)
        self.hist_final_view = QPlainTextEdit()
        self.hist_final_view.setMaximumHeight(85)
        self.hist_raw_view = QPlainTextEdit()
        self.hist_raw_view.setReadOnly(True)
        self.hist_raw_view.setMaximumHeight(65)
        d_layout.addWidget(QLabel("最终上屏文本（可直接改错字后点「保存纠正并学习」，满 2 次按频次优先喂给 AI）："))
        d_layout.addWidget(self.hist_final_view)
        d_layout.addWidget(QLabel("本地识别原话："))
        d_layout.addWidget(self.hist_raw_view)

        copy_row = QHBoxLayout()
        self.save_correction_btn = QPushButton("保存纠正并学习")
        self.save_correction_btn.setObjectName("primaryBtn")
        self.save_correction_btn.clicked.connect(self._save_history_correction)
        copy_final_btn = QPushButton("复制最终文本")
        copy_final_btn.clicked.connect(lambda: self._copy_text(self.hist_final_view.toPlainText()))
        copy_raw_btn = QPushButton("复制识别原话")
        copy_raw_btn.clicked.connect(lambda: self._copy_text(self.hist_raw_view.toPlainText()))
        copy_row.addWidget(self.save_correction_btn)
        copy_row.addWidget(copy_final_btn)
        copy_row.addWidget(copy_raw_btn)
        copy_row.addStretch(1)
        d_layout.addLayout(copy_row)

        self.learn_status_label = QLabel("")
        self.learn_status_label.setObjectName("mutedHint")
        self.learn_status_label.setWordWrap(True)
        d_layout.addWidget(self.learn_status_label)
        layout.addWidget(detail_box, 1)

        self._history_entries: list[HistoryEntry] = []
        self.tabs.addTab(tab, "最近记录")

    # ------------------------------------------------------------------
    # Tab 5: Security & Zero-Backdoor Transparency
    # ------------------------------------------------------------------
    def _build_security_tab(self) -> None:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(10)

        info = QPlainTextEdit()
        info.setReadOnly(True)
        info.setPlainText(
            f"【{APP_NAME} · 零后门与隐私安全声明】\n\n"
            "1. 默认语音识别 100% 本机离线运行：\n"
            "   - 默认使用官方 k2-fsa/sherpa-onnx 导出的纯权重文件（model.int8.onnx + tokens.txt），\n"
            "     不加载任何可执行 pickle/pt 权重，录音只在内存中处理，绝不上传第三方云端。\n"
            "   - 仅当你主动在「热键与引擎」切换为云端 ASR 引擎时，才会向你填写的 ASR Base URL 发送音频。\n\n"
            "2. 外连白名单严格锁死：\n"
            "   - 源码中无任何遥测、埋点、崩溃上报、账号系统或静默自动更新。\n"
            "   - 唯一可能产生的网络请求，是你主动配置的云端 ASR 或「AI 口语整理」Base URL；\n"
            "     使用默认本机 SenseVoice 且关闭云端 AI 整理（或改用本机 Ollama）后，本软件为 0 外连纯离线软件。\n\n"
            "3. 非键盘记录器设计：\n"
            "   - 全局热键使用 Python 标准库 ctypes 调用 Win32 WH_KEYBOARD_LL，\n"
            "     仅判断你设定的触发键和 Esc，绝不记录、缓存或输出任何其他按键。\n\n"
            "4. 本机密钥账号级物理隔离：\n"
            "   - 你填写的 API Key 通过 Windows DPAPI（CurrentUser 当前用户作用域）加密，\n"
            "     单独存放在你个人 Windows 账号目录下的独立保险箱，软件文件夹内零密钥残留。\n"
            "   - 直接把整个软件文件夹打包/拷贝给别人使用时，绝对不会带上你的 API Key。\n\n"
            f"本地数据目录：{DATA_DIR}\n"
            f"账号独立密钥保险箱：{get_user_secrets_file()}\n"
            f"本地模型目录：{self._cfg.model_dir}\n\n"
            "开源维护：千面人生 / 千面工坊 (qianmianlife.com)\n"
            "开源仓库：github.com/qianmianlife/qianmian-voice\n"
        )
        layout.addWidget(info, 1)

        open_row = QHBoxLayout()
        open_data_btn = QPushButton("打开本地 data 文件夹")
        open_data_btn.clicked.connect(lambda: os.startfile(str(DATA_DIR)))
        open_src_btn = QPushButton("打开全部源码目录（可随时自查）")
        open_src_btn.clicked.connect(lambda: os.startfile(str(Path(__file__).resolve().parents[1])))
        open_row.addWidget(open_data_btn)
        open_row.addWidget(open_src_btn)
        open_row.addStretch(1)
        layout.addLayout(open_row)

        self.tabs.addTab(tab, "安全与透明")

    # ------------------------------------------------------------------
    # Data binding & actions
    # ------------------------------------------------------------------
    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.Wheel and isinstance(obj, (QComboBox, QSpinBox, QDoubleSpinBox)):
            event.ignore()
            return True
        return super().eventFilter(obj, event)

    def _populate_microphones(self) -> None:
        current_data = self.mic_combo.currentData() if self.mic_combo.count() else self._cfg.audio_device_index
        self.mic_combo.clear()
        self.mic_combo.addItem("跟随 Windows 系统默认麦克风（推荐）", None)
        for idx, name in list_input_devices():
            self.mic_combo.addItem(name, idx)
        for i in range(self.mic_combo.count()):
            if self.mic_combo.itemData(i) == current_data:
                self.mic_combo.setCurrentIndex(i)
                break

    def _load_values_into_ui(self) -> None:
        cfg = self._cfg
        self.custom_hotkey_edit.setText(cfg.hotkey)
        matched_preset = False
        for i in range(self.hotkey_combo.count()):
            if self.hotkey_combo.itemData(i) == cfg.hotkey:
                self.hotkey_combo.blockSignals(True)
                self.hotkey_combo.setCurrentIndex(i)
                self.hotkey_combo.blockSignals(False)
                matched_preset = True
                break
        if not matched_preset:
            self.hotkey_combo.blockSignals(True)
            self.hotkey_combo.setCurrentIndex(-1)
            self.hotkey_combo.blockSignals(False)

        self.trigger_mode_combo.setCurrentIndex(0 if cfg.trigger_mode == "toggle" else 1)
        self.chk_cmd_enabled.setChecked(cfg.command_mode_enabled)
        self.chk_cmd_empty_gen.setChecked(cfg.command_allow_empty_generate)
        self.cmd_hotkey_edit.setText(cfg.command_hotkey)
        matched_cmd = False
        for i in range(self.cmd_hotkey_combo.count()):
            if self.cmd_hotkey_combo.itemData(i) == cfg.command_hotkey:
                self.cmd_hotkey_combo.blockSignals(True)
                self.cmd_hotkey_combo.setCurrentIndex(i)
                self.cmd_hotkey_combo.blockSignals(False)
                matched_cmd = True
                break
        if not matched_cmd:
            self.cmd_hotkey_combo.blockSignals(True)
            self.cmd_hotkey_combo.setCurrentIndex(-1)
            self.cmd_hotkey_combo.blockSignals(False)
        self._populate_microphones()

        self.asr_provider_combo.blockSignals(True)
        for i in range(self.asr_provider_combo.count()):
            if self.asr_provider_combo.itemData(i) == cfg.asr_provider:
                self.asr_provider_combo.setCurrentIndex(i)
                break
        self.asr_provider_combo.blockSignals(False)
        self.asr_base_url_edit.setText(cfg.asr_base_url)
        self.asr_model_edit.setText(cfg.asr_model)
        self.asr_api_key_edit.setText(cfg.asr_api_key)
        self.cloud_asr_panel.setVisible(cfg.asr_provider != "local_sensevoice")

        for i in range(self.lang_combo.count()):
            if self.lang_combo.itemData(i) == cfg.asr_language:
                self.lang_combo.setCurrentIndex(i)
                break
        self.threads_spin.setValue(cfg.asr_num_threads)
        self.chk_simplified.setChecked(cfg.convert_to_simplified)
        self.chk_itn.setChecked(cfg.enable_chinese_itn)
        self.chk_spacing.setChecked(cfg.enable_zh_en_spacing)
        self.chk_hotwords.setChecked(cfg.enable_phoneme_hotwords)
        self.chk_filler_clean.setChecked(cfg.enable_local_filler_cleanup)
        self.hw_thresh_spin.setValue(cfg.hotword_threshold)
        for i in range(self.punc_policy_combo.count()):
            if self.punc_policy_combo.itemData(i) == cfg.strip_trailing_period:
                self.punc_policy_combo.setCurrentIndex(i)
                break
        for i in range(self.input_method_combo.count()):
            if self.input_method_combo.itemData(i) == cfg.input_method:
                self.input_method_combo.setCurrentIndex(i)
                break
        self.chk_sounds.setChecked(cfg.play_sounds)
        self.chk_pill.setChecked(cfg.floating_pill_enabled)
        self.chk_restore_clip.setChecked(cfg.restore_clipboard)
        self.chk_autostart.setChecked(self._is_autostart_fn())

        # LLM tab
        self.chk_llm_enabled.setChecked(cfg.llm_enabled)
        self.llm_min_chars_spin.setValue(max(0, int(cfg.llm_min_chars)))
        self.provider_combo.blockSignals(True)
        for i in range(self.provider_combo.count()):
            if self.provider_combo.itemData(i) == cfg.llm_provider:
                self.provider_combo.setCurrentIndex(i)
                break
        self.provider_combo.blockSignals(False)
        self.base_url_edit.setText(cfg.llm_base_url)
        self.model_edit.setText(cfg.llm_model)
        self.api_key_edit.setText(cfg.llm_api_key)

        has_backup = bool((cfg.llm_backup_provider or "").strip())
        self.chk_backup_llm.blockSignals(True)
        self.chk_backup_llm.setChecked(has_backup)
        self.chk_backup_llm.blockSignals(False)
        self.backup_api_box.setVisible(has_backup)
        bak_provider = (cfg.llm_backup_provider or "").strip() or (
            "gemini" if cfg.llm_provider == "siliconflow" else "siliconflow"
        )
        self.backup_provider_combo.blockSignals(True)
        for i in range(self.backup_provider_combo.count()):
            if self.backup_provider_combo.itemData(i) == bak_provider:
                self.backup_provider_combo.setCurrentIndex(i)
                break
        self.backup_provider_combo.blockSignals(False)
        if has_backup:
            self.backup_base_url_edit.setText(cfg.llm_backup_base_url)
            self.backup_model_edit.setText(cfg.llm_backup_model)
            self.backup_api_key_edit.setText(cfg.llm_backup_api_key)
        else:
            preset = LLM_PROVIDER_PRESETS.get(bak_provider, {})
            self.backup_base_url_edit.setText(preset.get("base_url", ""))
            self.backup_model_edit.setText(preset.get("model", ""))
            self.backup_api_key_edit.clear()
        for i in range(self.style_combo.count()):
            if self.style_combo.itemData(i) == cfg.llm_style:
                self.style_combo.setCurrentIndex(i)
                break
        self.chk_app_hint.setChecked(cfg.llm_app_context_hint)
        self.custom_prompt_edit.setPlainText(cfg.llm_custom_prompt)

        # Hotwords tab
        if HOTWORDS_FILE.exists():
            self.hotwords_edit.setPlainText(HOTWORDS_FILE.read_text(encoding="utf-8"))
        if HOT_RULES_FILE.exists():
            self.hot_rules_edit.setPlainText(HOT_RULES_FILE.read_text(encoding="utf-8"))
        self._reload_pending_ai_candidates()

        # History tab
        self.chk_save_history.setChecked(cfg.save_history)
        self._reload_history_list()

    def _on_hotkey_preset_changed(self, idx: int) -> None:
        code = self.hotkey_combo.itemData(idx)
        if code:
            self.custom_hotkey_edit.setText(str(code))

    def _on_custom_hotkey_captured(self, spec: str) -> None:
        self.custom_hotkey_edit.setText(spec)
        self.hotkey_combo.blockSignals(True)
        matched = False
        for i in range(self.hotkey_combo.count()):
            if self.hotkey_combo.itemData(i) == spec:
                self.hotkey_combo.setCurrentIndex(i)
                matched = True
                break
        if not matched:
            self.hotkey_combo.setCurrentIndex(-1)
        self.hotkey_combo.blockSignals(False)

    def _on_cmd_hotkey_preset_changed(self, idx: int) -> None:
        code = self.cmd_hotkey_combo.itemData(idx)
        if code:
            self.cmd_hotkey_edit.setText(str(code))

    def _on_custom_cmd_hotkey_captured(self, spec: str) -> None:
        self.cmd_hotkey_edit.setText(spec)
        self.cmd_hotkey_combo.blockSignals(True)
        matched = False
        for i in range(self.cmd_hotkey_combo.count()):
            if self.cmd_hotkey_combo.itemData(i) == spec:
                self.cmd_hotkey_combo.setCurrentIndex(i)
                matched = True
                break
        if not matched:
            self.cmd_hotkey_combo.setCurrentIndex(-1)
        self.cmd_hotkey_combo.blockSignals(False)

    def _on_asr_provider_changed(self, idx: int) -> None:
        provider = str(self.asr_provider_combo.itemData(idx) or "local_sensevoice")
        is_cloud = provider != "local_sensevoice"
        self.cloud_asr_panel.setVisible(is_cloud)
        preset = ASR_PROVIDER_PRESETS.get(provider, {})
        if provider not in ("custom", "local_sensevoice"):
            self.asr_base_url_edit.setText(preset.get("base_url", ""))
            self.asr_model_edit.setText(preset.get("model", ""))

    def _on_provider_changed(self, idx: int) -> None:
        provider = str(self.provider_combo.itemData(idx) or "custom")
        preset = LLM_PROVIDER_PRESETS.get(provider, {})
        if provider != "custom":
            self.base_url_edit.setText(preset.get("base_url", ""))
            self.model_edit.setText(preset.get("model", ""))

    def _on_backup_llm_toggled(self, checked: bool) -> None:
        self.backup_api_box.setVisible(checked)

    def _on_backup_provider_changed(self, idx: int) -> None:
        provider = str(self.backup_provider_combo.itemData(idx) or "custom")
        preset = LLM_PROVIDER_PRESETS.get(provider, {})
        if provider != "custom":
            self.backup_base_url_edit.setText(preset.get("base_url", ""))
            self.backup_model_edit.setText(preset.get("model", ""))

    def _build_candidate_config(self) -> AppConfig:
        return AppConfig(
            hotkey=self.custom_hotkey_edit.text().strip().lower() or "both_alt",
            trigger_mode=str(self.trigger_mode_combo.currentData() or "toggle"),
            command_mode_enabled=self.chk_cmd_enabled.isChecked(),
            command_hotkey=self.cmd_hotkey_edit.text().strip().lower() or "ctrl+alt",
            command_allow_empty_generate=self.chk_cmd_empty_gen.isChecked(),
            play_sounds=self.chk_sounds.isChecked(),
            input_method=str(self.input_method_combo.currentData() or "clipboard"),
            restore_clipboard=self.chk_restore_clip.isChecked(),
            paste_delay_ms=self._cfg.paste_delay_ms,
            tail_pad_ms=self._cfg.tail_pad_ms,
            max_recording_sec=self._cfg.max_recording_sec,
            asr_provider=str(self.asr_provider_combo.currentData() or "local_sensevoice"),
            asr_base_url=self.asr_base_url_edit.text().strip(),
            asr_model=self.asr_model_edit.text().strip(),
            asr_api_key=self.asr_api_key_edit.text().strip(),
            asr_timeout_sec=self._cfg.asr_timeout_sec,
            asr_language=str(self.lang_combo.currentData() or "auto"),
            asr_num_threads=int(self.threads_spin.value()),
            audio_device_index=self.mic_combo.currentData(),
            model_dir=self._cfg.model_dir,
            convert_to_simplified=self.chk_simplified.isChecked(),
            enable_chinese_itn=self.chk_itn.isChecked(),
            enable_zh_en_spacing=self.chk_spacing.isChecked(),
            enable_phoneme_hotwords=self.chk_hotwords.isChecked(),
            enable_local_filler_cleanup=self.chk_filler_clean.isChecked(),
            strip_trailing_period=str(self.punc_policy_combo.currentData() or "single"),
            hotword_threshold=float(self.hw_thresh_spin.value()),
            hotword_similar_threshold=max(0.50, float(self.hw_thresh_spin.value()) - 0.20),
            llm_enabled=self.chk_llm_enabled.isChecked(),
            llm_min_chars=int(self.llm_min_chars_spin.value()),
            llm_provider=str(self.provider_combo.currentData() or "custom"),
            llm_base_url=self.base_url_edit.text().strip(),
            llm_model=self.model_edit.text().strip(),
            llm_api_key=self.api_key_edit.text().strip(),
            llm_backup_provider=str(self.backup_provider_combo.currentData() or "custom") if self.chk_backup_llm.isChecked() else "",
            llm_backup_base_url=self.backup_base_url_edit.text().strip() if self.chk_backup_llm.isChecked() else "",
            llm_backup_model=self.backup_model_edit.text().strip() if self.chk_backup_llm.isChecked() else "",
            llm_backup_api_key=self.backup_api_key_edit.text().strip() if self.chk_backup_llm.isChecked() else "",
            llm_style=str(self.style_combo.currentData() or "natural"),
            llm_custom_prompt=self.custom_prompt_edit.toPlainText().strip(),
            llm_timeout_sec=self._cfg.llm_timeout_sec,
            llm_app_context_hint=self.chk_app_hint.isChecked(),
            save_history=self.chk_save_history.isChecked(),
            max_history_items=self._cfg.max_history_items,
            floating_pill_enabled=self.chk_pill.isChecked(),
        )

    def _set_test_status(self, text: str, color: str = "#A99D98") -> None:
        self.test_status_label.setTextFormat(Qt.TextFormat.PlainText)
        self.test_status_label.setStyleSheet(f"color: {color}; font-size: 12px;")
        self.test_status_label.setText(text)

    def _run_llm_test(self) -> None:
        candidate = self._build_candidate_config()
        self.test_llm_btn.setEnabled(False)
        self._set_test_status("正在向你配置的接口发送测试句，请稍候...")

        def _worker() -> None:
            ok, msg = self._polisher.test_connection(candidate)
            self.test_finished.emit(ok, msg)

        threading.Thread(target=_worker, daemon=True, name="llm-test").start()

    def _on_llm_test_result(self, ok: bool, msg: str) -> None:
        self.test_llm_btn.setEnabled(True)
        self._set_test_status(msg, "#86D6BC" if ok else "#EF91A2")

    def _run_backup_llm_test(self) -> None:
        bak_cfg = self._build_candidate_config().backup_llm_config() or AppConfig(
            llm_enabled=True,
            llm_provider=str(self.backup_provider_combo.currentData() or "custom"),
            llm_base_url=self.backup_base_url_edit.text().strip(),
            llm_model=self.backup_model_edit.text().strip(),
            llm_api_key=self.backup_api_key_edit.text().strip(),
        )
        self.test_backup_llm_btn.setEnabled(False)
        self.backup_status_label.setTextFormat(Qt.TextFormat.PlainText)
        self.backup_status_label.setStyleSheet("color: #A99D98; font-size: 12px;")
        self.backup_status_label.setText("正在向备用接口发送测试句，请稍候...")

        def _worker() -> None:
            ok, msg = self._polisher.test_connection(bak_cfg)
            self.backup_test_finished.emit(ok, msg)

        threading.Thread(target=_worker, daemon=True, name="llm-backup-test").start()

    def _on_backup_llm_test_result(self, ok: bool, msg: str) -> None:
        self.test_backup_llm_btn.setEnabled(True)
        self.backup_status_label.setTextFormat(Qt.TextFormat.PlainText)
        self.backup_status_label.setStyleSheet(f"color: {'#86D6BC' if ok else '#EF91A2'}; font-size: 12px;")
        self.backup_status_label.setText(msg)

    def _run_ollama_detect(self) -> None:
        self.detect_ollama_btn.setEnabled(False)
        self.ollama_help_widget.setVisible(False)
        self._set_test_status("正在探测本机 127.0.0.1:11434 Ollama 服务...")

        def _worker() -> None:
            status, models = probe_local_ollama()
            self.ollama_detected.emit(status, models)

        threading.Thread(target=_worker, daemon=True, name="ollama-detect").start()

    def _on_ollama_detected(self, status: str, models: list) -> None:
        self.detect_ollama_btn.setEnabled(True)
        if status == "no_models":
            self._set_test_status(
                f"已检测到本机 Ollama 正在运行，但尚未下载任何模型。请在终端运行「{OLLAMA_DEFAULT_PULL_CMD}」后重新探测。",
                "#EBD0A7",
            )
            self.ollama_copy_cmd_btn.setVisible(True)
            self.ollama_help_widget.setVisible(True)
            return
        if status != "ok" or not models:
            self._set_test_status(
                "未检测到运行中的本机 Ollama（127.0.0.1:11434）。不影响你当前使用的云端接口；如未安装或未启动，可点击下方查看配置提醒与官网下载。",
                "#EBD0A7",
            )
            self.ollama_copy_cmd_btn.setVisible(False)
            self.ollama_help_widget.setVisible(True)
            return
        self.ollama_help_widget.setVisible(False)
        for i in range(self.provider_combo.count()):
            if self.provider_combo.itemData(i) == "ollama":
                self.provider_combo.setCurrentIndex(i)
                break
        self.base_url_edit.setText("http://127.0.0.1:11434/v1")
        self.model_edit.setText(str(models[0]))
        self.api_key_edit.clear()
        self.chk_llm_enabled.setChecked(True)
        self._set_test_status(
            f"检测到本机 Ollama 模型：{', '.join(str(m) for m in models[:5])}（已自动填入 {models[0]}，保存即生效 0 费用离线 AI 整理）",
            "#86D6BC",
        )

    def _show_ollama_guide_dialog(self) -> None:
        ram_gb, free_gb = get_system_hardware_summary()
        if ram_gb >= 15.0 and free_gb >= 10.0:
            verdict = f"本机体检（内存约 {ram_gb:.1f} GB / 用户盘剩余 {free_gb:.1f} GB）：配置充足，可尝试轻量模型（qwen2.5:3b）或中等模型（qwen2.5:7b）。"
        elif ram_gb >= 7.5 and free_gb >= 6.0:
            verdict = f"本机体检（内存约 {ram_gb:.1f} GB / 用户盘剩余 {free_gb:.1f} GB）：仅建议轻量模型（qwen2.5:1.5b 或 3b）；若无独立显卡，纯 CPU 润色会偏慢，日常更推荐免费云端接口。"
        elif ram_gb > 0:
            verdict = f"本机体检（内存约 {ram_gb:.1f} GB / 用户盘剩余 {free_gb:.1f} GB）：内存或磁盘空间偏紧，不建议安装本机 Ollama，建议直接使用免费云端接口（如硅基流动或 Google AI Studio）。"
        else:
            verdict = "未能自动读取本机内存与磁盘空间，请自行确认：轻量模型建议 8 GB 以上内存，用户盘至少预留 6 GB 空间。"

        box = QMessageBox(self)
        box.setWindowTitle("本机 Ollama 安装前提醒与卸载说明")
        box.setStyleSheet(DARK_QSS)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(
            f"{verdict}\n\n"
            "1. 是否需要安装：\n"
            "   软件自带的「本地语音转写」已免费离线；Ollama 仅负责「离线 AI 润色」。\n"
            "   如果不是必须彻底断网，普通用户用免费云端接口通常更轻、更快、更准。\n\n"
            "2. 体积与配置：\n"
            "   主程序与运行组件约几百 MB 到几 GB，加上至少 1 个本地模型（qwen2.5:3b 约 2 GB，\n"
            "   qwen2.5:7b 约 4.7 GB），默认保存在当前用户盘。\n\n"
            "3. 安全安装方式：\n"
            "   为守住零后门承诺，本软件不静默下载或执行安装包。点击下方按钮将打开浏览器前往\n"
            "   Ollama 官方 Windows 下载页；装好后在终端运行「ollama run qwen2.5:3b」，再回来点探测。\n\n"
            "4. 两步彻底卸载：\n"
            "   ① 在 Windows「设置 → 应用 → 安装的应用」中一键卸载 Ollama 主程序；\n"
            "   ② 若模型文件残留占用空间，点击下方「打开模型目录」删除 models 文件夹即可。"
        )
        dl_btn = box.addButton("前往 Ollama 官网下载", QMessageBox.ButtonRole.AcceptRole)
        dir_btn = box.addButton("打开模型目录（卸载清理）", QMessageBox.ButtonRole.ActionRole)
        box.addButton("暂不安装", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        clicked = box.clickedButton()
        if clicked == dl_btn:
            QDesktopServices.openUrl(QUrl(OLLAMA_DOWNLOAD_URL))
        elif clicked == dir_btn:
            self._open_ollama_models_dir()

    def _copy_ollama_pull_cmd(self) -> None:
        self._copy_text(OLLAMA_DEFAULT_PULL_CMD)
        self._set_test_status(f"已复制命令：{OLLAMA_DEFAULT_PULL_CMD}（在终端粘贴运行后重新探测）", "#86D6BC")

    def _open_ollama_models_dir(self) -> None:
        ollama_dir = Path.home() / ".ollama"
        target = ollama_dir / "models" if (ollama_dir / "models").exists() else ollama_dir
        if target.exists():
            os.startfile(str(target))
        else:
            self._set_test_status("本机尚未生成 Ollama 模型目录（无需清理）。", "#A99D98")

    def _reload_history_list(self) -> None:
        self._history_entries = load_history()
        self.history_list.clear()
        for entry in self._history_entries:
            mode = "AI整理" if entry.used_llm else "本地直出"
            timing = f"ASR {entry.asr_ms}ms" + (f" + AI {entry.llm_ms}ms" if entry.used_llm else "")
            preview = entry.final_text.replace("\n", " ")[:48]
            item = QListWidgetItem(f"[{entry.timestamp[5:16]}] ({mode} · {timing})  {preview}")
            self.history_list.addItem(item)
        if self._history_entries:
            self.history_list.setCurrentRow(0)
        else:
            self.hist_final_view.clear()
            self.hist_raw_view.clear()
        self._refresh_learn_status()

    def _reload_pending_ai_candidates(self, message: str = "") -> None:
        self.pending_hw_list.clear()
        candidates = get_pending_ai_hotword_candidates(
            existing_hotwords=self.hotwords_edit.toPlainText()
        )
        for old, new, count in candidates:
            item = QListWidgetItem(f"{old}  →  {new}    （AI 已纠偏 {count} 次）")
            item.setData(Qt.ItemDataRole.UserRole, (old, new))
            self.pending_hw_list.addItem(item)
        has_items = bool(candidates)
        if has_items:
            self.pending_hw_list.setCurrentRow(0)
        self.approve_hw_btn.setEnabled(has_items)
        self.ignore_hw_btn.setEnabled(has_items)
        if message:
            self.pending_hw_status.setText(message)
        elif has_items:
            self.pending_hw_status.setText(f"共 {len(candidates)} 条待确认候选（选中后点击加入或忽略）。")
        else:
            self.pending_hw_status.setText("暂无待审核候选；AI 自动纠偏满 2 次会先供 AI 参考，满 3 次自动出现在这里。")

    def _approve_pending_hotword(self) -> None:
        item = self.pending_hw_list.currentItem()
        pair = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        if not pair:
            return
        old, new = pair
        self.hotwords_edit.setPlainText(append_hotword_alias(self.hotwords_edit.toPlainText(), new, old))
        disk_text = HOTWORDS_FILE.read_text(encoding="utf-8") if HOTWORDS_FILE.exists() else ""
        HOTWORDS_FILE.write_text(append_hotword_alias(disk_text, new, old), encoding="utf-8")
        resolve_ai_hotword_candidate(old, new)
        if self._on_hotwords_changed:
            self._on_hotwords_changed()
        self._reload_pending_ai_candidates(f"已加入离线热词并生效：{new} | {old}")
        self._refresh_learn_status()

    def _ignore_pending_hotword(self) -> None:
        item = self.pending_hw_list.currentItem()
        pair = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        if not pair:
            return
        old, new = pair
        resolve_ai_hotword_candidate(old, new)
        self._reload_pending_ai_candidates(f"已忽略：{old} → {new}（不再提示）")
        self._refresh_learn_status()

    def _refresh_learn_status(self, message: str = "") -> None:
        if message:
            self.learn_status_label.setText(message)
            return
        manual = get_learned_llm_terms()
        ai_auto = get_ai_learned_llm_terms()
        merged = list(dict.fromkeys(manual + ai_auto))
        sample = f"（如：{'、'.join(merged[:5])}）" if merged else ""
        self.learn_status_label.setText(
            f"已收录 AI 高频词：{len(merged)} 个（手动 {len(manual)} / AI 自动 {len(ai_auto)}）{sample} · 仅喂给 AI 语义参考，不做硬替换。"
        )

    def _save_history_correction(self) -> None:
        row = self.history_list.currentRow()
        if not (0 <= row < len(self._history_entries)):
            self._refresh_learn_status("请先在上方列表选中一条记录。")
            return
        entry = self._history_entries[row]
        old_text = entry.final_text
        new_text = self.hist_final_view.toPlainText().strip()
        if not new_text or new_text == old_text.strip():
            self._refresh_learn_status("未检测到文本改动。")
            return
        if not update_history_final_text(row, new_text):
            self._refresh_learn_status("记录已变化，请先点击「刷新」后再试。")
            return
        entry.final_text = new_text
        mode = "AI整理" if entry.used_llm else "本地直出"
        timing = f"ASR {entry.asr_ms}ms" + (f" + AI {entry.llm_ms}ms" if entry.used_llm else "")
        item = self.history_list.item(row)
        if item is not None:
            item.setText(f"[{entry.timestamp[5:16]}] ({mode} · {timing})  {new_text.replace(chr(10), ' ')[:48]}")
        updated, promoted = record_manual_correction(old_text, new_text)
        if promoted:
            self._refresh_learn_status(f"已保存并收录至 AI 高频词表：{'、'.join(promoted)}（下次 AI 整理自动优先参考）。")
        elif updated:
            parts = "、".join(f"{t} ({c} 次)" if c >= 2 else f"{t} ({c}/2)" for t, c in updated[:4])
            self._refresh_learn_status(f"已保存纠正并计数：{parts}（满 2 次按频次优先进入 AI 词表）。")
        else:
            self._refresh_learn_status("已保存修改后的文本（本次未提取到 2~16 字独立目标词）。")

    def _clear_learned_clicked(self) -> None:
        reply = QMessageBox.question(self, "重置学习词", "确认清空所有手动纠正计数、AI 自动统计词与待审核热词候选吗？")
        if reply == QMessageBox.StandardButton.Yes:
            clear_learned_terms()
            clear_ai_corrections()
            self._reload_pending_ai_candidates()
            self._refresh_learn_status("已清空全部学习词与待审核候选。")

    def _on_history_selected(self, row: int) -> None:
        if 0 <= row < len(self._history_entries):
            e = self._history_entries[row]
            self.hist_final_view.setPlainText(e.final_text)
            raw_display = e.raw_text
            if e.hotword_hits:
                raw_display += f"\n\n[命中热词] {', '.join(e.hotword_hits)}"
            self.hist_raw_view.setPlainText(raw_display)

    def _clear_history_clicked(self) -> None:
        reply = QMessageBox.question(self, "清空记录", "确认清空所有本地语音历史记录吗？")
        if reply == QMessageBox.StandardButton.Yes:
            clear_history()
            self._reload_history_list()

    def _copy_text(self, text: str) -> None:
        if text:
            QGuiApplication.clipboard().setText(text)

    def _apply_current_settings(self) -> bool:
        new_cfg = self._build_candidate_config()
        hotwords = self.hotwords_edit.toPlainText()
        hot_rules = self.hot_rules_edit.toPlainText()
        autostart = self.chk_autostart.isChecked()
        try:
            self._on_save(new_cfg, hotwords, hot_rules, autostart)
        except Exception as exc:
            QMessageBox.warning(self, "保存失败", f"未能保存设置：{exc}")
            return False
        self._cfg = new_cfg
        return True

    def _save_settings_only(self) -> None:
        if self._apply_current_settings():
            self.status_hint.setStyleSheet("color: #86D6BC; font-size: 12px;")
            self.status_hint.setText("已保存并立即生效（窗口保持打开，可继续修改其他页面）。")

    def _save_and_close(self) -> None:
        if self._apply_current_settings():
            self.accept()

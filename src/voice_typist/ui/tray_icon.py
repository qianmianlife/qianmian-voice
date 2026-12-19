"""Native Windows System Tray icon and quick-control menu for VoiceTypist (声匣)."""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QAction, QActionGroup, QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from ..config import APP_NAME, AppConfig, POLISH_STYLES


def build_tray_icon(state: str = "idle") -> QIcon:
    """Paint a crisp high-DPI obsidian & champagne-gold microphone tray icon."""
    size = 64
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    painter.setPen(QPen(QColor(235, 208, 167, 190), 3.0))
    painter.setBrush(QColor(16, 11, 28))
    painter.drawRoundedRect(QRectF(4, 4, 56, 56), 16, 16)

    mic_color = {
        "recording": QColor(134, 214, 188),
        "command": QColor(191, 162, 224),
        "processing": QColor(235, 208, 167),
        "error": QColor(239, 145, 162),
    }.get(state, QColor(235, 208, 167))

    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(mic_color)
    painter.drawRoundedRect(QRectF(25, 14, 14, 22), 7, 7)

    arc_pen = QPen(mic_color, 3.6)
    arc_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    painter.setPen(arc_pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawArc(QRectF(18, 20, 28, 24), 0, -180 * 16)
    painter.drawLine(32, 44, 32, 50)
    painter.drawLine(24, 50, 40, 50)

    if state in ("recording", "command"):
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(mic_color)
        painter.drawEllipse(QRectF(46, 8, 11, 11))

    painter.end()
    return QIcon(pm)


class VoiceTrayController:
    """Manages QSystemTrayIcon and synced quick actions."""

    def __init__(
        self,
        cfg: AppConfig,
        *,
        on_toggle_record: Callable[[], None],
        on_copy_last: Callable[[], None],
        on_quick_add_hotword: Callable[[], None],
        on_open_settings: Callable[[int], None],
        on_toggle_llm: Callable[[bool], None],
        on_select_style: Callable[[str], None],
        on_toggle_autostart: Callable[[bool], None],
        on_restart: Callable[[], None],
        on_quit: Callable[[], None],
        is_autostart_fn: Callable[[], bool],
    ) -> None:
        self._cfg = cfg
        self._icon_idle = build_tray_icon("idle")
        self._icon_recording = build_tray_icon("recording")
        self._icon_command = build_tray_icon("command")
        self._icon_processing = build_tray_icon("processing")

        self.tray = QSystemTrayIcon(self._icon_idle)
        self.tray.setToolTip(f"{APP_NAME}\n按 {cfg.hotkey} 切换语音输入")

        menu = QMenu()
        self._menu = menu

        self.act_record = QAction("开始录音", menu)
        self.act_record.triggered.connect(on_toggle_record)
        menu.addAction(self.act_record)

        act_copy_last = QAction("复制上一条结果", menu)
        act_copy_last.triggered.connect(on_copy_last)
        menu.addAction(act_copy_last)

        act_quick_hw = QAction("快加纠错热词...", menu)
        act_quick_hw.triggered.connect(on_quick_add_hotword)
        menu.addAction(act_quick_hw)
        menu.addSeparator()

        self.act_llm = QAction("AI 口语整理", menu)
        self.act_llm.setCheckable(True)
        self.act_llm.setChecked(cfg.llm_enabled)
        self.act_llm.toggled.connect(on_toggle_llm)
        menu.addAction(self.act_llm)

        style_menu = QMenu("整理风格", menu)
        self._style_menu = style_menu
        self._style_group = QActionGroup(style_menu)
        self._style_actions: dict[str, QAction] = {}
        for key, meta in POLISH_STYLES.items():
            act = QAction(meta["label"], style_menu)
            act.setCheckable(True)
            act.setChecked(cfg.llm_style == key)
            act.triggered.connect(lambda checked, k=key: checked and on_select_style(k))
            self._style_group.addAction(act)
            style_menu.addAction(act)
            self._style_actions[key] = act
        menu.addMenu(style_menu)
        menu.addSeparator()

        act_settings = QAction("设置与 AI 接口...", menu)
        act_settings.triggered.connect(lambda: on_open_settings(0))
        menu.addAction(act_settings)

        act_hotwords = QAction("管理专属热词库...", menu)
        act_hotwords.triggered.connect(lambda: on_open_settings(2))
        menu.addAction(act_hotwords)

        act_history = QAction("最近转写记录...", menu)
        act_history.triggered.connect(lambda: on_open_settings(3))
        menu.addAction(act_history)
        menu.addSeparator()

        self.act_autostart = QAction("开机自启动", menu)
        self.act_autostart.setCheckable(True)
        self.act_autostart.setChecked(is_autostart_fn())
        self.act_autostart.toggled.connect(on_toggle_autostart)
        menu.addAction(self.act_autostart)
        menu.addSeparator()

        act_restart = QAction("重启声匣", menu)
        act_restart.triggered.connect(on_restart)
        menu.addAction(act_restart)

        act_quit = QAction("退出声匣", menu)
        act_quit.triggered.connect(on_quit)
        menu.addAction(act_quit)

        self.tray.setContextMenu(menu)
        self.tray.activated.connect(
            lambda reason: on_open_settings(0)
            if reason == QSystemTrayIcon.ActivationReason.DoubleClick
            else None
        )
        self.tray.show()

    def set_state(self, state: str) -> None:
        if state == "recording":
            self.tray.setIcon(self._icon_recording)
            self.act_record.setText("结束录音并上屏")
        elif state == "command":
            self.tray.setIcon(self._icon_command)
            self.act_record.setText("结束指令并改写")
        elif state == "processing":
            self.tray.setIcon(self._icon_processing)
            self.act_record.setText("正在处理中...")
        else:
            self.tray.setIcon(self._icon_idle)
            self.act_record.setText("开始录音")

    def sync_config(self, cfg: AppConfig, autostart_enabled: bool) -> None:
        self._cfg = cfg
        mode_note = "AI整理已就绪" if cfg.is_llm_ready() else "纯本地免费模式"
        cmd_note = f" | 改写：{cfg.command_hotkey}" if cfg.command_mode_enabled else ""
        self.tray.setToolTip(f"{APP_NAME}（{mode_note}）\n输入：{cfg.hotkey}{cmd_note}")
        self.act_llm.blockSignals(True)
        self.act_llm.setChecked(cfg.llm_enabled)
        self.act_llm.blockSignals(False)
        for key, act in self._style_actions.items():
            act.blockSignals(True)
            act.setChecked(cfg.llm_style == key)
            act.blockSignals(False)
        self.act_autostart.blockSignals(True)
        self.act_autostart.setChecked(autostart_enabled)
        self.act_autostart.blockSignals(False)

    def notify(self, title: str, message: str) -> None:
        self.tray.showMessage(title, message, self._icon_idle, 2500)

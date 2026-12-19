"""Non-activating obsidian-glass floating waveform capsule HUD (Typeless / Dynamic Island style).

Upgrades in v1.1:
- Follows whichever monitor currently holds the active foreground window (dual-monitor ready).
- Smooth fade-in (110ms) and fade-out (160ms) opacity transitions.
- Subtle clickable ✓ (finish & paste) and ✕ (cancel) micro-buttons during recording,
  strictly preserving WS_EX_NOACTIVATE so clicks never steal focus from the target input box.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import math
import time

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QLinearGradient, QMouseEvent, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QApplication, QWidget

from ..win_injector import get_foreground_monitor_work_area

GWL_EXSTYLE = -20
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
WM_MOUSEACTIVATE = 0x0021
MA_NOACTIVATE = 3
HWND_TOPMOST = -1
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020


class FloatingPillWidget(QWidget):
    """Sleek bottom-center floating status & live audio waveform pill."""

    BAR_COUNT = 11
    finish_clicked = Signal()
    cancel_clicked = Signal()

    def __init__(self) -> None:
        super().__init__(
            None,
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setMouseTracking(True)

        self._state = "idle"
        self._label = ""
        self._sublabel = ""
        self._recording_started_at = 0.0
        self._target_level = 0.0
        self._bars = [0.12] * self.BAR_COUNT
        self._phase = 0.0
        self._hover_btn: str | None = None  # "finish" | "cancel" | None
        self._finish_rect = QRectF()
        self._cancel_rect = QRectF()

        self.setFixedSize(360, 54)
        self.setWindowOpacity(0.0)

        self._fade_anim = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._hiding_via_fade = False
        self._fade_anim.finished.connect(self._on_fade_finished)

        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(33)
        self._anim_timer.timeout.connect(self._tick_animation)

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self.hide_pill)

    def _apply_win32_noactivate(self) -> None:
        if QApplication.platformName() != "windows":
            return
        try:
            hwnd = int(self.winId())
            if not hwnd:
                return
            user32 = ctypes.windll.user32
            user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
            user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
            user32.SetWindowPos.argtypes = [
                wintypes.HWND,
                wintypes.HWND,
                ctypes.c_int,
                ctypes.c_int,
                ctypes.c_int,
                ctypes.c_int,
                ctypes.c_uint,
            ]
            style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            user32.SetWindowLongW(
                hwnd,
                GWL_EXSTYLE,
                style | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TOPMOST,
            )
            user32.SetWindowPos(
                hwnd,
                wintypes.HWND(HWND_TOPMOST),
                0,
                0,
                0,
                0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_FRAMECHANGED,
            )
        except Exception:
            pass

    def nativeEvent(self, event_type, message):
        if event_type in (b"windows_generic_MSG", "windows_generic_MSG"):
            try:
                if wintypes.MSG.from_address(int(message)).message == WM_MOUSEACTIVATE:
                    return True, MA_NOACTIVATE
            except (AttributeError, ValueError, TypeError):
                pass
        return super().nativeEvent(event_type, message)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._apply_win32_noactivate()

    def _resolve_target_screen_geometry(self):
        """Find Qt logical availableGeometry for the monitor containing the foreground window."""
        screens = QApplication.screens()
        phys = get_foreground_monitor_work_area()
        if phys and screens:
            p_left, p_top, p_right, p_bottom = phys
            p_cx = (p_left + p_right) / 2.0
            p_cy = (p_top + p_bottom) / 2.0
            for scr in screens:
                dpr = scr.devicePixelRatio() or 1.0
                g = scr.geometry()
                if (
                    g.left() * dpr <= p_cx <= (g.left() + g.width()) * dpr
                    and g.top() * dpr <= p_cy <= (g.top() + g.height()) * dpr
                ):
                    return scr.availableGeometry()
        cursor_scr = QApplication.screenAt(QCursor.pos())
        if cursor_scr is not None:
            return cursor_scr.availableGeometry()
        primary = QApplication.primaryScreen()
        return primary.availableGeometry() if primary is not None else None

    def _position_bottom_center(self) -> None:
        geo = self._resolve_target_screen_geometry()
        if geo is None:
            return
        x = geo.x() + (geo.width() - self.width()) // 2
        y = geo.y() + geo.height() - self.height() - 24
        self.move(x, y)

    def set_audio_level(self, level: float) -> None:
        self._target_level = max(0.0, min(1.0, float(level)))

    def show_state(
        self,
        state: str,
        label: str,
        *,
        sublabel: str = "",
        auto_hide_ms: int = 0,
    ) -> None:
        self._hide_timer.stop()
        self._hiding_via_fade = False
        self._hover_btn = None
        self._state = state
        self._label = label
        self._sublabel = sublabel
        is_rec = state in ("recording", "command_recording")
        if is_rec:
            self._recording_started_at = time.monotonic()
            self._target_level = 0.08
        elif state in ("loading", "transcribing", "polishing"):
            self._target_level = 0.35

        extra_w = 72 if is_rec else 0
        text_len = len(label) + len(sublabel)
        target_w = max(310, min(500, 170 + extra_w + text_len * 9))
        if target_w != self.width():
            self.setFixedWidth(target_w)

        self._position_bottom_center()
        was_visible = self.isVisible()
        if not was_visible:
            self.setWindowOpacity(0.0)
            self._apply_win32_noactivate()
            self.show()
            self._apply_win32_noactivate()

        if not was_visible or self.windowOpacity() < 0.95:
            self._fade_anim.stop()
            self._fade_anim.setDuration(110)
            self._fade_anim.setStartValue(self.windowOpacity())
            self._fade_anim.setEndValue(1.0)
            self._fade_anim.start()

        if state in ("loading", "recording", "command_recording", "transcribing", "polishing"):
            if not self._anim_timer.isActive():
                self._anim_timer.start()
        else:
            self._anim_timer.stop()

        if auto_hide_ms > 0:
            self._hide_timer.start(auto_hide_ms)

        self.update()

    def hide_pill(self) -> None:
        self._hide_timer.stop()
        if not self.isVisible():
            self._anim_timer.stop()
            self._state = "idle"
            return
        self._hiding_via_fade = True
        self._fade_anim.stop()
        self._fade_anim.setDuration(160)
        self._fade_anim.setStartValue(self.windowOpacity())
        self._fade_anim.setEndValue(0.0)
        self._fade_anim.start()

    def _on_fade_finished(self) -> None:
        if self._hiding_via_fade:
            self._hiding_via_fade = False
            self._anim_timer.stop()
            self._state = "idle"
            self.hide()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._state in ("recording", "command_recording"):
            pos = event.position()
            new_hover = None
            if self._finish_rect.contains(pos):
                new_hover = "finish"
            elif self._cancel_rect.contains(pos):
                new_hover = "cancel"
            if new_hover != self._hover_btn:
                self._hover_btn = new_hover
                self.setCursor(
                    Qt.CursorShape.PointingHandCursor
                    if new_hover is not None
                    else Qt.CursorShape.ArrowCursor
                )
                self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:
        if self._hover_btn is not None:
            self._hover_btn = None
            self.setCursor(Qt.CursorShape.ArrowCursor)
            self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if self._state in ("recording", "command_recording") and event.button() == Qt.MouseButton.LeftButton:
            pos = event.position()
            if self._finish_rect.contains(pos):
                self.finish_clicked.emit()
                return
            if self._cancel_rect.contains(pos):
                self.cancel_clicked.emit()
                return
        super().mousePressEvent(event)

    def _tick_animation(self) -> None:
        self._phase += 0.24
        if self._state in ("recording", "command_recording"):
            center = (self.BAR_COUNT - 1) / 2.0
            for i in range(self.BAR_COUNT):
                dist = abs(i - center) / max(1.0, center)
                envelope = 1.0 - 0.55 * dist
                wave = 0.5 + 0.5 * math.sin(self._phase * 1.45 + i * 0.72)
                desired = 0.14 + (0.14 + 0.86 * self._target_level) * envelope * (0.45 + 0.55 * wave)
                self._bars[i] = self._bars[i] * 0.55 + min(1.0, desired) * 0.45
            self._target_level *= 0.90
        else:
            for i in range(self.BAR_COUNT):
                wave = 0.5 + 0.5 * math.sin(self._phase * 1.1 + i * 0.55)
                self._bars[i] = 0.18 + 0.48 * wave
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        w = float(self.width())
        h = float(self.height())
        rect = QRectF(2.0, 2.0, w - 4.0, h - 4.0)
        radius = rect.height() / 2.0

        path = QPainterPath()
        path.addRoundedRect(rect, radius, radius)

        bg = QLinearGradient(0, 0, 0, h)
        bg.setColorAt(0.0, QColor(22, 24, 34, 238))
        bg.setColorAt(1.0, QColor(12, 13, 20, 246))
        painter.fillPath(path, bg)

        border_color = {
            "recording": QColor(52, 211, 153, 190),
            "command_recording": QColor(196, 152, 255, 215),
            "transcribing": QColor(235, 208, 167, 175),
            "polishing": QColor(235, 208, 167, 215),
            "done": QColor(52, 211, 153, 165),
            "error": QColor(248, 113, 113, 195),
        }.get(self._state, QColor(255, 255, 255, 44))
        painter.setPen(QPen(border_color, 1.25))
        painter.drawPath(path)

        left_x = 20.0
        center_y = h / 2.0

        # Left indicator: live animated bars OR state dot
        if self._state in ("recording", "command_recording", "transcribing", "polishing", "loading"):
            bar_w = 3.2
            bar_gap = 3.2
            max_bar_h = 22.0
            bar_color = {
                "recording": QColor(52, 211, 153),
                "command_recording": QColor(196, 152, 255),
            }.get(self._state, QColor(235, 208, 167))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(bar_color)
            for i, amp in enumerate(self._bars):
                bh = max(4.0, amp * max_bar_h)
                bx = left_x + i * (bar_w + bar_gap)
                by = center_y - bh / 2.0
                painter.drawRoundedRect(QRectF(bx, by, bar_w, bh), 1.6, 1.6)
            text_x = left_x + self.BAR_COUNT * (bar_w + bar_gap) + 12.0
        else:
            dot_color = {
                "done": QColor(52, 211, 153),
                "error": QColor(248, 113, 113),
            }.get(self._state, QColor(235, 208, 167))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(dot_color)
            painter.drawEllipse(QRectF(left_x, center_y - 5.0, 10.0, 10.0))
            text_x = left_x + 20.0

        # Right side controls during recording: timer + ✓ + ✕ micro-buttons
        right_reserved = 16.0
        if self._state in ("recording", "command_recording"):
            is_cmd = self._state == "command_recording"
            accent = QColor(196, 152, 255) if is_cmd else QColor(52, 211, 153)
            accent_soft = QColor(196, 152, 255, 65) if is_cmd else QColor(52, 211, 153, 55)
            btn_d = 26.0
            cancel_x = w - 14.0 - btn_d
            finish_x = cancel_x - 8.0 - btn_d
            btn_y = center_y - btn_d / 2.0
            self._finish_rect = QRectF(finish_x, btn_y, btn_d, btn_d)
            self._cancel_rect = QRectF(cancel_x, btn_y, btn_d, btn_d)

            # Finish button ✓
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(accent if self._hover_btn == "finish" else accent_soft)
            painter.drawEllipse(self._finish_rect)
            btn_font = QFont("Segoe UI Symbol", 10)
            btn_font.setBold(True)
            painter.setFont(btn_font)
            painter.setPen(QColor(16, 18, 24) if self._hover_btn == "finish" else accent)
            painter.drawText(self._finish_rect, Qt.AlignmentFlag.AlignCenter, "✓")

            # Cancel button ✕
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(
                QColor(248, 113, 113, 215)
                if self._hover_btn == "cancel"
                else QColor(255, 255, 255, 24)
            )
            painter.drawEllipse(self._cancel_rect)
            painter.setPen(QColor(255, 255, 255) if self._hover_btn == "cancel" else QColor(180, 188, 204))
            painter.drawText(self._cancel_rect, Qt.AlignmentFlag.AlignCenter, "✕")

            sec = int(max(0.0, time.monotonic() - self._recording_started_at))
            mm, ss = divmod(sec, 60)
            timer_rect = QRectF(finish_x - 52.0, 0.0, 44.0, h)
            painter.setFont(QFont("Consolas", 9))
            painter.setPen(QColor(180, 188, 206))
            painter.drawText(
                timer_rect,
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                f"{mm:02d}:{ss:02d}",
            )
            right_reserved = w - (finish_x - 56.0)
        else:
            self._finish_rect = QRectF()
            self._cancel_rect = QRectF()
            if self._sublabel:
                badge_w = 72.0
                badge_rect = QRectF(w - badge_w - 16.0, 0.0, badge_w, h)
                painter.setFont(QFont("Consolas", 9))
                painter.setPen(QColor(175, 182, 198))
                painter.drawText(
                    badge_rect,
                    Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                    self._sublabel,
                )
                right_reserved = badge_w + 22.0

        text_rect = QRectF(text_x, 0.0, max(60.0, w - text_x - right_reserved), h)
        font = QFont("Microsoft YaHei UI", 10)
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.setPen(QColor(245, 246, 250))
        elided = painter.fontMetrics().elidedText(
            self._label, Qt.TextElideMode.ElideRight, int(text_rect.width())
        )
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, elided)

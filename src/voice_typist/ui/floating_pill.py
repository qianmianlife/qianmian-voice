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

from PySide6.QtCore import QEasingCurve, QPointF, QPropertyAnimation, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QFontMetrics, QLinearGradient, QMouseEvent, QPainter, QPainterPath, QPen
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

    BAR_COUNT = 7
    PILL_H = 30.0
    PAD_X = 10.0
    PAD_TOP = 4.0
    PAD_BOTTOM = 10.0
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

        self.setFixedSize(220, int(self.PILL_H + self.PAD_TOP + self.PAD_BOTTOM))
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
        y = geo.y() + geo.height() - self.height() - 6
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

        is_anim = state in ("loading", "recording", "command_recording", "transcribing", "polishing")
        lbl_font = QFont("Microsoft YaHei UI")
        lbl_font.setPointSizeF(8.5)
        lbl_font.setWeight(QFont.Weight.DemiBold)
        lbl_w = QFontMetrics(lbl_font).horizontalAdvance(label)
        left_w = 50 if is_anim else 26
        if is_rec:
            right_w = 96
        elif sublabel:
            right_w = 22 + QFontMetrics(QFont("Consolas", 8)).horizontalAdvance(sublabel)
        else:
            right_w = 12
        min_w = 168 if is_rec else 132
        max_w = 300 if state in ("error", "notice") else 256
        pill_w = max(min_w, min(max_w, left_w + lbl_w + right_w))
        target_w = int(pill_w + self.PAD_X * 2)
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

        rect = QRectF(
            self.PAD_X,
            self.PAD_TOP,
            float(self.width()) - self.PAD_X * 2.0,
            self.PILL_H,
        )
        radius = rect.height() / 2.0
        center_y = rect.center().y()

        # Soft downward-offset ambient shadow so the capsule floats over both light and dark apps
        painter.setPen(Qt.PenStyle.NoPen)
        for dy, grow, alpha in ((1.5, 0.5, 52), (3.0, 1.5, 32), (4.5, 2.5, 18), (6.0, 3.5, 9)):
            sh = rect.adjusted(-grow, dy - grow * 0.4, grow, dy + grow * 0.6)
            painter.setBrush(QColor(5, 4, 10, alpha))
            painter.drawRoundedRect(sh, sh.height() / 2.0, sh.height() / 2.0)

        path = QPainterPath()
        path.addRoundedRect(rect, radius, radius)

        # Mojin obsidian-velvet vertical fill (#1A122A -> #0F0A1A -> #090610)
        bg = QLinearGradient(0.0, rect.top(), 0.0, rect.bottom())
        bg.setColorAt(0.0, QColor(26, 18, 42, 244))
        bg.setColorAt(0.55, QColor(15, 10, 26, 248))
        bg.setColorAt(1.0, QColor(9, 6, 16, 250))
        painter.fillPath(path, bg)

        # Delicate top specular glass bevel (Mojin inset highlight)
        painter.save()
        painter.setClipPath(path)
        rim = rect.adjusted(0.75, 0.75, -0.75, -0.75)
        rim_grad = QLinearGradient(0.0, rim.top(), 0.0, rim.top() + rim.height() * 0.5)
        rim_grad.setColorAt(0.0, QColor(255, 246, 232, 64))
        rim_grad.setColorAt(1.0, QColor(255, 246, 232, 0))
        painter.setPen(QPen(rim_grad, 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(rim, rim.height() / 2.0, rim.height() / 2.0)
        painter.restore()

        border_color = {
            "recording": QColor(134, 214, 188, 175),
            "command_recording": QColor(191, 162, 224, 190),
            "transcribing": QColor(235, 208, 167, 170),
            "polishing": QColor(235, 208, 167, 195),
            "loading": QColor(235, 208, 167, 150),
            "done": QColor(223, 192, 146, 145),
            "error": QColor(239, 145, 162, 190),
        }.get(self._state, QColor(235, 208, 167, 110))
        painter.setPen(QPen(border_color, 1.0))
        painter.drawPath(path)

        left_x = rect.left() + 11.0
        if self._state in ("recording", "command_recording", "transcribing", "polishing", "loading"):
            bar_w = 2.2
            bar_gap = 2.2
            max_bar_h = 13.0
            bar_color = {
                "recording": QColor(134, 214, 188),
                "command_recording": QColor(191, 162, 224),
            }.get(self._state, QColor(235, 208, 167))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(bar_color)
            for i, amp in enumerate(self._bars):
                bh = max(3.0, amp * max_bar_h)
                bx = left_x + i * (bar_w + bar_gap)
                painter.drawRoundedRect(QRectF(bx, center_y - bh / 2.0, bar_w, bh), 1.1, 1.1)
            text_x = left_x + self.BAR_COUNT * (bar_w + bar_gap) + 7.0
        else:
            dot_color = {
                "done": QColor(134, 214, 188),
                "error": QColor(239, 145, 162),
            }.get(self._state, QColor(235, 208, 167))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(dot_color)
            painter.drawEllipse(QRectF(left_x, center_y - 3.0, 6.0, 6.0))
            text_x = left_x + 13.0

        right_edge = rect.right() - 10.0
        if self._state in ("recording", "command_recording"):
            is_cmd = self._state == "command_recording"
            accent = QColor(191, 162, 224) if is_cmd else QColor(134, 214, 188)
            accent_soft = QColor(191, 162, 224, 46) if is_cmd else QColor(134, 214, 188, 42)
            btn_d = 18.0
            cancel_x = rect.right() - 6.0 - btn_d
            finish_x = cancel_x - 5.0 - btn_d
            btn_y = center_y - btn_d / 2.0
            self._finish_rect = QRectF(finish_x, btn_y, btn_d, btn_d)
            self._cancel_rect = QRectF(cancel_x, btn_y, btn_d, btn_d)

            # Vector checkmark button
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(accent if self._hover_btn == "finish" else accent_soft)
            painter.drawEllipse(self._finish_rect)
            ck_pen = QPen(QColor(9, 6, 16) if self._hover_btn == "finish" else accent, 1.45)
            ck_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            ck_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(ck_pen)
            fc = self._finish_rect.center()
            ck = QPainterPath()
            ck.moveTo(fc.x() - 3.2, fc.y() + 0.1)
            ck.lineTo(fc.x() - 0.8, fc.y() + 2.5)
            ck.lineTo(fc.x() + 3.4, fc.y() - 2.3)
            painter.drawPath(ck)

            # Vector cross button
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(
                QColor(239, 145, 162, 220)
                if self._hover_btn == "cancel"
                else QColor(250, 245, 238, 18)
            )
            painter.drawEllipse(self._cancel_rect)
            x_pen = QPen(QColor(9, 6, 16) if self._hover_btn == "cancel" else QColor(207, 195, 185), 1.4)
            x_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(x_pen)
            cc = self._cancel_rect.center()
            painter.drawLine(QPointF(cc.x() - 2.8, cc.y() - 2.8), QPointF(cc.x() + 2.8, cc.y() + 2.8))
            painter.drawLine(QPointF(cc.x() + 2.8, cc.y() - 2.8), QPointF(cc.x() - 2.8, cc.y() + 2.8))

            sec = int(max(0.0, time.monotonic() - self._recording_started_at))
            mm, ss = divmod(sec, 60)
            timer_rect = QRectF(finish_x - 38.0, rect.top(), 32.0, rect.height())
            painter.setFont(QFont("Consolas", 8))
            painter.setPen(QColor(207, 195, 185))
            painter.drawText(
                timer_rect,
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                f"{mm:02d}:{ss:02d}",
            )
            right_edge = finish_x - 42.0
        else:
            self._finish_rect = QRectF()
            self._cancel_rect = QRectF()
            if self._sublabel:
                b_font = QFont("Consolas", 8)
                badge_w = float(QFontMetrics(b_font).horizontalAdvance(self._sublabel) + 2)
                badge_rect = QRectF(right_edge - badge_w, rect.top(), badge_w, rect.height())
                painter.setFont(b_font)
                painter.setPen(QColor(207, 195, 185))
                painter.drawText(
                    badge_rect,
                    Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                    self._sublabel,
                )
                right_edge -= badge_w + 8.0

        text_rect = QRectF(text_x, rect.top(), max(36.0, right_edge - text_x), rect.height())
        font = QFont("Microsoft YaHei UI")
        font.setPointSizeF(8.5)
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.setPen(QColor(250, 245, 238))
        elided = painter.fontMetrics().elidedText(
            self._label, Qt.TextElideMode.ElideRight, int(text_rect.width())
        )
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, elided)

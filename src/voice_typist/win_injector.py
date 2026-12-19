"""Win32 screenshot-safe clipboard injector, direct Unicode typer, and active monitor detector.

Upgrades in v1.1:
- Multi-format clipboard snapshot preserving BOTH Unicode text (`CF_UNICODETEXT`) AND
  copied screenshots/images (`CF_DIB`, up to 24 MB) so dictating never wipes your screenshots.
- Optional direct Win32 `SendInput(KEYEVENTF_UNICODE)` typing mode with zero clipboard touch.
- `get_foreground_monitor_work_area()` so the floating capsule always follows your active monitor.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import logging
import os
import time

from .win_hotkey import (
    INJECTED_MAGIC,
    INPUT_KEYBOARD,
    KEYEVENTF_KEYUP,
    VK_LCONTROL,
    VK_LMENU,
    VK_LSHIFT,
    VK_RCONTROL,
    VK_RMENU,
    VK_RSHIFT,
    _INPUT,
    _KEYBDINPUT,
)

logger = logging.getLogger("voice_typist.injector")

CF_DIB = 8
CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002
KEYEVENTF_UNICODE = 0x0004
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
MONITOR_DEFAULTTONEAREST = 2
MAX_CLIPBOARD_BLOB_BYTES = 24 * 1024 * 1024  # 24 MB cap for screenshot backup
VK_CONTROL = 0x11
VK_C = 0x43
VK_V = 0x56
MAX_SELECTION_CHARS = 12000

_APP_CATEGORY_MAP: dict[str, str] = {
    "code.exe": "代码编辑器",
    "cursor.exe": "代码编辑器",
    "windsurf.exe": "代码编辑器",
    "antigravity.exe": "AI 编程工作台",
    "pycharm64.exe": "代码编辑器",
    "idea64.exe": "代码编辑器",
    "devenv.exe": "代码编辑器",
    "windowsterminal.exe": "终端命令行",
    "powershell.exe": "终端命令行",
    "pwsh.exe": "终端命令行",
    "cmd.exe": "终端命令行",
    "weixin.exe": "即时聊天",
    "wechat.exe": "即时聊天",
    "qq.exe": "即时聊天",
    "feishu.exe": "即时聊天",
    "lark.exe": "即时聊天",
    "dingtalk.exe": "即时聊天",
    "slack.exe": "即时聊天",
    "discord.exe": "即时聊天",
    "telegram.exe": "即时聊天",
    "winword.exe": "文档写作",
    "wps.exe": "文档写作",
    "notion.exe": "文档写作",
    "obsidian.exe": "文档写作",
    "typora.exe": "文档写作",
    "notepad.exe": "文档写作",
    "chrome.exe": "浏览器",
    "msedge.exe": "浏览器",
    "firefox.exe": "浏览器",
    "brave.exe": "浏览器",
    "outlook.exe": "邮件客户端",
    "foxmail.exe": "邮件客户端",
}


class _MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
    ]


def get_foreground_monitor_work_area() -> tuple[int, int, int, int] | None:
    """Return physical (left, top, right, bottom) work area of the monitor holding the active window."""
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return None
        user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
        user32.MonitorFromWindow.restype = wintypes.HMONITOR
        hmon = user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST)
        if not hmon:
            return None
        info = _MONITORINFO()
        info.cbSize = ctypes.sizeof(_MONITORINFO)
        user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(_MONITORINFO)]
        user32.GetMonitorInfoW.restype = wintypes.BOOL
        if not user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
            return None
        r = info.rcWork
        return int(r.left), int(r.top), int(r.right), int(r.bottom)
    except Exception:
        return None


def detect_foreground_app_category() -> str | None:
    """Return a coarse category name for the active window's executable (never reads window text)."""
    try:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return None
        pid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not pid.value:
            return None
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
        if not handle:
            return None
        try:
            buf = ctypes.create_unicode_buffer(512)
            size = wintypes.DWORD(len(buf))
            ok = kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size))
            if not ok:
                return None
            exe_name = buf.value.rsplit("\\", 1)[-1].lower()
            return _APP_CATEGORY_MAP.get(exe_name)
        finally:
            kernel32.CloseHandle(handle)
    except Exception:
        return None


def _open_clipboard_retry(retries: int = 8, delay: float = 0.015) -> bool:
    user32 = ctypes.windll.user32
    for _ in range(retries):
        if user32.OpenClipboard(None):
            return True
        time.sleep(delay)
    return False


def _configure_clip_win32():
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    user32.GetClipboardData.argtypes = [wintypes.UINT]
    user32.GetClipboardData.restype = wintypes.HANDLE
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    user32.SetClipboardData.restype = wintypes.HANDLE
    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalSize.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalSize.restype = ctypes.c_size_t
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
    return user32, kernel32


def get_clipboard_text() -> str | None:
    """Read current Unicode text from Windows clipboard (returns None if non-text or empty)."""
    user32, kernel32 = _configure_clip_win32()
    if not user32.IsClipboardFormatAvailable(CF_UNICODETEXT):
        return None
    if not _open_clipboard_retry():
        return None
    try:
        handle = user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return None
        ptr = kernel32.GlobalLock(handle)
        if not ptr:
            return None
        try:
            return ctypes.wstring_at(ptr)
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()


def snapshot_clipboard() -> dict[int, bytes]:
    """Snapshot Unicode text AND/OR screenshot bitmap (CF_DIB) from Windows clipboard."""
    user32, kernel32 = _configure_clip_win32()
    saved: dict[int, bytes] = {}
    if not _open_clipboard_retry():
        return saved
    try:
        for fmt in (CF_UNICODETEXT, CF_DIB):
            if not user32.IsClipboardFormatAvailable(fmt):
                continue
            handle = user32.GetClipboardData(fmt)
            if not handle:
                continue
            size = int(kernel32.GlobalSize(handle))
            if size <= 0 or size > MAX_CLIPBOARD_BLOB_BYTES:
                continue
            ptr = kernel32.GlobalLock(handle)
            if not ptr:
                continue
            try:
                saved[fmt] = ctypes.string_at(ptr, size)
            finally:
                kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()
    return saved


def restore_clipboard_snapshot(saved: dict[int, bytes]) -> bool:
    """Restore previously snapshotted text and/or screenshot bitmap to Windows clipboard."""
    if not saved:
        return False
    user32, kernel32 = _configure_clip_win32()
    if not _open_clipboard_retry():
        return False
    try:
        user32.EmptyClipboard()
        restored_any = False
        for fmt, raw in saved.items():
            hmem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(raw))
            if not hmem:
                continue
            ptr = kernel32.GlobalLock(hmem)
            if not ptr:
                kernel32.GlobalFree(hmem)
                continue
            try:
                ctypes.memmove(ptr, raw, len(raw))
            finally:
                kernel32.GlobalUnlock(hmem)
            if user32.SetClipboardData(fmt, hmem):
                restored_any = True
            else:
                kernel32.GlobalFree(hmem)
        return restored_any
    finally:
        user32.CloseClipboard()


def set_clipboard_text(text: str) -> bool:
    """Write UTF-16 Unicode text into Windows clipboard safely."""
    user32, kernel32 = _configure_clip_win32()
    if not _open_clipboard_retry():
        return False
    try:
        user32.EmptyClipboard()
        encoded = (text + "\x00").encode("utf-16-le")
        hmem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(encoded))
        if not hmem:
            return False
        ptr = kernel32.GlobalLock(hmem)
        if not ptr:
            kernel32.GlobalFree(hmem)
            return False
        try:
            ctypes.memmove(ptr, encoded, len(encoded))
        finally:
            kernel32.GlobalUnlock(hmem)
        if not user32.SetClipboardData(CF_UNICODETEXT, hmem):
            kernel32.GlobalFree(hmem)
            return False
        return True
    finally:
        user32.CloseClipboard()


def _wait_modifiers_released(timeout_sec: float = 0.25) -> None:
    """Wait briefly until Alt/Ctrl/Shift are physically released before injecting input."""
    user32 = ctypes.windll.user32
    deadline = time.monotonic() + timeout_sec
    check_vks = (VK_LMENU, VK_RMENU, VK_LCONTROL, VK_RCONTROL, VK_LSHIFT, VK_RSHIFT)
    while time.monotonic() < deadline:
        if all((user32.GetAsyncKeyState(vk) & 0x8000) == 0 for vk in check_vks):
            return
        time.sleep(0.01)


def _send_ctrl_c() -> None:
    """Inject Ctrl+C via Win32 SendInput with our VTPY magic tag."""
    user32 = ctypes.windll.user32
    inputs = (_INPUT * 4)()
    inputs[0].type = INPUT_KEYBOARD
    inputs[0].u.ki = _KEYBDINPUT(VK_CONTROL, 0, 0, 0, INJECTED_MAGIC)
    inputs[1].type = INPUT_KEYBOARD
    inputs[1].u.ki = _KEYBDINPUT(VK_C, 0, 0, 0, INJECTED_MAGIC)
    inputs[2].type = INPUT_KEYBOARD
    inputs[2].u.ki = _KEYBDINPUT(VK_C, 0, KEYEVENTF_KEYUP, 0, INJECTED_MAGIC)
    inputs[3].type = INPUT_KEYBOARD
    inputs[3].u.ki = _KEYBDINPUT(VK_CONTROL, 0, KEYEVENTF_KEYUP, 0, INJECTED_MAGIC)
    user32.SendInput(4, ctypes.byref(inputs), ctypes.sizeof(_INPUT))


def capture_selected_text(*, wait_timeout_ms: int = 190) -> str:
    """Non-destructively read highlighted text in the active app while preserving clipboard text/screenshots."""
    user32 = ctypes.windll.user32
    user32.GetClipboardSequenceNumber.restype = wintypes.DWORD

    _wait_modifiers_released(timeout_sec=0.30)
    saved = snapshot_clipboard()
    seq_before = int(user32.GetClipboardSequenceNumber())

    _send_ctrl_c()

    changed = False
    deadline = time.monotonic() + (max(60, wait_timeout_ms) / 1000.0)
    while time.monotonic() < deadline:
        time.sleep(0.015)
        if int(user32.GetClipboardSequenceNumber()) != seq_before:
            changed = True
            break

    selected = ""
    if changed:
        selected = (get_clipboard_text() or "").strip()
        if len(selected) > MAX_SELECTION_CHARS:
            selected = selected[:MAX_SELECTION_CHARS]

    if saved:
        restore_clipboard_snapshot(saved)
    return selected


def get_foreground_window() -> int:
    return int(ctypes.windll.user32.GetForegroundWindow() or 0)


def restore_focus_if_self_owned(target_hwnd: int) -> bool:
    """Restore target window focus only if our own process (or nothing) currently holds focus."""
    if not target_hwnd:
        return False
    user32 = ctypes.windll.user32
    if not user32.IsWindow(target_hwnd):
        return False
    fg = int(user32.GetForegroundWindow() or 0)
    if fg == target_hwnd:
        return False
    if fg:
        pid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(fg, ctypes.byref(pid))
        if int(pid.value) != os.getpid():
            return False
    if user32.SetForegroundWindow(target_hwnd):
        time.sleep(0.025)
        return True
    return False


def _send_key_event(vk: int, *, key_up: bool = False) -> bool:
    """Send a single Win32 keyboard event tagged with our VTPY magic marker."""
    user32 = ctypes.windll.user32
    inp = _INPUT()
    inp.type = INPUT_KEYBOARD
    inp.u.ki = _KEYBDINPUT(vk, 0, KEYEVENTF_KEYUP if key_up else 0, 0, INJECTED_MAGIC)
    return int(user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))) == 1


def _send_ctrl_v() -> bool:
    """Inject Ctrl+V via staggered Win32 SendInput events so Electron/browser editors never miss Ctrl."""
    if not _send_key_event(VK_CONTROL):
        return False
    time.sleep(0.015)
    v_down = _send_key_event(VK_V)
    if v_down:
        time.sleep(0.010)
        v_up = _send_key_event(VK_V, key_up=True)
    else:
        v_up = False
    ctrl_up = _send_key_event(VK_CONTROL, key_up=True)
    return v_down and v_up and ctrl_up


def type_unicode_text_directly(text: str) -> bool:
    """Directly inject UTF-16 code units via Win32 SendInput(KEYEVENTF_UNICODE), 0 clipboard touch."""
    if not text:
        return False
    _wait_modifiers_released()
    utf16_bytes = text.encode("utf-16-le")
    code_units = [
        int.from_bytes(utf16_bytes[i : i + 2], "little")
        for i in range(0, len(utf16_bytes), 2)
    ]
    user32 = ctypes.windll.user32
    # Send in clean batches of 40 characters so slow Electron inputs never overflow queue
    batch_size = 40
    for offset in range(0, len(code_units), batch_size):
        chunk = code_units[offset : offset + batch_size]
        inputs = (_INPUT * (len(chunk) * 2))()
        idx = 0
        for cu in chunk:
            inputs[idx].type = INPUT_KEYBOARD
            inputs[idx].u.ki = _KEYBDINPUT(0, cu, KEYEVENTF_UNICODE, 0, INJECTED_MAGIC)
            idx += 1
            inputs[idx].type = INPUT_KEYBOARD
            inputs[idx].u.ki = _KEYBDINPUT(
                0, cu, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, 0, INJECTED_MAGIC
            )
            idx += 1
        sent = user32.SendInput(len(inputs), ctypes.byref(inputs), ctypes.sizeof(_INPUT))
        if sent != len(inputs):
            return False
        if offset + batch_size < len(code_units):
            time.sleep(0.012)
    return True


def paste_text_to_focused_input(
    text: str,
    *,
    input_method: str = "clipboard",
    restore_clipboard: bool = True,
    restore_delay_ms: int = 600,
) -> bool:
    """Inject text cleanly into the focused window (screenshot-safe clipboard OR zero-clipboard Unicode)."""
    if not text:
        return False

    # Use direct SendInput Unicode typing when requested AND safe (single-line, <= 160 chars)
    if input_method == "unicode" and "\n" not in text and len(text) <= 160:
        if type_unicode_text_directly(text):
            return True

    saved_snapshot = snapshot_clipboard() if restore_clipboard else {}
    _wait_modifiers_released()

    if not set_clipboard_text(text):
        logger.warning("Failed writing text to Windows clipboard")
        return False

    time.sleep(0.025)
    if not _send_ctrl_v():
        logger.warning("SendInput Ctrl+V was blocked or incomplete; keeping text in clipboard")
        return False

    if restore_clipboard and saved_snapshot:
        delay = max(0.14, min(1.5, restore_delay_ms / 1000.0))
        time.sleep(delay)
        current = get_clipboard_text()
        if current == text:
            restore_clipboard_snapshot(saved_snapshot)

    return True

"""Tests for Win32 hotkey state machine (L/R Alt solo tap, combo pass-through, Hold, Esc)."""

from voice_typist.win_hotkey import (
    HotkeyStateMachine,
    VK_CAPITAL,
    VK_ESCAPE,
    VK_LCONTROL,
    VK_LMENU,
    VK_RMENU,
    VK_SPACE,
)

VK_TAB = 0x09
VK_F4 = 0x73


def test_both_alt_toggle_and_menu_mask():
    sm = HotkeyStateMachine("both_alt", "toggle")

    # Left Alt solo tap -> starts recording and masks menu bar
    d1 = sm.handle_key(VK_LMENU, True, now=1.0)
    assert d1.action is None
    d2 = sm.handle_key(VK_LMENU, False, now=1.12)
    assert d2.action == "toggle"
    assert d2.inject_menu_mask is True
    assert sm.is_recording is True

    # Right Alt solo tap -> stops recording and masks menu bar
    d3 = sm.handle_key(VK_RMENU, True, now=3.0)
    assert d3.action is None
    d4 = sm.handle_key(VK_RMENU, False, now=3.10)
    assert d4.action == "toggle"
    assert d4.inject_menu_mask is True
    assert sm.is_recording is False


def test_alt_tab_and_ctrl_alt_do_not_trigger():
    sm = HotkeyStateMachine("both_alt", "toggle")

    # Alt + Tab must NOT toggle recording
    sm.handle_key(VK_LMENU, True, now=1.0)
    sm.handle_key(VK_TAB, True, now=1.05)
    sm.handle_key(VK_TAB, False, now=1.10)
    d_up = sm.handle_key(VK_LMENU, False, now=1.15)
    assert d_up.action is None
    assert sm.is_recording is False

    # Ctrl + Alt must NOT toggle recording
    sm.handle_key(VK_LCONTROL, True, now=2.0)
    sm.handle_key(VK_LMENU, True, now=2.05)
    d_alt_up = sm.handle_key(VK_LMENU, False, now=2.10)
    sm.handle_key(VK_LCONTROL, False, now=2.15)
    assert d_alt_up.action is None
    assert sm.is_recording is False


def test_hold_mode_and_esc_cancel():
    sm = HotkeyStateMachine("right_alt", "hold")
    assert sm.handle_key(VK_LMENU, True, now=1.0).action is None
    assert sm.handle_key(VK_LMENU, False, now=1.1).action is None

    # Right Alt press starts immediately and is suppressed directly (0 menu-bar leak)
    d_start = sm.handle_key(VK_RMENU, True, now=2.0)
    assert d_start.action == "start"
    assert d_start.suppress is True
    assert sm.is_recording is True
    d_stop = sm.handle_key(VK_RMENU, False, now=3.2)
    assert d_stop.action == "stop"
    assert d_stop.suppress is True
    assert d_stop.inject_menu_mask is False
    assert sm.is_recording is False

    # Esc cancels active recording
    sm.handle_key(VK_RMENU, True, now=4.0)
    assert sm.is_recording is True
    d_esc = sm.handle_key(VK_ESCAPE, True, now=4.5)
    assert d_esc.action == "cancel"
    assert d_esc.suppress is True
    assert sm.is_recording is False


def test_capslock_suppression_and_combo_hotkey():
    sm_caps = HotkeyStateMachine("capslock", "toggle")
    d_down = sm_caps.handle_key(VK_CAPITAL, True, now=1.0)
    assert d_down.suppress is True
    d_up = sm_caps.handle_key(VK_CAPITAL, False, now=1.1)
    assert d_up.action == "toggle"
    assert d_up.suppress is True

    sm_combo = HotkeyStateMachine("alt+space", "toggle")
    sm_combo.handle_key(VK_LMENU, True, now=1.0)
    d_sp = sm_combo.handle_key(VK_SPACE, True, now=1.05)
    assert d_sp.action == "toggle"
    assert d_sp.suppress is True
    assert d_sp.inject_menu_mask is True


def test_debounce_and_stuck_modifier_self_healing():
    # Simulate stale stuck "ctrl" after Win+L sleep/lock, healed by physical_mods_reader returning empty
    sm = HotkeyStateMachine("both_alt", "toggle", debounce_sec=0.12, physical_mods_reader=lambda: set())
    sm._pressed_modifiers.add("ctrl")

    sm.handle_key(VK_LMENU, True, now=1.00)
    d1 = sm.handle_key(VK_LMENU, False, now=1.06)
    assert d1.action == "toggle"  # Healed cleanly!

    # Sub-120ms mechanical switch bounce must be ignored
    sm.handle_key(VK_LMENU, True, now=1.10)
    d_bounce = sm.handle_key(VK_LMENU, False, now=1.12)
    assert d_bounce.action is None
    assert sm.is_recording is True

    # After debounce window, next tap stops recording cleanly
    sm.handle_key(VK_LMENU, True, now=1.30)
    d2 = sm.handle_key(VK_LMENU, False, now=1.36)
    assert d2.action == "toggle"
    assert sm.is_recording is False


def test_ctrl_alt_command_chord_and_wechat_screenshot_passthrough():
    sm = HotkeyStateMachine("both_alt", "toggle", command_hotkey_spec="ctrl+alt", debounce_sec=0.12)

    # 1. Solo Ctrl+Alt chord triggers cmd_toggle + menu mask (without firing normal Alt toggle)
    assert sm.handle_key(VK_LCONTROL, True, now=1.00).action is None
    assert sm.handle_key(VK_LMENU, True, now=1.03).action is None
    d_cmd = sm.handle_key(VK_LMENU, False, now=1.12)
    assert d_cmd.action == "cmd_toggle"
    assert d_cmd.inject_menu_mask is True
    assert sm.is_recording is True
    assert sm.handle_key(VK_LCONTROL, False, now=1.15).action is None

    # 2. While in command recording, single Alt cleanly finishes recording
    sm.handle_key(VK_LMENU, True, now=2.00)
    d_end = sm.handle_key(VK_LMENU, False, now=2.08)
    assert d_end.action == "toggle"
    assert sm.is_recording is False

    # 3. Ctrl+Alt+A (WeChat screenshot) MUST NOT trigger cmd_toggle or normal toggle!
    VK_A = 0x41
    sm.handle_key(VK_LCONTROL, True, now=3.00)
    sm.handle_key(VK_LMENU, True, now=3.02)
    sm.handle_key(VK_A, True, now=3.05)
    sm.handle_key(VK_A, False, now=3.09)
    assert sm.handle_key(VK_LMENU, False, now=3.12).action is None
    assert sm.handle_key(VK_LCONTROL, False, now=3.15).action is None
    assert sm.is_recording is False


def test_custom_command_combo_hotkey_alt_q():
    VK_Q = 0x51
    sm = HotkeyStateMachine("both_alt", "toggle", command_hotkey_spec="alt+q", debounce_sec=0.12)
    sm.handle_key(VK_LMENU, True, now=1.00)
    d = sm.handle_key(VK_Q, True, now=1.05)
    assert d.action == "cmd_toggle"
    assert d.suppress is True
    assert d.inject_menu_mask is True
    # Releasing Q and Alt afterward must NOT fire normal solo-Alt toggle
    assert sm.handle_key(VK_Q, False, now=1.10).action is None
    assert sm.handle_key(VK_LMENU, False, now=1.14).action is None
    assert sm.is_recording is True


def test_paste_keeps_clipboard_when_sendinput_fails(monkeypatch):
    from voice_typist import win_injector
    from voice_typist.config import AppConfig

    restored = []
    monkeypatch.setattr(win_injector, "snapshot_clipboard", lambda: {1: b"old"})
    monkeypatch.setattr(win_injector, "_wait_modifiers_released", lambda: None)
    monkeypatch.setattr(win_injector, "set_clipboard_text", lambda _text: True)
    monkeypatch.setattr(win_injector, "_send_ctrl_v", lambda: False)
    monkeypatch.setattr(win_injector, "restore_clipboard_snapshot", lambda snap: restored.append(snap))

    assert win_injector.paste_text_to_focused_input("hello", restore_clipboard=True) is False
    assert restored == []
    assert AppConfig().paste_delay_ms == 600


def test_send_ctrl_v_aborts_before_v_if_ctrl_blocked(monkeypatch):
    from voice_typist import win_injector

    sent = []

    def _fake_send(vk, *, key_up=False):
        sent.append((vk, key_up))
        return False

    monkeypatch.setattr(win_injector, "_send_key_event", _fake_send)
    assert win_injector._send_ctrl_v() is False
    assert sent == [(win_injector.VK_CONTROL, False)]


def test_solo_alt_masks_menu_on_debounce_timeout_and_atomic_release(monkeypatch):
    import ctypes
    from types import SimpleNamespace
    from voice_typist import win_hotkey

    sm = HotkeyStateMachine("both_alt", "toggle", debounce_sec=0.12)
    sm.handle_key(VK_LMENU, True, now=1.00)
    assert sm.handle_key(VK_LMENU, False, now=1.05).action == "toggle"

    # Debounced release still emits menu mask so Alt never grabs menu bar
    sm.handle_key(VK_LMENU, True, now=1.08)
    d_debounce = sm.handle_key(VK_LMENU, False, now=1.10)
    assert d_debounce.action is None
    assert d_debounce.inject_menu_mask is True

    # Held > 2.5s release still emits menu mask
    sm.handle_key(VK_RMENU, True, now=2.00)
    d_long = sm.handle_key(VK_RMENU, False, now=5.00)
    assert d_long.action is None
    assert d_long.inject_menu_mask is True

    captured = []

    class _FakeUser32:
        def SendInput(self, count, ptr, _size):
            arr = ctypes.cast(ptr, ctypes.POINTER(win_hotkey._INPUT * count)).contents
            for i in range(count):
                ki = arr[i].u.ki
                captured.append((ki.wVk, ki.dwFlags))
            return count

    monkeypatch.setattr(win_hotkey.ctypes, "windll", SimpleNamespace(user32=_FakeUser32()))
    assert win_hotkey._send_menu_mask_and_release_alt(VK_RMENU) is True
    assert captured == [
        (win_hotkey.VK_MENU_MASK, 0),
        (win_hotkey.VK_MENU_MASK, win_hotkey.KEYEVENTF_KEYUP),
        (VK_RMENU, win_hotkey.KEYEVENTF_KEYUP | win_hotkey.KEYEVENTF_EXTENDEDKEY),
    ]


def test_restore_focus_only_when_self_owned(monkeypatch):
    import ctypes
    import os
    from types import SimpleNamespace
    from voice_typist import win_injector

    state = {"fg": 222, "fg_pid": os.getpid() + 999, "restored": []}

    class _FakeUser32:
        def IsWindow(self, hwnd):
            return hwnd == 111

        def GetForegroundWindow(self):
            return state["fg"]

        def GetWindowThreadProcessId(self, _hwnd, pid_ptr):
            ctypes.cast(pid_ptr, ctypes.POINTER(ctypes.wintypes.DWORD)).contents.value = state["fg_pid"]
            return 1

        def SetForegroundWindow(self, hwnd):
            state["restored"].append(hwnd)
            return 1

    monkeypatch.setattr(win_injector.ctypes, "windll", SimpleNamespace(user32=_FakeUser32()))
    monkeypatch.setattr(win_injector.time, "sleep", lambda _s: None)

    # Foreign window: must NOT steal focus away from user's chosen app
    assert win_injector.restore_focus_if_self_owned(111) is False
    assert state["restored"] == []

    # Self-owned window: restore original target
    state["fg_pid"] = os.getpid()
    assert win_injector.restore_focus_if_self_owned(111) is True
    assert state["restored"] == [111]


def test_right_alt_suppresses_solo_and_passes_altgr_and_function_keys():
    from voice_typist.win_hotkey import VK_F1

    # Solo Right Alt is suppressed completely; Ctrl+Right Alt (European AltGr) passes through
    sm_r = HotkeyStateMachine("right_alt", "toggle", debounce_sec=0.12)
    assert sm_r.handle_key(VK_RMENU, True, now=1.00).suppress is True
    d_up = sm_r.handle_key(VK_RMENU, False, now=1.08)
    assert d_up.action == "toggle" and d_up.suppress is True and d_up.inject_menu_mask is False

    sm_r.handle_key(VK_LCONTROL, True, now=2.00)
    assert sm_r.handle_key(VK_RMENU, True, now=2.01).suppress is False
    d_ag_up = sm_r.handle_key(VK_RMENU, False, now=2.08)
    assert d_ag_up.action is None and d_ag_up.suppress is False
    sm_r.handle_key(VK_LCONTROL, False, now=2.09)

    # F2 solo is suppressed; Alt+F4 / Ctrl+F2 pass through
    vk_f2 = VK_F1 + 1
    sm_f2 = HotkeyStateMachine("f2", "toggle", debounce_sec=0.12)
    assert sm_f2.handle_key(vk_f2, True, now=1.00).suppress is True
    assert sm_f2.handle_key(vk_f2, False, now=1.06).suppress is True
    sm_f2.handle_key(VK_LCONTROL, True, now=2.00)
    assert sm_f2.handle_key(vk_f2, True, now=2.02).suppress is False
    assert sm_f2.handle_key(vk_f2, False, now=2.08).suppress is False

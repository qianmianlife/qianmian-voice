"""Auditable Win32 WH_KEYBOARD_LL global hotkey hook with dual Dictation + Command Rewrite modes.

Privacy & Safety Guarantees:
- Zero third-party keyboard/keylogger dependencies (uses Python stdlib ctypes only).
- NEVER stores, buffers, or logs any non-hotkey keystrokes.
- Only inspects whether the configured trigger key(s), command key(s), or Esc are pressed.
- Supports BOTH Left/Right Alt solo-tap dictation AND `Ctrl+Alt` solo-chord command rewrite
  without breaking Alt+Tab, Alt+F4, Ctrl+Alt+A (WeChat screenshot), or Ctrl+Alt+Del.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass
import logging
import threading
import time
from typing import Callable

logger = logging.getLogger("voice_typist.hotkey")

# Windows Hook & Message constants
WH_KEYBOARD_LL = 13
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
WM_QUIT = 0x0012
LLKHF_INJECTED = 0x00000010

# Virtual-Key codes
VK_ESCAPE = 0x1B
VK_CAPITAL = 0x14
VK_SPACE = 0x20
VK_LSHIFT = 0xA0
VK_RSHIFT = 0xA1
VK_LCONTROL = 0xA2
VK_RCONTROL = 0xA3
VK_LMENU = 0xA4   # Left Alt
VK_RMENU = 0xA5   # Right Alt
VK_LWIN = 0x5B
VK_RWIN = 0x5C
VK_F1 = 0x70
VK_F12 = 0x7B
VK_MENU_MASK = 0xE8  # Unassigned Win32 VK used by AutoHotkey (#MenuMaskKey) to prevent menu focus

# Magic dwExtraInfo tag identifying our own injected mask/paste events
INJECTED_MAGIC = 0x56545059  # "VTPY"

KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
INPUT_KEYBOARD = 1

ALT_VKS = frozenset({VK_LMENU, VK_RMENU})
CTRL_VKS = frozenset({VK_LCONTROL, VK_RCONTROL})
SHIFT_VKS = frozenset({VK_LSHIFT, VK_RSHIFT})
WIN_VKS = frozenset({VK_LWIN, VK_RWIN})
MODIFIER_GROUPS = {
    "alt": ALT_VKS,
    "ctrl": CTRL_VKS,
    "shift": SHIFT_VKS,
    "win": WIN_VKS,
}

VK_NAME_MAP: dict[str, frozenset[int]] = {
    "both_alt": ALT_VKS,
    "alt": ALT_VKS,
    "left_alt": frozenset({VK_LMENU}),
    "lalt": frozenset({VK_LMENU}),
    "right_alt": frozenset({VK_RMENU}),
    "ralt": frozenset({VK_RMENU}),
    "capslock": frozenset({VK_CAPITAL}),
    "space": frozenset({VK_SPACE}),
    "left_ctrl": frozenset({VK_LCONTROL}),
    "right_ctrl": frozenset({VK_RCONTROL}),
    "left_shift": frozenset({VK_LSHIFT}),
    "right_shift": frozenset({VK_RSHIFT}),
    "ctrl": CTRL_VKS,
    "shift": SHIFT_VKS,
    "win": WIN_VKS,
    "insert": frozenset({0x2D}),
    "pause": frozenset({0x13}),
    "scrolllock": frozenset({0x91}),
    "`": frozenset({0xC0}),
}
for _i in range(1, 13):
    VK_NAME_MAP[f"f{_i}"] = frozenset({VK_F1 + _i - 1})
for _ch in "abcdefghijklmnopqrstuvwxyz":
    VK_NAME_MAP[_ch] = frozenset({ord(_ch.upper())})
for _d in "0123456789":
    VK_NAME_MAP[_d] = frozenset({ord(_d)})


def vk_to_friendly_name(vk: int) -> str:
    """Convert a Win32 VK code into a clean canonical token for custom hotkey recording."""
    if vk == VK_LMENU:
        return "left_alt"
    if vk == VK_RMENU:
        return "right_alt"
    if vk == VK_LCONTROL:
        return "left_ctrl"
    if vk == VK_RCONTROL:
        return "right_ctrl"
    if vk == VK_LSHIFT:
        return "left_shift"
    if vk == VK_RSHIFT:
        return "right_shift"
    if vk in WIN_VKS:
        return "win"
    if vk == VK_CAPITAL:
        return "capslock"
    if vk == VK_SPACE:
        return "space"
    if VK_F1 <= vk <= VK_F12:
        return f"f{vk - VK_F1 + 1}"
    if 0x30 <= vk <= 0x39:
        return chr(vk)
    if 0x41 <= vk <= 0x5A:
        return chr(vk).lower()
    if vk == 0xC0:
        return "`"
    if vk == 0x2D:
        return "insert"
    if vk == 0x13:
        return "pause"
    return f"vk_{vk:02x}"


def _canonical_modifier(token: str) -> str | None:
    if token in MODIFIER_GROUPS:
        return token
    if token in ("left_alt", "right_alt", "lalt", "ralt", "both_alt"):
        return "alt"
    if token in ("left_ctrl", "right_ctrl"):
        return "ctrl"
    if token in ("left_shift", "right_shift"):
        return "shift"
    return None


@dataclass(frozen=True)
class ParsedHotkey:
    spec: str
    is_combo: bool
    is_modifier_chord: bool              # Pure modifier chord like ctrl+alt (no main letter key)
    required_modifiers: tuple[str, ...]  # e.g. ("alt",) or ("ctrl", "alt")
    trigger_vks: frozenset[int]
    suppress_key: bool
    is_solo_alt: bool


def parse_hotkey_spec(spec: str) -> ParsedHotkey:
    """Parse hotkey string like 'both_alt', 'ctrl+alt', 'alt+q', 'f2', 'ctrl+shift+space'."""
    norm = (spec or "both_alt").strip().lower()
    if norm in ("both_alt", "right_alt", "left_alt", "lalt", "ralt", "alt"):
        vks = VK_NAME_MAP.get(norm, ALT_VKS)
        return ParsedHotkey(
            spec=norm,
            is_combo=False,
            is_modifier_chord=False,
            required_modifiers=(),
            trigger_vks=vks,
            suppress_key=(vks == frozenset({VK_RMENU})),
            is_solo_alt=True,
        )

    parts = [p.strip() for p in norm.split("+") if p.strip()]
    if len(parts) <= 1:
        token = parts[0] if parts else "both_alt"
        if token.startswith("vk_"):
            try:
                vks = frozenset({int(token[3:], 16)})
            except ValueError:
                vks = ALT_VKS
        else:
            vks = VK_NAME_MAP.get(token, ALT_VKS)
        return ParsedHotkey(
            spec=norm,
            is_combo=False,
            is_modifier_chord=False,
            required_modifiers=(),
            trigger_vks=vks,
            suppress_key=(
                vks == frozenset({VK_CAPITAL})
                or all(VK_F1 <= vk <= VK_F12 for vk in vks)
            ),
            is_solo_alt=vks.issubset(ALT_VKS),
        )

    # Check if every part is a modifier -> pure modifier chord (e.g. ctrl+alt, ctrl+shift)
    canon_mods = [_canonical_modifier(p) for p in parts]
    if all(m is not None for m in canon_mods):
        unique_mods = tuple(dict.fromkeys(m for m in canon_mods if m is not None))
        chord_vks: set[int] = set()
        for m in unique_mods:
            chord_vks.update(MODIFIER_GROUPS[m])
        return ParsedHotkey(
            spec=norm,
            is_combo=True,
            is_modifier_chord=True,
            required_modifiers=unique_mods,
            trigger_vks=frozenset(chord_vks),
            suppress_key=False,
            is_solo_alt=False,
        )

    # Standard modifier(s) + main key combo (e.g. alt+q, alt+space, ctrl+shift+space)
    mods: list[str] = []
    main_token = parts[-1]
    for p in parts[:-1]:
        cm = _canonical_modifier(p)
        if cm:
            mods.append(cm)

    if main_token.startswith("vk_"):
        try:
            main_vks = frozenset({int(main_token[3:], 16)})
        except ValueError:
            main_vks = frozenset({VK_SPACE})
    else:
        main_vks = VK_NAME_MAP.get(main_token, frozenset({VK_SPACE}))

    return ParsedHotkey(
        spec=norm,
        is_combo=True,
        is_modifier_chord=False,
        required_modifiers=tuple(dict.fromkeys(mods)),
        trigger_vks=main_vks,
        suppress_key=True,
        is_solo_alt=False,
    )


@dataclass(frozen=True)
class HookDecision:
    action: str | None = None          # "toggle" | "start" | "stop" | "cmd_toggle" | "cancel" | None
    suppress: bool = False             # Block key from passing to active window
    inject_menu_mask: bool = False     # Send harmless 0xE8 before Alt release to stop menu focus


class HotkeyStateMachine:
    """Pure, testable dual-mode hotkey state machine (Dictation + Selection Command Rewrite)."""

    def __init__(
        self,
        hotkey_spec: str = "both_alt",
        trigger_mode: str = "toggle",
        *,
        command_hotkey_spec: str | None = None,
        debounce_sec: float = 0.12,
        physical_mods_reader: Callable[[], set[str]] | None = None,
    ) -> None:
        self.parsed = parse_hotkey_spec(hotkey_spec)
        self.command_parsed = parse_hotkey_spec(command_hotkey_spec) if command_hotkey_spec else None
        self.trigger_mode = trigger_mode if trigger_mode in ("toggle", "hold") else "toggle"
        self.debounce_sec = max(0.0, float(debounce_sec))
        self._physical_mods_reader = physical_mods_reader
        self.is_recording = False
        self._pressed_modifiers: set[str] = set()

        # Primary dictation tracking
        self._trigger_down = False
        self._trigger_down_at = 0.0
        self._trigger_suppressed = False
        self._last_toggle_at = -10.0
        self._combo_interrupted = False
        self._hold_started = False

        # Secondary command-rewrite chord/combo tracking
        self._cmd_chord_armed = False
        self._cmd_chord_armed_at = 0.0
        self._cmd_chord_interrupted = False
        self._cmd_combo_down = False

    def reconfigure(
        self,
        hotkey_spec: str,
        trigger_mode: str,
        *,
        command_hotkey_spec: str | None = None,
    ) -> None:
        self.parsed = parse_hotkey_spec(hotkey_spec)
        self.command_parsed = parse_hotkey_spec(command_hotkey_spec) if command_hotkey_spec else None
        self.trigger_mode = trigger_mode if trigger_mode in ("toggle", "hold") else "toggle"
        self._trigger_down = False
        self._trigger_suppressed = False
        self._combo_interrupted = False
        self._hold_started = False
        self._cmd_chord_armed = False
        self._cmd_chord_interrupted = False
        self._cmd_combo_down = False

    def _reconcile_modifiers_from_os(self) -> None:
        """Self-heal stuck modifier tracking after Windows sleep or Win+L lock screen."""
        if self._physical_mods_reader is not None:
            try:
                self._pressed_modifiers = set(self._physical_mods_reader())
            except Exception:
                pass

    def _update_modifiers(self, vk: int, is_down: bool) -> None:
        for mod_name, group in MODIFIER_GROUPS.items():
            if vk in group:
                if is_down:
                    self._pressed_modifiers.add(mod_name)
                else:
                    self._pressed_modifiers.discard(mod_name)

    def _mods_match_exactly(self, required: tuple[str, ...]) -> bool:
        return self._pressed_modifiers == set(required)

    def _mods_include(self, required: tuple[str, ...]) -> bool:
        return all(m in self._pressed_modifiers for m in required)

    def _handle_command_hotkey(self, vk: int, is_down: bool, ts: float) -> HookDecision | None:
        """Evaluate secondary command-rewrite hotkey (e.g. ctrl+alt chord or alt+q combo)."""
        cmd = self.command_parsed
        if cmd is None or cmd.spec == self.parsed.spec:
            return None

        # Case A: Pure modifier chord (e.g. ctrl+alt)
        if cmd.is_modifier_chord:
            in_chord = vk in cmd.trigger_vks
            if is_down:
                if in_chord:
                    # Check if chord becomes complete with this key press
                    # Update modifier snapshot temporarily to evaluate
                    sim_mods = set(self._pressed_modifiers)
                    for mod_name, group in MODIFIER_GROUPS.items():
                        if vk in group:
                            sim_mods.add(mod_name)
                    if sim_mods == set(cmd.required_modifiers):
                        if not self._cmd_chord_armed:
                            self._cmd_chord_armed = True
                            self._cmd_chord_armed_at = ts
                            self._cmd_chord_interrupted = False
                            # Ensure primary solo-Alt does not also fire on release
                            self._combo_interrupted = True
                    elif not sim_mods.issubset(set(cmd.required_modifiers)):
                        self._cmd_chord_interrupted = True
                else:
                    # A non-chord key (like A in Ctrl+Alt+A or Del in Ctrl+Alt+Del) was pressed!
                    if self._cmd_chord_armed:
                        self._cmd_chord_interrupted = True
                return None
            else:
                if in_chord and self._cmd_chord_armed:
                    interrupted = self._cmd_chord_interrupted
                    elapsed = ts - self._cmd_chord_armed_at
                    self._cmd_chord_armed = False
                    self._cmd_chord_interrupted = False
                    self._trigger_down = False
                    self._combo_interrupted = False
                    self._update_modifiers(vk, False)
                    if not interrupted and elapsed <= 2.5 and (ts - self._last_toggle_at) >= self.debounce_sec:
                        self._last_toggle_at = ts
                        self.is_recording = not self.is_recording
                        return HookDecision(
                            action="cmd_toggle",
                            suppress=False,
                            inject_menu_mask=("alt" in cmd.required_modifiers),
                        )
                    return HookDecision()
                return None

        # Case B: Single non-modifier key (e.g. f4)
        if not cmd.is_combo:
            if vk in cmd.trigger_vks:
                if is_down:
                    if not self._cmd_combo_down and not self._pressed_modifiers:
                        self._cmd_combo_down = True
                        if (ts - self._last_toggle_at) >= self.debounce_sec:
                            self._last_toggle_at = ts
                            self.is_recording = not self.is_recording
                            return HookDecision(action="cmd_toggle", suppress=True)
                    return HookDecision(suppress=True)
                else:
                    if self._cmd_combo_down:
                        self._cmd_combo_down = False
                        return HookDecision(suppress=True)
            return None

        # Case C: Standard combo (e.g. alt+q, ctrl+shift+space)
        if vk in cmd.trigger_vks:
            if is_down and self._mods_include(cmd.required_modifiers):
                self._combo_interrupted = True
                if not self._cmd_combo_down:
                    self._cmd_combo_down = True
                    if (ts - self._last_toggle_at) >= self.debounce_sec:
                        self._last_toggle_at = ts
                        self.is_recording = not self.is_recording
                        return HookDecision(
                            action="cmd_toggle",
                            suppress=True,
                            inject_menu_mask=("alt" in cmd.required_modifiers),
                        )
                return HookDecision(suppress=True)
            elif not is_down and self._cmd_combo_down:
                self._cmd_combo_down = False
                return HookDecision(suppress=True)
        return None

    def handle_key(self, vk: int, is_down: bool, now: float | None = None) -> HookDecision:
        ts = time.monotonic() if now is None else now

        # Esc cancels active recording immediately (both dictation and command mode)
        if vk == VK_ESCAPE and is_down and self.is_recording:
            self._trigger_down = False
            self._hold_started = False
            self._cmd_chord_armed = False
            self._cmd_combo_down = False
            self.is_recording = False
            return HookDecision(action="cancel", suppress=True)

        # Reconcile physical modifiers when a fresh modifier/trigger key goes down
        if is_down and not self._trigger_down and not self._cmd_chord_armed:
            if vk in self.parsed.trigger_vks or (
                self.command_parsed is not None and vk in self.command_parsed.trigger_vks
            ):
                self._reconcile_modifiers_from_os()

        # Check secondary command-rewrite hotkey first
        cmd_decision = self._handle_command_hotkey(vk, is_down, ts)
        if cmd_decision is not None:
            return cmd_decision

        # Primary dictation hotkey (single key / solo Alt)
        if not self.parsed.is_combo:
            is_trigger = vk in self.parsed.trigger_vks
            if is_trigger:
                if is_down:
                    if not self._trigger_down:
                        self._trigger_down = True
                        self._trigger_down_at = ts
                        self._combo_interrupted = False
                        other_mods = [
                            m for m in self._pressed_modifiers
                            if not (self.parsed.is_solo_alt and m == "alt")
                        ]
                        self._trigger_suppressed = bool(self.parsed.suppress_key and not other_mods)
                        if other_mods:
                            self._combo_interrupted = True
                        elif self.trigger_mode == "hold":
                            self._hold_started = True
                            self.is_recording = True
                            if not self._trigger_suppressed:
                                self._update_modifiers(vk, True)
                            return HookDecision(
                                action="start",
                                suppress=self._trigger_suppressed,
                            )
                    if not self._trigger_suppressed:
                        self._update_modifiers(vk, True)
                    return HookDecision(suppress=self._trigger_suppressed)
                else:
                    was_suppressed = self._trigger_suppressed
                    self._trigger_suppressed = False
                    if not was_suppressed:
                        self._update_modifiers(vk, False)
                    if not self._trigger_down:
                        return HookDecision(suppress=was_suppressed)
                    interrupted = self._combo_interrupted
                    elapsed = ts - self._trigger_down_at
                    was_hold = self._hold_started
                    self._trigger_down = False
                    self._combo_interrupted = False
                    self._hold_started = False
                    need_mask = self.parsed.is_solo_alt and not was_suppressed

                    if interrupted:
                        if was_hold and self.is_recording:
                            self.is_recording = False
                            return HookDecision(action="cancel", suppress=was_suppressed)
                        return HookDecision(suppress=was_suppressed)

                    if self.trigger_mode == "hold":
                        if was_hold:
                            self.is_recording = False
                            return HookDecision(
                                action="stop",
                                suppress=was_suppressed,
                                inject_menu_mask=need_mask,
                            )
                        return HookDecision(suppress=was_suppressed)

                    if elapsed <= 2.5 and (ts - self._last_toggle_at) >= self.debounce_sec:
                        self._last_toggle_at = ts
                        self.is_recording = not self.is_recording
                        return HookDecision(
                            action="toggle",
                            suppress=was_suppressed,
                            inject_menu_mask=need_mask,
                        )
                    return HookDecision(
                        suppress=was_suppressed,
                        inject_menu_mask=need_mask,
                    )
            else:
                if is_down and self._trigger_down:
                    self._combo_interrupted = True
                self._update_modifiers(vk, is_down)
                return HookDecision()

        # Primary dictation combo hotkey (e.g. alt+space, ctrl+win)
        is_main = vk in self.parsed.trigger_vks
        if is_down:
            if is_main and self._mods_include(self.parsed.required_modifiers):
                if not self._trigger_down:
                    self._trigger_down = True
                    if self.trigger_mode == "hold":
                        self._hold_started = True
                        self.is_recording = True
                        return HookDecision(
                            action="start",
                            suppress=True,
                            inject_menu_mask=("alt" in self.parsed.required_modifiers),
                        )
                    if (ts - self._last_toggle_at) >= self.debounce_sec:
                        self._last_toggle_at = ts
                        self.is_recording = not self.is_recording
                        return HookDecision(
                            action="toggle",
                            suppress=True,
                            inject_menu_mask=("alt" in self.parsed.required_modifiers),
                        )
                return HookDecision(suppress=True)
            self._update_modifiers(vk, True)
            return HookDecision()
        else:
            self._update_modifiers(vk, False)
            if self._trigger_down and (
                is_main or not self._mods_include(self.parsed.required_modifiers)
            ):
                was_hold = self._hold_started
                self._trigger_down = False
                self._hold_started = False
                if self.trigger_mode == "hold" and was_hold:
                    self.is_recording = False
                    return HookDecision(
                        action="stop",
                        suppress=is_main,
                        inject_menu_mask=("alt" in self.parsed.required_modifiers),
                    )
                return HookDecision(suppress=is_main)
            return HookDecision()


# ---------------------------------------------------------------------------
# Win32 SendInput + WH_KEYBOARD_LL implementation
# ---------------------------------------------------------------------------

class _KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wintypes.DWORD),
        ("scanCode", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [("ki", _KEYBDINPUT), ("mi", _MOUSEINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUT_UNION)]


_HOOKPROC = ctypes.WINFUNCTYPE(
    ctypes.c_ssize_t,
    ctypes.c_int,
    wintypes.WPARAM,
    wintypes.LPARAM,
)


def _send_menu_mask_key() -> None:
    """Send harmless unassigned VK 0xE8 so releasing solo Alt never activates window menu bar."""
    user32 = ctypes.windll.user32
    inputs = (_INPUT * 2)()
    inputs[0].type = INPUT_KEYBOARD
    inputs[0].u.ki = _KEYBDINPUT(VK_MENU_MASK, 0, 0, 0, INJECTED_MAGIC)
    inputs[1].type = INPUT_KEYBOARD
    inputs[1].u.ki = _KEYBDINPUT(VK_MENU_MASK, 0, KEYEVENTF_KEYUP, 0, INJECTED_MAGIC)
    user32.SendInput(2, ctypes.byref(inputs), ctypes.sizeof(_INPUT))


def _send_menu_mask_and_release_alt(vk: int) -> bool:
    """Atomically inject VK 0xE8 down/up strictly before Alt key-up to prevent menu-bar focus."""
    user32 = ctypes.windll.user32
    inputs = (_INPUT * 3)()
    inputs[0].type = INPUT_KEYBOARD
    inputs[0].u.ki = _KEYBDINPUT(VK_MENU_MASK, 0, 0, 0, INJECTED_MAGIC)
    inputs[1].type = INPUT_KEYBOARD
    inputs[1].u.ki = _KEYBDINPUT(VK_MENU_MASK, 0, KEYEVENTF_KEYUP, 0, INJECTED_MAGIC)
    alt_flags = KEYEVENTF_KEYUP | (KEYEVENTF_EXTENDEDKEY if vk == VK_RMENU else 0)
    inputs[2].type = INPUT_KEYBOARD
    inputs[2].u.ki = _KEYBDINPUT(vk, 0, alt_flags, 0, INJECTED_MAGIC)
    return int(user32.SendInput(3, ctypes.byref(inputs), ctypes.sizeof(_INPUT))) == 3


def _query_physical_modifiers() -> set[str]:
    """Read live physical modifier state from Win32 to prevent stuck keys after sleep/lock."""
    user32 = ctypes.windll.user32
    held: set[str] = set()
    for mod_name, group in MODIFIER_GROUPS.items():
        if any((user32.GetAsyncKeyState(vk) & 0x8000) != 0 for vk in group):
            held.add(mod_name)
    return held


class GlobalHotkeyListener:
    """Background Win32 message-loop thread hosting WH_KEYBOARD_LL."""

    def __init__(
        self,
        *,
        hotkey_spec: str = "both_alt",
        trigger_mode: str = "toggle",
        command_hotkey_spec: str | None = "ctrl+alt",
        on_action: Callable[[str], None] | None = None,
    ) -> None:
        self.state = HotkeyStateMachine(
            hotkey_spec=hotkey_spec,
            trigger_mode=trigger_mode,
            command_hotkey_spec=command_hotkey_spec,
            physical_mods_reader=_query_physical_modifiers,
        )
        self._on_action = on_action
        self._thread: threading.Thread | None = None
        self._thread_id: int | None = None
        self._hook_handle = None
        self._hook_proc_ref = None
        self._paused = False
        self._ready = threading.Event()
        self._lock = threading.Lock()

    def set_paused(self, paused: bool) -> None:
        self._paused = paused

    def sync_recording_state(self, recording: bool) -> None:
        with self._lock:
            self.state.is_recording = recording

    def reconfigure(
        self,
        hotkey_spec: str,
        trigger_mode: str,
        *,
        command_hotkey_spec: str | None = None,
    ) -> None:
        with self._lock:
            self.state.reconfigure(
                hotkey_spec,
                trigger_mode,
                command_hotkey_spec=command_hotkey_spec,
            )

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._ready.clear()
        self._thread = threading.Thread(
            target=self._run_loop, daemon=True, name="win-hotkey-hook"
        )
        self._thread.start()
        self._ready.wait(timeout=3.0)

    def stop(self) -> None:
        tid = self._thread_id
        if tid:
            try:
                ctypes.windll.user32.PostThreadMessageW(tid, WM_QUIT, 0, 0)
            except Exception:
                pass
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        self._thread = None
        self._thread_id = None

    def _run_loop(self) -> None:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        self._thread_id = int(kernel32.GetCurrentThreadId())

        user32.SetWindowsHookExW.argtypes = [
            ctypes.c_int,
            _HOOKPROC,
            wintypes.HINSTANCE,
            wintypes.DWORD,
        ]
        user32.SetWindowsHookExW.restype = wintypes.HANDLE
        user32.CallNextHookEx.argtypes = [
            wintypes.HANDLE,
            ctypes.c_int,
            wintypes.WPARAM,
            wintypes.LPARAM,
        ]
        user32.CallNextHookEx.restype = ctypes.c_ssize_t
        user32.UnhookWindowsHookEx.argtypes = [wintypes.HANDLE]
        user32.UnhookWindowsHookEx.restype = wintypes.BOOL

        def _low_level_proc(n_code: int, w_param: int, l_param: int) -> int:
            if n_code == 0 and not self._paused:
                kb = ctypes.cast(l_param, ctypes.POINTER(_KBDLLHOOKSTRUCT)).contents
                if kb.dwExtraInfo == INJECTED_MAGIC or (kb.flags & LLKHF_INJECTED):
                    return user32.CallNextHookEx(self._hook_handle, n_code, w_param, l_param)

                is_down = w_param in (WM_KEYDOWN, WM_SYSKEYDOWN)
                is_up = w_param in (WM_KEYUP, WM_SYSKEYUP)
                if is_down or is_up:
                    vk = int(kb.vkCode)
                    with self._lock:
                        decision = self.state.handle_key(vk, is_down)
                    suppress = decision.suppress
                    if decision.inject_menu_mask:
                        if not suppress and is_up and vk in ALT_VKS:
                            suppress = _send_menu_mask_and_release_alt(vk)
                        else:
                            _send_menu_mask_key()
                    if decision.action and self._on_action is not None:
                        action = decision.action
                        threading.Thread(
                            target=self._safe_dispatch,
                            args=(action,),
                            daemon=True,
                        ).start()
                    if suppress:
                        return 1
            return user32.CallNextHookEx(self._hook_handle, n_code, w_param, l_param)

        self._hook_proc_ref = _HOOKPROC(_low_level_proc)
        self._hook_handle = user32.SetWindowsHookExW(
            WH_KEYBOARD_LL,
            self._hook_proc_ref,
            None,
            0,
        )
        self._ready.set()
        if not self._hook_handle:
            logger.error("Failed installing WH_KEYBOARD_LL hook")
            return

        msg = wintypes.MSG()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            if self._hook_handle:
                user32.UnhookWindowsHookEx(self._hook_handle)
                self._hook_handle = None

    def _safe_dispatch(self, action: str) -> None:
        try:
            if self._on_action is not None:
                self._on_action(action)
        except Exception as exc:
            logger.exception("Error handling hotkey action %s: %s", action, exc)

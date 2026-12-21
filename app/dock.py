"""Dock the tracker window beside melonDS (Windows only).

While an emulator window is open, the tracker snaps to its right edge (or left, if
there's no room), matches its height, stays on top, and follows it around. When the
emulator closes, the tracker goes back to where it was.
"""
from __future__ import annotations

import ctypes
import sys
import threading
import time
from ctypes import wintypes

import livemem

DOCK_WIDTH = 440  # at 100% scaling
MIN_HEIGHT = 560

if sys.platform == "win32":
    _u32 = ctypes.WinDLL("user32", use_last_error=True)
    _dwm = ctypes.WinDLL("dwmapi")
    _WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    _u32.EnumWindows.argtypes = [_WNDENUMPROC, wintypes.LPARAM]
    _u32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _u32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                  ctypes.c_int, ctypes.c_int, wintypes.UINT]
    _u32.MonitorFromWindow.restype = wintypes.HANDLE
    _u32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
    _u32.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
    _u32.GetWindow.restype = wintypes.HWND
    _u32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
    _u32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    _u32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    _u32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
    _u32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    _u32.SetForegroundWindow.argtypes = [wintypes.HWND]
    _u32.GetForegroundWindow.restype = wintypes.HWND
    _u32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _u32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    _WINEVENTPROC = ctypes.WINFUNCTYPE(None, wintypes.HANDLE, wintypes.DWORD, wintypes.HWND, wintypes.LONG,
                                       wintypes.LONG, wintypes.DWORD, wintypes.DWORD)
    _u32.SetWinEventHook.restype = wintypes.HANDLE
    _u32.SetWinEventHook.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.HMODULE, _WINEVENTPROC,
                                     wintypes.DWORD, wintypes.DWORD, wintypes.DWORD]
    _dwm.DwmGetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
    for fn in ("IsWindowVisible", "IsIconic", "IsZoomed", "GetWindowTextLengthW", "IsWindow", "GetDpiForWindow"):
        getattr(_u32, fn).argtypes = [wintypes.HWND]

NEUTRAL_CLASSES = {"Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Progman", "WorkerW", "MultitaskingViewFrame",
                   "XamlExplorerHostIslandWindow", "TopLevelWindowForOverflowXamlIsland", "ForegroundStaging"}
HWND_TOPMOST, HWND_NOTOPMOST = wintypes.HWND(-1), wintypes.HWND(-2)
SWP_NOACTIVATE = 0x0010
SWP_NOMOVE_NOSIZE = 0x0001 | 0x0002


class _MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]


def _rect(hwnd):
    r = wintypes.RECT()
    _u32.GetWindowRect(hwnd, ctypes.byref(r))
    return [r.left, r.top, r.right, r.bottom]


def _frame(hwnd):
    """Visible bounds (without the invisible resize border Windows 10/11 adds)."""
    r = wintypes.RECT()
    if _dwm.DwmGetWindowAttribute(wintypes.HWND(hwnd), 9, ctypes.byref(r), ctypes.sizeof(r)) == 0:
        return [r.left, r.top, r.right, r.bottom]
    return _rect(hwnd)


def _work_area(hwnd):
    mi = _MONITORINFO()
    mi.cbSize = ctypes.sizeof(mi)
    _u32.GetMonitorInfoW(_u32.MonitorFromWindow(hwnd, 2), ctypes.byref(mi))
    w = mi.rcWork
    return [w.left, w.top, w.right, w.bottom]


def find_emulator_window():
    """Largest visible top-level window owned by a running emulator, or None."""
    pids = set(livemem.emulator_pids())
    if not pids:
        return None
    found = []

    def cb(hwnd, _):
        pid = wintypes.DWORD()
        _u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value in pids and _u32.IsWindowVisible(hwnd) and _u32.GetWindowTextLengthW(hwnd) \
                and not _u32.GetWindow(hwnd, 4):  # GW_OWNER: skip dialogs
            l, t, r, b = _rect(hwnd)
            found.append(((r - l) * (b - t), hwnd))
        return True

    _u32.EnumWindows(_WNDENUMPROC(cb), 0)
    return max(found)[1] if found else None


class Docker(threading.Thread):
    def __init__(self, store):
        super().__init__(daemon=True)
        self.store = store
        self.hwnd = None       # our window, set once it's shown
        self.left_hwnd = None  # the boss column (a second, frameless window)
        self.docked = False
        self.saved = None      # our rect before docking
        self.wake = threading.Event()
        self.emu = None
        self.on_top = None     # are the columns currently above everything?

    @property
    def enabled(self):
        return self.store.db["settings"].get("dock", True)

    def run(self):
        if sys.platform != "win32":
            return
        try:  # per-monitor DPI aware: every rect below is in real pixels, whatever the scaling
            _u32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
        except Exception:
            pass
        threading.Thread(target=self._hook_events, daemon=True).start()
        while True:
            try:
                self.step()
            except Exception:
                pass
            self.wake.wait(0.4)
            self.wake.clear()

    def _hook_events(self):
        """React instantly when the foreground app changes or the emulator moves."""
        def on_event(_hook, event, hwnd, id_object, _child, _thread, _time):
            if event == 3 or (id_object == 0 and hwnd and hwnd == self.emu):
                self.wake.set()
        self._proc = _WINEVENTPROC(on_event)  # keep a reference alive
        _u32.SetWinEventHook(3, 3, None, self._proc, 0, 0, 0)            # EVENT_SYSTEM_FOREGROUND
        _u32.SetWinEventHook(0x800B, 0x800B, None, self._proc, 0, 0, 0)  # EVENT_OBJECT_LOCATIONCHANGE
        msg = wintypes.MSG()
        while _u32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            _u32.TranslateMessage(ctypes.byref(msg))
            _u32.DispatchMessageW(ctypes.byref(msg))

    def _game_in_front(self, emu):
        """True while the emulator (or one of our columns) is the active app; None if unclear."""
        fg = _u32.GetForegroundWindow()
        if not fg:
            return None
        if fg in (self.hwnd, self.left_hwnd, emu):
            return True
        pid = wintypes.DWORD()
        _u32.GetWindowThreadProcessId(fg, ctypes.byref(pid))
        if pid.value in livemem.emulator_pids():
            return True  # melonDS's own dialogs count as melonDS
        cls = ctypes.create_unicode_buffer(64)
        _u32.GetClassNameW(fg, cls, 64)
        if cls.value in NEUTRAL_CLASSES:
            return None  # taskbar, desktop, alt-tab: keep whatever we were doing
        return False

    def step(self):
        me = self.hwnd
        if not me or not _u32.IsWindow(me):
            return
        emu = find_emulator_window() if self.enabled else None
        self.emu = emu
        if not emu or _u32.IsIconic(emu):
            if self.docked and not emu:
                self.undock()
            self._show(self.left_hwnd, False)  # no emulator on screen: hide the boss column
            return
        if _u32.IsIconic(me):
            return  # the user minimized us; leave it
        if not self.docked:
            self.saved = _rect(me)
            self.docked = True
            self.on_top = None
            self._noactivate(me, True)
            self.store.rev += 1
        scale = (_u32.GetDpiForWindow(me) or 96) / 96
        el, et, er, eb = _frame(emu)
        wl, wt, wr, wb = _work_area(emu)
        width = int(DOCK_WIDTH * scale)
        height = min(max(eb - et, int(MIN_HEIGHT * scale)), wb - wt)
        top = min(max(et, wt), wb - height)
        lh = self.left_hwnd if self.left_hwnd and _u32.IsWindow(self.left_hwnd) else None
        if er + width <= wr and el - width >= wl:   # room on both sides: sit outside the emulator
            right_x, left_x, w = er, el - width, width
        else:  # overlay the black bars beside the DS screens, filling them
            w = self._bar_width(emu, scale) or width
            right_x, left_x = min(er, wr) - w, max(el, wl)
        self._place(me, right_x, top, w, height)
        if lh:
            self._tool_window(lh)
            appeared = not _u32.IsWindowVisible(lh)
            self._show(lh, True)
            self._noactivate(lh, True)
            self._place(lh, left_x, top, w, height, relayout=appeared)
        # stay above the game only while it's the app in front; otherwise drop behind whatever is
        front = self._game_in_front(emu)
        if front is None:
            front = self.on_top if self.on_top is not None else True
        for h in (me, lh):
            if not h:
                continue
            if front:
                if self._below(h, emu) or not self._topmost(h) or self.on_top is not True:
                    # NOTOPMOST first: re-asserting TOPMOST on a window that already has the bit can
                    # leave it under the game after it was tucked behind another app
                    _u32.SetWindowPos(h, HWND_NOTOPMOST, 0, 0, 0, 0, SWP_NOACTIVATE | SWP_NOMOVE_NOSIZE)
                    _u32.SetWindowPos(h, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOACTIVATE | SWP_NOMOVE_NOSIZE)
            elif not front and self.on_top is not False:
                _u32.SetWindowPos(h, HWND_NOTOPMOST, 0, 0, 0, 0, SWP_NOACTIVATE | SWP_NOMOVE_NOSIZE)
                fg = _u32.GetForegroundWindow()
                if fg:  # tuck in right behind the app the user switched to
                    _u32.SetWindowPos(h, fg, 0, 0, 0, 0, SWP_NOACTIVATE | SWP_NOMOVE_NOSIZE)
        self.on_top = front

    @staticmethod
    def _bar_width(emu, scale):
        """Width of the black bar beside the DS screens (melonDS's vertical layout), or None."""
        r = wintypes.RECT()
        if not _u32.GetClientRect(emu, ctypes.byref(r)) or r.bottom <= 0:
            return None
        menu = int(24 * scale)  # melonDS's menu bar sits inside the client area
        screens = (r.bottom - menu) * 256 / 384  # two 256x192 screens stacked, aspect kept
        bar = int((r.right - screens) / 2) - int(6 * scale)
        if bar < int(300 * scale):
            return None  # wide/horizontal layout: no usable bar, fall back to the fixed width
        return min(bar, int(900 * scale))

    def _place(self, hwnd, left, top, width, height, relayout=False):
        # convert visible bounds -> window rect (add the invisible resize border back)
        r, f = _rect(hwnd), _frame(hwnd)
        bl, bt, br, bb = f[0] - r[0], f[1] - r[1], r[2] - f[2], r[3] - f[3]
        target = [left - bl, top - bt, left + width + br, top + height + bb]
        flags = SWP_NOACTIVATE | 0x0004  # SWP_NOZORDER: z-order is handled in step()
        if relayout:  # resized while hidden: bump the size so the web view re-lays out to fill it
            _u32.SetWindowPos(hwnd, None, target[0], target[1], target[2] - target[0],
                              target[3] - target[1] - 1, flags)
            r = None
        if r != target:
            _u32.SetWindowPos(hwnd, None, target[0], target[1], target[2] - target[0],
                              target[3] - target[1], flags)

    @staticmethod
    def _show(hwnd, visible):
        if hwnd and _u32.IsWindow(hwnd) and bool(_u32.IsWindowVisible(hwnd)) != visible:
            _u32.ShowWindow(hwnd, 4 if visible else 0)  # SW_SHOWNOACTIVATE / SW_HIDE

    def _tool_window(self, hwnd):
        """No taskbar button for the boss column (style only takes effect while hidden)."""
        ex = _u32.GetWindowLongW(hwnd, -20)
        if not ex & 0x80:  # WS_EX_TOOLWINDOW
            _u32.ShowWindow(hwnd, 0)
            _u32.SetWindowLongW(hwnd, -20, (ex | 0x80) & ~0x40000)  # & ~WS_EX_APPWINDOW

    @staticmethod
    def _noactivate(hwnd, on):
        """Clicking/scrolling a docked column shouldn't pull keyboard focus away from the game."""
        ex = _u32.GetWindowLongW(hwnd, -20)
        new = (ex | 0x08000000) if on else (ex & ~0x08000000)  # WS_EX_NOACTIVATE
        if new != ex:
            _u32.SetWindowLongW(hwnd, -20, new)

    def keyboard(self, column, on):
        """Let a docked column take the keyboard (to type a search), then hand it back to the game."""
        hwnd = self.left_hwnd if column == "left" else self.hwnd
        if not (self.docked and hwnd and _u32.IsWindow(hwnd)):
            return
        self._noactivate(hwnd, not on)
        if on:
            _u32.SetForegroundWindow(hwnd)
        else:
            emu = find_emulator_window()
            if emu:
                _u32.SetForegroundWindow(emu)

    @staticmethod
    def _below(hwnd, other):
        """Is hwnd somewhere under `other` in the z-order?"""
        h = _u32.GetWindow(other, 2)  # GW_HWNDNEXT: walk down from the emulator
        for _ in range(2000):
            if not h:
                return False
            if h == hwnd:
                return True
            h = _u32.GetWindow(h, 2)
        return False

    @staticmethod
    def _topmost(hwnd):
        return bool(_u32.GetWindowLongW(hwnd, -20) & 0x8)  # GWL_EXSTYLE & WS_EX_TOPMOST

    def undock(self):
        me = self.hwnd
        self.docked = False
        self.store.rev += 1
        self._show(self.left_hwnd, False)
        if me and _u32.IsWindow(me):
            self._noactivate(me, False)
            if self.saved:
                l, t, r, b = self.saved
                _u32.SetWindowPos(me, HWND_NOTOPMOST, l, t, r - l, b - t, SWP_NOACTIVATE)
            else:
                _u32.SetWindowPos(me, HWND_NOTOPMOST, 0, 0, 0, 0, SWP_NOACTIVATE | SWP_NOMOVE_NOSIZE)

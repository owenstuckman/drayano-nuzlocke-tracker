"""Drayano Nuzlocke Tracker - desktop app (pywebview / native WebView2 window)."""
from __future__ import annotations

import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import webview  # noqa: E402

from store import Store  # noqa: E402
import livemem  # noqa: E402

SAVE_EXT = (".sav", ".dsv")
FULL_RESCAN_SECS = 60
SKIP_DIRS = {"GitHub", "node_modules", ".git", "__pycache__", "venv", ".venv", "site-packages",
             "My Music", "My Pictures", "My Videos", "WindowsPowerShell"}
BASE = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))  # PyInstaller bundle or source
UI = os.path.join(BASE, "ui", "index.html")
ICON = os.path.join(BASE, "ui", "icon.ico")
APP_ID = "Drayano.NuzlockeTracker"


class Watcher(threading.Thread):
    """Rescans watched folders every 30s and polls known saves every 2s."""

    def __init__(self, store: Store):
        super().__init__(daemon=True)
        self.store = store
        self.known: dict[str, float] = {}
        self.last_scan = 0.0
        self.status = "starting"
        self.wake = threading.Event()
        self.force = False  # next scan re-reads every save, not just changed ones
        self.known_paths: list[str] = []
        self.last_full = time.time()
        self.live = livemem.LiveReader()
        self.live_bytes = {}  # live save path -> (mtime, bytes)
        self.last_live = 0.0

    def find_saves(self):
        found = []
        for root in self.store.db["settings"]["watch_dirs"]:
            if not os.path.isdir(root):
                continue
            base_depth = root.rstrip("\\/").count(os.sep)
            for dirpath, dirnames, filenames in os.walk(root):
                dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
                if dirpath.count(os.sep) - base_depth >= 7:
                    dirnames[:] = []
                for fn in filenames:
                    if fn.lower().endswith(SAVE_EXT):
                        found.append(os.path.join(dirpath, fn))
        return sorted(set(found))

    def poll_live(self):
        """Read the party from a running emulator for whichever current run it is playing."""
        try:
            with self.store.lock:
                targets = self.store.live_targets()
            todo = []
            for rid, gen, path in targets:
                mt = os.stat(path).st_mtime
                if self.live_bytes.get(path, (None,))[0] != mt:
                    with open(path, "rb") as f:
                        self.live_bytes[path] = (mt, f.read())
                todo.append((rid, gen, self.live_bytes[path][1]))
            # cheap cached reads first; a memory scan only if no game is locked on yet
            for allow_scan in (False, True):
                for rid, gen, data in todo:
                    got = self.live.read_party(data, gen, allow_scan=allow_scan)
                    if got:
                        party, playtime = got
                        boxes = self.live.read_boxes(data, gen)
                        self.store.set_live(rid, [m.to_dict() for m in party], playtime,
                                            None if boxes is None else [m.to_dict() for m in boxes],
                                            self.live.read_progress(data, gen))
                        return
        except Exception as e:
            self.status = f"live read error: {e}"

    def run(self):
        while True:
            try:
                now = time.time()
                if now - self.last_full > FULL_RESCAN_SECS:  # once a minute: re-read every save by content
                    self.force, self.last_full = True, now
                    self.last_scan = 0
                if now - self.last_scan > 30 or not self.known:
                    self.status = "scanning"
                    paths = self.find_saves()
                    self.known = {p: self.known.get(p, 0) for p in paths}
                    self.last_scan = now
                    force, self.force = self.force, False
                    moved = set(paths) != set(self.known_paths)
                    self.known_paths = paths
                    with self.store.lock:
                        self.store.ingest_many(paths, force=force)
                        if moved:  # live/won state can change without any save changing
                            self.store.rev += 1
                    for p in paths:
                        try:
                            self.known[p] = os.stat(p).st_mtime
                        except OSError:
                            pass
                changed = []
                for p, mt in list(self.known.items()):
                    try:
                        cur = os.stat(p).st_mtime
                    except OSError:
                        continue
                    if cur != mt:
                        changed.append(p)
                if changed:
                    time.sleep(0.5)  # let the emulator finish writing
                    with self.store.lock:
                        self.store.ingest_many(changed)
                    for p in changed:
                        self.known[p] = os.stat(p).st_mtime
                if now - self.last_live > 3:
                    self.last_live = now
                    self.poll_live()
                self.status = f"watching {len(self.known)} save files" + (" · reading game live" if self.live.cache else "")
            except Exception as e:  # keep the watcher alive no matter what
                self.status = f"error: {e}"
            self.wake.wait(2)
            self.wake.clear()


class Api:
    def __init__(self, store: Store, watcher: Watcher, column: str = "main"):
        self._store = store
        self._watcher = watcher
        self._docker = None  # desktop window only
        self._column = column  # "main" window, or a docked column: "left" (next boss) / "right" (team)

    def get_rev(self):
        return {"rev": self._store.rev, "status": self._watcher.status,
                "docked": bool(self._column != "main" and self._docker and self._docker.docked),
                "dock": self._store.db["settings"].get("dock", True), "can_dock": self._docker is not None,
                "column": self._column, "two_cols": bool(self._docker and self._docker.left_hwnd)}

    def set_dock(self, enabled):
        with self._store.lock:
            self._store.db["settings"]["dock"] = bool(enabled)
            self._store.save()
        if self._docker:
            self._docker.wake.set()
        return True

    def get_runs(self):
        return {"rev": self._store.rev, "runs": self._store.summary(),
                "settings": self._store.db["settings"], "status": self._watcher.status}

    def get_run(self, run_id):
        with self._store.lock:
            return self._store.run_view(run_id)

    def keyboard(self, on):
        """A docked column wants (or is done with) the keyboard."""
        if self._docker:
            self._docker.keyboard(self._column, bool(on))
        return True

    def get_trainers(self, run_id, lo=0, hi=999, query="", cap_index=None, loc=None):
        with self._store.lock:
            return self._store.trainers(run_id, lo, hi, query, cap_index, loc)

    def new_run_plan(self, run_id):
        return self._store.new_run_plan(run_id)

    def new_run(self, run_id):
        try:
            res = self._store.new_run(run_id)
        except Exception as e:  # surface file errors (e.g. save locked by the emulator)
            return {"error": str(e)}
        self._watcher.last_scan = 0
        self._watcher.wake.set()
        return res

    def set_status(self, run_id, mon_key, status):
        self._store.set_override(run_id, mon_key, status)
        return True

    def set_primary(self, run_id, loc, mon_key):
        self._store.set_primary(run_id, loc, mon_key)
        return True

    def add_manual(self, run_id, loc, status, note=""):
        self._store.add_manual(run_id, loc, status, note)
        return True

    def remove_manual(self, run_id, mid):
        self._store.remove_manual(run_id, mid)
        return True

    def update_run(self, run_id, fields):
        self._store.update_run(run_id, **fields)
        return True

    def import_files(self):
        win = webview.windows[0]
        paths = win.create_file_dialog(webview.OPEN_DIALOG, allow_multiple=True,
                                       file_types=("Save files (*.sav;*.dsv)", "All files (*.*)"))
        if not paths:
            return 0
        return self._store.ingest_many(list(paths))

    def import_folder(self):
        win = webview.windows[0]
        res = win.create_file_dialog(webview.FOLDER_DIALOG)
        if not res:
            return 0
        folder = res[0] if isinstance(res, (list, tuple)) else res
        paths = []
        for dp, _, fns in os.walk(folder):
            paths += [os.path.join(dp, f) for f in fns if f.lower().endswith(SAVE_EXT)]
        return self._store.ingest_many(paths)

    def add_watch_dir(self):
        win = webview.windows[0]
        res = win.create_file_dialog(webview.FOLDER_DIALOG)
        if not res:
            return False
        folder = res[0] if isinstance(res, (list, tuple)) else res
        with self._store.lock:
            dirs = self._store.db["settings"]["watch_dirs"]
            if folder not in dirs:
                dirs.append(folder)
            self._store.save()
        self._watcher.last_scan = 0
        self._watcher.wake.set()
        return True

    def remove_watch_dir(self, folder):
        with self._store.lock:
            dirs = self._store.db["settings"]["watch_dirs"]
            if folder in dirs:
                dirs.remove(folder)
            self._store.save()
        return True

    def set_setting(self, key, value):
        if key not in ("grave_box",):
            return False
        with self._store.lock:
            self._store.db["settings"][key] = value
            self._store.save()
        return True

    def rescan(self):
        self._watcher.force = True
        self._watcher.last_scan = 0
        self._watcher.wake.set()
        return True

    def copy_text(self, text):
        return _set_clipboard(text)

    def open_folder(self, path):
        folder = path if os.path.isdir(path) else os.path.dirname(path)
        if os.path.isdir(folder):
            os.startfile(folder)
        return True


def _set_clipboard(text: str) -> bool:
    """Win32 clipboard (unicode), used when the webview can't reach navigator.clipboard."""
    if sys.platform != "win32":
        return False
    import ctypes
    from ctypes import wintypes
    k32, u32 = ctypes.windll.kernel32, ctypes.windll.user32
    k32.GlobalAlloc.restype = wintypes.HGLOBAL
    k32.GlobalLock.restype = ctypes.c_void_p
    k32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    k32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    u32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    data = text.replace(chr(10), chr(13) + chr(10)).encode("utf-16-le") + bytes(2)
    if not u32.OpenClipboard(None):
        return False
    try:
        u32.EmptyClipboard()
        h = k32.GlobalAlloc(0x0002, len(data))  # GMEM_MOVEABLE
        ctypes.memmove(k32.GlobalLock(h), data, len(data))
        k32.GlobalUnlock(h)
        return bool(u32.SetClipboardData(13, h))  # CF_UNICODETEXT
    finally:
        u32.CloseClipboard()


def _window_handle(win, docker, attr="hwnd"):
    """Hand a native window handle to the docker (read on the UI thread)."""
    try:
        from System import Action
        form = win.native
        form.Invoke(Action(lambda: setattr(docker, attr, int(form.Handle.ToInt64()))))
    except Exception:
        pass


def _set_window_icon(win):
    """pywebview's WinForms backend has no icon option; set it on the native Form."""
    try:
        from System import Action  # pythonnet, bundled with pywebview on Windows
        from System.Drawing import Icon
        form = win.native
        form.Invoke(Action(lambda: setattr(form, "Icon", Icon(ICON))))
    except Exception:
        pass


def main():
    if sys.platform == "win32":
        try:  # own taskbar group + icon instead of Python's
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
        except Exception:
            pass
    store = Store()
    watcher = Watcher(store)
    watcher.start()
    api = Api(store, watcher)
    win = webview.create_window("Drayano Nuzlocke Tracker", UI, js_api=api,
                                width=1360, height=880, min_size=(380, 480), background_color="#1d1d1f")
    win.events.shown += lambda: _set_window_icon(win)
    if sys.platform == "win32" and "--selftest" not in sys.argv:
        import dock
        docker = dock.Docker(store)
        api._docker = docker
        # the main window stays a normal full tracker; two frameless columns sit beside the emulator
        right_api = Api(store, watcher, column="right")
        right_api._docker = docker
        right = webview.create_window("Nuzlocke Tracker - team", UI, js_api=right_api, width=440, height=800,
                                      x=-3000, y=0, frameless=True, easy_drag=False, min_size=(300, 400),
                                      background_color="#1d1d1f")
        def right_shown():
            _set_window_icon(right)
            _window_handle(right, docker, "hwnd")
        right.events.shown += right_shown
        left_api = Api(store, watcher, column="left")
        left_api._docker = docker
        left = webview.create_window("Nuzlocke Tracker - next boss", UI, js_api=left_api, width=440, height=800,
                                     x=-3000, y=0, frameless=True, easy_drag=False, min_size=(300, 400),
                                     background_color="#1d1d1f")
        def left_shown():
            _set_window_icon(left)
            _window_handle(left, docker, "left_hwnd")
        left.events.shown += left_shown
        docker.start()
    func = None
    if "--selftest" in sys.argv:  # report what the page rendered, then quit (used to verify builds)
        def func():
            time.sleep(8)
            res = win.evaluate_js("JSON.stringify({runs: document.querySelectorAll('.run-card').length,"
                                  " encounters: document.querySelectorAll('#encBody tr').length})")
            with open(os.path.join(store.path + ".selftest"), "w") as f:
                f.write(str(res))
            win.destroy()
    webview.start(func, debug="--debug" in sys.argv, icon=ICON)


if __name__ == "__main__":
    main()

"""'New run': archive the live save into the 'old' folder, then restore a start save if there is one."""
from __future__ import annotations

import os
import shutil
import subprocess
import time

OLD_NAMES = ("old",)                      # folder name contains one of these -> archive folder
START_NAMES = ("start", "base", "fresh")  # folder name contains one of these -> start-save folder
WIN_NAMES = ("win", "victor", "beat", "champ", "hall of fame")  # folder of finished (won) runs
EMULATORS = ("desmume", "melonds", "no$gba", "drastic", "mgba", "visualboyadvance", "vba")
SAVE_EXT = (".sav", ".dsv")


def _subdir(folder: str, names) -> str | None:
    try:
        for d in sorted(os.listdir(folder)):
            if os.path.isdir(os.path.join(folder, d)) and any(n in d.lower() for n in names):
                return os.path.join(folder, d)
    except OSError:
        pass
    return None


def _start_save(start_dir: str | None, live_name: str) -> str | None:
    """Prefer a save with the live save's file name; else the most recently modified save."""
    if not start_dir:
        return None
    same = os.path.join(start_dir, live_name)
    if os.path.isfile(same):
        return same
    saves = [os.path.join(start_dir, f) for f in os.listdir(start_dir) if f.lower().endswith(SAVE_EXT)]
    return max(saves, key=os.path.getmtime) if saves else None


def _subdirs(folder: str, names) -> list[str]:
    try:
        return [os.path.join(folder, d) for d in sorted(os.listdir(folder))
                if os.path.isdir(os.path.join(folder, d)) and any(n in d.lower() for n in names)]
    except OSError:
        return []


def is_won_path(path: str) -> bool:
    """Save sits in a 'winners' (or similar) folder."""
    return any(n in os.path.basename(os.path.dirname(path)).lower() for n in WIN_NAMES)


def attempt_number(live_path: str) -> int:
    """Current attempt = earlier runs' saves (the 'old' folder plus any 'winners' folder) + 1."""
    folder = os.path.dirname(live_path)
    dirs = _subdirs(folder, OLD_NAMES)[:1] + _subdirs(folder, WIN_NAMES)
    return 1 + sum(1 for d in dirs for f in os.listdir(d) if f.lower().endswith(SAVE_EXT))


def running_emulators() -> list[str]:
    try:
        out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    except Exception:
        return []
    names = {line.split('","')[0].strip('"') for line in out.splitlines() if line}
    return sorted(n for n in names if any(e in n.lower() for e in EMULATORS))


def plan(live_path: str, attempt: int | None = None) -> dict:
    folder, name = os.path.split(live_path)
    stem, ext = os.path.splitext(name)
    old_dir = _subdir(folder, OLD_NAMES)
    start_dir = _subdir(folder, START_NAMES)
    stamp = time.strftime("%Y-%m-%d %H%M", time.localtime(os.path.getmtime(live_path))) \
        if os.path.exists(live_path) else time.strftime("%Y-%m-%d %H%M")
    tag = f" attempt {attempt}" if attempt else ""
    archive_dir = old_dir or os.path.join(folder, "old runs")
    archive = os.path.join(archive_dir, f"{stem} {stamp}{tag}{ext}")
    n = 2
    while os.path.exists(archive):  # never overwrite an archived save
        archive = os.path.join(archive_dir, f"{stem} {stamp}{tag} ({n}){ext}")
        n += 1
    return {"live": live_path, "exists": os.path.exists(live_path), "archive": archive,
            "creates_old_dir": old_dir is None, "start": _start_save(start_dir, name),
            "emulators": running_emulators()}


def execute(p: dict) -> dict:
    os.makedirs(os.path.dirname(p["archive"]), exist_ok=True)
    if p["exists"]:
        shutil.move(p["live"], p["archive"])
    if p["start"]:
        shutil.copy2(p["start"], p["live"])
        # fresh mtime so the watcher sees the change even if the start save is older
        os.utime(p["live"], None)
    return p

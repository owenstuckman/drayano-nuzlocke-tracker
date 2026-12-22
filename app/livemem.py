"""Read the current party straight from a running emulator's memory (read-only).

Gen 4/5 games keep their save data in RAM with the same layout as the .sav file, so we
take the trainer block (name + TID + SID) from the save on disk, find those bytes in the
emulator process, and read the party that sits at the same relative offset. The game
never needs to save for this to work; boxes still only update on an in-game save.
"""
from __future__ import annotations

import ctypes
import struct
import subprocess
import sys
import time
from ctypes import wintypes

from saveparse import G4_LAYOUTS, _pick_block, decode_g4, g4_progress_general, parse_pkm

EMULATORS = ("melonds.exe", "desmume.exe", "desmume-vs2019-x64.exe", "nocashgba.exe", "no$gba.exe")

PROCESS_QUERY_INFORMATION = 0x0400
PROCESS_VM_READ = 0x0010
MEM_COMMIT = 0x1000
READABLE = {0x02, 0x04, 0x08, 0x20, 0x40, 0x80}  # RO, RW, WC, X+R, X+RW, X+WC
CHUNK = 32 * 1024 * 1024


class _MBI(ctypes.Structure):
    _fields_ = [("BaseAddress", ctypes.c_void_p), ("AllocationBase", ctypes.c_void_p),
                ("AllocationProtect", wintypes.DWORD), ("PartitionId", wintypes.WORD),
                ("RegionSize", ctypes.c_size_t), ("State", wintypes.DWORD),
                ("Protect", wintypes.DWORD), ("Type", wintypes.DWORD)]


if sys.platform == "win32":
    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _k32.OpenProcess.restype = wintypes.HANDLE
    _k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _k32.ReadProcessMemory.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p,
                                       ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
    _k32.VirtualQueryEx.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.POINTER(_MBI), ctypes.c_size_t]
    _k32.VirtualQueryEx.restype = ctypes.c_size_t
    _k32.CloseHandle.argtypes = [wintypes.HANDLE]


_pids_cache = (0.0, [])


def emulator_pids() -> list[int]:
    global _pids_cache
    if sys.platform != "win32":
        return []
    if time.time() - _pids_cache[0] < 10:
        return _pids_cache[1]
    try:
        out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    except Exception:
        return []
    pids = []
    for line in out.splitlines():
        parts = [p.strip('"') for p in line.split('","')]
        if len(parts) > 1 and parts[0].lower() in EMULATORS:
            try:
                pids.append(int(parts[1]))
            except ValueError:
                pass
    _pids_cache = (time.time(), pids)
    return pids


def save_anchor(data: bytes, gen: int):
    """(anchor bytes, party offset and play-time offset relative to the anchor, party format)."""
    if gen == 4:
        for game, L in G4_LAYOUTS.items():
            g = _pick_block(data, L["gen_off"], L["gen_size"], L["foot"], L["cnt"])
            if g is None:
                continue
            a = g + L["name"]
            return data[a:a + 0x14], L["party"] - L["name"], L["time"] - L["name"], (4, 236, 4)
    if gen == 5:
        a = 0x19400 + 4
        return data[a:a + 0x14], (0x18E00 + 4) - a, 0x20, (5, 220, 4)
    return None


class _Proc:
    def __init__(self, pid):
        self.pid = pid
        self.h = _k32.OpenProcess(PROCESS_QUERY_INFORMATION | PROCESS_VM_READ, False, pid)

    def close(self):
        if self.h:
            _k32.CloseHandle(self.h)
            self.h = None

    def read(self, addr, size) -> bytes | None:
        buf = ctypes.create_string_buffer(size)
        got = ctypes.c_size_t()
        if not _k32.ReadProcessMemory(self.h, ctypes.c_void_p(addr), buf, size, ctypes.byref(got)):
            return None
        return buf.raw[:got.value]

    def regions(self):
        addr, mbi = 0, _MBI()
        while _k32.VirtualQueryEx(self.h, ctypes.c_void_p(addr), ctypes.byref(mbi), ctypes.sizeof(mbi)):
            size = mbi.RegionSize
            if mbi.State == MEM_COMMIT and mbi.Protect in READABLE:
                yield mbi.BaseAddress or 0, size
            addr = (mbi.BaseAddress or 0) + size
            if addr >= 0x7FFFFFFFFFFF:
                break

    def find(self, needle: bytes, limit=8):
        hits = []
        for base, size in self.regions():
            off = 0
            while off < size:
                n = min(CHUNK + len(needle), size - off)
                data = self.read(base + off, n)
                if data:
                    i = data.find(needle)
                    while i != -1:
                        hits.append(base + off + i)
                        if len(hits) >= limit:
                            return hits
                        i = data.find(needle, i + 1)
                off += CHUNK
        return hits


def _parse_party(raw: bytes, gen: int, size: int, count_pad: int):
    count = struct.unpack_from("<I", raw, 0)[0] if gen == 5 else raw[0]
    if not 0 < count <= 6:
        return None
    mons = []
    for i in range(count):
        off = count_pad + i * size
        m = parse_pkm(raw[off:off + size], gen, "party", slot=i)
        if not m:
            return None  # every slot must decrypt with a valid checksum
        mons.append(m)
    return mons


def _playtime(raw: bytes) -> int:
    h, m, sec = struct.unpack("<HBB", raw[:4])
    return h * 3600 + m * 60 + sec


class LiveReader:
    """Finds the party the game is actually running, then re-reads that address each poll.

    Emulators keep several copies of the save in memory (the cartridge backup, rewind
    buffers, the copy the game loaded at boot). The game's own copy is the one whose
    play-time clock is ticking, so that's the one we lock onto.
    """

    RESCAN_SECS = 30
    STALE_SECS = 10

    def __init__(self):
        self.cache = {}      # anchor -> (pid, anchor address)
        self.last_scan = {}  # anchor -> time of last full scan
        self.last_party = {}  # anchor -> last party that read cleanly
        self.ticked = {}     # anchor -> (play time, when it last changed)

    def read_party(self, save_bytes: bytes, gen: int, allow_scan: bool = True):
        """Live party (list of Mon) and play time in seconds, or None."""
        if sys.platform != "win32":
            return None
        a = save_anchor(save_bytes, gen)
        if not a:
            return None
        anchor, d_party, d_time, fmt = a
        if anchor in self.cache:
            got = self._read(anchor, d_party, d_time, fmt)
            if got:
                # clock stopped: paused, or the game was reset / a state loaded and now runs from
                # another copy. Look for a ticking one, and stay put if there isn't any.
                now = time.time()
                if (now - self.ticked[anchor][1] > self.STALE_SECS
                        and now - self.last_scan.get(anchor, 0) >= self.RESCAN_SECS):
                    self.last_scan[anchor] = now
                    got = self._scan(anchor, d_party, d_time, fmt) or got
                return got
            self.cache.pop(anchor, None)
            self.last_party.pop(anchor, None)
            self.last_scan.pop(anchor, None)  # it moved: look again straight away
        if not allow_scan:
            return None
        now = time.time()
        if now - self.last_scan.get(anchor, 0) < self.RESCAN_SECS:
            return None
        self.last_scan[anchor] = now
        return self._scan(anchor, d_party, d_time, fmt)

    def read_progress(self, save_bytes: bytes, gen: int):
        """Live badges + defeated trainers (Gen 4), for a game we're already locked onto."""
        if gen != 4:
            return None
        a = save_anchor(save_bytes, gen)
        cached = a and self.cache.get(a[0])
        if not cached:
            return None
        for game, L in G4_LAYOUTS.items():
            if _pick_block(save_bytes, L["gen_off"], L["gen_size"], L["foot"], L["cnt"]) is None:
                continue
            p = _Proc(cached[0])
            if not p.h:
                return None
            try:
                gen_block = p.read(cached[1] - L["name"], L["gen_size"])
            finally:
                p.close()
            if not gen_block or len(gen_block) != L["gen_size"]:
                return None
            return g4_progress_general(gen_block, game)
        return None

    def read_boxes(self, save_bytes: bytes, gen: int):
        """Live PC boxes (list of Mon) for a game we're already locked onto, or None.

        Gen 4 keeps its storage block in RAM laid out exactly like the save file, at the
        same distance from the trainer name as in the save.
        """
        if gen != 4:
            return None
        a = save_anchor(save_bytes, gen)
        cached = a and self.cache.get(a[0])
        if not cached:
            return None
        for L in G4_LAYOUTS.values():
            g = _pick_block(save_bytes, L["gen_off"], L["gen_size"], L["foot"], L["cnt"])
            s = _pick_block(save_bytes, L["sto_off"], L["sto_size"], L["foot"], L["cnt"])
            if g is None or s is None:
                continue
            base = cached[1] + (s - (g + L["name"]))  # storage block start in emulator memory
            p = _Proc(cached[0])
            if not p.h:
                return None
            try:
                sto = p.read(base, L["sto_size"])
            finally:
                p.close()
            if not sto or len(sto) != L["sto_size"]:
                return None
            names, boxes = [], []
            for b in range(18):
                no = L["boxnames"] + b * 0x28
                names.append(decode_g4(sto[no:no + 0x28]) or f"Box {b + 1}")
            for b in range(18):
                for slot in range(30):
                    off = L["box0"] + b * L["stride"] + slot * 136
                    m = parse_pkm(sto[off:off + 136], 4, "box", box=b, slot=slot, box_name=names[b])
                    if m:
                        boxes.append(m)
            return boxes
        return None

    def _scan(self, anchor, d_party, d_time, fmt):
        """Lock onto the copy whose clock is ticking. Keeps the current lock if nothing better turns up."""
        for pid in emulator_pids():
            p = _Proc(pid)
            if not p.h:
                continue
            try:
                t0 = {hit: self._clock(p, hit, d_time) for hit in p.find(anchor, limit=32)}
                if not t0:
                    continue
                time.sleep(1.3)  # the running copy's clock moves at least one second
                for hit, before in t0.items():
                    now = self._clock(p, hit, d_time)
                    if before is None or now is None or now <= before:
                        continue
                    party = self._party_at(p, hit, d_party, fmt, wait=2.0)
                    if party:
                        self.cache[anchor] = (pid, hit)
                        self.last_party[anchor] = party
                        self.ticked[anchor] = (now, time.time())
                        return party, now
            finally:
                p.close()
        return None

    @staticmethod
    def _clock(p, hit, d_time):
        raw = p.read(hit + d_time, 4)
        return _playtime(raw) if raw and len(raw) == 4 else None

    @staticmethod
    def _party_at(p, hit, d_party, fmt, wait=0.0):
        """The party at this copy, retrying for up to `wait` seconds.

        The game decrypts party members in place whenever it looks at them (many times a second in
        some areas), and a read that lands in the middle fails its checksum.
        """
        g, size, pad = fmt
        span = pad + 6 * size
        end = time.time() + wait
        while True:
            raw = p.read(hit + d_party, span)
            if not raw or len(raw) != span:
                return None
            party = _parse_party(raw, g, size, pad)
            if party or time.time() >= end:
                return party
            time.sleep(0.02)

    def _read(self, anchor, d_party, d_time, fmt):
        """Read the copy we're locked onto; None only if the save is no longer there."""
        pid, hit = self.cache[anchor]
        p = _Proc(pid)
        if not p.h:
            return None
        try:
            clock = self._clock(p, hit, d_time)
            if clock is None or p.read(hit, len(anchor)) != anchor:
                return None
            # still the right save: if the party is busy just now, go with the last good one
            party = self._party_at(p, hit, d_party, fmt, wait=0.4) or self.last_party.get(anchor)
        finally:
            p.close()
        if not party:
            return None
        self.last_party[anchor] = party
        if self.ticked.get(anchor, (None,))[0] != clock:
            self.ticked[anchor] = (clock, time.time())
        return party, clock

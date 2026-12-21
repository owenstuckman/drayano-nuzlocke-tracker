"""Read battle data straight from the game's ROM (.nds), so types, base stats, moves and
trainer parties match exactly what the hack does - not what a third-party calc assumes.

Only reads; never modifies the ROM. Results are cached per ROM (size + mtime).
"""
from __future__ import annotations

import json
import os
import struct

CACHE_DIR = os.path.join(os.path.expanduser("~"), ".drayano-nuzlocke", "romdata")

G4_TYPES = ["Normal", "Fighting", "Flying", "Poison", "Ground", "Rock", "Bug", "Ghost", "Steel", "???",
            "Fire", "Water", "Grass", "Electric", "Psychic", "Ice", "Dragon", "Dark"]
G5_TYPES = ["Normal", "Fighting", "Flying", "Poison", "Ground", "Rock", "Bug", "Ghost", "Steel",
            "Fire", "Water", "Grass", "Electric", "Psychic", "Ice", "Dragon", "Dark"]

# game code (header 0x0C, first 3 chars) -> NARC paths
LAYOUTS = {
    "IPK": dict(gen=4, personal="a/0/0/2", moves="a/0/1/1", trdata="a/0/5/5", trpoke="a/0/5/6", pad=2, maps=1, events="a/0/3/2", evo="a/0/3/4"),  # HG
    "IPG": dict(gen=4, personal="a/0/0/2", moves="a/0/1/1", trdata="a/0/5/5", trpoke="a/0/5/6", pad=2, maps=1, events="a/0/3/2", evo="a/0/3/4"),  # SS
    "CPU": dict(gen=4, personal="poketool/personal/pl_personal.narc", moves="poketool/waza/pl_waza_tbl.narc",
                trdata="poketool/trainer/trdata.narc", trpoke="poketool/trainer/trpoke.narc", pad=2,
                evo="poketool/personal/evo.narc", maps=2, events="fielddata/eventdata/zone_event.narc"),  # Pt
    "ADA": dict(gen=4, personal="poketool/personal/personal.narc", moves="poketool/waza/waza_tbl.narc",
                trdata="poketool/trainer/trdata.narc", trpoke="poketool/trainer/trpoke.narc", pad=0),     # D
    "APA": dict(gen=4, personal="poketool/personal/personal.narc", moves="poketool/waza/waza_tbl.narc",
                trdata="poketool/trainer/trdata.narc", trpoke="poketool/trainer/trpoke.narc", pad=0),     # P
    "IRB": dict(gen=5, personal="a/0/1/6", moves="a/0/2/1", trdata="a/0/9/2", trpoke="a/0/9/3", pad=0),  # B
    "IRA": dict(gen=5, personal="a/0/1/6", moves="a/0/2/1", trdata="a/0/9/2", trpoke="a/0/9/3", pad=0),  # W
    "IRE": dict(gen=5, personal="a/0/1/6", moves="a/0/2/1", trdata="a/0/9/1", trpoke="a/0/9/2", pad=0),  # B2
    "IRD": dict(gen=5, personal="a/0/1/6", moves="a/0/2/1", trdata="a/0/9/1", trpoke="a/0/9/2", pad=0),  # W2
}


class NDS:
    def __init__(self, path):
        self.f = open(path, "rb")
        h = self.f.read(0x200)
        self.code = h[0x0C:0x10].decode("ascii", "replace")
        self.fnt_off, self.fnt_size, self.fat_off, self.fat_size = struct.unpack_from("<4I", h, 0x40)
        self.f.seek(self.fnt_off)
        self.fnt = self.f.read(self.fnt_size)
        self.f.seek(self.fat_off)
        self.fat = self.f.read(self.fat_size)

    def close(self):
        self.f.close()

    def _dir(self, dir_id):
        sub, first, _ = struct.unpack_from("<IHH", self.fnt, (dir_id & 0xFFF) * 8)
        i, fid = sub, first
        while True:
            n = self.fnt[i]
            i += 1
            if n == 0:
                return
            name = self.fnt[i:i + (n & 0x7F)].decode("latin-1")
            i += n & 0x7F
            if n & 0x80:
                yield name, True, struct.unpack_from("<H", self.fnt, i)[0]
                i += 2
            else:
                yield name, False, fid
                fid += 1

    def file(self, path) -> bytes | None:
        d = 0xF000
        parts = path.split("/")
        for k, part in enumerate(parts):
            for name, is_dir, ident in self._dir(d):
                if name == part:
                    if k == len(parts) - 1 and not is_dir:
                        start, end = struct.unpack_from("<II", self.fat, ident * 8)
                        self.f.seek(start)
                        return self.f.read(end - start)
                    if is_dir:
                        d = ident
                        break
            else:
                return None
        return None


def _blz(data: bytes) -> bytes:
    """Undo the DS 'backwards LZ' compression of an arm9 binary (returned unchanged if not compressed)."""
    if len(data) < 8:
        return data
    inc = struct.unpack_from("<I", data, len(data) - 4)[0]
    hdr = data[len(data) - 5]
    enc = struct.unpack_from("<I", data, len(data) - 8)[0] & 0xFFFFFF
    if inc == 0 or not 8 <= hdr <= 11 or enc > len(data):
        return data
    dec = len(data) - enc
    pak = data[dec:len(data) - hdr][::-1]
    out, i = bytearray(), 0
    while i < len(pak):
        flags = pak[i]
        i += 1
        for b in range(8):
            if i >= len(pak):
                break
            if flags & (0x80 >> b):
                v = (pak[i] << 8) | pak[i + 1]
                i += 2
                n, d = (v >> 12) + 3, (v & 0xFFF) + 3
                for _ in range(n):
                    out.append(out[-d])
            else:
                out.append(pak[i])
                i += 1
    return data[:dec] + bytes(out[::-1])


def _map_headers(rom: NDS, kind: int = 1) -> list:
    """Map header table (24-byte records in arm9): [wild encounter bank (0xFF none), location id,
    event file, music] per map id. Found by its shape - day/night music ids (1000+) in hundreds of
    records in a row: at +0x0C/+0x0E in HGSS (kind 1), +0x0A/+0x0C in Platinum (kind 2)."""
    m1, m2 = (12, 14) if kind == 1 else (10, 12)
    h = rom.f
    h.seek(0x20)
    a9_off, _, _, a9_size = struct.unpack("<4I", h.read(16))
    h.seek(a9_off)
    a9 = _blz(h.read(a9_size))  # retail arm9 is often stored compressed
    music = lambda o: 1000 <= struct.unpack_from("<H", a9, o)[0] <= 1400  # noqa: E731
    for base in range(0, len(a9) - 24 * 200, 4):
        if not all(music(base + k * 24 + m1) and music(base + k * 24 + m2) for k in range(200)):
            continue
        out = []
        for k in range(1000):
            o = base + k * 24
            if o + 24 > len(a9) or not (music(o + m1) and music(o + m2)):
                break
            wild = a9[o] if kind == 1 else (0xFF if struct.unpack_from("<H", a9, o + 14)[0] == 0xFFFF else 0)
            out.append([wild, a9[o + 18], struct.unpack_from("<H", a9, o + 16)[0],   # wild, location, events,
                        struct.unpack_from("<H", a9, o + m1)[0]])                     # music
        return out
    return []


def _families(rom: NDS, L: dict, n: int) -> list:
    """Evolution line of every species: the id of its base form (for the dupes clause)."""
    if not L.get("evo"):
        return []
    try:
        evo = narc(rom.file(L["evo"]))
    except Exception:
        return []
    parent = {}
    for sp, d in enumerate(evo[:n]):
        for k in range(7):  # 7 slots of (method, parameter, target species)
            if len(d) < k * 6 + 6:
                break
            method, _param, target = struct.unpack_from("<HHH", d, k * 6)
            if method and 0 < target < n and target != sp:
                parent.setdefault(target, sp)
    out = []
    for sp in range(n):
        root, seen = sp, set()
        while root in parent and root not in seen:
            seen.add(root)
            root = parent[root]
        out.append(root)
    return out


def _trainer_maps(rom: NDS, L: dict, maps: list) -> dict:
    """{trainer id: [map ids]} from overworld NPCs whose script starts a trainer battle
    (HGSS: scripts 3000+ are trainer id + 2999; 5000+ the partner in a double)."""
    if not L.get("events") or not maps:
        return {}
    events = narc(rom.file(L["events"]))
    out = {}
    for map_id, (_, _, bank, *_rest) in enumerate(maps):
        if bank >= len(events):
            continue
        d = events[bank]
        try:
            nbg = struct.unpack_from("<I", d, 0)[0]
            o = 4 + nbg * 20
            nobj = struct.unpack_from("<I", d, o)[0]
            for k in range(min(nobj, 128)):
                script = struct.unpack_from("<H", d, o + 4 + k * 32 + 10)[0]
                if 3000 <= script < 5000:
                    tid = script - 2999
                elif 5000 <= script < 7000:
                    tid = script - 4999
                else:
                    continue
                maps_of = out.setdefault(str(tid), [])
                if map_id not in maps_of:
                    maps_of.append(map_id)
        except struct.error:
            continue
    return out


def narc(data: bytes) -> list[bytes]:
    if not data or data[:4] != b"NARC":
        return []
    off = struct.unpack_from("<H", data, 0x0C)[0]  # header size
    assert data[off:off + 4] == b"BTAF"
    btaf_size, count = struct.unpack_from("<IH", data, off + 4)
    ents = [struct.unpack_from("<II", data, off + 12 + i * 8) for i in range(count)]
    btnf = off + btaf_size
    gmif = btnf + struct.unpack_from("<I", data, btnf + 4)[0]
    base = gmif + 8
    return [data[base + s:base + e] for s, e in ents]


def read_rom(path: str) -> dict | None:
    """{gen, code, species: [[types], [hp,at,df,sa,sd,sp]] by index, moves: [[type, power, cat]] by id,
    trainers: [[(species, form, level), ...]] by trainer id}"""
    rom = NDS(path)
    try:
        L = LAYOUTS.get(rom.code[:3])
        if not L:
            return None
        gen = L["gen"]
        types = G4_TYPES if gen == 4 else G5_TYPES
        species = []
        for e in narc(rom.file(L["personal"])):
            if len(e) < 8:
                species.append(None)
                continue
            hp, at, df, sp, sa, sd, t1, t2 = e[:8]
            tt = [types[t1] if t1 < len(types) else "???"]
            if t2 != t1 and t2 < len(types):
                tt.append(types[t2])
            species.append([tt, [hp, at, df, sa, sd, sp]])
        moves = []
        for e in narc(rom.file(L["moves"])):
            if len(e) < 5:
                moves.append(None)
                continue
            if gen == 4:
                cat, power, t = e[2], e[3], e[4]
                cat = ["phys", "spec", "status"][cat] if cat < 3 else "status"
            else:
                t, cat, power = e[0], e[2], e[3]
                cat = ["status", "phys", "spec"][cat] if cat < 3 else "status"
            moves.append([types[t] if t < len(types) else "???", power, cat])
        trainers = []
        tdata, tpoke = narc(rom.file(L["trdata"])), narc(rom.file(L["trpoke"]))
        for td, tp in zip(tdata, tpoke):
            if not td:
                trainers.append([])
                continue
            flags, count = td[0], td[3]
            size = 6 + (8 if flags & 1 else 0) + (2 if flags & 2 else 0) + L["pad"]
            if gen == 5:
                size = 8 + (2 if flags & 2 else 0) + (8 if flags & 1 else 0)
            party = []
            for i in range(count):
                m = tp[i * size:(i + 1) * size]
                if len(m) < 6:
                    break
                if gen == 4:
                    lvl, sp = struct.unpack_from("<HH", m, 2)
                    party.append((sp & 0x3FF, sp >> 10, lvl))
                else:
                    lvl, sp, form = m[2], struct.unpack_from("<H", m, 4)[0], struct.unpack_from("<H", m, 6)[0]
                    party.append((sp, form, lvl))
            trainers.append(party)
        maps = _map_headers(rom, L["maps"]) if L.get("maps") else []
        family = _families(rom, L, len(species))
        return {"gen": gen, "code": rom.code, "species": species, "moves": moves, "trainers": trainers, "family": family,
                "maps": maps, "trainer_maps": _trainer_maps(rom, L, maps)}
    finally:
        rom.close()


def load(path: str) -> dict | None:
    """read_rom with a cache keyed on the ROM's size and mtime."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    key = f"v7-{os.path.basename(path)}-{st.st_size}-{int(st.st_mtime)}.json"
    cpath = os.path.join(CACHE_DIR, "".join(c if c.isalnum() or c in ".-_" else "_" for c in key))
    if os.path.exists(cpath):
        try:
            with open(cpath, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            pass
    try:
        data = read_rom(path)
    except Exception:
        return None
    if data:
        os.makedirs(CACHE_DIR, exist_ok=True)
        with open(cpath, "w", encoding="utf-8") as f:
            json.dump(data, f, separators=(",", ":"))
    return data

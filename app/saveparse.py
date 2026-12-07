"""Parser for Gen 4 (DP / Pt / HGSS) and Gen 5 (BW / B2W2) save files.

Drayano hacks (Sacred Gold, Storm Silver, Renegade Platinum, Blaze Black /
Volt White 1 & 2 + Redux) keep the vanilla save layout, so the vanilla
offsets work for them too.
"""
from __future__ import annotations

import os
import struct
from dataclasses import dataclass, field, asdict

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")


def _load_lines(name: str) -> list[str]:
    path = os.path.join(DATA_DIR, name)
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8-sig") as f:
        return [line.rstrip("\r\n") for line in f]


SPECIES = _load_lines("text_species_en.txt")  # index == national dex number
LOC4 = {0: _load_lines("text_hgss_00000_en.txt"),
        2000: _load_lines("text_hgss_02000_en.txt"),
        3000: _load_lines("text_hgss_03000_en.txt")}
LOC5 = {0: _load_lines("text_bw2_00000_en.txt"),
        30000: _load_lines("text_bw2_30000_en.txt"),
        40000: _load_lines("text_bw2_40000_en.txt")}


def species_name(n: int) -> str:
    return SPECIES[n] if 0 <= n < len(SPECIES) else f"#{n}"


def location_name(gen: int, loc: int) -> str:
    tables = LOC4 if gen == 4 else LOC5
    for base in sorted(tables, reverse=True):
        if loc >= base and base != 0 or base == 0:
            idx = loc - base
            # Gen 5 special tables are 1-based (30001 = first entry)
            if gen == 5 and base:
                idx -= 1
            tbl = tables[base]
            if 0 <= idx < len(tbl) and tbl[idx]:
                return tbl[idx]
            break
    return f"Location {loc}"


def all_locations(gen: int) -> list[str]:
    tables = LOC4 if gen == 4 else LOC5
    seen, out = set(), []
    for name in tables[0]:
        if name and name not in seen and name != "----------":
            seen.add(name)
            out.append(name)
    return out


# ---------------------------------------------------------------- Gen 4 text
_G4 = {0xFFFF: None, 0x01DE: " ", 0x01AB: "!", 0x01AC: "?", 0x01AD: ",",
       0x01AE: ".", 0x01AF: "…", 0x01B0: "·", 0x01B1: "/", 0x01B2: "‘",
       0x01B3: "'", 0x01B4: "“", 0x01B5: "”", 0x01B6: "„", 0x01B7: "«",
       0x01B8: "»", 0x01B9: "(", 0x01BA: ")", 0x01BB: "♂", 0x01BC: "♀",
       0x01BD: "+", 0x01BE: "-", 0x01BF: "*", 0x01C0: "#", 0x01C1: "=",
       0x01C2: "&", 0x01C3: "~", 0x01C4: ":", 0x01C5: ";", 0x01E9: "é"}
for i in range(10):
    _G4[0x0121 + i] = chr(ord("0") + i)
for i in range(26):
    _G4[0x012B + i] = chr(ord("A") + i)
    _G4[0x0145 + i] = chr(ord("a") + i)


def decode_g4(b: bytes) -> str:
    out = []
    for (c,) in struct.iter_unpack("<H", b[: len(b) // 2 * 2]):
        if c == 0xFFFF:
            break
        out.append(_G4.get(c, "?"))
    return "".join(out)


def decode_g5(b: bytes) -> str:
    out = []
    for (c,) in struct.iter_unpack("<H", b[: len(b) // 2 * 2]):
        if c in (0xFFFF, 0x0000):
            break
        out.append({0x246E: "♀", 0x246D: "♂"}.get(c, chr(c)))
    return "".join(out)


# ------------------------------------------------------------- PKM decoding
_BLOCK_POS = [
    (0, 1, 2, 3), (0, 1, 3, 2), (0, 2, 1, 3), (0, 3, 1, 2), (0, 2, 3, 1), (0, 3, 2, 1),
    (1, 0, 2, 3), (1, 0, 3, 2), (2, 0, 1, 3), (3, 0, 1, 2), (2, 0, 3, 1), (3, 0, 2, 1),
    (1, 2, 0, 3), (1, 3, 0, 2), (2, 1, 0, 3), (3, 1, 0, 2), (2, 3, 0, 1), (3, 2, 0, 1),
    (1, 2, 3, 0), (1, 3, 2, 0), (2, 1, 3, 0), (3, 1, 2, 0), (2, 3, 1, 0), (3, 2, 1, 0),
]


def _crypt(data: bytes, seed: int) -> bytes:
    words = struct.unpack(f"<{len(data) // 2}H", data)
    out = []
    for w in words:
        seed = (seed * 0x41C64E6D + 0x6073) & 0xFFFFFFFF
        out.append(w ^ (seed >> 16))
    return struct.pack(f"<{len(out)}H", *out)


def decrypt_pkm(raw: bytes) -> bytes | None:
    """Return a decrypted, unshuffled 136 (or 236) byte PKM, or None if invalid."""
    pid, _, chk = struct.unpack_from("<IHH", raw, 0)
    body = _crypt(raw[8:136], chk)
    if sum(struct.unpack("<64H", body)) & 0xFFFF != chk:
        return None
    sv = ((pid & 0x3E000) >> 13) % 24
    pos = _BLOCK_POS[sv]
    blocks = b"".join(body[pos[i] * 32:(pos[i] + 1) * 32] for i in range(4))
    out = raw[:8] + blocks
    if len(raw) > 136:
        out += _crypt(raw[136:], pid)
    return out


@dataclass
class Mon:
    pid: int
    species: int
    species_name: str
    nickname: str
    level: int
    met_location: int
    met_location_name: str
    egg_location: int
    met_level: int
    met_date: str
    ball: int
    ot_name: str
    tid: int
    sid: int
    gender: str
    shiny: bool
    is_egg: bool
    form: int
    hp: int | None = None
    max_hp: int | None = None
    where: str = ""        # "party" | "box"
    box: int | None = None
    slot: int | None = None
    box_name: str = ""

    @property
    def key(self) -> str:
        return f"{self.pid:08x}-{self.tid:05d}"

    def to_dict(self):
        d = asdict(self)
        d["key"] = self.key
        return d


_EXP_GROWTH: dict[int, int] = {}  # unused; level computed from party stat or exp fallback below


def parse_pkm(raw: bytes, gen: int, where: str, box=None, slot=None, box_name="") -> Mon | None:
    if len(raw) < 136 or raw[:8] == b"\x00" * 8 or raw[:4] == b"\xff\xff\xff\xff":
        return None
    d = decrypt_pkm(raw)
    if d is None:
        return None
    species = struct.unpack_from("<H", d, 0x08)[0]
    if species == 0 or species > 649:
        return None
    pid = struct.unpack_from("<I", d, 0)[0]
    tid, sid = struct.unpack_from("<HH", d, 0x0C)
    ivs = struct.unpack_from("<I", d, 0x38)[0]
    is_egg = bool(ivs >> 30 & 1)
    flags = d[0x40]
    gender = "genderless" if flags & 4 else ("F" if flags & 2 else "M")
    form = flags >> 3
    if gen == 4:
        nick = decode_g4(d[0x48:0x5E])
        ot = decode_g4(d[0x68:0x78])
        met_ext = struct.unpack_from("<H", d, 0x46)[0]
        egg_ext = struct.unpack_from("<H", d, 0x44)[0]
        met_dp = struct.unpack_from("<H", d, 0x80)[0]
        egg_dp = struct.unpack_from("<H", d, 0x7E)[0]
        met = met_ext if met_ext else met_dp
        egg = egg_ext if egg_ext else egg_dp
        ball = d[0x86] if d[0x86] else d[0x83]
    else:
        nick = decode_g5(d[0x48:0x5E])
        ot = decode_g5(d[0x68:0x78])
        met = struct.unpack_from("<H", d, 0x80)[0]
        egg = struct.unpack_from("<H", d, 0x7E)[0]
        ball = d[0x83]
    y, m, dd = d[0x7B], d[0x7C], d[0x7D]
    met_date = f"20{y:02d}-{m:02d}-{dd:02d}" if m else ""
    met_level = d[0x84] & 0x7F
    shiny = ((tid ^ sid ^ (pid >> 16) ^ (pid & 0xFFFF)) < 8)
    level = hp = max_hp = None
    if len(d) >= 0x92:
        level = d[0x8C]
        hp, max_hp = struct.unpack_from("<HH", d, 0x8E)
    mon = Mon(pid=pid, species=species, species_name=species_name(species), nickname=nick,
              level=level or 0, met_location=met, met_location_name=location_name(gen, met),
              egg_location=egg, met_level=met_level, met_date=met_date, ball=ball,
              ot_name=ot, tid=tid, sid=sid, gender=gender, shiny=shiny, is_egg=is_egg,
              form=form, hp=hp, max_hp=max_hp, where=where, box=box, slot=slot,
              box_name=box_name)
    if not mon.level:
        mon.level = _level_from_exp(species, struct.unpack_from("<I", d, 0x10)[0])
    return mon


def _level_from_exp(species: int, exp: int) -> int:
    # Box mons don't store level; approximate with the medium-fast curve (n^3).
    lvl = 1
    while lvl < 100 and (lvl + 1) ** 3 <= exp:
        lvl += 1
    return lvl


# ------------------------------------------------------------- Save layouts
def crc16_ccitt(data: bytes) -> int:
    crc = 0xFFFF
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021 if crc & 0x8000 else crc << 1) & 0xFFFF
    return crc


try:  # binascii's crc_hqx is CRC-CCITT and is implemented in C (much faster)
    import binascii

    def crc16_ccitt(data: bytes) -> int:  # noqa: F811
        return binascii.crc_hqx(data, 0xFFFF)
except Exception:  # pragma: no cover
    pass


G4_LAYOUTS = {
    # name: (general_off, general_size, storage_off, storage_size, footer_size,
    #        count_off_in_footer, trainer_off, party_count_off, playtime_off, badge_off,
    #        box_start_in_storage, box_stride, boxname_off)
    "DP":   dict(gen_off=0, gen_size=0xC100, sto_off=0xC100, sto_size=0x121E0, foot=0x14, cnt=4,
                 name=0x64, party=0x9C, time=0x86, badges=0x7E, box0=4, stride=0xFF0, boxnames=0x11EE4),
    "Pt":   dict(gen_off=0, gen_size=0xCF2C, sto_off=0xCF2C, sto_size=0x121E4, foot=0x14, cnt=4,
                 name=0x68, party=0x9C, time=0x8A, badges=0x82, box0=4, stride=0xFF0, boxnames=0x11EE4),
    "HGSS": dict(gen_off=0, gen_size=0xF628, sto_off=0xF700, sto_size=0x12310, foot=0x10, cnt=0,
                 name=0x64, party=0x94, time=0x86, badges=0x7E, box0=0, stride=0x1000, boxnames=0x12008),
}


def _pick_block(data: bytes, off: int, size: int, foot: int, cnt_off: int) -> int | None:
    best, best_cnt = None, -1
    for part in (0, 0x40000):
        start = part + off
        if start + size > len(data):
            continue
        footer = data[start + size - foot:start + size]
        blk_size = struct.unpack_from("<I", footer, foot - 0x0C)[0]
        if blk_size != size:
            continue
        stored = struct.unpack_from("<H", footer, foot - 2)[0]
        if crc16_ccitt(data[start:start + size - foot]) != stored:
            continue
        cnt = struct.unpack_from("<I", footer, cnt_off)[0]
        if cnt > best_cnt:
            best, best_cnt = start, cnt
    return best


@dataclass
class Save:
    gen: int
    game: str          # DP / Pt / HGSS / BW / B2W2
    version: str       # specific version from party mons, e.g. "HeartGold"
    trainer: str
    tid: int
    sid: int
    playtime: int      # seconds
    badges: int
    party: list = field(default_factory=list)
    boxes: list = field(default_factory=list)
    box_names: list = field(default_factory=list)

    @property
    def run_key(self) -> str:
        return f"{self.game}-{self.tid:05d}-{self.sid:05d}"

    def all_mons(self):
        return self.party + self.boxes


VERSIONS = {7: "HeartGold", 8: "SoulSilver", 10: "Diamond", 11: "Pearl", 12: "Platinum",
            20: "White", 21: "Black", 22: "White 2", 23: "Black 2"}


def _version_from_mons(mons, tid, sid, default):
    for m in mons:
        if m.tid == tid and m.sid == sid:
            return m
    return None


def parse_gen4(data: bytes) -> Save | None:
    for game, L in G4_LAYOUTS.items():
        g = _pick_block(data, L["gen_off"], L["gen_size"], L["foot"], L["cnt"])
        if g is None:
            continue
        s = _pick_block(data, L["sto_off"], L["sto_size"], L["foot"], L["cnt"])
        gen = data[g:g + L["gen_size"]]
        trainer = decode_g4(gen[L["name"]:L["name"] + 16])
        tid, sid = struct.unpack_from("<HH", gen, L["name"] + 0x10)
        hours = struct.unpack_from("<H", gen, L["time"])[0]
        mins, secs = gen[L["time"] + 2], gen[L["time"] + 3]
        badges = bin(gen[L["badges"]]).count("1")
        if game == "HGSS":
            badges += bin(gen[L["badges"] + 5]).count("1")  # Kanto badges
        count = min(gen[L["party"]], 6)
        party = []
        for i in range(count):
            off = L["party"] + 4 + i * 236
            m = parse_pkm(gen[off:off + 236], 4, "party", slot=i)
            if m:
                party.append(m)
        boxes, names = [], []
        if s is not None:
            sto = data[s:s + L["sto_size"]]
            for b in range(18):
                no = L["boxnames"] + b * 0x28
                names.append(decode_g4(sto[no:no + 0x28]) or f"Box {b + 1}")
            for b in range(18):
                for slot in range(30):
                    off = L["box0"] + b * L["stride"] + slot * 136
                    m = parse_pkm(sto[off:off + 136], 4, "box", box=b, slot=slot, box_name=names[b])
                    if m:
                        boxes.append(m)
        own = [m for m in party + boxes if m.tid == tid and m.sid == sid]
        version = game
        if own:
            # origin game lives in block C (0x5F); re-read from first own mon
            version = {"DP": "Diamond/Pearl", "Pt": "Platinum", "HGSS": "HeartGold/SoulSilver"}[game]
        return Save(gen=4, game=game, version=version, trainer=trainer, tid=tid, sid=sid,
                    playtime=hours * 3600 + mins * 60 + secs, badges=badges,
                    party=party, boxes=boxes, box_names=names)
    return None


def parse_gen5(data: bytes) -> Save | None:
    if len(data) < 0x80000:
        return None
    # BW checksum table at 0x23F00, B2W2 at 0x25F00 - both keep party/box/trainer here.
    party_off, trainer_off = 0x18E00, 0x19400
    count = struct.unpack_from("<I", data, party_off + 4)[0]
    if not 0 < count <= 6:
        return None
    party = []
    for i in range(count):
        off = party_off + 8 + i * 220
        m = parse_pkm(data[off:off + 220], 5, "party", slot=i)
        if m:
            party.append(m)
    if not party:
        return None
    trainer = decode_g5(data[trainer_off + 4:trainer_off + 0x14])
    tid, sid = struct.unpack_from("<HH", data, trainer_off + 0x14)
    hours = struct.unpack_from("<H", data, trainer_off + 0x24)[0]
    mins, secs = data[trainer_off + 0x26], data[trainer_off + 0x27]
    b2w2 = data[0x25F00:0x25F02] != b"\xff\xff" and data[0x23F00:0x23F02] in (b"\x00\x00", b"\xff\xff")
    game = "B2W2" if b2w2 else "BW"
    names = []
    for b in range(24):
        no = 0x04 + b * 0x28
        names.append(decode_g5(data[no:no + 0x28]) or f"Box {b + 1}")
    boxes = []
    for b in range(24):
        for slot in range(30):
            off = 0x400 + b * 0x1000 + slot * 136
            m = parse_pkm(data[off:off + 136], 5, "box", box=b, slot=slot, box_name=names[b])
            if m:
                boxes.append(m)
    # trainer card badges live in a block we don't parse; estimate from nothing
    return Save(gen=5, game=game, version={"BW": "Black/White", "B2W2": "Black 2/White 2"}[game],
                trainer=trainer, tid=tid, sid=sid, playtime=hours * 3600 + mins * 60 + secs,
                badges=0, party=party, boxes=boxes, box_names=names)


def load_save(path: str) -> Save | None:
    with open(path, "rb") as f:
        data = f.read()
    # DeSmuME .dsv files append a footer after the raw 512KB save
    if len(data) > 0x80000:
        data = data[:0x80000]
    if len(data) < 0x80000:
        return None
    return parse_gen4(data) or parse_gen5(data)


def guess_hack(path: str, save: Save) -> str:
    p = path.lower()
    if save.game == "HGSS":
        if "sacred" in p:
            return "Sacred Gold"
        if "storm" in p:
            return "Storm Silver"
        if "sterling" in p:
            return "Sterling Silver"
        if "heartgold" in p and "patched" not in p:
            return "HeartGold"
        if "soulsilver" in p and "patched" in p:
            return "Storm Silver"
        return "SoulSilver" if "soulsilver" in p else "HeartGold"
    if save.game == "Pt":
        if "renegade" in p or "renplat" in p or "patched" in p:
            return "Renegade Platinum"
        return "Platinum"
    if save.game == "DP":
        return "Diamond/Pearl"
    if save.game == "B2W2":
        if "redux" in p:
            return "Blaze Black 2 / Volt White 2 Redux"
        if "blaze" in p or "volt" in p or "patched" in p:
            return "Blaze Black 2 / Volt White 2"
        return "Black 2 / White 2"
    if save.game == "BW":
        if "blaze" in p or "volt" in p or "patched" in p:
            return "Blaze Black / Volt White"
        return "Black / White"
    return save.version


if __name__ == "__main__":
    import sys
    for p in sys.argv[1:]:
        s = load_save(p)
        if not s:
            print(p, "-> not recognised")
            continue
        print(f"{os.path.basename(p)}: {s.game} {guess_hack(p, s)} {s.trainer} TID {s.tid} "
              f"{s.playtime // 3600}h{s.playtime // 60 % 60:02d} badges {s.badges} "
              f"party {len(s.party)} boxed {len(s.boxes)}")
        print("  boxes:", s.box_names[:6])
        for m in s.party:
            print(f"  P {m.nickname:12} {m.species_name:12} L{m.level} HP {m.hp}/{m.max_hp} "
                  f"met {m.met_location_name} lv{m.met_level} {m.met_date}")
        for m in s.boxes[:8]:
            print(f"  B{m.box} {m.nickname:12} {m.species_name:12} L{m.level} met {m.met_location_name} {m.met_date}")

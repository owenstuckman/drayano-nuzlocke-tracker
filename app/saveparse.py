"""Parser for Gen 3 (RSE / FRLG), Gen 4 (DP / Pt / HGSS) and Gen 5 (BW / B2W2) save files.

Drayano hacks (Flora Sky, Sacred Gold, Storm Silver, Renegade Platinum, Blaze Black /
Volt White 1 & 2 + Redux) keep the vanilla save layout, so the vanilla
offsets work for them too.
"""
from __future__ import annotations

import os
import struct
from dataclasses import dataclass, field, asdict

import sys
DATA_DIR = os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__))), "data")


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
MOVES = _load_lines("text_moves_en.txt")
ITEMS = _load_lines("text_items_en.txt")      # Gen 4+ item ids
ABILITIES = _load_lines("text_abilities_en.txt")
NATURES = _load_lines("text_natures_en.txt")


def _name(tbl, i):
    return tbl[i] if 0 < i < len(tbl) else ""


def _battle_info(item, ability, nature, moves, evs, ivword):
    """Fields needed for a Showdown export."""
    return {"item": _name(ITEMS, item) if item is not None else "",
            "ability": _name(ABILITIES, ability) if ability is not None else "",
            "nature": _name(NATURES, nature) if nature is not None else "",
            "moves": [_name(MOVES, mv) for mv in moves if 0 < mv < len(MOVES)],
            "evs": list(evs), "ivs": [ivword >> (5 * i) & 31 for i in range(6)]}  # HP Atk Def Spe SpA SpD


LOC3 = {0: _load_lines("text_rsefrlg_00000_en.txt")}
LOC5 = {0: _load_lines("text_bw2_00000_en.txt"),
        30000: _load_lines("text_bw2_30000_en.txt"),
        40000: _load_lines("text_bw2_40000_en.txt")}


def species_name(n: int) -> str:
    return SPECIES[n] if 0 <= n < len(SPECIES) else f"#{n}"


def _loc_tables(gen):
    return {3: LOC3, 4: LOC4}.get(gen, LOC5)


def location_name(gen: int, loc: int) -> str:
    tables = _loc_tables(gen)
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
    tables = _loc_tables(gen)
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
    item: str = ""
    ability: str = ""
    nature: str = ""
    moves: list = field(default_factory=list)
    evs: list = field(default_factory=list)   # HP Atk Def Spe SpA SpD
    ivs: list = field(default_factory=list)   # HP Atk Def Spe SpA SpD
    stats: list = field(default_factory=list)  # party only: MaxHP Atk Def SpA SpD Spe (as shown in game)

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
    stats = []
    if len(d) >= 0x9C:
        level = d[0x8C]
        hp, max_hp, atk, df, spe, spa, spd = struct.unpack_from("<7H", d, 0x8E)
        stats = [max_hp, atk, df, spa, spd, spe]
    mon = Mon(pid=pid, species=species, species_name=species_name(species), nickname=nick,
              level=level or 0, met_location=met, met_location_name=location_name(gen, met),
              egg_location=egg, met_level=met_level, met_date=met_date, ball=ball,
              ot_name=ot, tid=tid, sid=sid, gender=gender, shiny=shiny, is_egg=is_egg,
              form=form, hp=hp, max_hp=max_hp, where=where, box=box, slot=slot,
              box_name=box_name, stats=stats)
    nature = d[0x41] if gen == 5 and d[0x41] < 25 else pid % 25
    info = _battle_info(struct.unpack_from("<H", d, 0x0A)[0], d[0x15], nature,
                        struct.unpack_from("<4H", d, 0x28), d[0x18:0x1E], ivs)
    for k, v in info.items():
        setattr(mon, k, v)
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



# ------------------------------------------------------------------ Gen 3
_G3 = {0x00: " ", 0xAB: "!", 0xAC: "?", 0xAD: ".", 0xAE: "-", 0xB0: "…", 0xB1: "“", 0xB2: "”",
       0xB3: "‘", 0xB4: "'", 0xB5: "♂", 0xB6: "♀", 0xB8: ",", 0xBA: "/", 0x1B: "é"}
for i in range(10):
    _G3[0xA1 + i] = chr(ord("0") + i)
for i in range(26):
    _G3[0xBB + i] = chr(ord("A") + i)
    _G3[0xD5 + i] = chr(ord("a") + i)


def decode_g3(b: bytes) -> str:
    out = []
    for c in b:
        if c == 0xFF:
            break
        out.append(_G3.get(c, "?"))
    return "".join(out).strip()


# PKHeX SpeciesConverter: Gen 3 internal index -> national dex (internal 277.. are shifted)
_G3_I2N = [-25] * 24 + [
    -11, -11, -11, -28, -28, -21, -21, 19, -31, -31, -28, -28, 7, 7, -15, -15, 35, 25, 25,
    -21, 3, -20, 16, 16, 45, 15, 15, 21, 21, -12, -12, -4, -4, -4, -39, -39, -28, -28, -17,
    -17, 22, 22, 22, -13, -13, 15, 15, -11, -11, -52, -26, -26, -42, -42, -52, -49, -49, -25, -25,
    0, -6, -6, -48, -77, -77, -77, -51, -51, -12, -77, -77, -77, -7, -7, -7, -17, -24, -24, -43,
    -45, -12, -78, -78, -78, -34, -73, -73, -43, -43, -43, -43, -112, -112, -112, -24, -24, -24, -24, -24,
    -24, -24, -24, -24, -22, -22, -22, -27, -27, -24, -24, -53]
SPECIES3_REMAP: dict[int, int] = {}  # per-hack overrides (internal index -> national), see games/*.json


def g3_national(raw: int) -> int:
    if raw in SPECIES3_REMAP:
        return SPECIES3_REMAP[raw]
    if raw < 252:
        return raw
    shift = raw - 277
    if 0 <= shift < len(_G3_I2N):
        return raw + _G3_I2N[shift]
    return 0


_G3_ORDERS = ["GAEM", "GAME", "GEAM", "GEMA", "GMAE", "GMEA", "AGEM", "AGME", "AEGM", "AEMG",
              "AMGE", "AMEG", "EGAM", "EGMA", "EAGM", "EAMG", "EMGA", "EMAG", "MGAE", "MGEA",
              "MAGE", "MAEG", "MEGA", "MEAG"]


def parse_pk3(raw: bytes, where, box=None, slot=None, box_name="") -> Mon | None:
    if len(raw) < 80 or raw[:8] == b"\x00" * 8:
        return None
    pid, otid = struct.unpack_from("<II", raw, 0)
    key = pid ^ otid
    data = b"".join(struct.pack("<I", w ^ key) for (w,) in struct.iter_unpack("<I", raw[0x20:0x50]))
    if sum(struct.unpack("<24H", data)) & 0xFFFF != struct.unpack_from("<H", raw, 0x1C)[0]:
        return None
    order = _G3_ORDERS[pid % 24]
    sub = {c: data[i * 12:(i + 1) * 12] for i, c in enumerate(order)}
    raw_species, _, exp = struct.unpack_from("<HHI", sub["G"], 0)
    species = g3_national(raw_species)
    if not species:
        return None
    met_loc = sub["M"][1]
    origins = struct.unpack_from("<H", sub["M"], 2)[0]
    ivs = struct.unpack_from("<I", sub["M"], 4)[0]
    tid, sid = otid & 0xFFFF, otid >> 16
    level = hp = max_hp = None
    stats = []
    if len(raw) >= 100:
        level = raw[0x54]
        hp, max_hp, atk, df, spe, spa, spd = struct.unpack_from("<7H", raw, 0x56)
        stats = [max_hp, atk, df, spa, spd, spe]
    m = Mon(pid=pid, species=species, species_name=species_name(species), nickname=decode_g3(raw[8:18]),
            level=level or _level_from_exp(species, exp), met_location=met_loc,
            met_location_name=location_name(3, met_loc), egg_location=0, met_level=origins & 0x7F,
            met_date="", ball=origins >> 11 & 0xF, ot_name=decode_g3(raw[0x14:0x1B]), tid=tid, sid=sid,
            gender="", shiny=(tid ^ sid ^ (pid >> 16) ^ (pid & 0xFFFF)) < 8, is_egg=bool(ivs >> 30 & 1),
            form=0, hp=hp, max_hp=max_hp, where=where, box=box, slot=slot, box_name=box_name, stats=stats)
    info = _battle_info(None, None, pid % 25, struct.unpack_from("<4H", sub["A"], 0), sub["E"][:6], ivs)
    for k, v in info.items():  # Gen 3 item/ability ids use different tables; left blank
        setattr(m, k, v)
    return m


def parse_gen3(data: bytes) -> Save | None:
    if len(data) < 0x1C000:
        return None
    best = None
    for slot_off in (0, 0xE000):
        secs, idx = {}, -1
        for i in range(14):
            off = slot_off + i * 0x1000
            sid_, _, sig, sidx = struct.unpack_from("<HHII", data, off + 0xFF4)
            if sig != 0x08012025 or sid_ > 13:
                break
            secs[sid_] = off
            idx = sidx
        if len(secs) == 14 and (best is None or idx > best[0]):
            best = (idx, secs)
    if not best:
        return None
    secs = best[1]
    sec = lambda i, n=0xF80: data[secs[i]:secs[i] + n]  # noqa: E731
    s0 = sec(0)
    trainer = decode_g3(s0[0:7])
    tid, sid = struct.unpack_from("<HH", s0, 0x0A)
    hours = struct.unpack_from("<H", s0, 0x0E)[0]
    playtime = hours * 3600 + s0[0x10] * 60 + s0[0x11]
    code = struct.unpack_from("<I", s0, 0xAC)[0]
    game = "FRLG" if code == 1 else ("RS" if code == 0 else "E")
    sb1 = b"".join(sec(i) for i in range(1, 5))
    party_off = 0x34 if game == "FRLG" else 0x234
    count = min(struct.unpack_from("<I", sb1, party_off)[0], 6)
    party = [m for i in range(count)
             if (m := parse_pk3(sb1[party_off + 4 + i * 100:party_off + 4 + (i + 1) * 100], "party", slot=i))]
    flag_off, badge_flag = {"E": (0x1270, 0x867), "RS": (0x1220, 0x807), "FRLG": (0xEE0, 0x820)}[game]
    badges = sum(1 for b in range(8) if sb1[flag_off + (badge_flag + b) // 8] >> ((badge_flag + b) % 8) & 1)
    pc = b"".join(sec(i) for i in range(5, 13)) + sec(13, 0x7D0)
    names = [decode_g3(pc[0x8344 + b * 9:0x8344 + b * 9 + 9]) or f"BOX {b + 1}" for b in range(14)]
    boxes = []
    for b in range(14):
        for sl in range(30):
            off = 4 + (b * 30 + sl) * 80
            m = parse_pk3(pc[off:off + 80], "box", box=b, slot=sl, box_name=names[b])
            if m:
                boxes.append(m)
    return Save(gen=3, game=game, version={"E": "Emerald", "RS": "Ruby/Sapphire", "FRLG": "FireRed/LeafGreen"}[game],
                trainer=trainer, tid=tid, sid=sid, playtime=playtime, badges=badges,
                party=party, boxes=boxes, box_names=names)


# Gen 4 event flags (PKHeX offsets in the general block); trainer "defeated" flags start at flag 1360.
# Scripted fights (gym leaders, rivals, admins) don't set these - badges cover gyms.
EVENT_FLAGS = {"DP": 0xFDC, "Pt": 0xFEC, "HGSS": 0x10C4}
TRAINER_FLAG_START = 1360
MAP_ID = {"DP": 0x1238, "Pt": 0x1280, "HGSS": 0x1234}  # player's current map header id
MAX_TRAINERS = 1000
SAFARI_LAYOUT = 0xC13C  # HGSS: 6 areas of (area id, block count, 30 blocks x 4 bytes)


def g4_progress_general(gen: bytes, game: str) -> dict:
    """Badges and defeated trainer ids from a Gen 4 general block."""
    L = G4_LAYOUTS[game]
    badges = bin(gen[L["badges"]]).count("1")
    if game == "HGSS":
        badges += bin(gen[L["badges"] + 5]).count("1")  # Kanto badges
    base = EVENT_FLAGS[game] * 8 + TRAINER_FLAG_START
    flags = gen[base // 8:(base + MAX_TRAINERS) // 8 + 1]
    beaten = [i for i in range(MAX_TRAINERS) if (flags[(i + base % 8) // 8] >> ((i + base % 8) % 8)) & 1]
    out = {"game": game, "badges": badges, "beaten": beaten,
           "map": struct.unpack_from("<H", gen, MAP_ID[game])[0]}
    if game == "HGSS":  # the six areas laid out in this save's Safari Zone (all zero until it's set up)
        areas = [gen[SAFARI_LAYOUT + i * 122] for i in range(6)]
        out["safari"] = areas if len(set(areas)) > 1 and max(areas) < 12 else None
    return out


def g4_progress(data: bytes) -> dict | None:
    for game, L in G4_LAYOUTS.items():
        g = _pick_block(data, L["gen_off"], L["gen_size"], L["foot"], L["cnt"])
        if g is not None:
            return g4_progress_general(data[g:g + L["gen_size"]], game)
    return None


def load_save(path: str) -> Save | None:
    with open(path, "rb") as f:
        data = f.read()
    if len(data) < 0x80000:
        # GBA saves: 128KB flash (some emulators append an RTC footer)
        return parse_gen3(data[:0x20000]) if len(data) >= 0x1C000 else None
    # DeSmuME .dsv files append a footer after the raw 512KB save
    data = data[:0x80000]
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
    if save.gen == 3:
        if "flora" in p or (save.game == "E" and "patched" in p):
            return "Flora Sky"
        return save.version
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

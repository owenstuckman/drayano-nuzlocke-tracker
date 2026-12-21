"""Per-hack move and species data (from Dynamic Calc's ROM dumps, see tools/build_dex.py)."""
from __future__ import annotations

import json
import os
import re

from saveparse import DATA_DIR, NATURES

DEX_DIR = os.path.join(DATA_DIR, "dex")
HACK_DEX = {"sacred_gold": "sgss", "storm_silver": "sgss", "renegade_platinum": "rp",
            "blaze_black_volt_white": "bbvw", "blaze_black2_volt_white2": "bb2",
            "blaze_black2_volt_white2_redux": "bb2redux"}
GAME_DEX = {"HGSS": "hgss", "Pt": "pt", "DP": "pt", "BW": "bw2", "B2W2": "bw2"}
_norm = lambda s: re.sub(r"[^a-z0-9]", "", str(s or "").lower().replace("’", "'"))  # noqa: E731
_cache: dict[str, dict] = {}


def get(hack_id: str | None, game: str | None) -> dict | None:
    dex_id = HACK_DEX.get(hack_id or "") or GAME_DEX.get(game or "")
    if not dex_id:
        return None
    if dex_id not in _cache:
        try:
            with open(os.path.join(DEX_DIR, dex_id + ".json"), encoding="utf-8") as f:
                _cache[dex_id] = json.load(f)
        except OSError:
            _cache[dex_id] = None
    return _cache[dex_id]


def _species(dex, name, form=""):
    if form:
        hit = dex["poks"].get(_norm(f"{name}-{form}"))
        if hit:
            return hit
    return dex["poks"].get(_norm(name))


def move_info(dex, moves):
    out = []
    for mv in moves or []:
        m = dex["moves"].get(_norm(mv)) if dex else None
        out.append({"name": mv, "type": m[1] if m else "", "power": m[2] if m else None,
                    "cat": {"Ph": "phys", "Sp": "spec", "St": "status"}.get(m[3], "") if m else ""})
    return out


def calc_stats(base, level, nature, ivs=31, evs=0):
    """Gen 3-5 stat formula. Returns MaxHP Atk Def SpA SpD Spe."""
    mods = [1.0] * 5  # Atk Def Spe SpA SpD (nature table order)
    if nature in NATURES:
        n = NATURES.index(nature)
        up, down = n // 5, n % 5
        if up != down:
            mods[up], mods[down] = 1.1, 0.9
    hp_b, at, df, sa, sd, sp = base
    hp = 1 if hp_b == 1 else (2 * hp_b + ivs + evs // 4) * level // 100 + level + 10
    def st(b, mod):
        return int(((2 * b + ivs + evs // 4) * level // 100 + 5) * mod)
    return [hp, st(at, mods[0]), st(df, mods[1]), st(sa, mods[3]), st(sd, mods[4]), st(sp, mods[2])]


def annotate_own(mon: dict, dex) -> dict:
    """Add types and move details to a mon from a save (its stats come from the save itself)."""
    if not dex:
        return mon
    sp = _species(dex, mon.get("species_name"))
    mon["types"] = sp[1] if sp else []
    mon["move_info"] = move_info(dex, mon.get("moves"))
    return mon


def annotate_foe(mon: dict, dex) -> dict:
    """Add types, move details and calculated stats (0 EVs) to a trainer's mon."""
    if not dex or mon.get("custom"):
        return mon
    sp = _species(dex, mon.get("species"), mon.get("form") or "")
    mon["move_info"] = move_info(dex, mon.get("moves"))
    if sp:
        mon["types"] = sp[1]
        mon["base"] = sp[2]
        mon["stats"] = calc_stats(sp[2], mon.get("level") or 1, mon.get("nature"),
                                  mon.get("ivs") if mon.get("ivs") is not None else 31)
    return mon


_rom_cache: dict = {}


def with_rom(dx: dict | None, rom: dict | None, key: str) -> dict | None:
    """The hack's dex with types, base stats and move type/power/category replaced by what the
    ROM itself says (Dynamic Calc sometimes carries modern data, e.g. Fairy types in Gen 4)."""
    if not dx or not rom:
        return dx
    if key in _rom_cache:
        return _rom_cache[key]
    import gamedata
    from saveparse import MOVES
    sp, mv = rom.get("species") or [], rom.get("moves") or []
    # sanity check the ROM read before trusting it: Bulbasaur is Grass/Poison 45/49/49 everywhere
    if len(sp) < 494 or not sp[1] or sp[1][0] != ["Grass", "Poison"] or sp[1][1][:3] != [45, 49, 49]:
        _rom_cache[key] = dx
        return dx
    poks = dict(dx["poks"])
    for k, (name, types, base) in dx["poks"].items():
        sid = gamedata.species_id(name)
        if 0 < sid < len(sp) and sp[sid] and _norm(name) == _norm(gamedata.species_name(sid) if hasattr(gamedata, "species_name") else name):
            types_rom = [t for t in sp[sid][0] if t != "???"] or types
            poks[k] = [name, types_rom, sp[sid][1]]
    move_ids = {_norm(n): i for i, n in enumerate(MOVES) if n}
    moves = dict(dx["moves"])
    for k, (name, t, power, cat) in dx["moves"].items():
        i = move_ids.get(k)
        if i and i < len(mv) and mv[i] and mv[i][0] != "???":
            moves[k] = [name, mv[i][0], mv[i][1], {"phys": "Ph", "spec": "Sp", "status": "St"}[mv[i][2]]]
    out = {**dx, "poks": poks, "moves": moves}
    _rom_cache[key] = out
    return out

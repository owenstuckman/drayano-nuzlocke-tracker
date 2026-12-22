"""Per-hack data (route order, wild encounters, level caps, doc links) from data/games/*.json."""
from __future__ import annotations

import glob
import json
import os
import re

from saveparse import DATA_DIR, SPECIES

GAMES_DIR = os.path.join(DATA_DIR, "games")
_norm = lambda s: re.sub(r"[^a-z0-9]", "", (s or "").lower().replace("♀", "f").replace("♂", "m"))  # noqa: E731
_SPECIES_IDS = {_norm(n): i for i, n in enumerate(SPECIES) if i}

# save "game" (layout) -> hack bases that can run on it
BASE_OK = {"HGSS": {"HGSS"}, "Pt": {"Pt"}, "DP": {"DP"}, "BW": {"BW"}, "B2W2": {"B2W2"},
           "E": {"E"}, "RS": {"RS"}, "FRLG": {"FRLG"}}
# guess_hack() name -> game data id
HACK_IDS = {"Sacred Gold": "sacred_gold", "Storm Silver": "storm_silver",
            "Renegade Platinum": "renegade_platinum",
            "Blaze Black / Volt White": "blaze_black_volt_white",
            "Blaze Black 2 / Volt White 2": "blaze_black2_volt_white2",
            "Blaze Black 2 / Volt White 2 Redux": "blaze_black2_volt_white2_redux"}

_cache: dict[str, dict] = {}
_mtime = 0.0
_extra: dict = {}


def species_id(name: str) -> int:
    return _SPECIES_IDS.get(_norm(name), 0)


def load_all() -> dict[str, dict]:
    global _mtime
    files = glob.glob(os.path.join(GAMES_DIR, "*.json"))
    newest = max((os.path.getmtime(f) for f in files), default=0)
    if newest == _mtime and _cache:
        return _cache
    _cache.clear()
    for f in files:
        try:
            with open(f, encoding="utf-8-sig") as fh:
                g = json.load(fh)
            _cache[g["id"]] = g
        except Exception:
            continue
    _mtime = newest
    return _cache


def hacks_for(save_game: str) -> list[dict]:
    ok = BASE_OK.get(save_game, set())
    return [{"id": g["id"], "name": g["name"]} for g in load_all().values() if g.get("base") in ok]


def get(game_id: str | None) -> dict | None:
    return load_all().get(game_id or "")


def route_loc_key(r: dict) -> str:
    return r.get("loc") or r.get("name")


def safari_encounters(layout=None) -> list[dict]:
    """HGSS Safari Zone encounters for the areas in this save's layout (all 12 if unknown), grass first."""
    if "safari" not in _extra:
        with open(os.path.join(DATA_DIR, "safari_hgss.json"), encoding="utf-8") as f:
            _extra["safari"] = json.load(f)["areas"]
    areas = _extra["safari"]
    picked = [areas[i] for i in dict.fromkeys(layout)] if layout else areas
    found = [{**e, "method": f"{e['method']} ({a['area']})"} for a in picked for e in a["encounters"]]
    found.sort(key=lambda e: not e["method"].startswith("Grass"))
    return encounters_with_ids({"encounters": found})


def encounters_with_ids(r: dict) -> list[dict]:
    out = []
    for e in r.get("encounters", []):
        rates = e.get("rates") or []
        sp = e.get("species", [])
        out.append({"method": e.get("method", ""), "note": e.get("note", ""), "rates_note": e.get("rates_note", ""),
                    "species": [{"name": s, "id": species_id(s),
                                 "rate": rates[i] if i < len(rates) and len(rates) == len(sp) else None}
                                for i, s in enumerate(sp)]})
    return out

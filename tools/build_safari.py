"""Build app/data/safari_hgss.json from a HeartGold/SoulSilver-based ROM (a/2/3/0, one file per area).

    python tools/build_safari.py <rom.nds>

Each file: 5 bytes = number of block-only slots for grass/surf/old/good/super rod, 3 padding; then per
method 10 slots x morning/day/night of (species u16, level u16), the block-only slots x 3 times, and
their block requirements (4 bytes each). Only the normal slots are kept. The data is identical in
HeartGold, SoulSilver, Sacred Gold and Storm Silver.
"""
import collections
import json
import os
import struct
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app"))
from romdata import NDS, narc  # noqa: E402
from saveparse import SPECIES  # noqa: E402

AREAS = ["Plains", "Meadow", "Savannah", "Peak", "Rocky Beach", "Wetland", "Forest", "Swamp", "Marshland",
         "Wasteland", "Mountain", "Desert"]
WATER = {"Meadow", "Rocky Beach", "Wetland", "Swamp", "Marshland"}  # the rest hold one shared filler water table
METHODS = ["Grass", "Surf", "Old Rod", "Good Rod", "Super Rod"]
TIMES = ["morning", "day", "night"]


def main(rom_path):
    out = []
    for area, d in zip(AREAS, narc(NDS(rom_path).file("a/2/3/0")), strict=True):
        o, methods = 8, []
        for method, extra in zip(METHODS, d[:5]):
            slots = [struct.unpack_from("<HH", d, o + 4 * i) for i in range(30)]
            o += 120 + 16 * extra
            if method != "Grass" and area not in WATER:
                continue
            per = [collections.Counter(SPECIES[s] for s, _ in slots[t * 10:t * 10 + 10]) for t in range(3)]
            names = list(dict.fromkeys(n for c in per for n in c))
            notes = []
            for n in names:
                rates = [c[n] * 10 for c in per]
                if len(set(rates)) > 1:
                    notes.append(f"{n}: " + ", ".join(f"{r}% {t}" for r, t in zip(rates, TIMES) if r))
            methods.append({"method": method, "species": names, "rates": [max(c[n] for c in per) * 10 for n in names],
                            "rates_note": "; ".join(notes)})
        assert o == len(d), area
        out.append({"area": area, "encounters": methods})
    with open(os.path.join(ROOT, "app", "data", "safari_hgss.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump({"areas": out}, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main(sys.argv[1])

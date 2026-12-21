"""Build app/data/dex/*.json (per-hack move type/power/category and base stats/types).

Source: Dynamic Calc's ROM-extracted backups (github.com/hzla/Dynamic-Calc, backups/*.js).
Each backup is `name = {json}`; it's parsed as JSON, never executed.

    python tools/build_dex.py            # download from GitHub
    python tools/build_dex.py DIR        # use already-downloaded backups in DIR
"""
import json
import os
import re
import sys
import urllib.request

URL = "https://raw.githubusercontent.com/hzla/Dynamic-Calc/master/backups/{}"
FILES = {  # dex id -> backup file
    "sgss": "sgss.js", "rp": "rp.js", "bbvw": "bb.js", "bb2": "bb2.js", "bb2redux": "bb2redux1-4.js",
    "hgss": "hgss.js", "pt": "pt.js", "bw2": "bw2.js",
}
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app", "data", "dex")
norm = lambda s: re.sub(r"[^a-z0-9]", "", s.lower().replace("’", "'"))  # noqa: E731
STATS = ("hp", "at", "df", "sa", "sd", "sp")


def load(name, local_dir):
    if local_dir:
        for root, _, files in os.walk(local_dir):
            if name in files:
                with open(os.path.join(root, name), encoding="utf-8") as f:
                    return f.read()
    with urllib.request.urlopen(URL.format(name), timeout=60) as r:
        return r.read().decode("utf-8")


def main():
    local = sys.argv[1] if len(sys.argv) > 1 else None
    os.makedirs(OUT, exist_ok=True)
    for dex_id, fn in FILES.items():
        try:
            text = load(fn, local)
        except Exception as e:
            print(f"skip {dex_id}: {e}")
            continue
        data = json.loads(text[text.index("{"):text.rindex("}") + 1])
        moves = {norm(k): [k, v.get("type"), v.get("basePower", 0), (v.get("category") or "")[:2]]
                 for k, v in data["moves"].items()}
        poks = {norm(k): [k, v.get("types", []), [v["bs"].get(s, 0) for s in STATS]]
                for k, v in data["poks"].items() if v.get("bs")}
        trainers = build_trainers(data.get("formatted_sets") or {})
        with open(os.path.join(OUT, dex_id + ".json"), "w", encoding="utf-8") as f:
            json.dump({"source": fn, "moves": moves, "poks": poks, "trainers": trainers}, f,
                      ensure_ascii=False, separators=(",", ":"))
        print(f"{dex_id}: {len(moves)} moves, {len(poks)} species, {len(trainers)} trainers")


def build_trainers(sets):
    """Every trainer's party: [{id, name, loc, double, ace, mons:[...]}], sorted by ace level."""
    by_id = {}
    for species, entries in sets.items():
        for key, v in entries.items():
            tid = v.get("tr_id")
            if tid is None:
                continue
            label = re.sub(r"^Lvl \d+ ", "", key).strip()
            name, _, loc = label.partition(" - ")
            name = re.sub(r"_[MF]", "", name).replace("_", " ").strip()
            t = by_id.setdefault(tid, {"id": tid, "name": name, "loc": loc.strip(),
                                       "double": "double" in (v.get("battle_type") or "").lower(), "mons": []})
            item = v.get("item") or ""
            ivs = v.get("ivs") or {}
            t["mons"].append({"species": species, "form": v.get("form") or "", "level": v.get("level"),
                              "item": "" if item in ("-", "None") else item, "ability": v.get("ability") or "",
                              "nature": v.get("nature") or "", "moves": [m for m in v.get("moves", []) if m and m != "-"],
                              "ivs": ivs.get("hp", 31), "_i": v.get("sub_index", 0)})
    out = []
    for t in by_id.values():
        t["mons"].sort(key=lambda m: m.pop("_i"))
        t["ace"] = max((m["level"] or 0) for m in t["mons"])
        out.append(t)
    out.sort(key=lambda t: (t["ace"], t["id"]))
    return out


if __name__ == "__main__":
    main()

"""Build app/data/items/<name>.json from Drayano's "Item Changes" docs ("Area / --- / Old -> New" blocks).

usage: python tools/build_items.py <hack_id> <doc.txt> <out name> [source label]
Areas the route list doesn't name are pinned to the closest earlier documented area that it does.
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
import gamedata  # noqa: E402

EVO = {"stone", "scale", "disc", "electirizer", "magmarizer", "protector", "reaper cloth", "up-grade", "oval stone",
       "razor claw", "razor fang", "king's rock", "metal coat", "deepsea", "dragon scale", "prism scale", "everstone"}
KEY = {"bicycle", "bike", "rod", "exp share", "exp. share", "dowsing"}
# everyday consumables: not worth a detour, left out of the list
JUNK = re.compile(r"^(pok[eé] ?ball|great ball|ultra ball|premier ball|heal ball|nest ball|net ball|dive ball|dusk ball|"
                  r"timer ball|quick ball|repeat ball|luxury ball|level ball|lure ball|friend ball|potion|super potion|"
                  r"hyper potion|max potion|full restore|revive|max revive|ether|max ether|elixir|max elixir|antidote|"
                  r"par(a|l)yz(e)? heal|awakening|burn heal|ice heal|full heal|repel|super repel|max repel|escape rope|"
                  r"x [a-z. ]+|guard spec\.|dire hit|fresh water|soda pop|lemonade|moomoo milk|honey|"
                  r"[a-z]+ berry|tinymushroom|big mushroom|pearl|big pearl|stardust|star piece|nugget|"
                  r"heart scale|shoal salt|shoal shell|red shard|blue shard|yellow shard|green shard|"
                  r"pretty wing|health wing|muscle wing|resist wing|genius wing|clever wing|swift wing|"
                  r"balm mushroom|big nugget|pearl string|comet shard|relic \w+|rare bone|"
                  r"energypowder|energy root|heal powder|revival herb|old gateau|lava cookie|casteliacone|rage candy bar)"
                  r"(\s*[x*]\s*\d+)?(\s*\(hidden\))?$", re.I)


def kind(name: str) -> str:
    n = name.lower()
    if re.match(r"(tm|hm)\s?\d", n):
        return "key" if n.startswith("hm") else "tm"
    if any(k in n for k in KEY):
        return "key"
    if any(k in n for k in EVO):
        return "evo"
    return "item"


def parse(text: str):
    lines = [l.rstrip() for l in text.splitlines()]
    areas, i = [], 0
    while i < len(lines) - 1:
        if lines[i + 1].strip() == "---" and lines[i].strip():
            name, items = lines[i].strip(), []
            i += 2
            while i < len(lines) and lines[i].strip():
                m = re.match(r"(.+?)\s*-+>\s*(.+)", lines[i].strip())
                if m:
                    old, new = m.group(1).strip(), m.group(2).strip()
                    npc = "(NPC)" in old or "(NPC)" in new
                    old, new = old.replace("(NPC)", "").strip(), new.replace("(NPC)", "").strip()
                    items.append({"name": new, "kind": kind(new), "buy": False,
                                  "how": ("From an NPC" if npc else "Item ball") + f" (was {old})"})
                i += 1
            if items:
                areas.append({"area": name, "items": items})
        elif re.match(r"-{5,}", lines[i].strip()) or lines[i].upper().startswith("TRADE"):
            break  # trades follow
        else:
            i += 1
    return areas


def main():
    hack, doc, out = sys.argv[1:4]
    label = sys.argv[4] if len(sys.argv) > 4 else os.path.basename(doc)
    fmt = sys.argv[5] if len(sys.argv) > 5 else "blocks"
    build(hack, doc, out, label, fmt)


# ---- other doc layouts -------------------------------------------------------------------------
FLAVOR = {"journal", "fashion case", "poffin case", "seal case", "pal pad", "town map", "vs. recorder", "parcel",
          "tea", "gs ball", "mysterious invitation", "lunar wing", "member card", "oak's letter", "azure flute",
          "galactic key", "secret key", "suite key", "works key", "old charm", "red orb", "blue orb", "jade orb",
          "silver wing", "rainbow wing"}


def _section(lines, title):
    """Lines of a '=====' titled section, after its title."""
    for i, l in enumerate(lines):
        if l.strip() == title and i and lines[i - 1].startswith("==="):
            out = []
            for l2 in lines[i + 2:]:
                if l2.startswith("===="):
                    break
                out.append(l2)
            return out
    return []


def _split_loc(loc):
    """'Hearthome City - Foreign Building (Hidden)' -> ('Hearthome City', 'Foreign Building (Hidden)')."""
    loc = loc.strip()
    note = ""
    m = re.match(r"(.*?)\s*\((.*)\)\s*$", loc)
    if m:
        loc, note = m.group(1), m.group(2)
    area, _, where = loc.partition(" - ")
    return area.strip(), ", ".join(x for x in (where.strip(), note) if x)


def parse_rp(text):
    lines = text.splitlines()
    by_area = {}
    add = lambda area, item: by_area.setdefault(area, []).append(item)  # noqa: E731
    for l in _section(lines, "Item Locations"):
        if not l.strip() or l.startswith("---") or l.startswith("Item "):
            continue
        name, locs = l[:24].strip(), l[24:].strip()
        locs = re.sub(r"attached to [^,]+(?:, [^,]+)* gifts", "", locs)  # held by the starter gifts
        for loc in re.split(r",\s*(?![^()]*\))", locs):
            if not loc.strip() or loc.strip().lower().startswith("trade for"):
                continue
            area, how = _split_loc(loc)
            buy = "buyable" in how.lower()
            add(area, {"name": name, "kind": kind(name), "buy": buy, "how": how or "Item ball"})
    for l in _section(lines, "TM Locations"):
        if not re.match(r"TM\d", l):
            continue
        name, loc, how = l[:24].strip(), l[24:56].strip(), l[56:].replace("*", "").strip()
        for one in re.split(r",\s*(?![^()]*\))", loc):
            area, where = _split_loc(one)
            add(area, {"name": name, "kind": "tm", "buy": "buy" in how.lower() or "mart" in how.lower(),
                       "how": ", ".join(x for x in (how, where) if x)})
    for l in _section(lines, "Key Items"):
        if not l.strip() or l.startswith("---") or l.startswith("Item ") or l.startswith("A *"):
            continue
        name, loc, how = l[:24].strip(), l[24:60].strip(), l[60:].replace("*", "").strip()
        if name.lower() in FLAVOR:
            continue
        area, where = _split_loc(loc)
        add(area, {"name": name, "kind": "key", "buy": False, "how": ", ".join(x for x in (how, where) if x)})
    return [{"area": a, "items": its} for a, its in by_area.items()]


def parse_redux(text):
    lines = text.splitlines()
    areas, cur = [], None
    for l in _section(lines, "Item Locations"):
        m = re.match(r"~+\s*(.+?)\s*~+\s*$", l.strip())
        if m:
            cur = {"area": m.group(1), "items": []}
            areas.append(cur)
            continue
        if not cur or not l.strip():
            continue
        m = re.match(r"(.+?)\s*-+>\s*(.+)", l.strip())
        new, how = (m.group(2).strip(), f"Item (was {m.group(1).strip()})") if m else (l.strip(), "Item")
        new = re.sub(r"\s+x1$", "", new)
        cur["items"].append({"name": new, "kind": kind(new), "buy": False, "how": how})
    tm_lines = _section(lines, "Modified TMs + Locations")
    by_area = {a["area"]: a for a in areas}
    for l in tm_lines:
        m = re.match(r"(TM\d+)\s+(.+?)\s{2,}(.+?)\s*\*?\s*$", l)
        if not m:
            continue
        area, where = _split_loc(m.group(3))
        a = by_area.get(area)
        if not a:
            a = by_area[area] = {"area": area, "items": []}
            areas.append(a)
        name = f"{m.group(1)} {m.group(2).strip()}"
        if not any(i["name"].startswith(m.group(1) + " ") for i in a["items"]):
            a["items"].append({"name": name, "kind": "tm", "buy": False, "how": where or "TM"})
    return [a for a in areas if a["items"]]


PARSERS = {"blocks": parse, "rp": parse_rp, "redux": parse_redux}


def _useful(areas):
    for a in areas:
        a["items"] = [i for i in a["items"] if not JUNK.match(i["name"].strip())]
    return [a for a in areas if a["items"]]

# places with no wild Pokémon (so not on the route list), pinned to the area you reach them from
ALIASES = {"renegade_platinum": {
    "hearthome city": "Route 208", "amity square": "Route 208", "lost tower": "Route 209",
    "solaceon town": "Solaceon Ruins", "veilstone city": "Route 215", "veilstone dept. store": "Route 215",
    "veilstone game corner prize": "Route 215", "game corner": "Route 215", "galactic warehouse": "Route 215",
    "veilstone galactic hq": "Lake Valor", "galactic hq": "Lake Valor", "hotel grand lake": "Valor Lakefront",
    "snowpoint city": "Acuity Lakefront", "fight area": "Route 225", "eterna galactic building": "T.G. Eterna Bldg",
    "eterna galactic bldg": "T.G. Eterna Bldg", "pokémon center basement": "Jubilife City",
    "oreburgh gym": "Oreburgh City", "eterna gym": "Eterna City", "veilstone gym": "Route 215",
    "canalave gym": "Canalave City", "sunyshore gym": "Sunyshore City", "pal park": "Route 221"}}


def build(hack, doc, out, label, fmt="blocks"):
    routes = gamedata.get(hack)["routes"]
    keys = {gamedata.route_loc_key(r).lower(): gamedata.route_loc_key(r) for r in routes}
    order = {k: i for i, k in reversed(list(enumerate(keys)))}
    text = open(doc, encoding="utf-8", errors="replace").read()
    areas, last = _useful(PARSERS[fmt](text)), None

    alias = ALIASES.get(hack, {})

    def match(name):
        n = name.lower()
        if n in alias:
            return alias[n]
        base = re.sub(r"\s+(inside|outside|\d?f|b\d?f|exterior|interior|gym|gate)$", "", n)
        if n in keys or base in keys:
            return keys.get(n) or keys[base]
        for k in sorted(keys, key=len, reverse=True):  # 'Oreburgh Gate' -> 'Oreburgh ...' etc.
            if n.startswith(k + " ") or k.startswith(n + " "):
                return keys[k]
        return None
    for a in areas:
        hit = match(a["area"])
        a["at"] = hit or (last if fmt != "rp" else None) or a["area"]
        last = hit or last
    if fmt == "rp":  # inverted from item tables: put the areas in story order
        areas.sort(key=lambda a: order.get(a["at"].lower(), 10 ** 6))
    path = os.path.join(os.path.dirname(__file__), "..", "app", "data", "items", out + ".json")
    json.dump({"source": label, "general": [], "areas": areas}, open(path, "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    unplaced = [a["area"] for a in areas if a["at"].lower() not in order]
    print(out, len(areas), "areas", sum(len(a["items"]) for a in areas), "items; not on the route list:", unplaced[:30])


if __name__ == "__main__":
    main()
